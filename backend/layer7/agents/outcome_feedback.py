"""
UAHIS Layer 7 — Agent 1: Outcome Feedback Agent
═════════════════════════════════════════════════
What it does:
  • Tracks real clinical outcomes 30 days post-discharge
  • Links outcomes back to specific agent decisions via audit trail
  • Converts outcomes into DELAYED REWARD SIGNALS for RL policies
  • This is what transforms UAHIS from a chatbot into a LEARNING system

The reward loop:
  Decision made (L3 triage assigns ESI-2)
       ↓ 30 days later
  Outcome collected (patient: no readmission, satisfied, no complications)
       ↓
  Reward computed: +5 (correct triage) +3 (no readmission) +2 (satisfied)
       ↓
  Reward fed back to RL policy as offline training signal
       ↓
  Next FL round incorporates this outcome → global model improves

Key metrics tracked:
  - 30-day readmission rate (most important: <10% is good)
  - In-hospital mortality
  - Length of stay (shorter = better for routine cases)
  - Patient satisfaction (0-10)
  - Clinician override rate (high rate = agent needs retraining)
  - Complication rates
"""

from datetime import datetime, timedelta
from sqlalchemy.orm import Session
import json

from layer1.db.models import new_id, AuditLog, Patient, Appointment
from layer7.db.models import OutcomeRecord


# ─────────────────────────────────────────────
# REWARD FUNCTION
# Converts clinical outcomes into RL reward signal
# This links real-world results to agent decisions
# ─────────────────────────────────────────────

def compute_delayed_reward(
    readmitted_30d: bool,
    in_hospital_mortality: bool,
    had_complication: bool,
    length_of_stay_hrs: float,
    satisfaction_score: float,
    ai_decision_overridden: bool,
    urgency_level: str = "routine",
    discharge_type: str = "home",
) -> tuple:
    """
    Computes final delayed reward from real clinical outcomes.
    Returns (total_reward, breakdown_dict)

    Reward scale:
      +10   no readmission, no complication (ideal outcome)
      +5    good LOS, patient satisfied
      -20   30-day readmission (suggests undertriage or poor plan)
      -50   in-hospital mortality (catastrophic — triggers policy review)
      -10   serious complication
      -5    patient dissatisfied (score < 4)
      -3    clinician overrode AI decision
      +2    efficient LOS (routine patient discharged same day)
    """
    reward = 0.0
    breakdown = {}

    # Readmission
    if readmitted_30d:
        reward -= 20.0
        breakdown["readmission"] = -20.0
    else:
        reward += 10.0
        breakdown["no_readmission"] = +10.0

    # Mortality
    if in_hospital_mortality:
        reward -= 50.0
        breakdown["mortality"] = -50.0
        # This flags the case for immediate policy review

    # Complication
    if had_complication:
        reward -= 10.0
        breakdown["complication"] = -10.0

    # Length of stay efficiency
    if length_of_stay_hrs and urgency_level == "routine":
        if length_of_stay_hrs <= 6:
            reward += 2.0
            breakdown["efficient_los"] = +2.0
        elif length_of_stay_hrs > 72:
            reward -= 2.0
            breakdown["prolonged_los"] = -2.0

    # Satisfaction
    if satisfaction_score is not None:
        if satisfaction_score >= 8:
            reward += 5.0
            breakdown["high_satisfaction"] = +5.0
        elif satisfaction_score < 4:
            reward -= 5.0
            breakdown["low_satisfaction"] = -5.0

    # AI override penalty
    if ai_decision_overridden:
        reward -= 3.0
        breakdown["ai_overridden"] = -3.0

    return round(reward, 2), breakdown


# ─────────────────────────────────────────────
# CREATE OUTCOME RECORD (at discharge)
# ─────────────────────────────────────────────

