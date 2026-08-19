"""
UAHIS Layer 6 — Database Models (Compliance, Safety & Explainability)
══════════════════════════════════════════════════════════════════════
Same SQLite file as all other layers. Adds 4 new tables:

  compliance_records     → immutable 7-year audit trail per agent decision
                           (more detailed than audit_log — includes full state snapshot)
  consent_records        → patient data consent (DPDP Act 2023 + ABDM)
  explainability_records → human-readable justification for every RL decision
  bias_audit_records     → periodic bias checks across age/gender/presenting complaint

Why this layer exists:
  No hospital CMO/legal team will sign a contract for autonomous AI
  without audit trails, explainability, and regulatory compliance.
  This layer is the COMMERCIAL UNLOCK for UAHIS.

Regulations covered:
  - DPDP Act 2023 (India) → consent, purpose limitation, deletion
  - NMC guidelines         → human-in-loop for clinical decisions
  - FDA SaMD Class II      → explainable AI decisions
  - ABDM framework         → health record access consent
  - HIPAA-equivalent       → data minimisation, access control
"""

from sqlalchemy import Column, String, Integer, DateTime, Boolean, Text, Float
from datetime import datetime
from layer1.db.models import Base, engine, SessionLocal, get_db, new_id


# ─────────────────────────────────────────────
# COMPLIANCE RECORDS
# Immutable append-only log of every agent decision
# More detailed than L1 audit_log — includes:
#   full state snapshot, retrieved evidence, confidence, override flag
# Retained 7 years per DPDP Act 2023
# ─────────────────────────────────────────────
class ComplianceRecord(Base):
    __tablename__ = "compliance_records"

    record_id           = Column(String, primary_key=True, default=new_id)
    timestamp           = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Which agent made this decision
    agent_name          = Column(String, nullable=False)
    layer               = Column(String, nullable=False)    # L1 | L2 | L3 | L4 | L5 | L6
    action_type         = Column(String, nullable=False)

    # Patient & visit context
    patient_id          = Column(String, nullable=True)
    appointment_id      = Column(String, nullable=True)
    visit_id            = Column(String, nullable=True)
    triage_id           = Column(String, nullable=True)
    note_id             = Column(String, nullable=True)

    # The decision itself
    decision_summary    = Column(Text, nullable=False)      # what the agent decided
    input_state         = Column(Text, nullable=True)       # state vector / input snapshot
    output_action       = Column(Text, nullable=True)       # what action was taken

    # Evidence used (RAG)
    rag_sources         = Column(Text, nullable=True)       # which KB entries retrieved
    rag_citations       = Column(Text, nullable=True)       # specific guideline citations

    # Safety & confidence
    confidence_score    = Column(Float, nullable=True)      # 0.0-1.0
    safety_rule_applied = Column(String, nullable=True)     # which safety constraint fired
    was_overridden      = Column(Boolean, default=False)    # human overrode agent
    override_by         = Column(String, nullable=True)     # who overrode (doctor/HR/admin)
    override_reason     = Column(Text, nullable=True)

    # Regulatory flags
    requires_human_approval = Column(Boolean, default=False)
    human_approved      = Column(Boolean, nullable=True)
    regulation_ref      = Column(String, nullable=True)     # "NMC_EMERGENCY | FDA_SaMD | DPDP"

    # Immutability marker — never UPDATE this table, only INSERT
    is_immutable        = Column(Boolean, default=True)


