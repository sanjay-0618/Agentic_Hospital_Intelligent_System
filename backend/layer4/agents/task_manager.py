"""
UAHIS Layer 4 — Agent 2: Task Manager Agent
════════════════════════════════════════════
What it does:
  • Builds a Directed Acyclic Graph (DAG) of tasks for each patient visit
  • Each node = one task (intake, triage, consultation, lab, billing, discharge)
  • Edges = dependencies (can't bill before consultation, can't discharge before lab results)
  • Detects BLOCKED tasks (lab pending, doctor unavailable)
  • Auto-REPLANS when a task is blocked (finds next available resource)
  • Tracks visit progress end-to-end

DAG per patient visit:
  intake → triage → consultation → [lab_order, imaging] → documentation
         → coding → pharmacy → billing → discharge → follow_up

Uses Groq only for replan reasoning.
Everything else is pure Python task graph logic.
"""

import os
import json
import re
from datetime import datetime, timedelta
from typing import Optional
from dotenv import load_dotenv
from groq import Groq
from sqlalchemy.orm import Session

from layer1.db.models import new_id, AuditLog, Appointment, Doctor
from layer4.db.models import WorkflowTask

load_dotenv()
client = Groq(api_key=os.getenv("GROQ_API_KEY"))
GROQ_MODEL = "llama-3.3-70b-versatile"


# ─────────────────────────────────────────────
# TASK TEMPLATES
# Standard tasks for each visit type
# ─────────────────────────────────────────────

TASK_TEMPLATES = {
    "routine": [
        {"type": "intake",         "name": "Patient intake & registration",    "priority": 2, "depends_on": [],             "estimated_mins": 5},
        {"type": "triage",         "name": "Initial triage & ESI scoring",     "priority": 2, "depends_on": ["intake"],      "estimated_mins": 5},
        {"type": "consultation",   "name": "Doctor consultation",              "priority": 2, "depends_on": ["triage"],      "estimated_mins": 15},
        {"type": "documentation",  "name": "SOAP note generation (L2)",        "priority": 3, "depends_on": ["consultation"], "estimated_mins": 5},
        {"type": "lab_order",      "name": "Lab tests (if ordered)",           "priority": 3, "depends_on": ["consultation"], "estimated_mins": 30},
        {"type": "coding",         "name": "ICD-11 medical coding (L2)",       "priority": 3, "depends_on": ["documentation"], "estimated_mins": 3},
        {"type": "pharmacy",       "name": "Prescription & pharmacy",          "priority": 3, "depends_on": ["consultation"], "estimated_mins": 10},
        {"type": "billing",        "name": "Bill generation & payment",        "priority": 4, "depends_on": ["coding", "pharmacy"], "estimated_mins": 5},
        {"type": "discharge",      "name": "Patient discharge",                "priority": 3, "depends_on": ["billing"],     "estimated_mins": 5},
        {"type": "follow_up",      "name": "Schedule follow-up if needed",     "priority": 4, "depends_on": ["discharge"],   "estimated_mins": 3},
    ],
    "urgent": [
        {"type": "intake",         "name": "Emergency intake",                 "priority": 1, "depends_on": [],              "estimated_mins": 2},
        {"type": "triage",         "name": "Emergency triage (L3)",            "priority": 1, "depends_on": ["intake"],       "estimated_mins": 2},
        {"type": "consultation",   "name": "Urgent doctor consultation",       "priority": 1, "depends_on": ["triage"],       "estimated_mins": 20},
        {"type": "imaging",        "name": "Urgent imaging (X-ray/CT)",        "priority": 1, "depends_on": ["consultation"], "estimated_mins": 30},
        {"type": "lab_order",      "name": "Urgent labs (CBC, metabolic)",     "priority": 1, "depends_on": ["consultation"], "estimated_mins": 45},
        {"type": "documentation",  "name": "SOAP note (L2)",                  "priority": 2, "depends_on": ["consultation"], "estimated_mins": 5},
        {"type": "coding",         "name": "ICD-11 coding (L2)",              "priority": 2, "depends_on": ["documentation"], "estimated_mins": 3},
        {"type": "pharmacy",       "name": "Pharmacy & medications",           "priority": 2, "depends_on": ["consultation"], "estimated_mins": 10},
        {"type": "billing",        "name": "Billing",                         "priority": 3, "depends_on": ["coding", "pharmacy"], "estimated_mins": 5},
        {"type": "discharge",      "name": "Discharge or admit decision",      "priority": 2, "depends_on": ["lab_order", "imaging", "billing"], "estimated_mins": 10},
    ],
    "emergency": [
        {"type": "intake",         "name": "Emergency registration",           "priority": 1, "depends_on": [],              "estimated_mins": 1},
        {"type": "triage",         "name": "ESI 1-2 triage (L3 RL)",          "priority": 1, "depends_on": ["intake"],       "estimated_mins": 1},
        {"type": "resuscitation",  "name": "Resuscitation / stabilisation",    "priority": 1, "depends_on": ["triage"],       "estimated_mins": 30},
        {"type": "consultation",   "name": "Emergency physician consult",      "priority": 1, "depends_on": ["triage"],       "estimated_mins": 15},
        {"type": "lab_order",      "name": "Stat labs (troponin, lactate)",    "priority": 1, "depends_on": ["triage"],       "estimated_mins": 20},
        {"type": "imaging",        "name": "Emergency imaging",                "priority": 1, "depends_on": ["triage"],       "estimated_mins": 20},
        {"type": "bed_allocation", "name": "ICU/HDU bed allocation (L5)",     "priority": 1, "depends_on": ["triage"],       "estimated_mins": 5},
        {"type": "documentation",  "name": "Emergency SOAP note (L2)",        "priority": 2, "depends_on": ["consultation"], "estimated_mins": 5},
        {"type": "coding",         "name": "ICD-11 coding (L2)",              "priority": 2, "depends_on": ["documentation"], "estimated_mins": 3},
        {"type": "billing",        "name": "Billing (post-stabilisation)",    "priority": 3, "depends_on": ["coding"],        "estimated_mins": 5},
    ],
}


