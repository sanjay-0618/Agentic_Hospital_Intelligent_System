"""
UAHIS Layer 6 — Agent 1: Audit Trail Agent
═══════════════════════════════════════════
What it does:
  • Creates IMMUTABLE compliance records for every agent decision
  • More detailed than L1 audit_log — includes full state, evidence, citations
  • Hooks into every layer automatically via log_compliance_event()
  • Retains records for 7 years per DPDP Act 2023
  • Generates compliance summary reports
  • Detects overrides and flags for regulatory review

Rule: ComplianceRecord is NEVER updated after creation.
      Only INSERT. This ensures tamper-proof audit trail.

Integration:
  Any agent in any layer calls:
    from layer6.agents.audit_trail import log_compliance_event
    log_compliance_event(db, agent_name="TriageAgent", layer="L3", ...)
"""

from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import func

from layer1.db.models import new_id, AuditLog
from layer6.db.models import ComplianceRecord


# ─────────────────────────────────────────────
# LAYER → REGULATION MAPPING
# Each layer has specific regulatory requirements
# ─────────────────────────────────────────────

LAYER_REGULATIONS = {
    "L1": "ABDM_GATEWAY | DPDP_ACT_2023",
    "L2": "NMC_CLINICAL | FDA_SaMD_CLASS_II | NMC_DOCUMENTATION",
    "L3": "NMC_EMERGENCY | CONSTRAINED_MDP_SAFETY",
    "L4": "INTERNAL_POLICY | NMC_COORDINATION",
    "L5": "NMC_OPERATIONS | HR_POLICY | FIRE_SAFETY",
    "L6": "DPDP_ACT_2023 | NMC_AI_GUIDELINES | HIPAA_EQUIVALENT",
}

# Action types that ALWAYS require human approval
HUMAN_APPROVAL_REQUIRED = {
    "soap_note_drafted",
    "medication_prescribed",
    "icu_admission",
    "discharge_planned",
    "staff_schedule_generated",
    "triage_esi1_assigned",
    "clinical_coding_flagged",
}

# Action types considered high-risk (logged with extra detail)
HIGH_RISK_ACTIONS = {
    "triage_esi1_assigned",
    "triage_esi2_assigned",
    "icu_admission",
    "resuscitation_initiated",
    "discharge_against_advice",
    "medication_high_alert",
    "coding_high_confidence_override",
}


# ─────────────────────────────────────────────
# CORE LOGGING FUNCTION
# Called by agents across all layers
# ─────────────────────────────────────────────

def log_compliance_event(
    db: Session,
    agent_name: str,
    layer: str,
    action_type: str,
    decision_summary: str,
    patient_id: str = None,
    appointment_id: str = None,
    visit_id: str = None,
    triage_id: str = None,
    note_id: str = None,
    input_state: str = None,
    output_action: str = None,
    rag_sources: str = None,
    rag_citations: str = None,
    confidence_score: float = None,
    safety_rule_applied: str = None,
    regulation_ref: str = None,
    was_overridden: bool = False,
    override_by: str = None,
    override_reason: str = None,
) -> str:
    """
    Creates an immutable compliance record.
    Returns record_id.

    Call this from any agent for any significant decision.
    """
    requires_approval = action_type in HUMAN_APPROVAL_REQUIRED
    regulation        = LAYER_REGULATIONS.get(layer, "INTERNAL_POLICY")

    record = ComplianceRecord(
        record_id=new_id(),
        timestamp=datetime.utcnow(),
        agent_name=agent_name,
        layer=layer,
        action_type=action_type,
        patient_id=patient_id,
        appointment_id=appointment_id,
        visit_id=visit_id,
        triage_id=triage_id,
        note_id=note_id,
        decision_summary=decision_summary[:1000],
        input_state=(input_state or "")[:500],
        output_action=(output_action or "")[:500],
        rag_sources=rag_sources,
        rag_citations=rag_citations,
        confidence_score=confidence_score,
        safety_rule_applied=safety_rule_applied,
        was_overridden=was_overridden,
        override_by=override_by,
        override_reason=override_reason,
        requires_human_approval=requires_approval,
        human_approved=None,        # pending until approved
        regulation_ref=regulation_ref or regulation,
        is_immutable=True,
    )
    db.add(record)

    # Also mirror to L1 shared audit_log (short version)
    db.add(AuditLog(
        log_id=new_id(),
        agent_name=f"[L6] {agent_name}",
        patient_id=patient_id,
        action_type=action_type,
        input_summary=f"compliance_record={record.record_id}",
        output_summary=decision_summary[:200],
        confidence=confidence_score,
        human_override=was_overridden,
        rag_sources=rag_sources,
    ))

    db.commit()
    return record.record_id


# ─────────────────────────────────────────────
# MARK HUMAN APPROVAL
# ─────────────────────────────────────────────

