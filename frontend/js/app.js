"use strict";

const VERIFIED_VOICE = "af_alloy";
const WPM_NARRATION = 160;
const SETTINGS_KEY = "ttsStudio.settings.v1";
const CUSTOM_PRESETS_KEY = "ttsStudio.customPresets.v1";

const BUILTIN_PRESETS = [
  { id: "documentary", name: "Documentary", voice: "am_adam", speed: 0.95 },
  { id: "cinematic", name: "Cinematic", voice: "af_alloy", speed: 0.90 },
  { id: "calm-storytelling", name: "Calm Storytelling", voice: "af_heart", speed: 0.90 },
  { id: "fast-paced", name: "Fast-Paced", voice: "af_aoede", speed: 1.10 },
  { id: "dramatic", name: "Dramatic", voice: "am_echo", speed: 0.90 },
  { id: "educational", name: "Educational", voice: "af_alloy", speed: 0.95 },
];

const el = {
  script: document.getElementById("script"),
  charCount: document.getElementById("charCount"),
  wordCount: document.getElementById("wordCount"),
  estDuration: document.getElementById("estDuration"),
  chunkEstimate: document.getElementById("chunkEstimate"),
  preset: document.getElementById("preset"),
  presetHelp: document.getElementById("presetHelp"),
  presetFeedback: document.getElementById("presetFeedback"),
  customPresets: document.getElementById("customPresets"),
  savePreset: document.getElementById("savePreset"),
  voice: document.getElementById("voice"),
  voiceHint: document.getElementById("voiceHint"),
  speed: document.getElementById("speed"),
  speedValue: document.getElementById("speedValue"),
  speedHint: document.getElementById("speedHint"),
  reset: document.getElementById("reset"),
  voiceSearch: document.getElementById("voiceSearch"),
  langFilters: document.getElementById("langFilters"),
  genderFilters: document.getElementById("genderFilters"),
  voiceInfo: document.getElementById("voiceInfo"),
  voiceGrid: document.getElementById("voiceGrid"),
  selectedVoice: document.getElementById("selectedVoice"),
  selectedVoiceName: document.getElementById("selectedVoiceName"),
  previewStatus: document.getElementById("previewStatus"),
  previewPlayer: document.getElementById("previewPlayer"),
  a11yStatus: document.getElementById("a11yStatus"),
  generate: document.getElementById("generate"),
  errorBanner: document.getElementById("errorBanner"),
  genStatus: document.getElementById("genStatus"),
  genJobId: document.getElementById("genJobId"),
  genMode: document.getElementById("genMode"),
  genChunkInfo: document.getElementById("genChunkInfo"),
  progressBar: document.getElementById("progressBar"),
  cancel: document.getElementById("cancel"),
  player: document.getElementById("player"),
  audioDuration: document.getElementById("audioDuration"),
  download: document.getElementById("download"),
  stEngine: document.getElementById("stEngine"),
  stModel: document.getElementById("stModel"),
  stDevice: document.getElementById("stDevice"),
  stCuda: document.getElementById("stCuda"),
  stVoiceCount: document.getElementById("stVoiceCount"),
  stServer: document.getElementById("stServer"),
};

const state = {
  voices: [],
  customPresets: [],
  selectedVoiceId: VERIFIED_VOICE,
  activePresetId: "none",
  speedMin: 0.5,
  speedMax: 2.0,
  speedStep: 0.05,
  maxTextChars: 5000,
  maxChars: 5000,
  maxSentenceChars: 1200,
  maxLongTextChars: 200000,
  restored: false,
  busy: false,
  audioUrl: null,
  currentJobId: null,
  activeJobSettings: null,
  previewUrl: null,
  previewEpoch: 0,
  previewButton: null,
  langFilter: "All",
  genderFilter: "All",
};

// ------------------------------------------------------------------
// Small utilities
// ------------------------------------------------------------------

function announce(message) {
  el.a11yStatus.textContent = message;
}

function clamp(v, lo, hi) {
  return Math.min(hi, Math.max(lo, v));
}

