"""
UAHIS Layer 3 — Triage Service
Pure DB + RL logic. No LLM here — agents call this.

Functions:
  get_hospital_state()        → current ED/ICU occupancy snapshot
  create_triage_event()       → log new patient presentation
  record_vitals()             → stream vitals to DB
  get_vitals_history()        → last N readings for a patient
  resolve_routing()           → apply RL action → routing decision
  record_outcome()            → retrospective outcome for RL reward
  compute_rl_reward()         → score a completed triage episode
  get_recent_triage_events()  → audit / dashboard listing
"""

from datetime import datetime, timedelta
from typing import Optional
from sqlalchemy.orm import Session

from layer3.db.models import (
    TriageEvent, VitalsReading, RoutingDecision,
    SeverityPrediction, HospitalState, AuditLogL3, new_id
)
from layer3.rl.policy import (
    compute_news2, rule_based_esi_floor, encode_state,
    compute_reward, get_policy, get_buffer, Experience, TriageAction
)
import numpy as np
from datetime import datetime


# ─────────────────────────────────────────────
# HOSPITAL STATE
# ─────────────────────────────────────────────

def get_hospital_state(db: Session) -> dict:
    """
    Returns the most recent hospital state snapshot as a dict.
    Falls back to safe defaults if no state recorded.
    """
    state = db.query(HospitalState).order_by(HospitalState.recorded_at.desc()).first()
    if not state:
        return {
            "icu_occupancy_pct": 0.5,
            "ed_occupancy_pct": 0.5,
            "trauma_occupancy_pct": 0.25,
            "obs_occupancy_pct": 0.5,
            "fast_track_occupancy_pct": 0.4,
            "ed_doctor_count": 3,
            "queue_length": 5,
            "ambulance_eta_mins": 0.0,
            "icu_occupied_beds": 10,
            "icu_total_beds": 20,
        }
    return {
        "icu_occupancy_pct": state.icu_occupied_beds / max(state.icu_total_beds, 1),
        "ed_occupancy_pct": state.ed_occupied_beds / max(state.ed_total_beds, 1),
        "trauma_occupancy_pct": state.trauma_bays_occupied / max(state.trauma_bays_total, 1),
        "obs_occupancy_pct": state.obs_beds_occupied / max(state.obs_beds_total, 1),
        "fast_track_occupancy_pct": state.fast_track_occupied / max(state.fast_track_capacity, 1),
        "ed_doctor_count": state.ed_doctors_on_duty,
        "queue_length": state.queue_length,
        "ambulance_eta_mins": state.ambulance_eta_mins or 0.0,
        "icu_occupied_beds": state.icu_occupied_beds,
        "icu_total_beds": state.icu_total_beds,
    }


def update_hospital_state(db: Session, **kwargs) -> HospitalState:
    """Upsert hospital state (creates new snapshot row)."""
    current = db.query(HospitalState).order_by(HospitalState.recorded_at.desc()).first()
    fields = {
        "icu_total_beds": 20, "icu_occupied_beds": 14,
        "ed_total_beds": 40, "ed_occupied_beds": 22,
        "trauma_bays_total": 4, "trauma_bays_occupied": 1,
        "obs_beds_total": 15, "obs_beds_occupied": 8,
        "fast_track_capacity": 10, "fast_track_occupied": 4,
        "ed_doctors_on_duty": 3, "nurses_on_duty": 8,
        "queue_length": 6, "avg_wait_time_mins": 22.5,
        "incoming_ambulances": 0, "ambulance_eta_mins": None,
    }
    if current:
        for k in fields:
            fields[k] = getattr(current, k, fields[k])
    fields.update(kwargs)
    new_state = HospitalState(state_id=new_id(), **fields)
    db.add(new_state)
    db.commit()
    db.refresh(new_state)
    return new_state


# ─────────────────────────────────────────────
# TRIAGE EVENT LIFECYCLE
# ─────────────────────────────────────────────

