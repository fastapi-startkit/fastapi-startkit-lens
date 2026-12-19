import logging
import math
import time

from fastapi_startkit.masoniteorm.models import Model
from sqlalchemy import event
from sqlalchemy.engine import Engine

from fastapi_startkit_lens import redaction
from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.incoming_entry import IncomingEntry
from fastapi_startkit_lens.sql_fingerprint import family_hash
from fastapi_startkit_lens.lens import Lens
from fastapi_startkit_lens.watchers.watcher import Watcher

logger = logging.getLogger(__name__)

MAX_SQL_CHARS = 4000

MAX_BINDINGS = 50

MAX_BINDING_CHARS = 200

ENTRIES_TABLE = "lens_entries"

STARTED_AT = "_lens_started_at"


class QueryWatcher(Watcher):
    name = "queries"

    _installed = False

    def register(self, app) -> None:
        if QueryWatcher._installed:
            return

        event.listen(Engine, "before_cursor_execute", QueryWatcher.started)
        event.listen(Engine, "after_cursor_execute", QueryWatcher.finished)
        QueryWatcher._installed = True

    @staticmethod
    def started(conn, cursor, statement, parameters, context, executemany) -> None:
        if context is None or ENTRIES_TABLE in statement or not Lens.collecting(QueryWatcher.name):
            return

        if Lens.query_capacity_reached():
            Lens.drop_query()
            return

        setattr(context, STARTED_AT, time.perf_counter())

    @staticmethod
    def finished(conn, cursor, statement, parameters, context, executemany) -> None:
        started_at = getattr(context, STARTED_AT, None)

        if started_at is None:
            return

        duration_ms = (time.perf_counter() - started_at) * 1000

        try:
            entry = QueryWatcher.entry(conn.engine, statement, parameters, duration_ms)
            entry.content["offset_ms"] = QueryWatcher.offset_ms(started_at)
            Lens.collect(entry)
        except Exception:
            logger.debug("Lens could not record a query", exc_info=True)

    @staticmethod
    def entry(engine: Engine, statement: str, parameters, duration_ms: float) -> IncomingEntry:
        sql = statement[:MAX_SQL_CHARS]
        entry = IncomingEntry.make(
            EntryType.QUERY,
            {
                "sql": sql,
                "bindings": QueryWatcher.bindings(
                    redaction.bindings(statement, parameters, Lens.config.redact_keys)
                ),
                "duration_ms": round(duration_ms, 2),
                "connection": QueryWatcher.connection_name(engine),
                "slow": duration_ms >= Lens.config.slow_query_ms,
            },
        )
        entry.family_hash = family_hash(sql)

        return entry

    @staticmethod
    def offset_ms(started_at: float) -> float | None:
        timeline = Lens.timeline()
        return timeline.offset_ms(started_at) if timeline else None

    @staticmethod
    def connection_name(engine: Engine) -> str:
        connections = Model.db_manager.connections if Model.db_manager else {}

        return next(
            (name for name, connection in connections.items() if connection.engine.sync_engine is engine),
            engine.dialect.name,
        )

    @staticmethod
    def bindings(params) -> list | dict:
        if params is None:
            return []

        if isinstance(params, (dict, list, tuple)):
            return QueryWatcher.binding(params)

        return [QueryWatcher.binding(params)]

    @staticmethod
    def binding(value):
        if value is None or isinstance(value, (bool, int)):
            return value

        if isinstance(value, float):
            return value if math.isfinite(value) else str(value)

        if isinstance(value, dict):
            items = list(value.items())[:MAX_BINDINGS]
            return {str(key): QueryWatcher.binding(item) for key, item in items}

        if isinstance(value, (list, tuple)):
            return [QueryWatcher.binding(item) for item in value[:MAX_BINDINGS]]

        return str(value)[:MAX_BINDING_CHARS]
