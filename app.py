"""PoC: type a bash command, Jev classifies how dangerous / reversible it is."""

from pathlib import Path

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import jev

load_dotenv()

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="Jev Bash Gate")


class ClassifyRequest(BaseModel):
    command: str = Field(min_length=1, max_length=4000)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/policy")
def policy():
    return jev.POLICY


@app.post("/api/classify")
async def classify(req: ClassifyRequest):
    try:
        result = await jev.classify(req.command.strip())
    except httpx.HTTPStatusError as e:
        raise HTTPException(502, f"Jev returned {e.response.status_code}: {e.response.text[:500]}")
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Could not reach Jev: {e}")
    gateway = result.get("provider_metadata", {}).get("gateway", {})
    return {
        "command": req.command.strip(),
        "answers": result["answers"],
        "usage": result.get("usage", {}),
        "cost": gateway.get("cost"),
        "elapsed_ms": result["elapsed_ms"],
        "request": result["request"],
    }