# ─────────────────────────────────────────────
# BUILD VISIT DAG
# ─────────────────────────────────────────────

def build_visit_dag(
    db: Session,
    appointment_id: str,
    patient_id: str,
    urgency: str = "routine",
) -> dict:
    """
    Creates all WorkflowTask rows for a patient visit.
    Returns {visit_id, tasks: [...], total_tasks, estimated_total_mins}
    """
    visit_id  = new_id()
    templates = TASK_TEMPLATES.get(urgency, TASK_TEMPLATES["routine"])
    now       = datetime.utcnow()

    # Map type → task_id for dependency resolution
    type_to_id = {}
    task_rows  = []

    for tmpl in templates:
        task_id = new_id()
        type_to_id[tmpl["type"]] = task_id

        # Resolve depends_on type names → actual task_ids
        dep_ids = [
            type_to_id[dep_type]
            for dep_type in tmpl["depends_on"]
            if dep_type in type_to_id
        ]

        # Set due_by: each task has an SLA based on urgency
        sla_multiplier = {"emergency": 1, "urgent": 2, "routine": 3}.get(urgency, 3)
        due_by = now + timedelta(minutes=tmpl["estimated_mins"] * sla_multiplier)

        task = WorkflowTask(
            task_id=task_id,
            visit_id=visit_id,
            appointment_id=appointment_id,
            patient_id=patient_id,
            task_type=tmpl["type"],
            task_name=tmpl["name"],
            depends_on=",".join(dep_ids) if dep_ids else "",
            priority=tmpl["priority"],
            estimated_mins=tmpl["estimated_mins"],
            due_by=due_by,
            status="pending",
            assigned_to="orchestrator",
        )
        db.add(task)
        task_rows.append({
            "task_id":       task_id,
            "type":          tmpl["type"],
            "name":          tmpl["name"],
            "priority":      tmpl["priority"],
            "depends_on":    dep_ids,
            "status":        "pending",
            "estimated_mins": tmpl["estimated_mins"],
        })

    db.add(AuditLog(
        log_id=new_id(),
        agent_name="TaskManagerAgent",
        patient_id=patient_id,
        action_type="visit_dag_created",
        input_summary=f"appt={appointment_id}, urgency={urgency}",
        output_summary=f"visit_id={visit_id}, tasks={len(task_rows)}, total_mins={sum(t['estimated_mins'] for t in task_rows)}",
        confidence=1.0,
    ))
    db.commit()

    return {
        "visit_id":           visit_id,
        "appointment_id":     appointment_id,
        "urgency":            urgency,
        "tasks":              task_rows,
        "total_tasks":        len(task_rows),
        "estimated_total_mins": sum(t["estimated_mins"] for t in task_rows),
    }


