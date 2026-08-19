"""
UAHIS Simulation Module
Synthetic patient scenarios and batch simulation engine for testing and training.
"""

from .scenarios import (
    PatientScenario,
    generate_random_patient,
    generate_scenario_batch,
    COMPLAINT_TEMPLATES,
)

__all__ = [
    "PatientScenario",
    "generate_random_patient",
    "generate_scenario_batch",
    "COMPLAINT_TEMPLATES",
]
