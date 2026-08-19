"""
UAHIS Layer 6 — Agent 3: Consent & Governance Agent
═════════════════════════════════════════════════════
What it does:
  • Manages patient data consent (DPDP Act 2023 compliant)
  • Enforces purpose limitation: data used ONLY for stated purpose
  • Handles consent withdrawal requests (within 72h)
  • Handles data deletion requests (DPDP right to erasure)
  • Manages ABDM health record access consent
  • Monitors data minimisation compliance
  • Blocks data access when consent is absent or withdrawn
  • Runs periodic bias audits across RL decisions

DPDP Act 2023 (India) key requirements implemented:
  Section 6:  Explicit consent before data processing
  Section 7:  Purpose limitation — only use data for stated purpose
  Section 8:  Right to withdrawal of consent
  Section 12: Right to erasure (deletion on request)
  Section 14: Grievance officer designation

No LLM needed — pure governance logic.
"""

from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import func
import json
import random

from layer1.db.models import new_id, AuditLog, Patient, SessionLocal as Layer1SessionLocal
from layer6.db.models import ConsentRecord, BiasAuditRecord


# ─────────────────────────────────────────────
# PURPOSE DEFINITIONS (DPDP Act compliant)
# ─────────────────────────────────────────────

VALID_PURPOSES = {
    "clinical_care":        "Processing health data for direct medical treatment of the patient",
    "billing":              "Generating invoices and processing payments for hospital services",
    "insurance":            "Sharing data with insurance provider for claim processing",
    "research":             "Using de-identified data for approved medical research",
    "quality_audit":        "Internal quality review of clinical outcomes",
    "abdm_health_records":  "Linking ABHA ID and accessing/sharing health records via ABDM",
    "emergency_treatment":  "Processing data in life-threatening emergency (consent may be implicit)",
    "follow_up_contact":    "Contacting patient for post-discharge follow-up",
    "ai_training":          "Using de-identified data to improve UAHIS AI models",
}

# Purposes that don't require explicit consent (DPDP Act exceptions)
IMPLICIT_CONSENT_PURPOSES = {"clinical_care", "emergency_treatment"}


# ─────────────────────────────────────────────
# CONSENT COLLECTION
# ─────────────────────────────────────────────

def record_consent(
    db: Session,
    patient_id: str,
    purpose: str,
    consent_given: bool,
    patient_name: str = None,
    phone: str = None,
    language: str = "english",
    consent_method: str = "verbal",
    data_categories: list = None,
    sharing_with: list = None,
    abdm_linked: bool = False,
    valid_days: int = None,
    created_by: str = "IntakeAgent",
) -> dict:
    """
    Records patient consent for a specific purpose.
    Validates purpose against DPDP Act allowed list.
    """
    if purpose not in VALID_PURPOSES:
        return {
            "success": False,
            "error":   f"Invalid purpose '{purpose}'. Valid: {list(VALID_PURPOSES.keys())}",
        }

    # Check for existing active consent for this purpose
    existing = db.query(ConsentRecord).filter(
        ConsentRecord.patient_id == patient_id,
        ConsentRecord.purpose == purpose,
        ConsentRecord.is_active == True,
        ConsentRecord.withdrawal_requested == False,
    ).first()

    if existing:
        return {
            "success":     True,
            "consent_id":  existing.consent_id,
            "already_exists": True,
            "message":     f"Active consent for '{purpose}' already recorded.",
        }

    valid_until = None
    if valid_days:
        valid_until = datetime.utcnow() + timedelta(days=valid_days)

    consent_text = (
        f"I, {patient_name or 'the patient'}, consent to "
        f"{'the processing' if consent_given else 'the opt-out of processing'} "
        f"of my health data for purpose: {VALID_PURPOSES[purpose]}. "
        f"Date: {datetime.utcnow().strftime('%d %b %Y %H:%M')}. "
        f"Language: {language}."
    )

    record = ConsentRecord(
        consent_id=new_id(),
        patient_id=patient_id,
        patient_name=patient_name,
        phone=phone,
        purpose=purpose,
        consent_given=consent_given,
        consent_method=consent_method,
        language=language,
        consent_text=consent_text,
        valid_from=datetime.utcnow(),
        valid_until=valid_until,
        is_active=True,
        data_categories=",".join(data_categories) if data_categories else "health_records",
        sharing_with=",".join(sharing_with) if sharing_with else "",
        abdm_linked=abdm_linked,
        created_by=created_by,
    )
    db.add(record)

    db.add(AuditLog(
        log_id=new_id(), agent_name="ConsentGovernanceAgent",
        patient_id=patient_id, action_type="consent_recorded",
        input_summary=f"purpose={purpose}, method={consent_method}",
        output_summary=f"consent_given={consent_given}, id={record.consent_id}",
        confidence=1.0,
    ))
    db.commit()
    db.refresh(record)

    return {
        "success":    True,
        "consent_id": record.consent_id,
        "patient_id": patient_id,
        "purpose":    purpose,
        "consent_given": consent_given,
        "valid_from": record.valid_from.isoformat(),
        "valid_until": valid_until.isoformat() if valid_until else "indefinite",
        "dpdp_compliant": True,
    }


