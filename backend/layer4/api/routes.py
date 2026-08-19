"""
UAHIS Layer 4 — API Routes (Workflow Orchestration)

POST /layer4/visit/start              → start visit DAG after L1 booking
POST /layer4/visit/sync-l2            → sync L2 results into DAG
GET  /layer4/visit/{visit_id}         → full visit dashboard
GET  /layer4/visit/{visit_id}/tasks   → task list with statuses
POST /layer4/task/{task_id}/update    → update a task status
POST /layer4/task/{task_id}/replan    → trigger auto-replan for blocked task
GET  /layer4/hospital/state           → latest hospital state snapshot
POST /layer4/hospital/state/refresh   → force new state snapshot
POST /layer4/action/validate          → validate a proposed agent action
POST /layer4/conflict/resolve         → resolve a conflict between two agents
GET  /layer4/conflicts                → list recent conflicts
"""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional
from sqlalchemy.orm import Session

from layer1.db.models import get_db
from layer4.db.models import create_layer4_tables, WorkflowTask, ConflictLog
from layer4.pipeline import start_visit, sync_after_l2, get_visit_dashboard
from layer4.agents.task_manager import (
    update_task_status, auto_replan_blocked_task, get_visit_progress
)
from layer4.agents.state_tracker import compute_hospital_state, get_latest_state
from layer4.agents.system_integration import validate_action, resolve_conflict

router = APIRouter(prefix="/layer4", tags=["Layer 4 — Workflow Orchestration"])


# ─────────────────────────────────────────────
# REQUEST MODELS
# ─────────────────────────────────────────────

class StartVisitRequest(BaseModel):
    appointment_id: str

class SyncL2Request(BaseModel):
    visit_id: str
    l2_output: dict               # the dict returned by run_layer2_pipeline()

class UpdateTaskRequest(BaseModel):
    status: str                   # in_progress | done | blocked | cancelled
    result_summary: Optional[str] = ""
    agent_output_ref: Optional[str] = ""
    blocked_reason: Optional[str] = ""

class ValidateActionRequest(BaseModel):
    proposing_agent: str
    action_type: str
    action_payload: dict
    patient_id: Optional[str] = None

class ResolveConflictRequest(BaseModel):
    agent_a: str
    action_a: str
    agent_b: str
    action_b: str
    conflict_type: str
    patient_id: Optional[str] = None
    visit_id: Optional[str] = None


# ─────────────────────────────────────────────
# ROUTES
# ─────────────────────────────────────────────

@router.on_event("startup")
def startup_l4():
    create_layer4_tables()


@router.post("/visit/start")
def start_visit_endpoint(req: StartVisitRequest, db: Session = Depends(get_db)):
    """Start a visit DAG immediately after Layer 1 booking confirmation."""
    result = start_visit(db, req.appointment_id)
    if not result.get("success"):
        raise HTTPException(404, result.get("error"))
    return result


@router.post("/visit/sync-l2")
def sync_l2_endpoint(req: SyncL2Request, db: Session = Depends(get_db)):
    """Sync Layer 2 pipeline results into the task DAG."""
    result = sync_after_l2(db, req.visit_id, req.l2_output)
    return result


@router.get("/visit/{visit_id}")
def visit_dashboard(visit_id: str, db: Session = Depends(get_db)):
    """Full visit dashboard: progress + hospital state + conflicts."""
    return get_visit_dashboard(db, visit_id)


@router.get("/visit/{visit_id}/tasks")
def visit_tasks(visit_id: str, db: Session = Depends(get_db)):
    """Task list with statuses for a visit."""
    return get_visit_progress(db, visit_id)


@router.post("/task/{task_id}/update")
def update_task(task_id: str, req: UpdateTaskRequest, db: Session = Depends(get_db)):
    """Update a task status (in_progress | done | blocked | cancelled)."""
    valid = ["pending", "in_progress", "done", "blocked", "cancelled"]
    if req.status not in valid:
        raise HTTPException(400, f"Status must be one of: {valid}")
    result = update_task_status(
        db, task_id, req.status,
        req.result_summary, req.agent_output_ref, req.blocked_reason
    )
    if not result.get("success"):
        raise HTTPException(404, result.get("error"))
    return result


@router.post("/task/{task_id}/replan")
def replan_task(task_id: str, db: Session = Depends(get_db)):
    """Auto-replan a blocked task using current hospital state."""
    state = get_latest_state(db)
    result = auto_replan_blocked_task(db, task_id, state)
    if not result.get("success"):
        raise HTTPException(400, result.get("error"))
    return result


@router.get("/hospital/state")
def hospital_state(db: Session = Depends(get_db)):
    """Get the latest hospital state snapshot."""
    return get_latest_state(db)


@router.post("/hospital/state/refresh")
def refresh_state(db: Session = Depends(get_db)):
    """Force a fresh hospital state computation."""
    return compute_hospital_state(db)


@router.post("/action/validate")
def validate_action_endpoint(req: ValidateActionRequest, db: Session = Depends(get_db)):
    """Validate a proposed agent action before execution."""
    return validate_action(
        db,
        proposing_agent=req.proposing_agent,
        action_type=req.action_type,
        action_payload=req.action_payload,
        patient_id=req.patient_id,
    )


@router.post("/conflict/resolve")
def resolve_conflict_endpoint(req: ResolveConflictRequest, db: Session = Depends(get_db)):
    """Resolve a conflict between two agents."""
    return resolve_conflict(
        db,
        agent_a=req.agent_a,       action_a=req.action_a,
        agent_b=req.agent_b,       action_b=req.action_b,
        conflict_type=req.conflict_type,
        patient_id=req.patient_id, visit_id=req.visit_id,
    )


@router.get("/conflicts")
def list_conflicts(limit: int = 20, db: Session = Depends(get_db)):
    """Recent conflict log entries."""
    conflicts = (
        db.query(ConflictLog)
        .order_by(ConflictLog.timestamp.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "conflict_id": c.conflict_id,
            "timestamp":   c.timestamp.isoformat(),
            "patient_id":  c.patient_id,
            "type":        c.conflict_type,
            "agent_a":     c.agent_a,
            "action_a":    c.action_a[:80],
            "agent_b":     c.agent_b,
            "action_b":    c.action_b[:80],
            "winner":      c.resolved_by,
            "resolution":  c.resolution[:120],
        }
        for c in conflicts
    ]