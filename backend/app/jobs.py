"""JobManager — queued, serialized GPU synthesis jobs (short + long).

Short jobs synthesize one text buffer into one WAV (unchanged behavior).
Long jobs (Step 7) chunk a script with the backend chunker and synthesize the
chunks one at a time on the *same* single worker thread, then concatenate the
chunk WAVs into one final 24 kHz mono PCM_16 file. GPU work is never
parallelized: one Kokoro pipeline, one worker, in flight at a time.
"""

import enum
import logging
import queue
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from backend.app.config import (
    OUTPUT_DIR,
    LONG_JOB_DIR,
    KEEP_CHUNKS,
    MAX_CHARS,
    MAX_SENTENCE_CHARS,
)
from backend.app.tts_service import TTSService
from backend.app.wav_concat import concat_wavs
from backend.engine.chunker import chunk_text

logger = logging.getLogger("tts")


class JobStatus(str, enum.Enum):
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class Job:
    job_id: str
    status: JobStatus = JobStatus.QUEUED
    request: dict = field(default_factory=dict)
    output_path: Optional[str] = None
    job_dir: Optional[str] = None
    chunks_dir: Optional[str] = None
    type: str = "short"  # "short" | "long"
    generation_s: Optional[float] = None
    duration_s: Optional[float] = None
    error: Optional[str] = None
    progress: Optional[float] = 0.0
    total_chunks: Optional[int] = None
    completed_chunks: Optional[int] = None
    current_chunk: Optional[int] = None
    cancel_requested: bool = False
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    completed_at: Optional[float] = None


