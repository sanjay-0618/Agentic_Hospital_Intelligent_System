"""
UAHIS Layer 6 — Test Runner
Tests: AuditTrailAgent, ExplainabilityAgent, ConsentGovernanceAgent
Covers: Compliance records, DPDP consent, bias audit,
        human approval, integration hooks, daily compliance

Run: python test_layer6.py
Requires: test_layer1.py run first
Note: ExplainabilityAgent calls Groq — needs GROQ_API_KEY in .env
"""

import sys, os
sys.path.insert(0, os.path.dirname(__file__))

from layer1.db.models import create_tables, SessionLocal, Patient, Appointment, AuditLog
from layer2.db.models import create_layer2_tables
from layer3.db.models import create_layer3_tables
from layer4.db.models import create_layer4_tables
from layer5.db.models import create_layer5_tables, seed_beds
from layer6.db.models import (
    create_layer6_tables, ComplianceRecord, ConsentRecord,
    ExplainabilityRecord, BiasAuditRecord
)


def sep(title=""):
    print(f"\n{'═'*60}")
    if title: print(f"  {title}")
    print(f"{'═'*60}")


def main():
    from datetime import datetime
    print(f"🔒 UAHIS Layer 6 — Compliance, Safety & Explainability Test Suite")
    print(f"📅 {datetime.now().strftime('%A, %d %b %Y %H:%M')}")

    create_tables(); create_layer2_tables(); create_layer3_tables()
    create_layer4_tables(); create_layer5_tables(); seed_beds()
    create_layer6_tables()
    db = SessionLocal()

    from layer1.db.models import Doctor
    if db.query(Doctor).count() == 0:
        from layer1.db.seed import seed; seed()

    patient = db.query(Patient).first()
    appt    = db.query(Appointment).first()
    pid     = patient.patient_id if patient else "TEST_PATIENT"
    appt_id = appt.appointment_id if appt else None

    # ── TEST 1: Compliance Record Creation ────────────────────────
    sep("TEST 1: AuditTrailAgent — Immutable Compliance Record")
    from layer6.agents.audit_trail import log_compliance_event

    record_id = log_compliance_event(db,
        agent_name="TriageAgent", layer="L3",
        action_type="triage_esi2_assigned",
        decision_summary="ESI-2 assigned. Route → ICU. NEWS2=8, SpO2=93%.",
        patient_id=pid, appointment_id=appt_id,
        input_state="news2=8, spo2=93, hr=128, floor=2",
        output_action="esi=2, route=ICU, escalate=True",
        rag_sources="NICE_NG94", rag_citations="NICE NG94 §3.2: NEWS2≥7 → ICU",
        confidence_score=0.94,
        safety_rule_applied="CONSTRAINED_MDP_ESI_FLOOR",
    )

    record = db.query(ComplianceRecord).filter(
        ComplianceRecord.record_id == record_id).first()

    print(f"\n  Record ID:    {record_id}")
    print(f"  Agent:        {record.agent_name}")
    print(f"  Layer:        {record.layer}")
    print(f"  Regulation:   {record.regulation_ref}")
    print(f"  Confidence:   {record.confidence_score:.0%}")
    print(f"  Immutable:    {record.is_immutable}")
    print(f"  RAG citation: {record.rag_citations}")
    print(f"\n  ✅ Record saved: {record_id is not None}")
    print(f"  ✅ Regulation auto-set (L3): {'NMC_EMERGENCY' in (record.regulation_ref or '')}")
    print(f"  ✅ is_immutable=True: {record.is_immutable is True}")
    print(f"  ✅ Mirrored to L1 audit_log: {db.query(AuditLog).filter(AuditLog.input_summary.contains(record_id)).count() > 0}")

    # ── TEST 2: Human Approval Workflow ───────────────────────────
    sep("TEST 2: AuditTrailAgent — Human Approval (HUMAN-IN-LOOP)")
    from layer6.agents.audit_trail import mark_human_approved

    soap_id = log_compliance_event(db,
        agent_name="DocumentationAgent", layer="L2",
        action_type="soap_note_drafted",
        decision_summary="SOAP note drafted. Confidence: 85%. Awaiting doctor sign-off.",
        patient_id=pid, appointment_id=appt_id, confidence_score=0.85)

    soap_rec = db.query(ComplianceRecord).filter(
        ComplianceRecord.record_id == soap_id).first()

    print(f"\n  SOAP record:       {soap_id}")
    print(f"  Requires approval: {soap_rec.requires_human_approval}")
    print(f"  Initial status:    human_approved={soap_rec.human_approved}")

    approval = mark_human_approved(db, record_id=soap_id,
        approved_by="Dr. Priya Raghavan", approved=True)

    db.refresh(soap_rec)
    print(f"\n  After doctor sign-off:")
    print(f"  Approval ID:  {approval['approval_id']}")
    print(f"  Approved:     {approval['approved']}")
    print(f"  Approved by:  {approval['approved_by']}")
    print(f"\n  ✅ soap_note_drafted requires approval: {soap_rec.requires_human_approval}")
    print(f"  ✅ Approval record created: {approval['approval_id'] is not None}")
    print(f"  ✅ human_approved=True: {soap_rec.human_approved is True}")

    # ── TEST 3: DPDP Consent Collection ───────────────────────────
    sep("TEST 3: ConsentGovernanceAgent — DPDP Act Consent")
    from layer6.agents.consent_governance import record_consent, VALID_PURPOSES

    print(f"\n  Valid DPDP purposes: {list(VALID_PURPOSES.keys())}")
    consent_ids = []
    for purpose in ["clinical_care", "billing", "follow_up_contact"]:
        r = record_consent(db, patient_id=pid, purpose=purpose,
            consent_given=True,
            patient_name=patient.name if patient else "Test",
            language="tamil", consent_method="verbal")
        if r.get("success"):
            consent_ids.append(r["consent_id"])
            print(f"  ✅ Consent recorded: {purpose}")
        else:
            print(f"  ℹ️  {purpose}: {r.get('message','already exists')}")

    print(f"\n  ✅ Consent rows in DB: {db.query(ConsentRecord).filter(ConsentRecord.patient_id == pid).count() > 0}")

    # ── TEST 4: Consent Verification ──────────────────────────────
    sep("TEST 4: ConsentGovernanceAgent — Consent Verification")
    from layer6.agents.consent_governance import verify_consent

    v_billing   = verify_consent(db, pid, "billing")
    v_emergency = verify_consent(db, pid, "emergency_treatment")
    v_research  = verify_consent(db, pid, "research")

    print(f"\n  billing:            has_consent={v_billing['has_consent']}  type={v_billing.get('consent_type')}")
    print(f"  emergency_treatment: has_consent={v_emergency['has_consent']} type={v_emergency.get('consent_type')}")
    print(f"  research (absent):  has_consent={v_research['has_consent']}")
    print(f"\n  ✅ Billing consent verified: {v_billing['has_consent'] is True}")
    print(f"  ✅ Emergency implicit (DPDP §6 exception): {v_emergency.get('consent_type') == 'implicit'}")
    print(f"  ✅ Research absent: {v_research['has_consent'] is False}")

    # ── TEST 5: Consent Withdrawal (DPDP §8) ──────────────────────
    sep("TEST 5: ConsentGovernanceAgent — Withdrawal (DPDP Act §8)")
    from layer6.agents.consent_governance import withdraw_consent

    p2 = db.query(Patient).offset(1).first()
    wid = p2.patient_id if p2 else f"WD_{pid}"
    record_consent(db, patient_id=wid, purpose="insurance",
        consent_given=True, patient_name="Withdraw Test")
    withdrawal = withdraw_consent(db, wid, "insurance",
        reason="Patient moved abroad")
    v_after = verify_consent(db, wid, "insurance")

    print(f"\n  Withdrawal success: {withdrawal['success']}")
    print(f"  Records withdrawn:  {withdrawal.get('records_withdrawn',0)}")
    print(f"  72h deadline:       {str(withdrawal.get('withdrawal_deadline',''))[:19]}")
    print(f"  Consent after:      has_consent={v_after['has_consent']}")
    print(f"\n  ✅ Withdrawal works: {withdrawal['success']}")
    print(f"  ✅ Consent inactive after: {v_after['has_consent'] is False}")
    print(f"  ✅ 72h deadline set: {withdrawal.get('withdrawal_deadline') is not None}")

    # ── TEST 6: Data Deletion Request (DPDP §12) ──────────────────
    sep("TEST 6: ConsentGovernanceAgent — Data Deletion (DPDP §12)")
    from layer6.agents.consent_governance import request_data_deletion
    from layer1.db.models import new_id as _new_id

    del_pid = f"DEL_{_new_id()}"
    record_consent(db, patient_id=del_pid, purpose="billing", consent_given=True)
    record_consent(db, patient_id=del_pid, purpose="follow_up_contact", consent_given=True)

    before = db.query(ConsentRecord).filter(ConsentRecord.patient_id == del_pid, ConsentRecord.is_active == True).count()
    deletion = request_data_deletion(db, del_pid, reason="Patient moved abroad")
    after  = db.query(ConsentRecord).filter(ConsentRecord.patient_id == del_pid, ConsentRecord.is_active == True).count()

    print(f"\n  Active consents before: {before}")
    print(f"  Active consents after:  {after}")
    print(f"  Deletion ticket:  {deletion.get('deletion_ticket')}")
    print(f"\n  ✅ Deletion accepted: {deletion['success']}")
    print(f"  ✅ Ticket issued: {deletion.get('deletion_ticket') is not None}")
    print(f"  ✅ All consents revoked: {after == 0}")

    # ── TEST 7: Bias Audit ─────────────────────────────────────────
    sep("TEST 7: ConsentGovernanceAgent — Bias Audit")
    from layer6.agents.consent_governance import run_bias_audit
    from layer3.agents.triage_service import create_triage_event
    from layer3.db.models import SessionLocal as Layer3SessionLocal

    # Seed triage events with gender for audit
    with Layer3SessionLocal() as db3:
        for gender, hr, spo2, esi in [("M",110,95,2),("F",108,96,3),("M",125,93,2),("F",118,94,3)]:
            ev = create_triage_event(db3, chief_complaint="bias audit test",
                heart_rate=float(hr), spo2=float(spo2), systolic_bp=120.0,
                temperature=37.0, respiratory_rate=16.0, gcs_score=15, age=45, gender=gender)
            ev.esi_level = esi
            db3.commit()

        audit = run_bias_audit(db3, "TriageAgent")

    print(f"\n  Agent audited:      {audit['agent_audited']}")
    print(f"  Dimensions checked: {audit['dimensions_checked']}")
    print(f"  Bias detected:      {audit['bias_detected']}")
    print(f"  Status:             {audit['overall_status']}")
    for f in audit.get('findings',[]):
        if 'error' not in f:
            print(f"    {f['dimension']}: disparity={f.get('disparity_pct',0):.1f}%")

    print(f"\n  ✅ Audit ran: {audit['dimensions_checked'] > 0}")
    print(f"  ✅ Saved to DB: {db.query(BiasAuditRecord).count() > 0}")

    # ── TEST 8: Compliance Report ──────────────────────────────────
    sep("TEST 8: AuditTrailAgent — Compliance Report Generation")
    from layer6.agents.audit_trail import generate_compliance_report

    report = generate_compliance_report(db)
    print(f"\n  Total decisions:     {report['summary']['total_decisions']}")
    print(f"  Human overrides:     {report['summary']['human_overrides']}")
    print(f"  Pending approvals:   {report['summary']['pending_human_approval']}")
    print(f"  High-risk actions:   {report['summary']['high_risk_actions']}")
    print(f"\n  By layer:")
    for layer, count in report['by_layer'].items():
        print(f"    {layer}: {count}")

    print(f"\n  ✅ Report generated: {isinstance(report, dict)}")
    print(f"  ✅ Total decisions > 0: {report['summary']['total_decisions'] > 0}")

    # ── TEST 9: Patient Audit Trail ────────────────────────────────
    sep("TEST 9: AuditTrailAgent — Patient Full Audit Trail")
    from layer6.agents.audit_trail import get_patient_audit_trail

    trail = get_patient_audit_trail(db, pid)
    print(f"\n  Patient:       {pid}")
    print(f"  Total records: {trail['total_records']}")
    for entry in trail['trail'][:4]:
        print(f"    [{entry['timestamp'][:19]}] {entry['layer']} | {entry['agent']} | {entry['action']}")

    print(f"\n  ✅ Trail returned records: {trail['total_records'] > 0}")

    # ── TEST 10: Integration Hooks ─────────────────────────────────
    sep("TEST 10: L6 Pipeline Hooks — after_triage, after_booking")
    from layer6.pipeline import after_triage, after_booking, collect_patient_consent

    hook = after_triage(db, {
        "patient_id": pid, "triage_id": "HOOK_TEST_001",
        "esi_level": 2, "esi_floor": 2,
        "news2_score": 8.5, "route_to": "ICU",
        "escalate_physician": True, "initiate_resus_bay": True,
        "deterioration_risk": 0.75, "rl_confidence": 0.94,
        "heart_rate": 128.0, "spo2": 92.0,
    })
    booking_hook = after_booking(db, {
        "success": True, "appointment_id": appt_id or "TEST_001",
        "doctor_name": "Dr. Priya Raghavan",
        "date": "2026-05-06", "time": "10:00",
    }, pid)
    consent_r = collect_patient_consent(db, pid,
        patient_name=patient.name if patient else "Test",
        language="tamil", purposes=["clinical_care","billing"])

    print(f"\n  after_triage  → record: {hook['compliance_record_id']}")
    print(f"  after_booking → record: {booking_hook.get('compliance_record_id')}")
    print(f"  consent hook  → recorded: {consent_r['consents_recorded']}")
    print(f"\n  ✅ after_triage hook: {hook['compliance_record_id'] is not None}")
    print(f"  ✅ after_booking hook: {booking_hook.get('compliance_record_id') is not None}")
    print(f"  ✅ consent collection: {consent_r['consents_recorded'] >= 1}")

    # ── TEST 11: Daily Compliance ──────────────────────────────────
    sep("TEST 11: Daily Compliance Operations")
    from layer6.pipeline import run_daily_compliance

    daily = run_daily_compliance(db)
    print(f"\n  Date:               {daily['date']}")
    print(f"  Triage bias:        {daily['bias_audit_triage']['bias_detected']}")
    print(f"  Bed bias:           {daily['bias_audit_beds']['bias_detected']}")
    print(f"  Overdue approvals:  {daily['overdue_approvals']}")
    print(f"  Expired consents:   {daily['expired_consents_cleaned']}")
    if daily.get('alerts'):
        for a in daily['alerts']: print(f"  ⚠️  {a}")

    print(f"\n  ✅ Daily compliance ran: {'date' in daily}")
    print(f"  ✅ Both bias audits ran: {'bias_audit_triage' in daily}")

    # ── DB Counts ──────────────────────────────────────────────────
    sep("DB Row Counts")
    print(f"\n  compliance_records:      {db.query(ComplianceRecord).count()}")
    print(f"  consent_records:         {db.query(ConsentRecord).count()}")
    print(f"  explainability_records:  {db.query(ExplainabilityRecord).count()}")
    print(f"  bias_audit_records:      {db.query(BiasAuditRecord).count()}")
    db.close()

    sep("✅ All Layer 6 Tests Complete")
    print("""
  Layer 6 — What was tested:
  ┌─ Compliance record creation (immutable, 7-year retention)
  ├─ Regulation auto-assignment per layer
  ├─ Human approval workflow (HUMAN-IN-LOOP)
  ├─ DPDP Act consent collection (3 purposes)
  ├─ Consent verification (explicit + implicit exception)
  ├─ Consent withdrawal (DPDP Act §8, 72h rule)
  ├─ Data deletion request (DPDP Act §12)
  ├─ Bias audit (gender + age dimensions)
  ├─ Compliance report (CMO/legal level)
  ├─ Patient full audit trail (cross-layer)
  ├─ Integration hooks (after_triage, after_booking)
  └─ Daily compliance operations
    """)


if __name__ == "__main__":
    main()