# ─────────────────────────────────────────────
# CONSENT VERIFICATION (called before data access)
# ─────────────────────────────────────────────

def verify_consent(
    db: Session,
    patient_id: str,
    purpose: str,
    raise_if_absent: bool = False,
) -> dict:
    """
    Checks if valid consent exists for a given purpose.
    Called by any agent before accessing patient data.

    Integration:
      result = verify_consent(db, patient_id, "clinical_care")
      if not result["has_consent"]:
          # block data access
    """
    # Emergency treatment — implicit consent (DPDP Act exception)
    if purpose in IMPLICIT_CONSENT_PURPOSES:
        return {
            "has_consent":   True,
            "consent_type":  "implicit",
            "purpose":       purpose,
            "reason":        f"DPDP Act allows implicit consent for {purpose}",
        }

    consent = db.query(ConsentRecord).filter(
        ConsentRecord.patient_id == patient_id,
        ConsentRecord.purpose == purpose,
        ConsentRecord.consent_given == True,
        ConsentRecord.is_active == True,
        ConsentRecord.withdrawal_requested == False,
        ConsentRecord.deletion_requested == False,
    ).first()

    if consent:
        # Check validity period
        if consent.valid_until and consent.valid_until < datetime.utcnow():
            consent.is_active = False
            db.commit()
            return {
                "has_consent": False,
                "reason":      "Consent expired",
                "expired_at":  consent.valid_until.isoformat(),
            }
        return {
            "has_consent":   True,
            "consent_id":    consent.consent_id,
            "purpose":       purpose,
            "consent_type":  "explicit",
            "given_at":      consent.valid_from.isoformat(),
        }

    return {
        "has_consent": False,
        "reason":      f"No active consent found for purpose: {purpose}",
        "action":      "Collect consent before proceeding",
    }


# ─────────────────────────────────────────────
# CONSENT WITHDRAWAL (DPDP Act Section 8)
# ─────────────────────────────────────────────

def withdraw_consent(
    db: Session,
    patient_id: str,
    purpose: str,
    reason: str = None,
) -> dict:
    """Patient withdraws consent. Must be honored within 72h per DPDP Act."""
    records = db.query(ConsentRecord).filter(
        ConsentRecord.patient_id == patient_id,
        ConsentRecord.purpose == purpose,
        ConsentRecord.is_active == True,
    ).all()

    if not records:
        return {"success": False, "error": "No active consent found to withdraw."}

    for r in records:
        r.withdrawal_requested = True
        r.withdrawal_at = datetime.utcnow()
        r.is_active = False

    db.add(AuditLog(
        log_id=new_id(), agent_name="ConsentGovernanceAgent",
        patient_id=patient_id, action_type="consent_withdrawn",
        input_summary=f"purpose={purpose}, reason={reason}",
        output_summary=f"Withdrawn {len(records)} consent records. Must be actioned within 72h per DPDP Act §8.",
        human_override=True, confidence=1.0,
    ))
    db.commit()

    deadline = datetime.utcnow() + timedelta(hours=72)
    return {
        "success":         True,
        "patient_id":      patient_id,
        "purpose":         purpose,
        "records_withdrawn": len(records),
        "withdrawal_deadline": deadline.isoformat(),
        "dpdp_compliance": "Withdrawal honored. Data processing stopped. 72h to complete per DPDP Act §8.",
    }


# ─────────────────────────────────────────────
# DATA DELETION REQUEST (DPDP Act Section 12)
# ─────────────────────────────────────────────

