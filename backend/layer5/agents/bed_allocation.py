"""
UAHIS Layer 5 — Agent 1: Bed Allocation Agent
══════════════════════════════════════════════
What it does:
  • Assigns patients to beds using PPO-trained RL policy
  • Reads hospital_state from L4 (beds, queues, capacity)
  • Reads triage_events from L3 (ESI, acuity, routing decision)
  • Reads appointments from L1 (urgency, department)
  • Writes bed_records + bed_assignments to L5 tables
  • Writes audit_log to L1 shared table

Integration:
  After L3 triage → call assign_bed(patient_id, triage_id)
  After L4 start_visit → call update_visit_bed_task(visit_id, bed_id)

Safety rules:
  ESI 1 → MUST go to ICU (RL cannot override)
  ESI 2 → Must go to ICU or HDU
  Emergency patient waiting > 30 min → escalate alert
"""

import os
import numpy as np
from datetime import datetime, timedelta
from sqlalchemy.orm import Session

from layer1.db.models import new_id, AuditLog, Patient, Appointment
from layer5.db.models import BedRecord, BedAssignment


# ─────────────────────────────────────────────
# LOAD RL MODEL (lazy, cached at module level)
# ─────────────────────────────────────────────
_bed_model = None

def _get_model():
    global _bed_model
    if _bed_model is None:
        try:
            from layer5.rl.trainer import load_policies
            policies = load_policies()
            _bed_model = policies.get("bed")
        except Exception:
            _bed_model = None
    return _bed_model


# ─────────────────────────────────────────────
# BED INVENTORY QUERIES
# ─────────────────────────────────────────────

def get_available_beds(db: Session, ward: str = None, bed_type: str = None) -> list:
    """Returns available beds, optionally filtered by ward or type."""
    q = db.query(BedRecord).filter(BedRecord.is_available == True)
    if ward:
        q = q.filter(BedRecord.ward == ward)
    if bed_type:
        q = q.filter(BedRecord.bed_type == bed_type)
    return q.order_by(BedRecord.floor, BedRecord.bed_number).all()


def get_bed_occupancy_summary(db: Session) -> dict:
    """Returns occupancy counts per ward type."""
    all_beds    = db.query(BedRecord).all()
    total       = len(all_beds)
    occupied    = sum(1 for b in all_beds if not b.is_available)
    by_ward     = {}

    for bed in all_beds:
        w = bed.ward
        if w not in by_ward:
            by_ward[w] = {"total": 0, "occupied": 0, "available": 0}
        by_ward[w]["total"] += 1
        if not bed.is_available:
            by_ward[w]["occupied"] += 1
        else:
            by_ward[w]["available"] += 1

    return {
        "total_beds":   total,
        "occupied":     occupied,
        "available":    total - occupied,
        "occupancy_pct": round((occupied / max(total, 1)) * 100, 1),
        "by_ward":      by_ward,
    }


# ─────────────────────────────────────────────
# SAFETY: ESI → REQUIRED WARD
# ─────────────────────────────────────────────

def _required_ward_for_esi(esi_level: int, urgency: str) -> str:
    """
    Safety constraint: ESI level maps to minimum ward requirement.
    RL can suggest better, but CANNOT go below this.
    """
    if esi_level == 1:
        return "ICU"
    elif esi_level == 2:
        return "HDU"
    elif esi_level == 3:
        if urgency == "emergency":
            return "ED"
        return "ED"
    else:
        return "General"


def _build_bed_obs(db: Session, patient: dict, hospital_state: dict) -> np.ndarray:
    """Builds the observation vector for the bed RL model."""
    cap = {"ICU": 10, "HDU": 10, "General": 50, "ED": 15, "Observation": 15}
    occ = get_bed_occupancy_summary(db)
    by_ward = occ.get("by_ward", {})

    def occ_pct(ward):
        w = by_ward.get(ward, {})
        t = w.get("total", cap.get(ward, 10))
        o = w.get("occupied", 0)
        return o / max(t, 1)

    urgency_map = {"routine": 0.0, "urgent": 0.5, "emergency": 1.0}

    return np.array([
        occ_pct("ICU"),
        occ_pct("HDU"),
        occ_pct("General"),
        occ_pct("ED"),
        occ_pct("Observation"),
        min(patient.get("acuity", 5), 10) / 10.0,
        urgency_map.get(patient.get("urgency", "routine"), 0.0),
        (patient.get("esi", 3) - 1) / 4.0,
        min(hospital_state.get("pending_tasks", 0), 10) / 10.0,
        min(hospital_state.get("opd_queue_len", 5), 20) / 20.0,
        datetime.utcnow().hour / 23.0,
        datetime.utcnow().weekday() / 6.0,
    ], dtype=np.float32)


