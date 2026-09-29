"""Streaming WAV concatenation for long-script jobs (Step 7).

Standard-library ``wave`` only — no numpy/soundfile, no cloud. Frames are
streamed from each chunk file into the output in blocks, so an enormous
final file is never held in memory more than one block at a time.

Every chunk is asserted to be 24 kHz / mono / PCM_16 (the exact format the
TTS service writes); anything else raises before output is finalised.
"""

from __future__ import annotations

import wave
from pathlib import Path

from backend.app.config import SAMPLE_RATE

_FRAME_BLOCK = 65536  # frames (not bytes) per read/write


def concat_wavs(chunk_paths: list[Path], output_path: Path) -> dict:
    """Concatenate chunk WAVs into one 24 kHz mono PCM_16 WAV.

    Chunks are written in the order given. ``sampwidth`` 2 = 16-bit PCM.
    Returns metadata about the concatenated file.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    total_frames = 0
    with wave.open(str(output_path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.setcomptype("NONE", "not compressed")
        for chunk_path in chunk_paths:
            with wave.open(str(chunk_path), "rb") as src:
                channels = src.getnchannels()
                width = src.getsampwidth()
                rate = src.getframerate()
                if (channels, width, rate) != (1, 2, SAMPLE_RATE):
                    raise ValueError(
                        f"chunk {chunk_path.name}: expected 24 kHz mono PCM_16, "
                        f"got {rate} Hz / {channels}ch / samplewidth={width}"
                    )
                while True:
                    frames = src.readframes(_FRAME_BLOCK)
                    if not frames:
                        break
                    out.writeframes(frames)
                    total_frames += len(frames) // 2
    duration_s = round(total_frames / SAMPLE_RATE, 4)
    return {
        "duration_s": duration_s,
        "frames": total_frames,
        "sample_rate": SAMPLE_RATE,
        "channels": 1,
        "output_path": str(output_path),
    }


def read_wav_info(path: Path) -> dict:
    """Read basic header info from an existing WAV for verification."""
    with wave.open(str(path), "rb") as src:
        return {
            "channels": src.getnchannels(),
            "sample_width": src.getsampwidth(),
            "sample_rate": src.getframerate(),
            "frames": src.getnframes(),
            "duration_s": round(src.getnframes() / src.getframerate(), 4),
        }