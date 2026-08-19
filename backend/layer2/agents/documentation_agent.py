"""
UAHIS Layer 2 — Agent 2: Documentation Agent
═════════════════════════════════════════════
What it does:
  • Receives output from Conversation Listener Agent
  • Pulls patient EHR history as RAG context (prior notes, meds, labs)
  • Generates structured SOAP note using Groq
  • Saves note as DRAFT — doctor must review and sign
  • HUMAN-IN-LOOP: Doctor reviews via API endpoint before note is final

SOAP = Subjective / Objective / Assessment / Plan

Safety rule (non-negotiable):
  note.doctor_signed must be True before note enters EHR.
  Agent only creates drafts. Doctor approves.

Groq model: llama-3.3-70b-versatile
"""

import os
import json
import re
from datetime import datetime
from dotenv import load_dotenv
from groq import Groq
from sqlalchemy.orm import Session

from layer2.db.models import ClinicalNote
from layer1.db.models import new_id, AuditLog, Patient, Appointment

load_dotenv()

client = Groq(api_key=os.getenv("GROQ_API_KEY"))
GROQ_MODEL = "llama-3.3-70b-versatile"


# ─────────────────────────────────────────────
# HELPER
# ─────────────────────────────────────────────

def _call_groq(system: str, user: str, max_tokens: int = 2000) -> str:
    response = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": user},
        ],
        temperature=0.2,
        max_tokens=max_tokens,
    )
    return response.choices[0].message.content.strip()


