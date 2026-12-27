"""Path and settings configuration.

Kept dependency-free on purpose so it can be imported even before the
runtime stack (fastapi/torch) is installed.
"""

import os
from pathlib import Path

# Project root = one level above backend/
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# On-disk directories (future features reference these from here)
DATA_DIR = PROJECT_ROOT / "data"
MODELS_DIR = DATA_DIR / "models"         # downloaded/saved model weights
VOICES_DIR = DATA_DIR / "voices"         # cloned / curated voice files
# A per-process override supports disposable test outputs and optional custom
# export locations without relocating models or the rest of the data directory.
_output_override = os.environ.get("TTS_OUTPUT_DIR")
OUTPUT_DIR = (
    Path(_output_override).expanduser().resolve()
    if _output_override else DATA_DIR / "output"
)                                           # exported WAV + SRT/VTT/JSON
SCRIPTS_DIR = DATA_DIR / "scripts"       # long-form source scripts
PRONUNCIATION_DIR = DATA_DIR / "pronunciations"  # pronunciation dictionary

# Server
HOST = os.environ.get("TTS_HOST", "127.0.0.1")
PORT = int(os.environ.get("TTS_PORT", "8000"))

# Engine defaults
SAMPLE_RATE = 24000
DEVICE = os.environ.get("TTS_DEVICE", "cuda")  # "cuda" | "cpu"

# TTS model
REPO_ID = "hexgrad/Kokoro-82M"
LANG_CODE = "a"  # American English
DEFAULT_VOICE = "af_alloy"
KOKORO_VERSION = "0.9.4"

# Validation limits
MAX_TEXT_CHARS = 5000
MIN_SPEED = 0.5
MAX_SPEED = 2.0
SPEED_STEP = 0.05

# Long-script engine (Step 7)
# ---------------------------
# Above MAX_TEXT_CHARS a script must go through the long-script engine.
# MAX_CHARS is the conservative per-chunk cap for a single Kokoro request on
# the 6 GB RTX 4050 (far below what the model can technically handle, but safe
# for long single calls and keeps per-chunk latency low).
MAX_CHARS = 5000
# A sentence longer than this gets split at clause boundaries (comma/semicolon/
# colon) so narration chunks stay short enough for natural TTS prosody.
MAX_SENTENCE_CHARS = 1200
# Hard ceiling for a single long-script request (~35k words / ~3+ h of audio at
# 160 wpm). Still protects the server from unreasonable payloads.
MAX_LONG_TEXT_CHARS = 200_000
# Long-job output layout. Intermediate chunk WAVs live in a job-specific dir;
# the final concatenated WAV is jobs/<job_id>/final.wav.
LONG_JOB_DIR = OUTPUT_DIR / "jobs"
KEEP_CHUNKS = False  # keep intermediate chunk WAVs after success (debugging)

# Voice manifest cache (avoids hitting HF Hub on every startup)
VOICE_MANIFEST_PATH = MODELS_DIR / "voices.json"

# Voice preview
PREVIEW_TEXT = "This is a preview of this voice for historical narration."
PREVIEW_DIR = OUTPUT_DIR / "previews"


def ensure_dirs() -> None:
    """Create data directories if missing. Idempotent."""
    for d in (MODELS_DIR, VOICES_DIR, OUTPUT_DIR, SCRIPTS_DIR, PRONUNCIATION_DIR, PREVIEW_DIR, LONG_JOB_DIR):
        d.mkdir(parents=True, exist_ok=True)