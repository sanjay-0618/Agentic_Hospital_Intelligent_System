"""
UAHIS — simulation/patient_generator.py

Generates realistic fake Indian hospital patient data for testing.
No API key needed. Pure Python.

Usage:
    python simulation/patient_generator.py           → prints 5 sample patients
    from simulation.patient_generator import generate_patients, generate_patient
"""

import random
import json
from datetime import datetime, timedelta


# ─────────────────────────────────────────────
# DATA POOLS — realistic Indian hospital data
# ─────────────────────────────────────────────

FIRST_NAMES_M = [
    "Rajan", "Arjun", "Vikram", "Suresh", "Ramesh", "Karthik", "Anil", "Deepak",
    "Venkat", "Mohan", "Sanjay", "Rajesh", "Prakash", "Ganesh", "Murugan",
    "Praveen", "Naveen", "Dinesh", "Harish", "Balamurugan",
]

FIRST_NAMES_F = [
    "Kavitha", "Priya", "Sunita", "Meena", "Lakshmi", "Anitha", "Deepa",
    "Revathi", "Saranya", "Geetha", "Divya", "Nirmala", "Padma", "Radha",
    "Sushma", "Kalpana", "Usha", "Vimala", "Sangeetha", "Malathi",
]

LAST_NAMES = [
    "Kumar", "Sharma", "Pillai", "Nair", "Rajan", "Krishnan", "Subramaniam",
    "Patel", "Singh", "Reddy", "Rao", "Naidu", "Iyer", "Menon", "Venkatesh",
    "Chatterjee", "Mukherjee", "Gupta", "Joshi", "Pandey",
]

BLOOD_GROUPS = ["A+", "A-", "B+", "B-", "O+", "O-", "AB+", "AB-"]

LANGUAGES = ["tamil", "hindi", "english", "telugu", "kannada", "malayalam"]

CHRONIC_CONDITIONS = [
    "diabetes", "hypertension", "asthma", "cardiac",
    "thyroid", "arthritis", "kidney disease", "COPD",
]

ALLERGIES = [
    "penicillin", "sulfa drugs", "aspirin", "ibuprofen",
    "latex", "dust", "pollen", "shellfish",
]

# (complaint_text, department, specialization, urgency)
COMPLAINTS = [
    # HIGH urgency  (matches scenarios.py convention)
    ("Severe chest pain radiating to my left arm since 30 minutes, sweating heavily",
     "Cardiology", "Cardiology", "HIGH"),
    ("Cannot breathe properly, lips turning blue",
     "General Medicine", "General Medicine", "HIGH"),
    ("High fever 104F with seizures in child",
     "Paediatrics", "Paediatrics", "HIGH"),
    ("Severe head injury after road accident, unconscious briefly",
     "Neurology", "Neurology", "HIGH"),

    # MEDIUM urgency
    ("Fever 103 degrees since two days, body pain and headache",
     "General Medicine", "General Medicine", "MEDIUM"),
    ("Severe abdominal pain since morning, vomiting",
     "General Medicine", "General Medicine", "MEDIUM"),
    ("Child has ear pain and high fever since yesterday",
     "ENT", "ENT", "MEDIUM"),
    ("Fracture in right hand after fall, severe pain",
     "Orthopaedics", "Orthopaedics", "MEDIUM"),
    ("Severe skin rash spreading all over body, itching badly",
     "Dermatology", "Dermatology", "MEDIUM"),
    ("Pregnancy 8 months, stomach cramps and spotting",
     "Gynaecology", "Gynaecology", "MEDIUM"),

    # LOW urgency
    ("Regular diabetes checkup and insulin prescription renewal",
     "General Medicine", "General Medicine", "LOW"),
    ("BP checkup and medicines refill",
     "General Medicine", "General Medicine", "LOW"),
    ("Annual health checkup, no specific complaints",
     "General Medicine", "General Medicine", "LOW"),
    ("Knee pain for 3 months, difficulty climbing stairs",
     "Orthopaedics", "Orthopaedics", "LOW"),
    ("Skin rash on face for one week, mild itching",
     "Dermatology", "Dermatology", "LOW"),
    ("Follow up after cardiac surgery last month",
     "Cardiology", "Cardiology", "LOW"),
    ("Child vaccination and growth checkup",
     "Paediatrics", "Paediatrics", "LOW"),
    ("Hair loss and dandruff problem for 2 months",
     "Dermatology", "Dermatology", "LOW"),
    ("Hearing loss in left ear, difficulty understanding speech",
     "ENT", "ENT", "LOW"),
    ("Irregular periods and lower abdominal pain",
     "Gynaecology", "Gynaecology", "LOW"),
    ("Headache for 2 weeks, worsens in morning",
     "Neurology", "Neurology", "LOW"),
    ("Back pain since 6 months, worse after sitting long hours",
     "Orthopaedics", "Orthopaedics", "LOW"),
    ("Thyroid followup and blood test results review",
     "General Medicine", "General Medicine", "LOW"),
    ("Cough and cold for 5 days, not getting better",
     "General Medicine", "General Medicine", "LOW"),
    ("Eye strain and blurry vision while reading",
     "General Medicine", "General Medicine", "LOW"),
]

