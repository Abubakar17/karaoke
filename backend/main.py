"""FastAPI app: upload, job status polling, and result serving."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import audio_utils, config
from .jobs import manager
from .pipeline import SingerInput

config.ensure_dirs()

app = FastAPI(title="GroupChat Karaoke")

_ALLOWED_PHOTO = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


def _save_upload(upload: UploadFile, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("wb") as f:
        shutil.copyfileobj(upload.file, f)
    return dest


@app.get("/api/health")
def health() -> dict:
    return {
        "ok": True,
        "ffmpeg": audio_utils.ffmpeg_available(),
        "rubberband": audio_utils.rubberband_available(),
        "skip_demucs": config.SKIP_DEMUCS,
    }


@app.post("/api/jobs")
async def create_job(
    instrumental: UploadFile = File(...),
    full_song: UploadFile = File(...),
    names: list[str] = Form(...),
    recordings: list[UploadFile] = File(...),
    photos: list[UploadFile] | None = File(None),
    skip_demucs: bool | None = Form(None),
) -> JSONResponse:
    if not (2 <= len(names) <= 6):
        raise HTTPException(400, "Provide between 2 and 6 singers.")
    if len(recordings) != len(names):
        raise HTTPException(400, "Each singer needs exactly one recording.")

    job = manager.create()
    up_dir = job.dir / "uploads"

    instrumental_path = _save_upload(
        instrumental, up_dir / f"instrumental{_ext(instrumental.filename)}")
    full_song_path = _save_upload(
        full_song, up_dir / f"full_song{_ext(full_song.filename)}")

    photos = photos or []
    singers: list[SingerInput] = []
    for i, (name, rec) in enumerate(zip(names, recordings)):
        rec_path = _save_upload(rec, up_dir / f"rec_{i}{_ext(rec.filename)}")
        photo_url = None
        if i < len(photos) and photos[i] is not None and photos[i].filename:
            ext = _ext(photos[i].filename).lower()
            if ext in _ALLOWED_PHOTO:
                photo_path = job.dir / "photos" / f"singer_{i}{ext}"
                _save_upload(photos[i], photo_path)
                photo_url = f"/api/jobs/{job.id}/photos/singer_{i}{ext}"
        singers.append(SingerInput(name=name.strip() or f"Singer {i + 1}",
                                    recording_path=rec_path, photo_url=photo_url))

    manager.start(job, instrumental_path, full_song_path, singers, skip_demucs)
    return JSONResponse({"id": job.id}, status_code=202)


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    job = manager.get(job_id)
    if job is None:
        raise HTTPException(404, "Unknown job")
    return job.public()


@app.get("/api/jobs/{job_id}/timeline")
def job_timeline(job_id: str) -> JSONResponse:
    job = _require_done(job_id)
    path = job.dir / "timeline.json"
    if not path.exists():
        raise HTTPException(404, "Timeline not ready")
    return JSONResponse(json.loads(path.read_text(encoding="utf-8")))


@app.get("/api/jobs/{job_id}/mix.mp3")
def job_mix(job_id: str) -> FileResponse:
    job = _require_done(job_id)
    path = job.dir / "mix.mp3"
    if not path.exists():
        raise HTTPException(404, "Mix not ready")
    return FileResponse(path, media_type="audio/mpeg", filename="karaoke_mix.mp3")


@app.get("/api/jobs/{job_id}/photos/{filename}")
def job_photo(job_id: str, filename: str) -> FileResponse:
    job = manager.get(job_id)
    if job is None:
        raise HTTPException(404, "Unknown job")
    # Guard against path traversal.
    path = (job.dir / "photos" / filename).resolve()
    if not str(path).startswith(str((job.dir / "photos").resolve())) or not path.exists():
        raise HTTPException(404, "Photo not found")
    return FileResponse(path)


def _require_done(job_id: str):
    job = manager.get(job_id)
    if job is None:
        raise HTTPException(404, "Unknown job")
    if job.status != "done":
        raise HTTPException(409, f"Job not finished (status={job.status})")
    return job


def _ext(filename: str | None) -> str:
    return Path(filename or "").suffix or ".bin"


# Serve the SPA. Mounted last so it doesn't shadow the /api routes.
if config.FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(config.FRONTEND_DIR), html=True),
              name="frontend")
