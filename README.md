# 🎤 GroupChat Karaoke

Turn a group's individual voice recordings into a single, timing-aligned karaoke
track — automatically aligned, sung in turns, and mixed over the instrumental —
then explore it in a DAW-style playback view.

## What it does

1. **Reference vocals** — extracts the isolated vocal from the *full song* with
   [Demucs](https://github.com/adefossez/demucs) (or, with a config flag, uses
   the full mix as the reference instead).
2. **Alignment** — for each singer recording, computes librosa **chroma**
   features and cross-correlates against the reference to find a global offset.
   If the correlation peak is below a confidence threshold, it falls back to
   **chroma DTW** (`librosa.sequence.dtw`), smooths the warp path, and
   time-stretches the recording with **pyrubberband** so it follows the
   reference timing.
3. **Phrase segmentation** — splits the reference vocals into phrases using
   energy / silence detection.
4. **Assignment** — hands phrases to singers with rules: roughly equal solo
   time, no singer twice in a row, high-energy/repeated (chorus) sections
   default to everyone, plus some 2-person duets.
5. **Mixing** — mixes assigned vocals over the instrumental with **200 ms
   crossfades** and per-singer loudness normalization (**pyloudnorm**).
6. **Output** — returns the final mix as **MP3** plus a **timeline JSON**
   (`[{start, end, singers: [...]}]`) and per-singer waveform peak data, which
   the frontend renders as a multi-lane timeline with a synced playhead.

## Requirements

### System packages (not pip-installable)

- **ffmpeg** — audio decode + MP3 encode
- **rubberband-cli** — high-quality time-stretch (used by `pyrubberband`)

Install them:

| Platform            | Command                                              |
|---------------------|------------------------------------------------------|
| macOS (Homebrew)    | `brew install ffmpeg rubberband`                     |
| Ubuntu / Debian     | `sudo apt install ffmpeg rubberband-cli`             |
| Windows (Chocolatey)| `choco install ffmpeg rubberband`                    |
| Windows (Scoop)     | `scoop install ffmpeg rubberband`                    |

Verify they're on your `PATH`:

```bash
ffmpeg -version
rubberband --version
```

> If `rubberband` is missing, alignment still works — the DTW warp falls back to
> a linear-resample stretch (lower quality, pitch not preserved). If `ffmpeg`
> is missing, nothing will decode; it is required.

### Python

Python 3.10+ recommended.

```bash
python -m venv .venv
# Windows:  .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate

pip install -r requirements.txt
```

> **Note:** `demucs` pulls in PyTorch and is a large download. If you don't need
> vocal separation, you can skip installing it and run with `SKIP_DEMUCS=1`
> (the full mix is used as the reference). The rest of `requirements.txt` is
> lightweight.

## Run

From the project root:

```bash
uvicorn backend.main:app --reload --port 8000
```

Then open <http://localhost:8000>.

Check system-tool availability at any time:

```bash
curl http://localhost:8000/api/health
```

## Usage

1. Upload an **instrumental** and the **full song**.
2. Add **2–6 singers**, each with a name, a voice recording, and an optional
   photo.
3. (Optional) tick **Skip Demucs** for a faster, lower-quality run.
4. Click **Build karaoke mix** and watch the progress bar.
5. When done, use the DAW view: press **Play**, click anywhere on the timeline
   to seek, and **download the MP3**.

## Configuration

Everything is tunable via environment variables (see
[`backend/config.py`](backend/config.py)). Common ones:

| Variable                 | Default   | Meaning                                          |
|--------------------------|-----------|--------------------------------------------------|
| `SKIP_DEMUCS`            | `0`       | `1` = use full mix as reference (skip Demucs)    |
| `ALIGN_CONFIDENCE`       | `0.45`    | Below this xcorr peak → DTW warp fallback        |
| `SILENCE_TOP_DB`         | `30`      | Silence threshold for phrase splitting           |
| `MIN_PHRASE_SEC`         | `1.2`     | Merge phrases separated by shorter gaps          |
| `MAX_PHRASE_SEC`         | `8.0`     | Split phrases longer than this                   |
| `CHORUS_ENERGY_QUANTILE` | `0.70`    | Energy quantile above which a phrase = "everyone"|
| `DUET_FRACTION`          | `0.20`    | Fraction of non-chorus phrases made into duets   |
| `CROSSFADE_MS`           | `200`     | Vocal crossfade length                           |
| `TARGET_LUFS`            | `-18.0`   | Per-singer loudness normalization target         |
| `KARAOKE_DATA_DIR`       | `./data`  | Where job artifacts are written                  |

Example:

```bash
SKIP_DEMUCS=1 CROSSFADE_MS=300 uvicorn backend.main:app --port 8000
```

## API

| Method | Path                              | Purpose                                  |
|--------|-----------------------------------|------------------------------------------|
| `POST` | `/api/jobs`                       | Multipart upload; starts a job → `{id}`  |
| `GET`  | `/api/jobs/{id}`                  | Job status/progress (poll this)          |
| `GET`  | `/api/jobs/{id}/timeline`         | Timeline + waveform JSON                  |
| `GET`  | `/api/jobs/{id}/mix.mp3`          | Final mixed MP3                          |
| `GET`  | `/api/jobs/{id}/photos/{file}`    | A singer's uploaded photo                |
| `GET`  | `/api/health`                     | ffmpeg / rubberband / config status      |

### Timeline JSON shape

```json
{
  "duration": 187.4,
  "sample_rate": 44100,
  "segments": [
    { "start": 0.0, "end": 4.2, "singers": ["Ada"], "chorus": false },
    { "start": 4.2, "end": 9.6, "singers": ["Ada", "Bo", "Cy"], "chorus": true }
  ],
  "singers": [
    { "name": "Ada", "color": "#ff5c7a", "photo_url": "/api/jobs/…/photos/singer_0.jpg",
      "align": { "method": "dtw", "confidence": 0.31, "offset_sec": 0.0 },
      "peaks": [0.0, 0.12, 0.44, …] }
  ],
  "instrumental": { "color": "#3ddc84", "peaks": [ … ] }
}
```

## Project layout

```
karaoke/
├── backend/
│   ├── main.py         FastAPI app + endpoints
│   ├── jobs.py         In-memory job registry + worker threads
│   ├── pipeline.py     Orchestrates the 6 stages with progress callbacks
│   ├── audio_utils.py  Load/save/MP3 + Demucs separation
│   ├── align.py        Chroma xcorr + DTW warp (pyrubberband)
│   ├── segment.py      Energy/silence phrase segmentation
│   ├── assign.py       Singer→phrase assignment rules
│   ├── mix.py          Crossfade mix + pyloudnorm + waveform peaks
│   └── config.py       All tunables (env-overridable)
├── frontend/
│   ├── index.html      Upload form + progress + DAW views
│   ├── style.css
│   └── app.js          Polling + canvas DAW renderer
├── requirements.txt
└── README.md
```

## Notes & caveats

- Jobs are held **in memory** and artifacts on disk under `data/jobs/<id>/`.
  A restart forgets job status (files remain). This is a demo-grade design; put
  a real queue/store behind it for production.
- Best results come from recordings where everyone sang **the same song** —
  alignment relies on shared harmonic content with the reference vocal.
- First Demucs run downloads model weights (hundreds of MB).
```
