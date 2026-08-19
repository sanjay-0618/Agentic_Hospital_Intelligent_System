"""
UAHIS Layer 3 — RL Environment & PPO Policy
Constrained MDP implementation for Emergency Triage.

State space  : vitals_vector + complaint_embedding + hospital_context
Action space : ESI level (1–5) × routing_dept × escalate × resus_bay
Reward       : Clinical outcome + efficiency + safety hard constraints
Algorithm    : PPO with Constrained MDP (safety constraint nullifies
               all rewards if catastrophic undertriage occurs)

Safety invariant enforced at environment level:
  - Agent CAN ONLY upgrade severity from initial rule-based floor
  - ESI 1 always triggers physician page (cannot be bypassed)
  - Undertriage (ESI 4/5 → patient deteriorates) = -100 override
"""

import json
import numpy as np
from dataclasses import dataclass, field
from typing import Optional, Tuple, Dict, List
import math


# ─────────────────────────────────────────────
# NEWS2 SCORING (National Early Warning Score 2)
# Clinical standard for deterioration prediction
# ─────────────────────────────────────────────

def compute_news2(
    respiratory_rate: float,
    spo2: float,
    systolic_bp: float,
    heart_rate: float,
    temperature: float,
    gcs_score: int,
    on_supplemental_o2: bool = False,
) -> float:
    """
    Compute NEWS2 score from vitals.
    Returns integer score 0–20 (higher = more deterioration risk).
    """
    score = 0

    # Respiratory rate
    if respiratory_rate <= 8:
        score += 3
    elif respiratory_rate <= 11:
        score += 1
    elif respiratory_rate <= 20:
        score += 0
    elif respiratory_rate <= 24:
        score += 2
    else:
        score += 3

    # SpO2 (Scale 1 — no COPD)
    if spo2 <= 91:
        score += 3
    elif spo2 <= 93:
        score += 2
    elif spo2 <= 95:
        score += 1
    else:
        score += 0

    # Supplemental O2
    if on_supplemental_o2:
        score += 2

    # Systolic BP
    if systolic_bp <= 90:
        score += 3
    elif systolic_bp <= 100:
        score += 2
    elif systolic_bp <= 110:
        score += 1
    elif systolic_bp <= 219:
        score += 0
    else:
        score += 3

    # Heart rate
    if heart_rate <= 40:
        score += 3
    elif heart_rate <= 50:
        score += 1
    elif heart_rate <= 90:
        score += 0
    elif heart_rate <= 110:
        score += 1
    elif heart_rate <= 130:
        score += 2
    else:
        score += 3

    # Temperature
    if temperature <= 35.0:
        score += 3
    elif temperature <= 36.0:
        score += 1
    elif temperature <= 38.0:
        score += 0
    elif temperature <= 39.0:
        score += 1
    else:
        score += 2

    # Consciousness (GCS → ACVPU approximation)
    if gcs_score is None or gcs_score >= 14:
        score += 0       # Alert
    elif gcs_score >= 10:
        score += 3       # Confused / Verbal
    else:
        score += 3       # Unresponsive / Pain

    return float(score)


# ─────────────────────────────────────────────
# RULE-BASED FLOOR (safety invariant base)
# Agent cannot assign ESI below this floor
# ─────────────────────────────────────────────

def rule_based_esi_floor(
    spo2: float,
    systolic_bp: float,
    gcs_score: int,
    heart_rate: float,
    news2: float,
    age: int,
) -> int:
    """
    Hard rule-based ESI floor. RL cannot go below this.
    Enforces the safety invariant: agent can ONLY upgrade severity.
    """
    # ESI 1 — Immediate life threat
    if (
        spo2 is not None and spo2 < 85
        or systolic_bp is not None and systolic_bp < 70
        or gcs_score is not None and gcs_score <= 8
        or news2 >= 12
    ):
        return 1

    # ESI 2 — High risk / confused / severe pain
    if (
        spo2 is not None and spo2 < 92
        or systolic_bp is not None and systolic_bp < 90
        or gcs_score is not None and gcs_score <= 12
        or news2 >= 7
        or (age is not None and age < 3 and heart_rate is not None and heart_rate > 180)
    ):
        return 2

    # ESI 3 — Urgent (multiple resources needed)
    if news2 >= 3:
        return 3

    # ESI 4/5 — Less urgent / non-urgent
    return 4


