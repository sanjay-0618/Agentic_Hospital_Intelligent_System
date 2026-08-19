"""
UAHIS Patient Appointment CLI

Run this file to enter patient details, choose a doctor based on availability,
book an appointment, and update the same SQLite database used by Layer 1.

Usage:
    python patient_appointment.py
"""

import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(__file__))

from layer1.db.models import create_tables, SessionLocal, Patient
from layer1.agents.scheduling_service import (
    check_patient_history,
    find_doctor,
    get_available_slots,
    find_next_free_dates,
    book_appointment,
    register_patient,
)


def prompt_text(label: str, required: bool = True) -> str:
    while True:
        value = input(f"{label}: ").strip()
        if value or not required:
            return value
        print("Please enter a value.")


def prompt_choice(label: str, choices: list[str]) -> str:
    choices_str = "/".join(choices)
    while True:
        value = input(f"{label} ({choices_str}): ").strip().lower()
        if value in choices:
            return value
        print(f"Choose one of: {choices_str}")


def prompt_date(label: str) -> str:
    while True:
        value = input(f"{label} (YYYY-MM-DD): ").strip()
        try:
            # Parse and reformat to ensure consistent format
            parsed = datetime.strptime(value, "%Y-%m-%d")
            formatted_date = parsed.strftime("%Y-%m-%d")

            # Check if date is not in the past
            today = datetime.now().date()
            if parsed.date() < today:
                print("Date cannot be in the past. Please choose a future date.")
                continue

            return formatted_date
        except ValueError:
            print("Date must be in YYYY-MM-DD format (e.g., 2026-05-15).")


def choose_doctor(db):
    print("\nDoctor search")
    department = prompt_text("Enter department filter (or leave empty for all)", required=False)
    specialization = prompt_text("Enter specialization filter (or leave empty)", required=False)
    doctors = find_doctor(db, department=department or None, specialization=specialization or None)

    if not doctors:
        print("No doctors found for that filter. Showing all active doctors instead.")
        doctors = find_doctor(db)

    if not doctors:
        print("No active doctors exist in the database.")
        return None

    print("\nAvailable doctors:")
    for idx, d in enumerate(doctors, start=1):
        print(f"  [{idx}] {d['name']} — {d['specialization']} / {d['department']} | Fee: ₹{d['consultation_fee']}")

    while True:
        selection = input("Choose doctor number: ").strip()
        if not selection.isdigit():
            print("Enter a number from the list.")
            continue
        idx = int(selection)
        if 1 <= idx <= len(doctors):
            return doctors[idx - 1]
        print("Invalid selection.")


def choose_slot(db, doctor_id: str, date: str):
    slots = get_available_slots(db, doctor_id, date)
    if slots:
        print(f"\nAvailable slots for {date}:")
        for idx, s in enumerate(slots, start=1):
            print(f"  [{idx}] {s['time']} (slot_id={s['slot_id']})")
        while True:
            choice = input("Choose slot number: ").strip()
            if not choice.isdigit():
                print("Enter a number from the list.")
                continue
            choice_idx = int(choice)
            if 1 <= choice_idx <= len(slots):
                return slots[choice_idx - 1]
            print("Invalid selection.")
    else:
        print(f"No free slots for this doctor on {date}.")
        suggestions = find_next_free_dates(db, doctor_id, date)
        if suggestions:
            print("Next available dates:")
            for idx, sug in enumerate(suggestions, start=1):
                print(f"  [{idx}] {sug['day_name']} — {sug['free_slot_count']} slots, earliest {sug['earliest_slot']}")
            while True:
                use_sug = input("Would you like to choose one of these dates? (y/n): ").strip().lower()
                if use_sug in ["y", "n"]:
                    break
                print("Enter y or n.")
            if use_sug == "y":
                while True:
                    idx = input("Choose suggestion number: ").strip()
                    if not idx.isdigit():
                        print("Enter a number.")
                        continue
                    idx = int(idx)
                    if 1 <= idx <= len(suggestions):
                        return choose_slot(db, doctor_id, suggestions[idx - 1]["date"])
                    print("Invalid selection.")
        return None


