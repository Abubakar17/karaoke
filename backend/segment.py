"""Segment the reference vocals into sung phrases via energy / silence."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import config


@dataclass
class Phrase:
    start: float          # seconds
    end: float            # seconds
    energy: float         # mean RMS energy over the phrase
    is_chorus: bool = False


def _rms_energy(y: np.ndarray) -> np.ndarray:
    import librosa
    rms = librosa.feature.rms(y=y, hop_length=config.HOP_LENGTH)[0]
    return rms


def segment_phrases(reference: np.ndarray) -> list[Phrase]:
    """Split into phrases, merge short gaps, cap over-long phrases, tag choruses."""
    import librosa

    sr = config.SAMPLE_RATE
    intervals = librosa.effects.split(
        reference, top_db=config.SILENCE_TOP_DB, hop_length=config.HOP_LENGTH)
    if len(intervals) == 0:
        intervals = np.array([[0, len(reference)]])

    # Merge intervals separated by short silence into single phrases.
    merged: list[list[int]] = []
    min_gap = config.MIN_PHRASE_SEC * sr
    for s, e in intervals:
        if merged and (s - merged[-1][1]) < min_gap:
            merged[-1][1] = e
        else:
            merged.append([int(s), int(e)])

    # Split phrases that run longer than MAX_PHRASE_SEC.
    max_len = config.MAX_PHRASE_SEC * sr
    split: list[list[int]] = []
    for s, e in merged:
        if (e - s) <= max_len:
            split.append([s, e])
            continue
        n = int(np.ceil((e - s) / max_len))
        bounds = np.linspace(s, e, n + 1).astype(int)
        for i in range(n):
            split.append([bounds[i], bounds[i + 1]])

    phrases: list[Phrase] = []
    for s, e in split:
        seg = reference[s:e]
        energy = float(np.sqrt(np.mean(seg ** 2))) if len(seg) else 0.0
        phrases.append(Phrase(start=s / sr, end=e / sr, energy=energy))

    _tag_choruses(phrases)
    return phrases


def _tag_choruses(phrases: list[Phrase]) -> None:
    """Mark high-energy phrases (proxy for choruses / everyone-sing sections)."""
    if not phrases:
        return
    energies = np.array([p.energy for p in phrases])
    threshold = np.quantile(energies, config.CHORUS_ENERGY_QUANTILE)
    for p in phrases:
        p.is_chorus = p.energy >= threshold and p.energy > 0
