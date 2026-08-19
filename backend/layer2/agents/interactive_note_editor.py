"""
UAHIS Layer 2 — Interactive Note Editor
════════════════════════════════════════════════════════════════
Interactive CLI for doctors to review, edit, and sign clinical notes.

Features:
  • Display generated SOAP note with metadata
  • Edit mode with multi-line support
  • Diff tracking (original vs edited)
  • Audit trail logging
  • Sign-off workflow
"""

import json
from datetime import datetime
from difflib import unified_diff
from sqlalchemy.orm import Session

from layer2.db.models import ClinicalNote
from layer1.db.models import new_id, AuditLog, Patient, Doctor


# ═════════════════════════════════════════════════════════════════════════════
# STYLING & FORMATTING
# ═════════════════════════════════════════════════════════════════════════════

COLORS = {
    "header": "\033[95m",
    "blue": "\033[94m",
    "cyan": "\033[96m",
    "green": "\033[92m",
    "yellow": "\033[93m",
    "red": "\033[91m",
    "bold": "\033[1m",
    "underline": "\033[4m",
    "reset": "\033[0m",
}


def box_line(width: int, char: str = "═") -> str:
    return char * width


def format_box(title: str, content: str, width: int = 80) -> str:
    lines = [
        f"\n{COLORS['cyan']}{box_line(width)}{COLORS['reset']}",
        f"{COLORS['cyan']}  {title}{COLORS['reset']}",
        f"{COLORS['cyan']}{box_line(width)}{COLORS['reset']}",
        content,
        f"{COLORS['cyan']}{box_line(width)}{COLORS['reset']}\n",
    ]
    return "\n".join(lines)


def format_metadata(patient_name: str, visit_id: str, doctor_name: str, 
                   timestamp: str, note_id: str) -> str:
    meta = f"""
{COLORS['bold']}Patient:{COLORS['reset']} {patient_name}
{COLORS['bold']}Visit ID:{COLORS['reset']} {visit_id}
{COLORS['bold']}Doctor:{COLORS['reset']} {doctor_name}
{COLORS['bold']}Timestamp:{COLORS['reset']} {timestamp}
{COLORS['bold']}Note ID:{COLORS['reset']} {note_id}
"""
    return meta


def format_soap_section(section_name: str, content: str, indent: int = 2) -> str:
    indent_str = " " * indent
    header = f"{COLORS['bold']}{COLORS['blue']}{section_name}:{COLORS['reset']}\n"
    lines = content.split('\n') if content else ["(empty)"]
    wrapped_lines = [indent_str + line for line in lines]
    return header + "\n".join(wrapped_lines)


def format_soap_display(soap: dict) -> str:
    sections = [
        ("S – SUBJECTIVE", soap.get("subjective", "(empty)")),
        ("O – OBJECTIVE", soap.get("objective", "(empty)")),
        ("A – ASSESSMENT", soap.get("assessment", "(empty)")),
        ("P – PLAN", soap.get("plan", "(empty)")),
    ]
    
    formatted = []
    for section_name, content in sections:
        formatted.append(format_soap_section(section_name, content))
        formatted.append("")
    
    return "\n".join(formatted)


def show_instructions() -> str:
    instr = f"""
{COLORS['yellow']}{COLORS['bold']}COMMANDS:{COLORS['reset']}
  {COLORS['green']}e{COLORS['reset']}  — Edit note sections
  {COLORS['green']}s{COLORS['reset']}  — Sign the note
  {COLORS['green']}q{COLORS['reset']}  — Quit without saving
  {COLORS['green']}d{COLORS['reset']}  — Show diff (original vs current)
  {COLORS['green']}h{COLORS['reset']}  — Show this help
"""
    return instr


def compute_diff(original: str, current: str) -> str:
    orig_lines = original.split('\n')
    curr_lines = current.split('\n')
    
    diff = list(unified_diff(orig_lines, curr_lines, lineterm='', 
                             fromfile='Original', tofile='Current'))
    
    if not diff:
        return "  No changes"
    
    colored_diff = []
    for line in diff:
        if line.startswith('---') or line.startswith('+++'):
            colored_diff.append(f"{COLORS['cyan']}{line}{COLORS['reset']}")
        elif line.startswith('-'):
            colored_diff.append(f"{COLORS['red']}{line}{COLORS['reset']}")
        elif line.startswith('+'):
            colored_diff.append(f"{COLORS['green']}{line}{COLORS['reset']}")
        else:
            colored_diff.append(line)
    
    return '\n'.join(colored_diff)


