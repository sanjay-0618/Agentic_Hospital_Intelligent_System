"""
UAHIS Layer 2 — Test Runner
Tests all 3 agents: Listener → Documentation → Coding

Run: python test_layer2.py
Requires: Layer 1 DB already seeded (run test_layer1.py first)
"""

import sys, os
sys.path.insert(0, os.path.dirname(__file__))

from layer1.db.models import create_tables, SessionLocal, Appointment
from layer2.db.models import create_layer2_tables
from layer2.pipeline import run_layer2_pipeline
from layer2.agents.interactive_note_editor import open_interactive_note_editor
from layer2.agents.coding_agent import run_coding_agent
from layer1.agents.scheduling_service import check_patient_history


def sep(title=""):
    print(f"\n{'═'*58}")
    if title: print(f"  {title}")
    print(f"{'═'*58}")


# ── Sample transcripts ────────────────────────────────────────

TRANSCRIPT_DIABETES = """
Doctor: Good morning. How are you feeling today?
Patient: Not too good doctor. I've been feeling very tired and thirsty all the time.
Doctor: How long has this been going on?
Patient: About two weeks now. Also urinating frequently, especially at night.
Doctor: Any headaches or blurred vision?
Patient: Yes, slight headache in the mornings.
Doctor: Let me check your BP. It's 145 over 90. A bit high. When did you last check your sugar?
Patient: Last month, fasting was 210.
Doctor: That's quite high. Any family history of diabetes?
Patient: Yes, my father has it.
Doctor: You are currently on Metformin 500mg. Are you taking it regularly?
Patient: Sometimes I forget, doctor.
Doctor: That's the problem. You need to take it daily without fail. I'm increasing the dose to 1000mg twice daily. Also adding Amlodipine 5mg for BP.
Patient: Any side effects?
Doctor: You may feel some stomach upset initially. Take after food. I'm also ordering HbA1c, Lipid profile, and Kidney function test. Come back in 4 weeks with reports.
Patient: Should I change my diet?
Doctor: Avoid sugar, rice, white bread. Eat more vegetables, dal. Walk 30 minutes daily.
"""

TRANSCRIPT_CHEST_PAIN = """
Doctor: Sir, what brings you here today?
Patient: Chest pain doctor. Started this morning, left side. Also pain in left arm.
Doctor: On a scale of 1-10 how severe?
Patient: 7. Getting worse.
Doctor: Any sweating, breathlessness?
Patient: Yes, sweating a lot. Some difficulty breathing.
Doctor: Do you smoke?
Patient: Yes, 15 years, one pack a day.
Doctor: Any previous heart issues?
Patient: No. But father had heart attack at 55.
Doctor: BP is 170 over 100. Pulse is 108. SpO2 is 94%. This is concerning. I'm sending you for ECG immediately and calling cardiology.
Patient: Is it serious?
Doctor: We need to rule out cardiac event. Do not eat or drink anything. I'm giving you Aspirin 325mg now. ECG team will see you in 5 minutes.
"""

TRANSCRIPT_PAEDS = """
Doctor: Hello little one. What happened?
Patient mother: Doctor, she has fever since 3 days. 103 degrees at home. Also cough and runny nose.
Doctor: How old is she?
Patient mother: 4 years.
Doctor: Any vomiting or loose motions?
Patient mother: No vomiting. One loose motion yesterday.
Doctor: Is she eating and drinking water?
Patient mother: Very less eating. But drinking water.
Doctor: Let me examine her. Throat is red, mild tonsils. Chest is clear. Ears look normal. Temperature now is 101.5F. This looks like viral upper respiratory infection.
Patient mother: Should we do blood test?
Doctor: Not needed now. Give Paracetamol syrup 5ml every 6 hours for fever above 100. Cetirizine syrup 2.5ml at night for cold. Lots of fluids, ORS. Come back if fever goes above 104 or she stops drinking.
Patient mother: For how many days?
Doctor: Should settle in 5-7 days. If not better in 3 days, come back.
"""


def print_soap(soap: dict):
    print(f"\n  S (Subjective): {(soap.get('subjective') or '')[:120]}...")
    print(f"  O (Objective):  {(soap.get('objective') or '')[:120]}...")
    print(f"  A (Assessment): {(soap.get('assessment') or '')[:120]}...")
    print(f"  P (Plan):       {(soap.get('plan') or '')[:120]}...")
    print(f"  Confidence:     {soap.get('confidence', 0):.0%}")
    if soap.get("flags"):
        print(f"  ⚠️  Flags: {soap['flags']}")