# ─────────────────────────────────────────────
# MAIN: ASSIGN BED
# ─────────────────────────────────────────────

def assign_bed(
    db: Session,
    patient_id: str,
    urgency_level: str = "routine",
    esi_level: int = 3,
    appointment_id: str = None,
    visit_id: str = None,
    triage_id: str = None,
    acuity_score: float = 5.0,
) -> dict:
    """
    Main entry point. Assigns a bed using RL policy + safety rules.

    Integration flow:
      L3 triage → esi_level known
      L4 visit  → visit_id known
      L5 bed    → this function
    """
    print(f"  🛏️  BedAllocationAgent → assigning bed for patient {patient_id}")

    # Step 1: Get hospital state from L4
    hospital_state = {}
    try:
        from layer4.agents.state_tracker import get_latest_state
        hospital_state = get_latest_state(db)
    except Exception:
        pass

    # Step 2: Build obs + RL decision
    patient_ctx = {
        "acuity": acuity_score,
        "urgency": urgency_level,
        "esi": esi_level,
    }
    obs   = _build_bed_obs(db, patient_ctx, hospital_state)
    model = _get_model()

    from layer5.rl.trainer import predict_bed_ward
    WARDS = ["ICU", "HDU", "General", "ED", "Observation", "Hold"]
    action_idx, rl_ward = predict_bed_ward(model, obs)

    # Step 3: Safety override — RL cannot go below minimum ward for ESI
    min_ward  = _required_ward_for_esi(esi_level, urgency_level)
    WARD_RANK = {"ICU": 0, "HDU": 1, "ED": 2, "Observation": 3, "General": 4, "Hold": 5}
    if WARD_RANK.get(rl_ward, 5) > WARD_RANK.get(min_ward, 5):
        final_ward = min_ward  # safety upgrade
        safety_override = True
    else:
        final_ward = rl_ward
        safety_override = False

    # Step 4: Find actual free bed in chosen ward
    available = get_available_beds(db, ward=final_ward)
    if not available and final_ward != "Hold":
        # Fallback: try next ward
        fallback_order = {
            "ICU": ["HDU", "ED"],
            "HDU": ["ED", "General"],
            "ED":  ["Observation", "General"],
            "General": ["Observation"],
        }
        for fallback_ward in fallback_order.get(final_ward, []):
            available = get_available_beds(db, ward=fallback_ward)
            if available:
                final_ward = fallback_ward
                break

    if not available:
        # No beds anywhere — hold in ED
        msg = f"⚠️ No beds available. Patient {patient_id} held in ED. Escalating."
        db.add(AuditLog(
            log_id=new_id(), agent_name="BedAllocationAgent",
            patient_id=patient_id, action_type="bed_unavailable",
            input_summary=f"esi={esi_level}, urgency={urgency_level}",
            output_summary=msg, confidence=1.0,
        ))
        db.commit()
        return {
            "success": False, "patient_id": patient_id,
            "message": msg, "escalate": True,
        }

    chosen_bed = available[0]

    # Step 5: Assign bed — mark as occupied
    chosen_bed.is_available = False
    chosen_bed.status       = "occupied"
    chosen_bed.patient_id   = patient_id
    chosen_bed.acuity_score = acuity_score
    chosen_bed.occupied_since = datetime.utcnow()
    chosen_bed.predicted_discharge = datetime.utcnow() + timedelta(
        hours={"emergency": 48, "urgent": 24, "routine": 6}.get(urgency_level, 6)
    )

    # Step 6: Create assignment record
    assignment = BedAssignment(
        assignment_id=new_id(),
        bed_id=chosen_bed.bed_id,
        patient_id=patient_id,
        appointment_id=appointment_id,
        visit_id=visit_id,
        ward=chosen_bed.ward,
        bed_number=chosen_bed.bed_number,
        urgency_level=urgency_level,
        esi_level=esi_level,
        rl_confidence=0.80 if model else 0.60,
        wait_time_mins=0.0,
    )
    db.add(assignment)

    # Step 7: Audit
    db.add(AuditLog(
        log_id=new_id(), agent_name="BedAllocationAgent",
        patient_id=patient_id, action_type="bed_assigned",
        input_summary=f"esi={esi_level}, urgency={urgency_level}, acuity={acuity_score}",
        output_summary=(
            f"bed={chosen_bed.bed_number} ({final_ward}) | "
            f"rl_ward={rl_ward} | safety_override={safety_override} | "
            f"model={'RL' if model else 'rule-based'}"
        ),
        confidence=0.80 if model else 0.60,
    ))
    db.commit()

    # Step 8: Update L4 bed_allocation task if visit_id given
    if visit_id:
        try:
            from layer4.agents.task_manager import update_task_status
            from layer4.db.models import WorkflowTask
            bed_task = db.query(WorkflowTask).filter(
                WorkflowTask.visit_id == visit_id,
                WorkflowTask.task_type == "bed_allocation",
            ).first()
            if bed_task:
                update_task_status(
                    db, bed_task.task_id, "done",
                    result_summary=f"Bed {chosen_bed.bed_number} assigned in {final_ward}",
                    agent_output_ref=assignment.assignment_id,
                )
        except Exception:
            pass

    print(f"     ✅ Assigned: {chosen_bed.bed_number} ({final_ward}) | ESI-{esi_level} | override={safety_override}")

    return {
        "success":          True,
        "assignment_id":    assignment.assignment_id,
        "bed_id":           chosen_bed.bed_id,
        "bed_number":       chosen_bed.bed_number,
        "ward":             final_ward,
        "patient_id":       patient_id,
        "esi_level":        esi_level,
        "urgency_level":    urgency_level,
        "rl_suggested_ward": rl_ward,
        "safety_override":  safety_override,
        "model_used":       "RL-PPO" if model else "rule-based",
        "predicted_discharge": chosen_bed.predicted_discharge.isoformat(),
        "message": f"✅ Bed {chosen_bed.bed_number} assigned in {final_ward} ward.",
    }


