"""
UAHIS Layer 6 — Agent 2: Explainability Agent
══════════════════════════════════════════════
What it does:
  • Generates plain-English justification for every RL/AI decision
  • Tailored to the audience: clinician / patient / admin / regulator
  • Cites specific guidelines (NICE, WHO, ICMR, NMC)
  • Lists key contributing factors and their weights
  • Shows what alternatives were considered
  • Links to compliance_record for full traceability

Example output (clinician audience):
  "Patient routed to ICU because:
   • NEWS2 score = 8 (HIGH risk), SpO2 falling trend over 20 min
   • Per NICE guideline NG94 Section 3.2: NEWS2 ≥7 → ICU review
   • Heart rate 128 bpm > threshold 120 bpm
   • Physician paged immediately (ESI-1 mandatory protocol)
   Confidence: 94% | Alternatives considered: HDU (rejected: NEWS2 too high)"

Uses: Groq LLM for natural language generation
"""

import os
import json
import re
from datetime import datetime
from dotenv import load_dotenv
from groq import Groq
from sqlalchemy.orm import Session

from layer1.db.models import new_id, AuditLog
from layer6.db.models import ExplainabilityRecord

load_dotenv()
client = Groq(api_key=os.getenv("GROQ_API_KEY"))
GROQ_MODEL = "llama-3.3-70b-versatile"


# ─────────────────────────────────────────────
# CLINICAL GUIDELINE REFERENCES
# Used to cite specific guidelines in explanations
# ─────────────────────────────────────────────

GUIDELINE_REFS = {
    "triage_esi": {
        "source": "NICE NG94 / ESI v4 Implementation Handbook",
        "esi1": "ESI-1: Requires immediate life-saving intervention. NICE NG94 §3.1",
        "esi2": "ESI-2: High risk, confused, or severe pain/distress. NICE NG94 §3.2",
        "esi3": "ESI-3: Stable but requires ≥2 resources. NICE NG94 §3.3",
        "esi4": "ESI-4: Stable, requires 1 resource. NICE NG94 §3.4",
        "esi5": "ESI-5: No resources needed. NICE NG94 §3.5",
        "news2_high": "NEWS2 ≥7: Urgent clinical review, consider ICU. Royal College of Physicians",
        "news2_med":  "NEWS2 4-6: Increased monitoring, senior nurse review",
        "news2_low":  "NEWS2 1-3: Ward-based monitoring",
    },
    "bed_allocation": {
        "icu_threshold":   "ICU admission: NEWS2 ≥7 or ESI 1-2. NICE CG50 §4.2",
        "hdu_threshold":   "HDU step-down: NEWS2 4-6, ESI-3. NICE CG50 §4.3",
        "step_down":       "Step-down from ICU when NEWS2 <4 for 24h. ICS Guidelines 2021",
        "capacity_limit":  "ICU occupancy >90%: activate escalation plan. NHS England 2023",
    },
    "medication": {
        "high_alert":      "High-alert medications require independent double-check. ISMP Guidelines",
        "allergy_check":   "Allergy verification mandatory before prescription. NMC Clinical Standards",
    },
    "documentation": {
        "soap_required":   "SOAP notes required within 4h of consultation. NMC Record-Keeping §2.1",
        "doctor_sign":     "All AI-generated notes require physician review. NMC AI Guidelines 2024",
    },
    "consent": {
        "dpdp":            "Explicit consent required per DPDP Act 2023, Section 6",
        "purpose_limit":   "Data used only for stated purpose. DPDP Act 2023, Section 7",
        "withdrawal":      "Consent withdrawal honored within 72h. DPDP Act 2023, Section 8",
        "abdm":            "ABHA health record access requires explicit consent. ABDM Framework §3",
    },
}


# ─────────────────────────────────────────────
# GENERATE EXPLANATION (Groq)
# ─────────────────────────────────────────────

