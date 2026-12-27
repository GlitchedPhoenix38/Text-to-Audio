# Text-to-Audio Studio

Offline, local Text-to-Speech (TTS) narration studio for a YouTube history
channel. Stable text in -> WAV + timestamps out. Everything stays on this
machine; no cloud, no accounts.

**Text-to-Speech API is implemented and verified.** See Status and Quick
start below.

## Scope (future)

- High-quality local AI narration
- Multiple voices, multiple languages, narration styles, speed control
- Presets: documentary, cinematic, dramatic, calm, storytelling
- Long-script generation with automatic chunking *(implemented — Step 7)*
- Pronunciation dictionary
- Sentence/word timestamps
- WAV export + SRT/VTT/JSON timestamp export
- Fully offline after initial model download

## Project structure

```
text-to-audio/
├── backend/
│   ├── app/
│   │   ├── main.py        # FastAPI app (health + tts router)
│   │   ├── config.py      # paths + engine/validation/long-job settings
│   │   ├── tts_service.py # TTSService — lazy load, voices, synthesis
│   │   ├── jobs.py        # JobManager — queued, serialized GPU jobs
│   │   ├── runtime.py     # process-wide service/job-manager singletons
│   │   ├── wav_concat.py  # streaming 24 kHz mono PCM_16 chunk concat
│   │   └── api/tts.py     # REST routes (/synthesize(-long), /jobs, ...)
│   ├── engine/
│   │   └── chunker.py     # deterministic paragraph→sentence→clause chunking
│   └── tests/             # API, chunker and output isolation tests
├── scripts/
│   ├── diag_environment.py
│   ├── generate_step2.py
│   └── smoke_test.py      # end-to-end live-server check
├── frontend/              # local UI (served by FastAPI)
│   ├── index.html
│   ├── css/style.css
│   ├── js/app.js
│   ├── assets/favicon.svg
│   └── tests/             # jsdom + node:test behavior tests (29)
├── data/
│   ├── models/            # model weights + voice manifest (ignored by git)
│   ├── voices/            # voice files (ignored by git)
│   ├── output/            # WAV exports (ignored by git)
│   ├── scripts/           # long-form scripts
│   └── pronunciations/    # pronunciation dictionary
├── docs/architecture.md   # decisions + hardware survey + step records
├── pyproject.toml         # metadata + .python-version pin (3.12)
└── requirements.txt       # verified dependency pin-set
```

## Status

- **Step 1 — scaffold:** done.
- **Step 2 — engine install + first WAV:** done. Verified on GPU:
  Python 3.12.14, torch `2.14.0+cu130`, kokoro `0.9.4`. See
  `docs/architecture.md` §6.5.
- **Step 3 — local TTS API:** done. FastAPI backend turns text into WAV via
  Kokoro on the RTX 4050. See `docs/architecture.md` §6.6.
- **Step 4 — frontend:** done. Vanilla HTML/CSS/JS app served by FastAPI at
  `http://127.0.0.1:8000/`. No framework, no CDN, no external assets.
  See `docs/architecture.md` §6.7.
- **Step 5 — voice library:** done. Searchable/filterable voice cards,
  per-voice metadata (`/api/tts/voices`), and one-click GPU previews
  (`/api/tts/preview`, cached WAVs). See `docs/architecture.md` §6.8.
- **Step 6 — voice controls + narration presets:** done. Live speed control
  (0.50×–2.00×, derived from backend validation), 6 built-in presets
  (Documentary, Cinematic, Calm Storytelling, Fast-Paced, Dramatic,
  Educational) that set real voice+speed, custom presets (Apply/Rename/Delete,
  localStorage-only), Reset Settings, settings persistence across reload, and
  speed-aware preview caching (voice + speed + text). Voice auditions have a separate replay player and status; the latest preview request always wins without changing narration progress. Only real engine
  parameters are exposed — no fake emotion/stability/clarity sliders.
  See `docs/architecture.md` §6.9.
- **Step 7 — long-script engine:** done. Scripts up to 200,000 characters are
  intelligently chunked (paragraphs → sentences → clauses → hard wrap), each
  chunk synthesized sequentially on the same GPU worker, concatenated into one
  final 24 kHz / mono / PCM_16 WAV, tracked as a single parent job with
  progress (`total_chunks`, `completed_chunks`, `current_chunk`), cooperatively
  cancellable, and cleaned up on failure/cancellation. One Kokoro pipeline, one
  worker — no parallel GPU work. See `docs/architecture.md` §6.10.
- Not built yet (intentionally): timestamps, SRT/VTT/JSON export,
  voice cloning, cloud services. No cloud TTS is used — vocals come from your
  GPU.

## Verified hardware (2026-09-17)

| Item              | Value |
|-------------------|-------|
| GPU               | NVIDIA GeForce RTX 4050 Laptop, 6 GB (6141 MiB) |
| Compute capability| 8.9 (Ada) |
| CUDA driver (UMD) | 13.3, driver 610.43.03, toolkit at `/opt/cuda` |
| CPU / RAM         | AMD Ryzen 7 7435HS (16 threads) / 16 GB |
| OS                | Arch Linux |
| System Python     | 3.14.6 (no pip installed) |
| Node / npm        | v26.5.1 / 12.0.2 |

