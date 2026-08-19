"""
UAHIS Layer 7 — API Routes (Federated Learning & Data Flywheel)

POST /layer7/outcome/discharge          → record patient discharge
POST /layer7/outcome/complete           → fill 30-day outcomes
GET  /layer7/outcome/{outcome_id}       → view outcome record
GET  /layer7/outcome/patient/{id}       → outcomes for a patient
GET  /layer7/outcome/analytics          → aggregate outcome metrics

POST /layer7/fl/run                     → trigger FL round manually
GET  /layer7/fl/history                 → FL round history
GET  /layer7/fl/round/{round_id}        → specific round details

GET  /layer7/flywheel                   → flywheel stats + projection
GET  /layer7/flywheel/moat              → competitive moat score

GET  /layer7/dashboard                  → full L7 dashboard
"""

from fastapi import APIRouter, HTTPException, Depends, BackgroundTasks
from pydantic import BaseModel
from typing import Optional
from sqlalchemy.orm import Session
from datetime import datetime

from layer1.db.models import get_db
from layer7.db.models import (
    create_layer7_tables, OutcomeRecord, FLRound, FLGradientUpdate, DataFlywheelStats
)
from layer7.pipeline import (
    record_patient_discharge, complete_patient_outcome,
    run_nightly_fl, get_layer7_dashboard
)
from layer7.agents.outcome_feedback import get_outcome_analytics, get_outcomes_for_training
from layer7.agents.fl_coordinator import get_fl_history
from layer7.agents.data_flywheel import get_flywheel_projection, record_daily_flywheel

router = APIRouter(prefix="/layer7", tags=["Layer 7 — Federated Learning & Data Flywheel"])


# ─────────────────────────────────────────────
# REQUEST MODELS
# ─────────────────────────────────────────────

class DischargeRequest(BaseModel):
    patient_id:         str
    appointment_id:     Optional[str] = None
    visit_id:           Optional[str] = None
    triage_id:          Optional[str] = None
    note_id:            Optional[str] = None
    discharge_type:     str = "home"
    length_of_stay_hrs: Optional[float] = None
    urgency_level:      str = "routine"

class OutcomeCompleteRequest(BaseModel):
    outcome_id:             str
    readmitted_30d:         bool = False
    readmission_date:       Optional[str] = None
    readmission_reason:     Optional[str] = None
    in_hospital_mortality:  bool = False
    mortality_cause:        Optional[str] = None
    had_complication:       bool = False
    complication_type:      Optional[str] = None
    satisfaction_score:     Optional[float] = None
    satisfaction_notes:     Optional[str] = None
    ai_decision_overridden: bool = False
    override_layer:         Optional[str] = None
    override_reason:        Optional[str] = None
    urgency_level:          str = "routine"
    discharge_type:         str = "home"

class FLRunRequest(BaseModel):
    hospital_name:    str = "UAHIS Hospital Node 1"
    node_id:          str = "node_001"
    active_hospitals: int = 1


# ─────────────────────────────────────────────
# STARTUP
# ─────────────────────────────────────────────

@router.on_event("startup")
def startup_l7():
    create_layer7_tables()


# ─────────────────────────────────────────────
# OUTCOME ROUTES
# ─────────────────────────────────────────────

@router.post("/outcome/discharge")
def discharge_endpoint(req: DischargeRequest, db: Session = Depends(get_db)):
    """
    Record patient discharge. Creates outcome record (30-day follow-up pending).
    Call this from L5 when patient leaves the hospital.
    """
    return record_patient_discharge(
        db,
        patient_id=req.patient_id,
        appointment_id=req.appointment_id,
        visit_id=req.visit_id,
        triage_id=req.triage_id,
        note_id=req.note_id,
        discharge_type=req.discharge_type,
        length_of_stay_hrs=req.length_of_stay_hrs,
        urgency_level=req.urgency_level,
    )


@router.post("/outcome/complete")
def complete_outcome_endpoint(req: OutcomeCompleteRequest, db: Session = Depends(get_db)):
    """
    Fill in 30-day clinical outcomes. Computes RL reward signal.
    Call 30 days after discharge (or whenever follow-up data is available).
    """
    result = complete_patient_outcome(
        db,
        outcome_id=req.outcome_id,
        readmitted_30d=req.readmitted_30d,
        readmission_date=req.readmission_date,
        readmission_reason=req.readmission_reason,
        in_hospital_mortality=req.in_hospital_mortality,
        mortality_cause=req.mortality_cause,
        had_complication=req.had_complication,
        complication_type=req.complication_type,
        satisfaction_score=req.satisfaction_score,
        satisfaction_notes=req.satisfaction_notes,
        ai_decision_overridden=req.ai_decision_overridden,
        override_layer=req.override_layer,
        override_reason=req.override_reason,
        urgency_level=req.urgency_level,
        discharge_type=req.discharge_type,
    )
    if not result.get("success"):
        raise HTTPException(404, result.get("error"))
    return result


