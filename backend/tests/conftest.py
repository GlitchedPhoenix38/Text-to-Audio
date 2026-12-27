"""Shared test fixtures: every run writes to a unique disposable directory.

Never clear data/output or a user's configured export directory. Establish the
temporary path before the application imports its configuration.
"""

import os
from pathlib import Path
import tempfile

import pytest

os.environ.setdefault("TTS_DEVICE", "cuda")
_TEST_OUTPUT = tempfile.TemporaryDirectory(prefix="text-to-audio-tests-", ignore_cleanup_errors=True)
_TEST_ROOT = Path(_TEST_OUTPUT.name).resolve()
os.environ["TTS_OUTPUT_DIR"] = str(_TEST_ROOT)

from backend.app.config import OUTPUT_DIR, PREVIEW_DIR, LONG_JOB_DIR  # noqa: E402

# Fail closed if a plugin or embedding runner imported config too early.
if OUTPUT_DIR.resolve() != _TEST_ROOT:
    raise RuntimeError("TTS test output was not isolated. Start pytest in a fresh process.")


@pytest.fixture(scope="session", autouse=True)
def isolated_outputs():
    for folder in (OUTPUT_DIR, PREVIEW_DIR, LONG_JOB_DIR):
        folder.mkdir(parents=True, exist_ok=True)
    yield
    # TemporaryDirectory owns this exact path, independent of app settings.
    _TEST_OUTPUT.cleanup()
