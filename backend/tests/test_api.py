import time
import wave
from pathlib import Path
from unittest import mock

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app  # noqa: E402
from backend.app.runtime import service, jobs  # noqa: E402
from backend.app.config import (  # noqa: E402
    MAX_CHARS,
    MAX_SENTENCE_CHARS,
    MAX_LONG_TEXT_CHARS,
    LONG_JOB_DIR,
)
from backend.app.wav_concat import read_wav_info  # noqa: E402
from backend.engine.chunker import chunk_text  # noqa: E402

client = TestClient(app, raise_server_exceptions=False)


class TestHealthEndpoint:
    def test_health_returns_200(self):
        r = client.get("/health")
        assert r.status_code == 200

    def test_health_body(self):
        data = client.get("/health").json()
        assert data["status"] == "ok"
        assert data["engine"] == "not-loaded"


class TestStatusEndpoint:
    def test_status_returns_200(self):
        r = client.get("/api/tts/status")
        assert r.status_code == 200

    def test_status_body(self):
        data = client.get("/api/tts/status").json()
        assert data["engine"] == "kokoro"
        assert "device" in data
        assert "cuda_available" in data


class TestVoicesEndpoint:
    def test_voices_returns_200(self):
        r = client.get("/api/tts/voices")
        assert r.status_code == 200

    def test_voices_body(self):
        data = client.get("/api/tts/voices").json()
        assert "voices" in data
        assert isinstance(data["voices"], list)
        ids = [v["id"] for v in data["voices"]]
        assert "af_alloy" in ids
        assert data["count"] == len(data["voices"])
        assert data["count"] > 0


class TestVoiceMetadata:
    def test_structured_fields(self):
        data = client.get("/api/tts/voices").json()
        for v in data["voices"]:
            for key in ("id", "name", "language", "language_label", "gender", "available"):
                assert key in v, f"missing {key} for {v}"

    def test_af_alloy_metadata(self):
        data = client.get("/api/tts/voices").json()
        voice = next(v for v in data["voices"] if v["id"] == "af_alloy")
        assert voice["language"] == "en-US"
        assert voice["language_label"] == "American English"
        assert voice["gender"] == "female"
        assert voice["available"] is True

    def test_am_adam_metadata(self):
        data = client.get("/api/tts/voices").json()
        voice = next(v for v in data["voices"] if v["id"] == "am_adam")
        assert voice["gender"] == "male"
        assert voice["language_label"] == "American English"

    def test_gender_only_female_male(self):
        data = client.get("/api/tts/voices").json()
        assert {v["gender"] for v in data["voices"]} <= {"female", "male"}


class TestPreview:
    def _get_or_make_preview(self, voice: str, speed: float = 1.0) -> dict:
        r = client.post("/api/tts/preview", json={"voice": voice, "speed": speed})
        assert r.status_code in (200, 202)
        body = r.json()
        if body["status"] == "queued":
            job_id = body["job_id"]
            for _ in range(90):
                j = client.get(f"/api/tts/jobs/{job_id}").json()
                if j["status"] in ("completed", "failed"):
                    break
                time.sleep(1)
            assert j["status"] == "completed", j
        return body

    def test_preview_returns_job_or_cache(self):
        body = self._get_or_make_preview("af_heart", 1.0)
        assert body["voice"] == "af_heart"
        assert body["speed"] == 1.0
        assert body["audio_url"] == "/api/tts/preview/af_heart/1.00/audio"

    def test_preview_audio_served(self):
        self._get_or_make_preview("af_nova", 0.9)
        r = client.get("/api/tts/preview/af_nova/0.90/audio")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("audio/wav")
        assert len(r.content) > 0

    def test_preview_cached_on_second_call(self):
        self._get_or_make_preview("am_echo", 1.0)
        r2 = client.post("/api/tts/preview", json={"voice": "am_echo", "speed": 1.0})
        assert r2.status_code == 200
        assert r2.json()["status"] == "cached"

    def test_preview_cache_differs_by_speed(self):
        self._get_or_make_preview("af_alloy", 0.9)
        r_fast = client.post("/api/tts/preview", json={"voice": "af_alloy", "speed": 1.1})
        assert r_fast.status_code == 202
        assert r_fast.json()["status"] == "queued"
        assert r_fast.json()["audio_url"] == "/api/tts/preview/af_alloy/1.10/audio"
        r_again = client.post("/api/tts/preview", json={"voice": "af_alloy", "speed": 0.9})
        assert r_again.status_code == 200
        assert r_again.json()["status"] == "cached"
        jid = r_fast.json()["job_id"]
        for _ in range(90):
            j = client.get(f"/api/tts/jobs/{jid}").json()
            if j["status"] in ("completed", "failed"):
                break
            time.sleep(1)
        assert j["status"] == "completed", j

    def test_preview_invalid_voice(self):
        r = client.post("/api/tts/preview", json={"voice": "no_such_voice", "speed": 1.0})
        assert r.status_code == 400

    def test_preview_invalid_speed_rejected(self):
        r = client.post("/api/tts/preview", json={"voice": "af_alloy", "speed": 0.1})
        assert r.status_code == 422

    def test_preview_audio_unknown(self):
        r = client.get("/api/tts/preview/no_such_voice/1.00/audio")
        assert r.status_code == 404
        r2 = client.get("/api/tts/preview/af_alloy/9.99/audio")
        assert r2.status_code == 404


