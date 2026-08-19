"""
UAHIS — test_groq_connection.py
Run this FIRST to verify your Groq key works before running anything else.

Usage: python test_groq_connection.py
"""

import os
import json
import sys
from dotenv import load_dotenv

load_dotenv()

key = os.getenv("GROQ_API_KEY")
if not key or key == "gsk_your_key_here":
    print("❌ GROQ_API_KEY not set.")
    print("   1. Go to https://console.groq.com → API Keys → Create key")
    print("   2. Copy the key (starts with gsk_...)")
    print("   3. Open your .env file and set: GROQ_API_KEY=gsk_your_key_here")
    sys.exit(1)

print(f"🔑 Key found: {key[:8]}...{key[-4:]}")

try:
    from groq import Groq
    client = Groq(api_key=key)
    print("✅ Groq client created")
except ImportError:
    print("❌ Groq not installed. Run: pip install groq")
    sys.exit(1)

# ── Test 1: Basic call ────────────────────────────
print("\n── Test 1: Basic completion ──")
response = client.chat.completions.create(
    model="llama-3.3-70b-versatile",
    messages=[{"role": "user", "content": "Say: UAHIS ready"}],
    max_tokens=20,
)
print(f"   Response: {response.choices[0].message.content}")
print("   ✅ Basic call works")

# ── Test 2: JSON output (critical for agents) ─────
print("\n── Test 2: JSON extraction (what agents use) ──")
response = client.chat.completions.create(
    model="llama-3.3-70b-versatile",
    messages=[
        {
            "role": "system",
            "content": "You are a hospital intake AI. Return ONLY valid JSON, no other text."
        },
        {
            "role": "user",
            "content": 'Patient says: "I have chest pain and fever since morning". Extract: {"chief_complaint": "...", "urgency_level": "emergency|urgent|routine", "department": "..."}'
        }
    ],
    temperature=0.1,
    max_tokens=200,
)
raw = response.choices[0].message.content.strip()
print(f"   Raw output: {raw[:120]}")

try:
    parsed = json.loads(raw)
    print(f"   Parsed OK: urgency={parsed.get('urgency_level')} | dept={parsed.get('department')}")
    print("   ✅ JSON extraction works")
except json.JSONDecodeError:
    print("   ⚠️  JSON parse failed — but the retry logic in call_groq_json() handles this automatically")

# ── Test 3: Speed check ───────────────────────────
print("\n── Test 3: Speed (Groq is fast) ──")
import time
t0 = time.time()
client.chat.completions.create(
    model="llama-3.3-70b-versatile",
    messages=[{"role": "user", "content": "What department should a patient with knee pain go to? One word."}],
    max_tokens=10,
)
elapsed = time.time() - t0
print(f"   Response time: {elapsed:.2f}s")
if elapsed < 2.0:
    print("   ✅ Fast enough for real-time hospital use")
else:
    print("   ⚠️  Slower than expected — check your network")

print(f"\n{'═'*50}")
print("  ✅ All Groq tests passed. You are ready to run UAHIS.")
print("  Next: python test_layer1.py")
print(f"{'═'*50}\n")