def generate_explanation(
    decision_type: str,
    decision_summary: str,
    key_inputs: dict,
    confidence: float,
    audience: str = "clinician",
    agent_name: str = "",
) -> dict:
    """
    Uses Groq to generate a human-readable explanation.
    Returns structured explanation with plain English + factors + citations.
    """
    audience_instructions = {
        "clinician": "Write for a doctor or nurse. Use medical terminology. Be concise and clinical. Cite specific guidelines.",
        "patient":   "Write for a patient. Use simple language. No jargon. Be reassuring but honest. Explain what will happen next.",
        "admin":     "Write for hospital administrator. Focus on compliance, process, and policy adherence.",
        "regulator": "Write for a regulatory reviewer. Be formal. Cite exact regulation sections. Include confidence scores.",
        "audit":     "Write for an internal audit team. Be precise. Include all factors and their weights.",
    }

    system = f"""You are the explainability module for UAHIS, an AI hospital intelligence system in India.
Generate a clear, structured explanation for an AI decision.

Audience: {audience} — {audience_instructions.get(audience, audience_instructions['clinician'])}

Return ONLY valid JSON:
{{
  "plain_english": "2-4 sentence clear explanation of what was decided and why",
  "key_factors": [
    {{"factor": "name", "value": "actual value", "weight": "high|medium|low", "explains": "how this influenced decision"}}
  ],
  "guidelines_cited": ["specific guideline reference"],
  "alternative_actions": ["what else was considered and why rejected"],
  "confidence_explanation": "why confidence is high/medium/low",
  "patient_impact": "what this means for the patient's care"
}}

Guidelines available: {json.dumps(GUIDELINE_REFS.get(decision_type.split('_')[0], {}), indent=2)[:800]}"""

    user = f"""Agent: {agent_name}
Decision type: {decision_type}
Decision: {decision_summary}
Key inputs: {json.dumps(key_inputs, indent=2)[:600]}
Confidence: {confidence:.0%}

Generate the explanation."""

    raw = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": user},
        ],
        temperature=0.2,
        max_tokens=1000,
    ).choices[0].message.content.strip()

    raw = re.sub(r"^```json\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)

    try:
        result = json.loads(raw)
    except json.JSONDecodeError:
        # Fallback structured explanation
        result = {
            "plain_english": f"{agent_name} made decision: {decision_summary[:200]}. Confidence: {confidence:.0%}.",
            "key_factors":   [{"factor": k, "value": str(v), "weight": "medium", "explains": "contributing factor"}
                               for k, v in list(key_inputs.items())[:4]],
            "guidelines_cited": list(GUIDELINE_REFS.get(decision_type.split('_')[0], {}).values())[:2],
            "alternative_actions": ["See full compliance record for details"],
            "confidence_explanation": f"Model confidence: {confidence:.0%}",
            "patient_impact": "Please review with clinical team.",
        }

    return result


# ─────────────────────────────────────────────
# SAVE EXPLANATION TO DB
# ─────────────────────────────────────────────

def save_explanation(
    db: Session,
    agent_name: str,
    decision_type: str,
    decision_summary: str,
    explanation: dict,
    patient_id: str = None,
    record_id: str = None,
    confidence: float = None,
    audience: str = "clinician",
) -> ExplainabilityRecord:

    record = ExplainabilityRecord(
        explain_id=new_id(),
        record_id=record_id,
        agent_name=agent_name,
        patient_id=patient_id,
        decision_type=decision_type,
        decision_summary=decision_summary[:500],
        plain_english=explanation.get("plain_english", ""),
        key_factors=json.dumps(explanation.get("key_factors", [])),
        guidelines_cited=json.dumps(explanation.get("guidelines_cited", [])),
        confidence_pct=confidence,
        alternative_actions=json.dumps(explanation.get("alternative_actions", [])),
        audience=audience,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


# ─────────────────────────────────────────────
# PUBLIC ENTRY POINT
# ─────────────────────────────────────────────

def run_explainability(
    db: Session,
    agent_name: str,
    decision_type: str,
    decision_summary: str,
    key_inputs: dict,
    confidence: float = 0.80,
    patient_id: str = None,
    record_id: str = None,
    audience: str = "clinician",
) -> dict:
    """
    Main entry point. Generates and saves explanation.
    Called by any agent after making a significant decision.

    Integration example (from L3 TriageAgent):
      explanation = run_explainability(
          db, agent_name="TriageAgent",
          decision_type="triage_esi",
          decision_summary=f"ESI-{esi_level} assigned, route to {route_to}",
          key_inputs={"news2": 8, "spo2": 93, "heart_rate": 128, "esi": 2},
          confidence=0.94, patient_id=patient_id,
      )
    """
    print(f"  💡 ExplainabilityAgent → generating explanation for {agent_name} ({decision_type})")

    explanation = generate_explanation(
        decision_type=decision_type,
        decision_summary=decision_summary,
        key_inputs=key_inputs,
        confidence=confidence,
        audience=audience,
        agent_name=agent_name,
    )

    record = save_explanation(
        db,
        agent_name=agent_name,
        decision_type=decision_type,
        decision_summary=decision_summary,
        explanation=explanation,
        patient_id=patient_id,
        record_id=record_id,
        confidence=confidence,
        audience=audience,
    )

    print(f"     ✅ Explanation saved → explain_id: {record.explain_id}")
    print(f"     📋 {explanation.get('plain_english', '')[:100]}...")

    return {
        "explain_id":      record.explain_id,
        "plain_english":   explanation.get("plain_english"),
        "key_factors":     explanation.get("key_factors", []),
        "guidelines_cited": explanation.get("guidelines_cited", []),
        "alternative_actions": explanation.get("alternative_actions", []),
        "confidence_explanation": explanation.get("confidence_explanation"),
        "patient_impact":  explanation.get("patient_impact"),
        "audience":        audience,
    }


def get_explanation_for_decision(db: Session, record_id: str) -> dict:
    """Get the explanation linked to a compliance record."""
    explain = db.query(ExplainabilityRecord).filter(
        ExplainabilityRecord.record_id == record_id
    ).first()
    if not explain:
        return {"error": "No explanation found for this record"}
    return {
        "explain_id":       explain.explain_id,
        "agent":            explain.agent_name,
        "decision_type":    explain.decision_type,
        "plain_english":    explain.plain_english,
        "key_factors":      json.loads(explain.key_factors or "[]"),
        "guidelines_cited": json.loads(explain.guidelines_cited or "[]"),
        "confidence":       explain.confidence_pct,
        "audience":         explain.audience,
        "generated_at":     explain.generated_at.isoformat(),
    }