# ═════════════════════════════════════════════════════════════════════════════
# INTERACTIVE EDITOR CLASS
# ═════════════════════════════════════════════════════════════════════════════

class InteractiveNoteEditor:
    """Interactive CLI editor for clinical notes."""
    
    def __init__(self, db: Session, note: ClinicalNote, patient: Patient, 
                 doctor: Doctor, appointment_id: str):
        self.db = db
        self.note = note
        self.patient = patient
        self.doctor = doctor
        self.appointment_id = appointment_id
        
        self.original_soap = {
            "subjective": note.subjective or "",
            "objective": note.objective or "",
            "assessment": note.assessment or "",
            "plan": note.plan or "",
        }
        
        self.current_soap = self.original_soap.copy()
        self.doctor_comments = ""
        self.is_signed = False
        self.changes_made = False
        
    def display_note(self):
        timestamp = (self.note.created_at.strftime("%Y-%m-%d %H:%M:%S") 
                    if self.note.created_at else "N/A")
        
        metadata = format_metadata(
            patient_name=self.patient.name if self.patient else "Unknown",
            visit_id=self.appointment_id,
            doctor_name=self.doctor.name if self.doctor else "Unknown",
            timestamp=timestamp,
            note_id=self.note.note_id
        )
        
        soap_display = format_soap_display(self.current_soap)
        
        print(format_box("CLINICAL NOTE REVIEW", metadata + soap_display))
        print(show_instructions())
    
    def prompt_edit_section(self, section: str) -> str:
        print(f"\n{COLORS['bold']}Editing {section.upper()}{COLORS['reset']}")
        print(f"{COLORS['yellow']}Current content:{COLORS['reset']}")
        print(self.current_soap[section])
        print(f"{COLORS['yellow']}Enter new content (type END on new line to finish):{COLORS['reset']}")
        
        lines = []
        try:
            while True:
                line = input()
                if line.strip().upper() == "END":
                    break
                lines.append(line)
        except EOFError:
            pass
        
        new_content = '\n'.join(lines).strip()
        
        if new_content and new_content != self.current_soap[section]:
            self.current_soap[section] = new_content
            self.changes_made = True
            print(f"{COLORS['green']}✓ {section.upper()} updated{COLORS['reset']}")
        else:
            print(f"{COLORS['yellow']}~ No changes made{COLORS['reset']}")
        
        return new_content
    
    def interactive_edit_mode(self):
        while True:
            print(f"\n{COLORS['bold']}{COLORS['cyan']}EDIT MODE{COLORS['reset']}")
            print("Which section to edit?")
            print("  1 — Subjective (S)")
            print("  2 — Objective (O)")
            print("  3 — Assessment (A)")
            print("  4 — Plan (P)")
            print("  5 — All sections")
            print("  0 — Back to review")
            
            choice = input(f"\n{COLORS['green']}Enter choice (0-5):{COLORS['reset']} ").strip()
            
            if choice == "0":
                break
            elif choice == "1":
                self.prompt_edit_section("subjective")
            elif choice == "2":
                self.prompt_edit_section("objective")
            elif choice == "3":
                self.prompt_edit_section("assessment")
            elif choice == "4":
                self.prompt_edit_section("plan")
            elif choice == "5":
                for sec in ["subjective", "objective", "assessment", "plan"]:
                    self.prompt_edit_section(sec)
            else:
                print(f"{COLORS['red']}Invalid choice{COLORS['reset']}")
            
            print(format_box("UPDATED CLINICAL NOTE", format_soap_display(self.current_soap)))
    
    def show_diff(self):
        print(format_box("DIFF: ORIGINAL vs CURRENT", 
                        compute_diff(
                            json.dumps(self.original_soap, indent=2),
                            json.dumps(self.current_soap, indent=2)
                        )))
    
    def capture_comments(self):
        print(f"\n{COLORS['bold']}Doctor Comments:{COLORS['reset']}")
        print("(Optional — press Enter twice to finish)")
        
        lines = []
        empty_count = 0
        try:
            while True:
                line = input()
                if not line:
                    empty_count += 1
                    if empty_count >= 2:
                        break
                else:
                    empty_count = 0
                    lines.append(line)
        except EOFError:
            pass
        
        self.doctor_comments = '\n'.join(lines).strip()
        if self.doctor_comments:
            print(f"{COLORS['green']}✓ Comments recorded{COLORS['reset']}")
    
    def confirm_sign(self) -> bool:
        print(f"\n{COLORS['bold']}{COLORS['yellow']}SIGN CONFIRMATION{COLORS['reset']}")
        
        if self.changes_made:
            print(f"{COLORS['cyan']}Changes detected:{COLORS['reset']}")
            for key in self.original_soap:
                if self.original_soap[key] != self.current_soap[key]:
                    print(f"  • {key.upper()}")
        else:
            print(f"{COLORS['cyan']}No changes from original{COLORS['reset']}")
        
        print(f"\n{COLORS['yellow']}Are you sure you want to sign this note? (y/N):{COLORS['reset']} ", end='')
        response = input().strip().lower()
        
        return response == 'y'
    
    def save_signed_note(self) -> dict:
        self.note.subjective = self.current_soap.get("subjective", "")
        self.note.objective = self.current_soap.get("objective", "")
        self.note.assessment = self.current_soap.get("assessment", "")
        self.note.plan = self.current_soap.get("plan", "")
        
        self.note.doctor_signed = True
        self.note.status = "signed"
        self.note.signed_at = datetime.utcnow()
        self.note.doctor_comments = self.doctor_comments
        
        if self.changes_made:
            self.note.status = "edited_by_doctor"
        
        self.db.add(self.note)
        
        self.db.add(AuditLog(
            log_id=new_id(),
            agent_name="InteractiveNoteEditor",
            patient_id=self.note.patient_id,
            action_type="note_signed_by_doctor",
            input_summary=f"note_id={self.note.note_id}",
            output_summary=(
                f"Status: {self.note.status} | "
                f"Changes: {self.changes_made} | "
                f"Comments: {bool(self.doctor_comments)}"
            ),
        ))
        
        self.db.commit()
        self.is_signed = True
        
        return {
            "success": True,
            "note_id": self.note.note_id,
            "status": self.note.status,
            "signed_at": self.note.signed_at.isoformat() if self.note.signed_at else None,
            "changes_made": self.changes_made,
            "comments": self.doctor_comments,
        }
    
    def run_interactive_session(self) -> dict:
        while True:
            self.display_note()
            
            cmd = input(f"\n{COLORS['green']}Command (e/s/q/d/h):{COLORS['reset']} ").strip().lower()
            
            if cmd == 'e':
                self.interactive_edit_mode()
                self.display_note()
            
            elif cmd == 's':
                self.capture_comments()
                if self.confirm_sign():
                    result = self.save_signed_note()
                    print(format_box("✓ NOTE SIGNED", 
                          f"{COLORS['green']}Note signed successfully!\n"
                          f"Status: {result['status']}\n"
                          f"Timestamp: {result['signed_at']}{COLORS['reset']}"))
                    return result
                else:
                    print(f"{COLORS['yellow']}Sign cancelled{COLORS['reset']}")
            
            elif cmd == 'q':
                confirm = input(f"{COLORS['red']}Quit without saving? (y/N):{COLORS['reset']} ").strip().lower()
                if confirm == 'y':
                    print(f"{COLORS['red']}Session cancelled. Note remains in DRAFT status.{COLORS['reset']}")
                    return {
                        "success": False,
                        "reason": "User cancelled",
                        "note_id": self.note.note_id,
                    }
            
            elif cmd == 'd':
                self.show_diff()
            
            elif cmd == 'h':
                print(show_instructions())
            
            else:
                print(f"{COLORS['red']}Unknown command. Type 'h' for help.{COLORS['reset']}")


# ═════════════════════════════════════════════════════════════════════════════
# PUBLIC API
# ═════════════════════════════════════════════════════════════════════════════

def open_interactive_note_editor(db: Session, note_id: str) -> dict:
    """
    Open interactive editor for a draft clinical note.
    
    Args:
        db: SQLAlchemy session
        note_id: ID of the draft note to edit/sign
    
    Returns:
        dict with signing result or cancellation
    """
    note = db.query(ClinicalNote).filter(ClinicalNote.note_id == note_id).first()
    if not note:
        return {
            "success": False,
            "error": f"Note {note_id} not found"
        }
    
    if note.doctor_signed:
        return {
            "success": False,
            "error": "Note is already signed"
        }
    
    patient = db.query(Patient).filter(Patient.patient_id == note.patient_id).first()
    doctor = db.query(Doctor).filter(Doctor.doctor_id == note.doctor_id).first() if note.doctor_id else None
    
    editor = InteractiveNoteEditor(
        db=db,
        note=note,
        patient=patient,
        doctor=doctor,
        appointment_id=note.appointment_id or "N/A"
    )
    
    return editor.run_interactive_session()