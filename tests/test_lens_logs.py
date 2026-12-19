import asyncio
import contextlib
import json
import logging
import re
import threading
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import httpx
from fastapi_startkit.masoniteorm.models import Model
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from sqlalchemy import text

from fastapi_startkit_lens import EntryType, Lens
from fastapi_startkit_lens.config import LensConfig
from fastapi_startkit_lens.http.middleware import Authorize
from fastapi_startkit_lens.watchers.request_watcher import LensMiddleware
from fastapi_startkit_lens.storage import DatabaseEntriesRepository, EntryModel
from fastapi_startkit_lens.storage.log_list import LogListQuery, entries_query
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange
from fastapi_startkit_lens.watchers.log_watcher import LogWatcher, LensLogHandler, sink
from tests.test_case import DatabaseTestCase

ENDPOINT = "/lens/api/logs"


def _config(level: str = "DEBUG") -> LensConfig:
    config = LensConfig()
    config.enabled = True
    config.watchers = {"logs": True, "requests": True}
    config.log_level = level
    return config


async def _seed(
    message: str = "hello",
    level: str = "INFO",
    logger: str = "app.tasks",
    ago: timedelta = timedelta(minutes=5),
    at: datetime | None = None,
    batch_id: str | None = None,
    source: str | None = "request",
) -> str:
    created_at = at or datetime.now(UTC) - ago
    entry_uuid = str(uuid.uuid4())
    content = {
        "level": level,
        "logger": logger,
        "message": message,
        "context": {},
        "source": source,
        "file": "app/tasks.py",
        "line": 12,
        "function": "run",
    }
    await EntryModel.insert(
        {
            "uuid": entry_uuid,
            "batch_id": batch_id,
            "type": EntryType.LOG,
            "content": json.dumps(content),
            "tags": json.dumps([]),
            "created_at": created_at,
            "updated_at": created_at,
        }
    )

    return entry_uuid


def _cursor(entry: dict) -> str:
    return f"&before_at={quote(entry['created_at'])}&before_id={entry['id']}"


async def _seed_batch_entry(batch_id: str, entry_type: str, content: dict) -> str:
    entry_uuid = str(uuid.uuid4())
    await EntryModel.insert(
        {
            "uuid": entry_uuid,
            "batch_id": batch_id,
            "type": entry_type,
            "content": json.dumps(content),
            "tags": json.dumps([]),
            "created_at": datetime.now(UTC),
            "updated_at": datetime.now(UTC),
        }
    )

    return entry_uuid