class JobManager:
    def __init__(self, service: TTSService) -> None:
        self._service = service
        self._jobs: dict[str, Job] = {}
        self._queue: queue.Queue[str] = queue.Queue()
        self._lock = threading.Lock()
        t = threading.Thread(target=self._worker, daemon=True, name="tts-worker")
        t.start()
        logger.info("JobManager worker thread started.")

    def submit(
        self,
        text: str,
        voice: str,
        speed: float,
        output_path: Optional[Path] = None,
        is_long: bool = False,
    ) -> str:
        job_id = uuid.uuid4().hex
        if output_path is not None:
            job_type = "short"
            out = output_path
            job_dir = None
            chunks_dir = None
        elif is_long:
            job_type = "long"
            job_dir = LONG_JOB_DIR / job_id
            out = job_dir / "final.wav"
            chunks_dir = job_dir / "chunks"
        else:
            job_type = "short"
            out = OUTPUT_DIR / f"{job_id}.wav"
            job_dir = None
            chunks_dir = None
        job = Job(
            job_id=job_id,
            request={"text": text, "voice": voice, "speed": speed},
            output_path=str(out),
            job_dir=str(job_dir) if job_dir else None,
            chunks_dir=str(chunks_dir) if chunks_dir else None,
            type=job_type,
            progress=0.0,
        )
        with self._lock:
            self._jobs[job_id] = job
        self._queue.put(job_id)
        logger.info(
            "Job %s queued (type=%s, voice=%s, speed=%s).",
            job_id, job_type, voice, speed,
        )
        return job_id

    def get(self, job_id: str) -> Optional[Job]:
        with self._lock:
            return self._jobs.get(job_id)

    def cancel(self, job_id: str) -> Optional[Job]:
        """Request cooperative cancellation; returns the updated Job.

        No-op (returns the job unchanged) once a job reached a terminal state.
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if job.status in (JobStatus.QUEUED, JobStatus.PROCESSING):
                job.cancel_requested = True
                self._jobs[job_id] = job
            return job

    # ------------------------------------------------------------------
    # Worker loop
    # ------------------------------------------------------------------

    def _worker(self) -> None:
        while True:
            job_id = self._queue.get()
            with self._lock:
                job = self._jobs.get(job_id)
            if job is None:
                continue
            if job.cancel_requested:
                self._mark_cancelled(job)
                continue
            with self._lock:
                job.status = JobStatus.PROCESSING
                job.started_at = time.time()
                job.progress = 0.1
                self._jobs[job_id] = job
            logger.info(
                "Processing job %s  type=%s  voice=%s  speed=%s",
                job_id, job.type, job.request["voice"], job.request["speed"],
            )
            try:
                if job.type == "long":
                    self._run_long(job)
                else:
                    self._run_short(job)
            except Exception as exc:  # defensive: unexpected worker error
                logger.exception("Job %s crashed worker: %s", job_id, exc)
                self._fail(job, f"unexpected worker error: {exc}")

    def _run_short(self, job: Job) -> None:
        req = job.request
        result = self._service.synthesize(
            text=req["text"],
            voice=req["voice"],
            speed=req["speed"],
            output_path=Path(job.output_path),
        )
        with self._lock:
            job.generation_s = result["generation_s"]
            job.duration_s = result["duration_s"]
            job.status = JobStatus.COMPLETED
            job.progress = 1.0
            job.completed_at = time.time()
            self._jobs[job.job_id] = job
        logger.info(
            "Job %s completed  generation=%.3fs  duration=%.3fs  output=%s",
            job.job_id, result["generation_s"], result["duration_s"], job.output_path,
        )

    def _run_long(self, job: Job) -> None:
        req = job.request
        text, voice, speed = req["text"], req["voice"], req["speed"]
        chunks = chunk_text(text, max_chars=MAX_CHARS, max_sentence_chars=MAX_SENTENCE_CHARS)
        total = len(chunks)
        if total == 0:
            self._fail(job, "Script produced no chunks after normalization.")
            return
        chunks_dir = Path(job.chunks_dir)
        chunks_dir.mkdir(parents=True, exist_ok=True)
        with self._lock:
            job.total_chunks = total
            job.completed_chunks = 0
            job.current_chunk = 0
            job.progress = 0.0
            self._jobs[job.job_id] = job
        logger.info("Long job %s: %d chunks", job.job_id, total)

        generation_s = 0.0
        for idx, chunk in enumerate(chunks, start=1):
            if self._cancelled(job):
                return
            chunk_file = chunks_dir / f"{idx:04d}.wav"
            with self._lock:
                job.status = JobStatus.PROCESSING
                job.current_chunk = idx
                self._jobs[job.job_id] = job
            try:
                result = self._service.synthesize(
                    text=chunk.text,
                    voice=voice,
                    speed=speed,
                    output_path=chunk_file,
                )
            except Exception as exc:
                self._fail(job, f"chunk {idx}/{total} failed: {exc}", completed=idx - 1)
                return
            generation_s += result["generation_s"]
            logger.info(
                "Long job %s: chunk %d/%d synthesized (%.3fs, %.3fs audio)",
                job.job_id, idx, total, result["generation_s"], result["duration_s"],
            )
            with self._lock:
                job.generation_s = round(generation_s, 4)
                job.completed_chunks = idx
                job.progress = idx / total if total else 0.0
                self._jobs[job.job_id] = job

        if self._cancelled(job):
            return

        chunk_paths = sorted(chunks_dir.glob("*.wav"))
        if len(chunk_paths) != total:
            self._fail(
                job,
                f"expected {total} chunk files, found {len(chunk_paths)} — aborting.",
                completed=job.completed_chunks,
            )
            return

        try:
            final = Path(job.output_path)
            info = concat_wavs(chunk_paths, final)
        except Exception as exc:
            self._fail(job, f"audio concatenation failed: {exc}")
            return

        if self._cancelled(job):
            return

        if not KEEP_CHUNKS:
            shutil.rmtree(chunks_dir, ignore_errors=True)

        with self._lock:
            job.duration_s = info["duration_s"]
            job.generation_s = round(generation_s, 4)
            job.status = JobStatus.COMPLETED
            job.progress = 1.0
            job.completed_at = time.time()
            self._jobs[job.job_id] = job
        logger.info(
            "Long job %s completed  %d chunks  concat=%.3fs  audio=%.3fs  output=%s",
            job.job_id, total, info["duration_s"], generation_s, job.output_path,
        )

    # ------------------------------------------------------------------
    # Terminal transitions + cleanup
    # ------------------------------------------------------------------

    def _cancelled(self, job: Job) -> bool:
        """Return True and terminate the job if a cancel was requested."""
        if not job.cancel_requested:
            return False
        self._mark_cancelled(job)
        return True

    def _mark_cancelled(self, job: Job) -> None:
        with self._lock:
            job.status = JobStatus.CANCELLED
            job.completed_at = time.time()
            self._jobs[job.job_id] = job
        self._cleanup(job)
        logger.info("Job %s cancelled.", job.job_id)

    def _fail(self, job: Job, message: str, completed: Optional[int] = None) -> None:
        with self._lock:
            if completed is not None:
                job.completed_chunks = completed
            job.error = message
            job.status = JobStatus.FAILED
            job.completed_at = time.time()
            self._jobs[job.job_id] = job
        self._cleanup(job)
        logger.error("Job %s failed: %s", job.job_id, message)

    def _cleanup(self, job: Job) -> None:
        """Remove per-job artifacts on failure / cancellation."""
        if job.job_dir:
            shutil.rmtree(Path(job.job_dir), ignore_errors=True)