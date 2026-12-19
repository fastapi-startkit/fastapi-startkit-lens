import logging
import os
from datetime import UTC, datetime

from fastapi_startkit_lens import exception_report, redaction
from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.incoming_entry import IncomingEntry
from fastapi_startkit_lens.lens import Lens
from fastapi_startkit_lens.watchers.log_sink import LogSink
from fastapi_startkit_lens.watchers.watcher import Watcher

MAX_MESSAGE_CHARS = 8000

MAX_CONTEXT_CHARS = 200

OWN_LOGGER = "fastapi_startkit_lens"

FRAMEWORK_LOGGING = f"fastapi_startkit{os.sep}logging{os.sep}"

RESERVED_ATTRIBUTES = frozenset(
    logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys() | {"message", "asctime", "taskName"}
)

sink = LogSink()

PINNING_METHODS = ("remove", "clear", "pop", "__delitem__", "__setitem__")


class PinnedHandlers(list):
    def __init__(self, handlers, pinned: logging.Handler) -> None:
        super().__init__(handlers)
        self.pinned = pinned

    def unpin(self) -> list:
        list.remove(self, self.pinned)
        return list(self)


def _keeping_pinned(name: str):
    mutate = getattr(list, name)

    def guarded(self, *args):
        result = mutate(self, *args)

        if self.pinned not in self:
            list.append(self, self.pinned)

        return result

    return guarded


for _name in PINNING_METHODS:
    setattr(PinnedHandlers, _name, _keeping_pinned(_name))


def pin(logger: logging.Logger, handler: logging.Handler) -> None:
    current = logger.handlers

    if isinstance(current, PinnedHandlers) and current.pinned is handler:
        return

    if handler not in current:
        current = [*current, handler]

    logger.handlers = PinnedHandlers(current, handler)


def unpin(logger: logging.Logger) -> None:
    if isinstance(logger.handlers, PinnedHandlers):
        logger.handlers = logger.handlers.unpin()


class LogWatcher(Watcher):
    name = "logs"

    _handler: "LensLogHandler | None" = None

    def register(self, app) -> None:
        if LogWatcher._handler is not None:
            return

        LogWatcher._handler = LensLogHandler(level=Lens.config.log_level.upper())
        LogWatcher.ensure_attached()
        Lens.batch_hooks.append(LogWatcher.ensure_attached)

    @staticmethod
    def ensure_attached() -> None:
        sink.remember_loop()

        if LogWatcher._handler is not None:
            pin(logging.getLogger(), LogWatcher._handler)

    @staticmethod
    def unregister() -> None:
        if LogWatcher._handler is None:
            return

        unpin(logging.getLogger())
        logging.getLogger().removeHandler(LogWatcher._handler)
        if LogWatcher.ensure_attached in Lens.batch_hooks:
            Lens.batch_hooks.remove(LogWatcher.ensure_attached)
        LogWatcher._handler = None

    @staticmethod
    def level_name(level: int) -> str:
        return "ERROR" if level >= logging.ERROR else logging.getLevelName(level)

    @staticmethod
    def entry(record: logging.LogRecord) -> IncomingEntry:
        redact_keys = Lens.config.redact_keys

        return IncomingEntry.make(
            EntryType.LOG,
            {
                "level": LogWatcher.level_name(record.levelno),
                "logger": record.name,
                "message": redaction.text(record.getMessage()[:MAX_MESSAGE_CHARS], redact_keys),
                "context": LogWatcher.context(record, redact_keys),
                "source": LogWatcher.source(record),
                "file": exception_report.relative_path(record.pathname),
                "line": record.lineno,
                "function": record.funcName,
            },
        ).recorded(datetime.fromtimestamp(record.created, UTC))

    @staticmethod
    def context(record: logging.LogRecord, redact_keys: list[str]) -> dict:
        extras = {key: value for key, value in record.__dict__.items() if key not in RESERVED_ATTRIBUTES}

        return {
            key: LogWatcher.bounded(value, redact_keys) for key, value in redaction.payload(extras, redact_keys).items()
        }

    @staticmethod
    def bounded(value, redact_keys: list[str]):
        if not isinstance(value, str):
            return value

        return redaction.text(value[:MAX_CONTEXT_CHARS], redact_keys)

    @staticmethod
    def source(record: logging.LogRecord) -> str | None:
        return Lens.batch_source()


class LensLogHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        if not self._wanted(record):
            return

        try:
            with Lens.without_recording():
                entry = LogWatcher.entry(record)

            self._deliver(entry)
        except Exception:
            return

    @staticmethod
    def _wanted(record: logging.LogRecord) -> bool:
        if not Lens.watching(LogWatcher.name) or not Lens.is_recording():
            return False

        if LensLogHandler._excluded(record.name):
            return False

        return FRAMEWORK_LOGGING not in record.pathname

    @staticmethod
    def _excluded(name: str) -> bool:
        return any(
            name == prefix or name.startswith(f"{prefix}.") for prefix in (OWN_LOGGER, *Lens.config.log_exclude)
        )

    @staticmethod
    def _deliver(entry: IncomingEntry) -> None:
        if Lens.collecting(LogWatcher.name):
            Lens.collect(entry)
            return

        sink.offer(entry)