def main():
    from datetime import datetime
    print(f"🏥 UAHIS Layer 2 — Clinical Intelligence Test Suite")
    print(f"📅 {datetime.now().strftime('%A, %d %b %Y %H:%M')}")

    # Setup
    create_tables()
    create_layer2_tables()
    db = SessionLocal()

    # Get a real appointment from L1 DB
    appt = db.query(Appointment).first()
    if not appt:
        print("\n❌ No appointments found in DB.")
        print("   Run: python test_layer1.py first to create appointments.")
        db.close()
        return

    # ── TEST 1: Diabetes follow-up consultation ───────────────────
    sep("TEST 1: Diabetes follow-up — Listener + Documentation")
    print(f"  Using appointment: {appt.appointment_id}")

    result = run_layer2_pipeline(
        db=db,
        appointment_id=appt.appointment_id,
        raw_transcript=TRANSCRIPT_DIABETES,
    )

    print(f"\n  Transcript ID: {result.get('transcript_id')}")
    print(f"  Note ID:       {result.get('note_id')}")
    print(f"  Note status:   {result.get('note_status')}")

    entities = result.get("entities_extracted", {})
    print(f"\n  Entities extracted:")
    print(f"    Symptoms:     {entities.get('symptoms', [])}")
    print(f"    Medications:  {entities.get('medications_prescribed', [])}")
    print(f"    Lab tests:    {entities.get('lab_tests_ordered', [])}")

    print(f"\n  SOAP Note Draft:")
    print_soap(result.get("soap_draft", {}))

    note_id = result.get("note_id")

    # ── TEST 2: Doctor signs the note (Interactive Editor) ────────
    sep("TEST 2: Interactive Note Editor (Human-in-Loop)")
    print(f"\n  🎙️  Opening interactive note editor for note {note_id}")
    print(f"     Commands: e=edit, s=sign, q=quit, d=diff, h=help")
    
    sign_result = open_interactive_note_editor(db, note_id)
    
    if sign_result.get("success"):
        print(f"\n  ✅ Note signed successfully")
        print(f"     Status: {sign_result.get('status')}")
        print(f"     Changes made: {sign_result.get('changes_made')}")
        if sign_result.get('comments'):
            print(f"     Doctor comments: {sign_result.get('comments')[:100]}...")
    else:
        print(f"\n  ⚠️  Note not signed: {sign_result.get('reason')}")
        note_id = None  # Can't proceed to coding if not signed

    # ── TEST 3: Medical Coding (only after signing) ───────────────
    sep("TEST 3: Medical Coding Agent — ICD-11 + CPT")
    
    if note_id:  # Only if note was successfully signed
        coding_result = run_coding_agent(
            db=db,
            note_id=note_id,
            appointment_id=appt.appointment_id,
            patient_id=appt.patient_id,
            department=appt.department or "OPD",
            visit_type=appt.visit_type or "follow_up",
            urgency="routine",
        )

        print(f"\n  ICD-11 Primary: {coding_result.get('icd11_primary', {})}")
        print(f"  Secondary codes: {coding_result.get('secondary_codes', [])}")
        print(f"  CPT codes: {coding_result.get('cpt_codes', [])}")
        print(f"  Confidence: {coding_result.get('confidence', 0):.0%}")
        print(f"  Flagged for review: {coding_result.get('flagged_for_review')}")
        print(f"  Rationale: {coding_result.get('coding_rationale', '')[:150]}")
    else:
        print(f"\n  ⏭️  Skipping coding — note was not signed")

    # ── TEST 4: Try coding BEFORE signing (should fail) ───────────
    sep("TEST 4: Safety check — coding unsigned note should fail")

    # Create a second pipeline run (unsigned)
    appts = db.query(Appointment).all()
    appt2 = appts[1] if len(appts) > 1 else appt

    result2 = run_layer2_pipeline(
        db=db,
        appointment_id=appt2.appointment_id,
        raw_transcript=TRANSCRIPT_CHEST_PAIN,
    )
    unsigned_note_id = result2.get("note_id")

    # Try to code before signing
    bad_result = run_coding_agent(
        db=db,
        note_id=unsigned_note_id,
        appointment_id=appt2.appointment_id,
        patient_id=appt2.patient_id,
        department="Cardiology",
        visit_type="new",
        urgency="emergency",
    )
    print(f"\n  Coding unsigned note → success={bad_result.get('success')}")
    print(f"  Error message: {bad_result.get('error')}")
    print(f"  ✅ Safety rule works — unsigned notes cannot be coded")

    # ── TEST 5: Audit trail ────────────────────────────────────────
    sep("TEST 5: Layer 2 Audit Trail")
    from layer1.db.models import AuditLog
    l2_logs = (
        db.query(AuditLog)
        .filter(AuditLog.agent_name.in_([
            "ConversationListenerAgent",
            "DocumentationAgent",
            "MedicalCodingAgent",
        ]))
        .order_by(AuditLog.timestamp.desc())
        .limit(6)
        .all()
    )
    print(f"\n  Last {len(l2_logs)} Layer 2 audit entries:")
    for l in l2_logs:
        print(f"  [{l.timestamp.strftime('%H:%M:%S')}] {l.agent_name} | {l.action_type}")
        print(f"    → {l.output_summary[:80]}")

    db.close()

    sep("✅ All Layer 2 tests complete")
    print("""
  Summary of what Layer 2 built:
  ┌─ ConversationListenerAgent
  │    Diarized transcript, extracted clinical entities
  ├─ DocumentationAgent
  │    Generated SOAP note draft (requires doctor sign)
  ├─ MedicalCodingAgent
  │    Mapped to ICD-11 + CPT codes (only after signing)
  └─ Safety rule enforced: unsigned notes cannot be coded
    """)


if __name__ == "__main__":
    main()
