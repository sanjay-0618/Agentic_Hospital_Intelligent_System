"""
UAHIS Layer 4 — Test Runner
Tests: State Tracker, Task Manager, System Integration Agent
Full end-to-end: L1 booking → L4 DAG → L2 pipeline → L4 sync

Run: python test_layer4.py
Requires: Layer 1 DB seeded (run test_layer1.py first)
"""

import sys, os
sys.path.insert(0, os.path.dirname(__file__))

from layer1.db.models import create_tables, SessionLocal, Appointment
from layer1.db.seed import seed as seed_layer1_data
from layer2.db.models import create_layer2_tables
from layer4.db.models import create_layer4_tables, WorkflowTask, ConflictLog
from layer4.pipeline import start_visit, sync_after_l2, get_visit_dashboard
from layer4.agents.state_tracker import compute_hospital_state
from layer4.agents.task_manager import (
    update_task_status, auto_replan_blocked_task, get_visit_progress
)
from layer4.agents.system_integration import validate_action, resolve_conflict


def sep(title=""):
    print(f"\n{'═'*60}")
    if title: print(f"  {title}")
    print(f"{'═'*60}")


def print_tasks(tasks: list):
    icons = {
        "done":        "✅",
        "in_progress": "🔄",
        "pending":     "⏳",
        "blocked":     "🚫",
        "cancelled":   "❌",
    }
    for t in tasks:
        icon = icons.get(t["status"], "❓")
        block = f" ← BLOCKED: {t['blocked_reason']}" if t.get("blocked_reason") else ""
        print(f"    {icon} [{t['priority']}] {t['name']:<40} {t['status']}{block}")


