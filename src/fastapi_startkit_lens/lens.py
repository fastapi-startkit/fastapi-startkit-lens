import contextlib
import contextvars
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi_startkit_lens import exception_report
from fastapi_startkit_lens.config import LensConfig
from fastapi_startkit_lens.contracts import EntriesRepository
from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.extract_tags import ExtractTags
from fastapi_startkit_lens.incoming_entry import IncomingEntry
from fastapi_startkit_lens.pending_batch import PendingBatch
from fastapi_startkit_lens.timeline import Timeline

logger = logging.getLogger(__name__)

WATCHER_FOR = {
    EntryType.REQUEST: "requests",
    EntryType.QUERY: "queries",
    EntryType.EXCEPTION: "exceptions",
    EntryType.JOB: "jobs",
    EntryType.LOG: "logs",
    EntryType.OUTGOING: "outgoing",
}

_recording: contextvars.ContextVar[bool] = contextvars.ContextVar("lens_recording", default=True)

_batch_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("lens_batch_id", default=None)

_pending: contextvars.ContextVar[PendingBatch | None] = contextvars.ContextVar("lens_pending", default=None)

BatchTokens = tuple[contextvars.Token, contextvars.Token]


class Lens:

    config: LensConfig | None = None

    repository: EntriesRepository | None = None

    filters: list[Callable[[IncomingEntry], bool]] = []

    batch_hooks: list[Callable[[], None]] = []

    user_resolver: Callable[[Any], Awaitable[dict | None]] | None = None

    @classmethod
    def configure(cls, config: LensConfig, repository: EntriesRepository) -> None:
        cls.config = config
        cls.repository = repository

    @classmethod
    def enabled(cls) -> bool:
        return cls.config is not None and cls.config.enabled

    @classmethod
    def enter_worker(cls) -> None:
        if cls.config is not None and not cls.config.worker_enabled:
            cls.config.enabled = False

    @classmethod
    def is_recording(cls) -> bool:
        return cls.enabled() and _recording.get()

    @classmethod
    def stop_recording(cls):
        return _recording.set(False)

    @classmethod
    def start_recording(cls, token=None) -> None:
        if token is not None:
            _recording.reset(token)
            return

        _recording.set(True)

    @classmethod
    @contextlib.contextmanager
    def without_recording(cls):
        """Suspend recording for the duration of the block.

        Lens's own reads and writes go through here so that storing or
        listing entries never shows up as recorded activity of its own.
        """
        token = cls.stop_recording()
        try:
            yield
        finally:
            cls.start_recording(token)

    @classmethod
    def watching(cls, watcher: str) -> bool:
        return cls.enabled() and bool(cls.config.watchers.get(watcher, False))

    @classmethod
    def watching_type(cls, entry_type: str) -> bool:
        return cls.watching(WATCHER_FOR.get(entry_type, entry_type))

    @classmethod
    def ignores(cls, path: str) -> bool:
        if cls.config is None:
            return True

        return any(path.startswith(prefix) for prefix in cls.config.ignore_paths)

    @classmethod
    def filter(cls, callback: Callable[[IncomingEntry], bool]) -> None:
        cls.filters.append(callback)

    @classmethod
    def flush_filters(cls) -> None:
        cls.filters = []

    @classmethod
    def resolve_user_using(cls, resolver: Callable[[Any], Awaitable[dict | None]] | None) -> None:
        cls.user_resolver = resolver

    @classmethod
    async def user(cls, request) -> dict | None:
        if cls.user_resolver is None:
            return None

        return await cls.user_resolver(request)

    @classmethod
    def set_batch_id(cls, batch_id: str | None) -> None:
        _batch_id.set(batch_id)

    @classmethod
    def batch_id(cls) -> str | None:
        return _batch_id.get()

    @classmethod
    def open_batch(cls, batch_id: str, source: str = "request") -> BatchTokens:
        for hook in cls.batch_hooks:
            hook()

        pending = PendingBatch(query_limit=cls.config.query_limit, log_limit=cls.config.log_limit, source=source)

        return _batch_id.set(batch_id), _pending.set(pending)

    @classmethod
    def batch_source(cls) -> str | None:
        batch = _pending.get()
        return batch.source if batch is not None else None

    @classmethod
    async def close_batch(cls, tokens: BatchTokens) -> None:
        batch_token, pending_token = tokens
        batch = _pending.get()
        _pending.reset(pending_token)
        _batch_id.reset(batch_token)

        await cls._store(batch.entries() if batch else [])

    @classmethod
    def collecting(cls, watcher: str) -> bool:
        return _pending.get() is not None and cls.is_recording() and cls.watching(watcher)

    @classmethod
    def timeline(cls) -> Timeline | None:
        batch = _pending.get()
        return batch.timeline if batch is not None and cls.is_recording() else None

    @classmethod
    def query_capacity_reached(cls) -> bool:
        batch = _pending.get()
        return batch is not None and batch.is_full()

    @classmethod
    def drop_query(cls) -> None:
        batch = _pending.get()
        if batch is not None:
            batch.drop()

    @classmethod
    def collect(cls, entry: IncomingEntry) -> None:
        batch = _pending.get()

        if batch is not None and cls._accepts(entry):
            batch.add(entry)

    @classmethod
    async def record_request(cls, content: dict) -> None:
        await cls.record(IncomingEntry.make(EntryType.REQUEST, content))

    @classmethod
    async def record_query(cls, content: dict) -> None:
        await cls.record(IncomingEntry.make(EntryType.QUERY, content))

    @classmethod
    async def record_exception(cls, content: dict) -> None:
        await cls.record(IncomingEntry.make(EntryType.EXCEPTION, content))

    @classmethod
    async def report_exception(
        cls,
        exception: BaseException,
        handled: bool = True,
        request=None,
        source: str | None = None,
        batch_id: str | None = None,
        offset_ms: float | None = None,
    ) -> None:
        if not cls.watching(WATCHER_FOR[EntryType.EXCEPTION]):
            return

        try:
            timeline = cls.timeline()
            if offset_ms is None and timeline:
                offset_ms = timeline.offset_ms(time.perf_counter())
            entry = exception_report.entry(exception, request=request, handled=handled, source=source, batch_id=batch_id)
            entry.content["offset_ms"] = offset_ms
            await cls.record(entry)
        except Exception:
            logger.warning("Lens could not record an exception", exc_info=True)

    @classmethod
    async def record(cls, entry: IncomingEntry) -> None:
        if cls._accepts(entry):
            await cls._store([entry])

    @classmethod
    async def record_all(cls, entries: list[IncomingEntry]) -> None:
        await cls._store([entry for entry in entries if cls._accepts(entry)])

    @classmethod
    def _accepts(cls, entry: IncomingEntry) -> bool:
        if not cls.is_recording() or not cls.watching_type(entry.type):
            return False

        entry.with_batch_id(entry.batch_id or cls.batch_id())
        entry.tag(ExtractTags.From(entry))

        return all(cls._passes(entry, callback) for callback in cls.filters)

    @classmethod
    async def _store(cls, entries: list[IncomingEntry]) -> None:
        if not entries:
            return

        try:
            with cls.without_recording():
                await cls.repository.store(entries)
        except Exception:
            logger.warning("Lens could not store %d entries", len(entries), exc_info=True)

    @staticmethod
    def _passes(entry: IncomingEntry, callback: Callable[[IncomingEntry], bool]) -> bool:
        try:
            return bool(callback(entry))
        except Exception:
            logger.debug("A Lens filter raised; keeping the entry", exc_info=True)
            return True
