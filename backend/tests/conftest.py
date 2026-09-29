"""Shared test fixtures.

Cleans generated output (job WAVs + cached voice previews + long-job dirs)
before the test session so results are deterministic across repeated runs.
"""

import os
import shutil

os.environ.setdefault("TTS_DEVICE", "cuda")

import pytest  # noqa: E402

from backend.app.config import OUTPUT_DIR, PREVIEW_DIR, LONG_JOB_DIR  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def clean_outputs():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    LONG_JOB_DIR.mkdir(parents=True, exist_ok=True)
    for p in OUTPUT_DIR.iterdir():
        if p.is_file():
            p.unlink()
    for p in PREVIEW_DIR.iterdir():
        if p.is_file():
            p.unlink()
    for p in LONG_JOB_DIR.iterdir():
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.is_file():
            p.unlink()
    yield