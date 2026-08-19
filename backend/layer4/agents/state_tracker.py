"""
UAHIS Layer 4 — Agent 1: State Tracker Agent
═════════════════════════════════════════════
What it does:
  • Maintains a real-time snapshot of the entire hospital state
  • Reads from ALL previous layer tables (appointments, notes, tasks)
  • Writes a new HospitalState row every 30 seconds (or on-demand)
  • All RL agents (L3 triage, L5 beds/staff) READ from this state
  • Raises capacity_alert when beds > 85% full
  • Raises surge_mode when emergency queue > threshold

This is the "single source of truth" for the whole hospital.
No LLM needed — pure DB aggregation.
"""

from datetime import datetime
from sqlalchemy.orm import Session
from sqlalchemy import func

from layer1.db.models import (
    new_id, AuditLog, Appointment, Doctor, DoctorSlot, Patient
)
from layer2.db.models import ClinicalNote
from layer4.db.models import HospitalState, WorkflowTask


def compute_hospital_state(db: Session) -> dict:
    """
    Reads all layer tables and computes the current hospital state.
    Returns a dict — also saves a HospitalState row to DB.
    """
    now = datetime.utcnow()
    today = now.strftime("%Y-%m-%d")

    # ── Appointments today ──────────────────────────────────
    todays_appts = (
        db.query(Appointment)
        .filter(Appointment.appointment_date == today)
        .all()
    )
    active_visits = sum(1 for a in todays_appts if a.status == "confirmed")

    # ── Tasks ───────────────────────────────────────────────
    pending_tasks = (
        db.query(WorkflowTask)
        .filter(WorkflowTask.status == "pending")
        .count()
    )
    blocked_tasks = (
        db.query(WorkflowTask)
        .filter(WorkflowTask.status == "blocked")
        .count()
    )
    in_progress_tasks = (
        db.query(WorkflowTask)
        .filter(WorkflowTask.status == "in_progress")
        .count()
    )

    # ── Queue lengths by department ─────────────────────────
    opd_queue = sum(
        1 for a in todays_appts
        if a.department in ("OPD", "General Medicine") and a.status == "confirmed"
    )
    emergency_queue = sum(
        1 for a in todays_appts
        if a.urgency_level == "emergency" and a.status == "confirmed"
    )
    lab_queue = (
        db.query(WorkflowTask)
        .filter(
            WorkflowTask.task_type == "lab_order",
            WorkflowTask.status.in_(["pending", "in_progress"])
        )
        .count()
    )

    # ── Bed occupancy (simulated for MVP) ───────────────────
    # In production: read from bed management system / EHR
    total_beds   = 100
    icu_total    = 10
    # Estimate: each confirmed appointment = 0.3 beds (outpatient ratio)
    # Emergency urgency = higher bed usage
    estimated_occupied = min(
        total_beds - 1,
        int(active_visits * 0.35) + (emergency_queue * 2)
    )
    icu_occupied = min(icu_total - 1, emergency_queue)
    available_beds = total_beds - estimated_occupied

    # ── Doctors on duty ─────────────────────────────────────
    all_doctors = db.query(Doctor).filter(Doctor.is_active == True).all()
    on_duty_ids = []
    available_ids = []

    for doc in all_doctors:
        # Check if they have any slots today (proxy for being on duty)
        has_slot_today = (
            db.query(DoctorSlot)
            .filter(
                DoctorSlot.doctor_id == doc.doctor_id,
                DoctorSlot.slot_date == today,
            )
            .first()
        )
        if has_slot_today:
            on_duty_ids.append(doc.doctor_id)
            # Available = has at least one free slot today
            free_today = (
                db.query(DoctorSlot)
                .filter(
                    DoctorSlot.doctor_id == doc.doctor_id,
                    DoctorSlot.slot_date == today,
                    DoctorSlot.is_booked == False,
                )
                .first()
            )
            if free_today:
                available_ids.append(doc.doctor_id)

    # ── Alerts ──────────────────────────────────────────────
    occupancy_pct    = (estimated_occupied / total_beds) * 100
    capacity_alert   = occupancy_pct >= 85
    surge_mode       = emergency_queue >= 5

    state_data = {
        "snapshot_at":      now,
        "total_beds":       total_beds,
        "occupied_beds":    estimated_occupied,
        "available_beds":   available_beds,
        "icu_total":        icu_total,
        "icu_occupied":     icu_occupied,
        "opd_queue_len":    opd_queue,
        "emergency_queue":  emergency_queue,
        "lab_queue":        lab_queue,
        "pharmacy_queue":   0,  # placeholder till pharmacy module
        "active_visits":    active_visits,
        "pending_tasks":    pending_tasks,
        "blocked_tasks":    blocked_tasks,
        "doctors_on_duty":  ",".join(on_duty_ids),
        "doctors_available":  ",".join(available_ids),
        "capacity_alert":   capacity_alert,
        "surge_mode":       surge_mode,
    }

    # Save snapshot
    snapshot = HospitalState(state_id=new_id(), **state_data)
    db.add(snapshot)

    # Audit
    db.add(AuditLog(
        log_id=new_id(),
        agent_name="StateTrackerAgent",
        action_type="hospital_state_snapshot",
        input_summary=f"snapshot_at={today} {now.strftime('%H:%M')}",
        output_summary=(
            f"beds={estimated_occupied}/{total_beds} "
            f"({occupancy_pct:.0f}%) | "
            f"active={active_visits} | "
            f"tasks_pending={pending_tasks} | "
            f"alert={capacity_alert}"
        ),
        confidence=1.0,
    ))
    db.commit()

    return {
        **state_data,
        "state_id": snapshot.state_id,
        "occupancy_pct": round(occupancy_pct, 1),
        "doctors_on_duty_count": len(on_duty_ids),
        "doctors_available_count": len(available_ids),
        "summary": (
            f"🏥 Hospital State @ {now.strftime('%H:%M')} — "
            f"Beds: {estimated_occupied}/{total_beds} ({occupancy_pct:.0f}%) | "
            f"Active visits: {active_visits} | "
            f"OPD queue: {opd_queue} | "
            f"Emergency: {emergency_queue} | "
            f"Tasks: {pending_tasks} pending, {blocked_tasks} blocked"
            + (" | ⚠️ CAPACITY ALERT" if capacity_alert else "")
            + (" | 🚨 SURGE MODE" if surge_mode else "")
        ),
    }


