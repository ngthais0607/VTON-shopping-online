import asyncio
from datetime import datetime
from typing import Protocol
from urllib.parse import unquote

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from arq.cron import CronJob, cron
from arq.typing import WorkerCoroutine
from fastapi import Request


class TaskQueue(Protocol):
    async def enqueue(
        self,
        task_name: str,
        *args: object,
        queue_name: str | None = None,
        job_id: str | None = None,
        defer_seconds: float | None = None,
    ) -> None: ...


class ArqTaskQueue:
    def __init__(self, redis_url: str) -> None:
        self._redis_url = redis_url
        self._pool: ArqRedis | None = None
        self._pool_lock = asyncio.Lock()

    async def enqueue(
        self,
        task_name: str,
        *args: object,
        queue_name: str | None = None,
        job_id: str | None = None,
        defer_seconds: float | None = None,
    ) -> None:
        if self._pool is None:
            async with self._pool_lock:
                if self._pool is None:
                    self._pool = await create_pool(
                        parse_redis_settings(self._redis_url)
                    )
        options: dict[str, str | float] = {}
        if queue_name is not None:
            options["_queue_name"] = queue_name
        if job_id is not None:
            options["_job_id"] = job_id
        if defer_seconds is not None:
            options["_defer_by"] = defer_seconds
        job = await self._pool.enqueue_job(task_name, *args, **options)
        if job is None and job_id is None:
            raise RuntimeError(f"Queue did not accept task {task_name!r}")
        # With a caller-supplied job_id, None means the job already exists: idempotent.

    async def aclose(self) -> None:
        if self._pool is not None:
            await self._pool.aclose()
            self._pool = None


class _UnavailableTaskQueue:
    async def enqueue(
        self,
        task_name: str,
        *args: object,
        queue_name: str | None = None,
        job_id: str | None = None,
        defer_seconds: float | None = None,
    ) -> None:
        raise RuntimeError("Task queue is not configured")


def parse_redis_settings(url: str) -> RedisSettings:
    settings = RedisSettings.from_dsn(url)
    # ARQ's parser leaves URL credentials encoded; Redis expects the raw values.
    if settings.username is not None:
        settings.username = unquote(settings.username)
    if settings.password is not None:
        settings.password = unquote(settings.password)
    return settings


class _CronFromNow(CronJob):
    def calculate_next(self, prev_run: datetime) -> None:
        super().calculate_next(max(prev_run, datetime.now(tz=prev_run.tzinfo)))


def cron_skipping_missed(coroutine: WorkerCoroutine, **schedule) -> CronJob:
    """``arq.cron.cron`` whose missed runs happen once, not one by one.

    ARQ counts each run from the previous one. After the machine sleeps it queues
    every missed run, two per second, and customers' jobs wait behind them.
    """
    return _CronFromNow(**vars(cron(coroutine, **schedule)))


def create_task_queue(redis_url: str) -> TaskQueue:
    if redis_url == "memory://":
        return _UnavailableTaskQueue()
    return ArqTaskQueue(redis_url)


def get_task_queue(request: Request) -> TaskQueue:
    return request.app.state.task_queue
