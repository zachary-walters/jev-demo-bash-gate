"""Async Jev client for the web playground.

The questions, prompt and gate policy live in the plugin (plugins/jev-gate/scripts/jev_gate.py)
so the playground and the Claude Code hook always classify commands identically.
"""

import os
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent / "plugins" / "jev-gate" / "scripts"))
from jev_gate import (
    ASK_AT,
    ASK_BLAST,
    BLOCK_AT,
    JEV_MODEL,
    JEV_URL,
    MIN_CONFIDENCE,
    QUESTIONS,
    build_state,
)

POLICY = {"block_at": BLOCK_AT, "min_confidence": MIN_CONFIDENCE, "ask_at": ASK_AT, "ask_blast": ASK_BLAST}


async def classify(command: str) -> dict:
    payload = {"model": JEV_MODEL, "state": build_state(command), "questions": QUESTIONS}
    headers = {"Authorization": f"Bearer {os.environ['VERCEL_AI_GATEWAY_API_KEY']}"}
    start = time.monotonic()
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(JEV_URL, json=payload, headers=headers)
        resp.raise_for_status()
        result = resp.json()
    result["elapsed_ms"] = round((time.monotonic() - start) * 1000)
    result["request"] = payload
    return result
