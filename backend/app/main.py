import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from backend.app.config import ensure_dirs, PORT
from backend.app.runtime import service, jobs  # noqa: F401 — forces early init
from backend.app.api.tts import router as tts_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("tts")

app = FastAPI(
    title="Text-to-Audio Studio",
    version="0.1.0",
    description="Local offline TTS narration backend. No cloud, no data leaves this machine.",
)

app.include_router(tts_router)


@app.on_event("startup")
def _startup() -> None:
    ensure_dirs()
    logger.info(
        "Server starting  device=%s  loaded=%s  voicS=%d",
        service.device, service.loaded, service.voice_count,
    )


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "engine": "not-loaded",
        "model": None,
        "device": None,
        "data_root": str(Path(__file__).resolve().parents[2] / "data"),
        "api_version": "0.1.0",
    }


_APP_ROOT = Path(__file__).resolve().parents[2]
_FRONTEND_DIR = _APP_ROOT / "frontend"
if _FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(_FRONTEND_DIR), html=True), name="frontend")