function formatDuration(seconds) {
  if (seconds == null || !isFinite(seconds) || seconds < 0) return "--";
  const total = Math.round(seconds);
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function formatClock(seconds) {
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

function showError(message) {
  el.errorBanner.textContent = message;
  el.errorBanner.hidden = false;
  announce(message);
}

function clearError() {
  el.errorBanner.hidden = true;
  el.errorBanner.textContent = "";
}

function showPresetFeedback(message) {
  el.presetFeedback.textContent = message;
  el.presetFeedback.hidden = false;
}

function askForName(message, defaultValue) {
  if (typeof window.prompt === "function") {
    return window.prompt(message, defaultValue);
  }
  return defaultValue;
}

function mkButton(label, className, handler) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = className || "btn btn-sm";
  b.textContent = label;
  b.addEventListener("click", handler);
  return b;
}

// ------------------------------------------------------------------
// Current settings
// ------------------------------------------------------------------

function currentSpeed() {
  const s = parseFloat(el.speed.value);
  return isFinite(s) ? clamp(s, state.speedMin, state.speedMax) : 1.0;
}

function allPresets() {
  return [...BUILTIN_PRESETS, ...state.customPresets];
}

function defaultVoiceId() {
  const hasDefault = state.voices.some((v) => v.id === VERIFIED_VOICE);
  return hasDefault ? VERIFIED_VOICE : (state.voices[0] ? state.voices[0].id : VERIFIED_VOICE);
}

function setSpeed(value) {
  el.speed.value = String(clamp(value, state.speedMin, state.speedMax));
  updateSpeedLabel();
  updateCounts();
}

function updateSpeedLabel() {
  el.speedValue.textContent = `${currentSpeed().toFixed(2)}×`;
  el.speed.setAttribute(
    "aria-valuetext",
    `${currentSpeed().toFixed(2)} times normal speed`,
  );
}

// Apply a voice without touching the preset state.
function applyVoice(id) {
  const v = state.voices.find((x) => x.id === id);
  if (!v) return false;
  state.selectedVoiceId = id;
  el.selectedVoiceName.textContent = v.name;
  el.selectedVoice.textContent = "";
  el.selectedVoice.append("Selected voice: ");
  el.selectedVoice.append(el.selectedVoiceName);
  syncVoiceSelect();
  renderVoiceGrid();
  return true;
}

function onSettingsChanged() {
  const wasSet = state.activePresetId !== "none";
  state.activePresetId = "none";
  renderPresetSelect();
  saveSettings();
  if (wasSet) showPresetFeedback("Settings changed — preset cleared.");
}

// ------------------------------------------------------------------
// Persistence (localStorage only)
// ------------------------------------------------------------------

function loadSettings() {
  try {
    const raw = localStorage.getItem(SETTINGS_KEY);
    if (raw) {
      const data = JSON.parse(raw);
      if (data && typeof data === "object") return data;
    }
  } catch (_) { /* storage unavailable */ }
  return null;
}

function saveSettings() {
  const data = {
    voice: state.selectedVoiceId,
    speed: currentSpeed(),
    preset: state.activePresetId,
  };
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(data));
  } catch (_) { /* storage unavailable */ }
}

function loadCustomPresets() {
  try {
    const raw = localStorage.getItem(CUSTOM_PRESETS_KEY);
    if (raw) {
      const list = JSON.parse(raw);
      if (Array.isArray(list)) return list;
    }
  } catch (_) { /* storage unavailable */ }
  return [];
}

function saveCustomPresets() {
  try {
    localStorage.setItem(CUSTOM_PRESETS_KEY, JSON.stringify(state.customPresets));
  } catch (_) { /* storage unavailable */ }
}

function applyStoredSettings() {
  const stored = loadSettings();
  if (!stored) {
    applyVoice(VERIFIED_VOICE);
    setSpeed(1.0);
    state.activePresetId = "none";
    renderPresetSelect();
    saveSettings();
    return;
  }
  const voiceOk = state.voices.some((v) => v.id === stored.voice);
  applyVoice(voiceOk ? stored.voice : defaultVoiceId());
  const speed = Number(stored.speed);
  setSpeed(isFinite(speed) ? speed : 1.0);
  let preset = stored.preset || "none";
  if (preset !== "none" && !allPresets().some((p) => p.id === preset)) preset = "none";
  state.activePresetId = preset;
  el.preset.value = preset;
  saveSettings();
}

