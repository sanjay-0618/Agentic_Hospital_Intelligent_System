"""
UAHIS Simulation — Patient Scenarios & Batch Generator
Generates synthetic patient interactions for testing, training, and stress testing.

Usage:
    from simulation.scenarios import generate_scenario_batch
    scenarios = generate_scenario_batch(count=50, patient_types=['new', 'returning', 'urgent'])
    for scenario in scenarios:
        print(scenario.complaint_text)
"""

from dataclasses import dataclass
from typing import Literal, Optional, List
from datetime import datetime, timedelta
import random


# ─────────────────────────────────────────────
# COMPLAINT TEMPLATES
# ─────────────────────────────────────────────

COMPLAINT_TEMPLATES = {
    # URGENT complaints
    "chest_pain": {
        "complaint": "I'm having severe chest pain",
        "variants": [
            "radiating to my left arm since this morning",
            "sharp and constant for the last 2 hours",
            "accompanied by shortness of breath",
            "pressing sensation in the center of my chest",
        ],
        "department": "Cardiology",
        "urgency": "HIGH",
        "conditions": ["cardiac", "hypertension"],
    },
    "severe_headache": {
        "complaint": "Severe headache with vision problems",
        "variants": [
            "worst headache of my life, sudden onset",
            "with dizziness and nausea for 3 hours",
            "blurred vision and neck stiffness",
            "throbbing pain behind my eyes",
        ],
        "department": "Neurology",
        "urgency": "HIGH",
        "conditions": ["migraine", "hypertension"],
    },
    "difficulty_breathing": {
        "complaint": "Difficulty breathing",
        "variants": [
            "sudden shortness of breath, can't catch my breath",
            "wheezing and chest tightness",
            "difficulty breathing while lying down",
            "feeling like I can't get enough air",
        ],
        "department": "General Medicine",
        "urgency": "HIGH",
        "conditions": ["asthma", "cardiac"],
    },
    # MODERATE complaints
    "fever": {
        "complaint": "High fever",
        "variants": [
            "fever for 3 days, temp 102°F",
            "with body aches and fatigue",
            "persistent fever not responding to medicine",
            "fever with cough and sore throat",
        ],
        "department": "General Medicine",
        "urgency": "MEDIUM",
        "conditions": [],
    },
    "joint_pain": {
        "complaint": "Joint pain and swelling",
        "variants": [
            "knee pain after an injury, can't walk properly",
            "chronic lower back pain affecting daily life",
            "shoulder pain radiating down the arm",
            "ankle swelling and stiffness in the morning",
        ],
        "department": "Orthopaedics",
        "urgency": "MEDIUM",
        "conditions": [],
    },
    "skin_issue": {
        "complaint": "Persistent skin problem",
        "variants": [
            "rash spreading across body, very itchy",
            "red patches that won't go away for weeks",
            "acne breakout covering face and back",
            "fungal infection on nails",
        ],
        "department": "Dermatology",
        "urgency": "LOW",
        "conditions": [],
    },
    # ROUTINE complaints
    "checkup": {
        "complaint": "Routine health checkup",
        "variants": [
            "annual general checkup",
            "diabetes management and monitoring",
            "blood pressure monitoring",
            "follow-up for chronic condition management",
        ],
        "department": "General Medicine",
        "urgency": "LOW",
        "conditions": ["diabetes", "hypertension"],
    },
    "ent_issue": {
        "complaint": "Ear, nose, throat problem",
        "variants": [
            "persistent ear infection and hearing issues",
            "nasal congestion and sinus pain",
            "chronic sore throat",
            "ear wax buildup causing hearing loss",
        ],
        "department": "ENT",
        "urgency": "LOW",
        "conditions": [],
    },
}

# ─────────────────────────────────────────────
# PATIENT DEMOGRAPHICS
# ─────────────────────────────────────────────

