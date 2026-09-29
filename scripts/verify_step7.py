"""Live Step 7 verification (server + real GPU).
1. Multi-chunk long job: sample progress 0 -> <100 -> 100 (real intermediate readings).
2. Exact final WAV header check (24 kHz / mono / PCM_16).
3. Successful-job layout: final.wav kept, chunks/ removed.
4. Failure injection: 2nd chunk fails -> parent failed, error names chunk 2,
   audio 409, job dir removed.
5. Verify the configured settings are captured at submission.
"""

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

HOST = "127.0.0.1"
PORT = 18766
BASE = f"http://{HOST}:{PORT}"

LONG_DIR = Path("data/output/jobs")


def wait_for_server(timeout: float = 180.0) -> None:
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        try:
            urllib.request.urlopen(f"{BASE}/health", timeout=2)
            return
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


def main() -> None:
    print("=== Step 7 live verification ===")
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.app.main:app",
         "--host", HOST, "--port", str(PORT), "--log-level", "warning"],
        cwd=str(Path(__file__).resolve().parents[1]),
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    try:
        wait_for_server()
        wait_for_server()

        sentence = "The old harbor town woke slowly beneath a pale winter sky. "
        script = sentence * 260  # ~15.3k chars -> ~4 chunks
        r = post_json("/api/tts/synthesize-long", {"text": script, "voice": "af_heart", "speed": 0.95})
        assert r.get("type") == "long", r
        jid = r["job_id"]
        print(f"  Long job {jid}  chars={len(script)}")

        readings = []
        prev = 0.0
        saw_intermediate = False
        while True:
            job = get_json(f"/api/tts/jobs/{jid}")
            pct = job["progress_percent"]
            if job["status"] == "processing" and 0 < pct < 100 and pct > prev:
                saw_intermediate = True
            if pct > prev:
                readings.append(pct)
            prev = max(prev, pct)
            if job["status"] in ("completed", "failed", "cancelled"):
                break
            time.sleep(0.2)

        print(f"  status={job['status']}  chunks={job['total_chunks']} "
              f"completed={job['completed_chunks']}  progress readings={readings}")
        assert job["status"] == "completed", job.get("error")
        assert job["total_chunks"] >= 3, job
        assert job["completed_chunks"] == job["total_chunks"]
        assert readings[-1] == 100.0
        assert saw_intermediate, f"no intermediate progress observed: {readings}"
        assert job["voice"] == "af_heart" and job["speed"] == 0.95

        with wave.open(job["output_path"], "rb") as w:
            fmt = (w.getnchannels(), w.getsampwidth(), w.getframerate())
        print(f"  final.wav fmt(channels, sampwidth, rate)={fmt}  frames={wave.open(job['output_path'],'rb').getnframes()}")
        assert fmt == (1, 2, 24000), fmt

        job_dir = LONG_DIR / jid
        final = job_dir / "final.wav"
        assert final.exists(), "final.wav missing after success"
        assert not (job_dir / "chunks").exists(), "chunks/ still present after success"

        # --- failure injection via in-process runtime (real GPU, mock on 2nd call)
        print("  Failure injection (in-process, real model):")
        from unittest import mock
        from fastapi.testclient import TestClient
        from backend.app.main import app
        from backend.app.runtime import service
        client = TestClient(app, raise_server_exceptions=False)

        real = service.synthesize
        calls = {"n": 0}

        def flaky(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("live injected chunk failure")
            return real(*args, **kwargs)

        with mock.patch.object(service, "synthesize", side_effect=flaky):
            fscript = sentence * 300
            fr = client.post("/api/tts/synthesize-long", json={"text": fscript, "voice": "af_alloy", "speed": 1.0})
            assert fr.status_code == 202, fr.text
            fjid = fr.json()["job_id"]
            while True:
                fjob = client.get(f"/api/tts/jobs/{fjid}").json()
                if fjob["status"] in ("completed", "failed", "cancelled"):
                    break
                time.sleep(0.2)

        print(f"  failed job status={fjob['status']}  error={fjob['error']!r}  completed_chunks={fjob['completed_chunks']}")
        assert fjob["status"] == "failed", fjob
        assert "chunk 2/" in fjob["error"]
        assert fjob["completed_chunks"] == 1
        audio = client.get(f"/api/tts/jobs/{fjid}/audio")
        assert audio.status_code == 409, audio.status_code
        assert not (LONG_DIR / fjid).exists(), "failed job dir not cleaned"
        print("  failed job serves 409, error names chunk 2, job dir cleaned — OK")

        print("\n=== STEP 7 LIVE VERIFY PASS ===")
    finally:
        server.terminate()
        server.wait(timeout=10)


if __name__ == "__main__":
    main()