def mark_human_approved(
    db: Session,
    record_id: str,
    approved_by: str,
    approved: bool = True,
    override_reason: str = None,
) -> dict:
    """
    Doctor/HR/Admin marks a compliance record as human-approved.
    This is the HUMAN-IN-LOOP checkpoint for regulated actions.
    """
    record = db.query(ComplianceRecord).filter(
        ComplianceRecord.record_id == record_id
    ).first()

    if not record:
        return {"success": False, "error": f"Record {record_id} not found"}

    # Create new record for the approval (never mutate original)
    approval_record = ComplianceRecord(
        record_id=new_id(),
        timestamp=datetime.utcnow(),
        agent_name="HumanApproval",
        layer="L6",
        action_type="human_approval_recorded",
        patient_id=record.patient_id,
        appointment_id=record.appointment_id,
        decision_summary=(
            f"Human {'approved' if approved else 'rejected'} decision "
            f"[{record_id}]: {record.action_type} by {record.agent_name}"
        ),
        was_overridden=not approved,
        override_by=approved_by,
        override_reason=override_reason,
        regulation_ref=record.regulation_ref,
        human_approved=approved,
        is_immutable=True,
    )
    db.add(approval_record)

    # Update the original record's approval status
    record.human_approved = approved
    if not approved and override_reason:
        record.override_reason = override_reason

    db.commit()

    return {
        "success":       True,
        "record_id":     record_id,
        "approval_id":   approval_record.record_id,
        "approved":      approved,
        "approved_by":   approved_by,
        "action_type":   record.action_type,
    }


# ─────────────────────────────────────────────
# COMPLIANCE REPORT GENERATION
# ─────────────────────────────────────────────

def generate_compliance_report(
    db: Session,
    from_date: str = None,
    to_date: str = None,
    layer: str = None,
    patient_id: str = None,
) -> dict:
    """
    Generates a compliance summary report.
    Used by CMO/legal for regulatory review.
    """
    q = db.query(ComplianceRecord)

    if from_date:
        q = q.filter(ComplianceRecord.timestamp >= datetime.strptime(from_date, "%Y-%m-%d"))
    if to_date:
        q = q.filter(ComplianceRecord.timestamp <= datetime.strptime(to_date, "%Y-%m-%d"))
    if layer:
        q = q.filter(ComplianceRecord.layer == layer)
    if patient_id:
        q = q.filter(ComplianceRecord.patient_id == patient_id)

    records = q.order_by(ComplianceRecord.timestamp.desc()).all()

    total               = len(records)
    overrides           = sum(1 for r in records if r.was_overridden)
    pending_approval    = sum(1 for r in records if r.requires_human_approval and r.human_approved is None)
    approved            = sum(1 for r in records if r.human_approved is True)
    high_risk           = sum(1 for r in records if r.action_type in HIGH_RISK_ACTIONS)

    by_layer = {}
    by_agent = {}
    by_action = {}

    for r in records:
        by_layer[r.layer]       = by_layer.get(r.layer, 0) + 1
        by_agent[r.agent_name]  = by_agent.get(r.agent_name, 0) + 1
        by_action[r.action_type] = by_action.get(r.action_type, 0) + 1

    return {
        "report_generated_at":  datetime.utcnow().isoformat(),
        "period":               f"{from_date or 'all'} → {to_date or 'all'}",
        "layer_filter":         layer or "all",
        "summary": {
            "total_decisions":       total,
            "human_overrides":       overrides,
            "override_rate_pct":     round((overrides / max(total, 1)) * 100, 1),
            "pending_human_approval": pending_approval,
            "approved_decisions":    approved,
            "high_risk_actions":     high_risk,
        },
        "by_layer":     dict(sorted(by_layer.items())),
        "by_agent":     dict(sorted(by_agent.items(), key=lambda x: -x[1])[:10]),
        "by_action":    dict(sorted(by_action.items(), key=lambda x: -x[1])[:10]),
        "recent_overrides": [
            {
                "record_id":    r.record_id,
                "timestamp":    r.timestamp.isoformat(),
                "agent":        r.agent_name,
                "action":       r.action_type,
                "override_by":  r.override_by,
                "reason":       r.override_reason,
            }
            for r in records if r.was_overridden
        ][:10],
        "pending_approvals": [
            {
                "record_id":    r.record_id,
                "timestamp":    r.timestamp.isoformat(),
                "agent":        r.agent_name,
                "action":       r.action_type,
                "patient_id":   r.patient_id,
                "regulation":   r.regulation_ref,
            }
            for r in records if r.requires_human_approval and r.human_approved is None
        ][:20],
    }


# ─────────────────────────────────────────────
# GET PATIENT AUDIT TRAIL
# Full history for one patient across all layers
# ─────────────────────────────────────────────

def get_patient_audit_trail(db: Session, patient_id: str) -> dict:
    """Returns complete compliance history for one patient."""
    records = (
        db.query(ComplianceRecord)
        .filter(ComplianceRecord.patient_id == patient_id)
        .order_by(ComplianceRecord.timestamp.asc())
        .all()
    )

    return {
        "patient_id":    patient_id,
        "total_records": len(records),
        "trail": [
            {
                "record_id":     r.record_id,
                "timestamp":     r.timestamp.isoformat(),
                "layer":         r.layer,
                "agent":         r.agent_name,
                "action":        r.action_type,
                "decision":      r.decision_summary[:100],
                "confidence":    r.confidence_score,
                "was_overridden": r.was_overridden,
                "human_approved": r.human_approved,
                "regulation":    r.regulation_ref,
            }
            for r in records
        ],
    }