PATIENT_NAMES = {
    "M": [
        "Raju Kumar", "Vikram Singh", "Arun Patel", "Ramesh Nair", "Suresh Reddy",
        "Harish Gupta", "Nitin Sharma", "Balaji Krishnan", "Arjun Desai", "Manoj Rao",
    ],
    "F": [
        "Priya Sharma", "Kavita Desai", "Sneha Patel", "Anjali Singh", "Divya Kumar",
        "Radha Krishnan", "Meena Nair", "Pooja Gupta", "Reema Reddy", "Sunita Rao",
    ],
}

LANGUAGES = ["english", "hindi", "tamil", "kannada", "malayalam", "gujarati"]
BLOOD_GROUPS = ["A+", "A-", "B+", "B-", "O+", "O-", "AB+", "AB-"]

# ─────────────────────────────────────────────
# SCENARIO DATACLASS
# ─────────────────────────────────────────────

@dataclass
class PatientScenario:
    """Single synthetic patient scenario for simulation."""
    
    scenario_id: str
    patient_name: str
    phone: str
    age: int
    gender: Literal["M", "F"]
    language: str
    blood_group: str
    patient_type: Literal["new", "returning"]  # new vs returning
    complaint_category: str  # key from COMPLAINT_TEMPLATES
    complaint_text: str  # full complaint text
    urgency_level: Literal["LOW", "MEDIUM", "HIGH"]
    required_department: str
    chronic_conditions: List[str]
    time_preference: Optional[str]  # "morning", "evening", None
    timestamp: datetime


# ─────────────────────────────────────────────
# GENERATORS
# ─────────────────────────────────────────────

def generate_random_patient(
    patient_type: Literal["new", "returning"] = "new",
    seed: Optional[int] = None,
) -> dict:
    """
    Generate a random patient profile.
    
    Args:
        patient_type: "new" or "returning"
        seed: optional random seed for reproducibility
        
    Returns:
        dict with patient demographics
    """
    if seed is not None:
        random.seed(seed)
    
    gender = random.choice(["M", "F"])
    phone_prefix = random.randint(9000000000, 9999999999)
    
    patient = {
        "name": random.choice(PATIENT_NAMES[gender]),
        "age": random.randint(5, 85),
        "gender": gender,
        "phone": str(phone_prefix),
        "language": random.choice(LANGUAGES),
        "blood_group": random.choice(BLOOD_GROUPS),
        "patient_type": patient_type,
        "is_returning": patient_type == "returning",
        "total_visits": random.randint(1, 20) if patient_type == "returning" else 0,
    }
    return patient


def generate_complaint_text(complaint_key: str) -> tuple[str, str, str]:
    """
    Generate complaint text from templates.
    
    Returns:
        (complaint_text, department, urgency_level)
    """
    template = COMPLAINT_TEMPLATES.get(complaint_key, COMPLAINT_TEMPLATES["checkup"])
    base = template["complaint"]
    variant = random.choice(template["variants"])
    complaint_text = f"{base} — {variant}"
    
    return complaint_text, template["department"], template["urgency"]


def generate_scenario_batch(
    count: int = 10,
    patient_types: Optional[List[str]] = None,
    complaint_categories: Optional[List[str]] = None,
) -> List[PatientScenario]:
    """
    Generate a batch of synthetic patient scenarios.
    
    Args:
        count: number of scenarios to generate
        patient_types: list of types to use, defaults to ["new", "returning"]
        complaint_categories: list of complaint keys, defaults to all
        
    Returns:
        List of PatientScenario objects
    """
    if patient_types is None:
        patient_types = ["new", "returning"]
    if complaint_categories is None:
        complaint_categories = list(COMPLAINT_TEMPLATES.keys())
    
    scenarios = []
    for i in range(count):
        # Random patient type
        ptype = random.choice(patient_types)
        patient_data = generate_random_patient(patient_type=ptype)
        
        # Random complaint
        complaint_key = random.choice(complaint_categories)
        complaint_text, department, urgency = generate_complaint_text(complaint_key)
        
        # Time preference
        time_pref = random.choice(["morning", "evening", None])
        
        scenario = PatientScenario(
            scenario_id=f"SIM_{i+1:05d}_{datetime.now().strftime('%Y%m%d_%H%M%S')}",
            patient_name=patient_data["name"],
            phone=patient_data["phone"],
            age=patient_data["age"],
            gender=patient_data["gender"],
            language=patient_data["language"],
            blood_group=patient_data["blood_group"],
            patient_type=ptype,
            complaint_category=complaint_key,
            complaint_text=complaint_text,
            urgency_level=urgency,
            required_department=department,
            chronic_conditions=COMPLAINT_TEMPLATES[complaint_key].get("conditions", []),
            time_preference=time_pref,
            timestamp=datetime.now(),
        )
        scenarios.append(scenario)
    
    return scenarios


