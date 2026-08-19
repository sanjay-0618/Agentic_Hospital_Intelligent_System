"""
UAHIS Layer 2 — Agent 3: Medical Coding Agent
══════════════════════════════════════════════
What it does:
  • Receives a signed SOAP note
  • Maps assessment + diagnosis to ICD-11 codes
  • Suggests CPT procedure codes for billing
  • Flags uncertain codes for human review
  • Saves codes to DB for claims submission

ICD-11 = International Classification of Diseases (11th revision)
CPT    = Current Procedural Terminology (billing codes)

RAG used: ICD-11 code descriptions embedded in Qdrant
MVP: Groq reasons over a curated ICD-11 subset directly

Rule: flagged_for_review = True if confidence < 0.75
Groq model: llama-3.3-70b-versatile
"""

import os
import json
import re
from datetime import datetime
from dotenv import load_dotenv
from groq import Groq
from sqlalchemy.orm import Session

from layer2.db.models import MedicalCode, ClinicalNote
from layer1.db.models import new_id, AuditLog

load_dotenv()

client = Groq(api_key=os.getenv("GROQ_API_KEY"))
GROQ_MODEL = "llama-3.3-70b-versatile"


def _extract_json_text(raw: str) -> str:
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s*```$", "", raw, flags=re.IGNORECASE)
    raw = raw.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")

    for opening, closing in (("{", "}"), ("[", "]")):
        start = raw.find(opening)
        if start == -1:
            continue
        stack = []
        for idx, ch in enumerate(raw[start:], start):
            if ch in "[{":
                stack.append(ch)
            elif ch in "]}":
                if not stack:
                    break
                last = stack[-1]
                if (last == "{" and ch == "}") or (last == "[" and ch == "]"):
                    stack.pop()
                    if not stack:
                        return raw[start:idx + 1].strip()
    return raw


def _normalize_json_like(raw: str) -> str:
    raw = raw.strip()
    raw = re.sub(r",\s*([}\]])", r"\1", raw)
    raw = re.sub(r"([\{\[,\s])([A-Za-z_][A-Za-z0-9_]*)(\s*:)", r"\1\"\2\"\3", raw)
    raw = raw.replace("'", '"')
    return raw


def _parse_json_response(raw: str):
    candidate = _extract_json_text(raw)
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        try:
            return json.loads(_normalize_json_like(candidate))
        except json.JSONDecodeError:
            return None


# ─────────────────────────────────────────────
# ICD-11 KNOWLEDGE BASE (MVP subset)
# In Phase 2: replace with Qdrant vector search
# over full 70,000+ code ICD-11 index
# ─────────────────────────────────────────────

ICD11_COMMON_CODES = """
COMMON ICD-11 CODES (Indian hospital context):

Cardiovascular:
  BA80 — Essential hypertension
  BA41 — Acute myocardial infarction
  BA84 — Heart failure
  BA60 — Ischaemic heart disease

Respiratory:
  CA22 — Pneumonia
  CA23 — Asthma
  CA26 — Chronic obstructive pulmonary disease (COPD)
  CA25 — Upper respiratory infection

Metabolic:
  5A10 — Type 1 diabetes mellitus
  5A11 — Type 2 diabetes mellitus
  5A40 — Obesity
  5A00 — Hypothyroidism

Gastrointestinal:
  DA91 — Gastroenteritis
  DA92 — Peptic ulcer
  DA93 — Appendicitis
  ME84 — Nausea and vomiting

Neurological:
  8A00 — Migraine
  8A80 — Epilepsy
  8D86 — Cerebrovascular accident (stroke)
  MB40 — Dizziness and giddiness

Musculoskeletal:
  FA90 — Back pain
  FA91 — Knee pain / osteoarthritis
  FB82 — Fracture
  FA00 — Rheumatoid arthritis

Skin:
  EA90 — Dermatitis / eczema
  EA80 — Urticaria (hives)
  1B50 — Fungal skin infection

Infections:
  1C10 — Typhoid fever
  1C11 — Dengue fever
  1C62 — Urinary tract infection
  CA40 — COVID-19

Women's health:
  GC00 — Irregular menstruation
  JA00 — Normal pregnancy
  GA10 — Polycystic ovary syndrome (PCOS)

Paediatric:
  KA20 — Childhood fever
  KA21 — Viral infection in child
  KA60 — Malnutrition in child

General:
  MG22 — Routine health check
  MG71 — Vaccination
  QA02 — Anxiety disorder
  QA00 — Depression
"""

CPT_COMMON_CODES = """
COMMON CPT CODES:
  99213 — Office visit, established patient, low complexity
  99214 — Office visit, established patient, moderate complexity
  99203 — Office visit, new patient, low complexity
  99204 — Office visit, new patient, moderate complexity
  93000 — ECG with interpretation
  85025 — Complete blood count (CBC)
  80053 — Comprehensive metabolic panel
  71046 — Chest X-ray (2 views)
  99282 — Emergency department visit, moderate severity
  99283 — Emergency department visit, high severity
"""


# ─────────────────────────────────────────────
# STEP 1: MAP TO ICD-11 CODES
# ─────────────────────────────────────────────

def map_icd11_codes(
    soap_assessment: str,
    soap_plan: str,
    symptoms: list,
    patient_age: int = None,
    is_returning: bool = False,
) -> dict:
    """
    Uses Groq to map the clinical assessment to ICD-11 codes.
    Returns primary code + up to 3 secondary codes.
    """

    system = f"""You are a medical coding specialist for an Indian hospital.
Map the clinical findings to the most accurate ICD-11 diagnosis codes.

Use this ICD-11 reference:
{ICD11_COMMON_CODES}

Return ONLY valid JSON:
{{
  "primary_code": "XXXX",
  "primary_description": "...",
  "secondary_codes": [
    {{"code": "XXXX", "description": "...", "reason": "comorbidity/complication"}},
  ],
  "coding_rationale": "brief explanation of why these codes were chosen",
  "confidence": 0.0-1.0,
  "uncertain": true/false,
  "uncertainty_reason": "why uncertain or null if confident"
}}

Rules:
- Pick the most specific code that matches the assessment
- If multiple conditions, list secondary codes
- Set confidence < 0.75 and uncertain=true if assessment is vague
- Never guess — if truly unclear, flag for human review"""

    user = f"""Assessment: {soap_assessment}
Plan: {soap_plan}
Symptoms: {', '.join(symptoms) if symptoms else 'not specified'}
Patient age: {patient_age or 'unknown'}
Returning patient: {is_returning}

Map to ICD-11 codes."""

    raw = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=0.1,
        max_tokens=800,
    ).choices[0].message.content.strip()

    parsed = _parse_json_response(raw)
    if parsed is not None:
        return parsed

    return {
        "primary_code": "MG22",
        "primary_description": "Routine health check (fallback)",
        "secondary_codes": [],
        "confidence": 0.3,
        "uncertain": True,
        "uncertainty_reason": "Could not parse coding response — manual review required",
    }


# ─────────────────────────────────────────────
# STEP 2: MAP TO CPT CODES (billing)
# ─────────────────────────────────────────────

def map_cpt_codes(
    department: str,
    visit_type: str,
    procedures_mentioned: list,
    lab_tests: list,
    urgency: str = "routine",
) -> list:
    """Maps procedures to CPT billing codes."""

    system = f"""You are a medical billing specialist.
Map these clinical procedures to CPT billing codes.

Reference:
{CPT_COMMON_CODES}

Return ONLY a JSON array:
[
  {{"code": "99213", "description": "...", "reason": "..."}}
]

Always include the office visit CPT code first."""

    user = f"""Department: {department}
Visit type: {visit_type} (new/follow_up)
Urgency: {urgency}
Procedures done: {', '.join(procedures_mentioned) if procedures_mentioned else 'standard consultation'}
Lab tests ordered: {', '.join(lab_tests) if lab_tests else 'none'}

Return CPT codes."""

    raw = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=0.1,
        max_tokens=400,
    ).choices[0].message.content.strip()

    parsed = _parse_json_response(raw)
    if isinstance(parsed, list):
        return parsed

    # safe fallback
    return [{"code": "99213", "description": "Office visit, established patient", "reason": "fallback"}]


# ─────────────────────────────────────────────
# STEP 3: SAVE CODES TO DB
# ─────────────────────────────────────────────

def save_codes(
    db: Session,
    note_id: str,
    appointment_id: str,
    patient_id: str,
    icd_result: dict,
    cpt_codes: list,
) -> MedicalCode:

    confidence = icd_result.get("confidence", 0.5)
    needs_review = confidence < 0.75 or icd_result.get("uncertain", False)

    code_row = MedicalCode(
        code_id=new_id(),
        note_id=note_id,
        appointment_id=appointment_id,
        patient_id=patient_id,
        icd11_code=icd_result.get("primary_code", "MG22"),
        icd11_description=icd_result.get("primary_description", ""),
        secondary_codes=json.dumps(icd_result.get("secondary_codes", [])),
        cpt_codes=json.dumps(cpt_codes),
        confidence=confidence,
        flagged_for_review=needs_review,
        claim_status="pending",
        rag_sources_used="icd11_common_codes_kb,cpt_common_codes_kb",
    )
    db.add(code_row)

    db.add(AuditLog(
        log_id=new_id(),
        agent_name="MedicalCodingAgent",
        patient_id=patient_id,
        action_type="icd11_codes_assigned",
        input_summary=f"note_id={note_id}, appt={appointment_id}",
        output_summary=(
            f"ICD11={icd_result.get('primary_code')} | "
            f"confidence={confidence:.2f} | "
            f"review_needed={needs_review}"
        ),
        confidence=confidence,
        rag_sources="icd11_kb,cpt_kb",
    ))
    db.commit()
    db.refresh(code_row)
    return code_row


# ─────────────────────────────────────────────
# PUBLIC ENTRY POINT
# ─────────────────────────────────────────────

def run_coding_agent(
    db: Session,
    note_id: str,
    appointment_id: str,
    patient_id: str,
    department: str,
    visit_type: str = "new",
    urgency: str = "routine",
    patient_age: int = None,
    is_returning: bool = False,
) -> dict:
    """
    Main entry point for Medical Coding Agent.
    Only runs on SIGNED notes (safety rule).
    """
    print(f"  🏷️  MedicalCodingAgent → coding note {note_id}")

    # Safety: only code signed notes
    note = db.query(ClinicalNote).filter(ClinicalNote.note_id == note_id).first()
    if not note:
        return {"success": False, "error": f"Note {note_id} not found"}
    if not note.doctor_signed:
        return {
            "success": False,
            "error": "Cannot code an unsigned note. Doctor must sign first.",
            "note_status": note.status,
        }

    # Extract entities from note for coding
    symptoms = []
    entities = {}  # In production, read from transcript entities

    # Step 1: ICD-11 codes
    icd_result = map_icd11_codes(
        soap_assessment=note.assessment or "",
        soap_plan=note.plan or "",
        symptoms=symptoms,
        patient_age=patient_age,
        is_returning=is_returning,
    )

    # Step 2: CPT codes
    cpt_codes = map_cpt_codes(
        department=department,
        visit_type=visit_type,
        procedures_mentioned=[],
        lab_tests=[],
        urgency=urgency,
    )

    # Step 3: Save
    code_row = save_codes(
        db,
        note_id=note_id,
        appointment_id=appointment_id,
        patient_id=patient_id,
        icd_result=icd_result,
        cpt_codes=cpt_codes,
    )

    flagged = code_row.flagged_for_review
    print(f"     ICD-11: {code_row.icd11_code} | confidence={code_row.confidence:.2f} | review={flagged}")

    return {
        "success": True,
        "code_id": code_row.code_id,
        "note_id": note_id,
        "icd11_primary": {
            "code": code_row.icd11_code,
            "description": code_row.icd11_description,
        },
        "secondary_codes": icd_result.get("secondary_codes", []),
        "cpt_codes": cpt_codes,
        "confidence": code_row.confidence,
        "flagged_for_review": flagged,
        "coding_rationale": icd_result.get("coding_rationale", ""),
        "claim_status": "pending",
        "next_action": "Review flagged codes before billing" if flagged else "Ready for claims submission",
    }
