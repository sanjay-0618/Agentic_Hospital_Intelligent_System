"""
UAHIS Layer 1 — Intake & Scheduling Agent
LangGraph-powered multi-step agent that:

1. IDENTIFIES the patient (new vs returning, history lookup)
2. UNDERSTANDS the complaint (Groq/Llama extracts symptoms, urgency, required department)
3. CHECKS availability (calls scheduling_service)
4. BOOKS appointment (or suggests alternatives if fully booked)
5. LOGS every action to audit trail

LangGraph state flows:
  identify_patient → extract_complaint → find_doctor → check_availability
        → [book | suggest_alternatives] → confirm → done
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

# Best Groq models for structured JSON output:
# "llama-3.3-70b-versatile"  ← most capable, best for clinical NLU
# "llama-3.1-8b-instant"     ← fastest, good for simple extraction
GROQ_MODEL = "llama-3.3-70b-versatile"

# ─────────────────────────────────────────────
# GRAPH STATE
# Everything agents read/write lives here
# ─────────────────────────────────────────────

class PatientVisitState(TypedDict):
    # Input
    raw_input: str                        # patient's spoken/typed message
    phone: Optional[str]
    abha_id: Optional[str]

    # Patient identity (filled by identify_patient node)
    patient_found: bool
    patient_id: Optional[str]
    patient_name: Optional[str]
    is_returning: bool
    total_visits: int
    chronic_conditions: list
    known_allergies: list
    last_visit_info: Optional[str]
    visit_type: str                       # "new" | "follow_up"

    # Complaint extraction (filled by extract_complaint node)
    chief_complaint: Optional[str]
    symptoms: list
    urgency_level: str                    # "emergency" | "urgent" | "routine"
    required_specialization: Optional[str]
    required_department: Optional[str]
    preferred_language: Optional[str]
    preferred_date: Optional[str]         # "YYYY-MM-DD" or None
    preferred_time_period: Optional[str]  # "morning" | "evening" | None

    # Doctor selection (filled by find_doctor node)
    matched_doctors: list
    selected_doctor_id: Optional[str]
    selected_doctor_name: Optional[str]

    # Availability (filled by check_availability node)
    available_slots: list
    slot_fully_booked: bool
    suggested_dates: list                 # used when slot_fully_booked=True
    selected_slot_id: Optional[str]
    selected_date: Optional[str]
    selected_time: Optional[str]

    # Booking result
    booking_result: Optional[dict]
    final_message: Optional[str]

    # Control
    next_step: Optional[str]
    error: Optional[str]


# ─────────────────────────────────────────────
# HELPER: Call Groq with JSON output enforcement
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
            max_tokens=1000,
        )
        raw = response.choices[0].message.content.strip()

        # Strip markdown fences if present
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
# NODE 1: Identify Patient
# ─────────────────────────────────────────────

def identify_patient(state: PatientVisitState, db) -> PatientVisitState:
    from layer1.agents.scheduling_service import check_patient_history, log_action

    history = check_patient_history(
        db,
        phone=state.get("phone"),
        abha_id=state.get("abha_id"),
    )

    log_action(
        db,
        agent_name="IntakeAgent",
        action_type="patient_lookup",
        input_summary=f"phone={state.get('phone')}, abha={state.get('abha_id')}",
        output_summary=history["message"],
        patient_id=history.get("patient_id"),
        confidence=1.0,
    )

    state["patient_found"] = history["found"]
    state["patient_id"] = history.get("patient_id")
    state["patient_name"] = history.get("name")
    state["is_returning"] = history["is_returning"]
    state["total_visits"] = history["total_visits"]
    state["chronic_conditions"] = history.get("chronic_conditions", [])
    state["known_allergies"] = history.get("known_allergies", [])
    state["last_visit_info"] = history.get("message", "")
    state["visit_type"] = history.get("suggested_visit_type", "new")

    return state


# ─────────────────────────────────────────────
# NODE 2: Extract Complaint via Groq
# ─────────────────────────────────────────────

def extract_complaint(state: PatientVisitState, db) -> PatientVisitState:
    from layer1.agents.scheduling_service import log_action

    # Build context from patient history for Groq
    history_context = ""
    if state["is_returning"]:
        history_context = f"""