# ─────────────────────────────────────────────
# UPDATE TASK STATUS
# ─────────────────────────────────────────────

def update_task_status(
    db: Session,
    task_id: str,
    status: str,
    result_summary: str = "",
    agent_output_ref: str = "",
    blocked_reason: str = "",
) -> dict:
    """
    Updates a task status.
    status options: in_progress | done | blocked | cancelled
    When a task is completed, checks if dependent tasks can now start.
    """
    task = db.query(WorkflowTask).filter(WorkflowTask.task_id == task_id).first()
    if not task:
        return {"success": False, "error": f"Task {task_id} not found"}

    old_status = task.status
    task.status = status
    task.result_summary  = result_summary
    task.agent_output_ref = agent_output_ref

    if status == "in_progress" and not task.started_at:
        task.started_at = datetime.utcnow()
    if status == "done":
        task.completed_at = datetime.utcnow()
    if status == "blocked":
        task.blocked_reason = blocked_reason

    db.add(AuditLog(
        log_id=new_id(),
        agent_name="TaskManagerAgent",
        patient_id=task.patient_id,
        action_type="task_status_updated",
        input_summary=f"task_id={task_id}, type={task.task_type}",
        output_summary=f"{old_status} → {status}" + (f" | {blocked_reason}" if blocked_reason else ""),
    ))
    db.commit()

    # After completing a task, check if any blocked/pending dependents can now start
    newly_unblocked = []
    if status == "done":
        newly_unblocked = _check_and_unblock_dependents(db, task.visit_id, task_id)

    return {
        "success":         True,
        "task_id":         task_id,
        "old_status":      old_status,
        "new_status":      status,
        "newly_unblocked": newly_unblocked,
    }


def _check_and_unblock_dependents(db: Session, visit_id: str, completed_task_id: str) -> list:
    """
    After a task completes, find tasks that depended on it.
    If ALL their dependencies are now done, mark them as in_progress.
    """
    all_visit_tasks = (
        db.query(WorkflowTask)
        .filter(WorkflowTask.visit_id == visit_id)
        .all()
    )
    done_ids = {t.task_id for t in all_visit_tasks if t.status == "done"}
    unblocked = []

    for t in all_visit_tasks:
        if t.status not in ("pending", "blocked"):
            continue
        if not t.depends_on:
            continue
        dep_ids = [d.strip() for d in t.depends_on.split(",") if d.strip()]
        if dep_ids and all(dep in done_ids for dep in dep_ids):
            t.status = "in_progress"
            t.started_at = datetime.utcnow()
            unblocked.append({"task_id": t.task_id, "task_name": t.task_name})

    db.commit()
    return unblocked


# ─────────────────────────────────────────────
# AUTO-REPLAN (Groq-powered)
# ─────────────────────────────────────────────

