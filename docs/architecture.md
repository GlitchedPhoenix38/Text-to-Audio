# Architecture decisions — Text-to-Audio Studio

Date: 2026-09-17. Status: scaffold complete; no TTS implemented.

## 1. Hardware survey (measured)

| Item | Value |
|------|-------|
| GPU | NVIDIA GeForce RTX 4050 Laptop |
| VRAM | 6141 MiB total, ~5260 MiB free |
| Compute capability | 8.9 (Ada Lovelace) |
| CUDA driver / UMD | 610.43.03 / 13.3 |
| CUDA toolkit | 13.3.73 at `/opt/cuda` (`nvcc` works) |
| CPU | AMD Ryzen 7 7435HS, 16 threads |
| RAM | 16 GB (15 GiB usable when idle) |
| Disk | ~230 GB free |
| OS | Arch Linux (rolling) |
| System Python | 3.14.6 (no pip installed) |
| Node / npm | v26.5.1 / 12.0.2 |
| Package managers present | pacman; npm |

No `uv`, `pip`, `pnpm`, `yarn`, or `bun` installed.

## 2. Python + local backend — is it appropriate?

Yes. Python is currently the only credible ecosystem for local TTS:

- Kokoro, Piper, XTTS-v2, Bark, F5-TTS, Dia, etc. are all Python-first.
- The GPU stack (PyTorch + CUDA) has first-class, prebuilt wheels.
- Server side needs async, media handling, websockets: FastAPI + uvicorn covers
  all of it with no compilation work.

**Python version warning:** the Arch system Python is **3.14.6**. PyTorch
now ships `cp314` wheels on PyPI, but those are reported to only cover
**CPU**; CUDA-enabled builds for 3.14 require the PyTorch extra index and are
still fresh. The Kokoro + espeak-ng phonemizer stack is most battle-tested on
**3.12**. Therefore the local venv should run **Python 3.12**, managed with
`uv` (installs an isolated CPython 3.12; zero system changes).

## 3. Recommended TTS architecture

```
Browser UI (served by FastAPI)          [optional frontend dir]
        │  HTTP/JSON (REST) + WebSocket (progress)
        ▼
FastAPI backend (uvicorn, 127.0.0.1:8000)
        │
        ├─ engine/        model-agnostic TTS wrapper (Kokoro first)
        │                   ├─ text pipeline (chunking, pronunciation dict)
        │                   ├─ synthesis (streaming chunks)
        │                   └─ post (WAV pack, word/sentence timestamps)
        ├─ routers/api    /health /voices /presets /synthesize /export
        └─ data/          models │ voices │ output │ scripts │ pronunciations
```

- Single-process backend keeps everything offline and simple.
- Frontend is **static** (plain HTML/JS or a build later); it talks only to
  the local backend. No Node server required, though Node exists if desired.
- Long scripts: chunk on sentence boundaries in `engine/`, synthesize
  sequentially, accumulate word timestamps from the phoneme-level output.
- Exports: WAV (24 kHz mono) + SRT/VTT/JSON produced server-side.

## 4. Frontend <-> engine communication

**HTTP REST + WebSocket via FastAPI, bound to `127.0.0.1`.**

- REST for request/response: POST /synthesize {text, voice, preset, speed}
  -> job id; GET /jobs/{id} -> status; GET /jobs/{id}/audio -> WAV;
  GET /jobs/{id}/timestamps -> JSON/SRT/VTT.
- WebSocket (or SSE) for real-time generation progress / chunk streaming.
- Rationale: same host, zero auth friction, works from a plain browser tab,
  trivially scriptable, cacheable exports. Frontend never touches the GPU.

## 5. Recommended first TTS model

**Kokoro-82M** (hexgrad, `pip install kokoro`):

- Apache-2.0 -> **safe for monetized YouTube narration**.
- 82M params, weights < ~350 MB, **~1 GB VRAM**, fits easily in 6 GB and
  runs ~30x realtime on the RTX 4050.
- Highest naturalness-per-parameter in open TTS (MOS ~4.2 arena-class).
- 50+ bundled voices, sentence-level chunk streaming, ~9 languages already
  (English, Japanese, Korean, major European) with more landing.
- No arbitrary voice cloning — fixed voices + style/prosody controls; that
  matches "multiple voices + narration styles + presets".

Fallbacks / roadmap:
- Voice cloning: **XTTS v2** (17 langs, ~4–6 GB VRAM — will fit but slow on
  6 GB; license is non-commercial, so use for research, not monetized output).