This is a RETURNING PATIENT with {state['total_visits']} prior visits.
Known chronic conditions: {', '.join(state['chronic_conditions']) or 'none'}
Known allergies: {', '.join(state['known_allergies']) or 'none'}
Last visit info: {state['last_visit_info']}
"""

    system_prompt = """You are the intake AI at an Indian hospital. Extract structured information from the patient's message.

Return ONLY a JSON object with these exact fields:
{
  "chief_complaint": "one clear sentence describing the main problem",
  "symptoms": ["symptom1", "symptom2"],
  "urgency_level": "emergency|urgent|routine",
  "required_specialization": "exact medical specialization needed",
  "required_department": "department name",
  "preferred_date": "YYYY-MM-DD or null",
  "preferred_time_period": "morning|evening|null",
  "preferred_language": "detected language of patient (english/hindi/tamil/etc)"
}

Urgency rules:
- emergency: chest pain, difficulty breathing, stroke symptoms, severe bleeding, unconsciousness
- urgent: fever >102F, severe pain, injury, child with high fever
- routine: checkup, mild symptoms, follow-up, prescription renewal

Indian hospital departments: OPD, Cardiology, Paediatrics, Orthopaedics, Gynaecology, Neurology, Dermatology, ENT, General Medicine"""

    user_msg = f"""Patient message: "{state['raw_input']}"

{history_context}

Today's date: {datetime.now().strftime('%Y-%m-%d')} ({datetime.now().strftime('%A')})

