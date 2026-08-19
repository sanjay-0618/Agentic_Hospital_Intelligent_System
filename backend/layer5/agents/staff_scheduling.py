"""
UAHIS Layer 5 — Agent 2: Staff Scheduling Agent
═════════════════════════════════════════════════
What it does:
  • Reads doctor availability from L1 (doctor_slots table)
  • Reads predicted patient demand from L4 hospital_state
  • Uses PPO to generate optimal shift assignments
  • Predicts load per shift using historical appointment patterns
  • Outputs staff_schedules rows (HR must approve before live)
  • Exports schedule to HR system (stub for MVP)

RL state: predicted demand per dept + current staff + fatigue
RL action: for each dept — reduce/keep/add one doctor

Human-in-loop: HR must set human_approved=True on schedules
Safety: ICU and ED departments can NEVER be reduced below 1 doctor
"""

import numpy as np
from datetime import datetime, timedelta
from sqlalchemy.orm import Session

from layer1.db.models import new_id, AuditLog, Doctor, DoctorSlot, Appointment
from layer5.db.models import StaffSchedule


# ─────────────────────────────────────────────
# LOAD RL MODEL
# ─────────────────────────────────────────────
_staff_model = None

def _get_model():
    global _staff_model
    if _staff_model is None:
        try:
            from layer5.rl.trainer import load_policies
            _staff_model = load_policies().get("staff")
        except Exception:
            _staff_model = None
    return _staff_model


DEPARTMENTS = ["OPD", "ED", "ICU", "Cardiology", "Orthopaedics", "Paediatrics"]

SHIFT_DEFINITIONS = {
    "morning": {"start": "08:00", "end": "14:00"},
    "evening": {"start": "14:00", "end": "20:00"},
    "night":   {"start": "20:00", "end": "08:00"},
}


# ─────────────────────────────────────────────
# DEMAND PREDICTION
# Reads historical appointment patterns from L1
# ─────────────────────────────────────────────

def predict_demand(db: Session, target_date: str, shift_type: str) -> dict:
    """
    Predicts patient demand per department for a given shift.
    Uses last 4 same-weekdays as baseline.
    """
    target_dt = datetime.strptime(target_date, "%Y-%m-%d")

    # Look at same weekday in last 4 weeks
    historical_dates = [
        (target_dt - timedelta(weeks=w)).strftime("%Y-%m-%d")
        for w in range(1, 5)
    ]

    dept_counts = {d: 0 for d in DEPARTMENTS}
    samples = 0

    for hist_date in historical_dates:
        appts = db.query(Appointment).filter(
            Appointment.appointment_date == hist_date
        ).all()
        if appts:
            samples += 1
            for a in appts:
                dept = a.department or "OPD"
                matched = next((d for d in DEPARTMENTS if d.lower() in dept.lower()), "OPD")
                dept_counts[matched] += 1

    if samples == 0:
        # No history — use defaults
        return {"OPD": 20, "ED": 8, "ICU": 4, "Cardiology": 6, "Orthopaedics": 5, "Paediatrics": 5}

    # Normalize per shift (morning = 60%, evening = 35%, night = 5%)
    shift_factor = {"morning": 0.60, "evening": 0.35, "night": 0.05}
    factor = shift_factor.get(shift_type, 0.33)

    return {
        dept: max(1, int((count / samples) * factor))
        for dept, count in dept_counts.items()
    }


# ─────────────────────────────────────────────
# DOCTOR AVAILABILITY FROM L1
# ─────────────────────────────────────────────

def get_available_doctors_for_shift(
    db: Session, target_date: str, shift_type: str
) -> dict:
    """
    Reads L1's doctor_slots to find which doctors are scheduled on this date.
    Returns {department: [doctor_ids]}
    """
    shift_hours = {
        "morning": range(8, 14),
        "evening": range(14, 20),
        "night":   list(range(20, 24)) + list(range(0, 8)),
    }
    hours = shift_hours.get(shift_type, range(8, 14))
    hour_strings = [f"{h:02d}:00" for h in hours]

    slots = db.query(DoctorSlot).filter(
        DoctorSlot.slot_date == target_date,
        DoctorSlot.is_blocked == False,
    ).all()

    # Filter to slots in this shift's hours
    relevant_slots = [
        s for s in slots
        if any(s.slot_time.startswith(h[:2]) for h in hour_strings)
    ]

    # Group by doctor → department
    doc_ids = list(set(s.doctor_id for s in relevant_slots))
    dept_to_docs = {d: [] for d in DEPARTMENTS}

    for doc_id in doc_ids:
        doctor = db.query(Doctor).filter(Doctor.doctor_id == doc_id).first()
        if doctor and doctor.is_active:
            dept = doctor.department or "OPD"
            matched = next((d for d in DEPARTMENTS if d.lower() in dept.lower()), "OPD")
            dept_to_docs[matched].append(doc_id)

    return dept_to_docs


# ─────────────────────────────────────────────
# BUILD RL OBS
# ─────────────────────────────────────────────

def _build_staff_obs(demand: dict, staff_counts: dict, fatigue: dict) -> np.ndarray:
    max_demand = 20.0
    max_staff  = 6.0
    now = datetime.utcnow()
    return np.array(
        [demand.get(d, 0) / max_demand for d in DEPARTMENTS] +
        [staff_counts.get(d, 1) / max_staff for d in DEPARTMENTS] +
        [
            now.hour / 23.0,
            now.weekday() / 6.0,
            np.mean(list(fatigue.values())) if fatigue else 0.3,
            1.0 if demand.get("ED", 0) > 6 else 0.0,
        ],
        dtype=np.float32
    )