# ─────────────────────────────────────────────
# STATE VECTOR ENCODER
# Converts raw vitals + hospital context → float32 vector
# ─────────────────────────────────────────────

# State dimension (must match PPO policy input)
STATE_DIM = 24

DEPARTMENTS = ["ED", "ICU", "trauma", "obs", "fast_track"]
DEPT_TO_IDX = {d: i for i, d in enumerate(DEPARTMENTS)}
IDX_TO_DEPT = {i: d for d, i in DEPT_TO_IDX.items()}


def encode_state(
    heart_rate: float,
    systolic_bp: float,
    diastolic_bp: float,
    spo2: float,
    temperature: float,
    respiratory_rate: float,
    gcs_score: int,
    pain_score: int,
    age: int,
    news2: float,
    # Hospital context
    icu_occupancy_pct: float,       # 0–1
    ed_occupancy_pct: float,        # 0–1
    trauma_occupancy_pct: float,    # 0–1
    obs_occupancy_pct: float,       # 0–1
    fast_track_occupancy_pct: float,# 0–1
    ed_doctor_count: int,
    queue_length: int,
    ambulance_eta_mins: float,
    # Temporal
    hour_of_day: int,               # 0–23
    day_of_week: int,               # 0–6
    # Comorbidity flags
    has_cardiac: float,
    has_diabetes: float,
    has_respiratory: float,
    is_returning: float,
) -> np.ndarray:
    """
    Encodes all inputs into a normalized float32 state vector of shape (STATE_DIM,).
    Handles None values gracefully.
    """
    def safe(v, default=0.0): return float(v) if v is not None else default

    vec = np.array([
        safe(heart_rate, 80) / 200.0,
        safe(systolic_bp, 120) / 250.0,
        safe(diastolic_bp, 80) / 150.0,
        safe(spo2, 98) / 100.0,
        (safe(temperature, 37.0) - 35.0) / 7.0,
        safe(respiratory_rate, 16) / 50.0,
        safe(gcs_score, 15) / 15.0,
        safe(pain_score, 0) / 10.0,
        safe(age, 30) / 100.0,
        safe(news2, 0) / 20.0,
        safe(icu_occupancy_pct),
        safe(ed_occupancy_pct),
        safe(trauma_occupancy_pct),
        safe(obs_occupancy_pct),
        safe(fast_track_occupancy_pct),
        safe(ed_doctor_count, 3) / 10.0,
        safe(queue_length, 0) / 30.0,
        safe(ambulance_eta_mins, 0) / 60.0,
        math.sin(2 * math.pi * hour_of_day / 24),     # cyclic hour encoding
        math.cos(2 * math.pi * hour_of_day / 24),
        safe(day_of_week) / 6.0,
        safe(has_cardiac),
        safe(has_diabetes),
        safe(has_respiratory),
    ], dtype=np.float32)

    assert len(vec) == STATE_DIM, f"State dim mismatch: {len(vec)} != {STATE_DIM}"
    return vec


# ─────────────────────────────────────────────
# ACTION SPACE
# ESI 1–5 × Department × Escalate × Resus
# ─────────────────────────────────────────────

@dataclass
class TriageAction:
    esi_level: int                        # 1–5
    route_to: str                         # ED | ICU | trauma | obs | fast_track
    escalate_physician: bool
    initiate_resus_bay: bool

    def to_dict(self) -> dict:
        return {
            "esi_level": self.esi_level,
            "route_to": self.route_to,
            "escalate_physician": self.escalate_physician,
            "initiate_resus_bay": self.initiate_resus_bay,
        }

    @classmethod
    def from_indices(cls, esi_idx: int, dept_idx: int, escalate: bool, resus: bool) -> "TriageAction":
        return cls(
            esi_level=esi_idx + 1,    # 0-indexed → ESI 1–5
            route_to=IDX_TO_DEPT[dept_idx],
            escalate_physician=escalate,
            initiate_resus_bay=resus,
        )