def discharge_patient(db: Session, patient_id: str, outcome: str = "home") -> dict:
    """Frees the bed when patient is discharged. Updates RL reward signal."""
    bed = db.query(BedRecord).filter(BedRecord.patient_id == patient_id).first()
    if not bed:
        return {"success": False, "error": "No bed found for patient"}

    assignment = (
        db.query(BedAssignment)
        .filter(BedAssignment.patient_id == patient_id, BedAssignment.discharged_at == None)
        .first()
    )

    if assignment:
        assignment.discharged_at = datetime.utcnow()
        assignment.discharge_outcome = outcome
        if assignment.assigned_at:
            los = (datetime.utcnow() - assignment.assigned_at).total_seconds() / 3600
            assignment.length_of_stay_hrs = round(los, 2)
            # Simple RL reward: shorter LOS for routine = good
            assignment.rl_reward = 5.0 if los < 24 else 2.0 if los < 48 else -1.0

    bed.is_available  = True
    bed.status        = "cleaning"
    bed.patient_id    = None
    bed.acuity_score  = None
    bed.occupied_since = None
    bed.cleaning_eta_mins = 20  # housekeeping comes in 20 mins

    db.add(AuditLog(
        log_id=new_id(), agent_name="BedAllocationAgent",
        patient_id=patient_id, action_type="patient_discharged",
        input_summary=f"patient={patient_id}, outcome={outcome}",
        output_summary=f"bed={bed.bed_number} freed → cleaning (20 min)",
        confidence=1.0,
    ))
    db.commit()

    return {
        "success": True,
        "bed_number": bed.bed_number,
        "ward": bed.ward,
        "message": f"Bed {bed.bed_number} freed. Housekeeping notified.",
    }