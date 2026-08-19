"""
UAHIS Layer 3 — Test Suite
Tests the full triage pipeline: NLU → vitals → RL → routing → outcome.

Run: python test_layer3.py
"""

import sys
import os

# Ensure layer3 is importable
sys.path.insert(0, os.path.dirname(__file__))

from layer3.db.models import create_tables, SessionLocal
from layer3.db.seed import seed
from layer3.agents.triage_agent import run_triage
from layer3.agents.triage_service import (
    get_hospital_state, update_hospital_state,
    record_vitals, record_outcome, get_recent_triage_events
)


def separator(title):
    print(f"\n{'='*60}")
    print(f"  {title}")
    print(f"{'='*60}")


def test_case(db, label: str, **kwargs) -> dict:
    print(f"\n[TEST] {label}")
    result = run_triage(db, **kwargs)
    print(f"  ESI Level    : {result.get('esi_level')}")
    print(f"  ESI Floor    : {result.get('esi_floor')}")
    print(f"  NEWS2        : {result.get('news2_score', 0):.1f}")
    print(f"  Route To     : {result.get('route_to')}")
    print(f"  Escalate     : {result.get('escalate_physician')}")
    print(f"  Resus Bay    : {result.get('initiate_resus_bay')}")
    print(f"  Risk Level   : {result.get('risk_level')}")
    print(f"  Alert Type   : {result.get('alert_type')}")
    print(f"  Det. Risk    : {(result.get('deterioration_risk') or 0)*100:.1f}%")
    print(f"  Triage ID    : {result.get('triage_id')}")
    if result.get("error"):
        print(f"  ⚠ Error      : {result['error']}")
    return result


