"""
UAHIS Layer 5 — API Routes (Operations Optimization)

POST /layer5/ops/post-triage         → assign bed after L3 triage
POST /layer5/ops/daily               → generate staff schedule for shift
GET  /layer5/ops/dashboard           → full ops dashboard

POST /layer5/beds/assign             → assign bed to patient
POST /layer5/beds/discharge          → discharge patient, free bed
GET  /layer5/beds/available          → list available beds
GET  /layer5/beds/summary            → occupancy by ward

POST /layer5/schedule/generate       → generate shift schedule
POST /layer5/schedule/approve        → HR approves schedule
GET  /layer5/schedule/{date}         → view schedule for date

POST /layer5/queue/check             → check if patient should be rerouted
POST /layer5/queue/confirm-reroute   → confirm/reject reroute
GET  /layer5/queue/state             → current queue state

POST /layer5/rl/train                → trigger RL training (all 3 agents)
"""

from fastapi import APIRouter, HTTPException, Depends, BackgroundTasks
from pydantic import BaseModel
from typing import Optional
from sqlalchemy.orm import Session
from datetime import datetime

from layer1.db.models import get_db
from layer5.db.models import (
    create_layer5_tables, seed_beds,
    BedRecord, BedAssignment, StaffSchedule, QueueDecision
)
from layer5.pipeline import post_triage_ops, daily_ops, get_ops_dashboard
from layer5.agents.bed_allocation import (
    assign_bed, discharge_patient, get_available_beds, get_bed_occupancy_summary
)
from layer5.agents.staff_scheduling import generate_schedule, approve_schedule
from layer5.agents.queue_optimization import (
    optimize_queue, confirm_reroute, get_current_queue_state
)

router = APIRouter(prefix="/layer5", tags=["Layer 5 — Operations Optimization"])


# ─────────────────────────────────────────────
# REQUEST MODELS
# ─────────────────────────────────────────────

class PostTriageRequest(BaseModel):
    patient_id:     str
    triage_id:      Optional[str] = None
    visit_id:       Optional[str] = None
    appointment_id: Optional[str] = None

class DailyOpsRequest(BaseModel):
    target_date: Optional[str] = None   # defaults to tomorrow
    shift_type:  str = "morning"        # morning | evening | night

class AssignBedRequest(BaseModel):
    patient_id:     str
    urgency_level:  str = "routine"
    esi_level:      int = 3
    appointment_id: Optional[str] = None
    visit_id:       Optional[str] = None
    triage_id:      Optional[str] = None
    acuity_score:   float = 5.0

class DischargeRequest(BaseModel):
    patient_id: str
    outcome:    str = "home"   # home | transferred | deceased

class ScheduleRequest(BaseModel):
    target_date: str            # "YYYY-MM-DD"
    shift_type:  str = "morning"

class ApproveScheduleRequest(BaseModel):
    shift_date:  str
    shift_type:  str
    approved_by: str = "HR"

class QueueCheckRequest(BaseModel):
    patient_id:        Optional[str] = None
    appointment_id:    Optional[str] = None
    current_wait_mins: float = 0.0
    force_check:       bool = False

class ConfirmRerouteRequest(BaseModel):
    decision_id:      str
    patient_accepted: bool
    appointment_id:   Optional[str] = None


# ─────────────────────────────────────────────
# STARTUP
# ─────────────────────────────────────────────

@router.on_event("startup")
def startup_l5():
    create_layer5_tables()
    seed_beds()


# ─────────────────────────────────────────────
# PIPELINE ROUTES
# ─────────────────────────────────────────────

@router.post("/ops/post-triage")
def post_triage_endpoint(req: PostTriageRequest, db: Session = Depends(get_db)):
    """
    Call this AFTER Layer 3 triage completes.
    Reads ESI from triage event → assigns bed → updates L4 task DAG.
    """
    result = post_triage_ops(
        db,
        patient_id=req.patient_id,
        triage_id=req.triage_id,
        visit_id=req.visit_id,
        appointment_id=req.appointment_id,
    )
    if not result["success"]:
        raise HTTPException(503, result.get("bed_result", {}).get("message", "Bed assignment failed"))
    return result


@router.post("/ops/daily")
def daily_ops_endpoint(req: DailyOpsRequest, db: Session = Depends(get_db)):
    """
    Run daily operations: generate staff schedule + analyze queues.
    Call once per shift.
    """
    return daily_ops(db, req.target_date, req.shift_type)


@router.get("/ops/dashboard")
def ops_dashboard(db: Session = Depends(get_db)):
    """Full operational dashboard: beds + staff + queues."""
    return get_ops_dashboard(db)


# ─────────────────────────────────────────────
# BED ROUTES
# ─────────────────────────────────────────────

