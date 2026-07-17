"""Align a singer recording to the reference vocal timeline.

Strategy:
  1. Compute chroma for both signals and cross-correlate to find a single
     global offset. If the normalised correlation peak is confident, just pad /
     trim the recording by that offset.
  2. Otherwise fall back to chroma DTW (``librosa.sequence.dtw``), smooth the
     warp path, and apply a piecewise time-stretch with pyrubberband so the
     recording follows the reference timing while preserving pitch.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import config


@dataclass
class AlignResult:
    audio: np.ndarray        # aligned recording, same length as reference
    method: str              # "xcorr" | "dtw"
    confidence: float        # normalised xcorr peak in [0, 1]
    offset_sec: float        # global offset applied (xcorr path)


def _chroma(y: np.ndarray) -> np.ndarray:
    import librosa
    if config.SAMPLE_RATE != config.CHROMA_SR:
        y = librosa.resample(y, orig_sr=config.SAMPLE_RATE, target_sr=config.CHROMA_SR)
    chroma = librosa.feature.chroma_cqt(
        y=y, sr=config.CHROMA_SR, hop_length=config.HOP_LENGTH)
    # L2-normalise each frame so correlation reflects harmonic shape, not energy.
    norm = np.linalg.norm(chroma, axis=0, keepdims=True)
    return chroma / (norm + 1e-9)


def _frames_to_sec(frames: float) -> float:
    return frames * config.HOP_LENGTH / config.CHROMA_SR


def _sec_to_samples(sec: float) -> int:
    return int(round(sec * config.SAMPLE_RATE))


def _global_offset(ref_chroma: np.ndarray, rec_chroma: np.ndarray) -> tuple[int, float]:
    """Cross-correlate summed-over-pitch chroma; return (lag_frames, confidence).

    A positive lag means the recording starts *after* the reference (recording
    must be shifted earlier). Confidence is the normalised correlation peak.
    """
    from scipy.signal import fftconvolve

    a = ref_chroma.sum(axis=0)
    b = rec_chroma.sum(axis=0)
    a = a - a.mean()
    b = b - b.mean()

    corr = fftconvolve(a, b[::-1], mode="full")
    denom = np.linalg.norm(a) * np.linalg.norm(b) + 1e-9
    corr = corr / denom

    best = int(np.argmax(corr))
    lag = best - (len(b) - 1)          # in chroma frames
    confidence = float(np.clip(corr[best], 0.0, 1.0))
    return lag, confidence


def _shift_to_length(y: np.ndarray, offset_samples: int, target_len: int) -> np.ndarray:
    """Shift ``y`` by ``offset_samples`` then pad/trim to ``target_len``."""
    if offset_samples > 0:
        y = np.concatenate([np.zeros(offset_samples, dtype=y.dtype), y])
    elif offset_samples < 0:
        y = y[-offset_samples:]
    if len(y) < target_len:
        y = np.concatenate([y, np.zeros(target_len - len(y), dtype=y.dtype)])
    return y[:target_len]


def _smooth_path(path: np.ndarray, win: int) -> np.ndarray:
    """Smooth + enforce monotonicity on a DTW (ref_frame -> rec_frame) map."""
    from scipy.ndimage import median_filter

    # path rows are (ref_idx, rec_idx), returned high->low by librosa.
    path = path[::-1]
    ref_idx = path[:, 0]
    rec_idx = path[:, 1].astype(float)

    # Collapse to one rec value per ref frame (mean over ties), then smooth.
    n_ref = int(ref_idx.max()) + 1
    mapped = np.zeros(n_ref)
    counts = np.zeros(n_ref)
    for r, c in zip(ref_idx, rec_idx):
        mapped[r] += c
        counts[r] += 1
    counts[counts == 0] = 1
    mapped = mapped / counts
    mapped = median_filter(mapped, size=max(1, win))
    return np.maximum.accumulate(mapped)   # force monotonic non-decreasing


def _warp_with_dtw(ref: np.ndarray, rec: np.ndarray,
                   ref_chroma: np.ndarray, rec_chroma: np.ndarray) -> np.ndarray:
    """Time-stretch ``rec`` onto the reference timeline using a smoothed DTW path."""
    import librosa
    import pyrubberband as pyrb

    _, wp = librosa.sequence.dtw(X=ref_chroma, Y=rec_chroma, metric="cosine")
    mapped = _smooth_path(np.asarray(wp), config.WARP_SMOOTH_FRAMES)  # ref->rec frame

    target_len = len(ref)
    block = max(_sec_to_samples(config.WARP_BLOCK_SEC), config.HOP_LENGTH)
    out = np.zeros(target_len, dtype=np.float32)

    hop = config.HOP_LENGTH * config.SAMPLE_RATE / config.CHROMA_SR  # samples/frame

    for start in range(0, target_len, block):
        end = min(start + block, target_len)
        # Reference sample span -> chroma frames -> recording sample span.
        f0 = min(int(start / hop), len(mapped) - 1)
        f1 = min(int(end / hop), len(mapped) - 1)
        src0 = int(mapped[f0] * hop)
        src1 = int(mapped[f1] * hop)
        src0 = max(0, min(src0, len(rec)))
        src1 = max(src0, min(src1, len(rec)))

        seg = rec[src0:src1]
        want = end - start
        if len(seg) < 2:
            piece = np.zeros(want, dtype=np.float32)
        else:
            rate = len(seg) / want          # >1 speeds up (source longer)
            try:
                stretched = pyrb.time_stretch(seg, config.SAMPLE_RATE, rate)
            except Exception:
                # rubberband unavailable -> linear resample fallback.
                idx = np.linspace(0, len(seg) - 1, want)
                stretched = np.interp(idx, np.arange(len(seg)), seg)
            piece = _fit(stretched, want)
        out[start:end] = piece
    return out


def _fit(y: np.ndarray, n: int) -> np.ndarray:
    if len(y) >= n:
        return y[:n].astype(np.float32)
    return np.concatenate([y, np.zeros(n - len(y), dtype=np.float32)]).astype(np.float32)


def align_recording(recording: np.ndarray, reference: np.ndarray) -> AlignResult:
    ref_chroma = _chroma(reference)
    rec_chroma = _chroma(recording)

    lag, confidence = _global_offset(ref_chroma, rec_chroma)

    if confidence >= config.ALIGN_CONFIDENCE_THRESHOLD:
        offset_samples = _sec_to_samples(_frames_to_sec(lag))
        aligned = _shift_to_length(recording, offset_samples, len(reference))
        return AlignResult(aligned, "xcorr", confidence, _frames_to_sec(lag))

    aligned = _warp_with_dtw(reference, recording, ref_chroma, rec_chroma)
    return AlignResult(aligned, "dtw", confidence, 0.0)
