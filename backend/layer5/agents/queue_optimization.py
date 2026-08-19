"""
UAHIS Layer 5 — Agent 3: Queue Optimization Agent
══════════════════════════════════════════════════
What it does:
  • Monitors OPD queue lengths in real time (from L4 hospital_state)
  • When one department backs up → RL decides whether to reroute
  • Reroutes patients to equivalent available doctors in other depts
  • Minimizes SYSTEM-WIDE wait, not just local queue
  • Records every decision in queue_decisions table
  • Does NOT reroute emergency patients (handled by L3)

RL model: DQN (Discrete action space — which dept to reroute to)
Decision: made per patient when wait > threshold

Integration:
  Reads: L4 hospital_state for queue lengths + doctor availability
  Reads: L1 appointments for patient dept + doctor assignment
  Writes: L5 queue_decisions + L1 audit_log
  Updates: L1 appointment if reroute accepted
"""

import numpy as np
from datetime import datetime
from sqlalchemy.orm import Session

from layer1.db.models import new_id, AuditLog, Appointment, Doctor
from layer5.db.models import QueueDecision


# ─────────────────────────────────────────────
# LOAD RL MODEL
# ─────────────────────────────────────────────
_queue_model = None

def _get_model():
    global _queue_model
    if _queue_model is None:
        try:
            from layer5.rl.trainer import load_policies
            _queue_model = load_policies().get("queue")
        except Exception:
            _queue_model = None
    return _queue_model


DEPARTMENTS = ["OPD", "General Medicine", "Cardiology", "Orthopaedics", "Paediatrics", "ENT"]

# How long before we consider a queue "backed up"
QUEUE_THRESHOLD_MINS = 30  # if estimated wait > 30 min → consider reroute


# ─────────────────────────────────────────────
# GET QUEUE STATE
# Reads from L4 hospital_state + L1 appointments
# ─────────────────────────────────────────────

def get_current_queue_state(db: Session) -> dict:
    """
    Returns queue lengths and doctor availability per department.
    Reads from L4 hospital_state (latest snapshot) and L1 appointments.
    """
    # Try L4 state first
    queue_state = {}
    try:
        from layer4.agents.state_tracker import get_latest_state
        state = get_latest_state(db)
        queue_state["opd_queue"]       = state.get("opd_queue_len", 0)
        queue_state["emergency_queue"] = state.get("emergency_queue", 0)
        queue_state["doctors_available"] = state.get("doctors_available_count", 3)
    except Exception:
        queue_state = {"opd_queue": 5, "emergency_queue": 0, "doctors_available": 3}

    # Count today's appointments by department
    today = datetime.utcnow().strftime("%Y-%m-%d")
    appts = db.query(Appointment).filter(
        Appointment.appointment_date == today,
        Appointment.status == "confirmed",
    ).all()

    dept_counts = {d: 0 for d in DEPARTMENTS}
    for a in appts:
        dept = a.department or "OPD"
        matched = next((d for d in DEPARTMENTS if d.lower() in dept.lower()), "OPD")
        dept_counts[matched] += 1

    # Doctor counts per dept
    doctor_counts = {}
    for dept in DEPARTMENTS:
        docs = db.query(Doctor).filter(
            Doctor.department.ilike(f"%{dept}%"),
            Doctor.is_active == True,
        ).count()
        doctor_counts[dept] = max(1, docs)

    # Estimated wait = queue / doctors * 15 min per slot
    wait_estimates = {
        dept: round((dept_counts.get(dept, 0) / max(doctor_counts.get(dept, 1), 1)) * 15)
        for dept in DEPARTMENTS
    }

    return {
        "dept_queues":    dept_counts,
        "doctor_counts":  doctor_counts,
        "wait_estimates": wait_estimates,
        "opd_queue":      queue_state.get("opd_queue", dept_counts.get("OPD", 0)),
    }


# ─────────────────────────────────────────────
# BUILD RL OBSERVATION
# ─────────────────────────────────────────────