// ------------------------------------------------------------------
// Presets
// ------------------------------------------------------------------

function renderPresetSelect() {
  const sel = el.preset;
  sel.textContent = "";

  const optNone = document.createElement("option");
  optNone.value = "none";
  optNone.textContent = "None (manual)";
  sel.appendChild(optNone);

  const gBuiltins = document.createElement("optgroup");
  gBuiltins.label = "Presets";
  for (const p of BUILTIN_PRESETS) {
    const o = document.createElement("option");
    o.value = p.id;
    o.textContent = p.name;
    gBuiltins.appendChild(o);
  }
  sel.appendChild(gBuiltins);

  if (state.customPresets.length) {
    const gCustom = document.createElement("optgroup");
    gCustom.label = "Custom";
    for (const p of state.customPresets) {
      const o = document.createElement("option");
      o.value = p.id;
      o.textContent = p.name;
      gCustom.appendChild(o);
    }
    sel.appendChild(gCustom);
  }

  const activeExists = allPresets().some((p) => p.id === state.activePresetId);
  sel.value = state.activePresetId !== "none" && activeExists ? state.activePresetId : "none";
}

function applyPreset(p, announceIt = true) {
  const voiceOk = state.voices.some((v) => v.id === p.voice);
  const voice = voiceOk ? p.voice : state.selectedVoiceId;
  applyVoice(voice);
  setSpeed(p.speed);
  state.activePresetId = p.id;
  el.preset.value = p.id;
  saveSettings();
  const v = state.voices.find((x) => x.id === voice);
  const vName = v ? v.name : voice;
  const message =
    `Preset "${p.name}" applied — voice: ${vName}, speed: ${currentSpeed().toFixed(2)}×.`;
  showPresetFeedback(message);
  if (announceIt) announce(message);
}

function renderCustomPresets() {
  el.customPresets.textContent = "";
  if (state.customPresets.length === 0) {
    const empty = document.createElement("p");
    empty.className = "field-help";
    empty.textContent = "No custom presets yet — configure voice + speed, then save one.";
    el.customPresets.appendChild(empty);
    return;
  }
  for (const p of state.customPresets) {
    const row = document.createElement("div");
    row.className = "custom-preset";
    row.dataset.id = p.id;

    const info = document.createElement("div");
    info.className = "custom-preset-info";
    const name = document.createElement("strong");
    name.className = "custom-preset-name";
    name.textContent = p.name;
    const v = state.voices.find((x) => x.id === p.voice);
    const meta = document.createElement("span");
    meta.className = "custom-preset-meta";
    meta.textContent = `${v ? v.name : p.voice} · ${p.speed.toFixed(2)}×`;
    info.append(name, meta);

    const actions = document.createElement("div");
    actions.className = "custom-preset-actions";
    actions.append(
      mkButton("Apply", "btn btn-sm btn-primary", () => applyPreset(p, true)),
      mkButton("Rename", "btn btn-sm", () => renamePreset(p)),
      mkButton("Delete", "btn btn-sm", () => deletePreset(p)),
    );

    row.append(info, actions);
    el.customPresets.appendChild(row);
  }
}

function saveCurrentAsPreset() {
  const name = askForName("Save current settings as preset", "");
  if (name == null) return;
  const trimmed = name.trim();
  if (!trimmed) {
    showError("Preset name cannot be empty.");
    return;
  }
  const preset = {
    id: `custom_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`,
    name: trimmed,
    voice: state.selectedVoiceId,
    speed: currentSpeed(),
    custom: true,
  };
  state.customPresets.push(preset);
  saveCustomPresets();
  renderPresetSelect();
  renderCustomPresets();
  state.activePresetId = preset.id;
  el.preset.value = preset.id;
  saveSettings();
  showPresetFeedback(
    `Saved custom preset "${preset.name}" (${preset.voice}, ${preset.speed.toFixed(2)}×).`,
  );
}

function renamePreset(p) {
  const name = askForName("Rename preset", p.name);
  if (name == null) return;
  const trimmed = name.trim();
  if (!trimmed) {
    showError("Preset name cannot be empty.");
    return;
  }
  p.name = trimmed;
  saveCustomPresets();
  renderCustomPresets();
  renderPresetSelect();
  showPresetFeedback(`Renamed preset to "${trimmed}".`);
}

