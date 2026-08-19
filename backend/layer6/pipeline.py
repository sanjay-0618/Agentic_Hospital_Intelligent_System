"""
UAHIS Layer 6 — Compliance, Safety & Explainability Pipeline
═════════════════════════════════════════════════════════════
Orchestrates all 3 Layer 6 agents.

Two usage modes:

1. HOOKS — called automatically by other layers after key decisions:
   after_triage(db, triage_result)       → called by L3
   after_soap_note(db, note_id, ...)     → called by L2
   after_bed_assignment(db, bed_result)  → called by L5
   after_booking(db, booking_result)     → called by L1

2. DIRECT — called explicitly for governance:
   collect_patient_consent(db, patient_id, purposes)
   run_daily_compliance(db)   → bias audit + pending approvals
   generate_report(db, ...)   → CMO/legal report
"""

from datetime import datetime, timedelta
from sqlalchemy.orm import Session

from layer6.db.models import create_layer6_tables
from layer6.agents.audit_trail import (
    log_compliance_event, generate_compliance_report, get_patient_audit_trail
)
from layer6.agents.explainability import run_explainability
from layer6.agents.consent_governance import (
    record_consent, verify_consent, withdraw_consent,
    request_data_deletion, run_bias_audit, get_patient_consents,
    VALID_PURPOSES,
)


# ─────────────────────────────────────────────
# INTEGRATION HOOKS
# These are called automatically by other layers
# after significant decisions
# ─────────────────────────────────────────────

def after_triage(db: Session, triage_result: dict) -> dict:
    """
    Called by Layer 3 after triage decision.
    Logs compliance + generates explanation.

    Usage in L3 triage_agent.py (add at end of run_triage):
        from layer6.pipeline import after_triage
        l6 = after_triage(db, triage_result)
    """
    patient_id = triage_result.get("patient_id")
    esi        = triage_result.get("esi_level", 3)
    news2      = triage_result.get("news2_score", 0) or 0
    route      = triage_result.get("route_to", "ED")
    escalate   = triage_result.get("escalate_physician", False)

    decision_summary = (
        f"ESI-{esi} assigned. Route → {route}. "
        f"NEWS2={news2:.1f}. "
        f"{'Physician escalated.' if escalate else ''}"
    )

    # 1. Compliance record
    record_id = log_compliance_event(
        db,
        agent_name="TriageAgent",
        layer="L3",
        action_type=f"triage_esi{esi}_assigned",
        decision_summary=decision_summary,
        patient_id=patient_id,
        triage_id=triage_result.get("triage_id"),
        input_state=f"news2={news2}, esi_floor={triage_result.get('esi_floor')}",
        output_action=f"esi={esi}, route={route}, escalate={escalate}",
        confidence_score=triage_result.get("rl_confidence", 0.85),
        safety_rule_applied="CONSTRAINED_MDP_ESI_FLOOR" if triage_result.get("esi_floor") else None,
        regulation_ref="NMC_EMERGENCY | CONSTRAINED_MDP_SAFETY",
    )

    # 2. Explanation (clinician audience)
    explanation = run_explainability(
        db,
        agent_name="TriageAgent",
        decision_type="triage_esi",
        decision_summary=decision_summary,
        key_inputs={
            "news2_score":    news2,
            "esi_level":      esi,
            "route_to":       route,
            "escalate":       escalate,
            "deterioration_risk": triage_result.get("deterioration_risk", 0),
            "heart_rate":     triage_result.get("heart_rate"),
            "spo2":           triage_result.get("spo2"),
        },
        confidence=triage_result.get("rl_confidence", 0.85),
        patient_id=patient_id,
        record_id=record_id,
        audience="clinician",
    )

    return {
        "compliance_record_id": record_id,
        "explanation":          explanation,
        "plain_english":        explanation.get("plain_english"),
    }


def after_soap_note(
    db: Session,
    note_id: str,
    patient_id: str,
    appointment_id: str,
    soap_dict: dict,
    confidence: float = 0.80,
    is_signed: bool = False,
) -> dict:
    """
    Called by Layer 2 after SOAP note is drafted or signed.

    Usage in L2 documentation_agent.py:
        from layer6.pipeline import after_soap_note
        l6 = after_soap_note(db, note_id, patient_id, ...)
    """
    status   = "signed" if is_signed else "draft"
    decision = f"SOAP note {status} for appointment {appointment_id}. Confidence: {confidence:.0%}."
    if soap_dict.get("flags"):
        decision += f" Flags: {soap_dict['flags']}"

    record_id = log_compliance_event(
        db,
        agent_name="DocumentationAgent",
        layer="L2",
        action_type="soap_note_drafted" if not is_signed else "soap_note_signed",
        decision_summary=decision,
        patient_id=patient_id,
        appointment_id=appointment_id,
        note_id=note_id,
        rag_sources="patient_ehr,prior_clinical_notes",
        confidence_score=confidence,
        regulation_ref="NMC_DOCUMENTATION | FDA_SaMD_CLASS_II",
    )

    explanation = run_explainability(
        db,
        agent_name="DocumentationAgent",
        decision_type="documentation_soap",
        decision_summary=decision,
        key_inputs={
            "assessment": (soap_dict.get("assessment") or "")[:100],
            "plan":       (soap_dict.get("plan") or "")[:100],
            "confidence": confidence,
            "is_signed":  is_signed,
        },
        confidence=confidence,
        patient_id=patient_id,
        record_id=record_id,
        audience="clinician",
    )

    return {
        "compliance_record_id": record_id,
        "plain_english":        explanation.get("plain_english"),
    }


