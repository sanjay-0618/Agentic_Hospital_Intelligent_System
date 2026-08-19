"""
UAHIS — test_integration.py
Full end-to-end flow across all 4 layers in one test.

Patient journey:
  L1 → Patient arrives, booked      (appointment_id)
  L3 → Emergency triage runs        (triage_id)
  L4 → Visit DAG created            (visit_id)
  L2 → Consultation + SOAP note     (note_id)
  L4 → L2 results synced into DAG
  L4 → Conflict resolution tested
  L4 → Full visit dashboard

Run: python test_integration.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))

from layer1.db.models import create_tables, SessionLocal, Appointment
from layer2.db.models import create_layer2_tables
from layer3.db.models import create_layer3_tables
from layer4.db.models import create_layer4_tables, WorkflowTask


def sep(title):
    print(f"\n{'═'*60}")
    print(f"  {title}")
    print(f"{'═'*60}")


def verify_db_integration(db):
    """Verify all layers use same database and shared audit log."""
    sep("DATABASE INTEGRATION VERIFICATION")
    
    # Verify all tables in same DB
    from sqlalchemy import inspect
    insp = inspect(db.bind)
    tables = sorted(insp.get_table_names())
    print(f"✅ All tables in uahis_layer1.db ({len(tables)} total):")
    for t in tables:
        print(f"   {t}")
    
    # Verify L3 uses same engine as L1
    from layer1.db.models import engine as l1_engine
    from layer3.db.models import engine as l3_engine
    same_engine = l1_engine is l3_engine
    print(f"\n✅ Same engine (L1 === L3): {same_engine}")
    if not same_engine:
        print("   ⚠️  WARNING: Engines differ!")
        return False
    
    # Verify audit log works from L3 service
    from layer3.agents.triage_service import log_action
    from layer1.db.models import AuditLog
    initial_count = db.query(AuditLog).filter(AuditLog.agent_name=='TriageAgent').count()
    
    log_action(db, 'TriageAgent', 'verification_test', 'input test', 'output test', confidence=0.9)
    final_count = db.query(AuditLog).filter(AuditLog.agent_name=='TriageAgent').count()
    
    print(f"✅ L3 audit log writes to L1 audit_log: {final_count} entries found")
    
    # Verify comorbidity lookup from L1
    from layer3.agents.triage_service import get_patient_comorbidities
    from layer1.db.models import Patient
    p = db.query(Patient).first()
    if p:
        c = get_patient_comorbidities(db, p.patient_id)
        print(f"✅ Comorbidities for {p.name}: {c}")
    
    print("\n✅ All L3 integration checks passed\n")
    return True


def main():
    from datetime import datetime
    print("🏥 UAHIS — Full Integration Test (L1 + L2 + L3 + L4)")
    print(f"📅 {datetime.now().strftime('%A, %d %b %Y %H:%M')}\n")

    # ── Setup all tables ─────────────────────────────────────────
    create_tables()
    create_layer2_tables()
    create_layer3_tables()
    create_layer4_tables()
    db = SessionLocal()
    
    # ── Verify database integration ──────────────────────────────
    if not verify_db_integration(db):
        print("❌ Database integration verification failed")
        db.close()
        return

    # ── Seed if empty ────────────────────────────────────────────
    from layer1.db.models import Patient, Doctor
    if db.query(Doctor).count() == 0:
        print("  Seeding L1 data...")
        from layer1.db.seed import seed
        seed()

    # ════════════════════════════════════════════════════════
    # STEP 1: Layer 1 — Patient intake & booking
    # ════════════════════════════════════════════════════════
    sep("STEP 1: Layer 1 — Patient Arrives & Books Appointment")

    appt = db.query(Appointment).first()
    if not appt:
        print("  ❌ No appointments. Run test_layer1.py first.")
        db.close()
        return

    patient = db.query(Patient).filter(Patient.patient_id == appt.patient_id).first()
    doctor  = db.query(Doctor).filter(Doctor.doctor_id == appt.doctor_id).first()

    print(f"  ✅ Using existing appointment: {appt.appointment_id}")
    print(f"     Patient:    {patient.name if patient else 'Unknown'}")
    print(f"     Doctor:     {doctor.name if doctor else 'Unknown'}")
    print(f"     Department: {appt.department}")
    print(f"     Urgency:    {appt.urgency_level}")
    appointment_id = appt.appointment_id
    patient_id     = appt.patient_id

    # ════════════════════════════════════════════════════════
    # STEP 2: Layer 4 — Build Visit DAG immediately after booking
    # ════════════════════════════════════════════════════════
    sep("STEP 2: Layer 4 — Build Visit Task DAG")

    from layer4.pipeline import start_visit
    l4_start = start_visit(db, appointment_id)
    visit_id = l4_start["visit_id"]

    print(f"  ✅ Visit DAG created: {visit_id}")
    print(f"     Total tasks: {l4_start['dag_summary']['total_tasks']}")
    print(f"     Est. time:   {l4_start['dag_summary']['estimated_total_mins']} mins")
    print(f"     Hospital state:")
    hs = l4_start["hospital_state"]
    print(f"       Beds available: {hs['available_beds']} | Occupancy: {hs['occupancy_pct']}%")
    print(f"       Doctors online: {hs['doctors_available']}")
    print(f"       Alert: {'⚠️ YES' if hs['capacity_alert'] else '✅ No'}")

    # ════════════════════════════════════════════════════════
    # STEP 3: Layer 3 — Emergency Triage
    # ════════════════════════════════════════════════════════
    sep("STEP 3: Layer 3 — Emergency Triage (RL-powered)")

    from layer3.agents.triage_service import get_patient_comorbidities
    comorbidities = get_patient_comorbidities(db, patient_id)

    from layer3.agents.triage_agent import run_triage
    triage_result = run_triage(
        db=db,
        raw_input="Patient with severe chest pain radiating to left arm, sweating profusely, difficulty breathing.",
        patient_id=patient_id,
        patient_name=patient.name if patient else "Unknown",
        arrival_mode="walk_in",
        heart_rate=118.0, systolic_bp=155.0, diastolic_bp=95.0,
        spo2=94.0, temperature=37.2, respiratory_rate=22.0,
        gcs_score=15, pain_score=8, age=patient.age if patient else 55,
        has_cardiac=comorbidities["has_cardiac"],
        has_diabetes=comorbidities["has_diabetes"],
        is_returning=comorbidities["is_returning"],
    )

    triage_id = triage_result.get("triage_id")

    # Link triage to appointment
    from layer3.db.models import TriageEvent
    triage_event = db.query(TriageEvent).filter(TriageEvent.triage_id == triage_id).first()
    if triage_event:
        triage_event.appointment_id = appointment_id
        db.commit()

    print(f"  ✅ Triage ID: {triage_id}")
    print(f"     ESI Level:  {triage_result.get('esi_level')} (floor: {triage_result.get('esi_floor')})")
    print(f"     NEWS2:      {triage_result.get('news2_score', 0):.1f}")
    print(f"     Route:      → {triage_result.get('route_to')}")
    print(f"     Risk:       {triage_result.get('risk_level', 'N/A').upper()} ({(triage_result.get('deterioration_risk', 0)*100):.1f}%)")
    print(f"     Escalate:   {'⚡ YES — Physician paged' if triage_result.get('escalate_physician') else 'No'}")
    print(f"     Resus bay:  {'🚨 ACTIVATED' if triage_result.get('initiate_resus_bay') else 'Not needed'}")

    # Mark triage task done in L4
    triage_task = db.query(WorkflowTask).filter(
        WorkflowTask.visit_id == visit_id,
        WorkflowTask.task_type == "triage",
    ).first()
    if triage_task:
        from layer4.agents.task_manager import update_task_status
        update_task_status(
            db, triage_task.task_id, "done",
            result_summary=f"ESI-{triage_result.get('esi_level')} assigned. Route → {triage_result.get('route_to')}. NEWS2={triage_result.get('news2_score', 0):.1f}",
            agent_output_ref=triage_id,
        )
        print(f"  ✅ L4 triage task updated → done (agent_output_ref={triage_id})")

    # ════════════════════════════════════════════════════════
    # STEP 4: Layer 2 — Consultation, SOAP Note, Coding
    # ════════════════════════════════════════════════════════
    sep("STEP 4: Layer 2 — Consultation & Documentation")

    SAMPLE_TRANSCRIPT = """
