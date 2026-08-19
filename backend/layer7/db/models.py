"""
UAHIS Layer 7 — Database Models (Federated Learning & Data Flywheel)
═════════════════════════════════════════════════════════════════════
Same SQLite file as all other layers. Adds 4 new tables:

  outcome_records      → real clinical outcomes tracked post-discharge
                         (30-day readmission, mortality, LOS, satisfaction)
                         These become the DELAYED REWARD SIGNAL for RL agents

  fl_rounds            → each federated learning aggregation round
                         (nightly FedAvg across hospital nodes)

  fl_gradient_updates  → gradient updates submitted by each hospital node
                         (compressed, differentially private — no patient data)

  data_flywheel_stats  → tracks the flywheel: hospitals × examples/day × model quality
                         Shows the network effect compounding over time

Why this is THE MOST IMPORTANT LAYER:
  Any competitor can copy the agent architecture.
  What CANNOT be copied is the federated data network.
  After 10 hospitals × 12 months = data moat no new entrant can replicate.
  This layer transforms UAHIS from a product into a NETWORK.
"""

from sqlalchemy import Column, String, Integer, DateTime, Boolean, Text, Float, text
from datetime import datetime
from layer1.db.models import Base, engine, SessionLocal, get_db, new_id


# ─────────────────────────────────────────────
# OUTCOME RECORDS
# Real clinical outcomes tracked post-discharge
# These close the RL reward loop with ACTUAL results
# not just proxy metrics (proxy = immediate reward at decision time)
# ─────────────────────────────────────────────
class OutcomeRecord(Base):
    __tablename__ = "outcome_records"

    outcome_id          = Column(String, primary_key=True, default=new_id)
    patient_id          = Column(String, nullable=False)
    appointment_id      = Column(String, nullable=True)
    visit_id            = Column(String, nullable=True)
    triage_id           = Column(String, nullable=True)    # links to L3
    note_id             = Column(String, nullable=True)    # links to L2

    # Discharge info
    discharge_date      = Column(String, nullable=True)    # "YYYY-MM-DD"
    discharge_type      = Column(String, nullable=True)    # home | transfer | deceased | ama
    length_of_stay_hrs  = Column(Float, nullable=True)
    urgency_level       = Column(String, nullable=True)    # routine | urgent | emergency

    # Clinical outcomes (filled at 30 days post-discharge)
    readmitted_30d      = Column(Boolean, nullable=True)   # 30-day readmission
    readmission_date    = Column(String, nullable=True)
    readmission_reason  = Column(Text, nullable=True)

    # Mortality
    in_hospital_mortality = Column(Boolean, default=False)
    mortality_date      = Column(String, nullable=True)
    mortality_cause     = Column(Text, nullable=True)

    # Complications
    had_complication    = Column(Boolean, default=False)
    complication_type   = Column(Text, nullable=True)

    # Patient satisfaction (0-10)
    satisfaction_score  = Column(Float, nullable=True)
    satisfaction_notes  = Column(Text, nullable=True)

    # Clinician override rate (was AI decision overridden?)
    ai_decision_overridden = Column(Boolean, default=False)
    override_layer      = Column(String, nullable=True)    # "L3_triage | L2_note | L5_bed"
    override_reason     = Column(Text, nullable=True)

    # RL reward signal (computed from outcomes)
    rl_reward_signal    = Column(Float, nullable=True)     # final delayed reward
    reward_breakdown    = Column(Text, nullable=True)      # JSON: per-agent rewards

    # Status
    outcome_status      = Column(String, default="pending")
    # pending (< 30 days) | complete (outcomes collected) | lost_to_followup

    recorded_at         = Column(DateTime, default=datetime.utcnow)
    followup_due_date   = Column(String, nullable=True)    # 30 days after discharge


# ─────────────────────────────────────────────
# FEDERATED LEARNING ROUNDS
# Each nightly FedAvg aggregation run
# ─────────────────────────────────────────────
class FLRound(Base):
    __tablename__ = "fl_rounds"

    round_id            = Column(String, primary_key=True, default=new_id)
    round_number        = Column(Integer, nullable=False)  # sequential: 1, 2, 3...
    started_at          = Column(DateTime, default=datetime.utcnow)
    completed_at        = Column(DateTime, nullable=True)

    # Participating hospitals (node_ids)
    participating_nodes = Column(Text, nullable=True)      # comma-sep node IDs
    node_count          = Column(Integer, default=1)

    # Models updated this round
    models_updated      = Column(Text, nullable=True)
    # "triage_ppo,bed_ppo,staff_ppo,queue_dqn" — comma-sep

    # Training data volume this round
    total_examples      = Column(Integer, default=0)       # total new RL examples
    examples_per_node   = Column(Text, nullable=True)      # JSON: {node_id: count}

    # Model quality metrics
    avg_reward_before   = Column(Float, nullable=True)     # avg RL reward pre-update
    avg_reward_after    = Column(Float, nullable=True)     # avg RL reward post-update
    improvement_pct     = Column(Float, nullable=True)     # % improvement

    # Privacy
    dp_epsilon          = Column(Float, default=1.5)       # differential privacy ε
    dp_delta            = Column(Float, default=1e-5)      # differential privacy δ
    noise_multiplier    = Column(Float, nullable=True)     # Gaussian noise added

    # Status
    status              = Column(String, default="pending")
    # pending | aggregating | complete | failed
    error_message       = Column(Text, nullable=True)