def record_discharge_outcome(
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
    Called at patient discharge. Creates an outcome record with status=pending.
    The 30-day outcomes are filled in later via update_30day_outcome().

    Integration — call from L4/L5 after discharge:
        from layer7.agents.outcome_feedback import record_discharge_outcome
        record_discharge_outcome(db, patient_id=..., appointment_id=..., visit_id=...)
    """
    from datetime import date

    discharge_date  = datetime.utcnow().strftime("%Y-%m-%d")
    followup_due    = (datetime.utcnow() + timedelta(days=30)).strftime("%Y-%m-%d")

    outcome = OutcomeRecord(
        outcome_id=new_id(),
        patient_id=patient_id,
        appointment_id=appointment_id,
        visit_id=visit_id,
        triage_id=triage_id,
        note_id=note_id,
        discharge_date=discharge_date,
        discharge_type=discharge_type,
        length_of_stay_hrs=length_of_stay_hrs,
        outcome_status="pending",
        followup_due_date=followup_due,
        urgency_level=urgency_level if hasattr(OutcomeRecord, 'urgency_level') else None,
    )
    db.add(outcome)

    db.add(AuditLog(
        log_id=new_id(), agent_name="OutcomeFeedbackAgent",
        patient_id=patient_id, action_type="discharge_outcome_created",
        input_summary=f"appt={appointment_id}, type={discharge_type}, los={length_of_stay_hrs}h",
        output_summary=f"outcome_id={outcome.outcome_id}, followup_due={followup_due}",
        confidence=1.0,
    ))
    db.commit()
    db.refresh(outcome)

    return {
        "success":      True,
        "outcome_id":   outcome.outcome_id,
        "discharge_date": discharge_date,
        "followup_due": followup_due,
        "status":       "pending",
        "message":      f"Outcome record created. 30-day follow-up due: {followup_due}",
    }


# ─────────────────────────────────────────────
# UPDATE 30-DAY OUTCOMES
# Called at follow-up (30 days post-discharge)
# ─────────────────────────────────────────────

def update_30day_outcome(
    db: Session,
    outcome_id: str,
    readmitted_30d: bool = False,
    readmission_date: str = None,
    readmission_reason: str = None,
    in_hospital_mortality: bool = False,
    mortality_cause: str = None,
    had_complication: bool = False,
    complication_type: str = None,
    satisfaction_score: float = None,
    satisfaction_notes: str = None,
    ai_decision_overridden: bool = False,
    override_layer: str = None,
    override_reason: str = None,
    urgency_level: str = "routine",
    discharge_type: str = "home",
) -> dict:
    """
    Fills in the 30-day clinical outcomes.
    Computes RL reward signal.
    Marks outcome as complete → ready for FL training round.
    """
    outcome = db.query(OutcomeRecord).filter(
        OutcomeRecord.outcome_id == outcome_id
    ).first()

    if not outcome:
        return {"success": False, "error": f"Outcome {outcome_id} not found"}

    # Fill outcomes
    outcome.readmitted_30d          = readmitted_30d
    outcome.readmission_date        = readmission_date
    outcome.readmission_reason      = readmission_reason
    outcome.in_hospital_mortality   = in_hospital_mortality
    outcome.mortality_cause         = mortality_cause
    outcome.had_complication        = had_complication
    outcome.complication_type       = complication_type
    outcome.satisfaction_score      = satisfaction_score
    outcome.satisfaction_notes      = satisfaction_notes
    outcome.ai_decision_overridden  = ai_decision_overridden
    outcome.override_layer          = override_layer
    outcome.override_reason         = override_reason
    outcome.outcome_status          = "complete"

    # Compute delayed reward
    reward, breakdown = compute_delayed_reward(
        readmitted_30d=readmitted_30d,
        in_hospital_mortality=in_hospital_mortality,
        had_complication=had_complication,
        length_of_stay_hrs=outcome.length_of_stay_hrs or 0,
        satisfaction_score=satisfaction_score or 7.0,
        ai_decision_overridden=ai_decision_overridden,
        urgency_level=urgency_level,
        discharge_type=discharge_type,
    )
    outcome.rl_reward_signal = reward
    outcome.reward_breakdown = json.dumps(breakdown)

    db.add(AuditLog(
        log_id=new_id(), agent_name="OutcomeFeedbackAgent",
        patient_id=outcome.patient_id, action_type="30day_outcome_recorded",
        input_summary=f"readmitted={readmitted_30d}, mortality={in_hospital_mortality}, satisfaction={satisfaction_score}",
        output_summary=f"rl_reward={reward:.2f}, breakdown={json.dumps(breakdown)[:100]}",
        confidence=1.0,
    ))
    db.commit()

    # Flag critical cases for immediate review
    if in_hospital_mortality or (readmitted_30d and outcome.triage_id):
        _flag_critical_outcome(db, outcome, reward)

    return {
        "success":      True,
        "outcome_id":   outcome_id,
        "rl_reward":    reward,
        "breakdown":    breakdown,
        "status":       "complete",
        "ready_for_fl": True,
        "message":      (
            "⚠️ CRITICAL: Mortality case flagged for policy review."
            if in_hospital_mortality else
            f"Outcome recorded. RL reward: {reward:.2f}. Ready for next FL round."
        ),
    }


def _flag_critical_outcome(db: Session, outcome: OutcomeRecord, reward: float):
    """Flag critical outcomes (mortality, readmission) for immediate clinical review."""
    db.add(AuditLog(
        log_id=new_id(), agent_name="OutcomeFeedbackAgent",
        patient_id=outcome.patient_id, action_type="critical_outcome_flagged",
        input_summary=f"outcome_id={outcome.outcome_id}",
        output_summary=(
            f"CRITICAL OUTCOME: mortality={outcome.in_hospital_mortality}, "
            f"readmission={outcome.readmitted_30d}, reward={reward:.2f}. "
            "Flagged for RL policy review and clinical audit."
        ),
        confidence=1.0,
    ))
    db.commit()


# ─────────────────────────────────────────────
# COLLECT READY OUTCOMES FOR FL TRAINING
# ─────────────────────────────────────────────

def get_outcomes_for_training(
    db: Session,
    limit: int = 500,
    since_date: str = None,
) -> list:
    """
    Returns completed outcomes ready to be used as RL training signals.
    Called by the FL Coordinator before each training round.
    Returns de-identified reward signals (no patient names/PHI).
    """
    q = db.query(OutcomeRecord).filter(
        OutcomeRecord.outcome_status == "complete",
        OutcomeRecord.rl_reward_signal != None,
    )
    if since_date:
        q = q.filter(OutcomeRecord.recorded_at >= datetime.strptime(since_date, "%Y-%m-%d"))

    outcomes = q.order_by(OutcomeRecord.recorded_at.desc()).limit(limit).all()

    # Return de-identified: only IDs and reward signals (NO PHI)
    return [
        {
            "outcome_id":    o.outcome_id,
            "visit_id":      o.visit_id,        # links to L4 task
            "triage_id":     o.triage_id,       # links to L3 decision
            "note_id":       o.note_id,         # links to L2 decision
            "rl_reward":     o.rl_reward_signal,
            "breakdown":     json.loads(o.reward_breakdown or "{}"),
            "override_layer": o.override_layer,
        }
        for o in outcomes
    ]


# ─────────────────────────────────────────────
# OUTCOME ANALYTICS
# ─────────────────────────────────────────────

def get_outcome_analytics(db: Session, days: int = 30) -> dict:
    """Returns aggregate outcome metrics for the last N days."""
    since = datetime.utcnow() - timedelta(days=days)
    outcomes = db.query(OutcomeRecord).filter(
        OutcomeRecord.recorded_at >= since,
        OutcomeRecord.outcome_status == "complete",
    ).all()

    if not outcomes:
        return {"message": "No completed outcomes yet.", "total": 0}

    total             = len(outcomes)
    readmissions      = sum(1 for o in outcomes if o.readmitted_30d)
    mortalities       = sum(1 for o in outcomes if o.in_hospital_mortality)
    complications     = sum(1 for o in outcomes if o.had_complication)
    overrides         = sum(1 for o in outcomes if o.ai_decision_overridden)
    satisfaction_vals = [o.satisfaction_score for o in outcomes if o.satisfaction_score]
    rewards           = [o.rl_reward_signal for o in outcomes if o.rl_reward_signal]
    los_vals          = [o.length_of_stay_hrs for o in outcomes if o.length_of_stay_hrs]

    return {
        "period_days":          days,
        "total_outcomes":       total,
        "readmission_rate_pct": round((readmissions / total) * 100, 1),
        "mortality_rate_pct":   round((mortalities / total) * 100, 2),
        "complication_rate_pct": round((complications / total) * 100, 1),
        "ai_override_rate_pct": round((overrides / total) * 100, 1),
        "avg_satisfaction":     round(sum(satisfaction_vals) / max(len(satisfaction_vals), 1), 1),
        "avg_rl_reward":        round(sum(rewards) / max(len(rewards), 1), 2),
        "avg_length_of_stay_hrs": round(sum(los_vals) / max(len(los_vals), 1), 1),
        "outcomes_ready_for_fl": len(rewards),
        "quality_flag": (
            "⚠️ HIGH readmission rate — review triage policy"
            if readmissions / total > 0.10 else
            "✅ Readmission rate within target (<10%)"
        ),
    }