"""
UAHIS Layer 7 — Test Runner
Tests: OutcomeFeedbackAgent, FederatedLearningCoordinator, DataFlywheelTracker
Covers: Discharge outcome creation, 30-day followup, RL reward computation,
        FL round simulation, differential privacy, moat score, daily flywheel,
        L7 dashboard, critical outcome flagging, shared audit log

Run: python test_layer7.py
Requires: test_layer1.py run first (seeds doctors, patients, appointments)
"""

import sys, os
sys.path.insert(0, os.path.dirname(__file__))

from layer1.db.models import create_tables, SessionLocal, Patient, Appointment, AuditLog
from layer2.db.models import create_layer2_tables
from layer3.db.models import create_layer3_tables
from layer4.db.models import create_layer4_tables
from layer5.db.models import create_layer5_tables, seed_beds
from layer6.db.models import create_layer6_tables
from layer7.db.models import (
    create_layer7_tables, OutcomeRecord, FLRound,
    FLGradientUpdate, DataFlywheelStats
)


def sep(title=""):
    print(f"\n{'═'*60}")
    if title: print(f"  {title}")
    print(f"{'═'*60}")


def main():
    from datetime import datetime
    print(f"🌐 UAHIS Layer 7 — Federated Learning & Data Flywheel Test Suite")
    print(f"📅 {datetime.now().strftime('%A, %d %b %Y %H:%M')}")

    # ── Setup all tables ───────────────────────────────────────
    create_tables(); create_layer2_tables(); create_layer3_tables()
    create_layer4_tables(); create_layer5_tables(); seed_beds()
    create_layer6_tables(); create_layer7_tables()
    db = SessionLocal()

    from layer1.db.models import Doctor
    if db.query(Doctor).count() == 0:
        print("\n  Seeding L1 data...")
        from layer1.db.seed import seed
        seed()

    patient = db.query(Patient).first()
    appt    = db.query(Appointment).first()
    pid     = patient.patient_id if patient else "TEST_PATIENT"
    appt_id = appt.appointment_id if appt else None

    # ════════════════════════════════════════════════════════════
    # TEST 1: Delayed Reward Computation (no DB, pure math)
    # ════════════════════════════════════════════════════════════
    sep("TEST 1: RL Delayed Reward Function — Clinical Outcomes → Reward")

    from layer7.agents.outcome_feedback import compute_delayed_reward

    # Case A: Ideal outcome
    r_ideal, b_ideal = compute_delayed_reward(
        readmitted_30d=False, in_hospital_mortality=False,
        had_complication=False, length_of_stay_hrs=5.0,
        satisfaction_score=9.0, ai_decision_overridden=False,
        urgency_level="routine", discharge_type="home"
    )

    # Case B: Readmission (suggests undertriage)
    r_readmit, b_readmit = compute_delayed_reward(
        readmitted_30d=True, in_hospital_mortality=False,
        had_complication=False, length_of_stay_hrs=48.0,
        satisfaction_score=5.0, ai_decision_overridden=True,
        urgency_level="urgent", discharge_type="home"
    )

    # Case C: Mortality (catastrophic — triggers policy review)
    r_mortality, b_mortality = compute_delayed_reward(
        readmitted_30d=False, in_hospital_mortality=True,
        had_complication=True, length_of_stay_hrs=72.0,
        satisfaction_score=None, ai_decision_overridden=False,
        urgency_level="emergency", discharge_type="deceased"
    )

    print(f"\n  Case A — Ideal outcome:")
    print(f"    Reward: {r_ideal:.2f}  (expected: positive, >10)")
    print(f"    Breakdown: {b_ideal}")

    print(f"\n  Case B — Readmission + override:")
    print(f"    Reward: {r_readmit:.2f}  (expected: negative)")
    print(f"    Breakdown: {b_readmit}")

    print(f"\n  Case C — Mortality + complication:")
    print(f"    Reward: {r_mortality:.2f}  (expected: very negative, < -50)")
    print(f"    Breakdown: {b_mortality}")

    print(f"\n  ✅ Ideal > 0: {r_ideal > 0}")
    print(f"  ✅ Readmission negative: {r_readmit < 0}")
    print(f"  ✅ Mortality < -50: {r_mortality < -50}")
    print(f"  ✅ Ideal > readmission > mortality: {r_ideal > r_readmit > r_mortality}")
    print(f"  ✅ No-readmission bonus in ideal: {'no_readmission' in b_ideal}")
    print(f"  ✅ Override penalty applied: {'ai_overridden' in b_readmit}")
    print(f"  ✅ Mortality penalty applied: {'mortality' in b_mortality}")

    # ════════════════════════════════════════════════════════════
    # TEST 2: Record Discharge Outcome (at patient discharge)
    # ════════════════════════════════════════════════════════════
    sep("TEST 2: OutcomeFeedbackAgent — Record Discharge")

    from layer7.agents.outcome_feedback import record_discharge_outcome

    discharge1 = record_discharge_outcome(
        db,
        patient_id=pid,
        appointment_id=appt_id,
        visit_id="VISIT_TEST_001",
        triage_id="TRIAGE_TEST_001",
        note_id="NOTE_TEST_001",
        discharge_type="home",
        length_of_stay_hrs=6.0,
        urgency_level="routine",
    )

    outcome_row = db.query(OutcomeRecord).filter(
        OutcomeRecord.outcome_id == discharge1["outcome_id"]
    ).first()

    print(f"\n  Outcome ID:      {discharge1['outcome_id']}")
    print(f"  Discharge date:  {discharge1['discharge_date']}")
    print(f"  Follow-up due:   {discharge1['followup_due']}")
    print(f"  Status:          {discharge1['status']}")
    print(f"  DB status:       {outcome_row.outcome_status}")
    print(f"  triage_id linked: {outcome_row.triage_id}")
    print(f"  note_id linked:   {outcome_row.note_id}")

    print(f"\n  ✅ Discharge recorded: {discharge1['success']}")
    print(f"  ✅ Status = pending: {outcome_row.outcome_status == 'pending'}")
    print(f"  ✅ triage_id linked to L3: {outcome_row.triage_id == 'TRIAGE_TEST_001'}")
    print(f"  ✅ note_id linked to L2: {outcome_row.note_id == 'NOTE_TEST_001'}")
    print(f"  ✅ Follow-up due 30 days out: {discharge1['followup_due'] is not None}")

    outcome_id_1 = discharge1["outcome_id"]

    # ════════════════════════════════════════════════════════════
    # TEST 3: Update 30-Day Outcome (good outcome)
    # ════════════════════════════════════════════════════════════
    sep("TEST 3: OutcomeFeedbackAgent — 30-Day Follow-Up (Good Outcome)")

    from layer7.agents.outcome_feedback import update_30day_outcome

    followup_good = update_30day_outcome(
        db,
        outcome_id=outcome_id_1,
        readmitted_30d=False,
        in_hospital_mortality=False,
        had_complication=False,
        satisfaction_score=9.0,
        satisfaction_notes="Patient very happy with care. Felt well attended to.",
        ai_decision_overridden=False,
        urgency_level="routine",
        discharge_type="home",
    )

    db.refresh(outcome_row)

    print(f"\n  Success:         {followup_good['success']}")
    print(f"  RL Reward:       {followup_good['rl_reward']:.2f}")
    print(f"  Status:          {followup_good['status']}")
    print(f"  Ready for FL:    {followup_good['ready_for_fl']}")
    print(f"  Breakdown:       {followup_good['breakdown']}")
    print(f"  DB status:       {outcome_row.outcome_status}")

    print(f"\n  ✅ 30-day followup recorded: {followup_good['success']}")
    print(f"  ✅ RL reward > 0 (good outcome): {followup_good['rl_reward'] > 0}")
    print(f"  ✅ Status = complete: {outcome_row.outcome_status == 'complete'}")
    print(f"  ✅ Ready for FL training: {followup_good['ready_for_fl']}")
    print(f"  ✅ Reward breakdown stored in DB: {outcome_row.reward_breakdown is not None}")

    # ════════════════════════════════════════════════════════════
    # TEST 4: Update 30-Day Outcome (bad outcome — readmission)
    # ════════════════════════════════════════════════════════════
    sep("TEST 4: OutcomeFeedbackAgent — 30-Day Follow-Up (Bad: Readmission)")

    # Create second discharge
    p2 = db.query(Patient).offset(1).first() or patient
    discharge2 = record_discharge_outcome(db,
        patient_id=p2.patient_id,
        appointment_id=appt_id,
        discharge_type="home",
        length_of_stay_hrs=48.0,
        urgency_level="urgent",
    )
    outcome_id_2 = discharge2["outcome_id"]

    followup_bad = update_30day_outcome(db,
        outcome_id=outcome_id_2,
        readmitted_30d=True,
        readmission_date="2026-06-05",
        readmission_reason="Worsening chest pain — missed ACS diagnosis",
        in_hospital_mortality=False,
        had_complication=True,
        complication_type="Acute MI post discharge",
        satisfaction_score=3.0,
        ai_decision_overridden=True,
        override_layer="L3_triage",
        override_reason="Nurse upgraded ESI after discharge",
        urgency_level="urgent",
    )

    print(f"\n  RL Reward:       {followup_bad['rl_reward']:.2f}  (expected: negative)")
    print(f"  Breakdown:       {followup_bad['breakdown']}")

    print(f"\n  ✅ Readmission reward negative: {followup_bad['rl_reward'] < 0}")
    print(f"  ✅ Complication penalty applied: {'complication' in followup_bad['breakdown']}")
    print(f"  ✅ Override penalty applied: {'ai_overridden' in followup_bad['breakdown']}")
    print(f"  ✅ Low satisfaction penalty: {'low_satisfaction' in followup_bad['breakdown']}")

    # ════════════════════════════════════════════════════════════
    # TEST 5: Critical Outcome (mortality — triggers flagging)
    # ════════════════════════════════════════════════════════════
    sep("TEST 5: OutcomeFeedbackAgent — Critical Outcome (Mortality Flag)")

    p3 = db.query(Patient).offset(2).first() or patient
    discharge3 = record_discharge_outcome(db,
        patient_id=p3.patient_id,
        discharge_type="deceased",
        length_of_stay_hrs=120.0,
        urgency_level="emergency",
    )
    followup_critical = update_30day_outcome(db,
        outcome_id=discharge3["outcome_id"],
        readmitted_30d=False,
        in_hospital_mortality=True,
        mortality_cause="Septic shock — delayed ICU escalation",
        had_complication=True,
        satisfaction_score=None,
        urgency_level="emergency",
    )

    # Check critical flag was written to audit log
    critical_log = db.query(AuditLog).filter(
        AuditLog.action_type == "critical_outcome_flagged"
    ).order_by(AuditLog.timestamp.desc()).first()

    print(f"\n  RL Reward:       {followup_critical['rl_reward']:.2f}  (expected: < -50)")
    print(f"  Message:         {followup_critical['message'][:60]}")
    print(f"  Critical flagged in audit: {critical_log is not None}")
    if critical_log:
        print(f"  Flag message:    {critical_log.output_summary[:80]}")

    print(f"\n  ✅ Mortality reward < -50: {followup_critical['rl_reward'] <= -50}")
    print(f"  ✅ Critical outcome flagged: {critical_log is not None}")

    # ════════════════════════════════════════════════════════════
    # TEST 6: Collect Outcomes for FL Training (de-identified)
    # ════════════════════════════════════════════════════════════
    sep("TEST 6: OutcomeFeedbackAgent — Collect Outcomes for FL Training")

    from layer7.agents.outcome_feedback import get_outcomes_for_training

    training_data = get_outcomes_for_training(db, limit=100)

    print(f"\n  Outcomes ready for FL: {len(training_data)}")
    for o in training_data[:3]:
        print(f"    outcome_id={o['outcome_id']} | rl_reward={o['rl_reward']:.2f} | breakdown={o['breakdown']}")

    # Verify NO patient names / PHI in the returned data
    has_phi = any("name" in str(o) or "phone" in str(o) for o in training_data)

    print(f"\n  ✅ Outcomes returned: {len(training_data) >= 2}")
    print(f"  ✅ No PHI in training data: {not has_phi}")
    print(f"  ✅ Each has rl_reward: {all('rl_reward' in o for o in training_data)}")
    print(f"  ✅ Each has breakdown: {all('breakdown' in o for o in training_data)}")

    # ════════════════════════════════════════════════════════════
    # TEST 7: Outcome Analytics
    # ════════════════════════════════════════════════════════════
    sep("TEST 7: OutcomeFeedbackAgent — Outcome Analytics Dashboard")

    from layer7.agents.outcome_feedback import get_outcome_analytics

    analytics = get_outcome_analytics(db, days=30)

    print(f"\n  Period:                {analytics.get('period_days', 0)} days")
    print(f"  Total outcomes:        {analytics.get('total_outcomes', 0)}")
    print(f"  Readmission rate:      {analytics.get('readmission_rate_pct', 0):.1f}%")
    print(f"  Mortality rate:        {analytics.get('mortality_rate_pct', 0):.2f}%")
    print(f"  Complication rate:     {analytics.get('complication_rate_pct', 0):.1f}%")
    print(f"  AI override rate:      {analytics.get('ai_override_rate_pct', 0):.1f}%")
    print(f"  Avg satisfaction:      {analytics.get('avg_satisfaction', 0):.1f}/10")
    print(f"  Avg RL reward:         {analytics.get('avg_rl_reward', 0):.2f}")
    print(f"  Quality flag:          {analytics.get('quality_flag', 'N/A')}")

    print(f"\n  ✅ Analytics returned: {isinstance(analytics, dict)}")
    print(f"  ✅ Total outcomes > 0: {analytics.get('total_outcomes', 0) > 0}")
    print(f"  ✅ Readmission rate computed: {'readmission_rate_pct' in analytics}")

    # ════════════════════════════════════════════════════════════
    # TEST 8: FL Round Simulation
    # ════════════════════════════════════════════════════════════
    sep("TEST 8: FederatedLearningCoordinator — FL Round Simulation")

    from layer7.agents.fl_coordinator import run_fl_round

    fl_result = run_fl_round(
        db,
        hospital_name="Apollo Hospital Chennai",
        node_id="node_apollo_chn_001",
        models_to_update=["triage_ppo", "bed_ppo", "staff_ppo", "queue_dqn"],
    )

    print(f"\n  Round ID:       {fl_result['round_id']}")
    print(f"  Round number:   {fl_result['round_number']}")
    print(f"  Node ID:        {fl_result['node_id']}")
    print(f"  Examples used:  {fl_result['examples_used']}")
    print(f"  Models updated: {fl_result['models_updated']}")

    print(f"\n  Aggregation:")
    agg = fl_result.get('aggregation', {})
    print(f"    Method:        {agg.get('aggregation_method')}")
    print(f"    Nodes:         {agg.get('nodes_aggregated')}")
    print(f"    Total examples:{agg.get('total_examples')}")
    print(f"    Privacy:       {agg.get('privacy_guarantee')}")

    print(f"\n  Privacy guarantees:")
    priv = fl_result.get('privacy', {})
    print(f"    Patient data shared: {priv.get('patient_data_shared')}")
    print(f"    DP guarantee:        {priv.get('dp_guarantee')}")
    print(f"    Compression:         {priv.get('compression')}")

    print(f"\n  ✅ FL round completed: {fl_result['success']}")
    print(f"  ✅ Round saved to DB: {db.query(FLRound).filter(FLRound.round_id == fl_result['round_id']).count() == 1}")
    print(f"  ✅ Patient data NOT shared: {priv.get('patient_data_shared') is False}")
    print(f"  ✅ DP guarantee set: {'ε=1.5' in str(priv.get('dp_guarantee',''))}")

    # ════════════════════════════════════════════════════════════
    # TEST 9: FL Round 2 — Multiple Rounds Build History
    # ════════════════════════════════════════════════════════════
    sep("TEST 9: FederatedLearningCoordinator — Second Round (Round History)")

    fl_result2 = run_fl_round(db,
        hospital_name="Fortis Hospital Bangalore",
        node_id="node_fortis_blr_001",
        models_to_update=["triage_ppo", "bed_ppo"],
    )

    from layer7.agents.fl_coordinator import get_fl_history
    history = get_fl_history(db, limit=5)

    print(f"\n  Round 2 ID:     {fl_result2['round_id']}")
    print(f"  Round 2 number: {fl_result2['round_number']}")
    print(f"\n  FL Round History (last {len(history)} rounds):")
    for r in history:
        print(f"    Round {r['round_number']}: {r['models_updated']} | examples={r['examples']} | status={r['status']}")

    print(f"\n  ✅ Round numbers incremented: {fl_result2['round_number'] > fl_result['round_number']}")
    print(f"  ✅ History shows multiple rounds: {len(history) >= 2}")

    # ════════════════════════════════════════════════════════════
    # TEST 10: Gradient Update Records (DP verified)
    # ════════════════════════════════════════════════════════════
    sep("TEST 10: FederatedLearningCoordinator — Gradient Updates (No PHI)")

    grad_updates = db.query(FLGradientUpdate).filter(
        FLGradientUpdate.round_id == fl_result["round_id"]
    ).all()

    print(f"\n  Gradient updates for round {fl_result['round_number']}:")
    for g in grad_updates:
        print(f"    Model: {g.model_name:<15} | examples={g.local_examples_used} "
              f"| reward_mean={g.local_reward_mean:.4f} "
              f"| dp_noise={g.dp_noise_added} | pii={g.contains_pii}")

    all_dp  = all(g.dp_noise_added for g in grad_updates)
    no_pii  = all(not g.contains_pii for g in grad_updates)
    has_cksum = all(g.gradient_checksum is not None for g in grad_updates)

    print(f"\n  ✅ Gradient updates saved: {len(grad_updates) > 0}")
    print(f"  ✅ DP noise applied to ALL: {all_dp}")
    print(f"  ✅ No PII in ANY update: {no_pii}")
    print(f"  ✅ Checksums for tamper detection: {has_cksum}")

    # ════════════════════════════════════════════════════════════
    # TEST 11: Moat Score Computation
    # ════════════════════════════════════════════════════════════
    sep("TEST 11: DataFlywheelTracker — Competitive Moat Score")

    from layer7.agents.data_flywheel import compute_moat_score

    moat_1   = compute_moat_score(active_hospitals=1,   total_examples=100)
    moat_10  = compute_moat_score(active_hospitals=10,  total_examples=5000)
    moat_100 = compute_moat_score(active_hospitals=100, total_examples=500000)

    print(f"\n   1 hospital,    100 examples  → moat = {moat_1:.2f}")
    print(f"  10 hospitals,  5,000 examples → moat = {moat_10:.2f}")
    print(f" 100 hospitals, 500K examples   → moat = {moat_100:.2f}")
    print(f"\n  The flywheel compounds:")
    print(f"  10x hospitals gives {moat_10/max(moat_1,0.001):.1f}x moat score")
    print(f"  100x hospitals gives {moat_100/max(moat_1,0.001):.1f}x moat score")

    print(f"\n  ✅ Moat grows with hospitals: {moat_1 < moat_10 < moat_100}")
    print(f"  ✅ Single hospital moat is low: {moat_1 < 5}")
    print(f"  ✅ 100-hospital moat is strong: {moat_100 > 20}")

    # ════════════════════════════════════════════════════════════
    # TEST 12: Daily Flywheel Record
    # ════════════════════════════════════════════════════════════
    sep("TEST 12: DataFlywheelTracker — Daily Flywheel Snapshot")

    from layer7.agents.data_flywheel import record_daily_flywheel

    flywheel = record_daily_flywheel(db, active_hospitals=2)

    print(f"\n  Date:               {flywheel['date']}")
    print(f"  Active hospitals:   {flywheel['active_hospitals']}")
    print(f"  Total RL examples:  {flywheel['total_rl_examples']}")
    print(f"  Examples today:     {flywheel['examples_today']}")
    print(f"  FL rounds done:     {flywheel['fl_rounds_completed']}")
    print(f"  Moat score:         {flywheel['moat_score']}")
    print(f"  Interpretation:     {flywheel['moat_interpretation']}")

    stat_row = db.query(DataFlywheelStats).order_by(
        DataFlywheelStats.recorded_at.desc()
    ).first()

    print(f"\n  ✅ Flywheel snapshot saved: {stat_row is not None}")
    print(f"  ✅ Moat score computed: {flywheel['moat_score'] >= 0}")
    print(f"  ✅ FL rounds counted: {flywheel['fl_rounds_completed'] >= 2}")
    print(f"  ✅ Interpretation present: {len(flywheel['moat_interpretation']) > 0}")

    # ════════════════════════════════════════════════════════════
    # TEST 13: Flywheel Projection (competitive analysis)
    # ════════════════════════════════════════════════════════════
    sep("TEST 13: DataFlywheelTracker — Competitive Moat Projection")

    from layer7.agents.data_flywheel import get_flywheel_projection

    projection = get_flywheel_projection(db)

    print(f"\n  Current state:")
    curr = projection.get('current', {})
    print(f"    Hospitals:   {curr.get('hospitals')}")
    print(f"    Examples:    {curr.get('examples')}")
    print(f"    Moat score:  {curr.get('moat_score')}")

    print(f"\n  Projections:")
    for p in projection.get('projections', []):
        print(f"    {p['months_from_now']:>2}mo: {p['hospitals']} hospitals | "
              f"{p['total_examples']:>6} examples | moat={p['moat_score']:.1f}")

    print(f"\n  Key insight: {projection.get('key_insight','')[:80]}")
    print(f"\n  ✅ Projection returned: {isinstance(projection, dict)}")
    print(f"  ✅ Future moat grows over time: "
          f"{projection['projections'][-1]['moat_score'] > projection['projections'][0]['moat_score']}")

    # ════════════════════════════════════════════════════════════
    # TEST 14: Full Nightly FL Pipeline
    # ════════════════════════════════════════════════════════════
    sep("TEST 14: Full Nightly FL Pipeline — run_nightly_fl()")

    from layer7.pipeline import run_nightly_fl

    nightly = run_nightly_fl(db,
        hospital_name="UAHIS Test Hospital",
        node_id="node_test_001",
        active_hospitals=2,
    )

    print(f"\n  Success:         {nightly['success']}")
    print(f"  Date:            {nightly['date']}")
    print(f"  FL round:        #{nightly['fl_round'].get('round_number')}")
    print(f"  Examples used:   {nightly['fl_round'].get('examples_used')}")
    print(f"  Moat score:      {nightly['flywheel']['moat_score']}")
    print(f"  Summary:         {nightly['summary'][:70]}")

    analytics_after = nightly['outcome_analytics']
    if analytics_after.get('total_outcomes', 0) > 0:
        print(f"\n  Outcome analytics after FL:")
        print(f"    Total:           {analytics_after['total_outcomes']}")
        print(f"    Readmission:     {analytics_after.get('readmission_rate_pct',0):.1f}%")
        print(f"    Avg RL reward:   {analytics_after.get('avg_rl_reward',0):.2f}")

    print(f"\n  ✅ Nightly FL ran: {nightly['success']}")
    print(f"  ✅ FL round completed: {nightly['fl_round'].get('round_number') is not None}")
    print(f"  ✅ Flywheel recorded: {nightly['flywheel'].get('moat_score') >= 0}")

    # ════════════════════════════════════════════════════════════
    # TEST 15: L7 Dashboard
    # ════════════════════════════════════════════════════════════
    sep("TEST 15: Full Layer 7 Dashboard")

    from layer7.pipeline import get_layer7_dashboard

    dashboard = get_layer7_dashboard(db)

    outcomes_d = dashboard['outcomes']
    fl_d       = dashboard['federated_learning']
    flywheel_d = dashboard['flywheel']

    print(f"\n  ┌─ OUTCOMES ──────────────────────────────")
    print(f"  │  Pending 30-day followup: {outcomes_d['pending_30day_followup']}")
    print(f"  │  Complete:                {outcomes_d['complete']}")
    if outcomes_d['analytics'].get('total_outcomes', 0) > 0:
        print(f"  │  Readmission rate:        {outcomes_d['analytics']['readmission_rate_pct']:.1f}%")
        print(f"  │  Avg RL reward:           {outcomes_d['analytics']['avg_rl_reward']:.2f}")
    print(f"  ├─ FEDERATED LEARNING ───────────────────")
    print(f"  │  Total FL rounds:         {fl_d['total_rounds']}")
    for r in fl_d['recent_rounds'][:2]:
        print(f"  │    Round {r['round_number']}: {r['models_updated']} | status={r['status']}")
    print(f"  └─ FLYWHEEL ─────────────────────────────")
    curr = flywheel_d.get('current', {})
    print(f"     Hospitals:  {curr.get('hospitals',0)}")
    print(f"     Examples:   {curr.get('examples',0)}")
    print(f"     Moat score: {curr.get('moat_score',0)}")

    print(f"\n  ✅ Dashboard returned: {isinstance(dashboard, dict)}")
    print(f"  ✅ All 3 sections present: "
          f"{'outcomes' in dashboard and 'federated_learning' in dashboard and 'flywheel' in dashboard}")
    print(f"  ✅ FL rounds > 0: {fl_d['total_rounds'] > 0}")

    # ════════════════════════════════════════════════════════════
    # TEST 16: Shared Audit Log — L7 writes to L1 table
    # ════════════════════════════════════════════════════════════
    sep("TEST 16: Shared Audit Trail — L7 writes to L1 audit_log")

    l7_logs = db.query(AuditLog).filter(
        AuditLog.agent_name.in_([
            "OutcomeFeedbackAgent",
            "FederatedLearningCoordinator",
            "DataFlywheelTracker",
        ])
    ).order_by(AuditLog.timestamp.desc()).limit(8).all()

    print(f"\n  L7 entries in shared L1 audit_log: {len(l7_logs)}")
    for log in l7_logs[:5]:
        print(f"    [{log.timestamp.strftime('%H:%M:%S')}] {log.agent_name:<30} | {log.action_type}")

    print(f"\n  ✅ L7 writes to shared audit_log: {len(l7_logs) > 0}")
    print(f"  ✅ Multiple L7 agents logged: "
          f"{len(set(l.agent_name for l in l7_logs)) > 1}")

    # ── DB Row Counts ──────────────────────────────────────────
    sep("DB Table Row Counts")
    print(f"\n  outcome_records:        {db.query(OutcomeRecord).count()}")
    print(f"    pending:              {db.query(OutcomeRecord).filter(OutcomeRecord.outcome_status == 'pending').count()}")
    print(f"    complete:             {db.query(OutcomeRecord).filter(OutcomeRecord.outcome_status == 'complete').count()}")
    print(f"  fl_rounds:              {db.query(FLRound).count()}")
    print(f"  fl_gradient_updates:    {db.query(FLGradientUpdate).count()}")
    print(f"  data_flywheel_stats:    {db.query(DataFlywheelStats).count()}")
    print(f"  audit_log (L7 entries): {len(l7_logs)}")

    db.close()

    sep("✅ All Layer 7 Tests Complete")
    print("""
  Layer 7 — What was tested:
  ┌─ Delayed reward function (ideal / readmission / mortality)
  ├─ Record discharge (status=pending, links to L2/L3)
  ├─ 30-day follow-up — good outcome (+reward)
  ├─ 30-day follow-up — bad outcome (readmission, -reward)
  ├─ Critical outcome (mortality flagged in audit)
  ├─ De-identified outcomes for FL training (no PHI)
  ├─ Outcome analytics dashboard (30-day window)
  ├─ FL round simulation (FedAvg + differential privacy)
  ├─ Multiple FL rounds build history
  ├─ Gradient updates verified (DP=True, PII=False)
  ├─ Moat score computation (1 / 10 / 100 hospitals)
  ├─ Daily flywheel snapshot
  ├─ Competitive moat projection (12-month forecast)
  ├─ Full nightly FL pipeline (run_nightly_fl)
  ├─ Full L7 dashboard
  └─ Shared L1 audit_log write verification
    """)


if __name__ == "__main__":
    main()