## Decisions (summary — details in docs/architecture.md)

- Backend: **Python 3.12 + FastAPI** (Python is the only first-class option
  for the TTS stack; the system's 3.14 is too new for a safe CUDA setup).
- Frontend talks to the engine over a **local HTTP/REST API** served by
  FastAPI; optionally WebSocket for progress streaming. For a private
  offline studio, the browser UI is served by the same backend — no Node
  build step is required.
- First model: **Kokoro-82M** (Apache 2.0 — commercial/YouTube safe,
  ~1 GB VRAM, narrates far faster than realtime on this GPU, many voices,
  growing language list). XTTS v2 is the fallback for voice cloning but its
  license is non-commercial and it needs ~4–6 GB VRAM.

## Quick start (local app)

```
# Start the server (127.0.0.1 only — not exposed publicly)
.venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000/> — the app (Text to Audio Studio) is served by
the same FastAPI process. Type a script, pick a preset or voice+speed (the
Narration panel), **Generate Audio**, then play or download the WAV.

API (`GET /health`, `/api/tts/status` — includes `speed_min/max/step` and the
long-script limits `max_chars` / `max_sentence_chars` / `max_long_text_chars`;
`/api/tts/voices` — structured metadata; `POST /api/tts/synthesize` —
short scripts (< 5000 chars); `POST /api/tts/synthesize-long` — long scripts
(up to 200,000 chars), returns 202 `{job_id, type:"long"}`; `POST
/api/tts/preview` — voice + speed aware, returns 202 `{job_id}` or 200
`{cached}`; `POST /api/tts/jobs/{job_id}/cancel` — cooperative cancel):
```
curl -X POST localhost:8000/api/tts/synthesize \
  -H 'Content-Type: application/json' \
  -d '{"text":"History is filled with stories that sound impossible, but many of them really happened.","voice":"af_alloy","speed":0.95}'
curl localhost:8000/api/tts/jobs/<job_id>
curl -o out.wav localhost:8000/api/tts/jobs/<job_id>/audio
curl -X POST localhost:8000/api/tts/synthesize-long \
  -H 'Content-Type: application/json' \
  -d '{"text":"A very long narration script pasted here…","voice":"af_alloy","speed":1.0}'
curl -X POST localhost:8000/api/tts/jobs/<long_job_id>/cancel
curl -o long.wav localhost:8000/api/tts/jobs/<long_job_id>/audio
curl -X POST localhost:8000/api/tts/preview -H 'Content-Type: application/json' -d '{"voice":"am_adam","speed":0.75}'
curl -o preview.wav localhost:8000/api/tts/preview/am_adam/0.75/audio
```

Long-script behavior:

- Text ≤ `max_text_chars` (5000) goes through the short `/synthesize` path
  exactly as before.
- Larger scripts are chunked deterministically at paragraph → sentence →
  clause boundaries (a hard character wrap is only the final fallback; an
  indivisible over-long word is the only case in which a seam can fall inside
  a token). No text is added, dropped, duplicated, or reordered.
- Each chunk is synthesized sequentially on the **same** JobManager worker
  thread (one Kokoro pipeline — GPU work is never parallelized).
- The parent long job exposes `total_chunks`, `completed_chunks`,
  `current_chunk`, `progress`/`progress_percent`, `duration_s`, and `error`.
- Chunk WAVs land in `data/output/jobs/<job_id>/chunks/`, are concatenated in
  order via streaming standard-library WAV IO into
  `data/output/jobs/<job_id>/final.wav` (24 kHz / mono / PCM_16), and the
  `chunks/` directory is removed on success (`KEEP_CHUNKS=False`).
- Cancellation is cooperative: the in-flight chunk finishes, then the job
  stops; a cancelled or failed job never serves audio (409) and its job
  directory is removed.

## Tests & smoke test

```
.venv/bin/python -m pytest backend/tests -v                # API, chunker + output isolation tests
.venv/bin/python scripts/smoke_test.py                     # live E2E -> smoke_test.wav + smoke_long.wav
(cd frontend/tests && npm test)                            # 29 jsdom behavior tests
```

Backend tests use a unique disposable output directory per pytest process.
Existing WAVs, previews and old job files in `data/output/` (or in your custom
configured output folder) are never cleared by the test fixtures. A normal app
run still exports to `data/output/`; optionally set `TTS_OUTPUT_DIR` to another
writable path before launching to place new WAVs there instead.

To exercise only dependency-free backend behavior (no GPU/model download), run:

```
.venv/bin/python -m pytest backend/tests/test_chunker.py backend/tests/test_output_isolation.py
```

## Next step

Step 8 (per plan in `docs/architecture.md` §6): sentence/word timestamps,
SRT/VTT/JSON export; then polish the frontend. Step 7's long-script
chunking/concatenation is complete and verified.