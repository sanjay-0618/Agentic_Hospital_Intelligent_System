"""
UAHIS Layer 1 — Test Runner
Tests all 4 key scenarios without needing a running API server.

Run: cd /path/to/uahis && python test_layer1.py
"""

import sys, os
sys.path.insert(0, os.path.dirname(__file__))

from layer1.db.models import create_tables, SessionLocal
from layer1.db.seed import seed
from layer1.agents.intake_agent import run_intake
from layer1.agents.scheduling_service import (
    check_patient_history, get_available_slots,
    find_next_free_dates, register_patient
)
from datetime import datetime

# Check for skip_interactive flag
SKIP_INTERACTIVE = "--skip-interactive" in sys.argv


def print_section(title):
    print(f"\n{'═'*60}")
    print(f"  {title}")
    print(f"{'═'*60}")

def print_result(result: dict):
    print(f"\n🧑 Patient: {result.get('patient_name') or 'Unknown'}")
    p = result.get('patient', result)
    print(f"   Returning: {p.get('is_returning')} | Visits: {p.get('total_visits')} | Type: {p.get('visit_type')}")
    if p.get('chronic_conditions'):
        print(f"   Known conditions: {', '.join(p.get('chronic_conditions', []))}")
    t = result.get('triage', result)
    print(f"\n🩺 Complaint: {t.get('chief_complaint')}")
    print(f"   Urgency: {t.get('urgency_level')} | Dept: {t.get('required_department')}")
    s = result.get('scheduling', result)
    print(f"\n📅 Doctor: {s.get('doctor_name') or result.get('selected_doctor_name')}")
    print(f"   Fully booked: {s.get('slot_fully_booked', result.get('slot_fully_booked'))}")
    if s.get('selected_date'):
        print(f"   Slot: {s.get('selected_date')} at {s.get('selected_time')}")
    if s.get('suggested_dates'):
        print(f"   Suggested alternatives: {len(s.get('suggested_dates'))} dates")
        for d in s['suggested_dates'][:3]:
            print(f"     • {d['day_name']} — {d['free_slot_count']} slots (earliest {d['earliest_slot']})")
    b = result.get('booking') or {}
    if b and b.get('success'):
        print(f"\n✅ Booked! Appt ID: {b.get('appointment_id')} | Fee: ₹{b.get('consultation_fee')}")
    print(f"\n💬 {result.get('message') or result.get('final_message')}")


def main():
    print("🏥 UAHIS Layer 1 — Full Test Suite")
    print(f"📅 {datetime.now().strftime('%A, %d %b %Y %H:%M')}")

    # Clean start - remove existing database
    import os
    db_path = "uahis_layer1.db"
    if os.path.exists(db_path):
        os.remove(db_path)
        print("🗑️  Removed existing database for clean test run.")

    # Setup
    create_tables()
    seed()
    db = SessionLocal()

    # ── TEST 1: Returning patient, urgent complaint ──────────────────
    print_section("TEST 1: Returning patient with urgent complaint")
    result = run_intake(
        db=db,
        raw_input="I'm having severe chest pain radiating to my left arm since this morning. I've been here before for cardiac checkup.",
        phone="9876543211",  # Rajan Pillai — returning cardiac patient
    )
    print_result(result)

    # ── TEST 2: New patient, routine checkup ─────────────────────────
    print_section("TEST 2: New patient, routine appointment")
    # Register them first
    p = register_patient(db, name="Meena Nair", age=29, gender="F", phone="9999000001", language="tamil")
    result = run_intake(
        db=db,
        raw_input="என் குழந்தைக்கு இரண்டு நாட்களாக காய்ச்சல் இருக்கிறது. Appointment வேணும்.",  # Tamil: My child has fever for 2 days
        phone="9999000001",
        patient_name="Meena Nair",
    )
    print_result(result)

    # ── TEST 3: Returning patient, follow-up ─────────────────────────
    print_section("TEST 3: Returning patient — follow-up visit")
    result = run_intake(
        db=db,
        raw_input="I need a follow-up for my diabetes checkup. My last visit was with Dr Priya. Morning slot preferred.",
        phone="9876543210",  # Kavitha Selvaraj — returning diabetic patient
    )
    print_result(result)

    # ── TEST 4: Check direct availability APIs ───────────────────────
    print_section("TEST 4: Direct availability check APIs")
    from sqlalchemy.orm import Session
    from layer1.db.models import Doctor as DocModel
    first_doc = db.query(DocModel).first()
    if first_doc:
        today = datetime.now().strftime("%Y-%m-%d")
        slots = get_available_slots(db, first_doc.doctor_id, today)
        print(f"\n📋 {first_doc.name} — {first_doc.specialization}")
        print(f"   Free slots today ({today}): {len(slots)}")
        if slots:
            print(f"   First slot: {slots[0]['time']}, Last: {slots[-1]['time']}")

        alt_dates = find_next_free_dates(db, first_doc.doctor_id, today, max_suggestions=3)
        print(f"\n   Next available dates ({len(alt_dates)}):")
        for d in alt_dates:
            print(f"   • {d['day_name']} — {d['free_slot_count']} slots")

    # ── TEST 5: Audit log ────────────────────────────────────────────
    print_section("TEST 5: Audit trail")
    from layer1.db.models import AuditLog
    logs = db.query(AuditLog).order_by(AuditLog.timestamp.desc()).limit(8).all()
    print(f"\n📝 Last {len(logs)} audit entries:")
    for l in logs:
        print(f"   [{l.timestamp.strftime('%H:%M:%S')}] {l.agent_name} | {l.action_type} | patient={l.patient_id}")

    db.close()

    # ── TEST 6: Patient Appointment Interface ────────────────────────
    print_section("TEST 6: Patient Appointment Interface")
    if SKIP_INTERACTIVE:
        print("\n⏭️  Skipping interactive patient appointment interface (--skip-interactive flag used)")
    else:
        print("\n🖥️  Starting interactive patient appointment booking...")
        print("💡 This will run the patient_appointment.py interface")
        print("💡 For testing, you can simulate inputs or skip this section")
        print("💡 Press Ctrl+C to skip if you don't want to interact now")

        try:
            # Import and run the patient appointment interface
            from patient_appointment import main as run_patient_appointment
            run_patient_appointment()
        except KeyboardInterrupt:
            print("\n⏭️  Skipped patient appointment interface test.")
        except Exception as e:
            print(f"\n❌ Error in patient appointment interface: {e}")

    print(f"\n{'═'*60}")
    print("  ✅ All tests complete.")
    print(f"{'═'*60}\n")


if __name__ == "__main__":
    main()
