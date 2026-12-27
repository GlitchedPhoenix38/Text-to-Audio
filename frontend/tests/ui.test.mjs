import { readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";

const FRONTEND = join(dirname(fileURLToPath(import.meta.url)), "..");
const HTML = readFileSync(join(FRONTEND, "index.html"), "utf8");
const APP_JS = readFileSync(join(FRONTEND, "js", "app.js"), "utf8");

const SETTINGS_KEY = "ttsStudio.settings.v1";
const CUSTOM_PRESETS_KEY = "ttsStudio.customPresets.v1";

const VOICES = [
  { id: "af_alloy", name: "Alloy", language: "en-US", language_label: "American English", gender: "female", description: "American English female voice.", available: true },
  { id: "am_adam", name: "Adam", language: "en-US", language_label: "American English", gender: "male", description: "American English male voice.", available: true },
  { id: "af_heart", name: "Heart", language: "en-US", language_label: "American English", gender: "female", description: "American English female voice.", available: true },
  { id: "af_aoede", name: "Aoede", language: "en-US", language_label: "American English", gender: "female", description: "American English female voice.", available: true },
  { id: "am_echo", name: "Echo", language: "en-US", language_label: "American English", gender: "male", description: "American English male voice.", available: true },
];

const shortCompleted = () => ({
  job_id: "job", type: "short", status: "completed", progress: 1,
  progress_percent: 100, total_chunks: null, completed_chunks: null,
  current_chunk: null, duration_s: 3.0, error: null, voice: "af_alloy", speed: 1.0,
});

const longJob = (overrides = {}) => ({
  job_id: "longjob", type: "long", status: "completed", progress: 1,
  progress_percent: 100, total_chunks: 3, completed_chunks: 3, current_chunk: 3,
  duration_s: 12.0, error: null, voice: "af_alloy", speed: 1.0,
  ...overrides,
});

async function boot(seed = null, options = {}) {
  const dom = new JSDOM(HTML, { url: "http://localhost/", runScripts: "dangerously" });
  const { window } = dom;
  const requests = [];
  let statusCalls = 0;

  window.HTMLMediaElement.prototype.load = () => {};
  window.HTMLMediaElement.prototype.play = () => Promise.resolve();
  window.HTMLMediaElement.prototype.pause = () => {};
  window.URL.createObjectURL = () => "blob:stub";
  window.URL.revokeObjectURL = () => {};

  if (seed) {
    for (const [k, v] of Object.entries(seed)) {
      window.localStorage.setItem(k, v);
    }
  }

  const respond = (data) => ({
    ok: true,
    status: 200,
    json: async () => data,
    blob: async () => new window.Blob([new Uint8Array([1, 2, 3])]),
  });

  window.fetch = async (url, fetchOpts = {}) => {
    const u = String(url);
    const method = (fetchOpts.method || "GET").toUpperCase();
    const body = fetchOpts.body ? JSON.parse(fetchOpts.body) : null;
    requests.push({ url: u, method, body });

    if (u.endsWith("/api/tts/voices")) {
      return respond({ voices: VOICES, count: VOICES.length });
    }
    if (u.endsWith("/api/tts/status")) {
      return respond({
        engine: "kokoro", model: "hexgrad/Kokoro-82M", device: "cuda",
        cuda_available: true, gpu_name: "NVIDIA GeForce RTX 4050 Laptop",
        speed_min: 0.5, speed_max: 2.0, speed_step: 0.05,
        max_text_chars: 5000, max_chars: 5000, max_sentence_chars: 1200,
        max_long_text_chars: 200000,
      });
    }
    if (u.endsWith("/api/tts/preview") && method === "POST") {
      return respond({
        status: "cached", voice: body.voice, speed: body.speed, job_id: null,
        audio_url: `/api/tts/preview/${body.voice}/${Number(body.speed).toFixed(2)}/audio`,
      });
    }
    if (u.includes("/api/tts/preview/")) {
      return respond({});
    }
    if (u.includes("/api/tts/jobs/") && u.endsWith("/audio")) {
      return respond({});
    }
    if (u.includes("/api/tts/jobs/") && u.endsWith("/cancel") && method === "POST") {
      return respond({ job_id: "longjob", status: "processing", cancel_requested: true, note: "requested" });
    }
    if (u.includes("/api/tts/jobs/")) {
      const jobId = u.split("/api/tts/jobs/")[1].replace(/\/.*$/, "");
      if (jobId.startsWith("long")) {
        if (Array.isArray(options.longStatuses) && options.longStatuses.length) {
          const idx = Math.min(statusCalls, options.longStatuses.length - 1);
          statusCalls += 1;
          return respond(options.longStatuses[idx]);
        }
        return respond(longJob());
      }
      return respond(shortCompleted());
    }
    if (u.endsWith("/api/tts/synthesize-long") && method === "POST") {
      return respond({ job_id: "longjob", type: "long" });
    }
    if (u.endsWith("/api/tts/synthesize") && method === "POST") {
      return respond({ job_id: "job" });
    }
    return { ok: false, status: 404, json: async () => ({ detail: "not found" }) };
  };

  const script = window.document.createElement("script");
  script.textContent = APP_JS;
  window.document.body.appendChild(script);
  await new Promise((r) => setTimeout(r, 20));
  return { window, requests };
}

function $app(app, id) {
  return app.window.document.getElementById(id);
}

function setInput(app, id, value) {
  const el = $app(app, id);
  el.value = value;
  el.dispatchEvent(new app.window.Event("input", { bubbles: true }));
}

function setChange(app, id, value) {
  const el = $app(app, id);
  el.value = value;
  el.dispatchEvent(new app.window.Event("change", { bubbles: true }));
}

const synthesisBodies = (app) =>
  app.requests.filter((r) => r.method === "POST" && r.url.endsWith("/api/tts/synthesize")).map((r) => r.body);

function previewPost(app) {
  const rs = app.requests.filter((r) => r.method === "POST" && r.url.endsWith("/api/tts/preview"));
  return rs[rs.length - 1]?.body || null;
}

test("defaults: af_alloy, 1.00x, preset none", async () => {
  const app = await boot();
  assert.equal($app(app, "voice").value, "af_alloy");
  assert.equal($app(app, "speedValue").textContent, "1.00×");
  assert.equal($app(app, "preset").value, "none");
});

test("changing speed updates label and generation payload", async () => {
  const app = await boot();
  $app(app, "script").value = "Test narration script for speed payload.";
  setInput(app, "speed", "0.95");
  assert.equal($app(app, "speedValue").textContent, "0.95×");
  await app.window.generate();
  const bodies = synthesisBodies(app);
  assert.equal(bodies.length, 1);
  assert.equal(bodies[0].speed, 0.95);
  assert.equal(bodies[0].voice, "af_alloy");
});

test("voice selection via settings dropdown reaches generation", async () => {
  const app = await boot();
  $app(app, "script").value = "Test script.";
  setChange(app, "voice", "am_adam");
  await app.window.generate();
  assert.equal(synthesisBodies(app)[0].voice, "am_adam");
});

test("preset selection applies voice + speed and reports changes", async () => {
  const app = await boot();
  setChange(app, "preset", "documentary");
  assert.equal($app(app, "speedValue").textContent, "0.95×");
  assert.equal($app(app, "voice").value, "am_adam");
  assert.equal($app(app, "preset").value, "documentary");
  assert.match($app(app, "presetFeedback").textContent, /Documentary/);
  assert.match($app(app, "presetFeedback").textContent, /0\.95×/);
});

test("manual speed change clears active preset", async () => {
  const app = await boot();
  setChange(app, "preset", "documentary");
  setInput(app, "speed", "1.25");
  assert.equal($app(app, "preset").value, "none");
  assert.match($app(app, "presetFeedback").textContent, /preset cleared/);
});

test("custom preset create, apply, rename, delete", async () => {
  const app = await boot();
  const w = app.window;
  setInput(app, "speed", "0.94");
  setChange(app, "voice", "af_alloy");
  w.prompt = () => "Historical Narrator";
  $app(app, "savePreset").click();

  let stored = JSON.parse(w.localStorage.getItem(CUSTOM_PRESETS_KEY));
  assert.equal(stored.length, 1);
  assert.equal(stored[0].name, "Historical Narrator");
  assert.equal(stored[0].voice, "af_alloy");
  assert.equal(stored[0].speed, 0.94);

  const row = w.document.querySelector(".custom-preset");
  assert.ok(row);
  const buttons = row.querySelectorAll("button");
  buttons[0].click();
  assert.match($app(app, "presetFeedback").textContent, /Historical Narrator/);
  assert.equal($app(app, "preset").value, stored[0].id);

  w.prompt = () => "Historical V2";
  buttons[1].click();
  stored = JSON.parse(w.localStorage.getItem(CUSTOM_PRESETS_KEY));
  assert.equal(stored[0].name, "Historical V2");

  w.document.querySelector(".custom-preset").querySelectorAll("button")[2].click();
  stored = JSON.parse(w.localStorage.getItem(CUSTOM_PRESETS_KEY));
  assert.equal(stored.length, 0);
  assert.equal(w.document.querySelectorAll(".custom-preset").length, 0);
});

test("reset settings restores defaults but keeps custom presets", async () => {
  const app = await boot();
  const w = app.window;
  w.prompt = () => "Kept Preset";
  setInput(app, "speed", "1.35");
  $app(app, "savePreset").click();
  setChange(app, "preset", "fast-paced");
  assert.equal($app(app, "voice").value, "af_aoede");

  $app(app, "reset").click();
  assert.equal($app(app, "voice").value, "af_alloy");
  assert.equal($app(app, "speedValue").textContent, "1.00×");
  assert.equal($app(app, "preset").value, "none");
  assert.equal(JSON.parse(w.localStorage.getItem(CUSTOM_PRESETS_KEY)).length, 1);
});

test("settings persist voice + speed across reload", async () => {
  const app1 = await boot();
  setInput(app1, "speed", "1.30");
  setChange(app1, "voice", "af_heart");
  const stored = app1.window.localStorage.getItem(SETTINGS_KEY);

  const app2 = await boot({ [SETTINGS_KEY]: stored });
  assert.equal($app(app2, "voice").value, "af_heart");
  assert.equal($app(app2, "speedValue").textContent, "1.30×");
  assert.equal($app(app2, "preset").value, "none");
});

test("active preset persists across reload", async () => {
  const app1 = await boot();
  setChange(app1, "preset", "cinematic");
  const stored = app1.window.localStorage.getItem(SETTINGS_KEY);

  const app2 = await boot({ [SETTINGS_KEY]: stored });
  assert.equal($app(app2, "preset").value, "cinematic");
  assert.equal($app(app2, "voice").value, "af_alloy");
  assert.equal($app(app2, "speedValue").textContent, "0.90×");
});

test("preview respects selected speed", async () => {
  const app = await boot();
  setInput(app, "speed", "0.9");
  const btn = app.window.document.createElement("button");
  await app.window.previewVoice("af_alloy", btn);
  assert.deepEqual(previewPost(app), { voice: "af_alloy", speed: 0.9 });
  assert.ok(app.requests.some((r) => r.url.startsWith("/api/tts/preview/af_alloy/0.90/audio")));
});

test("preview at different speeds uses different cache entries", async () => {
  const app = await boot();
  const btn = app.window.document.createElement("button");
  setInput(app, "speed", "0.9");
  await app.window.previewVoice("af_alloy", btn);
  setInput(app, "speed", "1.1");
  await app.window.previewVoice("af_alloy", btn);

  const posts = app.requests.filter((r) => r.method === "POST" && r.url.endsWith("/api/tts/preview"));
  assert.deepEqual(posts.map((p) => p.body.speed), [0.9, 1.1]);
  assert.ok(app.requests.some((r) => r.url.startsWith("/api/tts/preview/af_alloy/0.90/audio")));
  assert.ok(app.requests.some((r) => r.url.startsWith("/api/tts/preview/af_alloy/1.10/audio")));
});

test("main generation honors different speeds", async () => {
  const app = await boot();
  $app(app, "script").value = "Speed sweep narration.";
  for (const s of ["0.90", "1.00", "1.10"]) {
    setInput(app, "speed", s);
    await app.window.generate();
  }
  const bodies = synthesisBodies(app);
  assert.deepEqual(bodies.map((b) => b.speed), [0.9, 1.0, 1.1]);
  assert.deepEqual(Array.from(new Set(bodies.map((b) => b.voice))), ["af_alloy"]);
});

// ------------------------------------------------------------------
// Step 7 — long-script engine
// ------------------------------------------------------------------

const LONG_TEXT = "The old harbor town woke slowly beneath a pale winter sky. ".repeat(100);

const longSynthesisBodies = (app) =>
  app.requests
    .filter((r) => r.method === "POST" && r.url.endsWith("/api/tts/synthesize-long"))
    .map((r) => r.body);

test("short script uses short endpoint and single-request mode", async () => {
  const app = await boot();
  $app(app, "script").value = "A short narration.";
  $app(app, "script").dispatchEvent(new app.window.Event("input", { bubbles: true }));
  assert.equal(app.window.isLongScript($app(app, "script").value), false);
  assert.match($app(app, "genMode").textContent, /single request/);
  await app.window.generate();
  assert.equal(synthesisBodies(app).length, 1);
  assert.equal(longSynthesisBodies(app).length, 0);
});

test("long script is detected and routed to the long endpoint", async () => {
  const app = await boot();
  assert.ok(LONG_TEXT.length > 5000);
  $app(app, "script").value = LONG_TEXT;
  $app(app, "script").dispatchEvent(new app.window.Event("input", { bubbles: true }));
  assert.equal(app.window.isLongScript(LONG_TEXT), true);
  assert.match($app(app, "genMode").textContent, /long job/);
  await app.window.generate();
  const bodies = longSynthesisBodies(app);
  assert.equal(bodies.length, 1);
  assert.equal(bodies[0].voice, "af_alloy");
  assert.equal(synthesisBodies(app).length, 0);
});

test("chunk estimate reflects script length", async () => {
  const app = await boot();
  $app(app, "script").value = "word ".repeat(1200);
  $app(app, "script").dispatchEvent(new app.window.Event("input", { bubbles: true }));
  assert.equal(app.window.estimateChunks($app(app, "script").value), 2);
  assert.equal($app(app, "chunkEstimate").textContent, "Estimated chunks: ~2");

  $app(app, "script").value = "Short one.";
  $app(app, "script").dispatchEvent(new app.window.Event("input", { bubbles: true }));
  assert.equal($app(app, "chunkEstimate").textContent, "Estimated chunks: ~1");
});

test("progress UI renders current/total chunk counts", async () => {
  const app = await boot();
  app.window.updateProgressUI(longJob({
    status: "processing", progress: 0.333, progress_percent: 33.3,
    completed_chunks: 1, current_chunk: 2, duration_s: null,
  }));
  assert.equal($app(app, "progressBar").style.width, "33.3%");
  assert.match($app(app, "genChunkInfo").textContent, /Chunk 2 of 3/);
  assert.match($app(app, "genChunkInfo").textContent, /1 completed/);
  assert.match($app(app, "genChunkInfo").textContent, /33%/);
});

test("completed long job shows done progress and chunk count", async () => {
  const app = await boot(null, { longStatuses: [longJob()] });
  $app(app, "script").value = LONG_TEXT;
  await app.window.generate();
  assert.equal($app(app, "genStatus").textContent, "Completed");
  assert.ok($app(app, "progressBar").classList.contains("done"));
  assert.match($app(app, "genChunkInfo").textContent, /3 chunks concatenated/);
});

test("failed long job surfaces an error", async () => {
  const app = await boot(null, {
    longStatuses: [longJob({ status: "failed", error: "chunk 2/3 failed: boom" })],
  });
  $app(app, "script").value = LONG_TEXT;
  await app.window.generate();
  assert.equal($app(app, "genStatus").textContent, "Failed");
  assert.match($app(app, "errorBanner").textContent, /chunk 2\/3 failed/);
  assert.ok($app(app, "progressBar").classList.contains("failed"));
});

test("cancelled long job shows cancelled state", async () => {
  const app = await boot(null, {
    longStatuses: [longJob({ status: "cancelled", error: null })],
  });
  $app(app, "script").value = LONG_TEXT;
  await app.window.generate();
  assert.equal($app(app, "genStatus").textContent, "Cancelled");
  assert.ok($app(app, "progressBar").classList.contains("cancelled"));
  assert.match($app(app, "genChunkInfo").textContent, /cancelled/i);
});

test("cancel button enabled for long jobs and posts to cancel endpoint", async () => {
  const app = await boot(null, {
    longStatuses: [
      longJob({ status: "processing", progress: 0.1, progress_percent: 10, completed_chunks: 0, current_chunk: 1 }),
      longJob({ status: "cancelled", error: null }),
    ],
  });
  $app(app, "script").value = LONG_TEXT;
  const p = app.window.generate();
  assert.equal($app(app, "cancel").disabled, false);
  await new Promise((r) => setTimeout(r, 0));
  $app(app, "cancel").click();
  await p;
  assert.ok(app.requests.some((r) => r.method === "POST" && r.url.endsWith("/cancel")));
  assert.equal($app(app, "genStatus").textContent, "Cancelled");
});

test("cancel button stays disabled for short jobs", async () => {
  const app = await boot();
  $app(app, "script").value = "Short.";
  await app.window.generate();
  assert.equal($app(app, "cancel").disabled, true);
});

test("long generation captures voice + speed at submit time", async () => {
  const app = await boot(null, {
    longStatuses: [
      longJob({ status: "processing", completed_chunks: 0, current_chunk: 1 }),
      longJob(),
    ],
  });
  $app(app, "script").value = LONG_TEXT;
  setInput(app, "speed", "0.90");
  setChange(app, "voice", "am_adam");
  const p = app.window.generate();
  setInput(app, "speed", "1.50"); // change UI mid-run; must not affect the job
  await p;
  const bodies = longSynthesisBodies(app);
  assert.equal(bodies.length, 1);
  assert.equal(bodies[0].speed, 0.9);
  assert.equal(bodies[0].voice, "am_adam");
});
function deferredResponse() {
  let resolve;
  const promise = new Promise((r) => { resolve = r; });
  return { promise, resolve };
}

function previewReply(voice, status = "cached", jobId = null) {
  return {
    ok: true, status: status === "queued" ? 202 : 200,
    json: async () => ({
      status, voice, speed: 1, job_id: jobId,
      audio_url: `/api/tts/preview/${voice}/1.00/audio`,
    }),
  };
}

test("latest voice audition wins when an earlier request completes late", async () => {
  const app = await boot();
  const oldPost = deferredResponse();
  const defaultFetch = app.window.fetch;
  let plays = 0;
  app.window.HTMLMediaElement.prototype.play = () => { plays++; return Promise.resolve(); };
  app.window.fetch = (url, opts = {}) => {
    if (String(url).endsWith("/api/tts/preview") && opts.method === "POST") {
      const { voice } = JSON.parse(opts.body);
      if (voice === "af_alloy") return oldPost.promise;
    }
    return defaultFetch(url, opts);
  };
  const oldBtn = app.window.document.createElement("button");
  const newBtn = app.window.document.createElement("button");
  const oldRequest = app.window.previewVoice("af_alloy", oldBtn);
  await app.window.previewVoice("am_adam", newBtn);
  oldPost.resolve(previewReply("af_alloy"));
  await oldRequest;
  assert.equal(plays, 1, "late Alloy must not replace the newer Adam preview");
  assert.match($app(app, "a11yStatus").textContent, /am_adam/);
  assert.equal(oldBtn.disabled, false);
  assert.equal(newBtn.disabled, false);
  app.window.close();
});

test("queued voice audition never changes the main narration progress", async () => {
  const app = await boot();
  app.window.setProgress(37);
  $app(app, "genChunkInfo").textContent = "Chunk 2 of 5";
  const defaultFetch = app.window.fetch;
  app.window.fetch = (url, opts = {}) => {
    if (String(url).endsWith("/api/tts/preview") && opts.method === "POST") {
      return Promise.resolve(previewReply("af_alloy", "queued", "preview-1"));
    }
    return defaultFetch(url, opts);
  };
  await app.window.previewVoice("af_alloy", app.window.document.createElement("button"));
  assert.equal($app(app, "progressBar").style.width, "37%");
  assert.equal($app(app, "genChunkInfo").textContent, "Chunk 2 of 5");
  app.window.close();
});

test("cancelled voice audition does not play or request its audio", async () => {
  const app = await boot();
  const defaultFetch = app.window.fetch;
  let audioFetches = 0;
  let plays = 0;
  app.window.HTMLMediaElement.prototype.play = () => { plays++; return Promise.resolve(); };
  app.window.fetch = (url, opts = {}) => {
    const path = String(url);
    if (path.endsWith("/api/tts/preview") && opts.method === "POST") {
      return Promise.resolve(previewReply("af_alloy", "queued", "cancelled-preview"));
    }
    if (path.endsWith("/jobs/cancelled-preview")) {
      return Promise.resolve({ ok: true, json: async () => ({ ...shortCompleted(), status: "cancelled" }) });
    }
    if (path.includes("/api/tts/preview/") && path.endsWith("/audio")) audioFetches++;
    return defaultFetch(url, opts);
  };
  await app.window.previewVoice("af_alloy", app.window.document.createElement("button"));
  assert.equal(audioFetches, 0);
  assert.equal(plays, 0);
  app.window.close();
});

test("a stale audition error cannot replace the current voice status", async () => {
  const app = await boot();
  const latePost = deferredResponse();
  const defaultFetch = app.window.fetch;
  app.window.fetch = (url, opts = {}) => {
    if (String(url).endsWith("/api/tts/preview") && opts.method === "POST") {
      if (JSON.parse(opts.body).voice === "af_alloy") return latePost.promise;
    }
    return defaultFetch(url, opts);
  };
  const old = app.window.previewVoice("af_alloy", app.window.document.createElement("button"));
  await app.window.previewVoice("am_adam", app.window.document.createElement("button"));
  latePost.resolve({ ok: false, json: async () => ({ detail: "A stale preview failed" }) });
  await old;
  assert.match($app(app, "a11yStatus").textContent, /am_adam/);
  assert.equal($app(app, "errorBanner").hidden, true);
  app.window.close();
});

test("autoplay denial leaves a labeled, replayable preview without changing narration error", async () => {
  const app = await boot();
  app.window.HTMLMediaElement.prototype.play = () => Promise.reject(new Error("Autoplay blocked"));
  app.window.showError("A narration error remains visible");
  await app.window.previewVoice("am_adam", app.window.document.createElement("button"));
  assert.equal($app(app, "previewPlayer").hidden, false);
  assert.match($app(app, "previewPlayer").getAttribute("aria-label"), /am_adam/);
  assert.match($app(app, "previewStatus").textContent, /Press Play/);
  assert.equal($app(app, "errorBanner").textContent, "A narration error remains visible");
  app.window.close();
});

test("old preview completion cannot restore a button reused by a newer audition", async () => {
  const app = await boot();
  const replies = [deferredResponse(), deferredResponse(), deferredResponse()];
  const defaultFetch = app.window.fetch;
  let postCount = 0;
  app.window.fetch = (url, opts = {}) => {
    if (String(url).endsWith("/api/tts/preview") && opts.method === "POST") {
      return replies[postCount++].promise;
    }
    return defaultFetch(url, opts);
  };
  const alloy = app.window.document.createElement("button");
  const adam = app.window.document.createElement("button");
  const first = app.window.previewVoice("af_alloy", alloy);
  const second = app.window.previewVoice("am_adam", adam);
  assert.equal(alloy.disabled, false, "new audition makes the old voice available immediately");
  const third = app.window.previewVoice("af_alloy", alloy);
  assert.equal(alloy.disabled, true);
  replies[0].resolve(previewReply("af_alloy"));
  await first;
  assert.equal(alloy.disabled, true, "old Alloy result cannot reset the current Alloy button");
  replies[1].resolve(previewReply("am_adam"));
  await second;
  replies[2].resolve(previewReply("af_alloy"));
  await third;
  assert.equal(alloy.disabled, false);
  assert.match($app(app, "previewStatus").textContent, /af_alloy/);
  app.window.close();
});

test("voice preview and narration players pause one another", async () => {
  const app = await boot();
  const paused = [];
  app.window.HTMLMediaElement.prototype.pause = function () { paused.push(this.id); };
  $app(app, "previewPlayer").dispatchEvent(new app.window.Event("play"));
  $app(app, "player").dispatchEvent(new app.window.Event("play"));
  assert.deepEqual(paused, ["player", "previewPlayer"]);
  app.window.close();
});
