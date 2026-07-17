"""Mix assigned vocals over the instrumental with crossfades + loudness norm."""
from __future__ import annotations

import numpy as np

from . import config


def _db_to_gain(db: float) -> float:
    return float(10.0 ** (db / 20.0))


def normalize_loudness(y: np.ndarray, target_lufs: float = config.TARGET_LUFS) -> np.ndarray:
    """Normalise a track to ``target_lufs`` using pyloudnorm (ITU-R BS.1770)."""
    import pyloudnorm as pyln

    if not np.any(y):
        return y
    meter = pyln.Meter(config.SAMPLE_RATE)
    try:
        loudness = meter.integrated_loudness(y)
        if not np.isfinite(loudness):
            return y
        out = pyln.normalize.loudness(y, loudness, target_lufs)
    except Exception:
        return y
    peak = np.max(np.abs(out))
    if peak > 1.0:
        out = out / peak
    return out.astype(np.float32)


def _fade_mask(n_total: int, start: int, end: int, fade: int) -> np.ndarray:
    """Gain envelope: 0 outside [start,end], 1 inside, linear fades at edges."""
    mask = np.zeros(n_total, dtype=np.float32)
    start = max(0, start)
    end = min(n_total, end)
    if end <= start:
        return mask
    mask[start:end] = 1.0
    f = min(fade, (end - start) // 2)
    if f > 0:
        ramp = np.linspace(0.0, 1.0, f, dtype=np.float32)
        mask[start:start + f] = ramp
        mask[end - f:end] = ramp[::-1]
    return mask


def mix_tracks(instrumental: np.ndarray,
               aligned: dict[str, np.ndarray],
               assignments: list[dict]) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    """Return (final_mix, gated_per_singer) at ``config.SAMPLE_RATE``.

    ``gated_per_singer`` holds each singer's audio zeroed outside their assigned
    segments — used both for the mix and for waveform-peak extraction.
    """
    sr = config.SAMPLE_RATE
    n = len(instrumental)
    fade = int(config.CROSSFADE_MS / 1000.0 * sr)

    # Per-singer loudness-normalised source (full length).
    normed = {name: normalize_loudness(_fit(a, n)) for name, a in aligned.items()}

    gated = {name: np.zeros(n, dtype=np.float32) for name in aligned}
    for seg in assignments:
        s = int(round(seg["start"] * sr))
        e = int(round(seg["end"] * sr))
        for name in seg["singers"]:
            if name not in normed:
                continue
            mask = _fade_mask(n, s, e, fade)
            gated[name] += normed[name] * mask

    vocal_gain = _db_to_gain(config.VOCAL_GAIN_DB)
    vocals_sum = np.zeros(n, dtype=np.float32)
    for name, g in gated.items():
        vocals_sum += g
    vocals_sum *= vocal_gain

    mix = instrumental * _db_to_gain(config.INSTRUMENTAL_GAIN_DB) + vocals_sum

    peak = np.max(np.abs(mix)) if mix.size else 0.0
    if peak > 1.0:
        mix = mix / peak
    return mix.astype(np.float32), gated


def waveform_peaks(y: np.ndarray, n_points: int = config.WAVEFORM_PEAKS) -> list[float]:
    """Downsample |y| to ``n_points`` block-max peaks in [0, 1] for the frontend."""
    if len(y) == 0:
        return [0.0] * n_points
    n_points = max(1, min(n_points, len(y)))
    block = int(np.ceil(len(y) / n_points))
    pad = block * n_points - len(y)
    if pad:
        y = np.concatenate([y, np.zeros(pad, dtype=y.dtype)])
    peaks = np.abs(y.reshape(n_points, block)).max(axis=1)
    m = peaks.max()
    if m > 0:
        peaks = peaks / m
    return [round(float(p), 4) for p in peaks]


def _fit(y: np.ndarray, n: int) -> np.ndarray:
    if len(y) >= n:
        return y[:n].astype(np.float32)
    return np.concatenate([y, np.zeros(n - len(y), dtype=np.float32)]).astype(np.float32)
