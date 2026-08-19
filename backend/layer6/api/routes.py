"""
UAHIS Layer 6 — API Routes (Compliance, Safety & Explainability)

POST /layer6/compliance/log              → log a compliance event (any agent)
POST /layer6/compliance/approve          → human approves a decision
GET  /layer6/compliance/report           → full compliance report
GET  /layer6/compliance/patient/{id}     → patient audit trail
GET  /layer6/compliance/pending          → pending human approvals

POST /layer6/explain                     → generate explanation for a decision
GET  /layer6/explain/{record_id}         → get explanation for compliance record

POST /layer6/consent/collect             → collect patient consent at intake
POST /layer6/consent/verify              → check if consent exists for purpose
POST /layer6/consent/withdraw            → patient withdraws consent (DPDP §8)
POST /layer6/consent/delete              → patient requests data deletion (DPDP §12)
GET  /layer6/consent/patient/{id}        → all consents for a patient

POST /layer6/bias/audit                  → run bias audit
GET  /layer6/bias/results                → view bias audit results

POST /layer6/daily                       → run daily compliance operations
"""

from fastapi import APIRouter, HTTPException, Depends, Query
from pydantic import BaseModel
from typing import Optional, List
from sqlalchemy.orm import Session
from datetime import datetime

from layer1.db.models import get_db
from layer6.db.models import (
    create_layer6_tables, ComplianceRecord, ExplainabilityRecord,
    ConsentRecord, BiasAuditRecord
)
from layer6.pipeline import (
    collect_patient_consent, run_daily_compliance,
    after_triage, after_soap_note, after_bed_assignment,
)
from layer6.agents.audit_trail import (
    log_compliance_event, mark_human_approved,
    generate_compliance_report, get_patient_audit_trail
)
from layer6.agents.explainability import run_explainability, get_explanation_for_decision
from layer6.agents.consent_governance import (
    record_consent, verify_consent, withdraw_consent,
    request_data_deletion, run_bias_audit, get_patient_consents,
    VALID_PURPOSES,
)

router = APIRouter(prefix="/layer6", tags=["Layer 6 — Compliance, Safety & Explainability"])


# ─────────────────────────────────────────────
# REQUEST MODELS
# ─────────────────────────────────────────────

class ComplianceLogRequest(BaseModel):
    agent_name:      str
    layer:           str
    action_type:     str
    decision_summary: str
    patient_id:      Optional[str] = None
    appointment_id:  Optional[str] = None
    visit_id:        Optional[str] = None
    triage_id:       Optional[str] = None
    note_id:         Optional[str] = None
    input_state:     Optional[str] = None
    output_action:   Optional[str] = None
    rag_sources:     Optional[str] = None
    confidence_score: Optional[float] = None
    safety_rule_applied: Optional[str] = None
    was_overridden:  bool = False
    override_by:     Optional[str] = None
    override_reason: Optional[str] = None

class ApproveRequest(BaseModel):
    record_id:       str
    approved_by:     str
    approved:        bool = True
    override_reason: Optional[str] = None

class ExplainRequest(BaseModel):
    agent_name:       str
    decision_type:    str
    decision_summary: str
    key_inputs:       dict
    confidence:       float = 0.80
    patient_id:       Optional[str] = None
    record_id:        Optional[str] = None
    audience:         str = "clinician"

class ConsentCollectRequest(BaseModel):
    patient_id:    str
    patient_name:  Optional[str] = None
    phone:         Optional[str] = None
    language:      str = "english"
    purposes:      Optional[List[str]] = None
    method:        str = "verbal"

class ConsentVerifyRequest(BaseModel):
    patient_id: str
    purpose:    str

class ConsentWithdrawRequest(BaseModel):
    patient_id: str
    purpose:    str
    reason:     Optional[str] = None

class DeletionRequest(BaseModel):
    patient_id: str
    reason:     Optional[str] = None

class BiasAuditRequest(BaseModel):
    agent_name:  str = "TriageAgent"
    audit_date:  Optional[str] = None


# ─────────────────────────────────────────────
# STARTUP
# ─────────────────────────────────────────────

@router.on_event("startup")
def startup_l6():
    create_layer6_tables()


# ─────────────────────────────────────────────
# COMPLIANCE ROUTES
# ─────────────────────────────────────────────

@router.post("/compliance/log")
def log_compliance(req: ComplianceLogRequest, db: Session = Depends(get_db)):
    """Log a compliance event from any agent in any layer."""
    record_id = log_compliance_event(
        db, agent_name=req.agent_name, layer=req.layer,
        action_type=req.action_type, decision_summary=req.decision_summary,
        patient_id=req.patient_id, appointment_id=req.appointment_id,
        visit_id=req.visit_id, triage_id=req.triage_id, note_id=req.note_id,
        input_state=req.input_state, output_action=req.output_action,
        rag_sources=req.rag_sources, confidence_score=req.confidence_score,
        safety_rule_applied=req.safety_rule_applied,
        was_overridden=req.was_overridden, override_by=req.override_by,
        override_reason=req.override_reason,
    )
    return {"success": True, "record_id": record_id}


@router.post("/compliance/approve")
def approve_compliance(req: ApproveRequest, db: Session = Depends(get_db)):
    """Human (doctor/HR/admin) approves or rejects an AI decision (HUMAN-IN-LOOP)."""
    result = mark_human_approved(
        db, req.record_id, req.approved_by, req.approved, req.override_reason
    )
    if not result["success"]:
        raise HTTPException(404, result["error"])
    return result