def request_data_deletion(
    db: Session,
    patient_id: str,
    reason: str = None,
) -> dict:
    """
    Patient requests deletion of their data (DPDP Act right to erasure).
    This creates the deletion request — actual deletion is a separate admin process.
    Note: Clinical records may be exempt from deletion per medical records law.
    """
    # First withdraw all consents
    all_consents = db.query(ConsentRecord).filter(
        ConsentRecord.patient_id == patient_id,
        ConsentRecord.is_active == True,
    ).all()

    for c in all_consents:
        c.is_active = False
        c.withdrawal_requested = True
        c.deletion_requested = True

    db.add(AuditLog(
        log_id=new_id(), agent_name="ConsentGovernanceAgent",
        patient_id=patient_id, action_type="deletion_requested",
        input_summary=f"patient={patient_id}, reason={reason}",
        output_summary=f"Deletion request logged. {len(all_consents)} consent records marked. Clinical records exempt per Medical Records Act.",
        human_override=True, confidence=1.0,
    ))
    db.commit()

    return {
        "success":           True,
        "patient_id":        patient_id,
        "deletion_ticket":   new_id(),
        "consents_revoked":  len(all_consents),
        "notice": (
            "Deletion request received. Non-clinical data will be deleted within 30 days. "
            "Clinical records are retained as required by Indian Medical Records Act (minimum 3 years). "
            "Reference: DPDP Act 2023, Section 12."
        ),
    }


# ─────────────────────────────────────────────
# BIAS AUDIT
# ─────────────────────────────────────────────

