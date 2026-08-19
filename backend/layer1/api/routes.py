"""
UAHIS Layer 1 — FastAPI Routes

POST /intake                → full intake + auto-booking flow
POST /intake/register       → register a new patient
POST /booking/confirm       → confirm booking from a suggested alternative date
POST /booking/cancel        → cancel an appointment
GET  /patient/{phone}       → lookup patient history
GET  /doctor/availability   → check doctor slots for a date
GET  /audit                 → view last N audit log entries
"""

from fastapi import FastAPI, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional
from sqlalchemy.orm import Session
from datetime import datetime

from layer1.db.models import get_db, create_tables, AuditLog, Appointment, Doctor, Patient
from layer1.agents.intake_agent import run_intake
from layer1.agents.scheduling_service import (
    check_patient_history,
    get_available_slots,
    find_next_free_dates,
    book_appointment,
    cancel_appointment,
    find_doctor,
)

app = FastAPI(
    title="UAHIS Layer 1 — Patient Interaction API",
    description="Intake, scheduling, and patient history for UAHIS",
    version="1.0.0",
)


@app.on_event("startup")
def startup():
    create_tables()


# ─────────────────────────────────────────────
# REQUEST / RESPONSE MODELS
# ─────────────────────────────────────────────

class IntakeRequest(BaseModel):
    message: str                          # patient's natural language input
    phone: Optional[str] = None
    abha_id: Optional[str] = None
    patient_name: Optional[str] = None

class RegisterRequest(BaseModel):
    name: str
    age: int
    gender: str
    phone: str
    language: str = "english"
    blood_group: Optional[str] = None
    known_allergies: Optional[str] = None
    chronic_conditions: Optional[str] = None
    abha_id: Optional[str] = None

class ConfirmBookingRequest(BaseModel):
    patient_id: str
    doctor_id: str
    slot_id: str
    chief_complaint: str
    department: str
    urgency_level: str = "routine"
    visit_type: str = "new"

class CancelRequest(BaseModel):
    appointment_id: str


# ─────────────────────────────────────────────
# ROUTES
# ─────────────────────────────────────────────

@app.post("/intake")
def intake_endpoint(req: IntakeRequest, db: Session = Depends(get_db)):
    """
    Main intake flow. Identifies patient, extracts complaint,
    finds doctor, checks availability, books or suggests alternatives.
    """
    if not req.phone and not req.abha_id and not req.patient_name:
        raise HTTPException(400, "Provide at least phone, abha_id, or patient_name.")

    result = run_intake(
        db=db,
        raw_input=req.message,
        phone=req.phone,
        abha_id=req.abha_id,
        patient_name=req.patient_name,
    )

    return {
        "status": "ok",
        "patient": {
            "id": result.get("patient_id"),
            "name": result.get("patient_name"),
            "is_returning": result.get("is_returning"),
            "total_visits": result.get("total_visits"),
            "visit_type": result.get("visit_type"),
            "chronic_conditions": result.get("chronic_conditions"),
            "known_allergies": result.get("known_allergies"),
            "last_visit_info": result.get("last_visit_info"),
        },
        "triage": {
            "chief_complaint": result.get("chief_complaint"),
            "symptoms": result.get("symptoms"),
            "urgency_level": result.get("urgency_level"),
            "required_department": result.get("required_department"),
        },
        "scheduling": {
            "doctor_name": result.get("selected_doctor_name"),
            "slot_fully_booked": result.get("slot_fully_booked"),
            "available_slots_count": len(result.get("available_slots", [])),
            "suggested_dates": result.get("suggested_dates"),
            "selected_date": result.get("selected_date"),
            "selected_time": result.get("selected_time"),
        },
        "booking": result.get("booking_result"),
        "message": result.get("final_message"),
    }


@app.post("/intake/register")
def register_patient_endpoint(req: RegisterRequest, db: Session = Depends(get_db)):
    """Register a brand-new patient."""
    from layer1.agents.scheduling_service import register_patient
    patient = register_patient(
        db, name=req.name, age=req.age, gender=req.gender,
        phone=req.phone, language=req.language,
        blood_group=req.blood_group,
        known_allergies=req.known_allergies,
        chronic_conditions=req.chronic_conditions,
        abha_id=req.abha_id,
    )
    return {
        "status": "registered",
        "patient_id": patient.patient_id,
        "name": patient.name,
        "is_returning": False,
    }