def create_triage_event(
    db: Session,
    chief_complaint: str,
    heart_rate: float = None,
    systolic_bp: float = None,
    diastolic_bp: float = None,
    spo2: float = None,
    temperature: float = None,
    respiratory_rate: float = None,
    gcs_score: int = None,
    pain_score: int = None,
    age: int = None,
    gender: str = None,
    patient_id: str = None,
    patient_name: str = None,
    arrival_mode: str = "walk_in",
) -> TriageEvent:
    """Create a new triage event on patient arrival."""
    news2 = compute_news2(
        respiratory_rate=respiratory_rate or 16,
        spo2=spo2 or 98,
        systolic_bp=systolic_bp or 120,
        heart_rate=heart_rate or 80,
        temperature=temperature or 37.0,
        gcs_score=gcs_score or 15,
    )
    event = TriageEvent(
        triage_id=new_id(),
        patient_id=patient_id,
        patient_name=patient_name,
        age=age,
        gender=gender,
        chief_complaint=chief_complaint,
        arrival_mode=arrival_mode,
        heart_rate=heart_rate,
        systolic_bp=systolic_bp,
        diastolic_bp=diastolic_bp,
        spo2=spo2,
        temperature=temperature,
        respiratory_rate=respiratory_rate,
        gcs_score=gcs_score,
        pain_score=pain_score,
        news2_score=news2,
        status="active",
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


def record_vitals(
    db: Session,
    triage_id: str,
    patient_id: str = None,
    heart_rate: float = None,
    systolic_bp: float = None,
    diastolic_bp: float = None,
    spo2: float = None,
    temperature: float = None,
    respiratory_rate: float = None,
    gcs_score: int = None,
    lactate: float = None,
) -> VitalsReading:
    """Append a vitals reading to the stream for a triage event."""
    news2 = compute_news2(
        respiratory_rate=respiratory_rate or 16,
        spo2=spo2 or 98,
        systolic_bp=systolic_bp or 120,
        heart_rate=heart_rate or 80,
        temperature=temperature or 37.0,
        gcs_score=gcs_score or 15,
    )
    reading = VitalsReading(
        reading_id=new_id(),
        triage_id=triage_id,
        patient_id=patient_id,
        heart_rate=heart_rate,
        systolic_bp=systolic_bp,
        diastolic_bp=diastolic_bp,
        spo2=spo2,
        temperature=temperature,
        respiratory_rate=respiratory_rate,
        gcs_score=gcs_score,
        lactate=lactate,
        news2_score=news2,
    )
    db.add(reading)
    db.commit()
    db.refresh(reading)
    return reading


def get_vitals_history(db: Session, triage_id: str, limit: int = 10) -> list:
    """Return last N vitals readings for a triage event."""
    readings = (
        db.query(VitalsReading)
        .filter(VitalsReading.triage_id == triage_id)
        .order_by(VitalsReading.recorded_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "reading_id": r.reading_id,
            "recorded_at": r.recorded_at.isoformat(),
            "heart_rate": r.heart_rate,
            "systolic_bp": r.systolic_bp,
            "spo2": r.spo2,
            "temperature": r.temperature,
            "respiratory_rate": r.respiratory_rate,
            "gcs_score": r.gcs_score,
            "news2_score": r.news2_score,
            "lactate": r.lactate,
        }
        for r in readings
    ]


# ─────────────────────────────────────────────
# ROUTING DECISION (RL Action)
# ─────────────────────────────────────────────

def resolve_routing(
    db: Session,
    triage_event: TriageEvent,
    comorbidity_flags: dict = None,
    is_returning: bool = False,
) -> dict:
    """
    Apply the RL policy to decide ESI level + department routing.
    Returns routing decision dict.

    Safety invariants enforced here:
    - ESI floor from rule-based system (agent can only upgrade)
    - ESI 1 always escalates physician regardless
    """
    hospital = get_hospital_state(db)
    now = datetime.utcnow()
    flags = comorbidity_flags or {}

    news2 = triage_event.news2_score or compute_news2(
        respiratory_rate=triage_event.respiratory_rate or 16,
        spo2=triage_event.spo2 or 98,
        systolic_bp=triage_event.systolic_bp or 120,
        heart_rate=triage_event.heart_rate or 80,
        temperature=triage_event.temperature or 37.0,
        gcs_score=triage_event.gcs_score or 15,
    )

    esi_floor = rule_based_esi_floor(
        spo2=triage_event.spo2,
        systolic_bp=triage_event.systolic_bp,
        gcs_score=triage_event.gcs_score,
        heart_rate=triage_event.heart_rate,
        news2=news2,
        age=triage_event.age,
    )

    state_vec = encode_state(
        heart_rate=triage_event.heart_rate,
        systolic_bp=triage_event.systolic_bp,
        diastolic_bp=triage_event.diastolic_bp,
        spo2=triage_event.spo2,
        temperature=triage_event.temperature,
        respiratory_rate=triage_event.respiratory_rate,
        gcs_score=triage_event.gcs_score,
        pain_score=triage_event.pain_score,
        age=triage_event.age,
        news2=news2,
        icu_occupancy_pct=hospital["icu_occupancy_pct"],
        ed_occupancy_pct=hospital["ed_occupancy_pct"],
        trauma_occupancy_pct=hospital["trauma_occupancy_pct"],
        obs_occupancy_pct=hospital["obs_occupancy_pct"],
        fast_track_occupancy_pct=hospital["fast_track_occupancy_pct"],
        ed_doctor_count=hospital["ed_doctor_count"],
        queue_length=hospital["queue_length"],
        ambulance_eta_mins=hospital["ambulance_eta_mins"],
        hour_of_day=now.hour,
        day_of_week=now.weekday(),
        has_cardiac=float(flags.get("cardiac", False)),
        has_diabetes=float(flags.get("diabetes", False)),
        has_respiratory=float(flags.get("respiratory", False)),
        is_returning=float(is_returning),
    )

    policy = get_policy()
    action: TriageAction = policy.select_action(state_vec, esi_floor=esi_floor, deterministic=True)

    # ─── Safety invariant: ESI 1 always escalates ───
    if action.esi_level == 1:
        action.escalate_physician = True
        action.initiate_resus_bay = True

    # ─── Check if ICU is available for ICU routing ───
    icu_routed_no_bed = (
        action.route_to == "ICU"
        and hospital["icu_occupancy_pct"] >= 1.0
    )
    if icu_routed_no_bed:
        action.route_to = "ED"      # fallback to ED if ICU full

    # ─── Persist routing decision ───
    decision = RoutingDecision(
        routing_id=new_id(),
        triage_id=triage_event.triage_id,
        patient_id=triage_event.patient_id,
        esi_level=action.esi_level,
        routed_to=action.route_to,
        dept_capacity_pct=hospital[f"{action.route_to.lower()}_occupancy_pct"] if f"{action.route_to.lower()}_occupancy_pct" in hospital else 0.5,
        icu_occupancy_pct=hospital["icu_occupancy_pct"],
        ed_doctor_count=hospital["ed_doctor_count"],
        queue_length=hospital["queue_length"],
        ambulance_eta_mins=hospital["ambulance_eta_mins"],
        rl_confidence=0.85,        # placeholder — real value from softmax max prob
    )
    db.add(decision)

    # ─── Update triage event with RL output ───
    triage_event.esi_level = action.esi_level
    triage_event.routed_to = action.route_to
    triage_event.escalate_physician = action.escalate_physician
    triage_event.initiate_resus_bay = action.initiate_resus_bay
    triage_event.deterioration_risk = _estimate_deterioration_risk(news2, action.esi_level)
    triage_event.news2_score = news2

    db.commit()

    return {
        "triage_id": triage_event.triage_id,
        "esi_level": action.esi_level,
        "news2_score": news2,
        "esi_floor": esi_floor,
        "route_to": action.route_to,
        "escalate_physician": action.escalate_physician,
        "initiate_resus_bay": action.initiate_resus_bay,
        "deterioration_risk": triage_event.deterioration_risk,
        "icu_routed_no_bed_fallback": icu_routed_no_bed,
        "routing_id": decision.routing_id,
    }


def _estimate_deterioration_risk(news2: float, esi_level: int) -> float:
    """Simple heuristic deterioration risk estimate (0–1)."""
    base = news2 / 20.0
    if esi_level == 1: base = max(base, 0.75)
    elif esi_level == 2: base = max(base, 0.40)
    elif esi_level == 3: base = max(base, 0.15)
    return round(min(base, 1.0), 3)


# ─────────────────────────────────────────────
# OUTCOME RECORDING (for RL reward)
# ─────────────────────────────────────────────

def record_outcome(
    db: Session,
    triage_id: str,
    actual_esi_level: int = None,
    patient_deteriorated: bool = False,
    physician_overridden: bool = False,
    outcome_notes: str = None,
) -> dict:
    """
    Record physician retrospective outcome.
    Used to compute RL reward and trigger PPO policy update.
    """
    event = db.query(TriageEvent).filter(TriageEvent.triage_id == triage_id).first()
    if not event:
        return {"success": False, "error": "Triage event not found."}

    event.actual_esi_level = actual_esi_level
    event.patient_deteriorated = patient_deteriorated
    event.physician_overridden = physician_overridden
    event.outcome_notes = outcome_notes
    event.status = "completed"

    # Compute reward for the RL agent
    routing = (
        db.query(RoutingDecision)
        .filter(RoutingDecision.triage_id == triage_id)
        .order_by(RoutingDecision.decided_at.desc())
        .first()
    )

    reward, safety_violated = compute_reward(
        esi_assigned=event.esi_level or 3,
        esi_actual=actual_esi_level or event.esi_level,
        patient_deteriorated=patient_deteriorated,
        wait_time_minutes=routing.wait_time_minutes if routing else 15.0,
        routed_dept=event.routed_to or "ED",
        dept_had_capacity=(routing.dept_capacity_pct or 0.5) < 0.9 if routing else True,
        icu_routed_no_bed=(event.routed_to == "ICU" and (routing.icu_occupancy_pct or 0) >= 1.0) if routing else False,
        physician_override=physician_overridden,
        episode_safety_violated=False,
    )

    if routing:
        routing.reward_received = reward
        routing.confirmed_by_human = True

    db.commit()

    # Log to audit
    log_action(
        db,
        agent_name="TriageAgent",
        action_type="outcome_recorded",
        triage_id=triage_id,
        input_summary=f"actual_esi={actual_esi_level}, deteriorated={patient_deteriorated}",
        output_summary=f"rl_reward={reward:.2f}, safety_violated={safety_violated}",
        rl_reward=reward,
    )

    return {
        "success": True,
        "triage_id": triage_id,
        "rl_reward": reward,
        "safety_violated": safety_violated,
    }


# ─────────────────────────────────────────────
# RECENT TRIAGE EVENTS (dashboard/audit)
# ─────────────────────────────────────────────

def get_recent_triage_events(db: Session, limit: int = 20) -> list:
    events = (
        db.query(TriageEvent)
        .order_by(TriageEvent.triage_timestamp.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "triage_id": e.triage_id,
            "patient_name": e.patient_name,
            "age": e.age,
            "chief_complaint": e.chief_complaint[:100] if e.chief_complaint else "",
            "esi_level": e.esi_level,
            "news2_score": e.news2_score,
            "routed_to": e.routed_to,
            "escalate_physician": e.escalate_physician,
            "initiate_resus_bay": e.initiate_resus_bay,
            "deterioration_risk": e.deterioration_risk,
            "status": e.status,
            "arrival_mode": e.arrival_mode,
            "triage_timestamp": e.triage_timestamp.isoformat(),
        }
        for e in events
    ]


# ─────────────────────────────────────────────
# AUDIT HELPER
# ─────────────────────────────────────────────

def log_action(
    db: Session,
    agent_name: str,
    action_type: str,
    input_summary: str,
    output_summary: str,
    triage_id: str = None,
    patient_id: str = None,
    confidence: float = None,
    rl_reward: float = None,
    rag_sources: str = None,
):
    entry = AuditLogL3(
        log_id=new_id(),
        agent_name=agent_name,
        triage_id=triage_id,
        patient_id=patient_id,
        action_type=action_type,
        input_summary=input_summary[:500],
        output_summary=output_summary[:500],
        confidence=confidence,
        rl_reward=rl_reward,
        rag_sources=rag_sources,
    )
    db.add(entry)
    db.commit()
