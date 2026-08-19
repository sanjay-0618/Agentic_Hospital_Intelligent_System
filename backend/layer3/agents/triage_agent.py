"""
UAHIS Layer 3 — Emergency Triage Agent
LangGraph-powered multi-step agent that:

1. PARSES the chief complaint (Groq/Llama extracts vitals context, complaint keywords)
2. COMPUTES NEWS2 score from vitals
3. APPLIES rule-based ESI floor (safety invariant)
4. RUNS RL policy (PPO) to assign final ESI + routing
5. ISSUES pre-alerts if deterioration risk is high
6. LOGS every action to audit trail

Safety invariants (cannot be overridden by any node):
  - Agent CAN ONLY upgrade severity (floor enforced in RL policy)
  - ESI 1 always triggers immediate physician page
  - -100 reward for undertriage leading to deterioration (Constrained MDP)

LangGraph state flows:
  parse_complaint → assess_vitals → run_rl_triage
        → [alert_physician | no_alert] → route_patient → done
"""

import json
import os
import re
from datetime import datetime
from typing import TypedDict, Optional, Literal
from dotenv import load_dotenv

from langgraph.graph import StateGraph, END
from groq import Groq

load_dotenv()

client = Groq(api_key=os.getenv("GROQ_API_KEY"))

# Same model choice pattern as Layer 1
GROQ_MODEL = "llama-3.3-70b-versatile"


# ─────────────────────────────────────────────
# GRAPH STATE
# Everything agents read/write lives here
# ─────────────────────────────────────────────

class TriageState(TypedDict):
    # Input
    raw_input: str                        # nurse or patient typed/spoken message
    patient_id: Optional[str]
    patient_name: Optional[str]
    arrival_mode: str                     # walk_in | ambulance | transfer

    # Known vitals (may be partial)
    heart_rate: Optional[float]
    systolic_bp: Optional[float]
    diastolic_bp: Optional[float]
    spo2: Optional[float]
    temperature: Optional[float]
    respiratory_rate: Optional[float]
    gcs_score: Optional[int]
    pain_score: Optional[int]
    age: Optional[int]
    gender: Optional[str]
    on_supplemental_o2: bool

    # Comorbidities (from patient history if returning)
    has_cardiac: bool
    has_diabetes: bool
    has_respiratory: bool
    is_returning: bool

    # Extracted by parse_complaint node
    chief_complaint: Optional[str]
    complaint_keywords: list
    suspected_diagnosis: Optional[str]

    # Computed vitals (filled by assess_vitals node)
    news2_score: Optional[float]
    esi_floor: Optional[int]              # rule-based floor (safety)
    triage_id: Optional[str]             # DB row created here

    # RL triage output (filled by run_rl_triage node)
    esi_level: Optional[int]
    route_to: Optional[str]
    escalate_physician: bool
    initiate_resus_bay: bool
    deterioration_risk: Optional[float]

    # Severity prediction (filled by predict_severity node)
    risk_level: Optional[str]            # low | moderate | high | critical
    alert_type: Optional[str]            # pre_alert | sepsis_alert | cardiac_alert | None

    # Final output
    routing_decision: Optional[dict]
    final_message: Optional[str]

    # Control
    next_step: Optional[str]
    error: Optional[str]


# ─────────────────────────────────────────────
# HELPER: Call Groq with JSON output enforcement
# (Same pattern as Layer 1 for consistency)
# ─────────────────────────────────────────────