class TestValidation:
    def test_empty_text(self):
        r = client.post("/api/tts/synthesize", json={"text": "", "voice": "af_alloy"})
        assert r.status_code == 422

    def test_whitespace_text(self):
        r = client.post("/api/tts/synthesize", json={"text": "   ", "voice": "af_alloy"})
        assert r.status_code == 422

    def test_invalid_voice(self):
        r = client.post("/api/tts/synthesize", json={"text": "Hello world.", "voice": "nonexistent_voice"})
        assert r.status_code == 400

    def test_invalid_speed_too_high(self):
        r = client.post("/api/tts/synthesize", json={"text": "Hello world.", "speed": 5.0})
        assert r.status_code == 422

    def test_invalid_speed_too_low(self):
        r = client.post("/api/tts/synthesize", json={"text": "Hello world.", "speed": 0.1})
        assert r.status_code == 422

    def test_speed_just_below_min_rejected(self):
        r = client.post("/api/tts/synthesize", json={"text": "Hello world.", "speed": 0.49})
        assert r.status_code == 422

    def test_speed_just_above_max_rejected(self):
        r = client.post("/api/tts/synthesize", json={"text": "Hello world.", "speed": 2.01})
        assert r.status_code == 422

    def test_speed_min_accepted(self):
        r = client.post("/api/tts/synthesize", json={"text": "Speed boundary.", "speed": 0.5})
        assert r.status_code == 202

    def test_speed_max_accepted(self):
        r = client.post("/api/tts/synthesize", json={"text": "Speed boundary.", "speed": 2.0})
        assert r.status_code == 202

    def test_status_exposes_speed_bounds(self):
        data = client.get("/api/tts/status").json()
        assert data["speed_min"] == 0.5
        assert data["speed_max"] == 2.0
        assert data["speed_step"] == 0.05


class TestSynthesis:
    @pytest.fixture(scope="class")
    def synthesis_result(self):
        r = client.post(
            "/api/tts/synthesize",
            json={"text": "Test synthesis job.", "voice": "af_alloy", "speed": 1.0},
        )
        assert r.status_code == 202
        job_id = r.json()["job_id"]
        for _ in range(90):
            r2 = client.get(f"/api/tts/jobs/{job_id}")
            assert r2.status_code == 200
            data = r2.json()
            if data["status"] in ("completed", "failed"):
                break
            time.sleep(1)
        return data

    def test_synthesis_completed(self, synthesis_result):
        assert synthesis_result["status"] == "completed"

    def test_job_has_output(self, synthesis_result):
        assert synthesis_result["output_path"] is not None
        assert synthesis_result["duration_s"] > 0

    def test_job_has_metadata(self, synthesis_result):
        assert synthesis_result["voice"] == "af_alloy"
        assert synthesis_result["speed"] == 1.0

    def test_audio_download(self, synthesis_result):
        job_id = synthesis_result["job_id"]
        r = client.get(f"/api/tts/jobs/{job_id}/audio")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("audio/wav")

    def test_audio_file_on_disk(self, synthesis_result):
        path = Path(synthesis_result["output_path"])
        assert path.exists()
        assert path.stat().st_size > 0

    def test_job_not_found(self):
        r = client.get("/api/tts/jobs/nonexistent123")
        assert r.status_code == 404

    def test_audio_not_ready(self):
        r = client.post(
            "/api/tts/synthesize",
            json={"text": "Quick.", "voice": "af_alloy"},
        )
        job_id = r.json()["job_id"]
        r2 = client.get(f"/api/tts/jobs/{job_id}/audio")
        if r2.status_code == 409:
            assert "not ready" in r2.json()["detail"]


def run_synthesis(text: str, voice: str, speed: float) -> dict:
    r = client.post("/api/tts/synthesize", json={"text": text, "voice": voice, "speed": speed})
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    for _ in range(90):
        data = client.get(f"/api/tts/jobs/{job_id}").json()
        if data["status"] in ("completed", "failed"):
            break
        time.sleep(1)
    assert data["status"] == "completed", data
    return data


