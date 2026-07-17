"""Assign singers to phrases.

Rules:
  * High-energy / chorus phrases default to *everyone*.
  * A configurable fraction of the remaining phrases become 2-person duets.
  * The rest are solos.
  * No singer sings twice in a row (best effort).
  * Solo time is balanced by always preferring the least-used eligible singer.
"""
from __future__ import annotations

import numpy as np

from . import config
from .segment import Phrase


def assign_singers(phrases: list[Phrase], singers: list[str],
                   seed: int = 7) -> list[dict]:
    rng = np.random.default_rng(seed)
    n = len(singers)
    # Track total assigned time per singer so solos stay roughly balanced.
    used = {s: 0.0 for s in singers}
    last: list[str] = []          # singers of the previous phrase
    assignments: list[dict] = []

    # Decide which non-chorus phrases become duets (evenly spread).
    non_chorus = [i for i, p in enumerate(phrases) if not p.is_chorus]
    n_duets = int(round(len(non_chorus) * config.DUET_FRACTION)) if n >= 3 else 0
    duet_idx = set(rng.choice(non_chorus, size=min(n_duets, len(non_chorus)),
                              replace=False).tolist()) if n_duets else set()

    def pick_least_used(exclude: set[str], k: int) -> list[str]:
        pool = [s for s in singers if s not in exclude] or list(singers)
        # Sort by used time (asc), tie-broken randomly for fairness.
        pool.sort(key=lambda s: (used[s], rng.random()))
        return pool[:k]

    for i, phrase in enumerate(phrases):
        dur = max(phrase.end - phrase.start, 0.0)

        if phrase.is_chorus:
            chosen = list(singers)                       # everyone
        elif i in duet_idx and n >= 2:
            avoid = set(last) if n > 2 else set()
            chosen = pick_least_used(avoid, 2)
        else:
            avoid = set(last) if n > 1 else set()
            chosen = pick_least_used(avoid, 1)

        for s in chosen:
            used[s] += dur
        last = chosen
        assignments.append({
            "start": round(phrase.start, 3),
            "end": round(phrase.end, 3),
            "singers": chosen,
            "chorus": phrase.is_chorus,
        })

    return assignments