Extract the intake information."""

    result = call_groq_json(system_prompt, user_msg)

    if "error" not in result:
        state["chief_complaint"] = result.get("chief_complaint", state["raw_input"])
        state["symptoms"] = result.get("symptoms", [])
        state["urgency_level"] = result.get("urgency_level", "routine")
        state["required_specialization"] = result.get("required_specialization")
        state["required_department"] = result.get("required_department")
        state["preferred_date"] = result.get("preferred_date") or datetime.now().strftime("%Y-%m-%d")
        state["preferred_time_period"] = result.get("preferred_time_period")
        state["preferred_language"] = result.get("preferred_language", "english")
    else:
        # Fallback
        state["chief_complaint"] = state["raw_input"]
        state["urgency_level"] = "routine"
        state["required_department"] = "OPD"
        state["preferred_date"] = datetime.now().strftime("%Y-%m-%d")

    log_action(
        db,
        agent_name="IntakeAgent",
        action_type="complaint_extraction",
        input_summary=state["raw_input"][:200],
        output_summary=f"urgency={state['urgency_level']}, dept={state['required_department']}, complaint={state['chief_complaint'][:100]}",
        patient_id=state.get("patient_id"),
        confidence=0.90,
    )

    return state


# ─────────────────────────────────────────────
# NODE 3: Find Matching Doctor
# ─────────────────────────────────────────────

def find_doctor_node(state: PatientVisitState, db) -> PatientVisitState:
    from layer1.agents.scheduling_service import find_doctor, log_action

    doctors = find_doctor(
        db,
        specialization=state.get("required_specialization"),
        department=state.get("required_department"),
    )

    if not doctors:
        # Fallback to OPD general medicine
        doctors = find_doctor(db, department="OPD")

    state["matched_doctors"] = doctors

    # Pick first doctor that speaks preferred language
    preferred_lang = (state.get("preferred_language") or "english").lower()
    selected = None
    for doc in doctors:
        if preferred_lang in (doc.get("languages") or "").lower():
            selected = doc
            break
    if not selected and doctors:
        selected = doctors[0]

    if selected:
        state["selected_doctor_id"] = selected["doctor_id"]
        state["selected_doctor_name"] = selected["name"]

    log_action(
        db,
        agent_name="SchedulingAgent",
        action_type="doctor_match",
        input_summary=f"dept={state.get('required_department')}, lang={preferred_lang}",
        output_summary=f"matched={len(doctors)} doctors, selected={state.get('selected_doctor_name')}",
        patient_id=state.get("patient_id"),
    )

    return state


# ─────────────────────────────────────────────
# NODE 4: Check Availability
# ─────────────────────────────────────────────

def check_availability(state: PatientVisitState, db) -> PatientVisitState:
    from layer1.agents.scheduling_service import get_available_slots, find_next_free_dates, log_action

    doctor_id = state.get("selected_doctor_id")
    preferred_date = state.get("preferred_date") or datetime.now().strftime("%Y-%m-%d")

    if not doctor_id:
        state["slot_fully_booked"] = True
        state["available_slots"] = []
        state["suggested_dates"] = []
        return state

    slots = get_available_slots(db, doctor_id, preferred_date)

    if slots:
        # Filter by preferred time period
        time_pref = state.get("preferred_time_period")
        if time_pref == "morning":
            filtered = [s for s in slots if int(s["time"].split(":")[0]) < 13]
            slots = filtered if filtered else slots
        elif time_pref == "evening":
            filtered = [s for s in slots if int(s["time"].split(":")[0]) >= 16]
            slots = filtered if filtered else slots

        state["available_slots"] = slots
        state["slot_fully_booked"] = False
        # Auto-select first available slot
        state["selected_slot_id"] = slots[0]["slot_id"]
        state["selected_date"] = slots[0]["date"]
        state["selected_time"] = slots[0]["time"]
    else:
        # Date is fully booked — find next free dates
        state["available_slots"] = []
        state["slot_fully_booked"] = True
        state["suggested_dates"] = find_next_free_dates(db, doctor_id, preferred_date, max_suggestions=5)

    log_action(
        db,
        agent_name="SchedulingAgent",
        action_type="availability_check",
        input_summary=f"doctor={state.get('selected_doctor_name')}, date={preferred_date}",
        output_summary=f"free_slots={len(state.get('available_slots', []))}, fully_booked={state.get('slot_fully_booked')}",
        patient_id=state.get("patient_id"),
    )

    return state


# ─────────────────────────────────────────────
# NODE 5a: Book Appointment
# ─────────────────────────────────────────────

def book_appointment_node(state: PatientVisitState, db) -> PatientVisitState:
    from layer1.agents.scheduling_service import book_appointment, log_action

    result = book_appointment(
        db,
        patient_id=state["patient_id"],
        doctor_id=state["selected_doctor_id"],
        slot_id=state["selected_slot_id"],
        chief_complaint=state.get("chief_complaint", ""),
        department=state.get("required_department", "OPD"),
        urgency_level=state.get("urgency_level", "routine"),
        visit_type=state.get("visit_type", "new"),
        notes=f"Symptoms: {', '.join(state.get('symptoms', []))}",
    )

    state["booking_result"] = result
    state["final_message"] = result.get("confirmation_message", "Booking failed.")

    log_action(
        db,
        agent_name="SchedulingAgent",
        action_type="appointment_booking",
        input_summary=f"patient={state.get('patient_name')}, doctor={state.get('selected_doctor_name')}, slot={state.get('selected_time')}",
        output_summary=f"success={result['success']}, appt_id={result.get('appointment_id', 'N/A')}",
        patient_id=state.get("patient_id"),
        confidence=1.0,
    )

    return state


# ─────────────────────────────────────────────
# NODE 5b: Suggest Alternatives (when booked)
# ─────────────────────────────────────────────

def suggest_alternatives(state: PatientVisitState, db) -> PatientVisitState:
    from layer1.agents.scheduling_service import log_action

    suggestions = state.get("suggested_dates", [])
    doctor_name = state.get("selected_doctor_name", "the doctor")
    preferred_date = state.get("preferred_date", "")

    if not suggestions:
        state["final_message"] = (
            f"Sorry, {doctor_name} has no available slots in the next 30 days. "
            "Please call the hospital reception for assistance."
        )
    else:
        lines = [f"📅 {doctor_name} is fully booked on {preferred_date}. Here are the next available dates:\n"]
        for i, s in enumerate(suggestions, 1):
            lines.append(
                f"{i}. {s['day_name']} — {s['free_slot_count']} slots available "
                f"(earliest: {s['earliest_slot']}, latest: {s['latest_slot']})"
            )
        lines.append("\nPlease confirm which date you'd prefer to book.")
        state["final_message"] = "\n".join(lines)

    log_action(
        db,
        agent_name="SchedulingAgent",
        action_type="suggest_alternatives",
        input_summary=f"booked_date={preferred_date}, doctor={doctor_name}",
        output_summary=f"suggested {len(suggestions)} alternative dates",
        patient_id=state.get("patient_id"),
    )

    return state


# ─────────────────────────────────────────────
# ROUTING FUNCTIONS
# ─────────────────────────────────────────────

def route_after_availability(state: PatientVisitState) -> Literal["book", "suggest_alternatives", "error"]:
    if not state.get("patient_id"):
        return "error"
    if state.get("slot_fully_booked"):
        return "suggest_alternatives"
    if state.get("selected_slot_id"):
        return "book"
    return "error"


# ─────────────────────────────────────────────
# BUILD THE GRAPH
# ─────────────────────────────────────────────

def build_intake_graph(db):
    """
    Returns a compiled LangGraph app.
    db is passed via closure to each node.
    """

    def _identify(state): return identify_patient(state, db)
    def _extract(state): return extract_complaint(state, db)
    def _find_doc(state): return find_doctor_node(state, db)
    def _check_avail(state): return check_availability(state, db)
    def _book(state): return book_appointment_node(state, db)
    def _suggest(state): return suggest_alternatives(state, db)

    builder = StateGraph(PatientVisitState)
    builder.add_node("identify_patient", _identify)
    builder.add_node("extract_complaint", _extract)
    builder.add_node("find_doctor", _find_doc)
    builder.add_node("check_availability", _check_avail)
    builder.add_node("book", _book)
    builder.add_node("suggest_alternatives", _suggest)

    builder.set_entry_point("identify_patient")
    builder.add_edge("identify_patient", "extract_complaint")
    builder.add_edge("extract_complaint", "find_doctor")
    builder.add_edge("find_doctor", "check_availability")
    builder.add_conditional_edges(
        "check_availability",
        route_after_availability,
        {"book": "book", "suggest_alternatives": "suggest_alternatives", "error": END},
    )
    builder.add_edge("book", END)
    builder.add_edge("suggest_alternatives", END)

    return builder.compile()


# ─────────────────────────────────────────────
# PUBLIC ENTRY POINT
# ─────────────────────────────────────────────

def run_intake(
    db,
    raw_input: str,
    phone: str = None,
    abha_id: str = None,
    patient_name: str = None,
) -> dict:
    """
    Main entry point for Layer 1.
    Returns the final PatientVisitState dict.
    """
    # If patient not found by phone/abha, register them on the fly
    if phone and not abha_id:
        from layer1.agents.scheduling_service import check_patient_history, register_patient
        history = check_patient_history(db, phone=phone)
        if not history["found"] and patient_name:
            # Auto-register with minimal info
            p = register_patient(
                db,
                name=patient_name,
                age=0,       # will be updated later
                gender="U",  # unknown until collected
                phone=phone,
            )
            phone = p.phone

    initial_state: PatientVisitState = {
        "raw_input": raw_input,
        "phone": phone,
        "abha_id": abha_id,
        "patient_found": False,
        "patient_id": None,
        "patient_name": patient_name,
        "is_returning": False,
        "total_visits": 0,
        "chronic_conditions": [],
        "known_allergies": [],
        "last_visit_info": None,
        "visit_type": "new",
        "chief_complaint": None,
        "symptoms": [],
        "urgency_level": "routine",
        "required_specialization": None,
        "required_department": None,
        "preferred_language": None,
        "preferred_date": None,
        "preferred_time_period": None,
        "matched_doctors": [],
        "selected_doctor_id": None,
        "selected_doctor_name": None,
        "available_slots": [],
        "slot_fully_booked": False,
        "suggested_dates": [],
        "selected_slot_id": None,
        "selected_date": None,
        "selected_time": None,
        "booking_result": None,
        "final_message": None,
        "next_step": None,
        "error": None,
    }

    graph = build_intake_graph(db)
    final_state = graph.invoke(initial_state)
    return final_state