def after_bed_assignment(db: Session, bed_result: dict, patient_id: str) -> dict:
    """
    Called by Layer 5 after bed is assigned.

    Usage in L5 bed_allocation.py:
        from layer6.pipeline import after_bed_assignment
        l6 = after_bed_assignment(db, result, patient_id)
    """
    if not bed_result.get("success"):
        return {}

    decision = (
        f"Bed {bed_result.get('bed_number')} assigned in {bed_result.get('ward')} ward. "
        f"ESI-{bed_result.get('esi_level')}. "
        f"Safety override: {bed_result.get('safety_override')}."
    )

    record_id = log_compliance_event(
        db,
        agent_name="BedAllocationAgent",
        layer="L5",
        action_type="bed_assigned",
        decision_summary=decision,
        patient_id=patient_id,
        input_state=f"esi={bed_result.get('esi_level')}, urgency={bed_result.get('urgency_level')}",
        output_action=f"bed={bed_result.get('bed_number')}, ward={bed_result.get('ward')}",
        confidence_score=bed_result.get("rl_confidence", 0.80),
        safety_rule_applied="ESI_WARD_MINIMUM" if bed_result.get("safety_override") else None,
        regulation_ref="NMC_OPERATIONS | INTERNAL_POLICY",
    )

    return {"compliance_record_id": record_id}


def after_booking(db: Session, booking_result: dict, patient_id: str) -> dict:
    """Called by Layer 1 after appointment booking."""
    if not booking_result.get("success"):
        return {}

    record_id = log_compliance_event(
        db,
        agent_name="SchedulingAgent",
        layer="L1",
        action_type="appointment_booked",
        decision_summary=(
            f"Appointment {booking_result.get('appointment_id')} booked. "
            f"Doctor: {booking_result.get('doctor_name')}. "
            f"Date: {booking_result.get('date')} at {booking_result.get('time')}."
        ),
        patient_id=patient_id,
        appointment_id=booking_result.get("appointment_id"),
        confidence_score=1.0,
        regulation_ref="ABDM_GATEWAY | DPDP_ACT_2023",
    )

    return {"compliance_record_id": record_id}


# ─────────────────────────────────────────────
# CONSENT COLLECTION (for new patients)
# ─────────────────────────────────────────────

def collect_patient_consent(
    db: Session,
    patient_id: str,
    patient_name: str = None,
    phone: str = None,
    language: str = "english",
    purposes: list = None,
    method: str = "verbal",
) -> dict:
    """
    Collects consent for all standard purposes at patient intake.
    Called by Layer 1 IntakeAgent during registration.

    Integration in L1 intake_agent.py:
        from layer6.pipeline import collect_patient_consent
        collect_patient_consent(db, patient_id, purposes=["clinical_care","billing"])
    """
    if not purposes:
        purposes = ["clinical_care", "billing", "follow_up_contact"]

    results = []
    for purpose in purposes:
        r = record_consent(
            db,
            patient_id=patient_id,
            purpose=purpose,
            consent_given=True,
            patient_name=patient_name,
            phone=phone,
            language=language,
            consent_method=method,
            created_by="IntakeAgent",
        )
        results.append({"purpose": purpose, "success": r.get("success"), "consent_id": r.get("consent_id")})

    return {
        "patient_id":     patient_id,
        "consents_recorded": len([r for r in results if r["success"]]),
        "results":        results,
        "dpdp_compliant": True,
    }


# ─────────────────────────────────────────────
# DAILY COMPLIANCE OPERATIONS
# Run once per day (cron job or manual)
# ─────────────────────────────────────────────

def run_daily_compliance(db: Session) -> dict:
    """
    Daily compliance operations:
    1. Bias audit on TriageAgent and BedAllocationAgent
    2. Check for pending human approvals > 24h
    3. Check for expired consents
    4. Generate compliance summary
    """
    print("\n  🔒 Layer 6 — Daily Compliance Run")

    today = datetime.utcnow().strftime("%Y-%m-%d")

    # 1. Bias audits
    triage_bias = run_bias_audit(db, "TriageAgent", today)
    bed_bias    = run_bias_audit(db, "BedAllocationAgent", today)
    print(f"     Triage bias: {triage_bias['overall_status']}")
    print(f"     Bed bias:    {bed_bias['overall_status']}")

    # 2. Pending approvals > 24h
    cutoff = datetime.utcnow() - timedelta(hours=24)
    from layer6.db.models import ComplianceRecord
    overdue = db.query(ComplianceRecord).filter(
        ComplianceRecord.requires_human_approval == True,
        ComplianceRecord.human_approved == None,
        ComplianceRecord.timestamp < cutoff,
    ).count()

    # 3. Expired consents
    from layer6.db.models import ConsentRecord
    expired = db.query(ConsentRecord).filter(
        ConsentRecord.is_active == True,
        ConsentRecord.valid_until != None,
        ConsentRecord.valid_until < datetime.utcnow(),
    ).all()
    for c in expired:
        c.is_active = False
    if expired:
        db.commit()

    # 4. Summary report (today)
    report = generate_compliance_report(db, from_date=today, to_date=today)

    print(f"     Overdue approvals: {overdue}")
    print(f"     Expired consents cleaned: {len(expired)}")
    print(f"     Today's decisions: {report['summary']['total_decisions']}")

    return {
        "date":                 today,
        "bias_audit_triage":    triage_bias,
        "bias_audit_beds":      bed_bias,
        "overdue_approvals":    overdue,
        "expired_consents_cleaned": len(expired),
        "compliance_summary":   report["summary"],
        "alerts": (
            ["⚠️ BIAS DETECTED in TriageAgent"] if triage_bias["bias_detected"] else []
        ) + (
            [f"⚠️ {overdue} decisions pending human approval > 24h"] if overdue > 0 else []
        ),
    }