class LogsTestCase(DatabaseTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self._config = Lens.config
        self._repository = Lens.repository
        self._gate = Authorize.gate()
        Authorize.forget()
        Lens.configure(_config(), DatabaseEntriesRepository())

    async def asyncTearDown(self):
        Authorize.using(self._gate)
        Lens.start_recording()
        Lens.configure(self._config, self._repository)
        await super().asyncTearDown()

    async def _get(self, path: str, query: str = "") -> dict:
        response = await self.get(f"{ENDPOINT}{path}{query}")
        response.assert_ok()
        return response.json()


class TestLogWatcher(LogsTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.handler = LensLogHandler(level="DEBUG")
        self.logger = logging.getLogger("tests.lens.logs")
        self.logger.setLevel(logging.DEBUG)
        self.logger.propagate = False
        self.logger.addHandler(self.handler)
        await self._purge_committed_entries()

    async def asyncTearDown(self):
        self.logger.removeHandler(self.handler)
        await self._settle()
        await super().asyncTearDown()
        await self._purge_committed_entries()

    async def _purge_committed_entries(self) -> None:
        async with Model.db_manager.connection(None).engine.begin() as handle:
            await handle.execute(text("DELETE FROM lens_entries"))

    async def _settle(self) -> None:
        await asyncio.sleep(0)
        await sink.settle()

    async def test_a_record_inside_a_batch_is_stored_with_its_batch_id_and_source(self) -> None:
        tokens = Lens.open_batch("batch-1", "job")
        self.logger.warning("retrying %s", "audio", extra={"lexeme_id": 7, "password": "hunter2"})
        await Lens.close_batch(tokens)

        entry = await EntryModel.where("type", EntryType.LOG).first()
        content = entry.payload()

        assert entry.batch_id == "batch-1"
        assert content["level"] == "WARNING"
        assert content["logger"] == "tests.lens.logs"
        assert content["message"] == "retrying audio"
        assert content["source"] == "job"
        assert content["context"] == {"lexeme_id": 7, "password": "[redacted]"}
        assert content["file"].endswith("tests/test_lens_logs.py")
        assert content["function"] == "test_a_record_inside_a_batch_is_stored_with_its_batch_id_and_source"
        assert entry.tag_list() == ["level:warning"]

    async def test_a_noisy_batch_is_capped_with_one_truncation_marker(self) -> None:
        Lens.config.log_limit = 3
        tokens = Lens.open_batch("batch-1", "job")
        for number in range(10):
            self.logger.info("line %s", number)
        await Lens.close_batch(tokens)

        contents = [entry.payload() async for entry in self._logs_in_order()]

        assert [content["message"] for content in contents[:3]] == ["line 0", "line 1", "line 2"]
        assert len(contents) == 4
        assert contents[3]["logger"] == "lens"
        assert contents[3]["level"] == "WARNING"
        assert contents[3]["source"] == "job"
        assert "limit of 3" in contents[3]["message"]
        assert "7 further" in contents[3]["message"]

        marker = await EntryModel.where("type", EntryType.LOG).order_by("id", "desc").first()

        assert marker.batch_id == "batch-1"
        assert marker.tag_list() == ["level:warning"]

    async def test_a_batch_within_the_cap_has_no_truncation_marker(self) -> None:
        Lens.config.log_limit = 3
        tokens = Lens.open_batch("batch-1")
        for number in range(3):
            self.logger.info("line %s", number)
        await Lens.close_batch(tokens)

        assert await EntryModel.where("type", EntryType.LOG).count() == 3

    async def test_the_cap_is_per_batch(self) -> None:
        Lens.config.log_limit = 2
        for batch_id in ("batch-1", "batch-2"):
            tokens = Lens.open_batch(batch_id)
            for number in range(5):
                self.logger.info("line %s", number)
            await Lens.close_batch(tokens)

        assert await EntryModel.where("batch_id", "batch-2").where("type", EntryType.LOG).count() == 3

    def test_the_default_cap_is_two_hundred(self) -> None:
        assert LensConfig().log_limit == 200

    async def test_the_entry_is_timed_when_the_record_was_emitted(self) -> None:
        tokens = Lens.open_batch("batch-1")
        before = datetime.now(UTC)
        self.logger.info("first")
        await asyncio.sleep(0.05)
        self.logger.info("second")
        await Lens.close_batch(tokens)

        first, second = [entry async for entry in self._logs_in_order()]

        assert first.created_at >= before
        assert second.created_at - first.created_at >= timedelta(milliseconds=40)

    async def _logs_in_order(self):
        for entry in await EntryModel.where("type", EntryType.LOG).order_by("id").get():
            yield entry

    async def test_a_record_outside_any_batch_is_recorded_without_one(self) -> None:
        self.logger.info("scheduler tick")
        await self._settle()

        entry = await EntryModel.where("type", EntryType.LOG).first()

        assert entry.payload()["message"] == "scheduler tick"
        assert entry.batch_id is None

    async def test_records_below_the_minimum_level_are_ignored(self) -> None:
        self.handler.setLevel(logging.WARNING)
        tokens = Lens.open_batch("batch-1")
        self.logger.info("chatter")
        self.logger.error("boom")
        await Lens.close_batch(tokens)

        levels = [entry.payload()["level"] async for entry in self._logs_in_order()]

        assert levels == ["ERROR"]

    async def test_critical_records_are_counted_as_errors(self) -> None:
        tokens = Lens.open_batch("batch-1")
        self.logger.critical("down")
        await Lens.close_batch(tokens)

        assert (await EntryModel.where("type", EntryType.LOG).first()).payload()["level"] == "ERROR"

    async def test_lens_own_records_are_never_recorded(self) -> None:
        own = logging.getLogger("fastapi_startkit_lens.lens")
        own.setLevel(logging.DEBUG)
        own.addHandler(self.handler)
        try:
            tokens = Lens.open_batch("batch-1")
            own.warning("Lens could not store 3 entries")
            await Lens.close_batch(tokens)
        finally:
            own.removeHandler(self.handler)

        assert await EntryModel.where("type", EntryType.LOG).count() == 0

    async def test_records_emitted_while_recording_is_suspended_are_ignored(self) -> None:
        tokens = Lens.open_batch("batch-1")
        with Lens.without_recording():
            self.logger.error("storing entries")
        await Lens.close_batch(tokens)

        assert await EntryModel.where("type", EntryType.LOG).count() == 0

    async def test_the_watcher_can_be_switched_off(self) -> None:
        Lens.config.watchers["logs"] = False
        tokens = Lens.open_batch("batch-1")
        self.logger.error("boom")
        await Lens.close_batch(tokens)

        assert await EntryModel.where("type", EntryType.LOG).count() == 0

    async def test_records_re_emitted_by_the_framework_logger_are_ignored(self) -> None:
        pathname = "/srv/.venv/lib/fastapi_startkit/logging/drivers/LogSingleDriver.py"
        record = logging.LogRecord("root", logging.DEBUG, pathname, 60, "/srv/x.py:1 - message", (), None)

        tokens = Lens.open_batch("batch-1")
        self.handler.handle(record)
        await Lens.close_batch(tokens)

        assert await EntryModel.where("type", EntryType.LOG).count() == 0

    @contextlib.contextmanager
    def _fresh_registration(self):
        root = logging.getLogger()
        booted = LogWatcher._handler is not None
        LogWatcher.unregister()
        others = root.handlers[:]
        LogWatcher().register(None)
        try:
            yield root, LogWatcher._handler
        finally:
            LogWatcher.unregister()
            root.handlers[:] = others
            if booted:
                LogWatcher().register(None)

    async def test_the_registered_handler_survives_the_framework_removing_root_handlers(self) -> None:
        with self._fresh_registration() as (root, registered):
            for handler in root.handlers[:]:
                root.removeHandler(handler)

            assert root.handlers == [registered]

    async def test_the_registered_handler_survives_clearing_and_replacing_root_handlers(self) -> None:
        with self._fresh_registration() as (root, registered):
            root.handlers.clear()
            assert registered in root.handlers

            root.handlers[:] = []
            assert registered in root.handlers

            del root.handlers[:]
            assert registered in root.handlers

    async def test_a_replaced_handler_list_is_pinned_again_when_a_batch_opens(self) -> None:
        with self._fresh_registration() as (root, registered):
            root.handlers = []
            assert registered not in root.handlers

            tokens = Lens.open_batch("batch-1")
            await Lens.close_batch(tokens)

            assert registered in root.handlers

    async def test_unregistering_restores_a_plain_handler_list(self) -> None:
        with self._fresh_registration() as (root, registered):
            LogWatcher.unregister()

            assert registered not in root.handlers
            assert type(root.handlers) is list

    async def test_the_sql_echo_and_driver_loggers_are_excluded_by_default(self) -> None:
        tokens = Lens.open_batch("batch-1")
        for name in ("sqlalchemy.engine.Engine", "sqlalchemy.engine", "asyncpg.pool", "uvicorn.access"):
            record = logging.LogRecord(name, logging.INFO, __file__, 1, "SELECT ?", (), None)
            self.handler.handle(record)
        self.logger.info("kept")
        await Lens.close_batch(tokens)

        messages = [entry.payload()["message"] async for entry in self._logs_in_order()]

        assert messages == ["kept"]

    async def test_the_excluded_loggers_are_configurable(self) -> None:
        Lens.config.log_exclude = ["tests.lens"]
        tokens = Lens.open_batch("batch-1")
        self.logger.info("dropped")
        logging.getLogger("sqlalchemy.engine.Engine").handle(
            logging.LogRecord("sqlalchemy.engine.Engine", logging.INFO, __file__, 1, "echo", (), None)
        )
        await Lens.close_batch(tokens)

        assert await EntryModel.where("type", EntryType.LOG).count() == 0

    async def test_secrets_in_messages_and_context_are_redacted(self) -> None:
        tokens = Lens.open_batch("batch-1")
        self.logger.info(
            "Authorization: Bearer abc123SECRET token=xyz789 password=hunter2",
            extra={"note": "retry with access_token=leaky&page=2"},
        )
        self.logger.info("payload %s", {"password": "hunter2", "api_key": "k", "name": "bob"})
        await Lens.close_batch(tokens)

        stored = [entry.payload() async for entry in self._logs_in_order()]
        text = json.dumps(stored)

        for secret in ("abc123SECRET", "xyz789", "hunter2", "'k'", "leaky"):
            assert secret not in text
        assert "bob" in stored[1]["message"]
        assert "page=2" in stored[0]["context"]["note"]

    async def test_a_thread_without_an_event_loop_is_recorded(self) -> None:
        self.logger.info("from the loop")
        await self._settle()

        await asyncio.get_running_loop().run_in_executor(None, self._log_from_thread)
        await self._settle()

        messages = sorted([entry.payload()["message"] async for entry in self._logs_in_order()])
        assert messages == ["from the loop", "from the thread"]

    def _log_from_thread(self) -> None:
        worker = threading.Thread(target=lambda: self.logger.warning("from the thread"))
        worker.start()
        worker.join()

    async def test_a_worker_thread_started_by_to_thread_outside_a_batch_is_recorded(self) -> None:
        sink.remember_loop()

        await asyncio.to_thread(self.logger.error, "from to_thread")
        await self._settle()

        entry = await EntryModel.where("type", EntryType.LOG).first()

        assert entry.payload()["message"] == "from to_thread"
        assert entry.batch_id is None

    async def test_the_out_of_batch_buffer_is_bounded_and_reports_what_it_dropped(self) -> None:
        Lens.config.log_buffer_size = 5
        for number in range(12):
            self.logger.info("line %s", number)
        await self._settle()

        contents = [entry.payload() async for entry in self._logs_in_order()]

        assert [content["message"] for content in contents[:5]] == [f"line {number}" for number in range(5)]
        assert contents[-1]["logger"] == "lens"
        assert "7 log entries were dropped" in contents[-1]["message"]

    async def test_out_of_batch_records_are_flushed_in_batches_not_one_task_each(self) -> None:
        stored = []

        class Counting(DatabaseEntriesRepository):
            async def store(self, entries):
                stored.append(len(entries))
                await super().store(entries)

        Lens.configure(_config(), Counting())
        for number in range(30):
            self.logger.info("line %s", number)
        await self._settle()

        assert sum(stored) == 30
        assert len(stored) < 30

    async def test_a_batch_shared_with_worker_threads_never_exceeds_its_cap(self) -> None:
        Lens.config.log_limit = 10
        tokens = Lens.open_batch("batch-1")
        await asyncio.gather(*[asyncio.to_thread(self.logger.info, f"line {number}") for number in range(40)])
        await Lens.close_batch(tokens)

        contents = [entry.payload() async for entry in self._logs_in_order()]

        assert len(contents) == 11
        assert len([content for content in contents if content["logger"] == "lens"]) == 1

    async def test_requests_to_ignored_paths_do_not_record_anything_they_log(self) -> None:
        seen = {}

        async def probe(request):
            seen[request.url.path] = Lens.is_recording()
            return PlainTextResponse("ok")

        app = Starlette(routes=[Route("/lens/api/x", probe), Route("/other", probe)])
        app.add_middleware(LensMiddleware)

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            await client.get("/lens/api/x")
            await client.get("/other")

        assert seen == {"/lens/api/x": False, "/other": True}

    async def test_a_failing_store_does_not_break_the_caller_or_loop(self) -> None:
        class Failing(DatabaseEntriesRepository):
            async def store(self, entries):
                raise RuntimeError("database is down")

        Lens.configure(_config(), Failing())
        tokens = Lens.open_batch("batch-1")
        self.logger.error("boom")
        await Lens.close_batch(tokens)

        assert await EntryModel.where("type", EntryType.LOG).count() == 0

    def test_the_default_level_is_debug_locally_and_info_elsewhere(self) -> None:
        from unittest.mock import patch

        with patch.dict("os.environ", {"APP_ENV": "production"}):
            production = LensConfig()
        with patch.dict("os.environ", {"APP_ENV": "local"}):
            local = LensConfig()

        assert production.log_level == "INFO"
        assert local.log_level == "DEBUG"
        assert LogWatcher.level_name(logging.CRITICAL) == "ERROR"


class TestLogList(LogsTestCase):
    async def test_logs_are_listed_newest_first_with_their_fields(self) -> None:
        older = await _seed("older", ago=timedelta(minutes=9))
        newer = await _seed("newer", level="ERROR", logger="app.routes", batch_id="b-1", source="job")

        payload = await self._get("")

        assert [entry["uuid"] for entry in payload["entries"]] == [newer, older]
        first = payload["entries"][0]
        assert first["level"] == "ERROR"
        assert first["logger"] == "app.routes"
        assert first["message"] == "newer"
        assert first["source"] == "job"
        assert first["batch_id"] == "b-1"
        assert first["file"] == "app/tasks.py"
        assert first["line"] == 12
        assert first["created_at"]
        assert payload["has_more"] is False

    async def test_other_entry_types_are_excluded(self) -> None:
        await _seed()
        await _seed_batch_entry("b", EntryType.REQUEST, {"method": "GET"})

        assert len((await self._get(""))["entries"]) == 1

    async def test_the_range_excludes_older_logs(self) -> None:
        recent = await _seed(ago=timedelta(minutes=30))
        await _seed(ago=timedelta(hours=2))

        payload = await self._get("", "?range=1h")

        assert [entry["uuid"] for entry in payload["entries"]] == [recent]

    async def test_unknown_ranges_and_levels_are_rejected(self) -> None:
        (await self.get(f"{ENDPOINT}?range=2d")).assert_status(422)
        (await self.get(f"{ENDPOINT}?level=TRACE")).assert_status(422)

    async def test_levels_can_be_combined(self) -> None:
        await _seed(level="DEBUG")
        await _seed(level="INFO")
        warning = await _seed(level="WARNING")
        error = await _seed(level="ERROR")

        payload = await self._get("", "?level=WARNING&level=ERROR")

        assert [entry["uuid"] for entry in payload["entries"]] == [error, warning]

    async def test_the_logger_filter_is_exact(self) -> None:
        match = await _seed(logger="httpx")
        await _seed(logger="httpx.client")

        payload = await self._get("", "?logger=httpx")

        assert [entry["uuid"] for entry in payload["entries"]] == [match]

    async def test_search_matches_messages_loggers_and_batch_ids_without_wildcards(self) -> None:
        by_message = await _seed("retrying generate_lexeme_audio", logger="a")
        by_logger = await _seed("x", logger="uvicorn.access")
        by_batch = await _seed("y", logger="b", batch_id="req-9f3a")
        await _seed("100 percent done", logger="c")

        assert [e["uuid"] for e in (await self._get("", "?search=RETRYING"))["entries"]] == [by_message]
        assert [e["uuid"] for e in (await self._get("", "?search=generate_lexeme"))["entries"]] == [by_message]
        assert [e["uuid"] for e in (await self._get("", "?search=access"))["entries"]] == [by_logger]
        assert [e["uuid"] for e in (await self._get("", "?search=9f3a"))["entries"]] == [by_batch]
        assert (await self._get("", "?search=%25"))["entries"] == []
        assert (await self._get("", "?search=g_n"))["entries"] == []

    async def test_search_is_bounded(self) -> None:
        await _seed("a" * 300)

        payload = await self._get("", f"?search={'a' * 500}")

        assert len(payload["entries"]) == 1

    async def test_a_cursor_whose_row_was_pruned_still_pages(self) -> None:
        uuids = [await _seed(str(index), ago=timedelta(minutes=10 - index)) for index in range(3)]

        first = await self._get("", "?limit=1")
        await EntryModel.where("uuid", first["entries"][0]["uuid"]).delete()
        second = await self._get("", f"?limit=5{_cursor(first['entries'][0])}")

        assert [entry["uuid"] for entry in second["entries"]] == [uuids[1], uuids[0]]

    async def test_a_half_specified_cursor_is_rejected(self) -> None:
        response = await self.get(f"{ENDPOINT}?before_id=5")

        assert response.status_code == 422

    async def test_pages_continue_after_the_last_seen_row(self) -> None:
        uuids = [await _seed(str(index), ago=timedelta(minutes=10 - index)) for index in range(3)]

        first = await self._get("", "?limit=2")
        second = await self._get("", f"?limit=2{_cursor(first['entries'][-1])}")

        assert first["has_more"] is True
        assert [entry["uuid"] for entry in first["entries"]] == [uuids[2], uuids[1]]
        assert [entry["uuid"] for entry in second["entries"]] == [uuids[0]]
        assert second["has_more"] is False

    async def test_a_full_last_page_has_no_more(self) -> None:
        await _seed()
        await _seed()

        payload = await self._get("", "?limit=2")

        assert len(payload["entries"]) == 2
        assert payload["has_more"] is False

    async def test_rows_are_ordered_by_time_then_id_across_pages(self) -> None:
        moment = datetime.now(UTC) - timedelta(minutes=1)
        late = await _seed(at=moment)
        early = await _seed(at=moment - timedelta(minutes=5))
        tie_low = await _seed(at=moment - timedelta(minutes=2))
        tie_high = await _seed(at=moment - timedelta(minutes=2))

        seen = []
        cursor = ""
        while True:
            payload = await self._get("", f"?limit=1{cursor}")
            seen += [entry["uuid"] for entry in payload["entries"]]
            if not payload["has_more"]:
                break
            cursor = _cursor(payload["entries"][-1])

        assert seen == [late, tie_high, tie_low, early]

    async def test_the_limit_is_capped(self) -> None:
        for _ in range(3):
            await _seed()

        assert len((await self._get("", "?limit=0"))["entries"]) == 1
        assert len((await self._get("", "?limit=100000"))["entries"]) == 3

    async def test_the_page_query_walks_the_type_and_time_index(self) -> None:
        await _seed()
        query = entries_query(
            LogListQuery(
                window=DashboardRange.HOUR,
                levels=("ERROR",),
                logger="x",
                search="y",
                before_at=datetime.now(UTC),
                before_id=1,
            )
        )
        connection = Model.db_manager.connection(None)

        await connection.statement("set enable_seqscan = off")
        await connection.statement("set enable_sort = off")
        try:
            plan = await connection.select(f"explain {query.to_qmark()}", list(query.get_bindings()))
        finally:
            await connection.statement("set enable_seqscan = on")
            await connection.statement("set enable_sort = on")

        text = "\n".join(str(next(iter(row.values()))) for row in plan)
        walked = re.search(r"Index Scan Backward using (\w+) on lens_entries", text)
        assert walked, text
        index = await connection.select_one(
            "select indexdef from pg_indexes where tablename = 'lens_entries' and indexname = ?", [walked[1]]
        )
        assert "(type, created_at" in index["indexdef"]
        assert "Seq Scan" not in text


class TestLogDashboard(LogsTestCase):
    async def test_counts_by_level_within_the_range(self) -> None:
        for level in ("DEBUG", "DEBUG", "INFO", "WARNING", "ERROR"):
            await _seed(level=level, ago=timedelta(minutes=10))
        await _seed(level="ERROR", ago=timedelta(hours=30))

        payload = await self._get("/dashboard", "?range=24h")

        assert payload["totals"] == {"total": 5, "debug": 2, "info": 1, "warning": 1, "error": 1}
        assert len(payload["buckets"]) == 24
        assert (
            sum(bucket["debug"] + bucket["info"] + bucket["warning"] + bucket["error"] for bucket in payload["buckets"])
            == 5
        )
        assert payload["range"]["start"] < payload["range"]["end"]

    async def test_an_empty_range_is_all_zeroes(self) -> None:
        payload = await self._get("/dashboard")

        assert payload["totals"] == {"total": 0, "debug": 0, "info": 0, "warning": 0, "error": 0}

    async def test_the_range_is_validated(self) -> None:
        (await self.get(f"{ENDPOINT}/dashboard?range=3d")).assert_status(422)


class TestLogLoggers(LogsTestCase):
    async def test_distinct_loggers_in_the_range_sorted(self) -> None:
        await _seed(logger="httpx")
        await _seed(logger="app.tasks")
        await _seed(logger="httpx")
        await _seed(logger="old", ago=timedelta(hours=3))

        payload = await self._get("/loggers", "?range=1h")

        assert payload == {"loggers": ["app.tasks", "httpx"]}


class TestLogRelated(LogsTestCase):
    async def test_the_request_exception_and_job_of_the_batch_are_resolved(self) -> None:
        request = await _seed_batch_entry(
            "b-1",
            EntryType.REQUEST,
            {"method": "POST", "path": "/api/x/1", "route": "/api/x/{id}", "status_code": 500, "user_id": 1},
        )
        exception = await _seed_batch_entry("b-1", EntryType.EXCEPTION, {"class": "ValueError", "message": "bad"})
        job = await _seed_batch_entry("b-1", EntryType.JOB, {"name": "tasks.run", "status": "failed"})
        await _seed_batch_entry("other", EntryType.REQUEST, {"method": "GET"})
        log = await _seed(batch_id="b-1")

        payload = await self._get(f"/{log}/related")

        assert payload["request"] == {
            "uuid": request,
            "method": "POST",
            "path": "/api/x/1",
            "route": "/api/x/{id}",
            "status_code": 500,
            "user_id": 1,
        }
        assert payload["exception"] == {"uuid": exception, "class": "ValueError", "message": "bad"}
        assert payload["job"] == {"uuid": job, "name": "tasks.run", "status": "failed"}

    async def test_a_log_without_a_batch_has_no_related_entries(self) -> None:
        log = await _seed()

        assert await self._get(f"/{log}/related") == {"request": None, "exception": None, "job": None}

    async def test_unknown_and_non_log_entries_are_not_found(self) -> None:
        request = await _seed_batch_entry("b", EntryType.REQUEST, {})

        (await self.get(f"{ENDPOINT}/{uuid.uuid4()}/related")).assert_status(404)
        (await self.get(f"{ENDPOINT}/{request}/related")).assert_status(404)
        (await self.get(f"{ENDPOINT}/not-a-uuid/related")).assert_status(404)