class TestSpeedForwarded:
    def test_selected_speed_reaches_job(self):
        data = run_synthesis("Speed forwarding check.", "af_alloy", 0.75)
        assert data["speed"] == 0.75

    def test_custom_speed_reaches_job(self):
        data = run_synthesis("Speed forwarding check.", "af_alloy", 1.3)
        assert data["speed"] == 1.3


SPEED_TEXT = (
    "The river moved slowly through the valley, carrying the old bridge "
    "away grain by grain until only the pillars remained."
)


@pytest.fixture(scope="module")
def speed_durations():
    out = {}
    for s in (0.9, 1.0, 1.1):
        out[s] = run_synthesis(SPEED_TEXT, "af_alloy", s)["duration_s"]
    return out


class TestSpeedDuration:
    def test_duration_ordering(self, speed_durations):
        assert speed_durations[0.9] > speed_durations[1.0] > speed_durations[1.1]

    def test_duration_slow_ratio(self, speed_durations):
        ratio = speed_durations[0.9] / speed_durations[1.0]
        assert 1.02 < ratio < 1.25

    def test_duration_fast_ratio(self, speed_durations):
        ratio = speed_durations[1.1] / speed_durations[1.0]
        assert 0.80 < ratio < 0.98


# ======================================================================
# Step 7 — long-script engine
# ======================================================================