def get_latest_state(db: Session) -> dict:
    """Returns the most recent hospital state snapshot."""
    latest = (
        db.query(HospitalState)
        .order_by(HospitalState.snapshot_at.desc())
        .first()
    )
    if not latest:
        # If no state exists, compute one (for production use)
        return compute_hospital_state(db)

    # Return existing state data
    return {
        "state_id":           latest.state_id,
        "snapshot_at":        latest.snapshot_at.isoformat(),
        "total_beds":         latest.total_beds,
        "occupied_beds":      latest.occupied_beds,
        "available_beds":     latest.available_beds,
        "icu_total":          latest.icu_total,
        "icu_occupied":       latest.icu_occupied,
        "opd_queue_len":      latest.opd_queue_len,
        "emergency_queue":    latest.emergency_queue,
        "lab_queue":          latest.lab_queue,
        "active_visits":      latest.active_visits,
        "pending_tasks":      latest.pending_tasks,
        "blocked_tasks":      latest.blocked_tasks,
        "doctors_on_duty":    latest.doctors_on_duty,
        "doctors_available":  latest.doctors_available,
        "capacity_alert":     latest.capacity_alert,
        "surge_mode":         latest.surge_mode,
        "occupancy_pct":      round((latest.occupied_beds / max(latest.total_beds, 1)) * 100, 1),
        "pharmacy_queue":     latest.pharmacy_queue or 0,
        "doctors_on_duty_count": len(latest.doctors_on_duty.split(',')) if latest.doctors_on_duty else 0,
        "doctors_available_count": len(latest.doctors_available.split(',')) if latest.doctors_available else 0,
        "summary": (
            f"🏥 Hospital State @ {latest.snapshot_at.strftime('%H:%M')} — "
            f"Beds: {latest.occupied_beds}/{latest.total_beds} ({round(latest.occupied_beds/latest.total_beds*100, 1)}%) | "
            f"Active visits: {latest.active_visits} | "
            f"OPD queue: {latest.opd_queue_len} | "
            f"Emergency: {latest.emergency_queue} | "
            f"Tasks: {latest.pending_tasks} pending, {latest.blocked_tasks} blocked"
            + (" | ⚠️ CAPACITY ALERT" if latest.capacity_alert else "")
            + (" | 🚨 SURGE MODE" if latest.surge_mode else "")
        ),
    }


def seed_hospital_state(db: Session):
    """
    Initialize hospital state with realistic baseline data.
    Safe to call multiple times — only seeds if table is empty.
    """
    from layer1.db.models import new_id

    # Check if already seeded
    existing = db.query(HospitalState).first()
    if existing:
        return  # already seeded

    # Create baseline hospital state (typical busy hospital)
    baseline_state = HospitalState(
        state_id=new_id(),
        snapshot_at=datetime.utcnow(),
        total_beds=100,
        occupied_beds=35,      # 35% occupancy
        available_beds=65,
        icu_total=10,
        icu_occupied=5,        # 5 ICU beds occupied
        opd_queue_len=8,       # 8 people waiting in OPD
        emergency_queue=3,     # 3 emergency cases
        lab_queue=2,           # 2 lab orders pending
        pharmacy_queue=1,      # 1 pharmacy order
        active_visits=12,      # 12 active patient visits
        pending_tasks=15,      # 15 tasks pending
        blocked_tasks=2,       # 2 tasks blocked
        doctors_on_duty="doc1,doc2,doc3,doc4",  # 4 doctors on duty
        doctors_available="doc1,doc2,doc3",     # 3 available
        capacity_alert=False,  # Not at alert level yet
        surge_mode=False,      # No surge
    )
    db.add(baseline_state)

    # Audit log
    db.add(AuditLog(
        log_id=new_id(),
        agent_name="StateTrackerAgent",
        action_type="hospital_state_seeded",
        input_summary="baseline_hospital_state",
        output_summary=f"beds={baseline_state.occupied_beds}/{baseline_state.total_beds} ({round(baseline_state.occupied_beds/baseline_state.total_beds*100, 1)}%) | active={baseline_state.active_visits} | tasks_pending={baseline_state.pending_tasks}",
        confidence=1.0,
    ))

    db.commit()
    print(f"✅ Layer 4: Seeded baseline hospital state (35% occupancy, 12 active visits, 15 pending tasks).")