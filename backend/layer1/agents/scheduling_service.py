"""
UAHIS Layer 1 — Scheduling Service
Pure DB logic. No LLM here — agents call this.

Functions:
  check_patient_history()   → returning vs new, visit count, conditions
  get_available_slots()     → free slots for a doctor on a date
  find_next_free_dates()    → if today is full, suggest next N dates with openings
  book_appointment()        → atomically marks slot as booked + creates appointment row
  cancel_appointment()      → frees slot + updates appointment
"""

from datetime import datetime, timedelta
from typing import Optional
from sqlalchemy.orm import Session
from layer1.db.models import Patient, Doctor, DoctorSlot, Appointment, AuditLog, new_id


# ─────────────────────────────────────────────
# PATIENT LOOKUP
# ─────────────────────────────────────────────

def check_patient_history(db: Session, phone: str = None, abha_id: str = None, name: str = None) -> dict:
    """
    Returns patient record + visit history context.
    Checks by phone (most reliable) > abha_id > name.
    Returns is_returning flag, total_visits, chronic_conditions, last visit.
    """
    patient = None

    if phone:
        patient = db.query(Patient).filter(Patient.phone == phone).first()
    if not patient and abha_id:
        patient = db.query(Patient).filter(Patient.abha_id == abha_id).first()
    if not patient and name:
        # fuzzy-ish: case-insensitive contains
        patient = db.query(Patient).filter(Patient.name.ilike(f"%{name}%")).first()

    if not patient:
        return {
            "found": False,
            "is_returning": False,
            "patient_id": None,
            "message": "New patient — no prior records found.",
            "total_visits": 0,
            "chronic_conditions": [],
            "known_allergies": [],
            "last_visit_date": None,
            "suggested_visit_type": "new",
        }

    last_appt = (
        db.query(Appointment)
        .filter(Appointment.patient_id == patient.patient_id)
        .order_by(Appointment.booked_at.desc())
        .first()
    )

    return {
        "found": True,
        "is_returning": True,
        "patient_id": patient.patient_id,
        "name": patient.name,
        "age": patient.age,
        "gender": patient.gender,
        "blood_group": patient.blood_group,
        "language": patient.language,
        "total_visits": patient.total_visits,
        "chronic_conditions": [c.strip() for c in (patient.chronic_conditions or "").split(",") if c.strip()],
        "known_allergies": [a.strip() for a in (patient.known_allergies or "").split(",") if a.strip()],
        "last_visit_date": patient.last_visit_date.strftime("%Y-%m-%d") if patient.last_visit_date else None,
        "last_department": last_appt.department if last_appt else None,
        "suggested_visit_type": "follow_up" if patient.total_visits > 0 else "new",
        "message": f"Returning patient — {patient.total_visits} prior visits. Last visit: {patient.last_visit_date.strftime('%d %b %Y') if patient.last_visit_date else 'unknown'}.",
    }


# ─────────────────────────────────────────────
# DOCTOR LOOKUP
# ─────────────────────────────────────────────

def find_doctor(db: Session, specialization: str = None, department: str = None, name: str = None) -> list[dict]:
    """Returns matching doctors as dicts."""
    q = db.query(Doctor).filter(Doctor.is_active == True)
    if specialization:
        q = q.filter(Doctor.specialization.ilike(f"%{specialization}%"))
    if department:
        q = q.filter(Doctor.department.ilike(f"%{department}%"))
    if name:
        q = q.filter(Doctor.name.ilike(f"%{name}%"))

    return [
        {
            "doctor_id": d.doctor_id,
            "name": d.name,
            "specialization": d.specialization,
            "department": d.department,
            "languages": d.languages,
            "consultation_fee": d.consultation_fee,
        }
        for d in q.all()
    ]


# ─────────────────────────────────────────────
# AVAILABILITY CHECK
# ─────────────────────────────────────────────

def get_available_slots(db: Session, doctor_id: str, date: str) -> list[dict]:
    """
    Returns all free (not booked, not blocked) slots for a doctor on a given date.
    date format: "YYYY-MM-DD"
    """
    slots = (
        db.query(DoctorSlot)
        .filter(
            DoctorSlot.doctor_id == doctor_id,
            DoctorSlot.slot_date == date,
            DoctorSlot.is_booked == False,
            DoctorSlot.is_blocked == False,
        )
        .order_by(DoctorSlot.slot_time)
        .all()
    )
    return [{"slot_id": s.slot_id, "time": s.slot_time, "date": s.slot_date} for s in slots]


def find_next_free_dates(db: Session, doctor_id: str, from_date: str, max_suggestions: int = 5) -> list[dict]:
    """
    If requested date is fully booked, find next N dates that have ≥1 free slot.
    Returns list of {date, free_slot_count, earliest_slot}.
    """
    from_dt = datetime.strptime(from_date, "%Y-%m-%d")
    suggestions = []
    checked = 0

    while len(suggestions) < max_suggestions and checked < 30:
        checked += 1
        check_dt = from_dt + timedelta(days=checked)
        if check_dt.weekday() == 6:  # skip Sunday
            continue
        check_date = check_dt.strftime("%Y-%m-%d")
        free = get_available_slots(db, doctor_id, check_date)
        if free:
            suggestions.append({
                "date": check_date,
                "day_name": check_dt.strftime("%A, %d %b %Y"),
                "free_slot_count": len(free),
                "earliest_slot": free[0]["time"],
                "latest_slot": free[-1]["time"],
            })

    return suggestions


