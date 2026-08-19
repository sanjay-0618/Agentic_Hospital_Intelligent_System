"""
UAHIS Layer 4 — Agent 3: System Integration Agent
══════════════════════════════════════════════════
What it does:
  • Acts as the SINGLE WRITE GATEWAY for all cross-layer actions
  • All agents propose actions → Integration Agent validates → executes
  • Detects conflicts when 2 agents want contradictory things
  • Applies priority matrix to resolve conflicts
  • Keeps all layers in sync (L1 appointments, L2 notes, L4 tasks)

Priority matrix (higher number = lower priority, loses conflict):
  1 = Clinical safety    (always wins)
  2 = Patient care       (beats operational)
  3 = Operational        (beats admin)
  4 = Administrative     (lowest)

Example conflict:
  L3 Triage wants to route patient to ICU (priority 1)
  L5 Bed agent says no ICU beds available (priority 3)
  → Resolution: L3 wins → ICU patient held in ED → alert sent → escalate

No LLM for simple conflicts. Groq only for novel conflict types.
"""

import os
import json
import re
from datetime import datetime
from dotenv import load_dotenv
from groq import Groq
from sqlalchemy.orm import Session

from layer1.db.models import new_id, AuditLog, Appointment
from layer2.db.models import ClinicalNote
from layer4.db.models import ConflictLog, WorkflowTask

load_dotenv()
client = Groq(api_key=os.getenv("GROQ_API_KEY"))
GROQ_MODEL = "llama-3.3-70b-versatile"


# ─────────────────────────────────────────────
# PRIORITY MATRIX
# ─────────────────────────────────────────────

AGENT_PRIORITIES = {
    # Clinical safety agents — always win
    "TriageAgent":            1,
    "SeverityPredictionAgent": 1,
    "EmergencyAgent":         1,

    # Patient care agents
    "DocumentationAgent":     2,
    "ConversationListenerAgent": 2,
    "IntakeAgent":            2,

    # Operational agents
    "BedAllocationAgent":     3,
    "QueueOptimizationAgent": 3,
    "StaffSchedulingAgent":   3,
    "TaskManagerAgent":       3,

    # Admin / support agents
    "MedicalCodingAgent":     4,
    "SchedulingAgent":        4,
    "InsuranceAgent":         4,
    "StateTrackerAgent":      4,
}


# ─────────────────────────────────────────────
# CROSS-LAYER ACTION VALIDATOR
# Any agent wanting to write to the system
# calls validate_action() first
# ─────────────────────────────────────────────

def validate_action(
    db: Session,
    proposing_agent: str,
    action_type: str,
    action_payload: dict,
    patient_id: str = None,
) -> dict:
    """
    Validates a proposed action before execution.
    Returns {approved, reason, modified_payload}
    """

    # ── Safety rules (hardcoded, no LLM) ────────────────────────
    rules = [
        {
            "condition": action_type == "sign_clinical_note" and not action_payload.get("doctor_signed"),
            "block": True,
            "reason": "Clinical notes must be signed by a doctor. Agent cannot auto-sign.",
        },
        {
            "condition": action_type == "code_medical_note" and not action_payload.get("note_signed"),
            "block": True,
            "reason": "ICD-11 coding requires a doctor-signed note.",
        },
        {
            "condition": action_type == "discharge_patient" and action_payload.get("urgency") == "emergency",
            "block": True,
            "reason": "Emergency patients cannot be discharged by agent alone. Intensivist confirmation required.",
        },
        {
            "condition": action_type == "cancel_appointment" and action_payload.get("urgency") == "emergency",
            "block": True,
            "reason": "Emergency appointments cannot be cancelled by agent.",
        },
        {
            "condition": action_type == "downgrade_triage" and proposing_agent != "TriageAgent",
            "block": True,
            "reason": "Only TriageAgent can change triage level. Triage can never be downgraded by other agents.",
        },
    ]

    for rule in rules:
        if rule["condition"]:
            db.add(AuditLog(
                log_id=new_id(),
                agent_name="SystemIntegrationAgent",
                patient_id=patient_id,
                action_type="action_blocked",
                input_summary=f"agent={proposing_agent}, action={action_type}",
                output_summary=f"BLOCKED: {rule['reason']}",
                confidence=1.0,
            ))
            db.commit()
            return {"approved": False, "reason": rule["reason"]}

    # ── Log approved action ──────────────────────────────────────
    db.add(AuditLog(
        log_id=new_id(),
        agent_name="SystemIntegrationAgent",
        patient_id=patient_id,
        action_type="action_approved",
        input_summary=f"agent={proposing_agent}, action={action_type}",
        output_summary=f"Approved. Payload keys: {list(action_payload.keys())}",
        confidence=1.0,
    ))
    db.commit()

    return {
        "approved": True,
        "reason": "Action passed all validation rules",
        "modified_payload": action_payload,
    }


# ─────────────────────────────────────────────
# CONFLICT DETECTOR + RESOLVER
# ─────────────────────────────────────────────

