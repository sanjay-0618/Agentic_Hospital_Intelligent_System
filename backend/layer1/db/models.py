"""
UAHIS Layer 1 — Database Models
SQLite via SQLAlchemy. Zero infra, just works.
Tables: patients, doctors, appointments, audit_log
"""

from sqlalchemy import create_engine, Column, String, Integer, DateTime, Boolean, Text, Float
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from datetime import datetime
import uuid

DATABASE_URL = "sqlite:///./uahis_layer1.db"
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
# PATIENTS
# ─────────────────────────────────────────────
class Patient(Base):
    __tablename__ = "patients"

    patient_id      = Column(String, primary_key=True, default=new_id)
    abha_id         = Column(String, unique=True, nullable=True)   # ABDM health ID
    name            = Column(String, nullable=False)
    age             = Column(Integer)
    gender          = Column(String)
    phone           = Column(String, unique=True)
    language        = Column(String, default="english")            # hindi / tamil / english
    blood_group     = Column(String, nullable=True)
    known_allergies = Column(Text, nullable=True)                  # comma-separated
    chronic_conditions = Column(Text, nullable=True)               # comma-separated
    is_returning    = Column(Boolean, default=False)               # key flag
    first_visit_date = Column(DateTime, default=datetime.utcnow)
    last_visit_date  = Column(DateTime, nullable=True)
    total_visits     = Column(Integer, default=0)
    created_at       = Column(DateTime, default=datetime.utcnow)


# ─────────────────────────────────────────────
# DOCTORS
# ─────────────────────────────────────────────
class Doctor(Base):
    __tablename__ = "doctors"

    doctor_id       = Column(String, primary_key=True, default=new_id)
    name            = Column(String, nullable=False)
    specialization  = Column(String)
    department      = Column(String)
    qualification   = Column(String)
    languages       = Column(String, default="english")            # comma-separated
    consultation_fee = Column(Float, default=500.0)
    slot_duration_mins = Column(Integer, default=15)               # mins per slot
    is_active       = Column(Boolean, default=True)


# ─────────────────────────────────────────────
# DOCTOR AVAILABILITY SLOTS
# Each row = one 15-min bookable slot
# ─────────────────────────────────────────────
class DoctorSlot(Base):
    __tablename__ = "doctor_slots"

    slot_id         = Column(String, primary_key=True, default=new_id)
    doctor_id       = Column(String, nullable=False)
    slot_date       = Column(String, nullable=False)               # "YYYY-MM-DD"
    slot_time       = Column(String, nullable=False)               # "HH:MM"
    is_booked       = Column(Boolean, default=False)
    is_blocked      = Column(Boolean, default=False)               # lunch, leave etc.


# ─────────────────────────────────────────────
# APPOINTMENTS
# ─────────────────────────────────────────────
class Appointment(Base):
    __tablename__ = "appointments"

    appointment_id  = Column(String, primary_key=True, default=new_id)
    patient_id      = Column(String, nullable=False)
    doctor_id       = Column(String, nullable=False)
    slot_id         = Column(String, nullable=False)
    appointment_date = Column(String, nullable=False)              # "YYYY-MM-DD"
    appointment_time = Column(String, nullable=False)              # "HH:MM"
    department      = Column(String)
    chief_complaint = Column(Text)
    status          = Column(String, default="confirmed")          # confirmed / cancelled / completed
    visit_type      = Column(String, default="new")                # new / follow_up
    urgency_level   = Column(String, default="routine")            # emergency / urgent / routine
    booked_at       = Column(DateTime, default=datetime.utcnow)
    notes           = Column(Text, nullable=True)


# ─────────────────────────────────────────────
# AUDIT LOG — every agent action logged forever
# ─────────────────────────────────────────────
class AuditLog(Base):
    __tablename__ = "audit_log"

    log_id          = Column(String, primary_key=True, default=new_id)
    timestamp       = Column(DateTime, default=datetime.utcnow)
    agent_name      = Column(String)
    patient_id      = Column(String, nullable=True)
    action_type     = Column(String)                               # intake / booking / lookup
    input_summary   = Column(Text)
    output_summary  = Column(Text)
    confidence      = Column(Float, nullable=True)
    human_override  = Column(Boolean, default=False)
    rag_sources     = Column(Text, nullable=True)                  # comma-separated sources used


def create_tables():
    Base.metadata.create_all(bind=engine)
    print("✅ UAHIS Layer 1 tables created.")
