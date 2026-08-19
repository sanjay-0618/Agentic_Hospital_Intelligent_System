"""
UAHIS Layer 5 — RL Trainer
════════════════════════════
Trains 3 PPO policies using Stable-Baselines3:
  1. bed_ppo     → BedAllocationEnv
  2. staff_ppo   → StaffSchedulingEnv
  3. queue_ppo   → QueueOptimizationEnv

Usage:
  from layer5.rl.trainer import train_all, load_policies

Training takes ~2-3 minutes on CPU for all 3.
Models saved to: uahis/layer5/rl/models/

Phase 1 (now): Train on simulated data → save models
Phase 3:       Shadow mode — compare RL vs human decisions
Phase 4:       Live deployment with nightly retraining
"""

import os
import pickle
import numpy as np
from datetime import datetime

MODELS_DIR = os.path.join(os.path.dirname(__file__), "models")
os.makedirs(MODELS_DIR, exist_ok=True)


def train_all(timesteps: int = 30_000, verbose: int = 0) -> dict:
    """
    Trains all 3 RL agents.
    Returns dict of trained models.

    timesteps=30_000 → ~2 min on CPU, good enough for demo
    timesteps=200_000 → production quality, ~15 min
    """
    try:
        from stable_baselines3 import PPO, DQN
        from stable_baselines3.common.env_checker import check_env
        from layer5.rl.environments import (
            BedAllocationEnv, StaffSchedulingEnv, QueueOptimizationEnv
        )
    except ImportError:
        print("⚠️  stable-baselines3 not installed. Run: pip install stable-baselines3")
        return {}

    models = {}
    print(f"\n🤖 Layer 5 RL Training — {datetime.now().strftime('%H:%M:%S')}")
    print(f"   Timesteps per agent: {timesteps:,}")

    # ── Train Bed Allocation PPO ──────────────────────────────
    print("\n  [1/3] Training BedAllocationAgent (PPO)...")
    bed_env = BedAllocationEnv()
    bed_model = PPO(
        "MlpPolicy", bed_env,
        learning_rate=3e-4, n_steps=512, batch_size=64,
        n_epochs=10, gamma=0.99, verbose=verbose,
    )
    bed_model.learn(total_timesteps=timesteps)
    bed_model.save(os.path.join(MODELS_DIR, "bed_ppo"))
    models["bed"] = bed_model
    print(f"     ✅ BedAllocationAgent trained → models/bed_ppo.zip")

    # ── Train Staff Scheduling PPO ────────────────────────────
    print("\n  [2/3] Training StaffSchedulingAgent (PPO)...")
    staff_env = StaffSchedulingEnv()
    staff_model = PPO(
        "MlpPolicy", staff_env,
        learning_rate=3e-4, n_steps=512, batch_size=64,
        n_epochs=10, gamma=0.95, verbose=verbose,
    )
    staff_model.learn(total_timesteps=timesteps)
    staff_model.save(os.path.join(MODELS_DIR, "staff_ppo"))
    models["staff"] = staff_model
    print(f"     ✅ StaffSchedulingAgent trained → models/staff_ppo.zip")

    # ── Train Queue Optimization DQN ──────────────────────────
    print("\n  [3/3] Training QueueOptimizationAgent (DQN)...")
    queue_env = QueueOptimizationEnv()
    queue_model = DQN(
        "MlpPolicy", queue_env,
        learning_rate=1e-3, buffer_size=10_000,
        learning_starts=500, batch_size=64,
        tau=1.0, gamma=0.99, verbose=verbose,
    )
    queue_model.learn(total_timesteps=timesteps)
    queue_model.save(os.path.join(MODELS_DIR, "queue_dqn"))
    models["queue"] = queue_model
    print(f"     ✅ QueueOptimizationAgent trained → models/queue_dqn.zip")

    print(f"\n✅ All 3 agents trained. Models saved to: {MODELS_DIR}/")
    return models


def load_policies() -> dict:
    """
    Loads saved PPO/DQN models from disk.
    Returns empty dict if models not yet trained.
    """
    try:
        from stable_baselines3 import PPO, DQN
    except ImportError:
        return {}

    models = {}

    bed_path   = os.path.join(MODELS_DIR, "bed_ppo.zip")
    staff_path = os.path.join(MODELS_DIR, "staff_ppo.zip")
    queue_path = os.path.join(MODELS_DIR, "queue_dqn.zip")

    if os.path.exists(bed_path):
        from layer5.rl.environments import BedAllocationEnv
        models["bed"] = PPO.load(bed_path, env=BedAllocationEnv())

    if os.path.exists(staff_path):
        from layer5.rl.environments import StaffSchedulingEnv
        models["staff"] = PPO.load(staff_path, env=StaffSchedulingEnv())

    if os.path.exists(queue_path):
        from layer5.rl.environments import QueueOptimizationEnv
        models["queue"] = DQN.load(queue_path, env=QueueOptimizationEnv())

    return models


def predict_bed_ward(model, obs: np.ndarray) -> tuple:
    """
    Returns (ward_index, ward_name) for given observation.
    Falls back to rule-based if model not loaded.
    """
    WARDS = ["ICU", "HDU", "General", "ED", "Observation", "Hold"]
    if model is None:
        # Rule-based fallback
        urgency = obs[6]  # 0-1 normalized
        if urgency > 0.8:
            return 0, "ICU"
        elif urgency > 0.5:
            return 1, "HDU"
        else:
            return 2, "General"
    action, _ = model.predict(obs, deterministic=True)
    return int(action), WARDS[int(action)]


def predict_queue_reroute(model, obs: np.ndarray) -> tuple:
    """
    Returns (action_index, target_dept).
    Falls back to 0 (no reroute) if model not loaded.
    """
    DEPTS = ["No reroute", "General Medicine", "Cardiology",
             "Orthopaedics", "Paediatrics", "ENT", "Skin"]
    if model is None:
        return 0, "No reroute"
    action, _ = model.predict(obs, deterministic=True)
    idx = int(action)
    return idx, DEPTS[min(idx, len(DEPTS) - 1)]