"""Audio loading, saving and vocal-separation helpers."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

from . import config


def load_mono(path: str | Path, sr: int = config.SAMPLE_RATE) -> np.ndarray:
    """Load any ffmpeg-decodable file as a mono float32 array at ``sr``."""
    import librosa
    y, _ = librosa.load(str(path), sr=sr, mono=True)
    return y.astype(np.float32)


def save_wav(path: str | Path, y: np.ndarray, sr: int = config.SAMPLE_RATE) -> None:
    sf.write(str(path), np.clip(y, -1.0, 1.0), sr, subtype="PCM_16")


def to_mp3(wav_path: str | Path, mp3_path: str | Path,
           bitrate: str = config.MP3_BITRATE) -> None:
    """Encode a WAV to MP3 via pydub/ffmpeg."""
    from pydub import AudioSegment
    seg = AudioSegment.from_file(str(wav_path))
    seg.export(str(mp3_path), format="mp3", bitrate=bitrate)


def _find_demucs_vocals(out_root: Path) -> Path | None:
    """Locate the ``vocals.wav`` Demucs writes under an unpredictable subdir."""
    matches = sorted(out_root.rglob("vocals.wav"))
    return matches[0] if matches else None


def extract_reference_vocals(full_song: str | Path, work_dir: Path,
                             skip_demucs: bool | None = None) -> np.ndarray:
    """Return the reference vocal track as a mono array at ``config.SAMPLE_RATE``.

    Uses Demucs two-stem separation unless disabled (``SKIP_DEMUCS`` / arg), in
    which case the full mix is returned unchanged.
    """
    skip = config.SKIP_DEMUCS if skip_demucs is None else skip_demucs
    if skip:
        return load_mono(full_song)

    out_root = work_dir / "demucs"
    out_root.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "-m", "demucs",
        "-n", config.DEMUCS_MODEL,
        "--two-stems", "vocals",
        "-o", str(out_root),
        str(full_song),
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        detail = getattr(exc, "stderr", "") or str(exc)
        raise RuntimeError(
            "Demucs separation failed. Install it (`pip install demucs`) or set "
            f"SKIP_DEMUCS=1 to use the full mix.\n{detail[-500:]}"
        ) from exc

    vocals = _find_demucs_vocals(out_root)
    if vocals is None:
        raise RuntimeError("Demucs ran but produced no vocals.wav")
    return load_mono(vocals)


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def rubberband_available() -> bool:
    return shutil.which("rubberband") is not None
