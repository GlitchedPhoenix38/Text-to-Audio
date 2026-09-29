import json
import subprocess
import sys
import time
import urllib.request
import urllib.error
import wave
from pathlib import Path

HOST = "127.0.0.1"
PORT = 18765
BASE = f"http://{HOST}:{PORT}"
TEXT = "History is filled with stories that sound impossible, but many of them really happened."
OUT_DIR = Path("data/output")


def wait_for_server(timeout: float = 180.0) -> float:
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        try:
            urllib.request.urlopen(f"{BASE}/health", timeout=2)
            return round(time.perf_counter() - t0, 2)
        except Exception:
            time.sleep(0.5)
    raise SystemExit("Server did not start within timeout.")


def post_json(path: str, payload: dict) -> dict:
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        f"{BASE}{path}", data=data,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read())


def get_json(path: str) -> dict:
    with urllib.request.urlopen(f"{BASE}{path}") as resp:
        return json.loads(resp.read())


def get_bytes(path: str) -> bytes:
    with urllib.request.urlopen(f"{BASE}{path}") as resp:
        return resp.read()


def main() -> None:
    print("=== Smoke Test ===")
    server_proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.app.main:app",
         "--host", HOST, "--port", str(PORT), "--log-level", "warning"],
        cwd=str(Path(__file__).resolve().parents[1]),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        print("Waiting for server ...")
        startup_s = wait_for_server()
        print(f"Server ready in {startup_s}s.")

        health = get_json("/health")
        assert health["status"] == "ok", health
        print("  /health OK")

        status = get_json("/api/tts/status")
        print(f"  /status: device={status['device']}  loaded={status['loaded']}")
        voices = get_json("/api/tts/voices")
        print(f"  /voices: {voices['count']} voices")
        assert any(v["id"] == "af_alloy" for v in voices["voices"])

        preview_voice = next(v["id"] for v in voices["voices"] if v["id"] != "af_alloy")
        pr = post_json("/api/tts/preview", {"voice": preview_voice, "speed": 0.9})
        if pr["status"] == "queued":
            pid = pr["job_id"]
            for _ in range(120):
                pjob = get_json(f"/api/tts/jobs/{pid}")
                if pjob["status"] in ("completed", "failed"):
                    break
                time.sleep(0.5)
            assert pjob["status"] == "completed", pjob.get("error")
        pdata = get_bytes(f"/api/tts/preview/{preview_voice}/0.90/audio")
        assert len(pdata) > 0
        print(f"  Preview {preview_voice} at 0.90x: {len(pdata)} bytes (status={pr['status']})")

        print(f"Submitting synthesis  voice=af_alloy  text=\"{TEXT[:50]}...\"")
        t0 = time.perf_counter()
        syn = post_json("/api/tts/synthesize", {"text": TEXT, "voice": "af_alloy", "speed": 1.0})
        assert "job_id" in syn
        job_id = syn["job_id"]

        for _ in range(120):
            job = get_json(f"/api/tts/jobs/{job_id}")
            if job["status"] in ("completed", "failed"):
                break
            time.sleep(0.5)
        wall_s = round(time.perf_counter() - t0, 3)

        print(f"  Job {job_id}: status={job['status']}  generation={job.get('generation_s')}s  wall={wall_s}s")
        if job["status"] != "completed":
            print("  ERROR:", job.get("error"))
            raise SystemExit(1)

        wav_data = get_bytes(f"/api/tts/jobs/{job_id}/audio")
        wav_path = OUT_DIR / "smoke_test.wav"
        wav_path.write_bytes(wav_data)
        print(f"  Audio downloaded: {wav_path}  ({len(wav_data)} bytes)")

        import soundfile as sf
        info = sf.info(str(wav_path))
        print(f"  WAV: duration={round(info.duration, 3)}s  samplerate={info.samplerate}  channels={info.channels}")

        load_s = get_json("/api/tts/status").get("model_load_s")
        print(f"  Model load time: {load_s}s")
        print(f"  Generation time (job): {job.get('generation_s')}s")
        print(f"  First-request wall time (incl. load): {wall_s}s")

        # ---- Step 7: long-script engine ---------------------------------
        long_sentence = "The old harbor town woke slowly beneath a pale winter sky. "
        long_text = long_sentence * 130  # ~8500 chars -> multiple chunks
        print(f"Submitting long job  chars={len(long_text)}")
        lr = post_json(
            "/api/tts/synthesize-long",
            {"text": long_text, "voice": "af_alloy", "speed": 1.0},
        )
        assert lr.get("type") == "long", lr
        long_id = lr["job_id"]
        t0 = time.perf_counter()
        readings = []
        for _ in range(900):
            ljob = get_json(f"/api/tts/jobs/{long_id}")
            readings.append(round((ljob.get("progress") or 0) * 100, 1))
            if ljob["status"] in ("completed", "failed", "cancelled"):
                break
            time.sleep(0.5)
        long_wall = round(time.perf_counter() - t0, 3)
        if ljob["status"] != "completed":
            print("  ERROR:", ljob.get("error"))
            raise SystemExit(1)
        print(
            f"  Long job {long_id}: chunks={ljob['total_chunks']} "
            f"completed={ljob['completed_chunks']} progress {readings[0]}->{readings[-1]}% "
            f"wall={long_wall}s"
        )
        assert ljob["type"] == "long"
        assert ljob["total_chunks"] >= 2, ljob
        assert ljob["completed_chunks"] == ljob["total_chunks"]
        assert readings[-1] == 100.0
        assert max(readings) == 100.0

        lwav = get_bytes(f"/api/tts/jobs/{long_id}/audio")
        lwav_path = OUT_DIR / "smoke_long.wav"
        lwav_path.write_bytes(lwav)
        with wave.open(str(lwav_path), "rb") as w:
            channels = w.getnchannels()
            width = w.getsampwidth()
            rate = w.getframerate()
            frames = w.getnframes()
        print(
            f"  Final WAV: {frames} frames  {rate} Hz  {channels}ch  "
            f"samplewidth={width}  ({len(lwav)} bytes)"
        )
        assert (channels, width, rate) == (1, 2, 24000)

        # ---- Step 7: cooperative cancellation ---------------------------
        cancel_text = long_text * 2
        cj = post_json(
            "/api/tts/synthesize-long",
            {"text": cancel_text, "voice": "af_alloy", "speed": 1.0},
        )
        cancel_id = cj["job_id"]
        post_json(f"/api/tts/jobs/{cancel_id}/cancel", {})
        cjob = None
        for _ in range(900):
            cjob = get_json(f"/api/tts/jobs/{cancel_id}")
            if cjob["status"] in ("completed", "failed", "cancelled"):
                break
            time.sleep(0.5)
        print(f"  Cancel job {cancel_id}: status={cjob['status']}")
        assert cjob["status"] == "cancelled", cjob
        try:
            get_bytes(f"/api/tts/jobs/{cancel_id}/audio")
            raise SystemExit("cancelled job served audio unexpectedly")
        except urllib.error.HTTPError as exc:
            assert exc.code == 409, exc.code
        print("  Cancelled job serves no audio (409) — OK")

        print("\n=== PASS ===")
    finally:
        server_proc.terminate()
        server_proc.wait(timeout=5)


if __name__ == "__main__":
    main()
