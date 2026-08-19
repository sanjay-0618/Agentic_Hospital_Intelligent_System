"""
UAHIS Layer 7 — Federated Learning & Data Flywheel Pipeline
════════════════════════════════════════════════════════════
Orchestrates both Layer 7 agents.

Three workflows:

1. DISCHARGE HOOK — called when patient leaves hospital
   record_patient_discharge(db, patient_id, appointment_id, ...)
   → Creates outcome record (status=pending, 30-day follow-up due)

2. FOLLOW-UP — called 30 days post-discharge
   complete_patient_outcome(db, outcome_id, ...)
   → Fills in clinical outcomes, computes RL reward signal

3. NIGHTLY FL ROUND — called at 2am daily
   run_nightly_fl(db)
   → Collects completed outcomes → trains local models
   → Simulates FedAvg → updates flywheel stats

Integration with other layers:

  L1 (Booking confirmed) → No L7 action needed

  L3 (Triage done) → triage_id stored in outcome when patient discharged

  L4 (Visit complete) → call record_patient_discharge()

  L5 (Patient discharged) → triggers record_patient_discharge()

  L6 (Compliance) → L7 reads compliance_records for override detection
"""

from datetime import datetime, timedelta
from sqlalchemy.orm import Session

from layer7.db.models import create_layer7_tables, OutcomeRecord
from layer7.agents.outcome_feedback import (
    record_discharge_outcome, update_30day_outcome,
    get_outcomes_for_training, get_outcome_analytics
)
from layer7.agents.fl_coordinator import run_fl_round, get_fl_history
from layer7.agents.data_flywheel import record_daily_flywheel, get_flywheel_projection


def record_patient_discharge(
    db: Session,
    patient_id: str,
    appointment_id: str = None,
    visit_id: str = None,
    triage_id: str = None,
    note_id: str = None,
    discharge_type: str = "home",
    length_of_stay_hrs: float = None,
    urgency_level: str = "routine",
) -> dict:
    """
    Call this when a patient is discharged.
    Creates an outcome record — 30-day follow-up pending.

    Integration from L5 bed_allocation.py:
        from layer7.pipeline import record_patient_discharge
        record_patient_discharge(db, patient_id=..., visit_id=...)

    Integration from L4 task_manager.py (when discharge task done):
        from layer7.pipeline import record_patient_discharge
        record_patient_discharge(db, patient_id=..., visit_id=visit_id)
    """
    return record_discharge_outcome(
        db,
        patient_id=patient_id,
        appointment_id=appointment_id,
        visit_id=visit_id,
        triage_id=triage_id,
        note_id=note_id,
        discharge_type=discharge_type,
        length_of_stay_hrs=length_of_stay_hrs,
        urgency_level=urgency_level,
    )


def complete_patient_outcome(
    db: Session,
    outcome_id: str,
    readmitted_30d: bool = False,
    in_hospital_mortality: bool = False,
    had_complication: bool = False,
    satisfaction_score: float = None,
    ai_decision_overridden: bool = False,
    override_layer: str = None,
    discharge_type: str = "home",
    urgency_level: str = "routine",
    **kwargs,
) -> dict:
    """
    Call 30 days after discharge to complete the outcome record.
    This is what feeds the RL reward signal back into training.
    """
    return update_30day_outcome(
        db,
        outcome_id=outcome_id,
        readmitted_30d=readmitted_30d,
        in_hospital_mortality=in_hospital_mortality,
        had_complication=had_complication,
        satisfaction_score=satisfaction_score,
        ai_decision_overridden=ai_decision_overridden,
        override_layer=override_layer,
        discharge_type=discharge_type,
        urgency_level=urgency_level,
        **kwargs,
    )


def run_nightly_fl(
    db: Session,
    hospital_name: str = "UAHIS Hospital Node 1",
    node_id: str = "node_001",
    active_hospitals: int = 1,
) -> dict:
    """
    Full nightly FL pipeline:
    1. Run FL round (collect outcomes → train → FedAvg)
    2. Record flywheel stats
    3. Return full summary

    Schedule this to run at ~2am daily using:
      - cron job: 0 2 * * * python -c "from layer7.pipeline import run_nightly_fl; ..."
      - APScheduler: scheduler.add_job(run_nightly_fl, 'cron', hour=2)
      - Or trigger manually via POST /layer7/fl/run
    """
    print(f"\n{'═'*55}")
    print(f"  UAHIS Layer 7 — Nightly FL Run")
    print(f"  {datetime.utcnow().strftime('%A, %d %b %Y %H:%M UTC')}")
    print(f"{'═'*55}")

    # Step 1: FL Round
    fl_result = run_fl_round(
        db,
        hospital_name=hospital_name,
        node_id=node_id,
    )

    # Step 2: Flywheel stats
    flywheel = record_daily_flywheel(db, active_hospitals=active_hospitals)

    # Step 3: Outcome analytics
    analytics = get_outcome_analytics(db, days=30)

    print(f"\n  Flywheel moat score: {flywheel['moat_score']}")
    print(f"  {flywheel['moat_interpretation']}")

    return {
        "success":       fl_result.get("success", False),
        "date":          datetime.utcnow().strftime("%Y-%m-%d"),
        "fl_round":      fl_result,
        "flywheel":      flywheel,
        "outcome_analytics": analytics,
        "summary": (
            f"FL Round {fl_result.get('round_number')} complete. "
            f"{fl_result.get('examples_used', 0)} outcomes used. "
            f"{fl_result.get('models_updated', 0)} models updated. "
            f"Moat score: {flywheel['moat_score']}."
        ),
    }


def get_layer7_dashboard(db: Session) -> dict:
    """Full Layer 7 dashboard: outcomes + FL history + flywheel projection."""
    analytics   = get_outcome_analytics(db, days=30)
    fl_history  = get_fl_history(db, limit=5)
    projection  = get_flywheel_projection(db)

    pending_outcomes = db.query(OutcomeRecord).filter(
        OutcomeRecord.outcome_status == "pending"
    ).count()
    complete_outcomes = db.query(OutcomeRecord).filter(
        OutcomeRecord.outcome_status == "complete"
    ).count()

    return {
        "timestamp":        datetime.utcnow().isoformat(),
        "outcomes": {
            "pending_30day_followup": pending_outcomes,
            "complete":               complete_outcomes,
            "analytics":              analytics,
        },
        "federated_learning": {
            "recent_rounds": fl_history,
            "total_rounds":  len(fl_history),
        },
        "flywheel": projection,
    }