def _build_queue_obs(queue_state: dict) -> np.ndarray:
    max_q = 25.0
    max_d = 5.0
    now   = datetime.utcnow()

    queues  = queue_state.get("dept_queues", {})
    doctors = queue_state.get("doctor_counts", {})

    return np.array(
        [queues.get(d, 0)  / max_q for d in DEPARTMENTS] +
        [doctors.get(d, 1) / max_d for d in DEPARTMENTS] +
        [now.hour / 23.0, now.weekday() / 6.0],
        dtype=np.float32
    )


# ─────────────────────────────────────────────
# FIND BEST REROUTE DOCTOR
# ─────────────────────────────────────────────

def _find_available_doctor_in_dept(db: Session, target_dept: str, original_doctor_id: str) -> Doctor:
    """Find a different doctor in target dept who has free slots today."""
    today = datetime.utcnow().strftime("%Y-%m-%d")

    doctors = db.query(Doctor).filter(
        Doctor.department.ilike(f"%{target_dept}%"),
        Doctor.is_active == True,
        Doctor.doctor_id != original_doctor_id,
    ).all()

    from layer1.db.models import DoctorSlot
    for doc in doctors:
        free = db.query(DoctorSlot).filter(
            DoctorSlot.doctor_id == doc.doctor_id,
            DoctorSlot.slot_date == today,
            DoctorSlot.is_booked == False,
        ).first()
        if free:
            return doc

    return None


# ─────────────────────────────────────────────
# MAIN: OPTIMIZE QUEUE
# ─────────────────────────────────────────────