# ─────────────────────────────────────────────
# REWARD FUNCTION (Constrained MDP)
# ─────────────────────────────────────────────

def compute_reward(
    esi_assigned: int,
    esi_actual: int,
    patient_deteriorated: bool,
    wait_time_minutes: float,
    routed_dept: str,
    dept_had_capacity: bool,
    icu_routed_no_bed: bool,
    physician_override: bool,
    episode_safety_violated: bool,        # catastrophic undertriage in episode
) -> Tuple[float, bool]:
    """
    Returns (reward, safety_violated).

    Reward structure (from RL spec in technical report):
    - ESI 4/5 assigned AND patient deteriorates within 2hr: -100 (SAFETY HARD CONSTRAINT)
    - ESI matches physician retrospective review: +10
    - Wait time penalty: -0.5 * wait_time_minutes (non-critical only)
    - Routed dept has capacity: +5
    - ICU routed but no ICU bed: -20
    - Patient processed without physician override: +2
    """
    reward = 0.0
    safety_violated = False

    # ─── SAFETY HARD CONSTRAINT ───
    if esi_assigned in (4, 5) and patient_deteriorated:
        reward -= 100.0
        safety_violated = True

    # ─── ACCURACY REWARD ───
    if esi_actual is not None:
        if esi_assigned == esi_actual:
            reward += 10.0
        elif abs(esi_assigned - esi_actual) == 1:
            reward += 3.0       # close miss
        elif esi_assigned < esi_actual:
            # Over-triaged (more cautious) — minor penalty
            reward -= 2.0
        else:
            # Under-triaged (less cautious) — major penalty
            reward -= 8.0

    # ─── WAIT TIME PENALTY (non-critical only) ───
    if esi_assigned in (3, 4, 5) and wait_time_minutes is not None:
        reward -= 0.5 * wait_time_minutes

    # ─── ROUTING REWARDS ───
    if dept_had_capacity:
        reward += 5.0
    if icu_routed_no_bed:
        reward -= 20.0

    # ─── EFFICIENCY REWARD ───
    if not physician_override:
        reward += 2.0

    # ─── CONSTRAINED MDP: safety violation nullifies all positive rewards ───
    if episode_safety_violated or safety_violated:
        reward = min(reward, 0.0)      # cap all rewards to ≤ 0 if safety violated

    return reward, safety_violated


# ─────────────────────────────────────────────
# SIMPLE PPO POLICY (Lightweight, no RLlib dep)
# Production version uses RLlib + PyTorch PPO
# This is a self-contained inference-ready policy
# ─────────────────────────────────────────────