@router.get("/compliance/report")
def compliance_report(
    from_date: Optional[str] = None,
    to_date:   Optional[str] = None,
    layer:     Optional[str] = None,
    db: Session = Depends(get_db),
):
    """Full compliance report for CMO/legal review."""
    return generate_compliance_report(db, from_date, to_date, layer)


@router.get("/compliance/patient/{patient_id}")
def patient_audit_trail(patient_id: str, db: Session = Depends(get_db)):
    """Complete compliance history for one patient across all layers."""
    return get_patient_audit_trail(db, patient_id)


@router.get("/compliance/pending")
def pending_approvals(limit: int = 20, db: Session = Depends(get_db)):
    """List decisions requiring human approval (not yet actioned)."""
    records = (
        db.query(ComplianceRecord)
        .filter(
            ComplianceRecord.requires_human_approval == True,
            ComplianceRecord.human_approved == None,
        )
        .order_by(ComplianceRecord.timestamp.desc())
        .limit(limit).all()
    )
    return {
        "count": len(records),
        "pending": [
            {
                "record_id":   r.record_id,
                "timestamp":   r.timestamp.isoformat(),
                "layer":       r.layer,
                "agent":       r.agent_name,
                "action":      r.action_type,
                "decision":    r.decision_summary[:100],
                "patient_id":  r.patient_id,
                "regulation":  r.regulation_ref,
            }
            for r in records
        ],
    }


# ─────────────────────────────────────────────
# EXPLAINABILITY ROUTES
# ─────────────────────────────────────────────

@router.post("/explain")
def explain_decision(req: ExplainRequest, db: Session = Depends(get_db)):
    """Generate a human-readable explanation for any AI decision."""
    return run_explainability(
        db,
        agent_name=req.agent_name,
        decision_type=req.decision_type,
        decision_summary=req.decision_summary,
        key_inputs=req.key_inputs,
        confidence=req.confidence,
        patient_id=req.patient_id,
        record_id=req.record_id,
        audience=req.audience,
    )


@router.get("/explain/{record_id}")
def get_explanation(record_id: str, db: Session = Depends(get_db)):
    """Get the explanation linked to a compliance record."""
    result = get_explanation_for_decision(db, record_id)
    if "error" in result:
        raise HTTPException(404, result["error"])
    return result


# ─────────────────────────────────────────────
# CONSENT ROUTES
# ─────────────────────────────────────────────

@router.get("/consent/purposes")
def list_purposes():
    """List all valid consent purposes (DPDP Act compliant)."""
    return {
        "purposes": [
            {"purpose": k, "description": v}
            for k, v in VALID_PURPOSES.items()
        ]
    }


@router.post("/consent/collect")
def collect_consent(req: ConsentCollectRequest, db: Session = Depends(get_db)):
    """Collect patient consent at intake (L1 IntakeAgent calls this)."""
    return collect_patient_consent(
        db, req.patient_id, req.patient_name, req.phone,
        req.language, req.purposes, req.method,
    )


@router.post("/consent/verify")
def verify_consent_endpoint(req: ConsentVerifyRequest, db: Session = Depends(get_db)):
    """Check if valid consent exists for a purpose (any agent calls this before data access)."""
    return verify_consent(db, req.patient_id, req.purpose)


@router.post("/consent/withdraw")
def withdraw_consent_endpoint(req: ConsentWithdrawRequest, db: Session = Depends(get_db)):
    """Patient withdraws consent (DPDP Act Section 8 — must be actioned within 72h)."""
    result = withdraw_consent(db, req.patient_id, req.purpose, req.reason)
    if not result.get("success"):
        raise HTTPException(404, result.get("error"))
    return result


@router.post("/consent/delete")
def request_deletion(req: DeletionRequest, db: Session = Depends(get_db)):
    """Patient requests data deletion (DPDP Act Section 12 — right to erasure)."""
    return request_data_deletion(db, req.patient_id, req.reason)


@router.get("/consent/patient/{patient_id}")
def patient_consents(patient_id: str, db: Session = Depends(get_db)):
    """All consent records for a patient."""
    return get_patient_consents(db, patient_id)


# ─────────────────────────────────────────────
# BIAS AUDIT ROUTES
# ─────────────────────────────────────────────

@router.post("/bias/audit")
def run_bias(req: BiasAuditRequest, db: Session = Depends(get_db)):
    """Run a bias audit on an RL agent (required weekly per NMC AI guidelines)."""
    return run_bias_audit(db, req.agent_name, req.audit_date)


@router.get("/bias/results")
def bias_results(limit: int = 20, db: Session = Depends(get_db)):
    """Recent bias audit results."""
    audits = (
        db.query(BiasAuditRecord)
        .order_by(BiasAuditRecord.created_at.desc())
        .limit(limit).all()
    )
    return {
        "count": len(audits),
        "flagged": sum(1 for a in audits if a.bias_detected),
        "results": [
            {
                "audit_id":       a.audit_id,
                "audit_date":     a.audit_date,
                "agent":          a.agent_audited,
                "dimension":      a.dimension,
                "group_a":        f"{a.group_a}: {a.group_a_value}",
                "group_b":        f"{a.group_b}: {a.group_b_value}",
                "disparity_pct":  a.disparity_pct,
                "bias_detected":  a.bias_detected,
                "severity":       a.severity,
                "recommendation": a.recommendation,
                "resolved":       a.resolved,
            }
            for a in audits
        ],
    }


# ─────────────────────────────────────────────
# DAILY OPERATIONS
# ─────────────────────────────────────────────

@router.post("/daily")
def daily_compliance(db: Session = Depends(get_db)):
    """Run daily compliance: bias audits + pending approvals + expired consents."""
    return run_daily_compliance(db)