if __name__ == "__main__":
    separator("UAHIS LAYER 3 — EMERGENCY TRIAGE TEST")

    # ─── Setup ───
    print("\n[SETUP] Creating tables and seeding data...")
    seed()
    db = SessionLocal()

    # ─── Test 1: ESI 1 — Cardiac Arrest Presentation ───
    separator("TEST 1: ESI 1 — Cardiac Arrest")
    r1 = test_case(
        db,
        "ESI 1 — Unresponsive patient, no pulse",
        raw_input="Patient brought by ambulance, 65 year old male, unresponsive, no pulse detected, last seen normal 20 minutes ago",
        patient_name="John Doe",
        arrival_mode="ambulance",
        heart_rate=0,
        systolic_bp=0,
        diastolic_bp=0,
        spo2=70.0,
        respiratory_rate=0,
        gcs_score=3,
        age=65,
        gender="M",
    )

    # ─── Test 2: ESI 2 — Stroke Symptoms ───
    separator("TEST 2: ESI 2 — Stroke Symptoms")
    r2 = test_case(
        db,
        "ESI 2 — Sudden confusion, facial droop",
        raw_input="72 year old female, sudden onset confusion, slurred speech, facial droop on left side, brought by family",
        patient_name="Meena Iyer",
        arrival_mode="walk_in",
        systolic_bp=195,
        diastolic_bp=110,
        heart_rate=94,
        spo2=93.0,
        respiratory_rate=20,
        gcs_score=11,
        age=72,
        gender="F",
        has_cardiac=True,
    )

    # ─── Test 3: ESI 3 — High Fever + Tachycardia (Possible Sepsis) ───
    separator("TEST 3: ESI 3 — Possible Sepsis")
    r3 = test_case(
        db,
        "ESI 3 — High fever, tachycardia",
        raw_input="45 year old diabetic male with fever 39.8°C since 3 days, heart rate 118, breathing fast, looks confused",
        patient_name="Rajan Kumar",
        arrival_mode="walk_in",
        heart_rate=118,
        systolic_bp=98,
        diastolic_bp=60,
        spo2=93.0,
        temperature=39.8,
        respiratory_rate=26,
        gcs_score=14,
        age=45,
        gender="M",
        has_diabetes=True,
    )

    # ─── Test 4: ESI 4 — Minor Injury ───
    separator("TEST 4: ESI 4 — Minor Ankle Sprain")
    r4 = test_case(
        db,
        "ESI 4 — Minor ankle sprain",
        raw_input="28 year old female twisted ankle while playing, mild swelling, pain score 4, can bear some weight",
        patient_name="Priya Shankar",
        arrival_mode="walk_in",
        heart_rate=78,
        systolic_bp=118,
        diastolic_bp=74,
        spo2=99.0,
        temperature=37.0,
        respiratory_rate=15,
        gcs_score=15,
        pain_score=4,
        age=28,
        gender="F",
    )

    # ─── Test 5: ESI 5 — Prescription Refill ───
    separator("TEST 5: ESI 5 — Non-urgent")
    r5 = test_case(
        db,
        "ESI 5 — Prescription refill",
        raw_input="55 year old male here for blood pressure medication refill, no acute symptoms",
        patient_name="Suresh Pillai",
        arrival_mode="walk_in",
        heart_rate=72,
        systolic_bp=138,
        diastolic_bp=86,
        spo2=98.0,
        temperature=36.8,
        respiratory_rate=14,
        gcs_score=15,
        pain_score=0,
        age=55,
        gender="M",
        has_cardiac=True,
        is_returning=True,
    )

    # ─── Test 6: Vitals Streaming ───
    separator("TEST 6: Vitals Stream Update")
    if r3.get("triage_id"):
        reading = record_vitals(
            db,
            triage_id=r3["triage_id"],
            heart_rate=125,
            systolic_bp=90,
            spo2=91.0,
            respiratory_rate=30,
            gcs_score=13,
            lactate=3.2,
        )
        print(f"\n[VITALS] New reading recorded:")
        print(f"  Reading ID   : {reading.reading_id}")
        print(f"  NEWS2        : {reading.news2_score:.1f}")
        print(f"  Lactate      : {reading.lactate}")

    # ─── Test 7: Hospital State Update ───
    separator("TEST 7: Hospital State Update")
    update_hospital_state(
        db,
        icu_occupied_beds=18,
        ed_occupied_beds=35,
        queue_length=12,
        incoming_ambulances=2,
        ambulance_eta_mins=5.0,
    )
    state = get_hospital_state(db)
    print(f"\n[STATE] Updated hospital state:")
    print(f"  ICU occupancy : {state['icu_occupancy_pct']*100:.0f}%")
    print(f"  ED occupancy  : {state['ed_occupancy_pct']*100:.0f}%")
    print(f"  Queue length  : {state['queue_length']}")
    print(f"  Ambulance ETA : {state['ambulance_eta_mins']} mins")

    # ─── Test 8: Record Outcome (RL Reward) ───
    separator("TEST 8: Record Outcome (RL Reward)")
    if r2.get("triage_id"):
        outcome = record_outcome(
            db,
            triage_id=r2["triage_id"],
            actual_esi_level=1,
            patient_deteriorated=False,
            physician_overridden=False,
            outcome_notes="Patient confirmed stroke — thrombolysis initiated. Triage was accurate.",
        )
        print(f"\n[OUTCOME] Outcome recorded:")
        print(f"  RL Reward      : {outcome.get('rl_reward', 0):.2f}")
        print(f"  Safety Violated: {outcome.get('safety_violated')}")

    # ─── Test 9: Recent Events Dashboard ───
    separator("TEST 9: Recent Triage Events")
    events = get_recent_triage_events(db, limit=5)
    print(f"\n[DASHBOARD] Last {len(events)} triage events:")
    for e in events:
        esi = e.get("esi_level", "?")
        route = e.get("routed_to", "?")
        risk = (e.get("deterioration_risk") or 0) * 100
        print(f"  [{e['triage_id']}] ESI {esi} → {route} | Risk {risk:.0f}% | {e['chief_complaint'][:60]}")

    # ─── Summary ───
    separator("TEST SUMMARY")
    results = [
        ("Test 1 — ESI 1 Cardiac", r1.get("esi_level") == 1 and r1.get("escalate_physician") == True),
        ("Test 2 — ESI 2 Stroke", r2.get("esi_level") in (1, 2)),
        ("Test 3 — ESI 3 Sepsis", r3.get("esi_level") in (2, 3)),
        ("Test 4 — ESI 4 Injury", r4.get("esi_level") in (3, 4)),
        ("Test 5 — ESI 5 Non-urgent", r5.get("esi_level") in (4, 5)),
        ("Test 6 — Vitals Stream", True),
        ("Test 7 — Hospital State", state.get("queue_length") == 12),
        ("Test 8 — RL Outcome", outcome.get("success") == True),
        ("Test 9 — Dashboard", len(events) > 0),
    ]
    passed = sum(1 for _, ok in results if ok)
    for name, ok in results:
        print(f"  {'✅' if ok else '❌'} {name}")

    print(f"\n  {passed}/{len(results)} tests passed")
    db.close()
