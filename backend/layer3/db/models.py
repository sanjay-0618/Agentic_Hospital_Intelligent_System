"""
UAHIS Layer 3 — Database Models
SQLite via SQLAlchemy. Zero infra, just works.
Tables: triage_events, vitals, routing_decisions, severity_predictions, audit_log_l3
"""

from sqlalchemy import create_engine, Column, String, Integer, DateTime, Boolean, Text, Float
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from datetime import datetime
import uuid

DATABASE_URL = "sqlite:///./uahis_layer3.db"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def new_id():
    return str(uuid.uuid4())[:8].upper()


# ─────────────────────────────────────────────
# TRIAGE EVENTS
# One row per patient emergency presentation
# ─────────────────────────────────────────────
class TriageEvent(Base):
    __tablename__ = "triage_events"

    triage_id           = Column(String, primary_key=True, default=new_id)
    patient_id          = Column(String, nullable=True)          # may be unknown on arrival
    patient_name        = Column(String, nullable=True)
    age                 = Column(Integer, nullable=True)
    gender              = Column(String, nullable=True)
    chief_complaint     = Column(Text, nullable=False)
    arrival_mode        = Column(String, default="walk_in")      # walk_in | ambulance | transfer

    # Vitals at presentation
    heart_rate          = Column(Float, nullable=True)           # bpm
    systolic_bp         = Column(Float, nullable=True)           # mmHg
    diastolic_bp        = Column(Float, nullable=True)           # mmHg
    spo2                = Column(Float, nullable=True)           # %
    temperature         = Column(Float, nullable=True)           # Celsius
    respiratory_rate    = Column(Float, nullable=True)           # breaths/min
    gcs_score           = Column(Integer, nullable=True)         # 3–15 Glasgow Coma Scale
    pain_score          = Column(Integer, nullable=True)         # 0–10

    # RL outputs
    esi_level           = Column(Integer, nullable=True)         # 1–5 Emergency Severity Index
    news2_score         = Column(Float, nullable=True)           # National Early Warning Score 2
    routed_to           = Column(String, nullable=True)          # ED | ICU | trauma | obs | fast_track
    escalate_physician  = Column(Boolean, default=False)
    initiate_resus_bay  = Column(Boolean, default=False)
    deterioration_risk  = Column(Float, nullable=True)           # 0.0–1.0 (4-hr deterioration probability)

    # Outcome (filled retrospectively for RL reward)
    actual_esi_level    = Column(Integer, nullable=True)         # physician retrospective review
    patient_deteriorated = Column(Boolean, default=False)        # within 2 hours
    physician_overridden = Column(Boolean, default=False)
    outcome_notes       = Column(Text, nullable=True)

    # Meta
    triage_timestamp    = Column(DateTime, default=datetime.utcnow)
    status              = Column(String, default="active")       # active | admitted | discharged | transferred


# ─────────────────────────────────────────────
# VITALS STREAM
# Continuous vitals per patient for severity prediction
# ─────────────────────────────────────────────
class VitalsReading(Base):
    __tablename__ = "vitals_readings"

    reading_id          = Column(String, primary_key=True, default=new_id)
    triage_id           = Column(String, nullable=False)          # FK → triage_events
    patient_id          = Column(String, nullable=True)
    recorded_at         = Column(DateTime, default=datetime.utcnow)

    heart_rate          = Column(Float, nullable=True)
    systolic_bp         = Column(Float, nullable=True)
    diastolic_bp        = Column(Float, nullable=True)
    spo2                = Column(Float, nullable=True)
    temperature         = Column(Float, nullable=True)
    respiratory_rate    = Column(Float, nullable=True)
    gcs_score           = Column(Integer, nullable=True)
    lactate             = Column(Float, nullable=True)            # mmol/L (if available)
    news2_score         = Column(Float, nullable=True)            # computed NEWS2