def generate_scenario_weighted(
    count: int = 10,
    urgency_distribution: Optional[dict] = None,
) -> List[PatientScenario]:
    """
    Generate scenarios with weighted urgency distribution.
    Useful for stress testing specific scenarios.
    
    Args:
        count: total scenarios to generate
        urgency_distribution: dict like {"HIGH": 0.2, "MEDIUM": 0.3, "LOW": 0.5}
                            defaults to realistic distribution
                            
    Returns:
        List of PatientScenario objects with specified urgency weights
    """
    if urgency_distribution is None:
        # Realistic distribution: 10% urgent, 30% moderate, 60% routine
        urgency_distribution = {"HIGH": 0.1, "MEDIUM": 0.3, "LOW": 0.6}
    
    scenarios = []
    urgency_levels = list(urgency_distribution.keys())
    urgency_weights = list(urgency_distribution.values())
    
    for i in range(count):
        # Choose urgency by weight
        urgency = random.choices(urgency_levels, weights=urgency_weights)[0]
        
        # Find complaints matching this urgency
        matching_complaints = [
            k for k, v in COMPLAINT_TEMPLATES.items()
            if v.get("urgency") == urgency
        ]
        
        # Random patient
        ptype = random.choice(["new", "returning"])
        patient_data = generate_random_patient(patient_type=ptype)
        
        # Random complaint matching urgency
        complaint_key = random.choice(matching_complaints)
        complaint_text, department, _ = generate_complaint_text(complaint_key)
        
        scenario = PatientScenario(
            scenario_id=f"SIM_W{i+1:05d}",
            patient_name=patient_data["name"],
            phone=patient_data["phone"],
            age=patient_data["age"],
            gender=patient_data["gender"],
            language=patient_data["language"],
            blood_group=patient_data["blood_group"],
            patient_type=ptype,
            complaint_category=complaint_key,
            complaint_text=complaint_text,
            urgency_level=urgency,
            required_department=department,
            chronic_conditions=COMPLAINT_TEMPLATES[complaint_key].get("conditions", []),
            time_preference=random.choice(["morning", "evening", None]),
            timestamp=datetime.now(),
        )
        scenarios.append(scenario)
    
    return scenarios


# ─────────────────────────────────────────────
# TESTING & DEBUG
# ─────────────────────────────────────────────

if __name__ == "__main__":
    # Generate and print sample scenarios
    print("🏥 UAHIS Simulation — Sample Scenarios\n")
    
    print("=" * 70)
    print("Sample: 5 random scenarios")
    print("=" * 70)
    scenarios = generate_scenario_batch(count=5)
    for s in scenarios:
        print(f"\n📋 {s.scenario_id}")
        print(f"   👤 {s.patient_name} ({s.age}y, {s.gender}) | Type: {s.patient_type}")
        print(f"   📞 {s.phone} | 🗣 {s.language}")
        print(f"   🩺 {s.complaint_text}")
        print(f"   ⚠️  Urgency: {s.urgency_level} | Dept: {s.required_department}")
    
    print("\n" + "=" * 70)
    print("Sample: Weighted distribution (10% urgent, 30% moderate, 60% routine)")
    print("=" * 70)
    weighted = generate_scenario_weighted(count=10)
    urgency_counts = {}
    for s in weighted:
        urgency_counts[s.urgency_level] = urgency_counts.get(s.urgency_level, 0) + 1
    print(f"\nDistribution: {urgency_counts}")
    
    print("\n✅ Simulation module ready for use in test harness!")
