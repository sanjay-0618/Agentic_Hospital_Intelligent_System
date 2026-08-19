"""
UAHIS Layer 2 — Clinical Intelligence Pipeline
════════════════════════════════════════════════
Orchestrates all 3 Layer 2 agents in sequence:

  [Transcript Input]
       ↓
  ConversationListenerAgent  → diarize + extract clinical entities
       ↓
  DocumentationAgent         → generate SOAP note draft (requires doctor sign)
       ↓
  [Doctor reviews & signs via API]
       ↓
  MedicalCodingAgent         → ICD-11 + CPT codes (only after signing)

Integration with Layer 1:
  - Takes appointment_id from L1 booking result
  - Reads patient info from L1 DB tables
  - Writes to L2 tables (transcripts, clinical_notes, medical_codes)
  - All in the SAME SQLite DB file
"""

from sqlalchemy.orm import Session
from layer1.db.models import Appointment, Doctor, Patient
from layer2.agents.conversation_listener import run_listener
from layer2.agents.documentation_agent import run_documentation_agent
from layer2.agents.coding_agent import run_coding_agent


def run_layer2_pipeline(
    db: Session,
    appointment_id: str,
    raw_transcript: str,
    patient_history: dict = None,  # from Layer 1 check_patient_history()
) -> dict:
    """
    Full Layer 2 pipeline for one consultation.

    Args:
        db             : SQLAlchemy session (shared with Layer 1)
        appointment_id : from Layer 1 booking confirmation
        raw_transcript : doctor-patient conversation text
        patient_history: dict from L1 check_patient_history() — optional but recommended

    Returns:
        dict with transcript_id, note_id, status, and next steps
    """

    print(f"\n{'═'*55}")
    print(f"  UAHIS Layer 2 — Clinical Intelligence Pipeline")
    print(f"  Appointment: {appointment_id}")
    print(f"{'═'*55}")

    # ── Pull appointment details from L1 DB ──────────────
    appt = db.query(Appointment).filter(
        Appointment.appointment_id == appointment_id
    ).first()

    if not appt:
        return {
            "success": False,
            "error": f"Appointment {appointment_id} not found in Layer 1 DB."
        }

    doctor = db.query(Doctor).filter(Doctor.doctor_id == appt.doctor_id).first()
    patient = db.query(Patient).filter(Patient.patient_id == appt.patient_id).first()

    patient_id  = appt.patient_id
    doctor_id   = appt.doctor_id
    doctor_name = doctor.name if doctor else "Unknown Doctor"
    department  = appt.department or "OPD"
    visit_type  = appt.visit_type or "new"
    urgency     = appt.urgency_level or "routine"
    appt_date   = appt.appointment_date
    language    = patient.language if patient else "english"
    patient_age = patient.age if patient else None
    is_returning = patient.is_returning if patient else False

    # ── STEP 1: Conversation Listener ────────────────────
    print("\n[Step 1] ConversationListenerAgent")
    listener_output = run_listener(
        db=db,
        raw_transcript=raw_transcript,
        appointment_id=appointment_id,
        patient_id=patient_id,
        doctor_id=doctor_id,
        patient_history=patient_history,
        language=language,
    )
    print(f"  ✅ Transcript saved → ID: {listener_output.get('transcript_id')}")

    # ── STEP 2: Documentation Agent ───────────────────────
    print("\n[Step 2] DocumentationAgent")
    doc_output = run_documentation_agent(
        db=db,
        listener_output=listener_output,
        appointment_id=appointment_id,
        patient_id=patient_id,
        doctor_id=doctor_id,
        doctor_name=doctor_name,
        appointment_date=appt_date,
        department=department,
    )
    print(f"  ✅ SOAP draft saved → note_id: {doc_output.get('note_id')}")
    print(f"  ⚠️  Status: AWAITING DOCTOR SIGN-OFF")

    return {
        "success": True,
        "appointment_id": appointment_id,
        "patient_id": patient_id,
        "doctor_name": doctor_name,
        "department": department,

        # Step 1 output
        "transcript_id": listener_output.get("transcript_id"),
        "entities_extracted": listener_output.get("entities", {}),

        # Step 2 output
        "note_id": doc_output.get("note_id"),
        "soap_draft": doc_output.get("soap"),
        "note_status": "draft",
        "note_confidence": doc_output.get("confidence"),
        "note_flags": doc_output.get("flags", []),

        # Step 3: not run yet — triggered after doctor sign
        "coding_status": "pending_signature",

        "next_steps": [
            f"1. Doctor reviews SOAP note draft (note_id: {doc_output.get('note_id')})",
            f"2. POST /notes/{doc_output.get('note_id')}/sign  to approve and finalize",
            f"3. POST /notes/{doc_output.get('note_id')}/code  to trigger ICD-11 coding",
        ],

        # Context for further processing
        "_meta": {
            "patient_age": patient_age,
            "is_returning": is_returning,
            "visit_type": visit_type,
            "urgency": urgency,
        }
    }