def resolve_conflict(
    db: Session,
    agent_a: str,
    action_a: str,
    agent_b: str,
    action_b: str,
    conflict_type: str,
    patient_id: str = None,
    visit_id: str = None,
) -> dict:
    """
    When two agents propose contradictory actions, resolve using priority matrix.
    Falls back to Groq for novel conflict types.
    """

    priority_a = AGENT_PRIORITIES.get(agent_a, 3)
    priority_b = AGENT_PRIORITIES.get(agent_b, 3)

    if priority_a != priority_b:
        # Clear winner by priority
        winner      = agent_a if priority_a < priority_b else agent_b
        winning_act = action_a if priority_a < priority_b else action_b
        method      = "priority_matrix"
        resolution  = f"{winner} wins (priority {min(priority_a, priority_b)} > {max(priority_a, priority_b)}). Execute: {winning_act}"

    else:
        # Same priority — ask Groq
        system = """You are the conflict resolution module for a hospital AI system.
Two agents of equal priority propose conflicting actions. Choose the safer option.

Return ONLY valid JSON:
{
  "winning_agent": "agent name",
  "winning_action": "the action to execute",
  "resolution_reason": "why this is safer for the patient",
  "escalate_to_human": false
}"""

        user = f"""Conflict type: {conflict_type}
Patient: {patient_id}

Agent A: {agent_a}
Action A: {action_a}

Agent B: {agent_b}
Action B: {action_b}

Which action is safer for the patient?"""

        raw = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            temperature=0.1,
            max_tokens=300,
        ).choices[0].message.content.strip()

        raw = re.sub(r"^```json\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)

        try:
            groq_result = json.loads(raw)
            winner      = groq_result.get("winning_agent", agent_a)
            winning_act = groq_result.get("winning_action", action_a)
            resolution  = groq_result.get("resolution_reason", "Groq resolution")
            method      = "groq_reasoning"
        except json.JSONDecodeError:
            # Ultimate fallback: escalate to human
            winner      = "human"
            winning_act = "manual_review_required"
            resolution  = "Could not auto-resolve conflict — human review required"
            method      = "escalated_to_human"

    # Log the conflict
    conflict = ConflictLog(
        conflict_id=new_id(),
        patient_id=patient_id,
        visit_id=visit_id,
        agent_a=agent_a,
        action_a=action_a,
        agent_b=agent_b,
        action_b=action_b,
        conflict_type=conflict_type,
        resolution=resolution,
        resolved_by=method,
        human_override=(winner == "human"),
    )
    db.add(conflict)

    db.add(AuditLog(
        log_id=new_id(),
        agent_name="SystemIntegrationAgent",
        patient_id=patient_id,
        action_type="conflict_resolved",
        input_summary=f"{agent_a} vs {agent_b} | type={conflict_type}",
        output_summary=f"winner={winner} | method={method} | {resolution[:100]}",
        confidence=1.0 if method == "priority_matrix" else 0.8,
    ))
    db.commit()

    return {
        "conflict_id":   conflict.conflict_id,
        "winner":        winner,
        "winning_action": winning_act,
        "resolution":    resolution,
        "method":        method,
        "human_required": (winner == "human"),
    }


# ─────────────────────────────────────────────
# SYNC LAYER STATUS
# Keeps task DAG in sync with actual agent outputs
# ─────────────────────────────────────────────

def sync_layer2_to_tasks(
    db: Session,
    visit_id: str,
    note_id: str = None,
    note_signed: bool = False,
    code_id: str = None,
    transcript_id: str = None,
) -> dict:
    """
    After L2 agents complete work, sync their results into the task DAG.
    Called automatically by Layer 4 pipeline after L2 pipeline runs.
    """
    from layer4.agents.task_manager import update_task_status

    synced = []

    tasks = (
        db.query(WorkflowTask)
        .filter(WorkflowTask.visit_id == visit_id)
        .all()
    )
    task_by_type = {t.task_type: t for t in tasks}

    # Sync documentation task
    if note_id and "documentation" in task_by_type:
        t = task_by_type["documentation"]
        if t.status != "done":
            status = "done" if note_signed else "in_progress"
            update_task_status(
                db, t.task_id, status,
                result_summary=f"SOAP note {'signed' if note_signed else 'draft'}: {note_id}",
                agent_output_ref=note_id,
            )
            synced.append(f"documentation → {status}")

    # Sync coding task
    if code_id and "coding" in task_by_type:
        t = task_by_type["coding"]
        if t.status != "done":
            update_task_status(
                db, t.task_id, "done",
                result_summary=f"ICD-11 codes assigned: {code_id}",
                agent_output_ref=code_id,
            )
            synced.append("coding → done")

    # Sync transcript task (maps to consultation)
    if transcript_id and "consultation" in task_by_type:
        t = task_by_type["consultation"]
        if t.status == "pending":
            update_task_status(
                db, t.task_id, "done",
                result_summary=f"Consultation completed. Transcript: {transcript_id}",
                agent_output_ref=transcript_id,
            )
            synced.append("consultation → done")

    return {"synced_tasks": synced, "visit_id": visit_id}