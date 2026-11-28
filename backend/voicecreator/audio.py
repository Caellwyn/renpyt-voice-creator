"""Turning an engine's raw output into a finished clip.

Every clip is brought to one loudness as it is saved, so lines from different
voices and engines sit at the same level in the game, and installing is a
plain copy. There is no ffmpeg here: soundfile writes OGG Vorbis itself.
"""
from pathlib import Path

import numpy as np
import pyloudnorm
import soundfile as sf

PEAK_CEILING = 0.89         # about -1 dBFS, headroom for the Vorbis encoder
MIN_SECONDS_FOR_LUFS = 0.5  # the loudness meter needs at least a 0.4 s block


def measure(samples: np.ndarray, sr: int) -> float | None:
    """Integrated loudness in LUFS, or None when the clip is too short or silent."""
    if len(samples) < sr * MIN_SECONDS_FOR_LUFS:
        return None
    lufs = pyloudnorm.Meter(sr).integrated_loudness(samples)
    return float(lufs) if np.isfinite(lufs) else None


def write_ogg(dest: Path, samples: np.ndarray, sr: int):
    """Write OGG Vorbis a second at a time. Handing libsndfile a long clip in
    one call overflows its stack and kills the whole process without a
    traceback; a 22-second line did exactly that."""
    with sf.SoundFile(str(dest), "w", samplerate=sr, channels=1, format="OGG", subtype="VORBIS") as f:
        for start in range(0, len(samples), sr):
            f.write(samples[start:start + sr])


def finish(src: Path, dest: Path, target_lufs: float) -> dict:
    """Normalise src and write it to dest as OGG. Returns duration and loudness facts."""
    samples, sr = sf.read(str(src), dtype="float32", always_2d=False)
    if samples.ndim > 1:
        samples = samples.mean(axis=1)
    peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
    before = measure(samples, sr)
    if peak > 0:
        # Short clips can't be metered, so they are set by peak instead.
        gain = 10 ** ((target_lufs - before) / 20) if before is not None else 0.5 / peak
        gain = min(gain, PEAK_CEILING / peak)
        samples = samples * gain
    dest.parent.mkdir(parents=True, exist_ok=True)
    write_ogg(dest, samples, sr)
    return {"duration": round(len(samples) / sr, 3), "loudness_before": before,
            "silent": peak < 1e-4}