# ─────────────────────────────────────────────
# MAIN: GENERATE SCHEDULE
# ─────────────────────────────────────────────

def generate_schedule(
    db: Session,
    target_date: str,
    shift_type: str = "morning",
) -> dict:
    """
    Generates staff schedule for a given date + shift using RL.
    Saves schedule rows to staff_schedules table.
    HR must approve before going live.
    """
    print(f"  👩‍⚕️  StaffSchedulingAgent → generating {shift_type} shift for {target_date}")

    # Step 1: Predict demand
    demand = predict_demand(db, target_date, shift_type)

    # Step 2: Available doctors from L1
    available = get_available_doctors_for_shift(db, target_date, shift_type)
    staff_counts = {d: len(docs) for d, docs in available.items()}

    # Step 3: Estimate fatigue (simplified — random for MVP, real = track hrs worked)
    import random
    fatigue = {d: random.uniform(0.2, 0.6) for d in DEPARTMENTS}

    # Step 4: RL decision
    model = _get_model()
    obs   = _build_staff_obs(demand, staff_counts, fatigue)

    if model:
        action, _ = model.predict(obs, deterministic=True)
    else:
        # Rule-based fallback: keep current staff
        action = [1] * len(DEPARTMENTS)  # 1=keep

    ACTION_MAP = {0: "reduce", 1: "keep", 2: "add"}

    # Step 5: Apply actions + safety constraints
    shift_def = SHIFT_DEFINITIONS.get(shift_type, SHIFT_DEFINITIONS["morning"])
    schedules_created = []
    coverage_report   = {}

    for i, dept in enumerate(DEPARTMENTS):
        act         = int(action[i]) if hasattr(action, '__iter__') else 1
        doc_list    = available.get(dept, [])
        current_n   = len(doc_list)
        dept_demand = demand.get(dept, 3)

        # Safety: ICU and ED cannot go below 1
        if dept in ("ICU", "ED") and act == 0 and current_n <= 1:
            act = 1  # override: keep

        # Determine final count
        final_n = max(1, current_n + (act - 1))  # reduce=-1, keep=0, add=+1

        # Coverage metric
        coverage = (final_n / max(dept_demand, 1)) * 100
        coverage_report[dept] = {
            "demand":   dept_demand,
            "staff":    final_n,
            "coverage": round(coverage, 1),
            "action":   ACTION_MAP.get(act, "keep"),
        }

        # Create schedule row for each doctor in dept
        for doc_id in doc_list[:final_n]:
            doctor = db.query(Doctor).filter(Doctor.doctor_id == doc_id).first()
            if not doctor:
                continue

            schedule = StaffSchedule(
                schedule_id=new_id(),
                doctor_id=doc_id,
                doctor_name=doctor.name,
                department=dept,
                specialization=doctor.specialization,
                shift_date=target_date,
                shift_type=shift_type,
                shift_start=shift_def["start"],
                shift_end=shift_def["end"],
                predicted_load=dept_demand,
                fatigue_score=fatigue.get(dept, 0.3),
                demand_coverage_pct=coverage,
                status="scheduled",
                rl_confidence=0.78 if model else 0.55,
                human_approved=False,  # HR must approve
            )
            db.add(schedule)
            schedules_created.append({
                "doctor": doctor.name,
                "dept":   dept,
                "shift":  shift_type,
                "coverage": round(coverage, 1),
            })

    db.add(AuditLog(
        log_id=new_id(), agent_name="StaffSchedulingAgent",
        action_type="schedule_generated",
        input_summary=f"date={target_date}, shift={shift_type}",
        output_summary=(
            f"schedules={len(schedules_created)} | "
            f"depts={len(coverage_report)} | "
            f"model={'RL' if model else 'rule-based'} | "
            f"avg_coverage={round(sum(v['coverage'] for v in coverage_report.values()) / max(len(coverage_report), 1), 1)}%"
        ),
        confidence=0.78 if model else 0.55,
    ))
    db.commit()

    print(f"     ✅ {len(schedules_created)} schedules created | ⚠️ Awaiting HR approval")

    return {
        "success":           True,
        "target_date":       target_date,
        "shift_type":        shift_type,
        "schedules_created": len(schedules_created),
        "coverage_report":   coverage_report,
        "model_used":        "RL-PPO" if model else "rule-based",
        "human_approved":    False,
        "next_action":       "HR must approve schedules via POST /layer5/schedule/approve",
        "schedules":         schedules_created,
    }


def approve_schedule(db: Session, shift_date: str, shift_type: str, approved_by: str = "HR") -> dict:
    """HR approves a generated schedule. Required before it goes live."""
    schedules = db.query(StaffSchedule).filter(
        StaffSchedule.shift_date == shift_date,
        StaffSchedule.shift_type == shift_type,
        StaffSchedule.human_approved == False,
    ).all()

    if not schedules:
        return {"success": False, "error": "No pending schedules found for this date/shift."}

    for s in schedules:
        s.human_approved = True
        s.status = "active"

    db.add(AuditLog(
        log_id=new_id(), agent_name="StaffSchedulingAgent",
        action_type="schedule_approved",
        input_summary=f"date={shift_date}, shift={shift_type}",
        output_summary=f"{len(schedules)} schedules approved by {approved_by}",
        human_override=True, confidence=1.0,
    ))
    db.commit()

    return {
        "success":   True,
        "approved":  len(schedules),
        "date":      shift_date,
        "shift":     shift_type,
        "approved_by": approved_by,
    }