"""
UAHIS Layer 1 — Seed Database
Populates doctors, slots, and sample returning patients.
Run once: python -m layer1.db.seed
"""

from datetime import datetime, timedelta
from layer1.db.models import create_tables, SessionLocal, Doctor, DoctorSlot, Patient, Appointment, new_id


DOCTORS = [
    {"name": "Dr. Priya Raghavan",    "specialization": "General Medicine",   "department": "OPD",        "languages": "tamil,english",       "consultation_fee": 400},
    {"name": "Dr. Arjun Mehta",       "specialization": "Cardiology",         "department": "Cardiology", "languages": "hindi,english",        "consultation_fee": 900},
    {"name": "Dr. Sunita Krishnan",   "specialization": "Paediatrics",        "department": "Paeds",      "languages": "tamil,english,kannada","consultation_fee": 500},
    {"name": "Dr. Ramesh Nair",       "specialization": "Orthopaedics",       "department": "Ortho",      "languages": "tamil,malayalam",      "consultation_fee": 700},
    {"name": "Dr. Fatima Siddiqui",   "specialization": "Gynaecology",        "department": "Gynae",      "languages": "hindi,urdu,english",   "consultation_fee": 800},
    {"name": "Dr. Vikram Bansal",     "specialization": "Neurology",          "department": "Neuro",      "languages": "hindi,english",        "consultation_fee": 1100},
    {"name": "Dr. Deepa Subramaniam", "specialization": "Dermatology",        "department": "Skin",       "languages": "tamil,english",        "consultation_fee": 600},
    {"name": "Dr. Anil Patel",        "specialization": "ENT",                "department": "ENT",        "languages": "gujarati,hindi,english","consultation_fee": 550},
]

RETURNING_PATIENTS = [
    {"name": "Kavitha Selvaraj",  "age": 52, "gender": "F", "phone": "9876543210", "language": "tamil",   "blood_group": "B+", "chronic_conditions": "diabetes,hypertension", "total_visits": 8},
    {"name": "Rajan Pillai",      "age": 67, "gender": "M", "phone": "9876543211", "language": "tamil",   "blood_group": "O+", "chronic_conditions": "cardiac",               "total_visits": 14},
    {"name": "Preethi Sharma",    "age": 34, "gender": "F", "phone": "9876543212", "language": "hindi",   "blood_group": "A+", "chronic_conditions": "",                      "total_visits": 3},
]


def generate_slots(db, doctor_id: str, start_days=0, end_days=14):
    """Generate 15-min slots Mon–Sat, 9am–1pm and 4pm–7pm, for next 14 days."""
    slots = []
    base = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)

    morning_times = [f"{h:02d}:{m:02d}" for h in range(9, 13) for m in (0, 15, 30, 45)]
    evening_times = [f"{h:02d}:{m:02d}" for h in range(16, 19) for m in (0, 15, 30, 45)]
    all_times = morning_times + evening_times

    for day_offset in range(start_days, end_days):
        day = base + timedelta(days=day_offset)
        if day.weekday() == 6:  # skip Sunday
            continue
        date_str = day.strftime("%Y-%m-%d")

        for t in all_times:
            # Randomly block ~40% of slots to simulate real world
            import random
            is_booked = random.random() < 0.40
            slot = DoctorSlot(
                slot_id=new_id(),
                doctor_id=doctor_id,
                slot_date=date_str,
                slot_time=t,
                is_booked=is_booked,
                is_blocked=False,
            )
            slots.append(slot)
    db.bulk_save_objects(slots)


def seed():
    import random
    create_tables()
    db = SessionLocal()

    # =========================
    # Seed doctors (avoid duplicates)
    # =========================
    doc_ids = []

    for d in DOCTORS:
        existing_doc = db.query(Doctor).filter_by(name=d["name"]).first()
        if existing_doc:
            doc_ids.append(existing_doc.doctor_id)
            continue

        doc = Doctor(
            doctor_id=new_id(),
            **d,
            qualification="MBBS MD",
            slot_duration_mins=15
        )
        db.add(doc)
        db.flush()
        doc_ids.append(doc.doctor_id)

        generate_slots(db, doc.doctor_id)

    # =========================
    # Seed returning patients (avoid duplicates)
    # =========================
    for p in RETURNING_PATIENTS:
        existing_patient = db.query(Patient).filter_by(phone=p["phone"]).first()
        if existing_patient:
            continue

        patient = Patient(
            patient_id=new_id(),
            is_returning=True,
            last_visit_date=datetime.now() - timedelta(days=random.randint(10, 90)),
            **p,
        )
        db.add(patient)

    db.commit()

    # =========================
    # Seed sample appointments for today
    # =========================
    today = datetime.now().strftime("%Y-%m-%d")
    existing_today = db.query(Appointment).filter(
        Appointment.appointment_date == today,
        Appointment.status == "confirmed"
    ).count()

    if existing_today == 0:
        patients = db.query(Patient).limit(3).all()
        doctors = db.query(Doctor).limit(3).all()

        sample_complaints = [
            ("Chest pain and shortness of breath", "emergency", "Cardiology"),
            ("Fever with cough and body ache", "urgent", "OPD"),
            ("Skin rash and itching", "routine", "Skin"),
        ]

        appts_created = 0
        for patient, doctor, (complaint, urgency, department) in zip(patients, doctors, sample_complaints):
            slot = db.query(DoctorSlot).filter_by(
                doctor_id=doctor.doctor_id,
                slot_date=today,
                is_booked=False,
                is_blocked=False,
            ).first()

            if not slot:
                slot = db.query(DoctorSlot).filter_by(
                    doctor_id=doctor.doctor_id,
                    is_booked=False,
                    is_blocked=False,
                ).first()

            if not slot:
                continue

            slot.is_booked = True
            appointment = Appointment(
                appointment_id=new_id(),
                patient_id=patient.patient_id,
                doctor_id=doctor.doctor_id,
                slot_id=slot.slot_id,
                appointment_date=slot.slot_date,
                appointment_time=slot.slot_time,
                department=department,
                chief_complaint=complaint,
                status="confirmed",
                visit_type="new",
                urgency_level=urgency,
            )
            db.add(appointment)
            appts_created += 1

        if appts_created > 0:
            db.commit()
            print(f"✅ Seeded {appts_created} sample appointments for today ({today}).")
        else:
            print(f"⚠️  No free slots available for today ({today}). Appointments not created.")

    db.close()

    print(f"✅ Seeded {len(DOCTORS)} doctors with 14-day slots and {len(RETURNING_PATIENTS)} returning patients.")

if __name__ == "__main__":
    seed()