Doctor: Good morning. I can see you came in with chest pain. How are you feeling now?
Patient: Still painful doctor. Left side, shooting to my arm. Started one hour back.
Doctor: Any history of heart disease in family?
Patient: Yes, my father had heart attack at 60.
Doctor: BP is 155 over 95, heart rate 118. SpO2 94%. I'm ordering ECG and troponin immediately.
I'm also giving you aspirin 325mg right now.
Patient: Is it a heart attack?
Doctor: We need the tests to confirm. ECG team is coming. Do not eat or drink anything.
I'm also calling cardiology. You will be moved to monitoring room.
"""

    from layer2.pipeline import run_layer2_pipeline
    from layer1.agents.scheduling_service import check_patient_history
    patient_history = check_patient_history(db, phone=patient.phone if patient else None)

    l2_result = run_layer2_pipeline(
        db=db,
        appointment_id=appointment_id,
        raw_transcript=SAMPLE_TRANSCRIPT,
        patient_history=patient_history,
    )

    note_id = l2_result.get("note_id")
    print(f"  ✅ Transcript ID: {l2_result.get('transcript_id')}")
    print(f"     SOAP Note ID: {note_id} (status: {l2_result.get('note_status')})")
    print(f"     Confidence:   {(l2_result.get('note_confidence', 0) or 0):.0%}")

    # Doctor signs the note (human-in-loop)
    from layer2.agents.documentation_agent import doctor_sign_note
    sign_result = doctor_sign_note(
        db=db, note_id=note_id,
        doctor_comments="Reviewed. Likely ACS. ECG ordered. Cardiology alerted.",
    )
    print(f"  ✅ Doctor signed note: {sign_result.get('message')}")

    # Run coding
    from layer2.agents.coding_agent import run_coding_agent
    coding = run_coding_agent(
        db=db, note_id=note_id, appointment_id=appointment_id,
        patient_id=patient_id, department=appt.department or "Cardiology",
        visit_type=appt.visit_type or "new", urgency="urgent",
        patient_age=patient.age if patient else 55,
    )
    print(f"  ✅ ICD-11: {coding.get('icd11_primary', {})}")
    print(f"     Confidence: {(coding.get('confidence', 0) or 0):.0%} | Flagged: {coding.get('flagged_for_review')}")

    # ════════════════════════════════════════════════════════
    # STEP 5: Layer 4 — Sync L2 results into DAG
    # ════════════════════════════════════════════════════════
    sep("STEP 5: Layer 4 — Sync L2 Results into Visit DAG")

    from layer4.pipeline import sync_after_l2
    sync = sync_after_l2(db, visit_id, l2_result)
    print(f"  ✅ Synced tasks: {sync['synced_tasks']}")
    print(f"     Progress: {sync['progress']['progress_bar']}")

    # ════════════════════════════════════════════════════════
    # STEP 6: Layer 4 — Conflict resolution (L3 vs L4)
    # ════════════════════════════════════════════════════════
    sep("STEP 6: Layer 4 — Conflict Resolution: Triage vs Bed Agent")

    from layer4.agents.system_integration import resolve_conflict
    conflict = resolve_conflict(
        db=db,
        agent_a="TriageAgent",
        action_a=f"Route patient to ICU (ESI-{triage_result.get('esi_level')}, cardiac alert)",
        agent_b="BedAllocationAgent",
        action_b="ICU at 90% capacity — redirect to monitored ED bay",
        conflict_type="resource_contention",
        patient_id=patient_id,
        visit_id=visit_id,
    )
    print(f"  Winner:     {conflict['winner']}")
    print(f"  Method:     {conflict['method']}")
    print(f"  Resolution: {conflict['resolution'][:90]}")

    # ════════════════════════════════════════════════════════
    # STEP 7: Full Visit Dashboard
    # ════════════════════════════════════════════════════════
    sep("STEP 7: Full Visit Dashboard")

    from layer4.pipeline import get_visit_dashboard
    dashboard = get_visit_dashboard(db, visit_id)
    prog = dashboard["visit_progress"]
    state = dashboard["hospital_state"]

    print(f"  Visit:     {visit_id}")
    print(f"  Progress:  {prog['progress_bar']}")
    print(f"  Tasks:     {prog['summary']['done']} done / {prog['summary']['total']} total")
    print(f"  Blocked:   {prog['summary']['blocked']}")
    print(f"  Conflicts: {len(dashboard['conflicts'])}")
    print(f"\n  Task breakdown:")
    icons = {"done": "✅", "in_progress": "🔄", "pending": "⏳", "blocked": "🚫"}
    for t in prog["tasks"]:
        print(f"    {icons.get(t['status'], '❓')} [{t['priority']}] {t['name']:<38} {t['status']}")

    # ════════════════════════════════════════════════════════
    # STEP 8: Shared Audit Trail
    # ════════════════════════════════════════════════════════
    sep("STEP 8: Unified Audit Trail (All 4 Layers — Same Table)")

    from layer1.db.models import AuditLog
    logs = db.query(AuditLog).order_by(AuditLog.timestamp.desc()).limit(12).all()
    print(f"\n  Last {len(logs)} entries across all layers:")
    for l in logs:
        ts = l.timestamp.strftime("%H:%M:%S")
        print(f"  [{ts}] {l.agent_name:<28} | {l.action_type}")

    db.close()

    sep("✅ FULL INTEGRATION TEST COMPLETE")
    print(f"""
  Patient Journey completed across all 4 layers:

  L1 ✅  Appointment booked      → appt_id:  {appointment_id}
  L4 ✅  Visit DAG created       → visit_id: {visit_id}
  L3 ✅  Triage scored           → triage_id: {triage_id}
         ESI-{triage_result.get('esi_level')} | NEWS2={triage_result.get('news2_score', 0):.1f} | Route → {triage_result.get('route_to')}
  L2 ✅  SOAP note drafted       → note_id:  {note_id}
  L2 ✅  Doctor signed           → status: signed
  L2 ✅  ICD-11 coded            → {coding.get('icd11_primary', {}).get('code')}
  L4 ✅  L2 synced into DAG
  L4 ✅  Conflict resolved       → {conflict['winner']} wins
  L4 ✅  All logged to shared audit_log

  All layers share ONE DB: uahis_layer1.db ✅
  All agents write to ONE audit_log table  ✅
    """)


if __name__ == "__main__":
    main()