- Edge/many-languages: **Piper** (tiny, CPU-only, 30+ langs, MIT/GPL).
- These map to the same `engine/` interface later, so swapping is cheap.

## 6.5 Step 2 verification record (2026-09-17)

All executed and verified on this machine:

| Item | Value |
|------|-------|
| uv | 0.12.15 (standalone install to `~/.local/bin`) |
| venv Python | 3.12.14 (`.venv`, managed by uv) |
| torch | `2.14.0+cu130` (from the cu130 PyTorch index) |
| kokoro | 0.9.4 (deps: misaki 0.9.4, transformers, numpy, soundfile) |
| CUDA available | True |
| PyTorch CUDA version | 13.0 |
| GPU | NVIDIA GeForce RTX 4050 Laptop GPU, CC 8.9 |
| torch-reported VRAM | 5790 MiB total / 5155 MiB free |
| Model used | `hexgrad/Kokoro-82M` (auto-downloaded via HF to `~/.cache/huggingface`) |
| Voices in repo | 54 total; 20 American-English voices |
| Voice used | `af_alloy` |
| Generation device | GPU (CUDA) — confirmed `next(model.parameters()).is_cuda == True` |
| Generation time | 4.737 s (includes CUDA warm-up) |
| Output | `data/output/step2_test.wav` — 7.175 s, 24000 Hz, mono, PCM_16, valid |
| espeak-ng | NOT system-installed; bundled in `espeakng-loader` 0.2.4, fallback works |

Notes:
- `[tool.uv] python = "3.12"` was rejected by uv 0.12; replaced with a
  `.python-version` file containing `3.12`.
