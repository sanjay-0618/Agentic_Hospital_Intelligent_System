"""
UAHIS Layer 3 — FastAPI Routes

POST /triage                    → full triage flow (NLU → vitals → RL → routing)
POST /triage/vitals             → stream new vitals reading for an active case
POST /triage/outcome            → record physician retrospective outcome (RL reward)
GET  /triage/{triage_id}        → get triage event details
GET  /triage/recent             → list last N triage events (dashboard)
GET  /triage/{triage_id}/vitals → vitals history for a triage event
GET  /hospital/state            → current ED/ICU state
POST /hospital/state            → update hospital state snapshot
GET  /audit                     → view last N audit log entries
GET  /health                    → health check
"""

from fastapi import FastAPI, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional
from sqlalchemy.orm import Session
from datetime import datetime

from layer3.db.models import get_db, create_tables, AuditLogL3
from layer3.agents.triage_agent import run_triage
from layer3.agents.triage_service import (
    get_hospital_state,
    update_hospital_state,
    record_vitals,
    get_vitals_history,
    record_outcome,
    get_recent_triage_events,
)

app = FastAPI(
    title="UAHIS Layer 3 — Emergency Triage API",
    description="RL-powered real-time triage: ESI scoring, severity prediction, department routing",
    version="1.0.0",
)

router = app.router


@app.on_event("startup")
def startup():
    create_tables()


# ─────────────────────────────────────────────
# REQUEST / RESPONSE MODELS
# ─────────────────────────────────────────────

class TriageRequest(BaseModel):
    message: str                          # nurse/patient description (required)
    patient_id: Optional[str] = None
    patient_name: Optional[str] = None
    arrival_mode: str = "walk_in"         # walk_in | ambulance | transfer

    # Pre-filled vitals (from monitoring equipment or nurse input)
    heart_rate: Optional[float] = None
    systolic_bp: Optional[float] = None
    diastolic_bp: Optional[float] = None
    spo2: Optional[float] = None
    temperature: Optional[float] = None
    respiratory_rate: Optional[float] = None
    gcs_score: Optional[int] = None
    pain_score: Optional[int] = None
    age: Optional[int] = None
    gender: Optional[str] = None
    on_supplemental_o2: bool = False

    # Comorbidities (forwarded from Layer 1 patient history)
    has_cardiac: bool = False
    has_diabetes: bool = False
    has_respiratory: bool = False
    is_returning: bool = False


class VitalsRequest(BaseModel):
    triage_id: str
    patient_id: Optional[str] = None
    heart_rate: Optional[float] = None
    systolic_bp: Optional[float] = None
    diastolic_bp: Optional[float] = None
    spo2: Optional[float] = None
    temperature: Optional[float] = None
    respiratory_rate: Optional[float] = None
    gcs_score: Optional[int] = None
    lactate: Optional[float] = None


class OutcomeRequest(BaseModel):
    triage_id: str
    actual_esi_level: Optional[int] = None      # physician retrospective
    patient_deteriorated: bool = False
    physician_overridden: bool = False
    outcome_notes: Optional[str] = None


class HospitalStateRequest(BaseModel):
    icu_occupied_beds: Optional[int] = None
    icu_total_beds: Optional[int] = None
    ed_occupied_beds: Optional[int] = None
    ed_total_beds: Optional[int] = None
    trauma_bays_occupied: Optional[int] = None
    trauma_bays_total: Optional[int] = None
    obs_beds_occupied: Optional[int] = None
    obs_beds_total: Optional[int] = None
    fast_track_occupied: Optional[int] = None
    fast_track_capacity: Optional[int] = None
    ed_doctors_on_duty: Optional[int] = None
    nurses_on_duty: Optional[int] = None
    queue_length: Optional[int] = None
    avg_wait_time_mins: Optional[float] = None
    incoming_ambulances: Optional[int] = None
    ambulance_eta_mins: Optional[float] = None


# ─────────────────────────────────────────────
# ROUTES
# ─────────────────────────────────────────────

