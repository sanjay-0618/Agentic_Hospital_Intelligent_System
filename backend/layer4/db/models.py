"""
UAHIS Layer 4 — Database Models (Workflow Orchestration)

Same SQLite file as L1 + L2. Adds 3 new tables:

  workflow_tasks   → every task in a patient visit DAG
                     (lab pending, doctor unavailable, bed needed, etc.)
  hospital_state   → real-time snapshot of hospital: beds, queues, doctors on duty
  conflict_log     → when two agents give contradictory instructions, log + resolve

Layer 4 is the ONLY layer with write access to cross-layer state.
All other agents propose actions → Layer 4 validates → executes.
"""

from sqlalchemy import Column, String, Integer, DateTime, Boolean, Text, Float, JSON
from datetime import datetime
from layer1.db.models import Base, engine, SessionLocal, get_db, new_id


# ─────────────────────────────────────────────
# WORKFLOW TASKS
# One row per task in a patient visit
# Statuses: pending → in_progress → done | blocked | cancelled
# ─────────────────────────────────────────────
class WorkflowTask(Base):
    __tablename__ = "workflow_tasks"

    task_id         = Column(String, primary_key=True, default=new_id)
    visit_id        = Column(String, nullable=False)    # groups all tasks for one visit
    appointment_id  = Column(String, nullable=False)
    patient_id      = Column(String, nullable=False)

    # Task definition
    task_type       = Column(String, nullable=False)
    # intake | triage | consultation | documentation | lab_order
    # imaging | pharmacy | billing | discharge | follow_up

    task_name       = Column(String, nullable=False)    # human readable
    assigned_to     = Column(String, nullable=True)     # agent_name or staff role
    depends_on      = Column(Text,   nullable=True)     # comma-sep task_ids (DAG edges)

    # Status tracking
    status          = Column(String, default="pending")
    # pending | in_progress | done | blocked | cancelled | replanned

    priority        = Column(Integer, default=3)        # 1=critical 2=high 3=normal 4=low
    blocked_reason  = Column(Text, nullable=True)       # why it's blocked
    replan_count    = Column(Integer, default=0)        # times auto-replanned

    # Timing
    created_at      = Column(DateTime, default=datetime.utcnow)
    started_at      = Column(DateTime, nullable=True)
    completed_at    = Column(DateTime, nullable=True)
    due_by          = Column(DateTime, nullable=True)   # SLA deadline
    estimated_mins  = Column(Integer, nullable=True)

    # Output
    result_summary  = Column(Text, nullable=True)       # what the task produced
    agent_output_ref = Column(String, nullable=True)    # e.g. note_id, code_id


# ─────────────────────────────────────────────
# HOSPITAL STATE SNAPSHOT
# Real-time state of the whole hospital
# Updated every 30 seconds by State Tracker Agent
# All RL agents read from this table
# ─────────────────────────────────────────────
class HospitalState(Base):
    __tablename__ = "hospital_state"

    state_id        = Column(String, primary_key=True, default=new_id)
    snapshot_at     = Column(DateTime, default=datetime.utcnow)

    # Bed status
    total_beds      = Column(Integer, default=100)
    occupied_beds   = Column(Integer, default=0)
    available_beds  = Column(Integer, default=100)
    icu_total       = Column(Integer, default=10)
    icu_occupied    = Column(Integer, default=0)

    # Queue status (per department)
    opd_queue_len   = Column(Integer, default=0)
    emergency_queue = Column(Integer, default=0)
    lab_queue       = Column(Integer, default=0)
    pharmacy_queue  = Column(Integer, default=0)

    # Active visits
    active_visits   = Column(Integer, default=0)
    pending_tasks   = Column(Integer, default=0)
    blocked_tasks   = Column(Integer, default=0)

    # Doctors on duty (comma-sep doctor_ids)
    doctors_on_duty = Column(Text, nullable=True)
    doctors_available = Column(Text, nullable=True)   # not currently in consultation

    # Flags
    capacity_alert  = Column(Boolean, default=False)  # >85% beds occupied
    surge_mode      = Column(Boolean, default=False)  # emergency surge active


# ─────────────────────────────────────────────
# CONFLICT LOG
# When 2 agents give contradictory instructions
# Orchestrator resolves using priority matrix
# ─────────────────────────────────────────────
class ConflictLog(Base):
    __tablename__ = "conflict_log"

    conflict_id     = Column(String, primary_key=True, default=new_id)
    timestamp       = Column(DateTime, default=datetime.utcnow)
    patient_id      = Column(String, nullable=True)
    visit_id        = Column(String, nullable=True)

    agent_a         = Column(String)        # first agent
    action_a        = Column(Text)          # what it wanted to do
    agent_b         = Column(String)        # second agent
    action_b        = Column(Text)          # what it wanted to do

    conflict_type   = Column(String)
    # resource_contention | priority_clash | timing_conflict | data_mismatch

    resolution      = Column(Text)          # what orchestrator decided
    resolved_by     = Column(String)        # "priority_matrix" | "human" | "policy_rule"
    human_override  = Column(Boolean, default=False)


def create_layer4_tables():
    Base.metadata.create_all(bind=engine)
    print("✅ UAHIS Layer 4 tables created (workflow_tasks, hospital_state, conflict_log).")