def call_groq_json(system_prompt: str, user_message: str, retries: int = 2) -> dict:
    """
    Calls Groq (Llama 3.3 70B) via OpenAI-style chat completions.
    Enforces JSON output. Retries with self-correction on parse failure.
    """
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user",   "content": user_message},
    ]

    for attempt in range(retries + 1):
        response = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=messages,
            temperature=0.1,
            max_tokens=800,
        )
        raw = response.choices[0].message.content.strip()
        raw = re.sub(r"^```json\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)

        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            if attempt == retries:
                return {"error": f"Failed to parse LLM output after {retries+1} attempts", "raw": raw}
            messages.append({"role": "assistant", "content": raw})
            messages.append({"role": "user", "content": "Your output was not valid JSON. Return ONLY the JSON object, no markdown fences, no extra text."})

    return {"error": "Unexpected failure"}


# ─────────────────────────────────────────────
# NODE 1: Parse Chief Complaint (Groq NLU)
# ─────────────────────────────────────────────

def parse_complaint(state: TriageState, db) -> TriageState:
    from layer3.agents.triage_service import log_action

    system_prompt = """You are an emergency triage AI at an Indian hospital. 
Extract structured triage information from the nurse's or patient's message.

Return ONLY a JSON object with these exact fields:
{
  "chief_complaint": "one clear sentence describing the emergency",
  "complaint_keywords": ["keyword1", "keyword2"],
  "suspected_diagnosis": "most likely diagnosis or null",
  "heart_rate": number_or_null,
  "systolic_bp": number_or_null,
  "diastolic_bp": number_or_null,
  "spo2": number_or_null,
  "temperature": number_or_null_in_celsius,
  "respiratory_rate": number_or_null,
  "gcs_score": integer_3_to_15_or_null,
  "pain_score": integer_0_to_10_or_null,
  "age": integer_or_null,
  "gender": "M|F|null",
  "on_supplemental_o2": false
}

Extract any vitals mentioned in the text. If not mentioned, return null.
Temperature: convert F to C if needed. GCS: compute if AVPU given (A=15, V=13, P=8, U=3)."""

    user_msg = f"""Triage presentation: "{state['raw_input']}"
Today: {datetime.now().strftime('%Y-%m-%d %H:%M')}
Extract triage information."""

    result = call_groq_json(system_prompt, user_msg)

    if "error" not in result:
        state["chief_complaint"] = result.get("chief_complaint", state["raw_input"])
        state["complaint_keywords"] = result.get("complaint_keywords", [])
        state["suspected_diagnosis"] = result.get("suspected_diagnosis")

        # Merge extracted vitals (don't overwrite if already provided)
        for vital in ["heart_rate", "systolic_bp", "diastolic_bp", "spo2",
                      "temperature", "respiratory_rate", "gcs_score", "pain_score",
                      "age", "gender", "on_supplemental_o2"]:
            if state.get(vital) is None and result.get(vital) is not None:
                state[vital] = result[vital]
    else:
        state["chief_complaint"] = state["raw_input"]
        state["complaint_keywords"] = []

    log_action(
        db,
        agent_name="TriageAgent",
        action_type="complaint_parse",
        triage_id=state.get("triage_id"),
        patient_id=state.get("patient_id"),
        input_summary=state["raw_input"][:200],
        output_summary=f"complaint={state['chief_complaint'][:100]}, diagnosis={state.get('suspected_diagnosis')}",
        confidence=0.88,
    )

    return state


# ─────────────────────────────────────────────
# NODE 2: Assess Vitals (NEWS2 + ESI Floor)
# ─────────────────────────────────────────────

def assess_vitals(state: TriageState, db) -> TriageState:
    from layer3.agents.triage_service import (
        create_triage_event, log_action
    )
    from layer3.rl.policy import compute_news2, rule_based_esi_floor

    news2 = compute_news2(
        respiratory_rate=state.get("respiratory_rate") or 16,
        spo2=state.get("spo2") or 98,
        systolic_bp=state.get("systolic_bp") or 120,
        heart_rate=state.get("heart_rate") or 80,
        temperature=state.get("temperature") or 37.0,
        gcs_score=state.get("gcs_score") or 15,
        on_supplemental_o2=state.get("on_supplemental_o2") or False,
    )
    state["news2_score"] = news2

    esi_floor = rule_based_esi_floor(
        spo2=state.get("spo2"),
        systolic_bp=state.get("systolic_bp"),
        gcs_score=state.get("gcs_score"),
        heart_rate=state.get("heart_rate"),
        news2=news2,
        age=state.get("age"),
    )
    state["esi_floor"] = esi_floor

    # Create the triage event row in DB
    event = create_triage_event(
        db,
        chief_complaint=state["chief_complaint"],
        heart_rate=state.get("heart_rate"),
        systolic_bp=state.get("systolic_bp"),
        diastolic_bp=state.get("diastolic_bp"),
        spo2=state.get("spo2"),
        temperature=state.get("temperature"),
        respiratory_rate=state.get("respiratory_rate"),
        gcs_score=state.get("gcs_score"),
        pain_score=state.get("pain_score"),
        age=state.get("age"),
        gender=state.get("gender"),
        patient_id=state.get("patient_id"),
        patient_name=state.get("patient_name"),
        arrival_mode=state.get("arrival_mode", "walk_in"),
    )
    state["triage_id"] = event.triage_id

    log_action(
        db,
        agent_name="TriageAgent",
        action_type="vitals_assessment",
        triage_id=state["triage_id"],
        patient_id=state.get("patient_id"),
        input_summary=f"HR={state.get('heart_rate')}, BP={state.get('systolic_bp')}/{state.get('diastolic_bp')}, SpO2={state.get('spo2')}, NEWS2={news2:.1f}",
        output_summary=f"news2={news2:.1f}, esi_floor={esi_floor}",
        confidence=1.0,
    )

    return state


# ─────────────────────────────────────────────
# NODE 3: Run RL Triage (PPO Policy)
# ─────────────────────────────────────────────

def run_rl_triage(state: TriageState, db) -> TriageState:
    from layer3.agents.triage_service import resolve_routing, log_action
    from layer3.db.models import TriageEvent

    event = db.query(TriageEvent).filter(
        TriageEvent.triage_id == state["triage_id"]
    ).first()

    if not event:
        state["error"] = "Triage event not found in DB."
        return state

    comorbidity_flags = {
        "cardiac": state.get("has_cardiac", False),
        "diabetes": state.get("has_diabetes", False),
        "respiratory": state.get("has_respiratory", False),
    }

    routing = resolve_routing(
        db,
        triage_event=event,
        comorbidity_flags=comorbidity_flags,
        is_returning=state.get("is_returning", False),
    )

    state["esi_level"] = routing["esi_level"]
    state["route_to"] = routing["route_to"]
    state["escalate_physician"] = routing["escalate_physician"]
    state["initiate_resus_bay"] = routing["initiate_resus_bay"]
    state["deterioration_risk"] = routing["deterioration_risk"]
    state["routing_decision"] = routing

    log_action(
        db,
        agent_name="TriageAgent",
        action_type="rl_triage_decision",
        triage_id=state["triage_id"],
        patient_id=state.get("patient_id"),
        input_summary=f"news2={state['news2_score']:.1f}, esi_floor={state['esi_floor']}",
        output_summary=f"ESI={routing['esi_level']}, route={routing['route_to']}, escalate={routing['escalate_physician']}, resus={routing['initiate_resus_bay']}",
        confidence=0.85,
    )

    return state


# ─────────────────────────────────────────────
# NODE 4: Predict Severity (4-hour deterioration)
# ─────────────────────────────────────────────

def predict_severity(state: TriageState, db) -> TriageState:
    from layer3.agents.triage_service import log_action
    from layer3.db.models import SeverityPrediction

    risk = state.get("deterioration_risk") or 0.0
    news2 = state.get("news2_score") or 0.0

    # Determine risk level and alert type
    if risk >= 0.75 or news2 >= 9:
        risk_level = "critical"
    elif risk >= 0.50 or news2 >= 7:
        risk_level = "high"
    elif risk >= 0.25 or news2 >= 4:
        risk_level = "moderate"
    else:
        risk_level = "low"

    state["risk_level"] = risk_level

    # Determine specific alert type
    alert_type = None
    keywords = [k.lower() for k in state.get("complaint_keywords", [])]
    if risk_level in ("critical", "high"):
        if any(w in keywords for w in ["sepsis", "fever", "infection", "lactate"]):
            alert_type = "sepsis_alert"
        elif any(w in keywords for w in ["chest", "cardiac", "heart", "stemi", "infarction"]):
            alert_type = "cardiac_alert"
        else:
            alert_type = "pre_alert"
    state["alert_type"] = alert_type

    # Contributing factors (top signals)
    factors = []
    if news2 >= 7: factors.append(f"NEWS2={news2:.1f}")
    if state.get("spo2") and state["spo2"] < 94: factors.append(f"SpO2={state['spo2']}%")
    if state.get("systolic_bp") and state["systolic_bp"] < 100: factors.append(f"SBP={state['systolic_bp']}")
    if state.get("gcs_score") and state["gcs_score"] < 14: factors.append(f"GCS={state['gcs_score']}")
    if state.get("heart_rate") and state["heart_rate"] > 120: factors.append(f"HR={state['heart_rate']}")

    import json as _json
    pred = SeverityPrediction(
        prediction_id=db.query(SeverityPrediction).count().__class__.__name__,
        triage_id=state.get("triage_id"),
        patient_id=state.get("patient_id"),
        deterioration_prob=risk,
        risk_level=risk_level,
        alert_issued=alert_type is not None,
        alert_type=alert_type,
        contributing_factors=_json.dumps(factors),
    )
    # Reuse new_id
    from layer3.db.models import new_id
    pred.prediction_id = new_id()
    db.add(pred)
    db.commit()

    log_action(
        db,
        agent_name="SeverityPredictionAgent",
        action_type="severity_prediction",
        triage_id=state.get("triage_id"),
        patient_id=state.get("patient_id"),
        input_summary=f"news2={news2:.1f}, deterioration_risk={risk:.3f}",
        output_summary=f"risk_level={risk_level}, alert_type={alert_type}, factors={factors}",
        confidence=0.78,
    )

    return state


# ─────────────────────────────────────────────
# NODE 5: Route Patient + Final Message
# ─────────────────────────────────────────────

def route_patient(state: TriageState, db) -> TriageState:
    from layer3.agents.triage_service import log_action

    esi = state.get("esi_level", 3)
    route = state.get("route_to", "ED")
    risk_level = state.get("risk_level", "low")
    alert_type = state.get("alert_type")

    # Build human-readable final message
    esi_labels = {
        1: "🔴 ESI 1 — RESUSCITATION (Immediate threat to life)",
        2: "🟠 ESI 2 — EMERGENT (High risk, urgent attention needed)",
        3: "🟡 ESI 3 — URGENT (Multiple resources, within 30 minutes)",
        4: "🟢 ESI 4 — LESS URGENT (Single resource, within 60 minutes)",
        5: "⚪ ESI 5 — NON-URGENT (Routine, may wait)",
    }

    lines = [
        f"━━━━━━ UAHIS TRIAGE DECISION ━━━━━━",
        f"Patient: {state.get('patient_name', 'Unknown')}",
        f"Chief Complaint: {state.get('chief_complaint', '')}",
        f"",
        f"TRIAGE SCORE: {esi_labels.get(esi, f'ESI {esi}')}",
        f"NEWS2 Score: {state.get('news2_score', 0):.1f}",
        f"4-Hour Deterioration Risk: {(state.get('deterioration_risk', 0)*100):.1f}% [{risk_level.upper()}]",
        f"",
        f"ROUTING → {route}",
    ]

    if state.get("escalate_physician"):
        lines.append("⚡ PHYSICIAN PAGED — Immediate review required")
    if state.get("initiate_resus_bay"):
        lines.append("🚨 RESUSCITATION BAY ACTIVATED")
    if alert_type:
        alert_labels = {
            "sepsis_alert": "⚠️ SEPSIS ALERT — Early sepsis bundle initiated",
            "cardiac_alert": "💔 CARDIAC ALERT — Cardiology paged",
            "pre_alert": "📢 PRE-ALERT — Team standby requested",
        }
        lines.append(alert_labels.get(alert_type, f"ALERT: {alert_type}"))

    lines += [
        f"",
        f"Triage ID: {state.get('triage_id')}",
        f"Timestamp: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
    ]

    state["final_message"] = "\n".join(lines)

    log_action(
        db,
        agent_name="RoutingAgent",
        action_type="patient_routed",
        triage_id=state.get("triage_id"),
        patient_id=state.get("patient_id"),
        input_summary=f"ESI={esi}, NEWS2={state.get('news2_score', 0):.1f}",
        output_summary=f"routed_to={route}, escalate={state.get('escalate_physician')}, alert={alert_type}",
        confidence=0.90,
    )

    return state


# ─────────────────────────────────────────────
# ROUTING FUNCTIONS
# ─────────────────────────────────────────────

def route_after_triage(state: TriageState) -> Literal["predict_severity", "error"]:
    if state.get("error"):
        return "error"
    if state.get("triage_id"):
        return "predict_severity"
    return "error"


def route_after_severity(state: TriageState) -> Literal["route_patient", "route_patient"]:
    # Always proceed to routing (alerting is embedded in route_patient)
    return "route_patient"


# ─────────────────────────────────────────────
# BUILD THE GRAPH
# ─────────────────────────────────────────────

def build_triage_graph(db):
    """
    Returns a compiled LangGraph app.
    db is passed via closure to each node.
    """

    def _parse(state): return parse_complaint(state, db)
    def _assess(state): return assess_vitals(state, db)
    def _rl_triage(state): return run_rl_triage(state, db)
    def _predict(state): return predict_severity(state, db)
    def _route(state): return route_patient(state, db)

    builder = StateGraph(TriageState)
    builder.add_node("parse_complaint", _parse)
    builder.add_node("assess_vitals", _assess)
    builder.add_node("run_rl_triage", _rl_triage)
    builder.add_node("predict_severity", _predict)
    builder.add_node("route_patient", _route)

    builder.set_entry_point("parse_complaint")
    builder.add_edge("parse_complaint", "assess_vitals")
    builder.add_conditional_edges(
        "assess_vitals",
        route_after_triage,
        {"predict_severity": "run_rl_triage", "error": END},
    )
    builder.add_edge("run_rl_triage", "predict_severity")
    builder.add_edge("predict_severity", "route_patient")
    builder.add_edge("route_patient", END)

    return builder.compile()


# ─────────────────────────────────────────────
# PUBLIC ENTRY POINT
# ─────────────────────────────────────────────

def run_triage(
    db,
    raw_input: str,
    patient_id: str = None,
    patient_name: str = None,
    arrival_mode: str = "walk_in",
    # Optional pre-filled vitals (from monitoring equipment)
    heart_rate: float = None,
    systolic_bp: float = None,
    diastolic_bp: float = None,
    spo2: float = None,
    temperature: float = None,
    respiratory_rate: float = None,
    gcs_score: int = None,
    pain_score: int = None,
    age: int = None,
    gender: str = None,
    on_supplemental_o2: bool = False,
    # Patient comorbidities (from Layer 1 history)
    has_cardiac: bool = False,
    has_diabetes: bool = False,
    has_respiratory: bool = False,
    is_returning: bool = False,
) -> dict:
    """
    Main entry point for Layer 3.
    Returns the final TriageState dict.
    """
    initial_state: TriageState = {
        "raw_input": raw_input,
        "patient_id": patient_id,
        "patient_name": patient_name,
        "arrival_mode": arrival_mode,
        "heart_rate": heart_rate,
        "systolic_bp": systolic_bp,
        "diastolic_bp": diastolic_bp,
        "spo2": spo2,
        "temperature": temperature,
        "respiratory_rate": respiratory_rate,
        "gcs_score": gcs_score,
        "pain_score": pain_score,
        "age": age,
        "gender": gender,
        "on_supplemental_o2": on_supplemental_o2,
        "has_cardiac": has_cardiac,
        "has_diabetes": has_diabetes,
        "has_respiratory": has_respiratory,
        "is_returning": is_returning,
        "chief_complaint": None,
        "complaint_keywords": [],
        "suspected_diagnosis": None,
        "news2_score": None,
        "esi_floor": None,
        "triage_id": None,
        "esi_level": None,
        "route_to": None,
        "escalate_physician": False,
        "initiate_resus_bay": False,
        "deterioration_risk": None,
        "risk_level": None,
        "alert_type": None,
        "routing_decision": None,
        "final_message": None,
        "next_step": None,
        "error": None,
    }

    graph = build_triage_graph(db)
    final_state = graph.invoke(initial_state)
    return final_state