@app.post("/triage")
def triage_endpoint(req: TriageRequest, db: Session = Depends(get_db)):
    """
    Main triage flow.
    Parses complaint → assesses vitals → RL decision → severity prediction → routing.

    Sub-30 second decision time. Physician is paged immediately for ESI 1.
    """
    if not req.message:
        raise HTTPException(400, "message is required.")

    result = run_triage(
        db=db,
        raw_input=req.message,
        patient_id=req.patient_id,
        patient_name=req.patient_name,
        arrival_mode=req.arrival_mode,
        heart_rate=req.heart_rate,
        systolic_bp=req.systolic_bp,
        diastolic_bp=req.diastolic_bp,
        spo2=req.spo2,
        temperature=req.temperature,
        respiratory_rate=req.respiratory_rate,
        gcs_score=req.gcs_score,
        pain_score=req.pain_score,
        age=req.age,
        gender=req.gender,
        on_supplemental_o2=req.on_supplemental_o2,
        has_cardiac=req.has_cardiac,
        has_diabetes=req.has_diabetes,
        has_respiratory=req.has_respiratory,
        is_returning=req.is_returning,
    )

    return {
        "status": "ok",
        "triage_id": result.get("triage_id"),
        "patient": {
            "id": result.get("patient_id"),
            "name": result.get("patient_name"),
            "age": result.get("age"),
            "gender": result.get("gender"),
            "arrival_mode": result.get("arrival_mode"),
        },
        "complaint": {
            "chief_complaint": result.get("chief_complaint"),
            "suspected_diagnosis": result.get("suspected_diagnosis"),
            "complaint_keywords": result.get("complaint_keywords"),
        },
        "vitals": {
            "heart_rate": result.get("heart_rate"),
            "systolic_bp": result.get("systolic_bp"),
            "diastolic_bp": result.get("diastolic_bp"),
            "spo2": result.get("spo2"),
            "temperature": result.get("temperature"),
            "respiratory_rate": result.get("respiratory_rate"),
            "gcs_score": result.get("gcs_score"),
            "news2_score": result.get("news2_score"),
        },
        "triage_decision": {
            "esi_level": result.get("esi_level"),
            "esi_floor": result.get("esi_floor"),
            "route_to": result.get("route_to"),
            "escalate_physician": result.get("escalate_physician"),
            "initiate_resus_bay": result.get("initiate_resus_bay"),
        },
        "severity_prediction": {
            "deterioration_risk": result.get("deterioration_risk"),
            "risk_level": result.get("risk_level"),
            "alert_type": result.get("alert_type"),
        },
        "message": result.get("final_message"),
        "error": result.get("error"),
    }


@app.post("/triage/vitals")
def add_vitals(req: VitalsRequest, db: Session = Depends(get_db)):
    """Stream new vitals reading for an active triage case."""
    reading = record_vitals(
        db,
        triage_id=req.triage_id,
        patient_id=req.patient_id,
        heart_rate=req.heart_rate,
        systolic_bp=req.systolic_bp,
        diastolic_bp=req.diastolic_bp,
        spo2=req.spo2,
        temperature=req.temperature,
        respiratory_rate=req.respiratory_rate,
        gcs_score=req.gcs_score,
        lactate=req.lactate,
    )
    return {
        "status": "recorded",
        "reading_id": reading.reading_id,
        "triage_id": reading.triage_id,
        "news2_score": reading.news2_score,
        "recorded_at": reading.recorded_at.isoformat(),
    }


@app.post("/triage/outcome")
def submit_outcome(req: OutcomeRequest, db: Session = Depends(get_db)):
    """
    Record physician retrospective outcome.
    Triggers RL reward computation for PPO policy update.
    """
    result = record_outcome(
        db,
        triage_id=req.triage_id,
        actual_esi_level=req.actual_esi_level,
        patient_deteriorated=req.patient_deteriorated,
        physician_overridden=req.physician_overridden,
        outcome_notes=req.outcome_notes,
    )
    if not result["success"]:
        raise HTTPException(404, result["error"])
    return result


@app.get("/triage/recent")
def list_recent_triage(limit: int = 20, db: Session = Depends(get_db)):
    """List the most recent triage events for the dashboard."""
    return get_recent_triage_events(db, limit=limit)