def _extract_json_text(raw: str) -> str:
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s*```$", "", raw, flags=re.IGNORECASE)
    raw = raw.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")

    for opening, closing in (("{", "}"), ("[", "]")):
        start = raw.find(opening)
        if start == -1:
            continue
        stack = []
        for idx, ch in enumerate(raw[start:], start):
            if ch in "[{":
                stack.append(ch)
            elif ch in "]}":
                if not stack:
                    break
                last = stack[-1]
                if (last == "{" and ch == "}") or (last == "[" and ch == "]"):
                    stack.pop()
                    if not stack:
                        return raw[start:idx + 1].strip()
    return raw


def _normalize_json_like(raw: str) -> str:
    raw = raw.strip()
    raw = re.sub(r",\s*([}\]])", r"\1", raw)
    raw = re.sub(r"([\{\[,\s])([A-Za-z_][A-Za-z0-9_]*)(\s*:)", r"\1\"\2\"\3", raw)
    raw = raw.replace("'", '"')
    return raw


def _parse_json(raw: str) -> dict:
    candidate = _extract_json_text(raw)
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        try:
            return json.loads(_normalize_json_like(candidate))
        except json.JSONDecodeError:
            return {
                "error": "parse_failed",
                "raw": raw[:300],
                "candidate": candidate[:300],
            }


# ─────────────────────────────────────────────
# STEP 1: PULL EHR CONTEXT (simulated RAG)
# In production: query Qdrant vector store
# For MVP: pull from SQLite directly
# ─────────────────────────────────────────────

def get_ehr_context(db: Session, patient_id: str) -> dict:
    """
    Retrieves patient's prior clinical notes, medications, conditions.
    This is the RAG retrieval step — context injected into SOAP generation.

    MVP: reads from SQLite.
    Phase 2: replace with Qdrant semantic search over note embeddings.
    """
    patient = db.query(Patient).filter(Patient.patient_id == patient_id).first()
    if not patient:
        return {"found": False, "context_text": "No prior records found."}

    # Get last 3 signed notes for this patient
    prior_notes = (
        db.query(ClinicalNote)
        .filter(
            ClinicalNote.patient_id == patient_id,
            ClinicalNote.doctor_signed == True,
        )
        .order_by(ClinicalNote.created_at.desc())
        .limit(3)
        .all()
    )

    # Get last 3 appointments
    prior_appts = (
        db.query(Appointment)
        .filter(Appointment.patient_id == patient_id)
        .order_by(Appointment.booked_at.desc())
        .limit(3)
        .all()
    )

    context_parts = []

    # Patient demographics
    context_parts.append(
        f"Patient: {patient.name}, Age: {patient.age}, Gender: {patient.gender}, "
        f"Blood Group: {patient.blood_group or 'Unknown'}"
    )
    if patient.chronic_conditions:
        context_parts.append(f"Chronic conditions: {patient.chronic_conditions}")
    if patient.known_allergies:
        context_parts.append(f"Known allergies: {patient.known_allergies}")

    # Prior visit summaries
    if prior_appts:
        context_parts.append("\nPrior visits:")
        for a in prior_appts:
            context_parts.append(
                f"  - {a.appointment_date}: {a.chief_complaint} ({a.department})"
            )

    # Prior SOAP notes
    if prior_notes:
        context_parts.append("\nPrior clinical notes:")
        for n in prior_notes:
            context_parts.append(
                f"  [{n.created_at.strftime('%Y-%m-%d')}] "
                f"A: {(n.assessment or '')[:100]} | P: {(n.plan or '')[:100]}"
            )

    return {
        "found": True,
        "patient_name": patient.name,
        "age": patient.age,
        "gender": patient.gender,
        "blood_group": patient.blood_group,
        "chronic_conditions": patient.chronic_conditions or "",
        "known_allergies": patient.known_allergies or "",
        "prior_note_count": len(prior_notes),
        "context_text": "\n".join(context_parts),
    }


# ─────────────────────────────────────────────
# STEP 2: GENERATE SOAP NOTE
# ─────────────────────────────────────────────

def generate_soap_note(
    transcript: str,
    entities: dict,
    ehr_context: dict,
    patient_name: str,
    doctor_name: str,
    appointment_date: str,
    department: str,
) -> dict:
    """
    Generates a structured SOAP note.
    Returns {subjective, objective, assessment, plan, confidence}
    """

    system = """You are a clinical documentation AI for an Indian hospital.
Generate a professional SOAP note from the doctor-patient consultation.

SOAP format:
S (Subjective)  — Patient's own words: chief complaint, symptoms, duration, severity
O (Objective)   — Clinical findings: vitals, examination findings, test results
A (Assessment)  — Doctor's clinical impression and diagnosis
P (Plan)        — Treatment plan: medications, tests ordered, lifestyle advice, follow-up

Return ONLY valid JSON:
{
  "subjective": "...",
  "objective": "...",
  "assessment": "...",
  "plan": "...",
  "confidence": 0.0-1.0,
  "flags": ["any concerns or missing info"]
}

Rules:
- Write in clear clinical English
- Be specific with drug names, dosages if mentioned
- Flag missing information (e.g. 'BP not recorded')
- Never fabricate clinical details not in the transcript
- Mark uncertainty with 'per patient report' or 'to be confirmed'"""

    entities_str = json.dumps(entities, indent=2) if entities else "{}"

    user = f"""Patient: {patient_name}
Doctor: {doctor_name}
Date: {appointment_date}
Department: {department}

── EHR Context (prior records) ──
{ehr_context.get('context_text', 'No prior records')}

── Extracted Clinical Entities ──
{entities_str}

── Full Transcript ──
{transcript}

Generate the SOAP note."""

    raw = _call_groq(system, user, max_tokens=2000)
    result = _parse_json(raw)

    # Fallback if parse fails
    if "error" in result:
        result = {
            "subjective": transcript[:500],
            "objective": "Vitals: " + str(entities.get("vitals_mentioned", {})),
            "assessment": str(entities.get("diagnosis_hints", ["To be assessed"])),
            "plan": entities.get("follow_up_instructions", "Follow up as needed"),
            "confidence": 0.4,
            "flags": ["Auto-parse failed — please review carefully"],
        }

    return result


# ─────────────────────────────────────────────
# STEP 3: SAVE DRAFT NOTE TO DB
# ─────────────────────────────────────────────

def save_draft_note(
    db: Session,
    appointment_id: str,
    patient_id: str,
    doctor_id: str,
    transcript_id: str,
    soap: dict,
    ehr_context: dict,
) -> ClinicalNote:
    note = ClinicalNote(
        note_id=new_id(),
        appointment_id=appointment_id,
        patient_id=patient_id,
        doctor_id=doctor_id,
        transcript_id=transcript_id,
        subjective=soap.get("subjective", ""),
        objective=soap.get("objective", ""),
        assessment=soap.get("assessment", ""),
        plan=soap.get("plan", ""),
        ehr_context_used=ehr_context.get("context_text", "")[:1000],
        status="draft",
        doctor_signed=False,
        ai_confidence=soap.get("confidence", 0.0),
    )
    db.add(note)

    db.add(AuditLog(
        log_id=new_id(),
        agent_name="DocumentationAgent",
        patient_id=patient_id,
        action_type="soap_note_drafted",
        input_summary=f"appt={appointment_id}, transcript_id={transcript_id}",
        output_summary=f"note_id={note.note_id}, status=draft, confidence={soap.get('confidence', 0):.2f}",
        confidence=soap.get("confidence"),
        rag_sources="layer1_db_ehr,prior_clinical_notes",
    ))
    db.commit()
    db.refresh(note)
    return note


# ─────────────────────────────────────────────
# STEP 4: DOCTOR SIGN (Human-in-Loop)
# Called when doctor clicks "Sign" in UI
# ─────────────────────────────────────────────

def doctor_sign_note(
    db: Session,
    note_id: str,
    doctor_comments: str = "",
    # Optionally pass edited SOAP sections
    subjective: str = None,
    objective: str = None,
    assessment: str = None,
    plan: str = None,
) -> dict:
    """
    Doctor reviews and signs the draft note.
    Can edit any SOAP section before signing.
    Once signed, status → 'signed' and doctor_signed = True.
    """
    note = db.query(ClinicalNote).filter(ClinicalNote.note_id == note_id).first()
    if not note:
        return {"success": False, "error": f"Note {note_id} not found"}
    if note.doctor_signed:
        return {"success": False, "error": "Note already signed"}

    # Apply any edits the doctor made
    if subjective: note.subjective = subjective
    if objective:  note.objective  = objective
    if assessment: note.assessment = assessment
    if plan:       note.plan       = plan

    note.doctor_signed   = True
    note.status          = "signed"
    note.signed_at       = datetime.utcnow()
    note.doctor_comments = doctor_comments

    db.add(AuditLog(
        log_id=new_id(),
        agent_name="DocumentationAgent",
        patient_id=note.patient_id,
        action_type="note_signed_by_doctor",
        input_summary=f"note_id={note_id}",
        output_summary=f"signed at {note.signed_at}, comments={bool(doctor_comments)}",
        human_override=True,
        confidence=1.0,
    ))
    db.commit()

    return {
        "success": True,
        "note_id": note_id,
        "signed_at": note.signed_at.isoformat(),
        "message": f"Note {note_id} signed and finalized."
    }


# ─────────────────────────────────────────────
# PUBLIC ENTRY POINT
# ─────────────────────────────────────────────

def run_documentation_agent(
    db: Session,
    listener_output: dict,         # output of run_listener()
    appointment_id: str,
    patient_id: str,
    doctor_id: str,
    doctor_name: str,
    appointment_date: str,
    department: str,
) -> dict:
    """
    Main entry point for Documentation Agent.
    Receives Listener output, generates SOAP note draft.
    Returns note_id — doctor must sign via /notes/{note_id}/sign endpoint.
    """
    print(f"  📝 DocumentationAgent → generating SOAP note for appt {appointment_id}")

    # Step 1: Get EHR context (RAG)
    ehr_context = get_ehr_context(db, patient_id)
    print(f"     EHR context: {ehr_context.get('prior_note_count', 0)} prior notes found")

    # Step 2: Generate SOAP
    soap = generate_soap_note(
        transcript=listener_output.get("raw_transcript", ""),
        entities=listener_output.get("entities", {}),
        ehr_context=ehr_context,
        patient_name=ehr_context.get("patient_name", "Patient"),
        doctor_name=doctor_name,
        appointment_date=appointment_date,
        department=department,
    )

    # Step 3: Save draft
    note = save_draft_note(
        db,
        appointment_id=appointment_id,
        patient_id=patient_id,
        doctor_id=doctor_id,
        transcript_id=listener_output.get("transcript_id", ""),
        soap=soap,
        ehr_context=ehr_context,
    )

    print(f"     SOAP note draft saved → note_id={note.note_id}, confidence={soap.get('confidence', 0):.2f}")
    print(f"     ⚠️  Awaiting doctor sign-off (HUMAN-IN-LOOP required)")

    return {
        "note_id": note.note_id,
        "appointment_id": appointment_id,
        "patient_id": patient_id,
        "status": "draft",
        "soap": soap,
        "ehr_context_summary": f"{ehr_context.get('prior_note_count', 0)} prior notes used as context",
        "confidence": soap.get("confidence", 0),
        "flags": soap.get("flags", []),
        "next_action": "Doctor must review and sign via POST /notes/{note_id}/sign",
    }