@router.get("/outcome/{outcome_id}")
def get_outcome(outcome_id: str, db: Session = Depends(get_db)):
    """View a specific outcome record."""
    o = db.query(OutcomeRecord).filter(OutcomeRecord.outcome_id == outcome_id).first()
    if not o:
        raise HTTPException(404, "Outcome record not found")
    return {
        "outcome_id":           o.outcome_id,
        "patient_id":           o.patient_id,
        "appointment_id":       o.appointment_id,
        "visit_id":             o.visit_id,
        "triage_id":            o.triage_id,
        "discharge_date":       o.discharge_date,
        "discharge_type":       o.discharge_type,
        "length_of_stay_hrs":   o.length_of_stay_hrs,
        "status":               o.outcome_status,
        "followup_due":         o.followup_due_date,
        "outcomes": {
            "readmitted_30d":        o.readmitted_30d,
            "in_hospital_mortality": o.in_hospital_mortality,
            "had_complication":      o.had_complication,
            "satisfaction_score":    o.satisfaction_score,
            "ai_overridden":         o.ai_decision_overridden,
        },
        "rl_reward_signal":     o.rl_reward_signal,
        "reward_breakdown":     o.reward_breakdown,
        "recorded_at":          o.recorded_at.isoformat(),
    }


@router.get("/outcome/patient/{patient_id}")
def patient_outcomes(patient_id: str, db: Session = Depends(get_db)):
    """All outcome records for a patient."""
    outcomes = db.query(OutcomeRecord).filter(
        OutcomeRecord.patient_id == patient_id
    ).order_by(OutcomeRecord.recorded_at.desc()).all()
    return {
        "patient_id": patient_id,
        "count":      len(outcomes),
        "outcomes": [
            {
                "outcome_id":     o.outcome_id,
                "discharge_date": o.discharge_date,
                "status":         o.outcome_status,
                "rl_reward":      o.rl_reward_signal,
                "readmitted":     o.readmitted_30d,
                "satisfaction":   o.satisfaction_score,
            }
            for o in outcomes
        ],
    }


@router.get("/outcome/analytics")
def outcome_analytics(days: int = 30, db: Session = Depends(get_db)):
    """Aggregate outcome metrics for the last N days."""
    return get_outcome_analytics(db, days=days)


# ─────────────────────────────────────────────
# FEDERATED LEARNING ROUTES
# ─────────────────────────────────────────────

@router.post("/fl/run")
def run_fl_endpoint(req: FLRunRequest, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    """
    Trigger a federated learning round.
    In production: runs nightly at 2am automatically.
    For testing: call this endpoint manually.
    """
    def _run():
        run_nightly_fl(db, req.hospital_name, req.node_id, req.active_hospitals)

    background_tasks.add_task(_run)
    return {
        "status":  "fl_round_started",
        "node_id": req.node_id,
        "message": "FL round running in background. Check /layer7/fl/history for results.",
    }


@router.post("/fl/run/sync")
def run_fl_sync(req: FLRunRequest, db: Session = Depends(get_db)):
    """Run FL round synchronously (blocks until complete). Use for testing."""
    return run_nightly_fl(db, req.hospital_name, req.node_id, req.active_hospitals)


@router.get("/fl/history")
def fl_history(limit: int = 10, db: Session = Depends(get_db)):
    """FL round history."""
    return {"rounds": get_fl_history(db, limit)}


@router.get("/fl/round/{round_id}")
def fl_round_detail(round_id: str, db: Session = Depends(get_db)):
    """Detailed view of a specific FL round."""
    fl = db.query(FLRound).filter(FLRound.round_id == round_id).first()
    if not fl:
        raise HTTPException(404, "FL round not found")

    updates = db.query(FLGradientUpdate).filter(
        FLGradientUpdate.round_id == round_id
    ).all()

    return {
        "round_id":         fl.round_id,
        "round_number":     fl.round_number,
        "started_at":       fl.started_at.isoformat(),
        "completed_at":     fl.completed_at.isoformat() if fl.completed_at else None,
        "nodes":            fl.node_count,
        "examples":         fl.total_examples,
        "models_updated":   fl.models_updated,
        "improvement_pct":  fl.improvement_pct,
        "status":           fl.status,
        "privacy": {
            "dp_epsilon":    fl.dp_epsilon,
            "dp_delta":      fl.dp_delta,
            "patient_data_shared": False,
        },
        "gradient_updates": [
            {
                "node_id":      u.node_id,
                "model":        u.model_name,
                "examples":     u.local_examples_used,
                "reward_mean":  u.local_reward_mean,
                "grad_norm":    u.gradient_norm,
                "checksum":     u.gradient_checksum,
                "contains_pii": u.contains_pii,
            }
            for u in updates
        ],
    }


# ─────────────────────────────────────────────
# FLYWHEEL ROUTES
# ─────────────────────────────────────────────

@router.get("/flywheel")
def flywheel_stats(db: Session = Depends(get_db)):
    """Flywheel stats with growth projection."""
    return get_flywheel_projection(db)


@router.get("/flywheel/moat")
def moat_score(active_hospitals: int = 1, db: Session = Depends(get_db)):
    """Current competitive moat score."""
    result = record_daily_flywheel(db, active_hospitals)
    return {
        "moat_score":      result["moat_score"],
        "interpretation":  result["moat_interpretation"],
        "hospitals":       active_hospitals,
        "total_examples":  result["total_rl_examples"],
        "examples_per_day": result["examples_per_day_avg"],
    }


# ─────────────────────────────────────────────
# DASHBOARD
# ─────────────────────────────────────────────

@router.get("/dashboard")
def layer7_dashboard(db: Session = Depends(get_db)):
    """Full Layer 7 dashboard: outcomes + FL history + flywheel projection."""
    return get_layer7_dashboard(db)