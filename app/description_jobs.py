from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass, field
from threading import Lock
from typing import Dict, Literal, Optional
from uuid import uuid4

from .image_describer import describe_images_with_llm
from .session_store import SessionStore

JobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]


@dataclass
class DescriptionJob:
    id: str
    session_id: str
    status: JobStatus = "queued"
    total_images: int = 0
    target_image_ids: list[str] = field(default_factory=list)
    description_log: list[str] = field(default_factory=list)
    error: Optional[str] = None
    task: Optional[asyncio.Task] = None


class DescriptionJobStore:
    def __init__(self) -> None:
        self._jobs: Dict[str, DescriptionJob] = {}
        self._running_job_by_session: Dict[str, str] = {}
        self._lock = Lock()

    @staticmethod
    def _judge_enabled() -> bool:
        value = os.getenv("OPENAI_JUDGE_ENABLED")
        if value is None:
            return True
        normalized = value.strip().lower()
        if normalized in {"0", "false", "no", "off"}:
            return False
        return True

    def _needs_processing(self, image) -> bool:
        if not image.description:
            return True
        if self._judge_enabled() and image.judge_score is None:
            return True
        return False

    async def start(self, session_id: str, session_store: SessionStore) -> DescriptionJob:
        with self._lock:
            running_job_id = self._running_job_by_session.get(session_id)
            if running_job_id:
                running_job = self._jobs.get(running_job_id)
                if running_job and running_job.status in {"queued", "running"}:
                    return running_job

        session = session_store.get(session_id)
        if session is None:
            raise ValueError("Session not found")

        missing = [image for image in session.images if self._needs_processing(image)]
        job = DescriptionJob(
            id=uuid4().hex,
            session_id=session_id,
            total_images=len(missing),
            target_image_ids=[image.id for image in missing],
            description_log=[],
        )

        if not missing:
            job.status = "completed"
            job.description_log.append("Description step skipped: no missing image descriptions.")
            with self._lock:
                self._jobs[job.id] = job
            return job

        with self._lock:
            self._jobs[job.id] = job
            self._running_job_by_session[session_id] = job.id

        job.task = asyncio.create_task(self._run_job(job.id, session_store))
        return job

    async def _run_job(self, job_id: str, session_store: SessionStore) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            job.status = "running"
            session_id = job.session_id
            target_ids = set(job.target_image_ids)

        session = session_store.get(session_id)
        if session is None:
            with self._lock:
                job = self._jobs.get(job_id)
                if job:
                    job.status = "failed"
                    job.error = "Session not found"
                    job.description_log.append("Description job failed: session not found.")
                self._running_job_by_session.pop(session_id, None)
            return

        missing = [image for image in session.images if image.id in target_ids]

        try:
            await describe_images_with_llm(missing, self._jobs[job_id].description_log)
            with self._lock:
                job = self._jobs.get(job_id)
                if job and job.status != "failed":
                    job.status = "completed"
        except asyncio.CancelledError:
            with self._lock:
                job = self._jobs.get(job_id)
                if job:
                    job.status = "cancelled"
                    job.error = "Cancelled by user"
                    job.description_log.append("Description job cancelled by user.")
            raise
        except Exception as exc:  # pragma: no cover - defensive guardrail
            with self._lock:
                job = self._jobs.get(job_id)
                if job:
                    job.status = "failed"
                    job.error = str(exc)
                    job.description_log.append(f"Description job failed unexpectedly: {exc}")
        finally:
            with self._lock:
                self._running_job_by_session.pop(session_id, None)

    def cancel(self, job_id: str) -> Optional[dict]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if job.status in {"completed", "failed", "cancelled"}:
                return {"job_id": job.id, "status": job.status, "cancelled": False}
            task = job.task
            job.status = "cancelled"
            job.error = "Cancelled by user"
            job.description_log.append("Cancellation requested by user.")
            self._running_job_by_session.pop(job.session_id, None)

        if task and not task.done():
            task.cancel()
        return {"job_id": job.id, "status": "cancelled", "cancelled": True}

    def snapshot(self, job_id: str, session_store: SessionStore) -> Optional[dict]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            session_id = job.session_id
            target_ids = list(job.target_image_ids)
            status = job.status
            total_images = job.total_images
            logs = list(job.description_log)
            error = job.error

        session = session_store.get(session_id)
        if session is None:
            return {
                "session_id": session_id,
                "job_id": job_id,
                "status": "failed",
                "total_images": total_images,
                "images_described": 0,
                "image_descriptions": [],
                "description_log": logs,
                "error": "Session not found",
            }

        image_by_id = {image.id: image for image in session.images}
        image_descriptions: list[dict] = []
        described_count = 0

        for image_id in target_ids:
            image = image_by_id.get(image_id)
            description = image.description if image else None
            judge_score = image.judge_score if image else None
            if description:
                described_count += 1
            image_descriptions.append(
                {"id": image_id, "description": description, "judge_score": judge_score}
            )

        return {
            "session_id": session_id,
            "job_id": job_id,
            "status": status,
            "total_images": total_images,
            "images_described": described_count,
            "image_descriptions": image_descriptions,
            "description_log": logs,
            "error": error,
        }


job_store = DescriptionJobStore()