def main():
    from datetime import datetime
    print(f"🏥 UAHIS Layer 4 — Workflow Orchestration Test Suite")
    print(f"📅 {datetime.now().strftime('%A, %d %b %Y %H:%M')}")

    create_tables()
    create_layer2_tables()
    create_layer4_tables()
    db = SessionLocal()

    # Ensure Layer 1 seed data is present, including today’s appointments
    seed_layer1_data()
    appts = db.query(Appointment).all()
    if not appts:
        print("❌ No appointments after seeding. Run: python test_layer1.py first")
        db.close()
        return

    appt = appts[0]

    # ── TEST 1: Hospital State Snapshot ──────────────────────────
    sep("TEST 1: State Tracker Agent — Hospital State Snapshot")
    state = compute_hospital_state(db)
    print(f"\n  {state['summary']}")
    print(f"\n  Beds:        {state['occupied_beds']}/{state['total_beds']} ({state['occupancy_pct']}%)")
    print(f"  ICU:         {state['icu_occupied']}/{state['icu_total']}")
    print(f"  OPD queue:   {state['opd_queue_len']}")
    print(f"  Emergency:   {state['emergency_queue']}")
    print(f"  Active:      {state['active_visits']} visits")
    print(f"  Tasks:       {state['pending_tasks']} pending | {state['blocked_tasks']} blocked")
    print(f"  Doctors on duty: {state['doctors_on_duty_count']}")
    print(f"  Alert: {'⚠️ YES' if state['capacity_alert'] else '✅ No'}")
    print(f"  Surge: {'🚨 YES' if state['surge_mode'] else '✅ No'}")

    # ── TEST 2: Build Visit DAG from L1 appointment ───────────────
    sep("TEST 2: Task Manager — Build Visit DAG from L1 Booking")
    result = start_visit(db, appt.appointment_id)
    visit_id = result["visit_id"]
    print(f"\n  Visit ID:     {visit_id}")
    print(f"  Patient:      {result['patient_name']}")
    print(f"  Doctor:       {result['doctor_name']}")
    print(f"  Department:   {result['department']}")
    print(f"  Urgency:      {result['urgency']}")
    print(f"  Total tasks:  {result['dag_summary']['total_tasks']}")
    print(f"  Est. time:    {result['dag_summary']['estimated_total_mins']} mins")
    print(f"\n  Task DAG:")
    print_tasks(result["dag_summary"]["tasks"])

    # ── TEST 3: Progress through tasks manually ───────────────────
    sep("TEST 3: Task Manager — Progress Tasks Through DAG")
    tasks = db.query(WorkflowTask).filter(WorkflowTask.visit_id == visit_id).all()
    task_by_type = {t.task_type: t for t in tasks}

    # Complete intake
    if "intake" in task_by_type:
        r = update_task_status(
            db, task_by_type["intake"].task_id, "done",
            result_summary="Patient registered via L1 IntakeAgent",
        )
        print(f"\n  Intake:  {r['old_status']} → {r['new_status']}")
        print(f"  Newly unblocked: {[t['task_name'] for t in r.get('newly_unblocked', [])]}")

    # Complete triage
    if "triage" in task_by_type:
        r = update_task_status(
            db, task_by_type["triage"].task_id, "done",
            result_summary="ESI-3 assigned (routine). Routed to OPD.",
        )
        print(f"  Triage:  {r['old_status']} → {r['new_status']}")
        print(f"  Newly unblocked: {[t['task_name'] for t in r.get('newly_unblocked', [])]}")

    # Simulate blocked lab (doctor unavailable scenario)
    if "lab_order" in task_by_type:
        r = update_task_status(
            db, task_by_type["lab_order"].task_id, "blocked",
            blocked_reason="Lab technician unavailable — sample collection delayed",
        )
        print(f"  Lab order: {r['old_status']} → {r['new_status']} (simulating block)")

    # Show progress
    progress = get_visit_progress(db, visit_id)
    print(f"\n  Progress: {progress['progress_bar']}")

    # ── TEST 4: Auto-Replan blocked task ─────────────────────────
    sep("TEST 4: Task Manager — Auto-Replan Blocked Task")
    if "lab_order" in task_by_type:
        replan = auto_replan_blocked_task(db, task_by_type["lab_order"].task_id, state)
        print(f"\n  Replan result:")
        print(f"    Action:      {replan['replan']['replan_action']}")
        print(f"    Reason:      {replan['replan']['reason']}")
        print(f"    Instruction: {replan['replan']['specific_instruction']}")
        print(f"    Delay:       {replan['replan'].get('estimated_delay_mins', 0)} mins")
        print(f"    Attempts:    {replan['replan_count']}")

    # ── TEST 5: Simulate L2 completion + sync ─────────────────────
    sep("TEST 5: System Integration — Sync L2 Results into DAG")
    fake_l2_output = {
        "note_id":       "TESTNOTE01",
        "transcript_id": "TESTTRANS01",
        "note_status":   "draft",
    }
    sync_result = sync_after_l2(db, visit_id, fake_l2_output)
    print(f"\n  Synced tasks: {sync_result['synced_tasks']}")
    print(f"  Progress after sync: {sync_result['progress']['progress_bar']}")

    # ── TEST 6: Action Validation ─────────────────────────────────
    sep("TEST 6: System Integration — Action Validation")

    # Should be APPROVED
    approved = validate_action(
        db,
        proposing_agent="SchedulingAgent",
        action_type="book_appointment",
        action_payload={"patient_id": appt.patient_id, "slot_id": "ABC123"},
        patient_id=appt.patient_id,
    )
    print(f"\n  book_appointment → approved={approved['approved']} | {approved['reason']}")

    # Should be BLOCKED (agent trying to sign note)
    blocked = validate_action(
        db,
        proposing_agent="MedicalCodingAgent",
        action_type="sign_clinical_note",
        action_payload={"doctor_signed": False},
        patient_id=appt.patient_id,
    )
    print(f"  sign_clinical_note → approved={blocked['approved']} | {blocked['reason']}")

    # Should be BLOCKED (agent trying to downgrade triage)
    blocked2 = validate_action(
        db,
        proposing_agent="SchedulingAgent",
        action_type="downgrade_triage",
        action_payload={"new_esi": 4},
        patient_id=appt.patient_id,
    )
    print(f"  downgrade_triage → approved={blocked2['approved']} | {blocked2['reason']}")

    # ── TEST 7: Conflict Resolution ───────────────────────────────
    sep("TEST 7: System Integration — Conflict Resolution")

    # High vs low priority = priority matrix wins
    conflict1 = resolve_conflict(
        db,
        agent_a="TriageAgent",      action_a="Route patient to ICU immediately",
        agent_b="BedAllocationAgent", action_b="No ICU beds — send to general ward",
        conflict_type="resource_contention",
        patient_id=appt.patient_id, visit_id=visit_id,
    )
    print(f"\n  Conflict 1 (Triage vs Bed agent):")
    print(f"    Winner:     {conflict1['winner']}")
    print(f"    Method:     {conflict1['method']}")
    print(f"    Resolution: {conflict1['resolution'][:80]}")

    # Same priority = Groq decides
    conflict2 = resolve_conflict(
        db,
        agent_a="DocumentationAgent",  action_a="Keep patient for follow-up documentation",
        agent_b="SchedulingAgent",      action_b="Next patient needs this slot immediately",
        conflict_type="timing_conflict",
        patient_id=appt.patient_id, visit_id=visit_id,
    )
    print(f"\n  Conflict 2 (Doc vs Scheduling — same priority):")
    print(f"    Winner:     {conflict2['winner']}")
    print(f"    Method:     {conflict2['method']}")
    print(f"    Resolution: {conflict2['resolution'][:80]}")

    # ── TEST 8: Full visit dashboard ──────────────────────────────
    sep("TEST 8: Full Visit Dashboard")
    dashboard = get_visit_dashboard(db, visit_id)
    prog = dashboard["visit_progress"]
    print(f"\n  Visit:     {visit_id}")
    print(f"  Progress:  {prog['progress_bar']}")
    print(f"  Done:      {prog['summary']['done']}/{prog['summary']['total']}")
    print(f"  Blocked:   {prog['summary']['blocked']}")
    print(f"  Conflicts: {len(dashboard['conflicts'])}")
    for c in dashboard["conflicts"]:
        print(f"    • {c['agents']} | {c['type']} → {c['method']}")

    # ── TEST 9: Audit trail ───────────────────────────────────────
    sep("TEST 9: Layer 4 Audit Trail")
    from layer1.db.models import AuditLog
    l4_agents = [
        "StateTrackerAgent", "TaskManagerAgent",
        "SystemIntegrationAgent", "OrchestratorL4"
    ]
    logs = (
        db.query(AuditLog)
        .filter(AuditLog.agent_name.in_(l4_agents))
        .order_by(AuditLog.timestamp.desc())
        .limit(10)
        .all()
    )
    print(f"\n  Last {len(logs)} Layer 4 audit entries:")
    for l in logs:
        print(f"  [{l.timestamp.strftime('%H:%M:%S')}] {l.agent_name:<25} | {l.action_type}")
        print(f"    → {(l.output_summary or '')[:70]}")

    db.close()
    sep("✅ All Layer 4 Tests Complete")
    print("""
  Layer 4 — What was built:
  ┌─ StateTrackerAgent
  │    Real-time hospital snapshot (beds, queues, doctors, alerts)
  ├─ TaskManagerAgent
  │    Patient visit DAG (10 tasks, dependencies, SLA deadlines)
  │    Auto-replan blocked tasks using hospital state
  ├─ SystemIntegrationAgent
  │    Action validation (safety rules enforced)
  │    Conflict resolution (priority matrix + Groq fallback)
  └─ Integrated with L1 (appointments) + L2 (notes, transcripts)
    """)


if __name__ == "__main__":
    main()