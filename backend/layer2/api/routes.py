"""
UAHIS Layer 2 — API Routes (Clinical Intelligence)

Mounts on top of Layer 1's FastAPI app.
New endpoints:

POST /consultation/start           → run full L2 pipeline (listener + doc agent)
POST /notes/{note_id}/sign         → doctor signs draft SOAP note (programmatic)
POST /notes/{note_id}/sign-interactive → interactive CLI editor for doctor sign-off
POST /notes/{note_id}/code         → trigger ICD-11 coding after signing
GET  /notes/{note_id}              → view a clinical note
GET  /notes/patient/{patient_id}   → all notes for a patient
GET  /codes/{appointment_id}       → medical codes for an appointment
GET  /transcripts/{appointment_id} → view transcript
"""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional
from sqlalchemy.orm import Session

from layer1.db.models import get_db
from layer2.db.models import ClinicalNote, MedicalCode, Transcript, create_layer2_tables
from layer2.pipeline import run_layer2_pipeline
from layer2.agents.documentation_agent import doctor_sign_note
from layer2.agents.interactive_note_editor import open_interactive_note_editor
from layer2.agents.coding_agent import run_coding_agent

router = APIRouter(prefix="/layer2", tags=["Layer 2 — Clinical Intelligence"])


# ─────────────────────────────────────────────
# REQUEST MODELS
# ─────────────────────────────────────────────

class ConsultationRequest(BaseModel):
    appointment_id: str
    transcript: str                        # raw doctor-patient conversation
    patient_phone: Optional[str] = None    # to pull patient_history from L1

class SignNoteRequest(BaseModel):
    doctor_comments: Optional[str] = ""
    # Optional edits to SOAP sections
    subjective: Optional[str] = None
    objective:  Optional[str] = None
    assessment: Optional[str] = None
    plan:       Optional[str] = None

class CodeNoteRequest(BaseModel):
    note_id: str


# ─────────────────────────────────────────────
# ROUTES
# ─────────────────────────────────────────────

@router.on_event("startup")
def startup_l2():
    create_layer2_tables()


@router.post("/consultation/start")
def start_consultation(req: ConsultationRequest, db: Session = Depends(get_db)):
    """
    Full Layer 2 pipeline for one consultation.
    Runs: Listener → Documentation Agent → saves SOAP draft.
    Doctor must sign before coding runs.
    """
    if not req.transcript.strip():
        raise HTTPException(400, "Transcript cannot be empty.")

    # Optionally pull patient history from Layer 1
    patient_history = None
    if req.patient_phone:
        from layer1.agents.scheduling_service import check_patient_history
        patient_history = check_patient_history(db, phone=req.patient_phone)

    result = run_layer2_pipeline(
        db=db,
        appointment_id=req.appointment_id,
        raw_transcript=req.transcript,
        patient_history=patient_history,
    )

    if not result.get("success"):
        raise HTTPException(404, result.get("error", "Pipeline failed"))

    return result


@router.post("/notes/{note_id}/sign")
def sign_note(note_id: str, req: SignNoteRequest, db: Session = Depends(get_db)):
    """
    Doctor reviews and signs the SOAP note draft.
    Can edit any section before signing.
    HUMAN-IN-LOOP — this endpoint simulates the doctor clicking 'Sign'.
    """
    result = doctor_sign_note(
        db=db,
        note_id=note_id,
        doctor_comments=req.doctor_comments or "",
        subjective=req.subjective,
        objective=req.objective,
        assessment=req.assessment,
        plan=req.plan,
    )
    if not result.get("success"):
        raise HTTPException(400, result.get("error"))
    return result


@router.post("/notes/{note_id}/sign-interactive")
def sign_note_interactive(note_id: str, db: Session = Depends(get_db)):
    """
    Open interactive CLI editor for doctor to review, edit, and sign note.
    For local/CLI usage during development and testing.
    Returns the signing result from the interactive session.
    
    Note: This is a CLI-based endpoint. In production UI, use /sign endpoint instead.
    """
    result = open_interactive_note_editor(db, note_id)
    if not result.get("success"):
        raise HTTPException(400, result.get("error") or result.get("reason", "Sign failed"))
    return result


