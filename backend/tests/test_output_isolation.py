"""Backend test runs must never delete a user's existing narration exports."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]


def _copy_fixture_project(tmp_path: Path) -> Path:
    project = tmp_path / "fixture-project"
    for folder in ("backend", "backend/app", "backend/tests"):
        path = project / folder
        path.mkdir(parents=True, exist_ok=True)
        (path / "__init__.py").touch()
    shutil.copy2(ROOT / "backend/app/config.py", project / "backend/app/config.py")
    shutil.copy2(ROOT / "backend/tests/conftest.py", project / "backend/tests/conftest.py")
    return project


def test_backend_fixture_preserves_preexisting_wavs(tmp_path):
    # Run the real fixture in a disposable imitation of the project. All
    # simulated user audio lives in this temporary tree, never in the real app.
    project = _copy_fixture_project(tmp_path)
    default = project / "data/output"
    configured = project / "custom-output"
    sentinels = []
    for root in (default, configured):
        for relative in ("narration.wav", "previews/voice.wav", "jobs/previous-job/final.wav"):
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"simulated-existing-user-audio")
            sentinels.append(path)

    (project / "backend/tests/test_probe.py").write_text(
        """
import os
from pathlib import Path
from backend.app.config import OUTPUT_DIR, PREVIEW_DIR, LONG_JOB_DIR

def test_writing_test_audio():
    assert OUTPUT_DIR == Path(os.environ["TTS_OUTPUT_DIR"]).resolve()
    assert OUTPUT_DIR != Path("data/output").resolve()
    assert OUTPUT_DIR != Path("custom-output").resolve()
    assert PREVIEW_DIR == OUTPUT_DIR / "previews"
    assert LONG_JOB_DIR == OUTPUT_DIR / "jobs"
    (OUTPUT_DIR / "test.wav").write_bytes(b"temporary test audio")
    (PREVIEW_DIR / "test-preview.wav").write_bytes(b"temporary preview")
    Path("probe-output-dir.txt").write_text(str(OUTPUT_DIR), encoding="utf-8")
""",
        encoding="utf-8",
    )
    env = {**os.environ, "PYTHONPATH": str(project), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
           "TTS_OUTPUT_DIR": str(configured)}
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-q", "backend/tests/test_probe.py"],
        cwd=project, env=env, capture_output=True, text=True, timeout=30,
    )
    for path in sentinels:
        assert path.is_file(), f"Existing narration was deleted: {path.relative_to(project)}"
        assert path.read_bytes() == b"simulated-existing-user-audio"
    assert proc.returncode == 0, proc.stdout + proc.stderr
    isolated = Path((project / "probe-output-dir.txt").read_text(encoding="utf-8"))
    assert not isolated.exists(), "Disposable test output should be cleaned"


def test_normal_runtime_output_path_still_defaults_to_project_and_accepts_override(tmp_path):
    project = _copy_fixture_project(tmp_path)
    env = {**os.environ, "PYTHONPATH": str(project)}
    env.pop("TTS_OUTPUT_DIR", None)
    code = (
        "import json; from backend.app.config import OUTPUT_DIR, PREVIEW_DIR, LONG_JOB_DIR; "
        "print(json.dumps(list(map(str,(OUTPUT_DIR,PREVIEW_DIR,LONG_JOB_DIR)))))"
    )
    for root, override in ((project / "data/output", None), (project / "custom-output", "custom-output")):
        if override:
            env["TTS_OUTPUT_DIR"] = override
        proc = subprocess.run([sys.executable, "-B", "-c", code], cwd=project, env=env,
                              capture_output=True, text=True, check=True, timeout=10)
        assert list(map(Path, json.loads(proc.stdout))) == [root, root / "previews", root / "jobs"]


def test_isolation_fails_closed_if_config_was_already_imported(tmp_path):
    project = _copy_fixture_project(tmp_path)
    existing = project / "data/output/narration.wav"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"existing narration")
    (project / "backend/tests/test_probe.py").write_text("def test_probe(): pass\n", encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(project), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    env.pop("TTS_OUTPUT_DIR", None)
    proc = subprocess.run(
        [sys.executable, "-B", "-c",
         "import backend.app.config; import pytest; raise SystemExit(pytest.main(['-q','backend/tests/test_probe.py']))"],
        cwd=project, env=env, capture_output=True, text=True, timeout=30,
    )
    assert proc.returncode != 0
    assert "TTS test output was not isolated" in proc.stdout + proc.stderr
    assert existing.read_bytes() == b"existing narration"