def register_new_patient(db):
    print("\nRegistering new patient")
    name = prompt_text("Full name")
    age = None
    while age is None:
        value = prompt_text("Age")
        if value.isdigit() and int(value) > 0:
            age = int(value)
        else:
            print("Enter a valid age.")
    gender = prompt_choice("Gender", ["m", "f"]).upper()
    phone = prompt_text("Phone number")
    language = prompt_text("Preferred language", required=False) or "english"
    blood_group = prompt_text("Blood group", required=False) or None
    allergies = prompt_text("Known allergies (comma-separated)", required=False) or None
    conditions = prompt_text("Chronic conditions (comma-separated)", required=False) or None
    abha_id = prompt_text("ABHA ID (optional)", required=False) or None

    patient = register_patient(
        db,
        name=name,
        age=age,
        gender=gender,
        phone=phone,
        language=language,
        blood_group=blood_group,
        known_allergies=allergies,
        chronic_conditions=conditions,
        abha_id=abha_id,
    )
    print(f"Registered patient {patient.name} with ID {patient.patient_id}.")
    return patient


def get_or_register_patient(db):
    print("\nPatient details")
    is_returning = prompt_choice("Are you an existing patient?", ["y", "n"]) == "y"
    patient = None

    if is_returning:
        phone = prompt_text("Enter your registered phone number")
        history = check_patient_history(db, phone=phone)
        if history["found"]:
            print(f"Found patient {history['name']} — {history['total_visits']} prior visits.")
            patient = db.query(Patient).filter(Patient.patient_id == history["patient_id"]).first()
        else:
            print("No patient found with that phone number.")

    if not patient:
        patient = register_new_patient(db)

    return patient


def main():
    print("\nUAHIS Patient Appointment Booking")
    print("Run this script to book an appointment interactively and persist it to the database.")

    # Check if tables exist, create if needed
    try:
        create_tables()
    except Exception as e:
        print(f"Database tables already exist or error: {e}")

    db = SessionLocal()

    try:
        patient = get_or_register_patient(db)
        complaint = prompt_text("Chief complaint")
        urgency = prompt_choice("Urgency level", ["emergency", "urgent", "routine"])
        department = prompt_text("Preferred department", required=False) or "General Medicine"
        visit_type = "follow_up" if patient.is_returning else "new"

        selected_doctor = choose_doctor(db)
        if not selected_doctor:
            print("No doctor selected; exiting.")
            return

        appointment_date = prompt_date("Preferred appointment date")
        slot = choose_slot(db, selected_doctor["doctor_id"], appointment_date)
        if not slot:
            print("No available slot was selected.")
            # Allow user to try a different date
            while True:
                try_again = input("Would you like to try a different date? (y/n): ").strip().lower()
                if try_again == "y":
                    appointment_date = prompt_date("New appointment date")
                    slot = choose_slot(db, selected_doctor["doctor_id"], appointment_date)
                    if slot:
                        break
                elif try_again == "n":
                    print("Exiting appointment booking.")
                    return
                else:
                    print("Please enter y or n.")
            if not slot:
                print("No slot selected. Exiting.")
                return

        result = book_appointment(
            db=db,
            patient_id=patient.patient_id,
            doctor_id=selected_doctor["doctor_id"],
            slot_id=slot["slot_id"],
            chief_complaint=complaint,
            department=department,
            urgency_level=urgency,
            visit_type=visit_type,
            notes="Booked via patient_appointment.py",
        )

        if result["success"]:
            print("\n" + "=" * 60)
            print(result["confirmation_message"])
            print("=" * 60)
        else:
            print("\nBooking failed:", result.get("error"))
    finally:
        db.close()


if __name__ == "__main__":
    main()
