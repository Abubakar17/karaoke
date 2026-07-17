"""In-memory job registry with a background worker thread per job."""
from __future__ import annotations

import threading
import traceback
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import config
from .pipeline import SingerInput, process_job


@dataclass
class Job:
    id: str
    status: str = "queued"            # queued | processing | done | error
    progress: float = 0.0            # 0..1
    message: str = "Queued"
    error: str | None = None
    dir: Path = field(default_factory=Path)

    def public(self) -> dict:
        return {
            "id": self.id,
            "status": self.status,
            "progress": round(self.progress, 3),
            "message": self.message,
            "error": self.error,
        }


class JobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def create(self) -> Job:
        job_id = uuid.uuid4().hex[:12]
        job_dir = config.JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        job = Job(id=job_id, dir=job_dir)
        with self._lock:
            self._jobs[job_id] = job
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def start(self, job: Job, instrumental: Path, full_song: Path,
              singers: list[SingerInput], skip_demucs: bool | None) -> None:
        thread = threading.Thread(
            target=self._run,
            args=(job, instrumental, full_song, singers, skip_demucs),
            daemon=True,
        )
        thread.start()

    def _run(self, job: Job, instrumental: Path, full_song: Path,
             singers: list[SingerInput], skip_demucs: bool | None) -> None:
        def on_progress(pct: float, msg: str) -> None:
            job.progress = pct
            job.message = msg
            job.status = "processing"

        job.status = "processing"
        try:
            process_job(instrumental, full_song, singers, job.dir,
                        progress=on_progress, skip_demucs=skip_demucs)
            job.status = "done"
            job.progress = 1.0
            job.message = "Done"
        except Exception as exc:  # noqa: BLE001 - surface any failure to the client
            job.status = "error"
            job.error = str(exc)
            job.message = "Failed"
            traceback.print_exc()


manager = JobManager()