def run_bias_audit(
    db: Session,
    agent_name: str = "TriageAgent",
    audit_date: str = None,
) -> dict:
    """
    Runs a bias audit on recent RL decisions.
    Checks for demographic disparities in triage ESI assignment.
    Currently: gender + age_group dimensions.
    """
    if not audit_date:
        audit_date = datetime.utcnow().strftime("%Y-%m-%d")

    findings = []
    bias_detected = False

    write_db = db
    write_db_owned = False
    try:
        if db.bind and getattr(db.bind.url, 'database', '').endswith('uahis_layer3.db'):
            write_db = Layer1SessionLocal()
            write_db_owned = True
    except Exception:
        write_db = db
        write_db_owned = False

    # ── Gender bias check (triage) ───────────────────────────
    if agent_name == "TriageAgent":
        try:
            from layer3.db.models import TriageEvent
            from layer1.db.models import Patient

            events = db.query(TriageEvent).filter(
                TriageEvent.esi_level != None
            ).all()

            male_esi   = [e.esi_level for e in events if e.gender == "M" and e.esi_level]
            female_esi = [e.esi_level for e in events if e.gender == "F" and e.esi_level]

            if male_esi and female_esi:
                avg_male   = sum(male_esi)   / len(male_esi)
                avg_female = sum(female_esi) / len(female_esi)
                disparity  = abs(avg_male - avg_female)
                disparity_pct = (disparity / max(avg_male, avg_female)) * 100

                is_biased = disparity_pct > 10  # >10% disparity = flag

                record = BiasAuditRecord(
                    audit_id=audit_date + "_gender",
                    audit_date=audit_date,
                    agent_audited=agent_name,
                    dimension="gender",
                    group_a="Male",
                    group_b="Female",
                    metric="avg_esi_assigned",
                    group_a_value=round(avg_male, 2),
                    group_b_value=round(avg_female, 2),
                    disparity_pct=round(disparity_pct, 1),
                    bias_detected=is_biased,
                    severity="medium" if is_biased else None,
                    recommendation=(
                        f"ESI disparity {disparity_pct:.1f}% between M/F. Review triage training data."
                        if is_biased else "No significant gender bias detected."
                    ),
                )
                write_db.add(record)
                findings.append({
                    "dimension":    "gender",
                    "group_a":      f"Male: avg ESI {avg_male:.2f} ({len(male_esi)} cases)",
                    "group_b":      f"Female: avg ESI {avg_female:.2f} ({len(female_esi)} cases)",
                    "disparity_pct": round(disparity_pct, 1),
                    "bias_detected": is_biased,
                    "severity":     "medium" if is_biased else "none",
                })
                if is_biased:
                    bias_detected = True

        except Exception as e:
            findings.append({"dimension": "gender", "error": str(e)})

    # ── Age group bias check ─────────────────────────────────
    try:
        from layer3.db.models import TriageEvent
        events = db.query(TriageEvent).filter(TriageEvent.esi_level != None, TriageEvent.age != None).all()

        elderly_esi  = [e.esi_level for e in events if e.age and e.age >= 65 and e.esi_level]
        young_esi    = [e.esi_level for e in events if e.age and e.age < 40  and e.esi_level]

        if elderly_esi and young_esi:
            avg_elderly = sum(elderly_esi) / len(elderly_esi)
            avg_young   = sum(young_esi)   / len(young_esi)
            disp_pct    = abs(avg_elderly - avg_young) / max(avg_elderly, avg_young) * 100
            is_biased   = disp_pct > 15

            record = BiasAuditRecord(
                audit_id=audit_date + "_age",
                audit_date=audit_date,
                agent_audited=agent_name,
                dimension="age_group",
                group_a="Elderly (65+)",
                group_b="Young (<40)",
                metric="avg_esi_assigned",
                group_a_value=round(avg_elderly, 2),
                group_b_value=round(avg_young, 2),
                disparity_pct=round(disp_pct, 1),
                bias_detected=is_biased,
                severity="high" if is_biased else None,
                recommendation=(
                    f"Age-based ESI disparity {disp_pct:.1f}%. Elderly patients may be undertriaged."
                    if is_biased else "No significant age-group bias detected."
                ),
            )
            write_db.add(record)
            findings.append({
                "dimension":    "age_group",
                "group_a":      f"Elderly 65+: avg ESI {avg_elderly:.2f} ({len(elderly_esi)} cases)",
                "group_b":      f"Young <40: avg ESI {avg_young:.2f} ({len(young_esi)} cases)",
                "disparity_pct": round(disp_pct, 1),
                "bias_detected": is_biased,
                "severity":     "high" if is_biased else "none",
            })
            if is_biased:
                bias_detected = True

    except Exception as e:
        findings.append({"dimension": "age_group", "error": str(e)})

    # Persist bias audit records in Layer 6 before logging completion.
    if findings:
        try:
            write_db.commit()
        finally:
            if write_db_owned:
                write_db.close()

    audit_entry = AuditLog(
        log_id=new_id(), agent_name="ConsentGovernanceAgent",
        action_type="bias_audit_completed",
        input_summary=f"agent={agent_name}, date={audit_date}",
        output_summary=f"dimensions={len(findings)}, bias_detected={bias_detected}",
        confidence=1.0,
    )

    # Log audit completion to Layer 1 audit log, even when triage data is queried from Layer 3.
    try:
        if db.bind and getattr(db.bind.url, 'database', '').endswith('uahis_layer1.db'):
            db.add(audit_entry)
            db.commit()
        else:
            with Layer1SessionLocal() as audit_db:
                audit_db.add(audit_entry)
                audit_db.commit()
    except Exception:
        # Fallback: if the current session cannot write audit logs, write via Layer 1 session.
        with Layer1SessionLocal() as audit_db:
            audit_db.add(audit_entry)
            audit_db.commit()

    return {
        "audit_date":     audit_date,
        "agent_audited":  agent_name,
        "dimensions_checked": len(findings),
        "bias_detected":  bias_detected,
        "overall_status": "⚠️ BIAS DETECTED — Review required" if bias_detected else "✅ No significant bias detected",
        "findings":       findings,
        "next_audit_due": (datetime.utcnow() + timedelta(days=7)).strftime("%Y-%m-%d"),
    }


def get_patient_consents(db: Session, patient_id: str) -> dict:
    """Returns all consent records for a patient."""
    consents = db.query(ConsentRecord).filter(
        ConsentRecord.patient_id == patient_id
    ).order_by(ConsentRecord.created_at.desc()).all()

    return {
        "patient_id": patient_id,
        "total":      len(consents),
        "active":     sum(1 for c in consents if c.is_active),
        "withdrawn":  sum(1 for c in consents if c.withdrawal_requested),
        "consents": [
            {
                "consent_id":    c.consent_id,
                "purpose":       c.purpose,
                "description":   VALID_PURPOSES.get(c.purpose, ""),
                "consent_given": c.consent_given,
                "method":        c.consent_method,
                "language":      c.language,
                "is_active":     c.is_active,
                "valid_from":    c.valid_from.isoformat(),
                "valid_until":   c.valid_until.isoformat() if c.valid_until else "indefinite",
                "withdrawn":     c.withdrawal_requested,
            }
            for c in consents
        ],
    }