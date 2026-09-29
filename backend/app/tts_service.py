import json
import logging
import os
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from backend.app.config import (
    REPO_ID,
    LANG_CODE,
    SAMPLE_RATE,
    OUTPUT_DIR,
    MODELS_DIR,
    VOICE_MANIFEST_PATH,
    KOKORO_VERSION,
    MAX_TEXT_CHARS,
    MIN_SPEED,
    MAX_SPEED,
)

logger = logging.getLogger("tts")

# Official Kokoro voice naming convention (hexgrad/Kokoro-82M):
#   first letter  = language family, second letter = gender (f/m),
#   suffix        = voice name,  e.g. af_alloy = American English, female, "Alloy".
LANG_LABELS = {
    "a": "American English",
    "b": "British English",
    "e": "Spanish",
    "f": "French",
    "h": "Hindi",
    "i": "Italian",
    "p": "Brazilian Portuguese",
    "j": "Japanese",
    "z": "Mandarin Chinese",
}

LANG_CODES = {
    "a": "en-US",
    "b": "en-GB",
    "e": "es",
    "f": "fr-FR",
    "h": "hi",
    "i": "it",
    "p": "pt-BR",
    "j": "ja",
    "z": "zh-CN",
}


class TTSService:
    _instance: "TTSService | None" = None
    _init_lock = threading.Lock()

    def __new__(cls) -> "TTSService":
        with cls._init_lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._initialised = False
        return cls._instance

    def __init__(self) -> None:
        if self._initialised:
            return
        self._initialised = True
        self._device = self._select_device()
        self._pipeline = None
        self._loaded = False
        self._load_lock = threading.Lock()
        self._model_load_s: float | None = None
        self._voices: list[str] = []
        self._voices_lock = threading.Lock()

    @property
    def device(self) -> str:
        return self._device

    @property
    def loaded(self) -> bool:
        return self._loaded

    @property
    def model_load_s(self) -> float | None:
        return self._model_load_s

    @property
    def voice_count(self) -> int:
        with self._voices_lock:
            return len(self._voices)

    def get_voices(self) -> list[str]:
        self._ensure_voices_discovered()
        with self._voices_lock:
            return list(self._voices)

    def voice_metadata(self) -> list[dict]:
        """Structured metadata for every available voice.

        Gender and language are derived only from the official Kokoro voice
        naming convention (prefix letter + f/m). No personality traits are
        invented; anything unknowable is reported as "unknown".
        """
        self._ensure_voices_discovered()
        with self._voices_lock:
            ids = list(self._voices)
        voices = []
        for vid in ids:
            lang_letter = vid[0] if vid else "?"
            gender_char = vid[1] if len(vid) > 1 else "?"
            gender = (
                "female" if gender_char == "f"
                else "male" if gender_char == "m"
                else "unknown"
            )
            language = LANG_CODES.get(lang_letter, "unknown")
            language_label = LANG_LABELS.get(lang_letter, "Unknown")
            name = vid.split("_", 1)[-1].title() if "_" in vid else vid
            voices.append({
                "id": vid,
                "name": name,
                "language": language,
                "language_label": language_label,
                "gender": gender,
                "description": f"{language_label} {gender} voice.",
                "available": True,
            })
        return voices

    def validate(self, text: str, voice: str, speed: float) -> None:
        text = text.strip()
        if not text:
            raise ValueError("Text must not be empty or whitespace-only.")
        if len(text) > MAX_TEXT_CHARS:
            raise ValueError(f"Text exceeds maximum length of {MAX_TEXT_CHARS} characters.")
        self.validate_voice_speed(voice, speed)

    def validate_voice_speed(self, voice: str, speed: float) -> None:
        """Validate voice + speed without the short-text length limit.

        Used by the long-script route, which has its own (much larger)
        character ceiling.
        """
        self._ensure_voices_discovered()
        with self._voices_lock:
            if voice not in self._voices:
                raise ValueError(
                    f'Voice "{voice}" is not available. '
                    f"Choose from: {', '.join(self._voices)}"
                )
        if not (MIN_SPEED <= speed <= MAX_SPEED):
            raise ValueError(
                f"Speed {speed} is out of range [{MIN_SPEED}, {MAX_SPEED}]."
            )

    def synthesize(
        self,
        text: str,
        voice: str,
        speed: float,
        output_path: Path,
    ) -> dict:
        self._ensure_loaded()
        t0 = time.perf_counter()
        chunks = [
            res.audio.detach().cpu().numpy()
            for res in self._pipeline(text.strip(), voice=voice, speed=speed)
        ]
        gen_s = time.perf_counter() - t0
        audio = np.concatenate(chunks)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(output_path), audio, SAMPLE_RATE)
        duration_s = round(len(audio) / SAMPLE_RATE, 4)
        return {
            "generation_s": round(gen_s, 4),
            "duration_s": duration_s,
            "sample_rate": SAMPLE_RATE,
            "channels": 1,
            "output_path": str(output_path),
        }

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    @staticmethod
    def _select_device() -> str:
        import torch

        if torch.cuda.is_available():
            gpu = torch.cuda.get_device_name(0)
            cap = torch.cuda.get_device_capability(0)
            logger.info(
                "CUDA available — GPU: %s  CC: %d.%d  PyTorch CUDA: %s",
                gpu, cap[0], cap[1], torch.version.cuda,
            )
            return "cuda"
        logger.warning("CUDA NOT available — falling back to CPU.")
        return "cpu"

    def _ensure_voices_discovered(self) -> None:
        with self._voices_lock:
            if self._voices:
                return
        voices = self._load_manifest()
        if voices:
            with self._voices_lock:
                self._voices = voices
            return
        try:
            voices = self._discover_voices_from_repo()
        except Exception as exc:
            logger.warning("Repo listing failed (%s) — scanning local cache", exc)
            voices = self._discover_voices_from_cache()
        with self._voices_lock:
            self._voices = voices
        if voices:
            self._save_manifest(voices)
        logger.info("Discovered %d English (American) voices.", len(voices))

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._load_lock:
            if self._loaded:
                return
            self._ensure_voices_discovered()
            t0 = time.perf_counter()
            from kokoro import KPipeline

            logger.info("Loading Kokoro pipeline (repo=%s, device=%s) ...", REPO_ID, self._device)
            self._pipeline = KPipeline(
                lang_code=LANG_CODE,
                repo_id=REPO_ID,
                device=self._device,
            )
            self._model_load_s = round(time.perf_counter() - t0, 3)
            self._loaded = True
            logger.info(
                "Model loaded in %.3fs  device=%s  kokoro=%s",
                self._model_load_s, self._device, KOKORO_VERSION,
            )

    # ---- voice discovery ------------------------------------------------

    def _discover_voices_from_repo(self) -> list[str]:
        from huggingface_hub import list_repo_files

        files = list_repo_files(REPO_ID)
        all_voices = sorted(
            f.rsplit("/", 1)[-1][:-3]
            for f in files
            if f.startswith("voices/") and f.endswith(".pt")
        )
        en_voices = sorted(v for v in all_voices if v.startswith(("af_", "am_")))
        return en_voices

    def _discover_voices_from_cache(self) -> list[str]:
        hf_home = Path(
            os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")
        )
        repo_dir = hf_home / "hub" / "models--hexgrad--Kokoro-82M"
        voices: set[str] = set()
        if repo_dir.exists():
            for pt in (repo_dir / "snapshots").rglob("voices/*.pt"):
                voices.add(pt.stem)
        en_voices = sorted(v for v in voices if v.startswith(("af_", "am_")))
        return en_voices

    def _load_manifest(self) -> list[str] | None:
        if not VOICE_MANIFEST_PATH.exists():
            return None
        try:
            data = json.loads(VOICE_MANIFEST_PATH.read_text())
            return data["en_voices"]
        except (json.JSONDecodeError, KeyError):
            return None

    def _save_manifest(self, en_voices: list[str]) -> None:
        VOICE_MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
        VOICE_MANIFEST_PATH.write_text(
            json.dumps({"repo_id": REPO_ID, "en_voices": en_voices}, indent=2)
        )
        logger.info("Voice manifest written to %s", VOICE_MANIFEST_PATH)