- Harmless warning during synthesis: torch LSTM `dropout` UserWarning
  (from Kokoro's own model, `num_layers=1` with dropout set).
- Long generation-time driver: CPU GPU not needed; the 4.7 s is dominated
  by first-call CUDA warm-up + G2P (`en_core_web_sm` spaCy).
- No synthesis API routes, UI, timestamps, or voice cloning were added.

## 6.6 Step 3 verification record (2026-09-17)

Local TTS API implemented and verified:

| Item | Value |
|------|-------|
| New backend modules | `backend/app/tts_service.py`, `jobs.py`, `runtime.py`, `api/tts.py` |
| Model loading | Lazy, once, reused for all requests (single `KPipeline` instance) |
| Device | CUDA (auto; explicit logged fallback to `cpu`) |
| Concurrency | Single worker thread serializes GPU synthesis jobs (job queue) |
| FastAPI | 0.141.1, uvicorn 0.53.0, python-multipart 0.0.32 |
| Tests | 18 passed (`backend/tests/test_api.py`, pytest 9.1.1) |
| Smoke test | `scripts/smoke_test.py` PASS (live uvicorn + HTTP calls) |
| Model load time | 5.528 s (cold, first request) |
| Generation time | 1.006 s for 5.875 s of audio (≈5.8x realtime) on CUDA |
| Smoke WAV | `data/output/smoke_test.wav` — 5.875 s, 24000 Hz, mono, valid |
| Offline voices | Discovered once → cached in `data/models/voices.json`; offline-safe |
| Cloud TTS | None. All local (Hugging Face cache only for model/voice files) |

API surface (bind `127.0.0.1:8000`):

- `GET  /health`
- `GET  /api/tts/status`
- `GET  /api/tts/voices`
- `POST /api/tts/synthesize` `{text, voice, speed}` → `{job_id}` (202)
- `GET  /api/tts/jobs/{job_id}` → status/progress/output/duration/error
- `GET  /api/tts/jobs/{job_id}/audio` → WAV

Validation: empty/whitespace text (422), text > 5000 chars (400/422), unknown
voice (400), speed outside [0.5, 2.0] (422), unknown job (404), audio before
completion (409). Output files are never overwritten (job-ID filenames).

Start server, run tests, run smoke test:

```
.venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
.venv/bin/python -m pytest backend/tests/test_api.py -v
.venv/bin/python scripts/smoke_test.py
```

## 6.7 Step 4 verification record (2026-09-17)

Frontend (vanilla HTML/CSS/JS, no framework) served by the same FastAPI
app via a `StaticFiles` mount at `/` (`html=True`). API routes are
registered before the mount so `/api/*` and `/health` keep priority.

| Item | Value |
|------|-------|
| Frontend | `frontend/index.html`, `css/style.css`, `js/app.js`, `assets/favicon.svg` |
| Approach | Plain HTML/CSS/JS — no React/Next/CDN; system fonts; light/dark via `prefers-color-scheme` |
| Serving | `app.mount("/", StaticFiles(directory=frontend, html=True))` after routers |
| Voices | Loaded dynamically from `/api/tts/voices`; default `af_alloy`, `voiceInfo` derived from id |
| Live counts | Characters / words / estimated duration (160 wpm, scaled by speed) |
| Generate flow | POST synthesize -> poll jobs/{id} (700 ms) -> fetch audio -> blob URL in `<audio>` -> Download WAV |
| Errors | empty text / invalid voice / speed range / unknown job / backend unreachable all surfaced in banner |
| Bind address | `127.0.0.1` only (verified via `ss`) |
| External assets | none — grep across `frontend/` found only `http://www.w3.org/2000/svg` namespace + local `/js/app.js` |
| E2E (live server) | `af_alloy` + `am_adam` generated; WAVs valid (24 kHz mono, nonzero); 422/400/404 error paths verified |
| Backend tests | 18 passed (unchanged) |

## 6.8 Step 5 verification record (2026-09-17)

Voice Library with search, filter, and one-click previews.

| Item | Value |
|------|-------|
| Struct metadata | `/api/tts/voices` now returns `{id, name, language, language_label, gender, description, available}` per voice (was a flat string list) |
| Voice naming | first letter = language (`a`=American English, `b`=British …), second letter `f`/`m` = gender — official Kokoro convention; labels via `LANG_CODES` map in `tts_service.py` |
| Previews | `POST /api/tts/preview` — validates voice 400, else reuses `data/output/previews/<voice>.wav` (200 cached) or queues a job (202) writing to `PREVIEW_DIR/{voice}.wav` via new `jobs.submit(output_path=)`; `GET /api/tts/preview/{id}/audio` serves the WAV (404 if absent) |
| Frontend | `index.html` Voice Library: search box + language/gender chip filters + card grid (name, id, tags, description) + per-card **Preview**/**Select**; selection persists in state, default `af_alloy`; preview audio via blob URL in a dedicated `Audio()` — never collides with job audio |
| A11y | `aria-live` status region, `role="option"` cards, keyboard-focusable chips/buttons |
| Persistent-cache risk | previews are keyed only by voice, so pytest needed a session-scoped `conftest.py` cleanup of `OUTPUT_DIR`/`PREVIEW_DIR` for determinism |
| Tests | 27 passed (added `TestVoiceMetadata`, `TestPreview`; updated voices schema; `conftest.py` added) |
| E2E (live server) | preview queued→completed→audio served→2nd call "cached"; synthesized `af_alloy`, `am_adam`, `af_heart` — all completed with valid 24 kHz mono WAVs; invalid voice 400; unknown preview audio 404 |
| Smoke test | now also generates a preview for a non-default voice and verifies audio bytes |

## 6.9 Step 6 verification record (2026-09-17)

Voice-generation controls + narration presets. Only controls that genuinely
change the generated audio are exposed.

| Item | Value |
|------|-------|
| Honest controls | kokoro 0.9.4 `KPipeline.__call__` exposes only `voice` + `speed` (plus internal token/split knobs not surfaced). NO emotion/stability/clarity/similarity/style/accent sliders added — verified via source inspection of `kokoro/pipeline.py` |
| Speed exposure | `/api/tts/status` now returns `speed_min=0.5`, `speed_max=2.0`, `speed_step=0.05`; the slider is configured live from these. Pydantic `check_speed()` shared by `/synthesize` and `/preview` (422 out of range); boundaries 0.5/2.0 accepted (202) |
| Settings panel | "Narration" panel with Preset select, Voice select, Speed slider (live `0.50×–2.00×`), Reset; settings changed manually clear the active preset and report it |
| Presets | 6 built-ins configure REAL voice+speed: Documentary (am_adam, 0.95), Cinematic (af_alloy, 0.90), Calm Storytelling (af_heart, 0.90), Fast-Paced (af_aoede, 1.10), Dramatic (am_echo, 0.90), Educational (af_alloy, 0.95) — feedback shows what each preset changed |
| Custom presets | Save current → name, Apply/Rename/Delete; stored in `localStorage` (`ttsStudio.customPresets.v1`); never sent anywhere |
| Persistence | `localStorage` `ttsStudio.settings.v1` = {voice, speed, preset}; restored on reopen; Reset restores defaults (af_alloy / 1.00× / none) WITHOUT deleting custom presets |
| Preview cache | key is now `voice + speed + preview text` ⇒ file `PREVIEW_DIR/<voice>__<speed:0.2f>.wav` and URL `/api/tts/preview/{voice}/{speed}/audio`. Same voice at 1.1× is NOT served from the 0.9× cache (verified live: am_adam 0.75→queued, 1.25→queued, 0.75→cached) |
| Main generation | payload always built from the live controls (`state.selectedVoiceId`, `currentSpeed()`) — no stale values; JobManager + TTSService singleton untouched (no model reload) |
| Backend tests | 39 passed — added speed accept/reject boundaries, speed forwarded to job (0.75/1.3), preview cache differs by speed, status exposes bounds, `TestSpeedDuration` ordering + ratios |
| Frontend tests | 12 passed (new `frontend/tests/`, jsdom + node:test) — defaults, speed label/payload, voice select, preset apply + change reporting, manual-change clears preset, custom preset create/apply/rename/delete, reset keeps custom presets, persistence across reload (manual + preset), preview speed, preview at different speeds, generation speed sweep |
| Duration compare (live, af_alloy, same script) | 0.90× → **7.725 s** · 1.00× → **7.225 s** · 1.10× → **6.95 s** (monotonic; ratios within expected bands) |
| Smoke test | preview exercised at 0.90× with new `/0.90/audio` URL; PASS |
| Build | no new backend deps; jsdom is a dev-only test dependency under `frontend/tests/` |

## 6.10 Step 7 verification record (2026-09-17)

Long-script engine — large narration scripts are chunked, synthesized
sequentially on the single GPU worker, and concatenated into one final WAV.

### Goal

Users paste full YouTube scripts (far above the 5000-char short-text limit)
and get one reliable narration WAV without ever sending an enormous single
synthesis request to Kokoro. Fully offline, one parent job, verifiable
progress, cancellable, safely cleaned up.

### Configuration (`backend/app/config.py`)

| Constant | Value | Meaning |
|----------|-------|---------|
| `max_text_chars` | 5000 | above this a script must use the long engine |
| `max_chars` | 5000 | safe per-chunk cap for a single Kokoro request |
| `max_sentence_chars` | 1200 | sentences above this are split at clauses |
| `max_long_text_chars` | 200_000 | hard ceiling for one long request (~35k words) |
| `long_job_dir` | `OUTPUT_DIR/jobs` | `jobs/<job_id>/final.wav` + `chunks/` |
| `keep_chunks` | `False` | delete intermediate chunk WAVs after success |

### Chunking (`backend/engine/chunker.py`)

Pure, deterministic, dependency-free (unit-testable without the GPU). Boundary
priority: **paragraphs → sentences → clauses → hard wrap**.

- Paragraphs (blank-line separated) are kept whole when they fit.
- A paragraph over the cap is split after `. ! ?`; the punctuation stays
  attached and is never duplicated or lost.
- A sentence over `max_sentence_chars` is split after `, ; :` and the clauses
  are packed back into `<= max_chars` segments.
- Only a unit that is still over the cap is wrapped at whitespace; the one
  documented case where a seam can fall inside a token is a single word longer
  than `max_chars` (it is sliced, no characters lost or duplicated).
- Guarantees tested: every character appears exactly once, in order; whitespace
  normalization is minimal (collapse internal runs to single spaces, strip
  edges, blank lines delimit paragraphs); deterministic across runs; empty
  input yields `[]`; `max_sentence_chars > max_chars` and non-positive limits
  raise `ValueError`.

### Job system (`backend/app/jobs.py`)

Reuses the existing `JobManager` — no second queue. One worker thread, one
Kokoro pipeline, GPU work never parallelized.

- One long request → **one parent job** (`type="long"`).
- Statuses: `queued`, `processing`, `completed`, `failed`, `cancelled`.
- Progress = `completed_chunks / total_chunks`; the job also exposes
  `current_chunk`, `completed_chunks`, `total_chunks`, `duration_s` (final WAV
  duration), `generation_s` (cumulative), and `error`.
- Cancellation is **cooperative**: `cancel_requested` is checked between
  chunks; the in-flight Kokoro call finishes, then the job stops. A cancelled
  job is terminal — it can never become `completed`.
- Failure: a chunk failure marks the parent `failed` with an error naming the
  failing chunk (`chunk N/total failed: …`), records `completed_chunks`, and
  never serves audio (409). Mismatched chunk-file count aborts before concat.
- Cleanup: `_cleanup()` removes `jobs/<job_id>/` on failure/cancellation;
  `keep_chunks=False` also removes `chunks/` after a successful concat.

### Concatenation (`backend/app/wav_concat.py`)

Standard-library `wave` only — streaming block-by-block (64k frames) so an
enormous final file is never fully held in memory. Every chunk is asserted
**24 kHz / mono / PCM_16** (channels=1, sampwidth=2, framerate=24000) before
being written; any mismatch raises and fails the job before output is
finalised. Output: `jobs/<job_id>/final.wav`, chunks in order, no gaps.

### API (`backend/app/api/tts.py`)

- `POST /api/tts/synthesize-long` `{text, voice, speed}` → 202
  `{job_id, type: "long"}`; returns immediately (non-blocking). Reuses
  `service.validate_voice_speed` (voice/speed validation) plus its own
  200k-char ceiling. Text-length validation logic is not duplicated.
- `POST /api/tts/jobs/{job_id}/cancel` → 200 with note; 404 for unknown.
- `GET /api/tts/jobs/{job_id}` → full long-job payload.
- `GET /api/tts/jobs/{job_id}/audio` → `FileResponse` only when `completed`,
  else 409. Short `/synthesize` behavior is unchanged.
- `/api/tts/status` now also reports `max_chars`, `max_sentence_chars`,
  `max_long_text_chars`.

### Frontend (`frontend/index.html`, `js/app.js`)

No WebSockets — the existing 700 ms polling drives everything.

- Typing shows char count, word count, estimated duration (160 wpm scaled by
  speed), estimated chunks, and a mode indicator (`single request` vs
  `long job — N chunks`).
- One Generate button decides the endpoint: `<= 5000` chars →
  `/api/tts/synthesize`; larger → `/api/tts/synthesize-long`.
- Long jobs render `Chunk X of N · Y completed · Z%`, a live progress bar,
  a Cancel button (disabled for short jobs), and completed / failed /
  cancelled terminal states (bar turns green/red/grey, error surfaced).
- Voice + speed + preset-style settings are captured at submit time into
  `state.activeJobSettings`; changing the UI mid-run cannot alter a running
  job. The duration readout shows the final concatenated length.

### Resource safety

One `TTSService` singleton, one `JobManager` worker, serialized chunk
inference; audio is streamed file-to-file for the final WAV (16 GB RAM
machine, 6 GB VRAM) — no batching and no full-array concatenation.

| Item | Value |
|------|-------|
| Backend tests | **86 passed** — 63 in `test_api.py` + 23 in `test_chunker.py` |
| Frontend tests | **22 passed** (`ui.test.mjs`, jsdom + node:test) |
| Live E2E | `scripts/smoke_test.py` PASS — incl. multi-chunk long job |
| Long job (live) | 2+ chunks, progress 0→100%, `completed_chunks == total_chunks` |
| Final WAV (live) | 24,000 Hz / mono / PCM_16, chunks in order (frame-exact concat verified) |
| Cancellation (live) | cooperative; job ends `cancelled`; audio 409; job dir removed |
| Failure injection (live) | 2nd chunk fails → parent `failed`, error names chunk 2, audio 409, job dir removed |
| Short-synthesis compat | unchanged `/synthesize` path and previews still pass |

## 6. Exact next step

1. Install `uv` (`curl -LsSf https://astral.sh/uv/install.sh | sh` or
   `pacman -S uv`).
2. `uv python install 3.12`
3. `uv venv --python 3.12 .venv`
4. Install CUDA torch (match the CPython 3.12 wheel):
   `uv pip install torch==2.14.0 --index-url https://download.pytorch.org/whl/cu130`
   (cu130 or newer; driver 610 supports CUDA 13.3).
5. `uv pip install kokoro soundfile fastapi "uvicorn[standard]" pydantic python-multipart`
6. Install system `espeak-ng` (`pacman -S espeak-ng`).
7. Verify: `python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"`
8. Download Kokoro weights into `data/models/`, run a 1-sentence narration,
   export a test WAV — still no UI, no REST route.
9. Then build `POST /synthesize` + a minimal playback page.

Nothing above has been executed in this step; this is the plan for next time.