@router.post("/beds/assign")
def assign_bed_endpoint(req: AssignBedRequest, db: Session = Depends(get_db)):
    """Assign a bed using RL policy + safety rules."""
    result = assign_bed(
        db,
        patient_id=req.patient_id,
        urgency_level=req.urgency_level,
        esi_level=req.esi_level,
        appointment_id=req.appointment_id,
        visit_id=req.visit_id,
        triage_id=req.triage_id,
        acuity_score=req.acuity_score,
    )
    if not result["success"]:
        raise HTTPException(503, result.get("message", "No beds available"))
    return result


@router.post("/beds/discharge")
def discharge_endpoint(req: DischargeRequest, db: Session = Depends(get_db)):
    """Discharge patient, free bed, trigger housekeeping."""
    result = discharge_patient(db, req.patient_id, req.outcome)
    if not result["success"]:
        raise HTTPException(404, result.get("error"))
    return result


@router.get("/beds/available")
def list_available_beds(ward: Optional[str] = None, db: Session = Depends(get_db)):
    """List available beds, optionally filtered by ward."""
    beds = get_available_beds(db, ward=ward)
    return {
        "count": len(beds),
        "ward_filter": ward,
        "beds": [
            {
                "bed_id":     b.bed_id,
                "bed_number": b.bed_number,
                "ward":       b.ward,
                "bed_type":   b.bed_type,
                "floor":      b.floor,
                "department": b.department,
            }
            for b in beds
        ],
    }


@router.get("/beds/summary")
def bed_summary(db: Session = Depends(get_db)):
    """Bed occupancy summary by ward."""
    return get_bed_occupancy_summary(db)


# ─────────────────────────────────────────────
# STAFF SCHEDULE ROUTES
# ─────────────────────────────────────────────

@router.post("/schedule/generate")
def generate_schedule_endpoint(req: ScheduleRequest, db: Session = Depends(get_db)):
    """Generate RL-optimized staff schedule. HR must approve before going live."""
    return generate_schedule(db, req.target_date, req.shift_type)


@router.post("/schedule/approve")
def approve_schedule_endpoint(req: ApproveScheduleRequest, db: Session = Depends(get_db)):
    """HR approves a generated schedule (HUMAN-IN-LOOP)."""
    result = approve_schedule(db, req.shift_date, req.shift_type, req.approved_by)
    if not result["success"]:
        raise HTTPException(404, result.get("error"))
    return result


@router.get("/schedule/{shift_date}")
def get_schedule(shift_date: str, shift_type: Optional[str] = None, db: Session = Depends(get_db)):
    """View schedule for a given date."""
    q = db.query(StaffSchedule).filter(StaffSchedule.shift_date == shift_date)
    if shift_type:
        q = q.filter(StaffSchedule.shift_type == shift_type)
    schedules = q.order_by(StaffSchedule.department, StaffSchedule.shift_start).all()
    return {
        "shift_date":  shift_date,
        "shift_type":  shift_type or "all",
        "count":       len(schedules),
        "schedules": [
            {
                "doctor":       s.doctor_name,
                "department":   s.department,
                "shift":        s.shift_type,
                "start":        s.shift_start,
                "end":          s.shift_end,
                "predicted_load": s.predicted_load,
                "coverage":     s.demand_coverage_pct,
                "approved":     s.human_approved,
                "status":       s.status,
            }
            for s in schedules
        ],
    }


# ─────────────────────────────────────────────
# QUEUE ROUTES
# ─────────────────────────────────────────────

@router.post("/queue/check")
def check_queue(req: QueueCheckRequest, db: Session = Depends(get_db)):
    """Check if patient should be rerouted to reduce wait time."""
    return optimize_queue(
        db,
        patient_id=req.patient_id,
        appointment_id=req.appointment_id,
        current_wait_mins=req.current_wait_mins,
        force_check=req.force_check,
    )


@router.post("/queue/confirm-reroute")
def confirm_reroute_endpoint(req: ConfirmRerouteRequest, db: Session = Depends(get_db)):
    """Patient/staff confirms or rejects reroute suggestion."""
    result = confirm_reroute(
        db,
        decision_id=req.decision_id,
        patient_accepted=req.patient_accepted,
        appointment_id=req.appointment_id,
    )
    if not result["success"]:
        raise HTTPException(404, result.get("error"))
    return result


@router.get("/queue/state")
def queue_state(db: Session = Depends(get_db)):
    """Current queue lengths + wait estimates per department."""
    return get_current_queue_state(db)


# ─────────────────────────────────────────────
# RL TRAINING ROUTE
# ─────────────────────────────────────────────

@router.post("/rl/train")
def train_rl(background_tasks: BackgroundTasks, timesteps: int = 30000):
    """
    Trigger RL training for all 3 agents (bed, staff, queue).
    Runs in background. Models saved to layer5/rl/models/
    """
    def _train():
        from layer5.rl.trainer import train_all
        train_all(timesteps=timesteps, verbose=0)

    background_tasks.add_task(_train)
    return {
        "status":    "training_started",
        "timesteps": timesteps,
        "message":   f"Training {timesteps:,} steps per agent in background. Takes ~2-3 min.",
        "models_dir": "layer5/rl/models/",
    }