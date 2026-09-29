import time
from pathlib import Path

import numpy as np
import soundfile as sf
from huggingface_hub import list_repo_files
from kokoro import KPipeline

REPO_ID = "hexgrad/Kokoro-82M"
TEXT = "Welcome to History Scribbles Through Time. This is a test of my completely offline AI narration system."
OUT = Path("data/output/step2_test.wav")
SAMPLE_RATE = 24000

if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)

    t0 = time.perf_counter()
    pipeline = KPipeline(lang_code="a", repo_id=REPO_ID, device="cuda")
    model_load_s = time.perf_counter() - t0

    repo_files = list_repo_files(REPO_ID)
    all_voices = sorted(
        f.rsplit("/", 1)[-1][:-3] for f in repo_files if f.startswith("voices/") and f.endswith(".pt")
    )
    en_voices = sorted(v for v in all_voices if v.startswith(("af_", "am_")))
    voice = next((v for v in en_voices if v.startswith("af_")), en_voices[0] if en_voices else None)
    if voice is None:
        raise SystemExit("No English voices found in repo.")

    print("Total voices in repo:", len(all_voices))
    print("English (American) voices:", len(en_voices))
    print("English voice list:", ", ".join(en_voices))
    print("Selected voice:", voice)

    on_cuda = next(pipeline.model.parameters()).is_cuda
    print("Kokoro model loaded on CUDA:", on_cuda)

    t1 = time.perf_counter()
    chunks = [res.audio.detach().cpu().numpy() for res in pipeline(TEXT, voice=voice, speed=1.0)]
    gen_s = time.perf_counter() - t1

    audio = np.concatenate(chunks)
    sf.write(str(OUT), audio, SAMPLE_RATE)

    print("Model load time (s):", round(model_load_s, 3))
    print("Generation time (s):", round(gen_s, 3))
    print("WAV path:", OUT.resolve())