function deletePreset(p) {
  state.customPresets = state.customPresets.filter((x) => x.id !== p.id);
  saveCustomPresets();
  if (state.activePresetId === p.id) {
    state.activePresetId = "none";
    saveSettings();
  }
  renderCustomPresets();
  renderPresetSelect();
  showPresetFeedback(`Deleted preset "${p.name}".`);
}

function resetSettings() {
  applyVoice(VERIFIED_VOICE);
  setSpeed(1.0);
  state.activePresetId = "none";
  renderPresetSelect();
  saveSettings();
  showPresetFeedback(
    "Settings reset — voice: af_alloy, speed: 1.00×, preset: none. Custom presets kept.",
  );
  announce("Settings reset to defaults.");
}

// ------------------------------------------------------------------
// Voice Library
// ------------------------------------------------------------------

function syncVoiceSelect() {
  el.voice.value = state.selectedVoiceId;
}

function populateVoiceSelect() {
  el.voice.textContent = "";
  for (const v of state.voices) {
    const o = document.createElement("option");
    o.value = v.id;
    o.textContent = `${v.name} (${v.id})`;
    el.voice.appendChild(o);
  }
  syncVoiceSelect();
}

function uniqueValues(key) {
  return Array.from(new Set(state.voices.map((v) => v[key]).filter(Boolean))).sort();
}

function renderFilterGroup(container, key, value, handler) {
  container.textContent = "";
  const values = ["All", ...uniqueValues(key)];
  for (const val of values) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "chip";
    if (val === value) btn.classList.add("chip-active");
    btn.textContent = val;
    btn.addEventListener("click", () => {
      handler(val);
      renderChips();
      renderVoiceGrid();
    });
    container.appendChild(btn);
  }
}

function renderChips() {
  renderFilterGroup(el.langFilters, "language_label", state.langFilter, (v) => { state.langFilter = v; });
  renderFilterGroup(el.genderFilters, "gender", state.genderFilter, (v) => { state.genderFilter = v; });
}

function filteredVoices() {
  const q = el.voiceSearch.value.trim().toLowerCase();
  return state.voices.filter((v) => {
    if (state.langFilter !== "All" && v.language_label !== state.langFilter) return false;
    if (state.genderFilter !== "All" && v.gender !== state.genderFilter) return false;
    if (q) {
      const haystack = [v.id, v.name, v.language, v.language_label, v.gender, v.description]
        .join(" ")
        .toLowerCase();
      if (!haystack.includes(q)) return false;
    }
    return true;
  });
}

function selectVoice(id, announceChange = true) {
  const v = state.voices.find((x) => x.id === id);
  if (!v) return;
  applyVoice(id);
  onSettingsChanged();
  clearError();
  if (announceChange) announce(`Selected voice ${v.name} (${id})`);
}

function restorePreviewButton(btn) {
  btn.textContent = "Preview";
  btn.classList.remove("btn-loading");
  btn.disabled = false;
}

function setPreviewStatus(message, isError = false) {
  el.previewStatus.textContent = message;
  el.previewStatus.classList.toggle("is-error", isError);
  announce(message);
}

function clearPreviewPlayback() {
  el.previewPlayer.pause();
  el.previewPlayer.removeAttribute("src");
  el.previewPlayer.hidden = true;
  if (state.previewUrl) {
    URL.revokeObjectURL(state.previewUrl);
    state.previewUrl = null;
  }
}

