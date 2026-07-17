"""End-to-end processing pipeline with progress callbacks."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from . import align, assign, audio_utils, config, mix, segment

ProgressFn = Callable[[float, str], None]


@dataclass
class SingerInput:
    name: str
    recording_path: Path
    photo_url: str | None = None


def _noop(_pct: float, _msg: str) -> None:  # pragma: no cover
    pass


def process_job(instrumental_path: Path,
                full_song_path: Path,
                singers: list[SingerInput],
                out_dir: Path,
                progress: ProgressFn = _noop,
                skip_demucs: bool | None = None) -> dict:
    """Run the full pipeline and write mix.mp3 + timeline.json into ``out_dir``.

    Returns the timeline dict (also persisted to ``out_dir/timeline.json``).
    """
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Reference vocals ---------------------------------------------------
    progress(0.05, "Loading instrumental")
    instrumental = audio_utils.load_mono(instrumental_path)

    progress(0.10, "Extracting reference vocals (Demucs)")
    reference = audio_utils.extract_reference_vocals(
        full_song_path, out_dir, skip_demucs=skip_demucs)

    # Pad instrumental/reference to a common length.
    n = max(len(instrumental), len(reference))
    instrumental = _fit(instrumental, n)
    reference = _fit(reference, n)

    # 2. Align each recording ----------------------------------------------
    aligned: dict[str, np.ndarray] = {}
    align_info: dict[str, dict] = {}
    for i, s in enumerate(singers):
        frac = 0.20 + 0.45 * (i / max(1, len(singers)))
        progress(frac, f"Aligning {s.name} ({i + 1}/{len(singers)})")
        rec = audio_utils.load_mono(s.recording_path)
        res = align.align_recording(rec, reference)
        aligned[s.name] = res.audio
        align_info[s.name] = {
            "method": res.method,
            "confidence": round(res.confidence, 3),
            "offset_sec": round(res.offset_sec, 3),
        }

    # 3. Phrase segmentation ------------------------------------------------
    progress(0.68, "Detecting phrases")
    phrases = segment.segment_phrases(reference)

    # 4. Assign singers -----------------------------------------------------
    progress(0.74, "Assigning singers to phrases")
    names = [s.name for s in singers]
    assignments = assign.assign_singers(phrases, names)

    # 5. Mix ----------------------------------------------------------------
    progress(0.80, "Mixing vocals over instrumental")
    final_mix, gated = mix.mix_tracks(instrumental, aligned, assignments)

    # 6. Export -------------------------------------------------------------
    progress(0.90, "Encoding MP3")
    wav_path = out_dir / "mix.wav"
    mp3_path = out_dir / "mix.mp3"
    audio_utils.save_wav(wav_path, final_mix)
    audio_utils.to_mp3(wav_path, mp3_path)

    progress(0.96, "Building timeline")
    color_map = {s.name: config.SINGER_COLORS[i % len(config.SINGER_COLORS)]
                 for i, s in enumerate(singers)}
    timeline = {
        "duration": round(n / config.SAMPLE_RATE, 3),
        "sample_rate": config.SAMPLE_RATE,
        "segments": [
            {"start": a["start"], "end": a["end"],
             "singers": a["singers"], "chorus": a["chorus"]}
            for a in assignments
        ],
        "singers": [
            {
                "name": s.name,
                "color": color_map[s.name],
                "photo_url": s.photo_url,
                "align": align_info[s.name],
                "peaks": mix.waveform_peaks(gated[s.name]),
            }
            for s in singers
        ],
        "instrumental": {
            "color": "#3ddc84",
            "peaks": mix.waveform_peaks(instrumental),
        },
    }
    (out_dir / "timeline.json").write_text(json.dumps(timeline), encoding="utf-8")

    # tidy the large intermediate wav
    try:
        wav_path.unlink()
    except OSError:
        pass

    progress(1.0, "Done")
    return timeline


def _fit(y: np.ndarray, n: int) -> np.ndarray:
    if len(y) >= n:
        return y[:n].astype(np.float32)
    return np.concatenate([y, np.zeros(n - len(y), dtype=np.float32)]).astype(np.float32)
