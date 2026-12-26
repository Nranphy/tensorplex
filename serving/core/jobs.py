"""In-process async job manager for long-running multimodal/video/audio tasks."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any
from uuid import uuid4

from serving.core.config import Settings
from serving.core.engine_base import EngineRunner
from serving.core.errors import ErrorCode, ServingError, classify_engine_error
from serving.core.logging import log_ops
from serving.core.schemas import InferenceErrorBody, JobRecord, JobStatus, utc_now_iso

logger = logging.getLogger(__name__)


class JobManager:
    """Tracks async jobs with bounded concurrency and clean cancellation."""

    def __init__(self, settings: Settings, runner: EngineRunner) -> None:
        self.settings = settings
        self.runner = runner
        self._semaphore = asyncio.Semaphore(settings.max_concurrency)
        self._jobs: dict[str, JobRecord] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._encrypted_jobs: set[str] = set()
        self._finished_at: dict[str, float] = {}
        self._accepting = True

    def stop_accepting(self) -> None:
        self._accepting = False

    def is_encrypted_job(self, job_id: str) -> bool:
        return job_id in self._encrypted_jobs

    def prune_history(self) -> int:
        """Evict finished jobs past job_retention_seconds or exceeding max_job_history."""
        now = time.monotonic()
        retention = self.settings.job_retention_seconds
        removed = 0

        for jid, finished_ts in list(self._finished_at.items()):
            if now - finished_ts >= retention:
                self._jobs.pop(jid, None)
                self._encrypted_jobs.discard(jid)
                self._finished_at.pop(jid, None)
                removed += 1

        max_history = self.settings.max_job_history
        if len(self._finished_at) > max_history:
            oldest = sorted(self._finished_at.items(), key=lambda kv: kv[1])
            for jid, _ in oldest[: len(self._finished_at) - max_history]:
                self._jobs.pop(jid, None)
                self._encrypted_jobs.discard(jid)
                self._finished_at.pop(jid, None)
                removed += 1
        return removed

    def submit(
        self,
        *,
        task_type: str,
        payload: dict[str, Any],
        timeout_seconds: int | None = None,
        job_id: str | None = None,
        encrypted_response: bool = False,
    ) -> JobRecord:
        if not self._accepting:
            raise ServingError(
                ErrorCode.MODEL_NOT_READY,
                "Server is shutting down and no longer accepting new jobs.",
                retryable=True,
            )
        self.prune_history()
        jid = job_id or uuid4().hex
        if encrypted_response:
            self._encrypted_jobs.add(jid)
        record = JobRecord(
            job_id=jid,
            task_type=task_type,
            status=JobStatus.QUEUED,
            engine=self.settings.engine_type,
        )
        self._jobs[jid] = record
        timeout = self.settings.request_timeout_seconds if timeout_seconds is None else timeout_seconds
        task = asyncio.create_task(self._run_job(jid, task_type, payload, timeout))
        self._tasks[jid] = task
        log_ops(
            logger,
            logging.INFO,
            "Job queued",
            task_id=jid,
            task_type=task_type,
            engine=self.settings.engine_type,
        )
        return record

    async def _run_job(
        self,
        job_id: str,
        task_type: str,
        payload: dict[str, Any],
        timeout_seconds: int,
    ) -> None:
        record = self._jobs[job_id]
        start = time.monotonic()
        try:
            async with self._semaphore:
                if record.status == JobStatus.CANCELLED:
                    return
                record.status = JobStatus.RUNNING
                record.started_at = utc_now_iso()
                record.updated_at = record.started_at
                record.progress = {"stage": "running"}

                def _on_progress(progress: dict[str, Any]) -> None:
                    try:
                        if isinstance(progress, dict):
                            record.progress = dict(progress)
                            record.updated_at = utc_now_iso()
                    except Exception:
                        pass

                coro = self.runner.infer(
                    task_type=task_type,
                    payload=payload,
                    timeout_seconds=timeout_seconds,
                    on_progress=_on_progress,
                )
                output = (
                    await asyncio.wait_for(coro, timeout=timeout_seconds)
                    if timeout_seconds > 0
                    else await coro
                )
                record.output = output
                record.progress = {"stage": "completed", "percent": 100}
                record.status = JobStatus.SUCCEEDED
        except asyncio.CancelledError:
            record.status = JobStatus.CANCELLED
            record.error = InferenceErrorBody(
                code=ErrorCode.JOB_CANCELLED.value,
                message="Job was cancelled.",
                retryable=False,
            )
        except BaseException as exc:
            err = classify_engine_error(exc)
            record.status = JobStatus.FAILED
            record.error = InferenceErrorBody(**err.to_dict())
            log_ops(
                logger,
                logging.ERROR,
                "Job failed",
                task_id=job_id,
                task_type=task_type,
                error_code=err.code.value,
                status_code=err.status_code,
            )
        finally:
            record.finished_at = utc_now_iso()
            record.updated_at = record.finished_at
            record.latency_ms = round((time.monotonic() - start) * 1000.0, 2)
            self._tasks.pop(job_id, None)
            self._finished_at[job_id] = time.monotonic()
            self.prune_history()
            log_ops(
                logger,
                logging.INFO,
                "Job finished",
                task_id=job_id,
                status=record.status.value,
                latency_ms=record.latency_ms,
                engine=self.settings.engine_type,
            )

    def get(self, job_id: str) -> JobRecord:
        self.prune_history()
        record = self._jobs.get(job_id)
        if not record:
            raise ServingError(ErrorCode.JOB_NOT_FOUND, f"Job '{job_id}' not found.")
        return record

    def cancel(self, job_id: str) -> JobRecord:
        record = self.get(job_id)
        task = self._tasks.get(job_id)
        if task and not task.done():
            task.cancel()
        record.status = JobStatus.CANCELLED
        record.updated_at = utc_now_iso()
        self._finished_at[job_id] = time.monotonic()
        return record

    async def run_sync(
        self,
        *,
        task_id: str,
        task_type: str,
        payload: dict[str, Any],
        timeout_seconds: int | None = None,
    ) -> tuple[dict[str, Any], float]:
        """Run a synchronous inference call under the shared concurrency semaphore."""
        if not self._accepting:
            raise ServingError(
                ErrorCode.MODEL_NOT_READY,
                "Server is shutting down.",
                retryable=True,
            )
        timeout = self.settings.request_timeout_seconds if timeout_seconds is None else timeout_seconds
        start = time.monotonic()
        try:
            async with self._semaphore:
                coro = self.runner.infer(
                    task_type=task_type,
                    payload=payload,
                    timeout_seconds=timeout,
                )
                output = await asyncio.wait_for(coro, timeout=timeout) if timeout > 0 else await coro
        except BaseException as exc:
            raise classify_engine_error(exc) from exc
        latency_ms = round((time.monotonic() - start) * 1000.0, 2)
        log_ops(
            logger,
            logging.INFO,
            "Sync inference completed",
            task_id=task_id,
            task_type=task_type,
            latency_ms=latency_ms,
            engine=self.settings.engine_type,
        )
        return output, latency_ms

    async def drain(self, grace_seconds: int) -> None:
        """Wait for active background jobs to finish during graceful shutdown."""
        self.stop_accepting()
        pending = list(self._tasks.values())
        if not pending:
            return
        log_ops(logger, logging.INFO, "Draining in-flight jobs", count=len(pending))
        done, still_pending = await asyncio.wait(pending, timeout=grace_seconds)
        for task in still_pending:
            task.cancel()
        if still_pending:
            await asyncio.gather(*still_pending, return_exceptions=True)
        _ = done