async function previewVoice(id, btn) {
  if (btn.disabled) return;
  const speed = currentSpeed();
  // A newer audition owns the player, even while an older request is in flight.
  const epoch = ++state.previewEpoch;
  const isCurrent = () => epoch === state.previewEpoch;
  if (state.previewButton) restorePreviewButton(state.previewButton);
  state.previewButton = btn;
  btn.disabled = true;
  btn.classList.add("btn-loading");
  btn.textContent = "Generating…";
  clearPreviewPlayback();
  const label = `${id} · ${speed.toFixed(2)}×`;
  setPreviewStatus(`Preparing preview: ${label}`);
  try {
    const res = await fetch("/api/tts/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ voice: id, speed }),
    });
    const body = await res.json().catch(() => ({}));
    if (!isCurrent()) return;
    if (!res.ok) {
      throw new Error(typeof body.detail === "string" ? body.detail : "Preview request failed.");
    }
    if (body.status === "queued") {
      const job = await pollUntilDone(body.job_id, { onProgress: null, isCurrent });
      if (!isCurrent() || !job) return;
      if (job.status === "cancelled") {
        setPreviewStatus(`Preview cancelled: ${label}`);
        return;
      }
    }
    const fres = await fetch(body.audio_url);
    if (!isCurrent()) return;
    if (!fres.ok) throw new Error(`Preview audio request failed: HTTP ${fres.status}`);
    const blob = await fres.blob();
    if (!isCurrent()) return;
    state.previewUrl = URL.createObjectURL(blob);
    el.previewPlayer.src = state.previewUrl;
    el.previewPlayer.setAttribute("aria-label", `Voice preview: ${label}`);
    el.previewPlayer.hidden = false;
    try {
      await el.previewPlayer.play();
      if (isCurrent()) setPreviewStatus(`Playing preview: ${label}`);
    } catch {
      if (isCurrent()) setPreviewStatus(`Preview ready: ${label}. Press Play to listen.`);
    }
  } catch (err) {
    if (isCurrent()) setPreviewStatus(`Preview failed: ${err.message || "Please try again."}`, true);
  } finally {
    // Do not let an older invocation re-enable a button owned by a newer one.
    if (isCurrent()) {
      restorePreviewButton(btn);
      state.previewButton = null;
    }
  }
}

function renderVoiceGrid() {
  const list = filteredVoices();
  el.voiceGrid.textContent = "";
  if (list.length === 0) {
    const empty = document.createElement("p");
    empty.className = "field-help";
    empty.textContent = "No voices match your search.";
    el.voiceGrid.appendChild(empty);
    return;
  }
  for (const v of list) {
    const card = document.createElement("article");
    card.className = "voice-card";
    card.dataset.voiceId = v.id;
    card.setAttribute("role", "option");
    card.setAttribute("aria-selected", String(v.id === state.selectedVoiceId));
    if (v.id === state.selectedVoiceId) card.classList.add("selected");

    const top = document.createElement("div");
    top.className = "voice-card-top";
    const name = document.createElement("span");
    name.className = "voice-name";
    name.textContent = v.name;
    const idEl = document.createElement("span");
    idEl.className = "voice-id";
    idEl.textContent = v.id;
    top.append(name, idEl);

    const desc = document.createElement("p");
    desc.className = "voice-desc";
    desc.textContent = v.description;

    const tags = document.createElement("div");
    tags.className = "voice-tags";
    for (const t of [v.language_label, v.gender]) {
      const tag = document.createElement("span");
      tag.className = "tag";
      tag.textContent = t;
      tags.appendChild(tag);
    }

    const actions = document.createElement("div");
    actions.className = "voice-card-actions";
    const previewBtn = document.createElement("button");
    previewBtn.type = "button";
    previewBtn.className = "btn btn-sm";
    previewBtn.textContent = "Preview";
    previewBtn.setAttribute("aria-label", `Preview voice ${v.name} at current speed`);
    previewBtn.addEventListener("click", () => previewVoice(v.id, previewBtn));
    const selectBtn = document.createElement("button");
    selectBtn.type = "button";
    selectBtn.className = "btn btn-sm btn-primary";
    selectBtn.textContent = v.id === state.selectedVoiceId ? "Selected" : "Select";
    selectBtn.addEventListener("click", () => selectVoice(v.id));
    actions.append(previewBtn, selectBtn);

    card.append(top, desc, tags, actions);
    el.voiceGrid.appendChild(card);
  }
}

function populateVoices(voices) {
  state.voices = voices;
  if (!voices.some((v) => v.id === state.selectedVoiceId)) {
    state.selectedVoiceId = defaultVoiceId();
  }
  populateVoiceSelect();
  el.voiceInfo.textContent = `${voices.length} voices loaded from the local engine.`;
  el.stVoiceCount.textContent = voices.length;
  applyStoredSettings();
  renderChips();
  renderVoiceGrid();
}