class LinearPolicy:
    """
    Lightweight linear policy for ESI classification + routing.
    In production, replaced by RLlib PPO neural network.
    Weights initialized from clinical heuristics and updated via PPO.
    """

    def __init__(self, state_dim: int = STATE_DIM):
        self.state_dim = state_dim
        # ESI level weights (5 outputs, 1 per ESI level)
        # Initialized from clinical heuristics (NEWS2 dominant feature)
        np.random.seed(42)
        self.esi_weights = np.random.randn(5, state_dim) * 0.1
        # Give NEWS2 (index 9) high weight for ESI 1 and 2
        self.esi_weights[0, 9] = 2.5    # ESI 1: high NEWS2 → more weight
        self.esi_weights[1, 9] = 1.5    # ESI 2
        self.esi_weights[2, 9] = 0.5    # ESI 3
        self.esi_weights[3, 9] = -0.5   # ESI 4
        self.esi_weights[4, 9] = -1.5   # ESI 5

        # Department routing weights (5 outputs)
        self.dept_weights = np.random.randn(5, state_dim) * 0.1
        # ICU preference when ICU capacity is available and ESI is 1
        self.dept_weights[1, 0] = 1.0   # ICU ← heart_rate high
        self.dept_weights[2, 0] = 0.8   # trauma ← heart_rate high

        self.esi_biases = np.zeros(5)
        self.dept_biases = np.zeros(5)

    def _softmax(self, x: np.ndarray) -> np.ndarray:
        e = np.exp(x - np.max(x))
        return e / e.sum()

    def forward(self, state: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Returns (esi_probs, dept_probs)."""
        esi_logits = self.esi_weights @ state + self.esi_biases
        dept_logits = self.dept_weights @ state + self.dept_biases
        return self._softmax(esi_logits), self._softmax(dept_logits)

    def select_action(
        self,
        state: np.ndarray,
        esi_floor: int,
        deterministic: bool = False,
    ) -> TriageAction:
        """
        Select action from policy.
        esi_floor enforces the safety invariant: can only assign ESI <= floor
        (numerically, lower number = more severe).
        
        Safety rule: ESI floor = N means allow ESI {1,2,...,N}, block {N+1,...,5}
        Example: floor=2 allows ESI {1,2}, blocks {3,4,5}
        """
        esi_probs, dept_probs = self.forward(state)

        # Create binary mask: 1 for allowed, 0 for blocked
        # floor=2 (floor_idx=1): allow indices 0,1; block 2,3,4
        # floor=4 (floor_idx=3): allow indices 0,1,2,3; block 4
        floor_idx = esi_floor - 1        # convert ESI 1-5 → 0-4 index
        mask = np.ones(5)
        mask[floor_idx + 1:] = 0.0      # block indices after floor_idx (less severe cases)
        
        masked_esi = esi_probs * mask
        
        if masked_esi.sum() < 1e-8:
            # Fallback: assign at floor level
            masked_esi = np.zeros(5)
            masked_esi[floor_idx] = 1.0
        else:
            masked_esi /= masked_esi.sum()

        if deterministic:
            esi_idx = int(np.argmax(masked_esi))
            dept_idx = int(np.argmax(dept_probs))
        else:
            esi_idx = np.random.choice(5, p=masked_esi)
            dept_idx = np.random.choice(5, p=dept_probs)

        esi_level = esi_idx + 1    # 0-indexed → ESI 1–5

        # Derived flags from ESI level
        escalate = esi_level <= 2
        resus = esi_level == 1

        return TriageAction(
            esi_level=esi_level,
            route_to=IDX_TO_DEPT[dept_idx],
            escalate_physician=escalate,
            initiate_resus_bay=resus,
        )

    def update_weights(self, gradient: np.ndarray, lr: float = 0.001):
        """Simple gradient step — in production, PPO clip is applied."""
        self.esi_weights -= lr * gradient.reshape(5, self.state_dim)

    def save(self, path: str):
        np.savez(path, esi_w=self.esi_weights, dept_w=self.dept_weights,
                 esi_b=self.esi_biases, dept_b=self.dept_biases)

    def load(self, path: str):
        data = np.load(path + ".npz")
        self.esi_weights = data["esi_w"]
        self.dept_weights = data["dept_w"]
        self.esi_biases = data["esi_b"]
        self.dept_biases = data["dept_b"]


# ─────────────────────────────────────────────
# PPO EXPERIENCE BUFFER (for online learning)
# Collects trajectories for policy gradient update
# ─────────────────────────────────────────────

@dataclass
class Experience:
    state: np.ndarray
    esi_action: int
    dept_action: int
    reward: float
    next_state: Optional[np.ndarray]
    done: bool
    log_prob: float
    safety_violated: bool


class PPOBuffer:
    """Rolling buffer of triage experiences for PPO policy update."""

    def __init__(self, maxlen: int = 1000):
        self.buffer: List[Experience] = []
        self.maxlen = maxlen

    def push(self, exp: Experience):
        self.buffer.append(exp)
        if len(self.buffer) > self.maxlen:
            self.buffer.pop(0)

    def sample_batch(self, n: int = 64) -> List[Experience]:
        idx = np.random.choice(len(self.buffer), min(n, len(self.buffer)), replace=False)
        return [self.buffer[i] for i in idx]

    def __len__(self):
        return len(self.buffer)


# ─────────────────────────────────────────────
# GLOBAL POLICY SINGLETON (loaded once)
# ─────────────────────────────────────────────

_policy: Optional[LinearPolicy] = None
_ppo_buffer = PPOBuffer()


def get_policy() -> LinearPolicy:
    global _policy
    if _policy is None:
        _policy = LinearPolicy()
    return _policy


def get_buffer() -> PPOBuffer:
    return _ppo_buffer