# Vitals by urgency level — matches HIGH/MEDIUM/LOW from scenarios.py
VITALS_BY_URGENCY = {
    "HIGH": {
        "hr":   (120, 150),
        "bp_s": (170, 200),
        "bp_d": (100, 120),
        "spo2": (82, 92),
        "temp": (38.5, 40.5),
        "rr":   (24, 32),
    },
    "MEDIUM": {
        "hr":   (95, 120),
        "bp_s": (140, 170),
        "bp_d": (88, 100),
        "spo2": (93, 96),
        "temp": (37.8, 39.5),
        "rr":   (18, 24),
    },
    "LOW": {
        "hr":   (62, 95),
        "bp_s": (110, 140),
        "bp_d": (70, 88),
        "spo2": (97, 100),
        "temp": (36.2, 37.5),
        "rr":   (14, 18),
    },
}


# ─────────────────────────────────────────────
# GENERATORS
# ─────────────────────────────────────────────

def _random_phone():
    """10-digit Indian mobile number."""
    prefix = random.choice(["98", "99", "97", "96", "95", "94", "93", "90", "89", "88", "87", "86"])
    return prefix + str(random.randint(10000000, 99999999))


def _random_vitals(urgency: str) -> dict:
    v = VITALS_BY_URGENCY[urgency]
    return {
        "heart_rate":    random.randint(*v["hr"]),
        "bp_systolic":   random.randint(*v["bp_s"]),
        "bp_diastolic":  random.randint(*v["bp_d"]),
        "spo2":          random.randint(*v["spo2"]),
        "temperature":   round(random.uniform(*v["temp"]), 1),
        "respiratory_rate": random.randint(*v["rr"]),
    }


def _esi_from_urgency(urgency: str) -> int:
    """Approximate ESI score from urgency level. Matches scenarios.py HIGH/MEDIUM/LOW."""
    if urgency == "HIGH":
        return random.choice([1, 2])
    elif urgency == "MEDIUM":
        return random.choice([2, 3])
    else:
        return random.choice([4, 5])


def generate_patient(patient_id: int = None, is_returning: bool = None) -> dict:
    """
    Generate one realistic fake patient dict.

    Returns:
        dict with all fields needed to test the intake pipeline
    """
    gender = random.choice(["M", "F"])
    first = random.choice(FIRST_NAMES_M if gender == "M" else FIRST_NAMES_F)
    last  = random.choice(LAST_NAMES)
    name  = f"{first} {last}"
    age   = random.randint(1, 85)

    complaint_data = random.choice(COMPLAINTS)
    complaint_text, department, specialization, urgency = complaint_data
    vitals = _random_vitals(urgency)

    # Returning patients get history
    if is_returning is None:
        is_returning = random.random() < 0.45  # 45% returning
    total_visits = random.randint(2, 20) if is_returning else 0

    # Some patients have chronic conditions
    conditions = []
    if age > 40 or is_returning:
        n = random.randint(0, 2)
        conditions = random.sample(CHRONIC_CONDITIONS, n)

    allergies = []
    if random.random() < 0.25:
        allergies = random.sample(ALLERGIES, random.randint(1, 2))

    # Preferred date — mix of today, tomorrow, day after
    days_ahead = random.choices([0, 1, 2, 3], weights=[50, 25, 15, 10])[0]
    preferred_date = (datetime.now() + timedelta(days=days_ahead)).strftime("%Y-%m-%d")

    return {
        "patient_id":          f"SIM{patient_id:04d}" if patient_id else "SIM0001",
        "name":                name,
        "age":                 age,
        "gender":              gender,
        "phone":               _random_phone(),
        "language":            random.choice(LANGUAGES),
        "blood_group":         random.choice(BLOOD_GROUPS),
        "is_returning":        is_returning,
        "total_visits":        total_visits,
        "chronic_conditions":  conditions,
        "known_allergies":     allergies,

        # Complaint & routing
        "chief_complaint":     complaint_text,
        "department":          department,
        "specialization":      specialization,
        "urgency_level":       urgency,
        "esi_score":           _esi_from_urgency(urgency),
        "preferred_date":      preferred_date,
        "preferred_time":      random.choice(["morning", "evening", None]),

        # Vitals
        "vitals":              vitals,

        # NEWS2 score (simplified: sum of out-of-range vitals)
        "news2_score":         _news2(vitals),

        # Metadata
        "generated_at":        datetime.now().isoformat(),
    }


