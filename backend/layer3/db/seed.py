"""
UAHIS Layer 3 — Seed Database
Populates initial hospital state and sample triage events for RL training.
Run once: python -m layer3.db.seed
"""

import random
from datetime import datetime, timedelta
from layer3.db.models import (
    create_tables, SessionLocal,
    HospitalState, TriageEvent, VitalsReading, new_id
)


# ─────────────────────────────────────────────
# SAMPLE TRIAGE CASES (for RL training & testing)
# ─────────────────────────────────────────────
SAMPLE_CASES = [
    {
        "chief_complaint": "Severe chest pain radiating to left arm, sweating",
        "age": 62, "gender": "M", "arrival_mode": "ambulance",
        "heart_rate": 112, "systolic_bp": 88, "diastolic_bp": 58,
        "spo2": 93.0, "temperature": 37.2, "respiratory_rate": 22,
        "gcs_score": 14, "pain_score": 9,
        "actual_esi_level": 1, "patient_deteriorated": False,
    },
    {
        "chief_complaint": "Difficulty breathing, high fever 39.5°C since 2 days",
        "age": 45, "gender": "F", "arrival_mode": "walk_in",
        "heart_rate": 108, "systolic_bp": 100, "diastolic_bp": 65,
        "spo2": 91.0, "temperature": 39.5, "respiratory_rate": 28,
        "gcs_score": 15, "pain_score": 6,
        "actual_esi_level": 2, "patient_deteriorated": False,
    },
    {
        "chief_complaint": "Child with high fever and febrile seizure",
        "age": 4, "gender": "M", "arrival_mode": "walk_in",
        "heart_rate": 138, "systolic_bp": 85, "diastolic_bp": 50,
        "spo2": 96.0, "temperature": 40.1, "respiratory_rate": 32,
        "gcs_score": 13, "pain_score": None,
        "actual_esi_level": 2, "patient_deteriorated": False,
    },
    {
        "chief_complaint": "Mild abdominal pain since morning, no vomiting",
        "age": 28, "gender": "F", "arrival_mode": "walk_in",
        "heart_rate": 78, "systolic_bp": 118, "diastolic_bp": 74,
        "spo2": 99.0, "temperature": 37.1, "respiratory_rate": 16,
        "gcs_score": 15, "pain_score": 4,
        "actual_esi_level": 4, "patient_deteriorated": False,
    },
    {
        "chief_complaint": "Prescription refill for hypertension medication",
        "age": 55, "gender": "M", "arrival_mode": "walk_in",
        "heart_rate": 72, "systolic_bp": 142, "diastolic_bp": 88,
        "spo2": 98.0, "temperature": 36.8, "respiratory_rate": 14,
        "gcs_score": 15, "pain_score": 0,
        "actual_esi_level": 5, "patient_deteriorated": False,
    },
    {
        "chief_complaint": "Sudden onset confusion, slurred speech, facial droop",
        "age": 71, "gender": "F", "arrival_mode": "ambulance",
        "heart_rate": 92, "systolic_bp": 195, "diastolic_bp": 110,
        "spo2": 94.0, "temperature": 36.9, "respiratory_rate": 20,
        "gcs_score": 10, "pain_score": 2,
        "actual_esi_level": 1, "patient_deteriorated": True,
    },
    {
        "chief_complaint": "Moderate headache, nausea, no fever",
        "age": 32, "gender": "M", "arrival_mode": "walk_in",
        "heart_rate": 82, "systolic_bp": 128, "diastolic_bp": 80,
        "spo2": 99.0, "temperature": 37.0, "respiratory_rate": 15,
        "gcs_score": 15, "pain_score": 5,
        "actual_esi_level": 3, "patient_deteriorated": False,
    },
    {
        "chief_complaint": "Trauma from road accident, leg injury and head wound",
        "age": 24, "gender": "M", "arrival_mode": "ambulance",
        "heart_rate": 126, "systolic_bp": 80, "diastolic_bp": 45,
        "spo2": 89.0, "temperature": 36.2, "respiratory_rate": 30,
        "gcs_score": 8, "pain_score": 8,
        "actual_esi_level": 1, "patient_deteriorated": True,
    },
]


def seed():
    create_tables()
    db = SessionLocal()

    # ─── Seed hospital state (current snapshot) ───
    existing_state = db.query(HospitalState).first()
    if not existing_state:
        state = HospitalState(
            state_id=new_id(),
            icu_total_beds=20,
            icu_occupied_beds=14,
            ed_total_beds=40,
            ed_occupied_beds=22,
            trauma_bays_total=4,
            trauma_bays_occupied=1,
            obs_beds_total=15,
            obs_beds_occupied=8,
            fast_track_capacity=10,
            fast_track_occupied=4,
            ed_doctors_on_duty=3,
            nurses_on_duty=8,
            queue_length=6,
            avg_wait_time_mins=22.5,
            incoming_ambulances=1,
            ambulance_eta_mins=8.0,
        )
        db.add(state)
        print("✅ Hospital state seeded.")

    # ─── Seed sample triage events ───
    count = db.query(TriageEvent).count()
    if count == 0:
        for i, case in enumerate(SAMPLE_CASES):
            triage_id = new_id()
            # Offset timestamps across the last 12 hours
            ts = datetime.utcnow() - timedelta(hours=random.randint(1, 12))
            event = TriageEvent(
                triage_id=triage_id,
                patient_name=f"Test Patient {i+1}",
                age=case["age"],
                gender=case["gender"],
                chief_complaint=case["chief_complaint"],
                arrival_mode=case["arrival_mode"],
                heart_rate=case["heart_rate"],
                systolic_bp=case["systolic_bp"],
                diastolic_bp=case["diastolic_bp"],
                spo2=case["spo2"],
                temperature=case["temperature"],
                respiratory_rate=case["respiratory_rate"],
                gcs_score=case["gcs_score"],
                pain_score=case["pain_score"],
                actual_esi_level=case["actual_esi_level"],
                patient_deteriorated=case["patient_deteriorated"],
                physician_overridden=False,
                triage_timestamp=ts,
                status="admitted",
            )
            db.add(event)

            # Add 3 vitals readings per event
            for j in range(3):
                reading = VitalsReading(
                    reading_id=new_id(),
                    triage_id=triage_id,
                    recorded_at=ts + timedelta(minutes=j * 15),
                    heart_rate=case["heart_rate"] + random.uniform(-5, 5),
                    systolic_bp=case["systolic_bp"] + random.uniform(-10, 10),
                    diastolic_bp=case["diastolic_bp"] + random.uniform(-5, 5),
                    spo2=min(100, case["spo2"] + random.uniform(-1.5, 1.5)),
                    temperature=case["temperature"] + random.uniform(-0.2, 0.2),
                    respiratory_rate=case["respiratory_rate"] + random.uniform(-2, 2),
                    gcs_score=case["gcs_score"],
                )
                db.add(reading)

        print(f"✅ Seeded {len(SAMPLE_CASES)} sample triage events with vitals.")

    db.commit()
    db.close()
    print("✅ Layer 3 database seeding complete.")


if __name__ == "__main__":
    seed()
