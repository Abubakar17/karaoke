"""Central configuration for the GroupChat Karaoke pipeline.

Every value can be overridden with an environment variable so behaviour can be
tuned without editing code (handy for the demo / low-resource machines).
"""
from __future__ import annotations

import os
from pathlib import Path


def _env_bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    val = os.getenv(name)
    return float(val) if val is not None else default


def _env_int(name: str, default: int) -> int:
    val = os.getenv(name)
    return int(val) if val is not None else default


# --- Paths -----------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("KARAOKE_DATA_DIR", BASE_DIR / "data"))
JOBS_DIR = DATA_DIR / "jobs"
FRONTEND_DIR = BASE_DIR / "frontend"

# --- Audio -----------------------------------------------------------------
SAMPLE_RATE = _env_int("KARAOKE_SR", 44100)      # working sample rate (mono)
CHROMA_SR = 22050                                # chroma is computed at this SR
HOP_LENGTH = 512                                 # chroma/energy hop

# --- Vocal separation ------------------------------------------------------
# If True, skip Demucs and use the raw full-song mix as the vocal reference.
SKIP_DEMUCS = _env_bool("SKIP_DEMUCS", False)
DEMUCS_MODEL = os.getenv("DEMUCS_MODEL", "htdemucs")

# --- Alignment -------------------------------------------------------------
# Cross-correlation normalised peak below this -> fall back to chroma DTW.
ALIGN_CONFIDENCE_THRESHOLD = _env_float("ALIGN_CONFIDENCE", 0.45)
# Block length (seconds) used when applying a DTW warp path via rubberband.
WARP_BLOCK_SEC = _env_float("WARP_BLOCK_SEC", 0.75)
# Median-filter window (frames) used to smooth the DTW warp path.
WARP_SMOOTH_FRAMES = _env_int("WARP_SMOOTH_FRAMES", 9)

# --- Phrase segmentation ---------------------------------------------------
SILENCE_TOP_DB = _env_float("SILENCE_TOP_DB", 30.0)   # librosa.effects.split
MIN_PHRASE_SEC = _env_float("MIN_PHRASE_SEC", 1.2)    # merge shorter gaps
MAX_PHRASE_SEC = _env_float("MAX_PHRASE_SEC", 8.0)    # split longer phrases
# A phrase whose mean energy is in the top fraction is treated as a "chorus".
CHORUS_ENERGY_QUANTILE = _env_float("CHORUS_ENERGY_QUANTILE", 0.70)

# --- Assignment ------------------------------------------------------------
# Fraction of (non-chorus) phrases that become 2-person duets.
DUET_FRACTION = _env_float("DUET_FRACTION", 0.20)

# --- Mixing ----------------------------------------------------------------
CROSSFADE_MS = _env_int("CROSSFADE_MS", 200)
TARGET_LUFS = _env_float("TARGET_LUFS", -18.0)       # per-singer normalisation
INSTRUMENTAL_GAIN_DB = _env_float("INSTRUMENTAL_GAIN_DB", -3.0)
VOCAL_GAIN_DB = _env_float("VOCAL_GAIN_DB", 0.0)
MP3_BITRATE = os.getenv("MP3_BITRATE", "192k")

# --- Frontend waveform -----------------------------------------------------
# Number of peak samples emitted per singer/instrument for the timeline JSON.
WAVEFORM_PEAKS = _env_int("WAVEFORM_PEAKS", 1600)

# Distinct colours handed to singers (frontend also has its own fallback).
SINGER_COLORS = [
    "#ff5c7a", "#4ea8ff", "#ffcf4e", "#63e6a0",
    "#c07cff", "#ff9b54",
]


def ensure_dirs() -> None:
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