# ─────────────────────────────────────────────
# BOOKING
# ─────────────────────────────────────────────

def book_appointment(
    db: Session,
    patient_id: str,
    doctor_id: str,
    slot_id: str,
    chief_complaint: str,
    department: str,
    urgency_level: str = "routine",
    visit_type: str = "new",
    notes: str = "",
) -> dict:
    """
    Atomically:
      1. Marks slot as booked
      2. Creates appointment row
      3. Updates patient visit count + last_visit_date
    Returns appointment confirmation dict.
    """
    # Guard: slot still free?
    slot = db.query(DoctorSlot).filter(DoctorSlot.slot_id == slot_id).first()
    if not slot:
        return {"success": False, "error": "Slot not found."}
    if slot.is_booked:
        return {"success": False, "error": "Slot was just taken. Please choose another."}

    doctor = db.query(Doctor).filter(Doctor.doctor_id == doctor_id).first()
    patient = db.query(Patient).filter(Patient.patient_id == patient_id).first()

    # Mark slot booked
    slot.is_booked = True

    # Create appointment
    appt = Appointment(
        appointment_id=new_id(),
        patient_id=patient_id,
        doctor_id=doctor_id,
        slot_id=slot_id,
        appointment_date=slot.slot_date,
        appointment_time=slot.slot_time,
        department=department,
        chief_complaint=chief_complaint,
        status="confirmed",
        visit_type=visit_type,
        urgency_level=urgency_level,
        notes=notes,
    )
    db.add(appt)

    # Update patient record
    if patient:
        patient.total_visits = (patient.total_visits or 0) + 1
        patient.last_visit_date = datetime.utcnow()
        patient.is_returning = True

    db.commit()
    db.refresh(appt)

    return {
        "success": True,
        "appointment_id": appt.appointment_id,
        "patient_name": patient.name if patient else "Unknown",
        "doctor_name": doctor.name if doctor else "Unknown",
        "doctor_specialization": doctor.specialization if doctor else "",
        "department": department,
        "date": slot.slot_date,
        "time": slot.slot_time,
        "visit_type": visit_type,
        "urgency_level": urgency_level,
        "chief_complaint": chief_complaint,
        "consultation_fee": doctor.consultation_fee if doctor else 0,
        "status": "confirmed",
        "confirmation_message": (
            f"✅ Appointment confirmed!\n"
            f"Patient: {patient.name if patient else 'Unknown'}\n"
            f"Doctor: {doctor.name if doctor else 'Unknown'} ({doctor.specialization if doctor else ''})\n"
            f"Date & Time: {slot.slot_date} at {slot.slot_time}\n"
            f"Appointment ID: {appt.appointment_id}\n"
            f"Fee: ₹{doctor.consultation_fee if doctor else 0}"
        ),
    }


def cancel_appointment(db: Session, appointment_id: str) -> dict:
    """Cancels appointment and frees the slot."""
    appt = db.query(Appointment).filter(Appointment.appointment_id == appointment_id).first()
    if not appt:
        return {"success": False, "error": "Appointment not found."}

    slot = db.query(DoctorSlot).filter(DoctorSlot.slot_id == appt.slot_id).first()
    if slot:
        slot.is_booked = False

    appt.status = "cancelled"
    db.commit()

    return {"success": True, "message": f"Appointment {appointment_id} cancelled and slot freed."}


# ─────────────────────────────────────────────
# REGISTER NEW PATIENT
# ─────────────────────────────────────────────

def register_patient(db: Session, name: str, age: int, gender: str, phone: str,
                     language: str = "english", blood_group: str = None,
                     known_allergies: str = None, chronic_conditions: str = None,
                     abha_id: str = None) -> Patient:
    """Creates a new patient record."""
    patient = Patient(
        patient_id=new_id(),
        name=name, age=age, gender=gender, phone=phone,
        language=language, blood_group=blood_group,
        known_allergies=known_allergies,
        chronic_conditions=chronic_conditions,
        abha_id=abha_id,
        is_returning=False,
        total_visits=0,
    )
    db.add(patient)
    db.commit()
    db.refresh(patient)
    return patient


# ─────────────────────────────────────────────
# AUDIT HELPER
# ─────────────────────────────────────────────

def log_action(db: Session, agent_name: str, action_type: str,
               input_summary: str, output_summary: str,
               patient_id: str = None, confidence: float = None):
    entry = AuditLog(
        log_id=new_id(),
        agent_name=agent_name,
        patient_id=patient_id,
        action_type=action_type,
        input_summary=input_summary[:500],
        output_summary=output_summary[:500],
        confidence=confidence,
    )
    db.add(entry)
    db.commit()
