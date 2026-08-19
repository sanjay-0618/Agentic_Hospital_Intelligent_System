"""
UAHIS Layer 5 — Operations Optimization Pipeline
══════════════════════════════════════════════════
Orchestrates all 3 Layer 5 agents:

  BedAllocationAgent    → assign beds after L3 triage
  StaffSchedulingAgent  → generate tomorrow's shift
  QueueOptimizationAgent → rebalance OPD queues in real time

Integration map:
  Reads from L1: patients, doctors, appointments, doctor_slots
  Reads from L3: triage_events (ESI level, acuity)
  Reads from L4: hospital_state, workflow_tasks
  Writes to L5:  bed_records, bed_assignments, staff_schedules, queue_decisions
  Writes to L1:  audit_log (shared)

Two main workflows:
  1. post_triage_ops(patient_id, triage_id, visit_id)
     → Called AFTER L3 triage completes
     → Assigns bed based on ESI + hospital state
     → Updates L4 task DAG

  2. daily_ops(target_date)
     → Called once per shift (morning/evening)
     → Generates staff schedule for next shift
     → Returns schedule for HR approval
"""

from datetime import datetime, timedelta
from sqlalchemy.orm import Session

from layer1.db.models import Patient, Appointment
from layer5.db.models import create_layer5_tables, seed_beds
from layer5.agents.bed_allocation import assign_bed, get_bed_occupancy_summary
from layer5.agents.staff_scheduling import generate_schedule
from layer5.agents.queue_optimization import optimize_queue, get_current_queue_state


def post_triage_ops(
    db: Session,
    patient_id: str,
    triage_id: str = None,
    visit_id: str = None,
    appointment_id: str = None,
) -> dict:
    """
    Called immediately after L3 triage completes.
    Reads ESI + acuity from triage event → assigns bed.

    Integration:
        l3_result = run_triage(...)
        l5_result = post_triage_ops(
            db,
            patient_id=l3_result['patient_id'],
            triage_id=l3_result['triage_id'],
            visit_id=visit_id,          # from L4 start_visit
            appointment_id=appointment_id,
        )
    """
    print(f"\n  ⚙️  Layer 5 Ops → post-triage for patient {patient_id}")

    # Pull ESI from L3 triage event
    esi_level    = 3
    urgency      = "routine"
    acuity_score = 5.0

    if triage_id:
        try:
            from layer3.db.models import TriageEvent, SessionLocal as Layer3SessionLocal
            with Layer3SessionLocal() as l3db:
                event = l3db.query(TriageEvent).filter(
                    TriageEvent.triage_id == triage_id
                ).first()
            if event:
                esi_level    = event.esi_level or 3
                acuity_score = min(10.0, max(1.0, (event.news2_score or 5.0)))
                # Map ESI to urgency
                if esi_level <= 2:
                    urgency = "emergency"
                elif esi_level == 3:
                    urgency = "urgent"
                else:
                    urgency = "routine"
        except Exception:
            pass

    # Assign bed
    bed_result = assign_bed(
        db,
        patient_id=patient_id,
        urgency_level=urgency,
        esi_level=esi_level,
        appointment_id=appointment_id,
        visit_id=visit_id,
        triage_id=triage_id,
        acuity_score=acuity_score,
    )

    return {
        "success":    bed_result.get("success", False),
        "patient_id": patient_id,
        "triage_id":  triage_id,
        "visit_id":   visit_id,
        "bed_result": bed_result,
        "esi_level":  esi_level,
        "urgency":    urgency,
    }


def daily_ops(
    db: Session,
    target_date: str = None,
    shift_type: str = "morning",
) -> dict:
    """
    Called once per shift to generate staff schedules.
    Also refreshes hospital state and runs queue analysis.

    target_date: defaults to tomorrow (schedule in advance)
    """
    if not target_date:
        target_date = (datetime.utcnow() + timedelta(days=1)).strftime("%Y-%m-%d")

    print(f"\n  ⚙️  Layer 5 Daily Ops → {target_date} {shift_type} shift")

    # Step 1: Refresh hospital state from L4
    try:
        from layer4.agents.state_tracker import compute_hospital_state
        state = compute_hospital_state(db)
        print(f"     Hospital state refreshed: {state.get('summary', '')[:60]}")
    except Exception as e:
        state = {}
        print(f"     Hospital state unavailable: {e}")

    # Step 2: Generate staff schedule
    schedule_result = generate_schedule(db, target_date, shift_type)

    # Step 3: Queue analysis
    queue_state = get_current_queue_state(db)
    overloaded  = {
        dept: data
        for dept, data in queue_state.get("wait_estimates", {}).items()
        if data > 30
    }

    # Step 4: Bed summary
    bed_summary = get_bed_occupancy_summary(db)

    return {
        "success":       True,
        "target_date":   target_date,
        "shift_type":    shift_type,
        "schedule":      schedule_result,
        "queue_analysis": {
            "overloaded_depts": overloaded,
            "total_queue":      sum(queue_state.get("dept_queues", {}).values()),
        },
        "bed_summary":   bed_summary,
        "hospital_state": {
            "occupancy_pct": state.get("occupancy_pct", 0),
            "available_beds": state.get("available_beds", 0),
            "capacity_alert": state.get("capacity_alert", False),
        },
    }


def get_ops_dashboard(db: Session) -> dict:
    """Full Layer 5 operational dashboard — beds + staff + queues."""
    bed_summary  = get_bed_occupancy_summary(db)
    queue_state  = get_current_queue_state(db)

    today = datetime.utcnow().strftime("%Y-%m-%d")
    from layer5.db.models import StaffSchedule, BedAssignment
    active_schedules = db.query(StaffSchedule).filter(
        StaffSchedule.shift_date == today,
        StaffSchedule.status == "active",
    ).count()
    pending_approval = db.query(StaffSchedule).filter(
        StaffSchedule.shift_date == today,
        StaffSchedule.human_approved == False,
    ).count()
    active_assignments = db.query(BedAssignment).filter(
        BedAssignment.discharged_at == None
    ).count()

    return {
        "timestamp": datetime.utcnow().isoformat(),
        "beds": bed_summary,
        "staff": {
            "active_schedules":  active_schedules,
            "pending_hr_approval": pending_approval,
        },
        "queues": {
            "by_department": queue_state.get("dept_queues", {}),
            "wait_estimates": queue_state.get("wait_estimates", {}),
            "overloaded": [
                d for d, w in queue_state.get("wait_estimates", {}).items() if w > 30
            ],
        },
        "active_bed_assignments": active_assignments,
    }