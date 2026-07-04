"""Minimal FastAPI server for NukeProp."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_credentials, load_env
from app.nukeprop.engine import NukePropEngine

STATIC_DIR = Path(__file__).resolve().parent / "static"

engine = NukePropEngine()


@asynccontextmanager
async def lifespan(app: FastAPI):
    load_env()
    engine.credentials = get_credentials()
    await engine.start()
    yield
    await engine.stop()


app = FastAPI(title="NukeProp", version="0.1.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/state")
async def api_state():
    engine.credentials = get_credentials()
    return engine.state_payload()


@app.post("/api/activate")
async def api_activate():
    try:
        return await engine.activate()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/deactivate")
async def api_deactivate():
    return engine.deactivate()


@app.post("/api/safe-mode/off")
async def api_safe_mode_off():
    return engine.turn_off_safe_mode()