@app.get("/triage/{triage_id}")
def get_triage_event(triage_id: str, db: Session = Depends(get_db)):
    """Get full triage event details."""
    from layer3.db.models import TriageEvent, RoutingDecision, SeverityPrediction
    event = db.query(TriageEvent).filter(TriageEvent.triage_id == triage_id).first()
    if not event:
        raise HTTPException(404, "Triage event not found.")

    routing = (
        db.query(RoutingDecision)
        .filter(RoutingDecision.triage_id == triage_id)
        .order_by(RoutingDecision.decided_at.desc())
        .first()
    )
    severity = (
        db.query(SeverityPrediction)
        .filter(SeverityPrediction.triage_id == triage_id)
        .order_by(SeverityPrediction.predicted_at.desc())
        .first()
    )

    return {
        "triage_id": event.triage_id,
        "patient_name": event.patient_name,
        "age": event.age,
        "chief_complaint": event.chief_complaint,
        "arrival_mode": event.arrival_mode,
        "vitals": {
            "heart_rate": event.heart_rate,
            "systolic_bp": event.systolic_bp,
            "diastolic_bp": event.diastolic_bp,
            "spo2": event.spo2,
            "temperature": event.temperature,
            "respiratory_rate": event.respiratory_rate,
            "gcs_score": event.gcs_score,
            "news2_score": event.news2_score,
        },
        "triage_decision": {
            "esi_level": event.esi_level,
            "routed_to": event.routed_to,
            "escalate_physician": event.escalate_physician,
            "initiate_resus_bay": event.initiate_resus_bay,
            "deterioration_risk": event.deterioration_risk,
        },
        "severity_prediction": {
            "deterioration_prob": severity.deterioration_prob if severity else None,
            "risk_level": severity.risk_level if severity else None,
            "alert_type": severity.alert_type if severity else None,
        } if severity else None,
        "routing": {
            "routing_id": routing.routing_id if routing else None,
            "rl_confidence": routing.rl_confidence if routing else None,
            "reward_received": routing.reward_received if routing else None,
        } if routing else None,
        "outcome": {
            "actual_esi_level": event.actual_esi_level,
            "patient_deteriorated": event.patient_deteriorated,
            "physician_overridden": event.physician_overridden,
            "outcome_notes": event.outcome_notes,
        },
        "status": event.status,
        "triage_timestamp": event.triage_timestamp.isoformat(),
    }


@app.get("/triage/{triage_id}/vitals")
def get_triage_vitals(triage_id: str, limit: int = 10, db: Session = Depends(get_db)):
    """Get vitals history for a triage event."""
    return {
        "triage_id": triage_id,
        "vitals_history": get_vitals_history(db, triage_id, limit=limit),
    }


@app.get("/hospital/state")
def hospital_state(db: Session = Depends(get_db)):
    """Get current ED/ICU hospital state."""
    return get_hospital_state(db)


@app.post("/hospital/state")
def update_state(req: HospitalStateRequest, db: Session = Depends(get_db)):
    """Update hospital state (call every 30 seconds from monitoring systems)."""
    kwargs = {k: v for k, v in req.dict().items() if v is not None}
    state = update_hospital_state(db, **kwargs)
    return {
        "status": "updated",
        "state_id": state.state_id,
        "recorded_at": state.recorded_at.isoformat(),
    }


@app.get("/audit")
def get_audit_log(limit: int = 20, db: Session = Depends(get_db)):
    """View the last N audit log entries."""
    logs = db.query(AuditLogL3).order_by(AuditLogL3.timestamp.desc()).limit(limit).all()
    return [
        {
            "log_id": l.log_id,
            "timestamp": l.timestamp.isoformat(),
            "agent": l.agent_name,
            "action": l.action_type,
            "triage_id": l.triage_id,
            "patient_id": l.patient_id,
            "input": l.input_summary,
            "output": l.output_summary,
            "confidence": l.confidence,
            "rl_reward": l.rl_reward,
        }
        for l in logs
    ]


@app.get("/health")
def health():
    return {
        "status": "ok",
        "layer": "L3-EmergencyTriage",
        "timestamp": datetime.now().isoformat(),
    }
