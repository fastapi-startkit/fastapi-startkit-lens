import asyncio
import contextvars
import threading
from collections import deque
from datetime import UTC, datetime

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.incoming_entry import IncomingEntry
from fastapi_startkit_lens.lens import Lens

FLUSH_SIZE = 100

OVERFLOW_LOGGER = "lens"


class LogSink:
    def __init__(self) -> None:
        self._entries: deque[IncomingEntry] = deque()
        self._lock = threading.Lock()
        self._scheduled = False
        self._dropped = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._task: asyncio.Task | None = None

    def offer(self, entry: IncomingEntry) -> None:
        self.remember_loop()

        with self._lock:
            if len(self._entries) >= Lens.config.log_buffer_size or self._loop is None:
                self._dropped += 1
                return

            self._entries.append(entry)

            if self._scheduled:
                return

            self._scheduled = True
            loop = self._loop

        self._wake(loop)

    async def settle(self) -> None:
        while self._scheduled:
            await asyncio.sleep(0.001)

    def remember_loop(self) -> None:
        try:
            self._loop = asyncio.get_running_loop()
        except RuntimeError:
            return

    def _wake(self, loop: asyncio.AbstractEventLoop) -> None:
        try:
            loop.call_soon_threadsafe(self._start)
        except RuntimeError:
            with self._lock:
                self._scheduled = False
                self._dropped += len(self._entries)
                self._entries.clear()

    def _start(self) -> None:
        self._task = asyncio.get_running_loop().create_task(self._drain(), context=contextvars.Context())

    async def _drain(self) -> None:
        while batch := self._take():
            await Lens.record_all(batch)

    def _take(self) -> list[IncomingEntry]:
        with self._lock:
            batch = [self._entries.popleft() for _ in range(min(FLUSH_SIZE, len(self._entries)))]

            if dropped := self._dropped:
                self._dropped = 0
                batch.append(self._overflow_marker(dropped))

            if not batch:
                self._scheduled = False

            return batch

    @staticmethod
    def _overflow_marker(dropped: int) -> IncomingEntry:
        return IncomingEntry.make(
            EntryType.LOG,
            {
                "level": "WARNING",
                "logger": OVERFLOW_LOGGER,
                "message": f"Log buffer full; {dropped} log entries were dropped",
                "context": {},
                "source": None,
            },
        ).recorded(datetime.now(UTC))