# ─────────────────────────────────────────────
# FL GRADIENT UPDATES
# Each hospital node's gradient contribution
# NEVER contains patient data — only model gradients
# ─────────────────────────────────────────────
class FLGradientUpdate(Base):
    __tablename__ = "fl_gradient_updates"

    update_id           = Column(String, primary_key=True, default=new_id)
    round_id            = Column(String, nullable=False)   # FK → fl_rounds
    node_id             = Column(String, nullable=False)   # hospital node identifier
    hospital_name       = Column(String, nullable=True)

    # What model was updated
    model_name          = Column(String, nullable=False)
    # "triage_ppo" | "bed_ppo" | "staff_ppo" | "queue_dqn"

    # Training stats (no patient data)
    local_examples_used = Column(Integer, nullable=True)   # how many RL episodes
    local_reward_mean   = Column(Float, nullable=True)     # mean reward on local data
    local_reward_std    = Column(Float, nullable=True)
    training_loss       = Column(Float, nullable=True)

    # Gradient metadata (not the actual weights — too large)
    gradient_norm       = Column(Float, nullable=True)     # L2 norm of gradients
    gradient_checksum   = Column(String, nullable=True)    # SHA256 of compressed update
    compression_ratio   = Column(Float, nullable=True)     # e.g. 100:1

    # Privacy guarantee
    dp_noise_added      = Column(Boolean, default=True)
    contains_pii        = Column(Boolean, default=False)   # ALWAYS False

    submitted_at        = Column(DateTime, default=datetime.utcnow)
    accepted_by_server  = Column(Boolean, default=False)


# ─────────────────────────────────────────────
# DATA FLYWHEEL STATS
# Tracks the network effect compounding over time
# Shows the competitive moat growing
# ─────────────────────────────────────────────
class DataFlywheelStats(Base):
    __tablename__ = "data_flywheel_stats"

    stat_id             = Column(String, primary_key=True, default=new_id)
    recorded_date       = Column(String, nullable=False)   # "YYYY-MM-DD"

    # Network size
    active_hospitals    = Column(Integer, default=1)
    total_nodes         = Column(Integer, default=1)

    # Data volume
    total_rl_examples   = Column(Integer, default=0)       # cumulative training examples
    examples_today      = Column(Integer, default=0)       # new examples this day
    examples_per_day_avg = Column(Float, nullable=True)    # rolling 7-day average

    # Model quality (averaged across all agents)
    avg_triage_accuracy = Column(Float, nullable=True)     # % correct ESI vs physician
    avg_bed_efficiency  = Column(Float, nullable=True)     # % beds assigned <30min
    avg_queue_reduction = Column(Float, nullable=True)     # avg wait time saved (mins)
    avg_readmission_rate = Column(Float, nullable=True)    # 30-day readmission %

    # FL health
    fl_rounds_completed = Column(Integer, default=0)       # total rounds ever
    last_fl_round_id    = Column(String, nullable=True)

    # Competitive moat indicator
    moat_score          = Column(Float, nullable=True)
    # formula: log(hospitals) * log(examples) * avg_improvement
    # grows faster as network scales

    recorded_at         = Column(DateTime, default=datetime.utcnow)


def create_layer7_tables():
    """Creates only L7 tables. All other layers' tables already exist."""
    Base.metadata.create_all(bind=engine)

    # Check if urgency_level column exists in outcome_records, add if missing
    with engine.connect() as conn:
        result = conn.execute(text("PRAGMA table_info(outcome_records)"))
        columns = [row[1] for row in result.fetchall()]
        if 'urgency_level' not in columns:
            conn.execute(text("ALTER TABLE outcome_records ADD COLUMN urgency_level TEXT"))
            conn.commit()

    print("✅ UAHIS Layer 7 tables created (outcome_records, fl_rounds, fl_gradient_updates, data_flywheel_stats).")