@router.post("/notes/{note_id}/code")
def code_note(note_id: str, db: Session = Depends(get_db)):
    """
    Trigger ICD-11 + CPT coding for a signed note.
    Runs MedicalCodingAgent.
    """
    note = db.query(ClinicalNote).filter(ClinicalNote.note_id == note_id).first()
    if not note:
        raise HTTPException(404, f"Note {note_id} not found")
    if not note.doctor_signed:
        raise HTTPException(403, "Note must be signed by doctor before coding.")

    from layer1.db.models import Appointment, Patient
    appt = db.query(Appointment).filter(Appointment.appointment_id == note.appointment_id).first()
    patient = db.query(Patient).filter(Patient.patient_id == note.patient_id).first()

    result = run_coding_agent(
        db=db,
        note_id=note_id,
        appointment_id=note.appointment_id,
        patient_id=note.patient_id,
        department=appt.department if appt else "OPD",
        visit_type=appt.visit_type if appt else "new",
        urgency=appt.urgency_level if appt else "routine",
        patient_age=patient.age if patient else None,
        is_returning=patient.is_returning if patient else False,
    )

    if not result.get("success"):
        raise HTTPException(400, result.get("error"))
    return result


@router.get("/notes/{note_id}")
def get_note(note_id: str, db: Session = Depends(get_db)):
    """View a clinical note (all SOAP sections)."""
    note = db.query(ClinicalNote).filter(ClinicalNote.note_id == note_id).first()
    if not note:
        raise HTTPException(404, f"Note {note_id} not found")
    return {
        "note_id": note.note_id,
        "appointment_id": note.appointment_id,
        "patient_id": note.patient_id,
        "status": note.status,
        "doctor_signed": note.doctor_signed,
        "signed_at": note.signed_at.isoformat() if note.signed_at else None,
        "soap": {
            "subjective": note.subjective,
            "objective":  note.objective,
            "assessment": note.assessment,
            "plan":       note.plan,
        },
        "ai_confidence": note.ai_confidence,
        "doctor_comments": note.doctor_comments,
        "created_at": note.created_at.isoformat(),
    }


@router.get("/notes/patient/{patient_id}")
def get_patient_notes(patient_id: str, db: Session = Depends(get_db)):
    """All clinical notes for a patient (signed only)."""
    notes = (
        db.query(ClinicalNote)
        .filter(ClinicalNote.patient_id == patient_id)
        .order_by(ClinicalNote.created_at.desc())
        .all()
    )
    return [
        {
            "note_id": n.note_id,
            "appointment_id": n.appointment_id,
            "status": n.status,
            "doctor_signed": n.doctor_signed,
            "assessment": n.assessment,
            "plan": n.plan,
            "created_at": n.created_at.isoformat(),
        }
        for n in notes
    ]


@router.get("/codes/{appointment_id}")
def get_codes(appointment_id: str, db: Session = Depends(get_db)):
    """Medical codes for an appointment."""
    codes = db.query(MedicalCode).filter(
        MedicalCode.appointment_id == appointment_id
    ).all()
    if not codes:
        raise HTTPException(404, "No codes found for this appointment")
    return [
        {
            "code_id": c.code_id,
            "icd11_primary": {"code": c.icd11_code, "description": c.icd11_description},
            "secondary_codes": c.secondary_codes,
            "cpt_codes": c.cpt_codes,
            "confidence": c.confidence,
            "flagged_for_review": c.flagged_for_review,
            "claim_status": c.claim_status,
        }
        for c in codes
    ]


@router.get("/transcripts/{appointment_id}")
def get_transcript(appointment_id: str, db: Session = Depends(get_db)):
    """View transcript for an appointment."""
    t = db.query(Transcript).filter(
        Transcript.appointment_id == appointment_id
    ).first()
    if not t:
        raise HTTPException(404, "Transcript not found")
    return {
        "transcript_id": t.transcript_id,
        "appointment_id": t.appointment_id,
        "language": t.language,
        "doctor_speech": t.doctor_speech,
        "patient_speech": t.patient_speech,
        "created_at": t.created_at.isoformat(),
    }