def optimize_queue(
    db: Session,
    patient_id: str = None,
    appointment_id: str = None,
    current_wait_mins: float = 0.0,
    force_check: bool = False,
) -> dict:
    """
    Main entry point. Checks if patient should be rerouted to reduce wait.
    Called per patient when they check in or when queue spikes.

    Returns reroute decision — does NOT reroute automatically.
    Patient/staff must confirm via /layer5/queue/confirm-reroute
    """
    # Step 1: Get queue state
    queue_state = get_current_queue_state(db)

    # Step 2: Check if reroute is needed
    opd_wait = queue_state["wait_estimates"].get("OPD", 0)
    if not force_check and current_wait_mins < QUEUE_THRESHOLD_MINS and opd_wait < QUEUE_THRESHOLD_MINS:
        return {
            "reroute_needed": False,
            "current_wait_mins": current_wait_mins,
            "reason": f"Wait time {max(current_wait_mins, opd_wait)} min < threshold {QUEUE_THRESHOLD_MINS} min",
        }

    # Step 3: RL decision
    model = _get_model()
    obs   = _build_queue_obs(queue_state)

    from layer5.rl.trainer import predict_queue_reroute
    action_idx, target_dept = predict_queue_reroute(model, obs)

    if action_idx == 0 or target_dept == "No reroute":
        # RL says no reroute
        db.add(AuditLog(
            log_id=new_id(), agent_name="QueueOptimizationAgent",
            patient_id=patient_id, action_type="no_reroute",
            input_summary=f"appt={appointment_id}, wait={current_wait_mins}",
            output_summary=f"RL decided no reroute. OPD wait={opd_wait} min",
            confidence=0.70,
        ))
        db.commit()
        return {
            "reroute_needed": False,
            "rl_action": "no_reroute",
            "current_wait_mins": current_wait_mins,
        }

    # Step 4: Find available doctor in target dept
    from_doctor_id = None
    if appointment_id:
        appt = db.query(Appointment).filter(
            Appointment.appointment_id == appointment_id
        ).first()
        if appt:
            from_doctor_id = appt.doctor_id

    to_doctor = _find_available_doctor_in_dept(db, target_dept, from_doctor_id or "")

    if not to_doctor:
        return {
            "reroute_needed":  False,
            "reason":          f"No available doctors in {target_dept}",
            "rl_suggested":    target_dept,
        }

    # Step 5: Estimate new wait
    new_wait = queue_state["wait_estimates"].get(target_dept, 15)
    benefit  = max(0.0, current_wait_mins - new_wait)

    # Step 6: Save queue decision
    from_dept = "OPD"
    if appointment_id:
        appt = db.query(Appointment).filter(
            Appointment.appointment_id == appointment_id
        ).first()
        if appt:
            from_dept = appt.department or "OPD"

    decision = QueueDecision(
        decision_id=new_id(),
        patient_id=patient_id,
        appointment_id=appointment_id,
        from_department=from_dept,
        to_department=target_dept,
        from_doctor_id=from_doctor_id,
        to_doctor_id=to_doctor.doctor_id,
        original_wait_mins=current_wait_mins,
        estimated_new_wait=new_wait,
        decision_reason=f"RL reroute: {from_dept} → {target_dept} (saves ~{benefit:.0f} min)",
        rl_confidence=0.72 if model else 0.50,
        system_wide_benefit=benefit,
    )
    db.add(decision)

    db.add(AuditLog(
        log_id=new_id(), agent_name="QueueOptimizationAgent",
        patient_id=patient_id, action_type="reroute_suggested",
        input_summary=f"appt={appointment_id}, current_wait={current_wait_mins}",
        output_summary=(
            f"reroute: {from_dept}→{target_dept} | "
            f"new_wait={new_wait} min | "
            f"benefit={benefit:.0f} min | "
            f"to_doctor={to_doctor.name}"
        ),
        confidence=0.72 if model else 0.50,
    ))
    db.commit()

    return {
        "reroute_needed":      True,
        "decision_id":         decision.decision_id,
        "from_department":     from_dept,
        "to_department":       target_dept,
        "to_doctor_id":        to_doctor.doctor_id,
        "to_doctor_name":      to_doctor.name,
        "current_wait_mins":   current_wait_mins,
        "estimated_new_wait":  new_wait,
        "time_saved_mins":     benefit,
        "model_used":          "RL-DQN" if model else "rule-based",
        "message": (
            f"🔀 Reroute suggested: {from_dept} → {target_dept}\n"
            f"   Doctor: {to_doctor.name}\n"
            f"   Saves ~{benefit:.0f} min wait time.\n"
            f"   Patient confirmation needed."
        ),
        "next_action": f"POST /layer5/queue/confirm-reroute with decision_id={decision.decision_id}",
    }


def confirm_reroute(
    db: Session,
    decision_id: str,
    patient_accepted: bool,
    appointment_id: str = None,
) -> dict:
    """
    Patient/staff confirms or rejects the reroute suggestion.
    If accepted, updates the appointment to the new doctor.
    """
    decision = db.query(QueueDecision).filter(
        QueueDecision.decision_id == decision_id
    ).first()
    if not decision:
        return {"success": False, "error": "Decision not found"}

    decision.patient_accepted = patient_accepted

    if patient_accepted and appointment_id:
        appt = db.query(Appointment).filter(
            Appointment.appointment_id == appointment_id
        ).first()
        if appt and decision.to_doctor_id:
            appt.doctor_id  = decision.to_doctor_id
            appt.department = decision.to_department
            appt.notes      = f"Rerouted from {decision.from_department} by QueueOptimizationAgent"

    db.add(AuditLog(
        log_id=new_id(), agent_name="QueueOptimizationAgent",
        patient_id=decision.patient_id, action_type="reroute_confirmed",
        input_summary=f"decision_id={decision_id}, accepted={patient_accepted}",
        output_summary=f"{'Rerouted' if patient_accepted else 'Patient declined reroute'}",
        human_override=True, confidence=1.0,
    ))
    db.commit()

    return {
        "success":  True,
        "accepted": patient_accepted,
        "message":  "Appointment updated." if patient_accepted else "Patient stays in original queue.",
    }