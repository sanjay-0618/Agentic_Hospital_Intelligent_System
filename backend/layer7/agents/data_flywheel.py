"""
UAHIS Layer 7 — Data Flywheel Tracker
═══════════════════════════════════════
Tracks the competitive moat growing over time.

The flywheel:
  More hospitals → More patient data → Better RL models
  → Better outcomes → More hospitals want to join → Repeat

Flywheel formula (moat score):
  moat = log(hospitals) × log(cumulative_examples) × avg_improvement_factor

After 1  hospital:  moat ≈ 0 (no network effect yet)
After 10 hospitals: moat ≈ medium (growing advantage)
After 100 hospitals: moat ≈ very high (nearly impossible to replicate)

This module:
  • Records daily flywheel statistics
  • Computes moat score
  • Shows how each new hospital multiplies value for all others
  • Projects when new competitors become unable to catch up
"""

import math
import json
from datetime import datetime, timedelta
from sqlalchemy.orm import Session

from layer1.db.models import new_id, AuditLog
from layer7.db.models import DataFlywheelStats, FLRound, OutcomeRecord


def compute_moat_score(
    active_hospitals: int,
    total_examples: int,
    avg_improvement: float = 1.0,
) -> float:
    """
    Computes the competitive moat score.
    Formula: log(hospitals + 1) × log(examples + 1) × improvement_factor
    Scale: 0 (no moat) → 10+ (strong moat) → 100+ (unassailable)
    """
    if active_hospitals <= 0 or total_examples <= 0:
        return 0.0
    return round(
        math.log(active_hospitals + 1) *
        math.log(total_examples + 1) *
        max(avg_improvement, 0.1),
        2
    )


def record_daily_flywheel(db: Session, active_hospitals: int = 1) -> dict:
    """
    Records today's flywheel statistics.
    Called nightly after the FL round completes.
    """
    today = datetime.utcnow().strftime("%Y-%m-%d")

    # Count total outcomes (= RL training examples)
    total_examples = db.query(OutcomeRecord).filter(
        OutcomeRecord.outcome_status == "complete"
    ).count()

    # Count outcomes today
    examples_today = db.query(OutcomeRecord).filter(
        OutcomeRecord.outcome_status == "complete",
        OutcomeRecord.recorded_at >= datetime.utcnow().replace(hour=0, minute=0, second=0),
    ).count()

    # 7-day rolling average examples/day
    week_ago = datetime.utcnow() - timedelta(days=7)
    week_examples = db.query(OutcomeRecord).filter(
        OutcomeRecord.recorded_at >= week_ago,
        OutcomeRecord.outcome_status == "complete",
    ).count()
    examples_per_day_avg = round(week_examples / 7.0, 1)

    # FL stats
    fl_rounds = db.query(FLRound).filter(FLRound.status == "complete").count()
    last_round = db.query(FLRound).order_by(FLRound.round_number.desc()).first()

    # Outcome quality metrics
    outcomes = db.query(OutcomeRecord).filter(
        OutcomeRecord.outcome_status == "complete",
        OutcomeRecord.readmitted_30d != None,
    ).all()

    total_o = len(outcomes)
    readmission_rate = (
        sum(1 for o in outcomes if o.readmitted_30d) / max(total_o, 1) * 100
    ) if outcomes else None

    satisfaction_vals = [o.satisfaction_score for o in outcomes if o.satisfaction_score]
    avg_satisfaction = (
        sum(satisfaction_vals) / len(satisfaction_vals) if satisfaction_vals else None
    )

    # Triage accuracy (proxy: how often was AI NOT overridden)
    override_rate = (
        sum(1 for o in outcomes if o.ai_decision_overridden) / max(total_o, 1) * 100
    ) if outcomes else None
    triage_accuracy = round(100 - (override_rate or 0), 1)

    # Moat score
    avg_reward = None
    if last_round and last_round.avg_reward_after:
        avg_reward = last_round.avg_reward_after
    moat = compute_moat_score(
        active_hospitals=active_hospitals,
        total_examples=total_examples,
        avg_improvement=max(0.5, (avg_reward or 5.0) / 10.0),
    )

    # Save stats
    stat = DataFlywheelStats(
        stat_id=new_id(),
        recorded_date=today,
        active_hospitals=active_hospitals,
        total_nodes=active_hospitals,
        total_rl_examples=total_examples,
        examples_today=examples_today,
        examples_per_day_avg=examples_per_day_avg,
        avg_triage_accuracy=triage_accuracy,
        avg_queue_reduction=None,
        avg_readmission_rate=round(readmission_rate, 1) if readmission_rate else None,
        fl_rounds_completed=fl_rounds,
        last_fl_round_id=last_round.round_id if last_round else None,
        moat_score=moat,
    )
    db.add(stat)

    db.add(AuditLog(
        log_id=new_id(), agent_name="DataFlywheelTracker",
        action_type="flywheel_snapshot",
        input_summary=f"date={today}, hospitals={active_hospitals}",
        output_summary=(
            f"total_examples={total_examples} | "
            f"today={examples_today} | "
            f"moat_score={moat} | "
            f"fl_rounds={fl_rounds}"
        ),
        confidence=1.0,
    ))
    db.commit()

    return {
        "date":                  today,
        "active_hospitals":      active_hospitals,
        "total_rl_examples":     total_examples,
        "examples_today":        examples_today,
        "examples_per_day_avg":  examples_per_day_avg,
        "fl_rounds_completed":   fl_rounds,
        "model_quality": {
            "triage_accuracy_pct": triage_accuracy,
            "readmission_rate_pct": round(readmission_rate, 1) if readmission_rate else "pending",
            "avg_satisfaction":     round(avg_satisfaction, 1) if avg_satisfaction else "pending",
        },
        "moat_score":           moat,
        "moat_interpretation":  _interpret_moat(moat, active_hospitals, total_examples),
    }


