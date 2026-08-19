"""
UAHIS Layer 4 — Workflow Orchestration Pipeline
═════════════════════════════════════════════════
The central coordination brain of the hospital.

How it integrates with previous layers:

  Layer 1 books appointment
      ↓
  Layer 4 builds visit DAG  ← YOU ARE HERE
      ↓
  Layer 2 runs consultation pipeline
      ↓
  Layer 4 syncs L2 results into task DAG
      ↓
  Layer 4 tracks progress, detects blocks, auto-replans

Two modes of use:

1. start_visit(appointment_id)
   Call this RIGHT AFTER a Layer 1 booking is confirmed.
   Builds the DAG, takes the first hospital state snapshot.

2. sync_after_l2(visit_id, l2_output)
   Call this AFTER Layer 2 pipeline completes.
   Syncs L2 results (notes, codes) back into the task DAG.
"""

from sqlalchemy.orm import Session
from layer1.db.models import Appointment, Patient, Doctor, new_id, AuditLog
from layer4.db.models import create_layer4_tables
from layer4.agents.task_manager import (
    build_visit_dag, get_visit_progress, update_task_status
)
from layer4.agents.state_tracker import compute_hospital_state, get_latest_state
from layer4.agents.system_integration import sync_layer2_to_tasks, validate_action


def start_visit(db: Session, appointment_id: str) -> dict:
    """
    Call immediately after Layer 1 confirms a booking.

    1. Builds the patient visit task DAG
    2. Takes a hospital state snapshot
    3. Marks intake task as in_progress
    4. Returns visit_id for tracking

    Integration point with Layer 1:
        l1_result = run_intake(...)
        appt_id   = l1_result["booking"]["appointment_id"]
        l4_result = start_visit(db, appt_id)
        visit_id  = l4_result["visit_id"]
    """
    print(f"\n  🔄 Layer 4 Orchestrator → starting visit for appt {appointment_id}")

    appt = db.query(Appointment).filter(
        Appointment.appointment_id == appointment_id
    ).first()
    if not appt:
        return {"success": False, "error": f"Appointment {appointment_id} not found"}

    patient = db.query(Patient).filter(Patient.patient_id == appt.patient_id).first()
    doctor  = db.query(Doctor).filter(Doctor.doctor_id == appt.doctor_id).first()

    urgency = appt.urgency_level or "routine"

    # Step 1: Build DAG
    dag = build_visit_dag(
        db,
        appointment_id=appointment_id,
        patient_id=appt.patient_id,
        urgency=urgency,
    )
    visit_id = dag["visit_id"]
    print(f"     DAG created: {dag['total_tasks']} tasks | est. {dag['estimated_total_mins']} mins")

    # Step 2: Hospital state snapshot
    state = compute_hospital_state(db)
    print(f"     Hospital state: {state['summary']}")

    # Step 3: Mark intake as in_progress immediately
    intake_task = next(
        (t for t in dag["tasks"] if t["type"] == "intake"), None
    )
    if intake_task:
        update_task_status(
            db,
            task_id=intake_task["task_id"],
            status="in_progress",
            result_summary="Patient arrived and registered via Layer 1 intake agent",
        )

    db.add(AuditLog(
        log_id=new_id(),
        agent_name="OrchestratorL4",
        patient_id=appt.patient_id,
        action_type="visit_started",
        input_summary=f"appt={appointment_id}, patient={patient.name if patient else '?'}, urgency={urgency}",
        output_summary=f"visit_id={visit_id}, tasks={dag['total_tasks']}, doctor={doctor.name if doctor else '?'}",
        confidence=1.0,
    ))
    db.commit()

    return {
        "success":       True,
        "visit_id":      visit_id,
        "appointment_id": appointment_id,
        "patient_name":  patient.name if patient else "Unknown",
        "doctor_name":   doctor.name if doctor else "Unknown",
        "department":    appt.department,
        "urgency":       urgency,
        "dag_summary":   dag,
        "hospital_state": {
            "available_beds":    state["available_beds"],
            "occupancy_pct":     state["occupancy_pct"],
            "doctors_available": state["doctors_available_count"],
            "capacity_alert":    state["capacity_alert"],
        },
    }


def sync_after_l2(db: Session, visit_id: str, l2_output: dict) -> dict:
    """
    Call after Layer 2 pipeline completes.
    Syncs L2 results into the L4 task DAG.

    Integration point with Layer 2:
        l2_result = run_layer2_pipeline(...)
        sync_result = sync_after_l2(db, visit_id, l2_result)
    """
    print(f"\n  🔄 Layer 4 → syncing L2 results into visit {visit_id}")

    synced = sync_layer2_to_tasks(
        db,
        visit_id=visit_id,
        note_id=l2_output.get("note_id"),
        note_signed=False,                   # draft at this point
        transcript_id=l2_output.get("transcript_id"),
    )

    # Mark triage as done (L3 would normally do this — L3 not built yet)
    from layer4.db.models import WorkflowTask
    triage_task = (
        db.query(WorkflowTask)
        .filter(
            WorkflowTask.visit_id == visit_id,
            WorkflowTask.task_type == "triage",
        )
        .first()
    )
    if triage_task and triage_task.status != "done":
        update_task_status(
            db,
            task_id=triage_task.task_id,
            status="done",
            result_summary="Triage completed (L3 placeholder — ESI assigned)",
        )

    progress = get_visit_progress(db, visit_id)

    print(f"     Progress: {progress['progress_bar']}")
    print(f"     Synced: {synced['synced_tasks']}")

    return {
        "success":      True,
        "visit_id":     visit_id,
        "synced_tasks": synced["synced_tasks"],
        "progress":     progress,
    }


def get_visit_dashboard(db: Session, visit_id: str) -> dict:
    """
    Full dashboard view for one patient visit.
    Returns progress, task list, hospital state, any conflicts.
    """
    from layer4.db.models import ConflictLog

    progress = get_visit_progress(db, visit_id)
    state    = get_latest_state(db)
    conflicts = (
        db.query(ConflictLog)
        .filter(ConflictLog.visit_id == visit_id)
        .order_by(ConflictLog.timestamp.desc())
        .all()
    )

    return {
        "visit_progress": progress,
        "hospital_state": state,
        "conflicts": [
            {
                "conflict_id": c.conflict_id,
                "type":        c.conflict_type,
                "agents":      f"{c.agent_a} vs {c.agent_b}",
                "resolution":  c.resolution,
                "method":      c.resolved_by,
            }
            for c in conflicts
        ],
    }