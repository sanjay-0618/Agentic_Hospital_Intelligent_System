"""
UAHIS Layer 5 — RL Environments (Gymnasium)
════════════════════════════════════════════
Three separate Gymnasium environments, one per RL agent:

  BedAllocationEnv    → constrained bin-packing with time constraints
  StaffSchedulingEnv  → shift assignment to predicted demand
  QueueOptimizationEnv → real-time queue rebalancing

Each env reads from the SHARED hospital_state table (L4).
Reward signals feed back into the RL policy after outcomes.

Training:
  Phase 1 (now): train on simulated patient data (offline)
  Phase 3: shadow mode on live hospital
  Phase 4: full deployment with nightly policy updates

Uses: gymnasium, numpy, stable-baselines3
"""

import numpy as np
import gymnasium as gym
from gymnasium import spaces
from datetime import datetime, timedelta
import random


# ─────────────────────────────────────────────
# ENV 1: BED ALLOCATION
# ─────────────────────────────────────────────

class BedAllocationEnv(gym.Env):
    """
    State:
      bed_occupancy_matrix (by type: icu, hdu, general, ed, obs)
      patient_acuity_score  (0-10)
      urgency_level         (0=routine, 1=urgent, 2=emergency)
      esi_level             (1-5)
      predicted_discharge_hrs (how many beds freeing soon)
      incoming_queue_length
      time_of_day (0-23)
      day_of_week (0-6)

    Action:
      Discrete(6) — which ward to assign patient to:
        0=ICU, 1=HDU, 2=General, 3=ED, 4=Observation, 5=Hold(no bed)

    Reward:
      +5   bed assigned within 30 min of admission order
      -10  patient boarding in ED > 4 hours
      -50  ICU patient held in ED > 1 hour
      +2   successful step-down (ICU → ward)
      -3   per bed-hour wasted on held clean bed
      +1   predicted discharge accurate within 2hr window
      -100 SAFETY: emergency patient with no bed > 30 min
    """

    metadata = {"render_modes": ["human"]}

    # Ward type → index
    WARDS = ["ICU", "HDU", "General", "ED", "Observation", "Hold"]
    WARD_CAPACITY = {"ICU": 10, "HDU": 10, "General": 50, "ED": 15, "Observation": 15, "Hold": 999}

    def __init__(self, total_beds=100):
        super().__init__()
        self.total_beds = total_beds

        # Observation: [icu_occ%, hdu_occ%, gen_occ%, ed_occ%, obs_occ%,
        #               acuity, urgency, esi, discharge_slots, queue_len,
        #               hour/24, dow/6]
        self.observation_space = spaces.Box(
            low=np.zeros(12, dtype=np.float32),
            high=np.ones(12, dtype=np.float32),
            dtype=np.float32
        )
        self.action_space = spaces.Discrete(6)  # 0-5 = ward choice

        self._reset_state()

    def _reset_state(self):
        """Initialize simulated hospital state."""
        self.occupancy = {
            "ICU": random.randint(4, 9),
            "HDU": random.randint(3, 9),
            "General": random.randint(20, 45),
            "ED": random.randint(5, 14),
            "Observation": random.randint(3, 12),
        }
        self.queue_length    = random.randint(2, 15)
        self.current_patient = self._generate_patient()
        self.wait_time_mins  = 0.0
        self.step_count      = 0

    def _generate_patient(self) -> dict:
        urgency = random.choices([0, 1, 2], weights=[60, 25, 15])[0]
        esi     = {0: random.choice([4, 5]), 1: random.choice([2, 3]), 2: random.choice([1, 2])}[urgency]
        return {
            "acuity":  random.uniform(1, 10),
            "urgency": urgency,
            "esi":     esi,
            "age":     random.randint(5, 85),
        }

    def _get_obs(self) -> np.ndarray:
        cap = self.WARD_CAPACITY
        now = datetime.utcnow()
        return np.array([
            self.occupancy["ICU"]         / cap["ICU"],
            self.occupancy["HDU"]         / cap["HDU"],
            self.occupancy["General"]     / cap["General"],
            self.occupancy["ED"]          / cap["ED"],
            self.occupancy["Observation"] / cap["Observation"],
            self.current_patient["acuity"] / 10.0,
            self.current_patient["urgency"] / 2.0,
            (self.current_patient["esi"] - 1) / 4.0,
            random.randint(0, 5) / 10.0,  # predicted discharge slots in 2h
            min(self.queue_length, 20) / 20.0,
            now.hour / 23.0,
            now.weekday() / 6.0,
        ], dtype=np.float32)

    def reset(self, seed=None, options=None):
        super().reset(seed=seed)
        self._reset_state()
        return self._get_obs(), {}

    def step(self, action: int):
        ward    = self.WARDS[action]
        patient = self.current_patient
        urgency = patient["urgency"]
        esi     = patient["esi"]
        cap     = self.WARD_CAPACITY

        reward        = 0.0
        terminated    = False
        safety_violated = False

        # ── Safety hard constraint: ESI 1 CANNOT go to General/Obs/Hold ──
        if esi == 1 and ward in ("General", "Observation", "Hold"):
            reward -= 100.0
            safety_violated = True
            ward = "ICU"  # override

        ward_full = self.occupancy.get(ward, 0) >= cap.get(ward, 999)

        if ward == "Hold" or ward_full:
            self.wait_time_mins += 15
            if urgency == 2 and self.wait_time_mins > 30:
                reward -= 50.0   # emergency patient waiting too long
            elif urgency == 1 and self.wait_time_mins > 60:
                reward -= 10.0
            elif urgency == 0 and self.wait_time_mins > 240:
                reward -= 5.0
        else:
            # Valid assignment
            wait = self.wait_time_mins
            if wait <= 30:
                reward += 5.0
            elif wait <= 60:
                reward += 2.0
            else:
                reward -= 2.0

            # Appropriateness bonus
            if esi <= 2 and ward in ("ICU", "HDU"):
                reward += 3.0
            elif esi == 3 and ward in ("HDU", "ED"):
                reward += 2.0
            elif esi >= 4 and ward in ("General", "Observation"):
                reward += 2.0

            # Over-admission penalty (putting routine patients in ICU)
            if esi >= 4 and ward == "ICU":
                reward -= 5.0

            # Update occupancy
            self.occupancy[ward] = min(self.occupancy[ward] + 1, cap.get(ward, 999))
            self.queue_length = max(0, self.queue_length - 1)
            terminated = True

        self.step_count += 1
        if self.step_count >= 50:
            terminated = True

        self.current_patient = self._generate_patient()
        info = {
            "ward_assigned": ward, "wait_mins": self.wait_time_mins,
            "safety_violated": safety_violated, "esi": esi, "urgency": urgency
        }
        return self._get_obs(), reward, terminated, False, info


