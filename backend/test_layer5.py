"""
UAHIS Layer 5 — Test Runner
Tests: BedAllocationAgent, StaffSchedulingAgent, QueueOptimizationAgent
Full flow: L1 booking → L4 DAG → L3 triage → L5 bed → L5 queue

Run: python test_layer5.py
Requires: test_layer1.py run first (seeds doctors, appointments)
"""

import sys, os
sys.path.insert(0, os.path.dirname(__file__))

from datetime import datetime, timedelta
from layer1.db.models import create_tables, SessionLocal, Appointment, Patient
from layer2.db.models import create_layer2_tables
from layer3.db.models import create_layer3_tables
from layer4.db.models import create_layer4_tables
from layer5.db.models import create_layer5_tables, seed_beds, BedRecord, BedAssignment, StaffSchedule


def sep(title):
    print(f"\n{'═'*62}")
    print(f"  {title}")
    print(f"{'═'*62}")


def main():
    print("🏥 UAHIS Layer 5 — Operations Optimization Test Suite")
    print(f"📅 {datetime.now().strftime('%A, %d %b %Y %H:%M')}")

    # ── Setup ──────────────────────────────────────────────────
    create_tables(); create_layer2_tables()
    create_layer3_tables(); create_layer4_tables()
    create_layer5_tables(); seed_beds()
    db = SessionLocal()

    # Seed L1 if empty
    from layer1.db.models import Doctor
    if db.query(Doctor).count() == 0:
        from layer1.db.seed import seed
        seed()

    appts = db.query(Appointment).all()
    if not appts:
        print("❌ No appointments. Run test_layer1.py first.")
        db.close(); return

    appt   = appts[0]
    patient = db.query(Patient).filter(Patient.patient_id == appt.patient_id).first()

    # ── TEST 1: RL Training ────────────────────────────────────
    sep("TEST 1: Train all 3 RL Agents (PPO + DQN)")
    try:
        from layer5.rl.trainer import train_all
        print("  Training BedAllocationAgent, StaffSchedulingAgent, QueueOptimizationAgent...")
        print("  (30,000 steps each — ~2 min on CPU)")
        models = train_all(timesteps=30_000, verbose=0)
        if models:
            print(f"  ✅ Trained: {list(models.keys())}")
        else:
            print("  ⚠️  stable-baselines3 not installed → rule-based fallback active")
    except Exception as e:
        print(f"  ⚠️  Training skipped: {e}")
        print("  → Install: pip install stable-baselines3 gymnasium")

    # ── TEST 2: Bed Inventory ──────────────────────────────────
    sep("TEST 2: Bed Inventory — Check Seeded Beds")
    from layer5.agents.bed_allocation import get_bed_occupancy_summary, get_available_beds
    summary = get_bed_occupancy_summary(db)
    print(f"\n  Total beds:  {summary['total_beds']}")
    print(f"  Occupied:    {summary['occupied']}")
    print(f"  Available:   {summary['available']}")
    print(f"  Occupancy:   {summary['occupancy_pct']}%")
    print(f"\n  By ward:")
    for ward, data in summary.get("by_ward", {}).items():
        bar = "█" * int(data['occupied'] / max(data['total'], 1) * 20)
        print(f"    {ward:<15} {bar:<20} {data['occupied']:>2}/{data['total']} beds")

    # ── TEST 3: Bed Allocation — ESI 1 (Emergency) ────────────
    sep("TEST 3: BedAllocationAgent — ESI 1 Emergency Patient")
    from layer5.agents.bed_allocation import assign_bed
    result_esi1 = assign_bed(
        db,
        patient_id=appt.patient_id,
        urgency_level="emergency",
        esi_level=1,
        appointment_id=appt.appointment_id,
        acuity_score=9.5,
    )
    print(f"\n  ESI-1 Patient:")
    print(f"    Bed assigned:     {result_esi1.get('bed_number')} ({result_esi1.get('ward')})")
    print(f"    RL suggested:     {result_esi1.get('rl_suggested_ward')}")
    print(f"    Safety override:  {result_esi1.get('safety_override')}")
    print(f"    Model used:       {result_esi1.get('model_used')}")
    print(f"    Pred. discharge:  {result_esi1.get('predicted_discharge', '')[:19]}")

    # ── TEST 4: Bed Allocation — Routine Patient ───────────────
    sep("TEST 4: BedAllocationAgent — ESI 4 Routine Patient")
    patient2 = db.query(Patient).offset(1).first() or patient
    result_esi4 = assign_bed(
        db,
        patient_id=patient2.patient_id,
        urgency_level="routine",
        esi_level=4,
        acuity_score=3.0,
    )
    print(f"\n  ESI-4 Patient:")
    print(f"    Bed assigned:    {result_esi4.get('bed_number')} ({result_esi4.get('ward')})")
    print(f"    RL suggested:    {result_esi4.get('rl_suggested_ward')}")
    print(f"    Safety override: {result_esi4.get('safety_override')}")

    # ── TEST 5: Post-Triage Pipeline ──────────────────────────
    sep("TEST 5: Full Post-Triage Pipeline (L3 → L5)")
    from layer5.pipeline import post_triage_ops

    # Simulate a triage event in L3
    triage_id = None
    try:
        from layer3.db.models import TriageEvent, SessionLocal as Layer3SessionLocal
        from layer3.agents.triage_service import create_triage_event
        db3 = Layer3SessionLocal()
        try:
            triage_event = create_triage_event(
                db3,
                chief_complaint="Severe chest pain, difficulty breathing",
                heart_rate=118.0, systolic_bp=160.0, spo2=93.0,
                temperature=37.5, respiratory_rate=24.0,
                age=55, gender="M",
                patient_id=appt.patient_id,
            )
            # Manually set ESI (normally set by RL triage)
            triage_event.esi_level = 2
            triage_event.news2_score = 7.0
            db3.commit()
            triage_id = triage_event.triage_id
            print(f"\n  Created L3 triage event: {triage_id}")
        finally:
            db3.close()
    except Exception as e:
        print(f"\n  L3 triage simulation: {e} — using defaults")

    # Build L4 visit
    visit_id = None
    try:
        from layer4.pipeline import start_visit
        l4 = start_visit(db, appt.appointment_id)
        visit_id = l4.get("visit_id")
        print(f"  L4 visit DAG: {visit_id}")
    except Exception as e:
        print(f"  L4 visit: {e}")

    # Now run L5 post-triage
    patient3 = db.query(Patient).offset(2).first() or patient
    ops_result = post_triage_ops(
        db,
        patient_id=patient3.patient_id,
        triage_id=triage_id,
        visit_id=visit_id,
        appointment_id=appt.appointment_id,
    )
    print(f"\n  Post-triage ops result:")
    print(f"    Success:   {ops_result['success']}")
    print(f"    ESI level: {ops_result['esi_level']}")
    print(f"    Urgency:   {ops_result['urgency']}")
    bed = ops_result.get("bed_result", {})
    print(f"    Bed:       {bed.get('bed_number')} ({bed.get('ward')})")

    # ── TEST 6: Discharge Patient ──────────────────────────────
    sep("TEST 6: BedAllocationAgent — Discharge Patient")
    from layer5.agents.bed_allocation import discharge_patient
    d_result = discharge_patient(db, appt.patient_id, outcome="home")
    print(f"\n  Discharge: {d_result}")
    summary_after = get_bed_occupancy_summary(db)
    print(f"  Beds available after discharge: {summary_after['available']}")

    # ── TEST 7: Staff Scheduling ───────────────────────────────
    sep("TEST 7: StaffSchedulingAgent — Generate Tomorrow's Schedule")
    from layer5.agents.staff_scheduling import generate_schedule, approve_schedule
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    sched = generate_schedule(db, tomorrow, "morning")
    print(f"\n  Schedule for {tomorrow} (morning shift):")
    print(f"    Doctors scheduled: {sched['schedules_created']}")
    print(f"    Model used:        {sched['model_used']}")
    print(f"    HR approved:       {sched['human_approved']}")
    print(f"\n  Coverage by department:")
    for dept, cov in sched.get("coverage_report", {}).items():
        bar = "█" * int(cov.get("coverage", 0) / 10)
        status = "✅" if cov.get("coverage", 0) >= 70 else "⚠️"
        print(f"    {status} {dept:<20} {bar:<10} {cov.get('coverage', 0):.0f}% "
              f"({cov.get('staff', 0)} staff / {cov.get('demand', 0)} demand)")

    # HR approves
    print(f"\n  HR approving schedule...")
    approval = approve_schedule(db, tomorrow, "morning", "Dr. HR Manager")
    print(f"  Approval: {approval}")

    # ── TEST 8: Queue Optimization ─────────────────────────────
    sep("TEST 8: QueueOptimizationAgent — Real-Time Queue Check")
    from layer5.agents.queue_optimization import optimize_queue, get_current_queue_state
    q_state = get_current_queue_state(db)
    print(f"\n  Current queue state:")
    for dept, q in q_state.get("dept_queues", {}).items():
        wait = q_state.get("wait_estimates", {}).get(dept, 0)
        docs = q_state.get("doctor_counts", {}).get(dept, 1)
        status = "🔴" if wait > 30 else "🟡" if wait > 15 else "🟢"
        print(f"    {status} {dept:<22} Queue: {q:>2} | Wait: {wait:>3} min | Docs: {docs}")

    # Force a queue check
    q_result = optimize_queue(
        db,
        patient_id=appt.patient_id,
        appointment_id=appt.appointment_id,
        current_wait_mins=45.0,  # simulate long wait
        force_check=True,
    )
    print(f"\n  Queue optimization result (45-min wait):")
    print(f"    Reroute needed:  {q_result.get('reroute_needed')}")
    if q_result.get("reroute_needed"):
        print(f"    From dept:       {q_result.get('from_department')}")
        print(f"    To dept:         {q_result.get('to_department')}")
        print(f"    To doctor:       {q_result.get('to_doctor_name')}")
        print(f"    Current wait:    {q_result.get('current_wait_mins')} min")
        print(f"    New wait:        {q_result.get('estimated_new_wait')} min")
        print(f"    Time saved:      {q_result.get('time_saved_mins', 0):.0f} min")
        print(f"    Model:           {q_result.get('model_used')}")

        # Confirm reroute
        from layer5.agents.queue_optimization import confirm_reroute
        if q_result.get("decision_id"):
            conf = confirm_reroute(db, q_result["decision_id"], patient_accepted=True,
                                   appointment_id=appt.appointment_id)
            print(f"    Patient accepted: {conf.get('success')} → {conf.get('message')}")
    else:
        print(f"    Reason: {q_result.get('reason', q_result.get('rl_action'))}")

    # ── TEST 9: Daily Ops Dashboard ────────────────────────────
    sep("TEST 9: Daily Ops — Full Dashboard")
    from layer5.pipeline import get_ops_dashboard, daily_ops
    dashboard = get_ops_dashboard(db)
    beds  = dashboard["beds"]
    staff = dashboard["staff"]
    queue = dashboard["queues"]
    print(f"\n  ┌─ BEDS ─────────────────────────────────")
    print(f"  │  Total: {beds['total_beds']} | Occupied: {beds['occupied']} | Available: {beds['available']} | {beds['occupancy_pct']}%")
    for ward, data in beds.get("by_ward", {}).items():
        print(f"  │  {ward:<15} {data['occupied']:>2}/{data['total']}")
    print(f"  ├─ STAFF ────────────────────────────────")
    print(f"  │  Active schedules:    {staff['active_schedules']}")
    print(f"  │  Pending HR approval: {staff['pending_hr_approval']}")
    print(f"  ├─ QUEUES ───────────────────────────────")
    for dept, wait in queue.get("wait_estimates", {}).items():
        q_count = queue.get("by_department", {}).get(dept, 0)
        print(f"  │  {dept:<22} {q_count:>2} patients | {wait:>3} min wait")
    if queue.get("overloaded"):
        print(f"  │  ⚠️  Overloaded: {queue['overloaded']}")
    print(f"  └─ Active bed assignments: {dashboard['active_bed_assignments']}")

    # ── TEST 10: Audit Trail ───────────────────────────────────
    sep("TEST 10: Layer 5 Audit Trail")
    from layer1.db.models import AuditLog
    l5_agents = ["BedAllocationAgent", "StaffSchedulingAgent", "QueueOptimizationAgent"]
    logs = (
        db.query(AuditLog)
        .filter(AuditLog.agent_name.in_(l5_agents))
        .order_by(AuditLog.timestamp.desc())
        .limit(8).all()
    )
    print(f"\n  Last {len(logs)} Layer 5 audit entries:")
    for l in logs:
        print(f"  [{l.timestamp.strftime('%H:%M:%S')}] {l.agent_name:<28} | {l.action_type}")
        print(f"    → {(l.output_summary or '')[:70]}")

    db.close()

    sep("✅ All Layer 5 Tests Complete")
    print("""
  Layer 5 — What was built:
  ┌─ BedAllocationAgent (PPO)
  │    RL assigns beds by ESI + acuity + hospital occupancy
  │    Safety: ESI-1 always → ICU (cannot be overridden)
  │    Reads L3 triage ESI, links to L4 task DAG
  ├─ StaffSchedulingAgent (PPO)
  │    Predicts demand from L1 appointment history
  │    RL optimizes doctor coverage per department
  │    HR must approve before schedule goes live
  ├─ QueueOptimizationAgent (DQN)
  │    Monitors queue lengths from L4 hospital_state
  │    Suggests reroutes when wait > 30 min
  │    Patient confirms reroute (not forced)
  └─ All agents share L1 audit_log + L4 hospital_state
    """)


if __name__ == "__main__":
    main()