def _news2(vitals: dict) -> int:
    """
    Simplified NEWS2 score. Real NEWS2 uses weighted scoring per vital.
    This is good enough for simulation / RL training.
    Score 0-3 low, 4-6 medium, 7+ high risk.
    """
    score = 0
    hr = vitals["heart_rate"]
    rr = vitals["respiratory_rate"]
    spo2 = vitals["spo2"]
    temp = vitals["temperature"]
    sbp = vitals["bp_systolic"]

    if rr <= 8 or rr >= 25:   score += 3
    elif rr >= 21:             score += 2
    elif rr >= 9:              score += 1

    if spo2 <= 91:             score += 3
    elif spo2 <= 93:           score += 2
    elif spo2 <= 95:           score += 1

    if sbp <= 90 or sbp >= 220: score += 3
    elif sbp <= 100 or sbp >= 180: score += 2

    if hr <= 40 or hr >= 131:  score += 3
    elif hr >= 111:             score += 2
    elif hr >= 91:              score += 1

    if temp <= 35.0 or temp >= 39.1: score += 2
    elif temp >= 38.1:         score += 1

    return min(score, 20)


def generate_patients(n: int = 100, seed: int = 42) -> list[dict]:
    """
    Generate n patients. Deterministic with seed for reproducible tests.
    Mix of returning / new, all urgency levels.
    """
    random.seed(seed)
    patients = []

    # Ensure a spread: ~10% HIGH, ~25% MEDIUM, ~65% LOW  (matches scenarios.py convention)
    urgency_override = (
        ["HIGH"]   * max(1, int(n * 0.10)) +
        ["MEDIUM"] * max(1, int(n * 0.25)) +
        ["LOW"]    * max(1, int(n * 0.65))
    )[:n]
    random.shuffle(urgency_override)

    for i in range(n):
        p = generate_patient(patient_id=i + 1)
        # Override urgency to hit the target distribution
        target_urgency = urgency_override[i]
        matching = [c for c in COMPLAINTS if c[3] == target_urgency]
        if matching:
            complaint_text, department, specialization, urgency = random.choice(matching)
            p["chief_complaint"]  = complaint_text
            p["department"]       = department
            p["specialization"]   = specialization
            p["urgency_level"]    = urgency
            p["esi_score"]        = _esi_from_urgency(urgency)
            p["vitals"]           = _random_vitals(urgency)
            p["news2_score"]      = _news2(p["vitals"])
        patients.append(p)

    return patients


def save_to_json(patients: list[dict], path: str = "simulation/patients_1000.json"):
    """Save generated patients to a JSON file for reuse."""
    import os
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(patients, f, indent=2)
    print(f"✅ Saved {len(patients)} patients → {path}")


def load_from_json(path: str = "simulation/patients_1000.json") -> list[dict]:
    """Load previously generated patients."""
    with open(path) as f:
        return json.load(f)


def print_patient(p: dict):
    """Pretty print one patient."""
    v = p["vitals"]
    print(f"""
┌─ {p['name']} ({p['age']}{'M' if p['gender']=='M' else 'F'}) │ {p['language']} │ {p['blood_group']}
│  Phone: {p['phone']} │ Returning: {p['is_returning']} │ Visits: {p['total_visits']}
│  Conditions: {', '.join(p['chronic_conditions']) or 'none'} │ Allergies: {', '.join(p['known_allergies']) or 'none'}
├─ Complaint: {p['chief_complaint']}
│  Dept: {p['department']} │ Urgency: {p['urgency_level'].upper()} │ ESI: {p['esi_score']} │ NEWS2: {p['news2_score']}
├─ Vitals: HR={v['heart_rate']} │ BP={v['bp_systolic']}/{v['bp_diastolic']} │ SpO2={v['spo2']}% │ Temp={v['temperature']}°C │ RR={v['respiratory_rate']}
└─ Preferred: {p['preferred_date']} {p['preferred_time'] or 'any time'}""")


# ─────────────────────────────────────────────
# QUICK STATS
# ─────────────────────────────────────────────

def print_stats(patients: list[dict]):
    total = len(patients)
    by_urgency = {}
    by_dept = {}
    returning = sum(1 for p in patients if p["is_returning"])

    for p in patients:
        by_urgency[p["urgency_level"]] = by_urgency.get(p["urgency_level"], 0) + 1
        by_dept[p["department"]] = by_dept.get(p["department"], 0) + 1

    print(f"\n{'─'*50}")
    print(f"  Dataset: {total} patients")
    print(f"  Returning: {returning} ({returning*100//total}%)")
    print(f"\n  Urgency breakdown:")
    for u, c in sorted(by_urgency.items()):
        bar = "█" * (c * 20 // total)
        print(f"    {u:<10} {bar:<20} {c:>4} ({c*100//total}%)")
    print(f"\n  Top departments:")
    for d, c in sorted(by_dept.items(), key=lambda x: -x[1])[:5]:
        print(f"    {d:<15} {c:>4}")
    print(f"{'─'*50}\n")


# ─────────────────────────────────────────────
# MAIN — run directly to see sample output
# ─────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 1000

    print(f"🏥 UAHIS Patient Generator — generating {n} patients\n")

    patients = generate_patients(n)

    # Print 5 samples
    print("── 5 Sample Patients ──")
    for p in random.sample(patients, min(5, n)):
        print_patient(p)

    # Print stats
    print_stats(patients)

    # Save to file
    save_to_json(patients, f"simulation/patients_{n}.json")