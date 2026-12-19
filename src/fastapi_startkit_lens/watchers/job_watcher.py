import contextvars
import logging
import socket
import time
from dataclasses import dataclass
from datetime import UTC, datetime

from taskiq import SmartRetryMiddleware, TaskiqMessage, TaskiqMiddleware, TaskiqResult
from taskiq.exceptions import NoResultError

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.incoming_entry import IncomingEntry
from fastapi_startkit_lens.lens import BatchTokens, Lens
from fastapi_startkit_lens.watchers import job_arguments
from fastapi_startkit_lens.watchers.watcher import Watcher

logger = logging.getLogger(__name__)

MAX_ERROR_CHARS = 2000

PROCESSED = "processed"

FAILED = "failed"

RETRYING = "retrying"

DISPATCH_LABEL = "lens_batch"


@dataclass
class JobScope:
    tokens: BatchTokens
    started_at: float
    started_on: datetime
    attempt: int
    max_attempts: int
    raised_at: float | None = None

    def elapsed_ms(self) -> float:
        return round(((self.raised_at or time.perf_counter()) - self.started_at) * 1000, 2)

    def error_offset_ms(self) -> float | None:
        return None if self.raised_at is None else self.elapsed_ms()


_scope: contextvars.ContextVar[JobScope | None] = contextvars.ContextVar("lens_job_scope", default=None)

_raised: contextvars.ContextVar[BaseException | None] = contextvars.ContextVar("lens_job_raised", default=None)


class JobWatcher(Watcher):
    name = "jobs"

    _installed = False

    def register(self, app) -> None:
        if JobWatcher._installed or not app.has("broker"):
            return

        app.make("broker").add_middlewares(LensJobMiddleware())
        JobWatcher._installed = True


class LensJobMiddleware(TaskiqMiddleware):
    @staticmethod
    def _source(message: TaskiqMessage) -> str:
        return "schedule" if (getattr(message, "labels", None) or {}).get("schedule_id") else "job"

    def pre_send(self, message: TaskiqMessage) -> TaskiqMessage:
        try:
            batch_id = Lens.batch_id()

            if batch_id and Lens.watching(JobWatcher.name):
                message.labels.setdefault(DISPATCH_LABEL, batch_id)
        except Exception:
            logger.warning("Lens failed while tagging a dispatched job", exc_info=True)

        return message

    def pre_execute(self, message: TaskiqMessage) -> TaskiqMessage:
        if Lens.watching(JobWatcher.name):
            attempt, max_attempts = self._safe_attempts(message)
            _scope.set(
                JobScope(
                    Lens.open_batch(f"{message.task_id}:{attempt}", self._source(message)),
                    time.perf_counter(),
                    datetime.now(UTC),
                    attempt,
                    max_attempts,
                )
            )

        return message

    def on_error(self, message: TaskiqMessage, result: TaskiqResult, exception: BaseException) -> None:
        scope = _scope.get()

        if scope is not None:
            scope.raised_at = time.perf_counter()
            _raised.set(exception)

    async def post_execute(self, message: TaskiqMessage, result: TaskiqResult) -> None:
        scope = _scope.get()

        if scope is None:
            return

        _scope.set(None)
        error = _raised.get() or result.error
        _raised.set(None)

        try:
            await self._record(message, result, error, scope)
        except Exception:
            logger.warning("Lens failed while recording a job", exc_info=True)

    async def _record(
        self,
        message: TaskiqMessage,
        result: TaskiqResult,
        error: BaseException | None,
        scope: JobScope,
    ) -> None:
        try:
            labels = getattr(message, "labels", None) or {}

            Lens.collect(
                IncomingEntry.make(
                    EntryType.JOB,
                    {
                        "name": message.task_name,
                        "task_id": message.task_id,
                        "status": self._status(result),
                        "duration_ms": scope.elapsed_ms(),
                        "started_at": scope.started_on.isoformat(),
                        "error_offset_ms": scope.error_offset_ms(),
                        "error": str(error)[:MAX_ERROR_CHARS] if result.is_err else None,
                        "exception_class": type(error).__qualname__ if isinstance(error, BaseException) else None,
                        "attempt": scope.attempt,
                        "max_attempts": scope.max_attempts,
                        "queue": self._queue(message),
                        "connection": type(self.broker).__name__,
                        "timeout": labels.get("timeout"),
                        "hostname": socket.gethostname(),
                        "dispatched_batch": labels.get(DISPATCH_LABEL),
                        **self._arguments(message),
                    },
                )
            )

            if isinstance(error, BaseException):
                await Lens.report_exception(
                    error, handled=False, source=message.task_name, offset_ms=scope.error_offset_ms()
                )
        finally:
            await Lens.close_batch(scope.tokens)

    def _arguments(self, message: TaskiqMessage) -> dict:
        try:
            return job_arguments.describe(
                self.broker,
                message.task_name,
                list(getattr(message, "args", None) or []),
                dict(getattr(message, "kwargs", None) or {}),
                Lens.config,
            )
        except Exception:
            logger.warning("Lens failed while describing job arguments", exc_info=True)
            return {"summary": None, "payload": None, "retry_payload": None}

    @staticmethod
    def _status(result: TaskiqResult) -> str:
        if not result.is_err:
            return PROCESSED

        return RETRYING if isinstance(result.error, NoResultError) else FAILED

    def _safe_attempts(self, message: TaskiqMessage) -> tuple[int, int]:
        try:
            return self._attempts(message)
        except Exception:
            logger.warning("Lens could not read the job attempt labels", exc_info=True)
            return 1, 1

    def _attempts(self, message: TaskiqMessage) -> tuple[int, int]:
        labels = getattr(message, "labels", None) or {}
        attempt = int(labels.get("_retries", 0)) + 1
        retry = next((item for item in self._middlewares() if isinstance(item, SmartRetryMiddleware)), None)

        if retry is None or not retry.is_retry_on_error(message):
            return attempt, attempt

        return attempt, max(attempt, int(labels.get("max_retries", retry.default_retry_count)))

    def _queue(self, message: TaskiqMessage) -> str | None:
        labels = getattr(message, "labels", None) or {}

        return labels.get("queue_name") or getattr(self.broker, "queue_name", None)

    def _middlewares(self) -> list:
        return list(getattr(self.broker, "middlewares", None) or [])