async function loadVoices() {
  try {
    const res = await fetch("/api/tts/voices");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    const voices = Array.isArray(data.voices) ? data.voices : [];
    if (voices.length === 0) throw new Error("Backend returned no voices.");
    populateVoices(voices);
  } catch (err) {
    el.voiceInfo.textContent = "Unable to load voices from backend.";
    showError("Could not load the Voice Library. Check the local server.");
  }
}

async function loadEngineStatus() {
  try {
    const res = await fetch("/api/tts/status");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    el.stEngine.textContent = data.engine || "--";
    el.stModel.textContent = data.model || "--";
    const gpu = data.gpu_name || (data.cuda_available ? "CUDA" : "CPU");
    el.stDevice.textContent = gpu && data.device === "cuda" ? gpu : data.device || "--";
    el.stCuda.textContent = data.cuda_available ? "Available" : "Unavailable";
    el.stServer.textContent = "Online";

    state.speedMin = data.speed_min ?? 0.5;
    state.speedMax = data.speed_max ?? 2.0;
    state.speedStep = data.speed_step ?? 0.05;
    state.maxTextChars = data.max_text_chars ?? 5000;
    state.maxChars = data.max_chars ?? 5000;
    state.maxSentenceChars = data.max_sentence_chars ?? 1200;
    state.maxLongTextChars = data.max_long_text_chars ?? 200000;
    el.speed.min = String(state.speedMin);
    el.speed.max = String(state.speedMax);
    el.speed.step = String(state.speedStep);
    el.speedHint.textContent =
      `Backend range ${state.speedMin.toFixed(2)}×–${state.speedMax.toFixed(2)}× — updated live from the local engine.`;
    setSpeed(currentSpeed());
    updateCounts();
  } catch (err) {
    el.stServer.textContent = "Unreachable";
    el.stEngine.textContent = "--";
    el.stModel.textContent = "--";
    el.stDevice.textContent = "--";
    el.stCuda.textContent = "--";
    showError("Backend unavailable. Is the server running?");
  }
}

// ------------------------------------------------------------------
// Generation
// ------------------------------------------------------------------

function isLongScript(text) {
  return text.trim().length > state.maxTextChars;
}

function estimateChunks(text) {
  const trimmed = text.trim();
  if (!trimmed) return 0;
  return Math.max(1, Math.ceil(trimmed.length / state.maxChars));
}

function updateModeIndicator() {
  const text = el.script.value.trim();
  if (state.busy && state.activeJobSettings) {
    return; // generation state owns the field while a job is running
  }
  if (!text) {
    el.genMode.textContent = "Mode: idle";
    el.genMode.classList.remove("gen-mode-long");
  } else if (isLongScript(text)) {
    const n = estimateChunks(text);
    el.genMode.textContent = `Mode: long job — ${n} chunk${n === 1 ? "" : "s"}, synthesized sequentially.`;
    el.genMode.classList.add("gen-mode-long");
  } else {
    el.genMode.textContent = "Mode: single request (short script).";
    el.genMode.classList.remove("gen-mode-long");
  }
}

function updateCounts() {
  const text = el.script.value;
  const chars = text.length;
  const words = text.trim() ? text.trim().split(/\s+/).length : 0;
  el.charCount.textContent = `Characters: ${chars}`;
  el.wordCount.textContent = `Words: ${words}`;

  const speed = currentSpeed();
  if (words === 0) {
    el.estDuration.textContent = "Estimated duration: --";
    el.chunkEstimate.textContent = "Estimated chunks: --";
  } else {
    const seconds = (words / WPM_NARRATION) * 60 / speed;
    el.estDuration.textContent = `Estimated duration: ~${formatClock(seconds)}`;
    const chunks = estimateChunks(text);
    el.chunkEstimate.textContent = `Estimated chunks: ~${chunks}`;
  }
  updateModeIndicator();
}

function setProgress(percent, tone) {
  const p = Math.max(0, Math.min(100, percent));
  const bar = el.progressBar;
  bar.style.width = `${p}%`;
  bar.classList.remove("done", "failed", "cancelled");
  if (tone) bar.classList.add(tone);
  el.progressBar.setAttribute("aria-valuenow", String(Math.round(p)));
}