def auto_replan_blocked_task(
    db: Session,
    task_id: str,
    hospital_state: dict,
) -> dict:
    """
    When a task is blocked, ask Groq to suggest a replan.
    E.g. "doctor unavailable" → route to next available doctor
         "lab backed up" → suggest alternative lab or delay
    """
    task = db.query(WorkflowTask).filter(WorkflowTask.task_id == task_id).first()
    if not task or task.status != "blocked":
        return {"success": False, "error": "Task not blocked or not found"}

    system = """You are the workflow orchestrator AI for an Indian hospital.
A task in a patient visit is BLOCKED. Suggest the best replan action.

Return ONLY valid JSON:
{
  "replan_action": "one of: reassign_doctor | delay_task | route_to_alternate | escalate_to_human | split_task",
  "reason": "why this replan is best",
  "specific_instruction": "exact instruction for the next agent",
  "estimated_delay_mins": 0,
  "priority_change": null or new priority 1-4
}"""

    user = f"""Blocked task:
  Type: {task.task_type}
  Name: {task.task_name}
  Blocked reason: {task.blocked_reason}
  Priority: {task.priority}
  Replan attempts so far: {task.replan_count}

Hospital state:
  Available beds: {hospital_state.get('available_beds')}
  Doctors available: {hospital_state.get('doctors_available_count')}
  OPD queue: {hospital_state.get('opd_queue_len')}
  Emergency queue: {hospital_state.get('emergency_queue')}
  Capacity alert: {hospital_state.get('capacity_alert')}

Suggest replan."""

    raw = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=0.2,
        max_tokens=400,
    ).choices[0].message.content.strip()

    raw = re.sub(r"^```json\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)

    try:
        replan = json.loads(raw)
    except json.JSONDecodeError:
        replan = {
            "replan_action": "escalate_to_human",
            "reason": "Could not auto-replan — escalating",
            "specific_instruction": "Manual intervention required",
            "estimated_delay_mins": 15,
        }

    # Apply replan
    task.status = "pending"
    task.replan_count += 1
    task.blocked_reason = f"REPLANNED: {replan.get('specific_instruction', '')}"

    db.add(AuditLog(
        log_id=new_id(),
        agent_name="TaskManagerAgent",
        patient_id=task.patient_id,
        action_type="task_replanned",
        input_summary=f"task_id={task_id}, attempt={task.replan_count}",
        output_summary=f"action={replan.get('replan_action')} | {replan.get('reason', '')[:100]}",
        confidence=0.75,
    ))
    db.commit()

    return {
        "success": True,
        "task_id": task_id,
        "replan": replan,
        "new_status": "pending",
        "replan_count": task.replan_count,
    }


# ─────────────────────────────────────────────
# GET VISIT PROGRESS
# ─────────────────────────────────────────────

def get_visit_progress(db: Session, visit_id: str) -> dict:
    """Returns full DAG status for a patient visit."""
    tasks = (
        db.query(WorkflowTask)
        .filter(WorkflowTask.visit_id == visit_id)
        .order_by(WorkflowTask.priority, WorkflowTask.created_at)
        .all()
    )
    if not tasks:
        return {"error": f"No tasks found for visit {visit_id}"}

    total     = len(tasks)
    done      = sum(1 for t in tasks if t.status == "done")
    blocked   = sum(1 for t in tasks if t.status == "blocked")
    in_prog   = sum(1 for t in tasks if t.status == "in_progress")
    pending   = sum(1 for t in tasks if t.status == "pending")
    pct_done  = round((done / total) * 100) if total else 0

    # Progress bar
    filled = int(pct_done / 5)
    bar = "█" * filled + "░" * (20 - filled)

    return {
        "visit_id":      visit_id,
        "appointment_id": tasks[0].appointment_id,
        "patient_id":    tasks[0].patient_id,
        "progress_pct":  pct_done,
        "progress_bar":  f"[{bar}] {pct_done}%",
        "summary": {
            "total": total, "done": done,
            "in_progress": in_prog, "pending": pending, "blocked": blocked,
        },
        "tasks": [
            {
                "task_id":     t.task_id,
                "type":        t.task_type,
                "name":        t.task_name,
                "status":      t.status,
                "priority":    t.priority,
                "started_at":  t.started_at.isoformat() if t.started_at else None,
                "completed_at": t.completed_at.isoformat() if t.completed_at else None,
                "blocked_reason": t.blocked_reason,
                "result":      t.result_summary,
            }
            for t in tasks
        ],
    }