# ─────────────────────────────────────────────
# ENV 2: STAFF SCHEDULING
# ─────────────────────────────────────────────

class StaffSchedulingEnv(gym.Env):
    """
    State:
      predicted_demand per department (6 depts)
      current_staff_count per dept (6 depts)
      time_of_day, day_of_week
      avg_fatigue_score (0-1)
      surge_mode flag

    Action:
      MultiDiscrete([3, 3, 3, 3, 3, 3])
      For each of 6 departments: 0=reduce 1=keep 2=add one doctor

    Reward:
      +2   demand coverage > 90%
      -3   understaffed department (coverage < 70%)
      -5   critical dept (ED, ICU) understaffed
      -2   per fatigued doctor kept on shift (fatigue > 0.8)
      +1   efficient schedule (no overstaffing)
    """

    DEPARTMENTS = ["OPD", "ED", "ICU", "Cardiology", "Orthopaedics", "Paediatrics"]

    def __init__(self):
        super().__init__()
        # State: demand(6) + staff(6) + hour + dow + fatigue + surge = 16
        self.observation_space = spaces.Box(
            low=np.zeros(16, dtype=np.float32),
            high=np.ones(16, dtype=np.float32),
            dtype=np.float32
        )
        # For each dept: 0=reduce, 1=keep, 2=add
        self.action_space = spaces.MultiDiscrete([3] * 6)
        self._reset_state()

    def _reset_state(self):
        self.staff   = {d: random.randint(1, 4) for d in self.DEPARTMENTS}
        self.demand  = {d: random.randint(1, 8) for d in self.DEPARTMENTS}
        self.fatigue = {d: random.uniform(0.1, 0.9) for d in self.DEPARTMENTS}
        self.step_count = 0

    def _get_obs(self) -> np.ndarray:
        now = datetime.utcnow()
        max_demand = 10.0
        max_staff  = 6.0
        return np.array(
            [self.demand[d] / max_demand for d in self.DEPARTMENTS] +
            [self.staff[d] / max_staff   for d in self.DEPARTMENTS] +
            [now.hour / 23.0, now.weekday() / 6.0,
             np.mean(list(self.fatigue.values())),
             1.0 if self.demand.get("ED", 0) > 6 else 0.0],
            dtype=np.float32
        )

    def reset(self, seed=None, options=None):
        super().reset(seed=seed)
        self._reset_state()
        return self._get_obs(), {}

    def step(self, action):
        reward = 0.0
        for i, dept in enumerate(self.DEPARTMENTS):
            act = action[i]
            if act == 0:
                self.staff[dept] = max(1, self.staff[dept] - 1)
            elif act == 2:
                self.staff[dept] = min(6, self.staff[dept] + 1)

            coverage = self.staff[dept] / max(self.demand[dept], 1)
            if coverage >= 0.9:
                reward += 2.0
            elif coverage >= 0.7:
                reward += 0.5
            else:
                if dept in ("ED", "ICU"):
                    reward -= 5.0  # critical dept understaffed
                else:
                    reward -= 3.0

            if self.fatigue[dept] > 0.8 and act == 1:
                reward -= 2.0  # keeping exhausted doctor

            if coverage > 1.5:
                reward -= 1.0  # overstaffed

        self.step_count += 1
        terminated = self.step_count >= 20
        return self._get_obs(), reward, terminated, False, {}