def _interpret_moat(moat: float, hospitals: int, examples: int) -> str:
    if moat == 0:
        return "🟡 No moat yet. Need first patient outcomes (30 days after deployment)."
    elif moat < 2:
        return f"🟡 Early moat forming. {hospitals} hospital(s), {examples} examples. Competitor could still catch up."
    elif moat < 5:
        return f"🟢 Growing moat. {hospitals} hospital(s), {examples:,} examples. Catching up takes 6+ months."
    elif moat < 15:
        return f"🟢 Strong moat. {hospitals} hospital(s), {examples:,} examples. Competitor needs 12+ months."
    else:
        return f"🔵 Unassailable moat. {hospitals} hospital(s), {examples:,} examples. No new entrant can replicate this."


def get_flywheel_projection(db: Session) -> dict:
    """
    Projects flywheel growth assuming steady hospital onboarding.
    Shows how the moat compounds over time.
    """
    current = db.query(DataFlywheelStats).order_by(
        DataFlywheelStats.recorded_date.desc()
    ).first()

    base_hospitals = current.active_hospitals if current else 1
    base_examples  = current.total_rl_examples if current else 0
    daily_rate     = current.examples_per_day_avg if current else 10.0

    # Assume: 1 new hospital per month, each generating 500 patients/day
    projections = []
    for months in [1, 3, 6, 12, 24]:
        proj_hospitals = base_hospitals + months
        proj_examples  = base_examples + int(daily_rate * 30 * months * proj_hospitals)
        proj_moat      = compute_moat_score(proj_hospitals, proj_examples)
        projections.append({
            "months_from_now":  months,
            "hospitals":        proj_hospitals,
            "total_examples":   proj_examples,
            "examples_per_day": int(daily_rate * proj_hospitals),
            "moat_score":       proj_moat,
            "interpretation":   _interpret_moat(proj_moat, proj_hospitals, proj_examples),
        })

    return {
        "current": {
            "hospitals":    base_hospitals,
            "examples":     base_examples,
            "daily_rate":   daily_rate,
            "moat_score":   current.moat_score if current else 0,
        },
        "projections": projections,
        "key_insight": (
            f"At 10 hospitals: {compute_moat_score(10, base_examples + int(daily_rate*300*10)):.1f} moat score. "
            "A competitor starting today would need 12+ months to reach this."
        ),
    }