function setStatus(text, jobId) {
  el.genStatus.textContent = text;
  el.genJobId.textContent = jobId ? `job ${jobId}` : "";
}

function setBusy(busy) {
  state.busy = busy;
  const controls = [el.generate, el.speed, el.preset, el.voice, el.reset, el.savePreset];
  for (const c of controls) c.disabled = busy;
  const longRunning = busy && !!(state.activeJobSettings && state.activeJobSettings.isLong);
  el.cancel.disabled = !longRunning;
  el.download.disabled = !state.audioUrl;
  el.generate.textContent = busy ? "Generating…" : "Generate Audio";
  if (busy || !state.audioUrl) {
    el.download.setAttribute("aria-disabled", "true");
  } else {
    el.download.removeAttribute("aria-disabled");
  }
  if (!busy) updateModeIndicator();
}

function resetAudio() {
  if (state.audioUrl) {
    URL.revokeObjectURL(state.audioUrl);
    state.audioUrl = null;
  }
  el.player.removeAttribute("src");
  el.player.value = 0;
  el.audioDuration.textContent = "Duration: --";
}

function updateProgressUI(job) {
  const pct = job.progress_percent != null
    ? job.progress_percent
    : (job.progress != null ? job.progress * 100 : 0);
  if (job.status !== "cancelled") setProgress(pct);
  if (job.type === "long" && job.total_chunks) {
    const current = job.current_chunk || 0;
    const done = job.completed_chunks || 0;
    el.genChunkInfo.textContent =
      `Chunk ${current} of ${job.total_chunks} · ${done} completed · ${Math.round(pct)}%`;
  } else if (job.status === "processing" || job.status === "queued") {
    el.genChunkInfo.textContent = `Progress ${Math.round(pct)}%`;
  }
}

async function pollUntilDone(jobId, { onProgress = updateProgressUI, isCurrent = () => true } = {}) {
  for (;;) {
    if (!isCurrent()) return null;
    const res = await fetch(`/api/tts/jobs/${jobId}`);
    if (!isCurrent()) return null;
    if (!res.ok) throw new Error(`Job status request failed: HTTP ${res.status}`);
    const job = await res.json();
    if (!isCurrent()) return null;
    if (onProgress) onProgress(job);
    if (job.status === "completed") return job;
    if (job.status === "cancelled") return job;
    if (job.status === "failed") {
      throw new Error(`TTS failed: ${job.error || "unknown error"}`);
    }
    await new Promise((r) => setTimeout(r, 700));
  }
}

async function handleAudioReady(job) {
  setProgress(100, "done");
  setStatus("Completed");
  if (job.type === "long" && job.total_chunks) {
    el.genChunkInfo.textContent =
      `${job.total_chunks} chunk${job.total_chunks === 1 ? "" : "s"} concatenated · ${formatDuration(job.duration_s)}`;
  } else {
    el.genChunkInfo.textContent = "";
  }
  const res = await fetch(`/api/tts/jobs/${job.job_id}/audio`);
  if (!res.ok) throw new Error(`Download failed: HTTP ${res.status}`);
  const blob = await res.blob();
  resetAudio();
  state.audioUrl = URL.createObjectURL(blob);
  el.player.src = state.audioUrl;
  el.player.load();
  el.audioDuration.textContent =
    job.duration_s != null ? `Duration: ${formatDuration(job.duration_s)}` : "Duration: --";
  setBusy(false);
  announce("Audio ready.");
}

