"""
UAHIS — main.py  (ALL 7 LAYERS)
Run: python main.py
Docs: http://localhost:8000/docs
"""

import sys, os
sys.path.insert(0, os.path.dirname(__file__))

import uvicorn

# ── Layer 1 — base app (Patient Interaction) ──────────────────
from layer1.api.routes import app
from layer1.db.models import create_tables as create_layer1_tables, SessionLocal
from layer1.db.seed import seed as seed_layer1_data

# ── Layer 2 — Clinical Intelligence ───────────────────────────
from layer2.api.routes import router as l2_router
from layer2.db.models import create_layer2_tables

# ── Layer 3 — Emergency Triage (RL) ───────────────────────────
from layer3.api.routes import router as l3_router
from layer3.db.models import create_layer3_tables

# ── Layer 4 — Workflow Orchestration ──────────────────────────
from layer4.api.routes import router as l4_router
from layer4.db.models import create_layer4_tables
from layer4.agents.state_tracker import seed_hospital_state

# ── Layer 5 — Operations Optimization (RL) ────────────────────
from layer5.api.routes import router as l5_router
from layer5.db.models import create_layer5_tables, seed_beds

# ── Layer 6 — Compliance, Safety & Explainability ─────────────
from layer6.api.routes import router as l6_router
from layer6.db.models import create_layer6_tables

# ── Layer 7 — Federated Learning & Data Flywheel ──────────────
from layer7.api.routes import router as l7_router
from layer7.db.models import create_layer7_tables

# ── Mount all routers onto the base app ───────────────────────
app.include_router(l2_router)
app.include_router(l3_router)
app.include_router(l4_router)
app.include_router(l5_router)
app.include_router(l6_router)
app.include_router(l7_router)

# ── Create all DB tables (safe to call multiple times) ─────────
create_layer1_tables()
seed_layer1_data()
create_layer2_tables()
create_layer3_tables()
create_layer4_tables()
db = SessionLocal()
seed_hospital_state(db)
db.close()
create_layer5_tables()
seed_beds()
create_layer6_tables()
create_layer7_tables()

# ── App metadata ───────────────────────────────────────────────
app.title       = "UAHIS — Unified Agentic Hospital Intelligence System"
app.description = (
    "L1 Patient Interaction | "
    "L2 Clinical Intelligence | "
    "L3 Emergency Triage (RL) | "
    "L4 Workflow Orchestration | "
    "L5 Operations Optimization (RL) | "
    "L6 Compliance & Safety | "
    "L7 Federated Learning"
)
app.version = "7.0.0"

# ── Entry point ────────────────────────────────────────────────
if __name__ == "__main__":
    print("\n🏥  UAHIS — Unified Agentic Hospital Intelligence System")
    print("     Built for India | All 7 Layers Active\n")
    print("   L1  Patient Interaction       →  /intake  /patient  /doctor  /booking")
    print("   L2  Clinical Intelligence     →  /layer2/")
    print("   L3  Emergency Triage (RL)     →  /layer3/")
    print("   L4  Workflow Orchestration    →  /layer4/")
    print("   L5  Operations Optimization   →  /layer5/")
    print("   L6  Compliance & Safety       →  /layer6/")
    print("   L7  Federated Learning        →  /layer7/")
    print("\n   📍  http://localhost:8000")
    print("   📖  http://localhost:8000/docs\n")
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
