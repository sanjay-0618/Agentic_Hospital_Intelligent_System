"""
UAHIS Layer 2 — Agent 1: Conversation Listener
═══════════════════════════════════════════════
What it does:
  • Takes a raw doctor–patient conversation transcript (text input)
  • Separates doctor speech vs patient speech (diarization)
  • Extracts clinical entities in real time:
      symptoms, medications, exam findings, vitals mentioned, allergies
  • Saves transcript to DB
  • Passes structured output to Documentation Agent

In production: Whisper ASR feeds text here in real time.
For MVP: text input directly (paste transcript or type it).

Groq model: llama-3.3-70b-versatile
"""

import os
import json
import re
from datetime import datetime
from dotenv import load_dotenv
from groq import Groq
from sqlalchemy.orm import Session

from layer2.db.models import Transcript
from layer1.db.models import new_id, AuditLog

load_dotenv()

client = Groq(api_key=os.getenv("GROQ_API_KEY"))
GROQ_MODEL = "llama-3.3-70b-versatile"


# ─────────────────────────────────────────────
# HELPER
# ─────────────────────────────────────────────

def _call_groq(system: str, user: str) -> str:
    response = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": user},
        ],
        temperature=0.1,
        max_tokens=2000,
    )
    return response.choices[0].message.content.strip()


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


def _parse_json(raw: str) -> dict:
    candidate = _extract_json_text(raw)
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        try:
            return json.loads(_normalize_json_like(candidate))
        except json.JSONDecodeError:
            return {
                "error": "parse_failed",
                "raw": raw[:300],
                "candidate": candidate[:300],
            }


# ─────────────────────────────────────────────
# STEP 1: DIARIZE — split doctor vs patient
# ─────────────────────────────────────────────

def diarize_transcript(raw_text: str) -> dict:
    """
    Takes a raw unseparated transcript.
    Returns {doctor_speech, patient_speech, turns: [{speaker, text}]}

    If transcript already has "Doctor:" / "Patient:" labels, this
    cleans and structures them. If unlabelled, Groq infers speakers.
    """
    system = """You are a medical transcript processor for an Indian hospital.
Given a doctor-patient conversation, separate the speech by speaker.

Return ONLY valid JSON:
{
  "turns": [
    {"speaker": "doctor", "text": "..."},
    {"speaker": "patient", "text": "..."}
  ],
  "doctor_speech": "all doctor lines joined",
  "patient_speech": "all patient lines joined",
  "language_detected": "english|tamil|hindi|mixed"
}

Rules:
- Doctor asks questions, gives instructions, mentions clinical terms
- Patient describes symptoms, answers questions, expresses concern
- If speaker is unclear, use context clues"""

    result = _parse_json(_call_groq(system, f"Transcript:\n{raw_text}"))
    return result


# ─────────────────────────────────────────────
# STEP 2: ENTITY EXTRACTION — clinical NER
# ─────────────────────────────────────────────

def extract_clinical_entities(transcript: str, patient_history: dict = None) -> dict:
    """
    Extracts structured clinical entities from the conversation.
    patient_history: dict from Layer 1 check_patient_history() — used as context.

    Returns:
    {
      symptoms, duration, severity,
      vitals_mentioned, medications_mentioned, medications_prescribed,
      allergies_mentioned, exam_findings, diagnosis_hints,
      follow_up_instructions, lab_tests_ordered
    }
    """
    history_ctx = ""
    if patient_history and patient_history.get("found"):
        history_ctx = f"""
Known patient context:
- Chronic conditions: {', '.join(patient_history.get('chronic_conditions', []))}
- Known allergies: {', '.join(patient_history.get('known_allergies', []))}
- Last visit: {patient_history.get('last_visit_date')}
"""

    system = """You are a clinical NLP system for an Indian hospital.
Extract ALL medical entities from this doctor-patient conversation.

Return ONLY valid JSON with exactly these fields:
{
  "symptoms": ["list of symptoms patient reported"],
  "symptom_duration": "how long symptoms have been present",
  "severity": "mild|moderate|severe",
  "vitals_mentioned": {"bp": "...", "temp": "...", "hr": "...", "spo2": "..."},
  "medications_mentioned": ["drugs patient is currently taking"],
  "medications_prescribed": ["drugs doctor prescribed in this visit"],
  "allergies_mentioned": ["any allergies discussed"],
  "exam_findings": ["clinical examination findings doctor noted"],
  "diagnosis_hints": ["what the doctor seems to think is wrong"],
  "lab_tests_ordered": ["blood test", "X-ray", etc],
  "follow_up_instructions": "what doctor told patient to do next",
  "referral": "referred to specialist or null",
  "diet_advice": "any dietary instructions given"
}

Be thorough. Extract everything clinically relevant."""

    user = f"{history_ctx}\nTranscript:\n{transcript}"
    return _parse_json(_call_groq(system, user))


# ─────────────────────────────────────────────
# STEP 3: SAVE TO DB
# ─────────────────────────────────────────────

def save_transcript(
    db: Session,
    appointment_id: str,
    patient_id: str,
    doctor_id: str,
    raw_text: str,
    diarized: dict,
    language: str = "english",
) -> Transcript:
    transcript = Transcript(
        transcript_id=new_id(),
        appointment_id=appointment_id,
        patient_id=patient_id,
        doctor_id=doctor_id,
        raw_text=raw_text,
        doctor_speech=diarized.get("doctor_speech", ""),
        patient_speech=diarized.get("patient_speech", ""),
        language=diarized.get("language_detected", language),
    )
    db.add(transcript)

    # Audit log
    db.add(AuditLog(
        log_id=new_id(),
        agent_name="ConversationListenerAgent",
        patient_id=patient_id,
        action_type="transcript_processed",
        input_summary=f"appointment={appointment_id}, chars={len(raw_text)}",
        output_summary=f"diarized, language={diarized.get('language_detected')}, turns={len(diarized.get('turns', []))}",
        confidence=0.88,
    ))
    db.commit()
    db.refresh(transcript)
    return transcript


# ─────────────────────────────────────────────
# PUBLIC ENTRY POINT
# ─────────────────────────────────────────────

def run_listener(
    db: Session,
    raw_transcript: str,
    appointment_id: str,
    patient_id: str,
    doctor_id: str,
    patient_history: dict = None,
    language: str = "english",
) -> dict:
    """
    Main entry point for the Conversation Listener Agent.
    Called by the Layer 2 pipeline after a consultation ends.

    Returns dict with everything Documentation Agent needs.
    """
    print(f"  🎙️  ConversationListenerAgent → processing transcript ({len(raw_transcript)} chars)")

    # Step 1: Diarize
    diarized = diarize_transcript(raw_transcript)

    # Step 2: Extract clinical entities
    entities = extract_clinical_entities(raw_transcript, patient_history)

    # Step 3: Save to DB
    transcript_row = save_transcript(
        db, appointment_id, patient_id, doctor_id,
        raw_transcript, diarized, language
    )

    return {
        "transcript_id": transcript_row.transcript_id,
        "appointment_id": appointment_id,
        "patient_id": patient_id,
        "doctor_id": doctor_id,
        "diarized": diarized,
        "entities": entities,
        "raw_transcript": raw_transcript,
    }