async function generate() {
  clearError();
  const text = el.script.value.trim();
  if (!text) {
    showError("Please enter a script before generating.");
    el.script.focus();
    return;
  }
  if (state.busy) return;
  if (!state.selectedVoiceId) {
    showError("Please select a voice first.");
    return;
  }
  if (text.length > state.maxLongTextChars) {
    showError(
      `Script is too long: maximum ${state.maxLongTextChars.toLocaleString()} characters.`,
    );
    return;
  }

  // Capture voice + speed at submit so changing the UI mid-run cannot alter
  // an already-running job.
  const isLong = isLongScript(text);
  const settings = {
    voice: state.selectedVoiceId,
    speed: currentSpeed(),
    isLong,
  };
  state.activeJobSettings = settings;
  state.currentJobId = null;
  const payload = { text, voice: settings.voice, speed: settings.speed };
  const endpoint = isLong ? "/api/tts/synthesize-long" : "/api/tts/synthesize";

  setBusy(true);
  setProgress(0);
  el.genMode.textContent = isLong
    ? `Mode: long job — ${estimateChunks(text)} chunks (running).`
    : "Mode: single request (running).";
  el.genMode.classList.toggle("gen-mode-long", isLong);
  el.genChunkInfo.textContent = isLong
    ? `Preparing long job (~${estimateChunks(text)} chunks)…`
    : "";
  setStatus("Submitting…");
  resetAudio();

  try {
    const res = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) {
      const detail = body.detail;
      const msg = typeof detail === "string" ? detail : "Synthesis request rejected.";
      throw new Error(msg);
    }
    const jobId = body.job_id;
    state.currentJobId = jobId;
    setStatus(isLong ? "Queued (long job)" : "Queued", jobId);
    setProgress(2);
    const job = await pollUntilDone(jobId);
    if (job.status === "cancelled") {
      setProgress(0, "cancelled");
      setStatus("Cancelled", jobId);
      el.genChunkInfo.textContent = "Generation cancelled — no audio was produced.";
      setBusy(false);
      announce("Generation cancelled.");
      return;
    }
    await handleAudioReady(job);
  } catch (err) {
    setProgress(0, "failed");
    setStatus("Failed", state.currentJobId);
    showError(err.message || "Something went wrong. Please try again.");
    setBusy(false);
  }
}

async function cancelGeneration() {
  const jobId = state.currentJobId;
  if (!jobId || el.cancel.disabled) return;
  el.cancel.disabled = true;
  setStatus("Cancelling…", jobId);
  announce("Cancellation requested.");
  try {
    const res = await fetch(`/api/tts/jobs/${jobId}/cancel`, { method: "POST" });
    if (!res.ok && res.status !== 404) {
      throw new Error(`HTTP ${res.status}`);
    }
  } catch (err) {
    showError(`Cancel request failed: ${err.message}`);
  }
}

function downloadWav() {
  if (!state.audioUrl) return;
  const a = document.createElement("a");
  a.href = state.audioUrl;
  const voice =
    (state.activeJobSettings && state.activeJobSettings.voice) || state.selectedVoiceId;
  a.download = state.currentJobId
    ? `tts-${voice}-${state.currentJobId.slice(0, 8)}.wav`
    : "tts-audio.wav";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

// ------------------------------------------------------------------
// Wiring
// ------------------------------------------------------------------

function init() {
  state.customPresets = loadCustomPresets();
  renderPresetSelect();
  renderCustomPresets();

  el.script.addEventListener("input", updateCounts);
  el.speed.addEventListener("input", () => {
    updateSpeedLabel();
    updateCounts();
    onSettingsChanged();
  });
  el.voiceSearch.addEventListener("input", renderVoiceGrid);
  // Comparing a sample while narration plays should never mix both voices.
  el.previewPlayer.addEventListener("play", () => el.player.pause());
  el.player.addEventListener("play", () => el.previewPlayer.pause());
  el.generate.addEventListener("click", generate);
  el.cancel.addEventListener("click", cancelGeneration);
  el.download.addEventListener("click", downloadWav);
  el.voice.addEventListener("change", () => selectVoice(el.voice.value, false));
  el.preset.addEventListener("change", () => {
    const id = el.preset.value;
    if (id === "none") {
      onSettingsChanged();
      return;
    }
    const p = allPresets().find((x) => x.id === id);
    if (p) applyPreset(p, true);
  });
  el.savePreset.addEventListener("click", saveCurrentAsPreset);
  el.reset.addEventListener("click", resetSettings);
  el.player.addEventListener("loadedmetadata", () => {
    if (el.audioDuration.textContent === "Duration: --" && isFinite(el.player.duration)) {
      el.audioDuration.textContent = `Duration: ${formatDuration(el.player.duration)}`;
    }
  });

  setBusy(false);
  updateCounts();
  updateSpeedLabel();
  loadEngineStatus();
  loadVoices();
}

init();