# ─────────────────────────────────────────────
# ROUTING DECISIONS
# Tracks each routing action the RL agent took
# ─────────────────────────────────────────────
class RoutingDecision(Base):
    __tablename__ = "routing_decisions"

    routing_id          = Column(String, primary_key=True, default=new_id)
    triage_id           = Column(String, nullable=False)
    patient_id          = Column(String, nullable=True)

    esi_level           = Column(Integer)
    routed_to           = Column(String)                          # target department
    wait_time_minutes   = Column(Float, nullable=True)
    dept_capacity_pct   = Column(Float, nullable=True)            # 0–1.0
    icu_occupancy_pct   = Column(Float, nullable=True)            # 0–1.0
    ed_doctor_count     = Column(Integer, nullable=True)
    queue_length        = Column(Integer, nullable=True)
    ambulance_eta_mins  = Column(Float, nullable=True)

    # RL policy info
    rl_confidence       = Column(Float, nullable=True)            # policy softmax confidence
    reward_received     = Column(Float, nullable=True)            # filled after outcome

    decided_at          = Column(DateTime, default=datetime.utcnow)
    confirmed_by_human  = Column(Boolean, default=False)


# ─────────────────────────────────────────────
# SEVERITY PREDICTIONS
# 4-hour deterioration predictions (per reading)
# ─────────────────────────────────────────────
class SeverityPrediction(Base):
    __tablename__ = "severity_predictions"

    prediction_id       = Column(String, primary_key=True, default=new_id)
    triage_id           = Column(String, nullable=False)
    patient_id          = Column(String, nullable=True)
    predicted_at        = Column(DateTime, default=datetime.utcnow)

    deterioration_prob  = Column(Float)                           # 0.0–1.0
    risk_level          = Column(String)                          # low | moderate | high | critical
    alert_issued        = Column(Boolean, default=False)
    alert_type          = Column(String, nullable=True)           # pre_alert | sepsis_alert | cardiac_alert
    contributing_factors = Column(Text, nullable=True)            # JSON list of top signals
    outcome_validated   = Column(Boolean, nullable=True)          # filled retrospectively


# ─────────────────────────────────────────────
# HOSPITAL STATE SNAPSHOT
# Current ED/ICU state — feeds RL state vector
# ─────────────────────────────────────────────
class HospitalState(Base):
    __tablename__ = "hospital_state"

    state_id            = Column(String, primary_key=True, default=new_id)
    recorded_at         = Column(DateTime, default=datetime.utcnow)

    icu_total_beds      = Column(Integer, default=20)
    icu_occupied_beds   = Column(Integer, default=0)
    ed_total_beds       = Column(Integer, default=40)
    ed_occupied_beds    = Column(Integer, default=0)
    trauma_bays_total   = Column(Integer, default=4)
    trauma_bays_occupied = Column(Integer, default=0)
    obs_beds_total      = Column(Integer, default=15)
    obs_beds_occupied   = Column(Integer, default=0)
    fast_track_capacity = Column(Integer, default=10)
    fast_track_occupied = Column(Integer, default=0)

    ed_doctors_on_duty  = Column(Integer, default=3)
    nurses_on_duty      = Column(Integer, default=8)
    queue_length        = Column(Integer, default=0)
    avg_wait_time_mins  = Column(Float, default=0.0)
    incoming_ambulances = Column(Integer, default=0)
    ambulance_eta_mins  = Column(Float, nullable=True)


# ─────────────────────────────────────────────
# AUDIT LOG — every agent action logged forever
# ─────────────────────────────────────────────
class AuditLogL3(Base):
    __tablename__ = "audit_log_l3"

    log_id              = Column(String, primary_key=True, default=new_id)
    timestamp           = Column(DateTime, default=datetime.utcnow)
    agent_name          = Column(String)
    triage_id           = Column(String, nullable=True)
    patient_id          = Column(String, nullable=True)
    action_type         = Column(String)
    input_summary       = Column(Text)
    output_summary      = Column(Text)
    confidence          = Column(Float, nullable=True)
    rl_reward           = Column(Float, nullable=True)
    rag_sources         = Column(Text, nullable=True)             # comma-separated
    human_override      = Column(Boolean, default=False)


def create_tables():
    Base.metadata.create_all(bind=engine)
    print("✅ UAHIS Layer 3 tables created.")


def create_layer3_tables():
    """Alias for create_tables() — matches naming convention across layers."""
    create_tables()