# ─────────────────────────────────────────────
# ENV 3: QUEUE OPTIMIZATION
# ─────────────────────────────────────────────

class QueueOptimizationEnv(gym.Env):
    """
    State:
      queue_lengths per dept (6)
      doctors_available per dept (6)
      time_of_day, day_of_week

    Action:
      Discrete(7) — which department to reroute from overloaded OPD:
        0=no reroute, 1=OPD→GeneralMed, 2=OPD→Cardiology,
        3=OPD→Ortho, 4=OPD→Paeds, 5=OPD→ENT, 6=OPD→Skin

    Reward:
      +3   system-wide wait reduced by >10 mins
      +1   individual patient wait reduced
      -2   rerouted patient refused/did not accept
      -3   rerouting to already-full department
      -1   unnecessary reroute (queue was fine)
    """

    DEPARTMENTS = ["OPD", "General Medicine", "Cardiology", "Orthopaedics", "Paediatrics", "ENT"]

    def __init__(self):
        super().__init__()
        # State: queues(6) + doctors_available(6) + hour + dow = 14
        self.observation_space = spaces.Box(
            low=np.zeros(14, dtype=np.float32),
            high=np.ones(14, dtype=np.float32),
            dtype=np.float32
        )
        self.action_space = spaces.Discrete(7)
        self._reset_state()

    def _reset_state(self):
        self.queues   = {d: random.randint(0, 20) for d in self.DEPARTMENTS}
        self.doctors  = {d: random.randint(1, 4)  for d in self.DEPARTMENTS}
        self.step_count = 0

    def _get_obs(self) -> np.ndarray:
        now = datetime.utcnow()
        max_q = 25.0
        max_d = 5.0
        return np.array(
            [self.queues[d]  / max_q for d in self.DEPARTMENTS] +
            [self.doctors[d] / max_d for d in self.DEPARTMENTS] +
            [now.hour / 23.0, now.weekday() / 6.0],
            dtype=np.float32
        )

    def reset(self, seed=None, options=None):
        super().reset(seed=seed)
        self._reset_state()
        return self._get_obs(), {}

    def step(self, action: int):
        reward = 0.0
        system_wait_before = sum(
            q / max(self.doctors[d], 1) for d, q in self.queues.items()
        )

        if action == 0:
            # No reroute — slight penalty if OPD overloaded
            if self.queues["OPD"] > 10:
                reward -= 1.0
        else:
            target = self.DEPARTMENTS[min(action, len(self.DEPARTMENTS) - 1)]
            if target == "OPD":
                reward -= 0.5
            elif self.queues[target] < self.queues["OPD"] * 0.7:
                # Good reroute — target has space
                moved = min(3, self.queues["OPD"] // 3)
                self.queues["OPD"]    = max(0, self.queues["OPD"] - moved)
                self.queues[target]   = self.queues[target] + moved
                reward += 3.0
            elif self.queues[target] >= self.queues["OPD"]:
                # Rerouting to equally full dept
                reward -= 3.0
            else:
                moved = 1
                self.queues["OPD"]  = max(0, self.queues["OPD"] - moved)
                self.queues[target] = self.queues[target] + moved
                reward += 1.0

        system_wait_after = sum(
            q / max(self.doctors[d], 1) for d, q in self.queues.items()
        )
        if system_wait_after < system_wait_before - 5:
            reward += 3.0
        elif system_wait_after < system_wait_before:
            reward += 1.0

        self.step_count += 1
        terminated = self.step_count >= 30
        return self._get_obs(), reward, terminated, False, {
            "system_wait_before": system_wait_before,
            "system_wait_after": system_wait_after,
        }