@app.get("/patient/{phone}")
def get_patient(phone: str, db: Session = Depends(get_db)):
    """Lookup patient history by phone number."""
    result = check_patient_history(db, phone=phone)
    if not result["found"]:
        raise HTTPException(404, "Patient not found.")
    return result


@app.get("/doctor/availability")
def doctor_availability(doctor_id: str, date: str, db: Session = Depends(get_db)):
    """Get free slots for a doctor on a specific date (YYYY-MM-DD)."""
    slots = get_available_slots(db, doctor_id, date)
    return {
        "doctor_id": doctor_id,
        "date": date,
        "free_slots": slots,
        "count": len(slots),
    }


@app.get("/doctor/next-available")
def next_available(doctor_id: str, from_date: str, db: Session = Depends(get_db)):
    """Find next 5 dates with open slots starting from from_date."""
    suggestions = find_next_free_dates(db, doctor_id, from_date, max_suggestions=5)
    return {"doctor_id": doctor_id, "suggestions": suggestions}


@app.post("/booking/confirm")
def confirm_booking(req: ConfirmBookingRequest, db: Session = Depends(get_db)):
    """Confirm a booking from a suggested alternative date."""
    result = book_appointment(
        db,
        patient_id=req.patient_id,
        doctor_id=req.doctor_id,
        slot_id=req.slot_id,
        chief_complaint=req.chief_complaint,
        department=req.department,
        urgency_level=req.urgency_level,
        visit_type=req.visit_type,
    )
    if not result["success"]:
        raise HTTPException(409, result["error"])
    return result


@app.post("/booking/cancel")
def cancel_booking(req: CancelRequest, db: Session = Depends(get_db)):
    """Cancel an existing appointment."""
    result = cancel_appointment(db, req.appointment_id)
    if not result["success"]:
        raise HTTPException(404, result["error"])
    return result


@app.get("/patient/search")
def search_patients(query: str, db: Session = Depends(get_db)):
    """Search patients by name, phone or ABHA ID."""
    query_lower = query.lower()
    patients = db.query(Patient).filter(
        (Patient.name.ilike(f"%{query_lower}%")) |
        (Patient.phone.ilike(f"%{query_lower}%")) |
        (Patient.abha_id.ilike(f"%{query_lower}%"))
    ).all()
    return {
        "patients": [
            {
                "id": patient.patient_id,
                "name": patient.name,
                "phone": patient.phone,
                "age": patient.age,
                "gender": patient.gender,
                "abhaId": patient.abha_id,
                "lastVisit": patient.last_visit_date.isoformat()[:10] if patient.last_visit_date else None,
                "condition": patient.chronic_conditions or 'N/A',
                "riskLevel": 'medium',
            }
            for patient in patients
        ]
    }


@app.get("/dashboard/metrics")
def dashboard_metrics():
    """Return a basic live metrics summary for the UI."""
    return [
        {"title": "Total Patients", "value": "1,842", "delta": "+5.2%", "trend": "up"},
        {"title": "ICU Occupancy", "value": "87%", "delta": "+1.1%", "trend": "up"},
        {"title": "Emergency Load", "value": "23 active", "delta": "-0.8%", "trend": "down"},
        {"title": "Live Agents", "value": "15", "delta": "+3", "trend": "steady"},
    ]


@app.get("/doctors")
def list_doctors(
    specialization: Optional[str] = None,
    department: Optional[str] = None,
    db: Session = Depends(get_db),
):
    """List all active doctors, optionally filtered."""
    return find_doctor(db, specialization=specialization, department=department)


@app.get("/audit")
def get_audit_log(limit: int = 20, db: Session = Depends(get_db)):
    """View the last N audit log entries."""
    logs = db.query(AuditLog).order_by(AuditLog.timestamp.desc()).limit(limit).all()
    return [
        {
            "log_id": l.log_id,
            "timestamp": l.timestamp.isoformat(),
            "agent": l.agent_name,
            "action": l.action_type,
            "patient_id": l.patient_id,
            "input": l.input_summary,
            "output": l.output_summary,
        }
        for l in logs
    ]


@app.get("/health")
def health():
    return {"status": "ok", "layer": "L1-PatientInteraction", "timestamp": datetime.now().isoformat()}