# ─────────────────────────────────────────────
# CONSENT RECORDS
# DPDP Act 2023 + ABDM compliant consent management
# One row per consent event per patient per purpose
# ─────────────────────────────────────────────
class ConsentRecord(Base):
    __tablename__ = "consent_records"

    consent_id          = Column(String, primary_key=True, default=new_id)
    patient_id          = Column(String, nullable=False)
    patient_name        = Column(String, nullable=True)
    phone               = Column(String, nullable=True)

    # Consent type (DPDP purpose limitation)
    purpose             = Column(String, nullable=False)
    # clinical_care | billing | research | insurance | quality_audit
    # abdm_health_records | emergency_treatment | follow_up_contact

    # Consent details
    consent_given       = Column(Boolean, nullable=False)
    consent_method      = Column(String, default="verbal")  # verbal | written | digital | implicit
    language            = Column(String, default="english") # language consent was given in
    consent_text        = Column(Text, nullable=True)       # actual text shown to patient

    # Validity
    valid_from          = Column(DateTime, default=datetime.utcnow)
    valid_until         = Column(DateTime, nullable=True)   # None = indefinite
    is_active           = Column(Boolean, default=True)

    # DPDP Act rights
    withdrawal_requested = Column(Boolean, default=False)
    withdrawal_at       = Column(DateTime, nullable=True)
    deletion_requested  = Column(Boolean, default=False)
    deletion_completed  = Column(Boolean, default=False)
    deletion_at         = Column(DateTime, nullable=True)

    # Data minimisation
    data_categories     = Column(Text, nullable=True)       # what data is covered
    sharing_with        = Column(Text, nullable=True)       # insurance, labs, etc.
    abdm_linked         = Column(Boolean, default=False)    # ABHA ID linked consent

    created_at          = Column(DateTime, default=datetime.utcnow)
    created_by          = Column(String, nullable=True)     # staff who recorded consent


# ─────────────────────────────────────────────
# EXPLAINABILITY RECORDS
# Human-readable justification for every RL/AI decision
# Links back to compliance_records
# ─────────────────────────────────────────────
class ExplainabilityRecord(Base):
    __tablename__ = "explainability_records"

    explain_id          = Column(String, primary_key=True, default=new_id)
    record_id           = Column(String, nullable=True)     # FK → compliance_records
    agent_name          = Column(String, nullable=False)
    patient_id          = Column(String, nullable=True)
    timestamp           = Column(DateTime, default=datetime.utcnow)

    # The decision being explained
    decision_type       = Column(String, nullable=False)
    # triage_esi | bed_assignment | queue_reroute | soap_note | icd_code | staff_schedule

    decision_summary    = Column(Text, nullable=False)

    # Groq-generated explanation (human readable)
    plain_english       = Column(Text, nullable=True)
    # e.g. "Patient routed to ICU because NEWS2=8, SpO2 falling, per NICE NG94"

    # Structured breakdown
    key_factors         = Column(Text, nullable=True)       # JSON list of factors
    guidelines_cited    = Column(Text, nullable=True)       # NICE/WHO/ICMR citations
    confidence_pct      = Column(Float, nullable=True)
    alternative_actions = Column(Text, nullable=True)       # what else was considered

    # Audience
    audience            = Column(String, default="clinician")
    # clinician | patient | admin | regulator | audit

    generated_at        = Column(DateTime, default=datetime.utcnow)


# ─────────────────────────────────────────────
# BIAS AUDIT RECORDS
# Regular checks for bias in RL decisions
# Across age, gender, language, presenting complaint
# Required by NMC AI guidelines
# ─────────────────────────────────────────────
class BiasAuditRecord(Base):
    __tablename__ = "bias_audit_records"

    audit_id            = Column(String, primary_key=True, default=new_id)
    audit_date          = Column(String, nullable=False)    # "YYYY-MM-DD"
    agent_audited       = Column(String, nullable=False)    # TriageAgent | BedAllocationAgent

    # Dimension audited
    dimension           = Column(String, nullable=False)
    # gender | age_group | language | urgency | department | presenting_complaint

    # Statistical findings
    group_a             = Column(String, nullable=True)     # e.g. "Male"
    group_b             = Column(String, nullable=True)     # e.g. "Female"
    metric              = Column(String, nullable=True)     # e.g. "avg_esi_assigned"
    group_a_value       = Column(Float, nullable=True)
    group_b_value       = Column(Float, nullable=True)
    disparity_pct       = Column(Float, nullable=True)      # % difference

    # Outcome
    bias_detected       = Column(Boolean, default=False)
    severity            = Column(String, nullable=True)     # low | medium | high | critical
    recommendation      = Column(Text, nullable=True)
    action_taken        = Column(Text, nullable=True)
    reviewed_by         = Column(String, nullable=True)
    resolved            = Column(Boolean, default=False)

    created_at          = Column(DateTime, default=datetime.utcnow)


def create_layer6_tables():
    """Creates only L6 tables. All other layers' tables already exist."""
    Base.metadata.create_all(bind=engine)
    print("✅ UAHIS Layer 6 tables created (compliance_records, consent_records, explainability_records, bias_audit_records).")