def build_long_script(min_chars: int) -> str:
    """A single paragraph of repeated short sentences longer than min_chars."""
    sentence = "The old harbor town woke slowly beneath a pale winter sky."
    count = (min_chars // (len(sentence) + 1)) + 2
    return " ".join([sentence] * count)


def wait_job(job_id: str, timeout_s: int = 180) -> dict:
    deadline = time.time() + timeout_s
    data = None
    while time.time() < deadline:
        data = client.get(f"/api/tts/jobs/{job_id}").json()
        if data["status"] in ("completed", "failed", "cancelled"):
            return data
        time.sleep(0.5)
    return data


@pytest.fixture(scope="module")
def long_script() -> str:
    return build_long_script(MAX_CHARS + 500)


@pytest.fixture(scope="module")
def long_submission(long_script):
    r = client.post(
        "/api/tts/synthesize-long",
        json={"text": long_script, "voice": "af_alloy", "speed": 1.0},
    )
    assert r.status_code == 202, r.text
    assert r.json()["type"] == "long"
    return r.json()["job_id"]


@pytest.fixture(scope="module")
def long_job(long_submission):
    return wait_job(long_submission)


class TestLongJobCreation:
    def test_returns_202_with_parent_job(self, long_submission):
        assert isinstance(long_submission, str) and len(long_submission) > 0

    def test_empty_text_rejected(self):
        r = client.post("/api/tts/synthesize-long", json={"text": "", "voice": "af_alloy"})
        assert r.status_code == 422

    def test_whitespace_text_rejected(self):
        r = client.post("/api/tts/synthesize-long", json={"text": "   ", "voice": "af_alloy"})
        assert r.status_code == 422

    def test_invalid_voice_rejected(self):
        r = client.post(
            "/api/tts/synthesize-long",
            json={"text": "A valid long-ish text.", "voice": "no_such_voice"},
        )
        assert r.status_code == 400

    def test_speed_out_of_range_rejected(self):
        r = client.post(
            "/api/tts/synthesize-long",
            json={"text": "A valid long-ish text.", "speed": 5.0},
        )
        assert r.status_code == 422

    def test_oversized_text_rejected(self):
        huge = "a " * (MAX_LONG_TEXT_CHARS // 2 + 10)
        r = client.post(
            "/api/tts/synthesize-long",
            json={"text": huge, "voice": "af_alloy"},
        )
        assert r.status_code == 400
        assert str(MAX_LONG_TEXT_CHARS) in r.json()["detail"]

    def test_short_route_reports_type_short(self):
        r = client.post("/api/tts/synthesize", json={"text": "Short job.", "voice": "af_alloy"})
        assert r.status_code == 202
        job_id = r.json()["job_id"]
        data = client.get(f"/api/tts/jobs/{job_id}").json()
        assert data["type"] == "short"
        assert data["total_chunks"] is None
        assert data["completed_chunks"] is None


class TestLongJobProgress:
    def test_job_completed(self, long_job):
        assert long_job["status"] == "completed", long_job

    def test_type_is_long(self, long_job):
        assert long_job["type"] == "long"

    def test_actually_multiple_chunks(self, long_job, long_script):
        expected = len(
            chunk_text(long_script, max_chars=MAX_CHARS, max_sentence_chars=MAX_SENTENCE_CHARS)
        )
        assert long_job["total_chunks"] == expected
        assert long_job["total_chunks"] >= 2

    def test_completed_chunks_match_total(self, long_job):
        assert long_job["completed_chunks"] == long_job["total_chunks"]

    def test_progress_reaches_one(self, long_job):
        assert long_job["progress"] == 1.0
        assert long_job["progress_percent"] == 100.0

    def test_duration_positive(self, long_job):
        assert long_job["duration_s"] > 0

    def test_generation_positive(self, long_job):
        assert long_job["generation_s"] > 0

    def test_settings_captured_in_job(self, long_job):
        assert long_job["voice"] == "af_alloy"
        assert long_job["speed"] == 1.0


class TestLongJobAudio:
    def test_audio_served(self, long_job):
        r = client.get(f"/api/tts/jobs/{long_job['job_id']}/audio")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("audio/wav")
        assert len(r.content) > 0

    def test_output_under_job_dir(self, long_job):
        path = Path(long_job["output_path"])
        assert path.name == "final.wav"
        assert path.parent.parent == LONG_JOB_DIR
        assert path.parent.name == long_job["job_id"]
        assert path.exists() and path.stat().st_size > 0

    def test_final_wav_is_24k_mono_pcm16(self, long_job):
        info = read_wav_info(Path(long_job["output_path"]))
        assert info["sample_rate"] == 24000
        assert info["channels"] == 1
        assert info["sample_width"] == 2
        assert info["frames"] > 0

    def test_intermediate_chunks_cleaned_on_success(self, long_job):
        chunks_dir = Path(long_job["output_path"]).parent / "chunks"
        assert not chunks_dir.exists()


def read_all_frames(path: Path) -> bytes:
    with wave.open(str(path), "rb") as w:
        return w.readframes(w.getnframes())


class TestLongJobChunkOrder:
    def test_final_is_ordered_concatenation_of_chunks(self, long_script):
        with mock.patch("backend.app.jobs.KEEP_CHUNKS", True):
            r = client.post(
                "/api/tts/synthesize-long",
                json={"text": long_script, "voice": "af_alloy", "speed": 1.0},
            )
            assert r.status_code == 202
            job_id = r.json()["job_id"]
            data = wait_job(job_id)

        assert data["status"] == "completed", data
        final = Path(data["output_path"])
        chunks_dir = final.parent / "chunks"
        chunk_files = sorted(chunks_dir.glob("*.wav"))
        assert len(chunk_files) == data["total_chunks"]
        assert [p.name for p in chunk_files] == [
            f"{i:04d}.wav" for i in range(1, data["total_chunks"] + 1)
        ]

        expected = b"".join(read_all_frames(p) for p in chunk_files)
        assert read_all_frames(final) == expected

        info = read_wav_info(final)
        assert info["frames"] * 2 == len(expected)


class TestLongJobCancellation:
    def test_cancel_multi_chunk_job(self):
        script = build_long_script(3 * MAX_CHARS)
        r = client.post(
            "/api/tts/synthesize-long",
            json={"text": script, "voice": "af_alloy", "speed": 1.0},
        )
        assert r.status_code == 202
        job_id = r.json()["job_id"]

        c = client.post(f"/api/tts/jobs/{job_id}/cancel")
        assert c.status_code == 200
        assert c.json()["job_id"] == job_id

        data = wait_job(job_id, timeout_s=180)
        assert data["status"] == "cancelled", data

        # A cancelled job must never serve audio and must not retain artifacts.
        audio = client.get(f"/api/tts/jobs/{job_id}/audio")
        assert audio.status_code == 409
        assert not (LONG_JOB_DIR / job_id).exists()

    def test_cancel_unknown_job_404(self):
        r = client.post("/api/tts/jobs/does_not_exist/cancel")
        assert r.status_code == 404

    def test_cancel_completed_job_is_noop(self, long_job):
        r = client.post(f"/api/tts/jobs/{long_job['job_id']}/cancel")
        assert r.status_code == 200
        assert r.json()["status"] == "completed"
        assert r.json()["cancel_requested"] is False


class TestLongJobFailure:
    def test_failed_chunk_is_reported_and_no_audio(self, long_script):
        real = service.synthesize
        calls = {"n": 0}

        def flaky(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("synthetic chunk failure")
            return real(*args, **kwargs)

        with mock.patch.object(service, "synthesize", side_effect=flaky):
            r = client.post(
                "/api/tts/synthesize-long",
                json={"text": long_script, "voice": "af_alloy", "speed": 1.0},
            )
            assert r.status_code == 202
            job_id = r.json()["job_id"]
            data = wait_job(job_id)

        assert data["status"] == "failed", data
        assert "chunk 2/" in data["error"]
        assert data["completed_chunks"] == 1
        audio = client.get(f"/api/tts/jobs/{job_id}/audio")
        assert audio.status_code == 409
        assert not (LONG_JOB_DIR / job_id).exists()
