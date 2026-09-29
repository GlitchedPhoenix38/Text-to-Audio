import torch
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, field_validator
from pathlib import Path

from backend.app.runtime import service, jobs
from backend.app.config import (
    MIN_SPEED,
    MAX_SPEED,
    SPEED_STEP,
    OUTPUT_DIR,
    KOKORO_VERSION,
    PREVIEW_DIR,
    PREVIEW_TEXT,
    MAX_TEXT_CHARS,
    MAX_LONG_TEXT_CHARS,
    MAX_CHARS,
    MAX_SENTENCE_CHARS,
)
from backend.app.jobs import JobStatus

router = APIRouter(prefix="/api/tts", tags=["tts"])


def check_speed(v: float) -> float:
    if not (MIN_SPEED <= v <= MAX_SPEED):
        raise ValueError(f"Speed must be between {MIN_SPEED} and {MAX_SPEED}.")
    return v


class SynthesizeRequest(BaseModel):
    text: str
    voice: str = "af_alloy"
    speed: float = 1.0

    @field_validator("text")
    @classmethod
    def _clean_text(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Text must not be empty or whitespace-only.")
        return v

    @field_validator("speed")
    @classmethod
    def _check_speed(cls, v: float) -> float:
        return check_speed(v)


class SynthesizeLongRequest(BaseModel):
    text: str
    voice: str = "af_alloy"
    speed: float = 1.0

    @field_validator("text")
    @classmethod
    def _clean_text(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Text must not be empty or whitespace-only.")
        return v

    @field_validator("speed")
    @classmethod
    def _check_speed(cls, v: float) -> float:
        return check_speed(v)


class PreviewRequest(BaseModel):
    voice: str = "af_alloy"
    speed: float = 1.0

    @field_validator("speed")
    @classmethod
    def _check_speed(cls, v: float) -> float:
        return check_speed(v)


def _validate_request(text: str, voice: str, speed: float) -> None:
    try:
        service.validate(text, voice, speed)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _validate_voice_speed(voice: str, speed: float) -> None:
    try:
        service.validate_voice_speed(voice, speed)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ------------------------------------------------------------------
# Endpoints
# ------------------------------------------------------------------

@router.post("/synthesize", status_code=202)
def synthesize(req: SynthesizeRequest) -> dict:
    _validate_request(req.text, req.voice, req.speed)
    job_id = jobs.submit(text=req.text, voice=req.voice, speed=req.speed)
    return {"job_id": job_id}


@router.post("/synthesize-long", status_code=202)
def synthesize_long(req: SynthesizeLongRequest) -> dict:
    _validate_voice_speed(req.voice, req.speed)
    if len(req.text) > MAX_LONG_TEXT_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"Text exceeds maximum length of {MAX_LONG_TEXT_CHARS} characters.",
        )
    job_id = jobs.submit(
        text=req.text,
        voice=req.voice,
        speed=req.speed,
        is_long=True,
    )
    return {"job_id": job_id, "type": "long"}


@router.get("/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found.")
    progress = job.progress if job.progress is not None else 0.0
    return {
        "job_id": job.job_id,
        "type": job.type,
        "status": job.status.value,
        "progress": progress,
        "progress_percent": round(progress * 100, 1),
        "total_chunks": job.total_chunks,
        "completed_chunks": job.completed_chunks,
        "current_chunk": job.current_chunk,
        "output_path": job.output_path,
        "generation_s": job.generation_s,
        "duration_s": job.duration_s,
        "error": job.error,
        "voice": job.request.get("voice"),
        "speed": job.request.get("speed"),
        "created_at": job.created_at,
        "started_at": job.started_at,
        "completed_at": job.completed_at,
    }


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> dict:
    job = jobs.cancel(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found.")
    terminal = job.status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED)
    return {
        "job_id": job.job_id,
        "status": job.status.value,
        "cancel_requested": job.cancel_requested,
        "note": (
            f"Job already {job.status.value}."
            if terminal
            else "Cancellation requested; current chunk finishes before stopping."
        ),
    }


@router.get("/jobs/{job_id}/audio")
def audio_file(job_id: str):
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found.")
    if job.status != JobStatus.COMPLETED:
        raise HTTPException(status_code=409, detail=f"Job is {job.status.value}; audio not ready.")
    path = Path(job.output_path)
    if not path.exists():
        raise HTTPException(status_code=500, detail="Output file missing.")
    return FileResponse(str(path), media_type="audio/wav", filename=f"{job_id}.wav")


@router.get("/voices")
def list_voices() -> dict:
    voices = service.voice_metadata()
    return {"voices": voices, "count": len(voices)}


@router.post("/preview")
def create_preview(req: PreviewRequest) -> dict:
    try:
        service.validate(PREVIEW_TEXT, req.voice, req.speed)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    speed_key = f"{req.speed:.2f}"
    preview_path = PREVIEW_DIR / f"{req.voice}__{speed_key}.wav"
    audio_url = f"/api/tts/preview/{req.voice}/{speed_key}/audio"
    if preview_path.exists():
        return JSONResponse(
            status_code=200,
            content={
                "status": "cached",
                "voice": req.voice,
                "speed": req.speed,
                "job_id": None,
                "audio_url": audio_url,
            },
        )
    job_id = jobs.submit(
        text=PREVIEW_TEXT,
        voice=req.voice,
        speed=req.speed,
        output_path=preview_path,
    )
    return JSONResponse(
        status_code=202,
        content={
            "status": "queued",
            "voice": req.voice,
            "speed": req.speed,
            "job_id": job_id,
            "audio_url": audio_url,
        },
    )


@router.get("/preview/{voice_id}/{speed}/audio")
def preview_audio(voice_id: str, speed: float):
    speed_key = f"{speed:.2f}"
    path = PREVIEW_DIR / f"{voice_id}__{speed_key}.wav"
    if not path.exists():
        raise HTTPException(status_code=404, detail="Preview not generated yet.")
    return FileResponse(
        str(path), media_type="audio/wav", filename=f"preview_{voice_id}_{speed_key}.wav"
    )


@router.get("/status")
def engine_status() -> dict:
    gpu_name = None
    gpu_cc = None
    cuda_available = False
    if torch.cuda.is_available():
        cuda_available = True
        gpu_name = torch.cuda.get_device_name(0)
        cc = torch.cuda.get_device_capability(0)
        gpu_cc = f"{cc[0]}.{cc[1]}"
    return {
        "engine": "kokoro",
        "model": "hexgrad/Kokoro-82M",
        "kokoro_version": KOKORO_VERSION,
        "device": service.device,
        "cuda_available": cuda_available,
        "gpu_name": gpu_name,
        "gpu_compute_capability": gpu_cc,
        "loaded": service.loaded,
        "model_load_s": service.model_load_s,
        "voice_count": service.voice_count,
        "speed_min": MIN_SPEED,
        "speed_max": MAX_SPEED,
        "speed_step": SPEED_STEP,
        "max_text_chars": MAX_TEXT_CHARS,
        "max_long_text_chars": MAX_LONG_TEXT_CHARS,
        "max_chars": MAX_CHARS,
        "max_sentence_chars": MAX_SENTENCE_CHARS,
    }
