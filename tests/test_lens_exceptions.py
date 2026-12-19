import json
import traceback
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi_startkit.masoniteorm.models import Model
from httpx import ASGITransport, AsyncClient
from jinja2 import DictLoader, Environment
from fastapi import FastAPI, HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware

from fastapi_startkit_lens import EntryType, Lens
from fastapi_startkit_lens import exception_report
from fastapi_startkit_lens.config import LensConfig
from fastapi_startkit_lens.console.commands import BackfillExceptionGroupsCommand
from fastapi_startkit_lens.console.commands.backfill_exception_groups_command import (
    DRY_RUN_NOTE,
    LEGACY_TRUNCATION_NOTE,
    REGROUP_NOTE,
)
from fastapi_startkit_lens.http.middleware import Authorize
from fastapi_startkit_lens.storage import DatabaseEntriesRepository, EntryModel
from fastapi_startkit_lens.storage import exception_groups
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange
from fastapi_startkit_lens.watchers.request_watcher import LensMiddleware
from tests.test_case import DatabaseTestCase
from tests.test_lens_thresholds import WRITE

NOW = datetime(2026, 9, 27, 12, 0, tzinfo=UTC)


def _config() -> LensConfig:
    config = LensConfig()
    config.enabled = True
    config.watchers = {"requests": True, "exceptions": True, "queries": False, "jobs": True}
    return config


def _load_lexeme(lexeme_id: int) -> None:
    raise LookupError(f"Lexeme {lexeme_id} not found for 'bonjour'")


def _parse(document: str) -> dict:
    return json.loads(document)


def _caught(callback, *args) -> BaseException:
    try:
        callback(*args)
    except Exception as exception:
        return exception

    raise AssertionError("expected an exception")


def _render_broken_template() -> None:
    environment = Environment(loader=DictLoader({"lessons/summary.html": "<p>{{ total / count }}</p>"}))
    environment.get_template("lessons/summary.html").render(total=1, count=0)


def _ping(depth: int) -> None:
    if depth == 0:
        raise RecursionError("too deep")

    _pong(depth - 1)


def _pong(depth: int) -> None:
    _ping(depth)


def _recursive(depth: int) -> None:
    if depth == 0:
        raise RecursionError("too deep")

    _recursive(depth - 1)


async def _seed(
    family_hash: str | None,
    ago: timedelta,
    handled: bool = False,
    user: dict | None = None,
    batch_id: str | None = None,
    anchor: datetime = NOW,
    **content,
) -> str:
    created_at = anchor - ago
    entry_uuid = str(uuid.uuid4())

    await EntryModel.insert(
        {
            "uuid": entry_uuid,
            "batch_id": batch_id,
            "family_hash": family_hash,
            "type": EntryType.EXCEPTION,
            "content": json.dumps(
                {
                    "class": "LookupError",
                    "message": "Lexeme 1 not found",
                    "source": "POST /api/lexemes/{lexeme}/audio",
                    "handled": handled,
                    "user_id": user["id"] if user else None,
                    "user": user,
                    "python_version": "3.13.1",
                    "startkit_version": "0.58.0",
                    "hostname": "web-1",
                    **content,
                }
            ),
            "tags": json.dumps([]),
            "created_at": created_at,
            "updated_at": created_at,
        }
    )

    return entry_uuid


class ExceptionTestCase(DatabaseTestCase):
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


class TestFingerprint(ExceptionTestCase):
    def test_the_same_error_with_different_values_shares_a_fingerprint(self) -> None:
        first = exception_report.entry(_caught(_load_lexeme, 1))
        second = exception_report.entry(_caught(_load_lexeme, 982))

        assert first.family_hash == second.family_hash

    def test_a_different_error_gets_a_different_fingerprint(self) -> None:
        lookup = exception_report.entry(_caught(_load_lexeme, 1))
        decode = exception_report.entry(_caught(_parse, "{"))

        assert lookup.family_hash != decode.family_hash

    def test_the_same_class_raised_elsewhere_gets_a_different_fingerprint(self) -> None:
        def elsewhere() -> None:
            raise LookupError("Lexeme 1 not found for 'bonjour'")

        assert (
            exception_report.entry(_caught(elsewhere)).family_hash
            != exception_report.entry(_caught(_load_lexeme, 1)).family_hash
        )

    def test_single_member_exception_groups_are_unwrapped(self) -> None:
        def wrapped() -> None:
            try:
                _load_lexeme(1)
            except LookupError as exception:
                raise ExceptionGroup("unhandled errors in a TaskGroup", [ExceptionGroup("inner", [exception])])

        plain = exception_report.entry(_caught(_load_lexeme, 1))
        grouped = exception_report.entry(_caught(wrapped))

        assert grouped.content["class"] == "LookupError"
        assert grouped.content["message"] == "Lexeme 1 not found for 'bonjour'"
        assert grouped.content["frames"][-1]["name"] == "_load_lexeme"
        assert grouped.family_hash == plain.family_hash
        assert "ExceptionGroup" not in grouped.content["traceback"]
        assert grouped.content["traceback_truncated"] is False

    def test_multi_member_exception_groups_are_kept_whole(self) -> None:
        def wrapped() -> None:
            raise ExceptionGroup("several", [ValueError("a"), KeyError("b")])

        assert exception_report.entry(_caught(wrapped)).content["class"] == "ExceptionGroup"

    def test_the_message_does_not_split_a_group(self) -> None:
        live = exception_report.entry(_caught(_load_lexeme, 1))
        reworded = {**live.content, "message": "a completely different message"}

        assert exception_report.fingerprint_from_content(reworded) == live.family_hash

    def test_the_same_error_in_a_different_location_gets_a_different_fingerprint(self) -> None:
        content = {**exception_report.entry(_caught(_load_lexeme, 1)).content, "source": None}
        on_audio = {**content, "method": "POST", "route": "/api/lexemes/{lexeme}/audio"}
        on_listen = {**content, "method": "GET", "route": "/listen"}
        in_task = {**content, "source": "app.tasks:generate_lexeme_audio"}

        hashes = {exception_report.fingerprint_from_content(item) for item in (on_audio, on_listen, in_task)}

        assert len(hashes) == 3

    def test_the_location_uses_the_route_template_task_or_unmatched_routes(self) -> None:
        assert (
            exception_report.location(
                {"method": "POST", "route": "/api/lexemes/{lexeme}/audio", "path": "/api/lexemes/9/audio"}
            )
            == "POST /api/lexemes/{lexeme}/audio"
        )
        assert exception_report.location({"method": "GET", "route": None, "path": "/wp-admin"}) == "Unmatched routes"
        assert (
            exception_report.location({"source": "app.tasks:generate_lexeme_audio"})
            == "app.tasks:generate_lexeme_audio"
        )

    def test_the_backfill_fingerprint_matches_the_live_one(self) -> None:
        live = exception_report.entry(_caught(_load_lexeme, 5))

        assert exception_report.fingerprint_from_content(live.content) == live.family_hash

    def test_the_backfill_reads_the_innermost_trace_of_legacy_group_tracebacks(self) -> None:
        def wrapped() -> None:
            try:
                _load_lexeme(1)
            except LookupError as exception:
                raise ExceptionGroup("unhandled errors in a TaskGroup", [exception]) from KeyError("cause")

        raised = _caught(wrapped)
        live = exception_report.entry(raised)
        legacy = {**live.content, "frames": None, "traceback": "".join(traceback.format_exception(raised))}

        assert "  |   File" in legacy["traceback"]
        assert exception_report.fingerprint_from_content(legacy) == live.family_hash

    def test_the_backfill_matches_a_live_error_raised_inside_a_jinja_template(self) -> None:
        live = exception_report.entry(_caught(_render_broken_template))
        text_only = {**live.content, "frames": None}

        assert live.content["frames"][-1]["name"] == "top-level template code"
        assert exception_report.fingerprint_from_content(text_only) == live.family_hash

    def test_the_backfill_survives_truncated_tracebacks(self) -> None:
        live = exception_report.entry(_caught(_ping, 100))
        text_only = {**live.content, "frames": None}

        assert live.content["traceback_truncated"] is True
        assert live.content["traceback"].rstrip().endswith("RecursionError: too deep")
        assert exception_report.fingerprint_from_content(text_only) == live.family_hash


class TestFrames(ExceptionTestCase):
    def test_frames_run_outermost_to_innermost_with_app_context(self) -> None:
        frames = exception_report.entry(_caught(_load_lexeme, 1)).content["frames"]
        innermost = frames[-1]

        assert [frame["name"] for frame in frames] == ["_caught", "_load_lexeme"]
        assert innermost["file"] == "tests/test_lens_exceptions.py"
        assert innermost["function"] == "tests.test_lens_exceptions._load_lexeme"
        assert innermost["args"] == "(lexeme_id)"
        assert innermost["code"] == "raise LookupError(f\"Lexeme {lexeme_id} not found for 'bonjour'\")"
        assert innermost["is_vendor"] is False
        assert innermost["package"] is None
        assert innermost["context"]["start"] == innermost["line"] - 5
        assert innermost["context"]["lines"][5].strip() == innermost["code"]
        assert len(innermost["context"]["lines"]) == 11

    def test_vendor_frames_name_their_package_and_carry_no_context(self) -> None:
        frames = exception_report.entry(_caught(_parse, "{")).content["frames"]
        vendor = [frame for frame in frames if frame["is_vendor"]]

        assert vendor
        assert {frame["package"] for frame in vendor} == {"json"}
        assert all(frame["context"] is None for frame in vendor)

    def test_compiled_extension_frames_with_relative_filenames_are_vendor(self) -> None:
        assert exception_report.is_vendor("uvloop/handles/process.pyx") is True
        assert exception_report.is_vendor(str(Path.cwd() / "app" / "tasks.py")) is False

    def test_standard_library_frames_are_stored_relative_to_the_standard_library(self) -> None:
        frames = exception_report.entry(_caught(_parse, "{")).content["frames"]

        assert "json/decoder.py" in {frame["file"] for frame in frames}
        assert not [frame["file"] for frame in frames if Path(frame["file"]).is_absolute()]

    def test_other_home_paths_are_stored_relative_to_home(self) -> None:
        elsewhere = Path.home() / ".lens-elsewhere" / "tool.py"

        assert exception_report.relative_path(str(elsewhere)) == "~/.lens-elsewhere/tool.py"

    def test_frame_values_are_never_stored(self) -> None:
        def with_secret(password: str) -> None:
            raise ValueError("bad credentials")

        secret = uuid.uuid4().hex
        content = exception_report.entry(_caught(with_secret, secret)).content

        assert secret not in json.dumps(content)

    def test_template_frames_label_their_module_with_a_relative_path(self) -> None:
        template = str(exception_report.PROJECT_ROOT / "resources" / "templates" / "index.html")
        code = compile("raise LookupError('missing manifest')", template, "exec")

        frames = exception_report.entry(_caught(exec, code, {"__name__": template})).content["frames"]

        assert frames[-1]["function"] == "resources/templates/index.html.<module>"

    def test_deep_stacks_keep_only_the_innermost_frames(self) -> None:
        frames = exception_report.entry(_caught(_recursive, 200)).content["frames"]

        assert len(frames) == exception_report.MAX_FRAMES
        assert frames[-1]["code"] == 'raise RecursionError("too deep")'
        assert len(json.dumps(frames)) < 64_000


class TestCapture(ExceptionTestCase):
    async def test_reported_exceptions_are_handled_and_carry_runtime_facts(self) -> None:
        await Lens.report_exception(_caught(_load_lexeme, 3))

        entry = await EntryModel.where("type", EntryType.EXCEPTION).first()
        content = entry.payload()

        assert content["handled"] is True
        assert entry.family_hash == exception_report.entry(_caught(_load_lexeme, 3)).family_hash
        assert content["python_version"]
        assert content["hostname"]
        assert "startkit_version" in content
        assert content["entrypoint"]
        assert content["frames"][-1]["name"] == "_load_lexeme"
        assert "Lexeme 3 not found" in content["traceback"]

    async def test_report_is_silent_when_the_watcher_is_off(self) -> None:
        config = _config()
        config.watchers = {"exceptions": False}
        Lens.configure(config, DatabaseEntriesRepository())

        await Lens.report_exception(ValueError("boom"))

        assert await EntryModel.count() == 0

    async def test_escaping_request_exceptions_are_unhandled_with_the_user_and_route(self) -> None:
        app = FastAPI()

        @app.post("/lexemes/{lexeme}/audio")
        async def failing(lexeme: int, request: Request) -> None:
            request.state.user = SimpleNamespace(id=7, full_name="Ada", email="ada@example.com", role="admin")
            raise RuntimeError("storage offline")

        app.add_middleware(LensMiddleware)

        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t"
        ) as client:
            await client.post("/lexemes/4/audio")

        content = (await EntryModel.where("type", EntryType.EXCEPTION).first()).payload()

        assert content["handled"] is False
        assert content["source"] == "POST /lexemes/{lexeme}/audio"
        assert content["user_id"] == 7
        assert content["user"] == {"id": 7, "name": "Ada", "email": "ada@example.com", "tags": ["admin"]}

    async def test_failed_jobs_report_their_exception(self) -> None:
        from fastapi_startkit_lens.watchers.job_watcher import LensJobMiddleware

        middleware = LensJobMiddleware()
        message = SimpleNamespace(task_id="task-1", task_name="lexemes.generate_audio")
        middleware.pre_execute(message)

        await middleware.post_execute(message, SimpleNamespace(is_err=True, error=_caught(_load_lexeme, 2)))

        exception = await EntryModel.where("type", EntryType.EXCEPTION).first()

        assert exception.payload()["source"] == "lexemes.generate_audio"
        assert exception.payload()["handled"] is False
        assert exception.batch_id == "task-1:1"

    async def test_a_retried_job_reports_the_raised_exception_not_the_retry_placeholder(self) -> None:
        from taskiq.exceptions import NoResultError

        from fastapi_startkit_lens.watchers.job_watcher import LensJobMiddleware

        middleware = LensJobMiddleware()
        message = SimpleNamespace(task_id="task-3", task_name="app.tasks:generate_lexeme_audio")
        raised = _caught(_load_lexeme, 3)
        result = SimpleNamespace(is_err=True, error=raised)
        middleware.pre_execute(message)

        middleware.on_error(message, result, raised)
        result.error = NoResultError()
        await middleware.post_execute(message, result)

        exception = (await EntryModel.where("type", EntryType.EXCEPTION).first()).payload()
        job = (await EntryModel.where("type", EntryType.JOB).first()).payload()

        assert exception["class"] == "LookupError"
        assert exception["message"] == "Lexeme 3 not found for 'bonjour'"
        assert exception["frames"][-1]["name"] == "_load_lexeme"
        assert job["error"] == "Lexeme 3 not found for 'bonjour'"


class FailingRepository(DatabaseEntriesRepository):
    async def store(self, entries: list) -> None:
        raise ConnectionError("lens database is down")


class UnprintableError(Exception):
    def __str__(self) -> str:
        raise RuntimeError("cannot render")


class TestRecordingFailures(ExceptionTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        Lens.configure(_config(), FailingRepository())

    async def test_a_failing_repository_does_not_raise_from_report(self) -> None:
        with self.assertLogs("fastapi_startkit_lens.lens", "WARNING"):
            await Lens.report_exception(_caught(_load_lexeme, 1))

    async def test_an_exception_that_cannot_be_described_does_not_raise(self) -> None:
        Lens.configure(_config(), DatabaseEntriesRepository())

        await Lens.report_exception(UnprintableError())

        assert await EntryModel.count() == 0

    async def test_the_app_exception_escapes_unmasked_when_storage_fails(self) -> None:
        app = FastAPI()

        @app.get("/boom")
        async def boom() -> None:
            raise LookupError("the real problem")

        app.add_middleware(LensMiddleware)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
            with self.assertRaisesRegex(LookupError, "the real problem"):
                await client.get("/boom")

    async def test_a_failing_repository_does_not_break_a_failed_job(self) -> None:
        from fastapi_startkit_lens.watchers.job_watcher import LensJobMiddleware

        middleware = LensJobMiddleware()
        message = SimpleNamespace(task_id="task-2", task_name="lexemes.generate_audio")
        middleware.pre_execute(message)

        await middleware.post_execute(message, SimpleNamespace(is_err=True, error=_caught(_load_lexeme, 2)))


class TestBackfill(ExceptionTestCase):
    async def test_old_entries_are_fingerprinted_from_their_traceback(self) -> None:
        live = exception_report.entry(_caught(_load_lexeme, 1))
        legacy = {key: live.content[key] for key in ("class", "module", "message", "traceback", "source")}
        await _seed(None, timedelta(minutes=1), **legacy)
        await _seed("already", timedelta(minutes=1))

        assert await exception_groups.backfill() == 1

        assert await EntryModel.where("family_hash", live.family_hash).count() == 1
        assert await EntryModel.where("family_hash", "already").count() == 1

    async def test_a_middleware_wrapped_request_error_backfills_into_its_live_group(self) -> None:
        app = FastAPI()

        async def passthrough(request, call_next):
            return await call_next(request)

        @app.get("/listen")
        async def failing() -> None:
            _load_lexeme(9)

        app.add_middleware(BaseHTTPMiddleware, dispatch=passthrough)
        app.add_middleware(LensMiddleware)

        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://t"
        ) as client:
            await client.get("/listen")

        recorded = await EntryModel.where("type", EntryType.EXCEPTION).first()
        await EntryModel.where("id", recorded.id).update({"family_hash": None})

        assert await exception_groups.backfill() == 1
        assert (await EntryModel.find(recorded.id)).family_hash == recorded.family_hash

    async def test_the_backfill_command_is_a_dry_run_by_default(self) -> None:
        live = exception_report.entry(_caught(_load_lexeme, 1))
        legacy_uuid = await _seed(
            None, timedelta(minutes=1), **{key: live.content[key] for key in ("class", "traceback")}
        )

        with patch.object(BackfillExceptionGroupsCommand, "line") as line:
            await BackfillExceptionGroupsCommand().handle_async()

        assert [call.args[0] for call in line.call_args_list] == [
            "Would group <info>1</info> Lens exception.",
            DRY_RUN_NOTE,
            LEGACY_TRUNCATION_NOTE,
        ]
        assert (await EntryModel.where("uuid", legacy_uuid).first()).family_hash is None

    async def test_the_backfill_command_writes_with_apply(self) -> None:
        live = exception_report.entry(_caught(_load_lexeme, 1))
        legacy_uuid = await _seed(
            None, timedelta(minutes=1), **{key: live.content[key] for key in ("class", "traceback")}
        )

        with patch.object(BackfillExceptionGroupsCommand, "line") as line:
            await BackfillExceptionGroupsCommand().handle_async(apply=True)

        assert [call.args[0] for call in line.call_args_list][1:] == [LEGACY_TRUNCATION_NOTE]
        assert (await EntryModel.where("uuid", legacy_uuid).first()).family_hash is not None

    async def test_everything_regroups_rows_fingerprinted_the_old_way(self) -> None:
        live = exception_report.entry(_caught(_load_lexeme, 1))
        legacy = {key: live.content[key] for key in ("class", "module", "message", "traceback", "source")}
        stale_uuid = await _seed("old-message-based-hash", timedelta(minutes=1), **legacy)
        await _seed(live.family_hash, timedelta(minutes=2), **legacy)

        assert await exception_groups.backfill(everything=True, apply=False) == 1
        assert (await EntryModel.where("uuid", stale_uuid).first()).family_hash == "old-message-based-hash"

        with patch.object(BackfillExceptionGroupsCommand, "line") as line:
            await BackfillExceptionGroupsCommand().handle_async(everything=True, apply=True)

        assert [call.args[0] for call in line.call_args_list][1:] == [REGROUP_NOTE]
        assert await EntryModel.where("family_hash", live.family_hash).count() == 2


class TestGroups(ExceptionTestCase):
    async def test_groups_are_counted_newest_first(self) -> None:
        await _seed("a", timedelta(hours=3))
        await _seed("a", timedelta(hours=2))
        latest = await _seed("a", timedelta(hours=1), message="Lexeme 9 not found")
        await _seed("b", timedelta(minutes=30), **{"class": "KeyError", "message": "k"})
        await _seed("old", timedelta(days=3))

        result = await exception_groups.groups(DashboardRange.DAY, 5, NOW)

        assert result["unresolved"] == 2
        assert result["total"] == 2
        assert [group["family_hash"] for group in result["groups"]] == ["b", "a"]
        assert result["groups"][1] == {
            "family_hash": "a",
            "uuid": latest,
            "class": "LookupError",
            "message": "Lexeme 9 not found",
            "location": "POST /api/lexemes/{lexeme}/audio",
            "count": 3,
            "handled": 0,
            "unhandled": 3,
            "users": 0,
            "last_seen": (NOW - timedelta(hours=1)).isoformat(),
            "resolved": False,
            "ignored": False,
            "sparkline": [0] * 21 + [1, 1, 1],
        }

    async def test_the_unresolved_count_ignores_the_limit_and_resolved_groups(self) -> None:
        for family_hash in ("a", "b", "c"):
            await _seed(family_hash, timedelta(hours=1))
        await exception_groups.resolve("c", None, NOW - timedelta(minutes=5))

        result = await exception_groups.groups(DashboardRange.DAY, 1, NOW)

        assert len(result["groups"]) == 1
        assert result["unresolved"] == 2

    async def test_legacy_entries_without_a_fingerprint_stay_separate(self) -> None:
        await _seed(None, timedelta(hours=1))
        await _seed(None, timedelta(hours=2))

        result = await exception_groups.groups(DashboardRange.DAY, 5, NOW)

        assert [group["count"] for group in result["groups"]] == [1, 1]

    async def test_no_exceptions_means_nothing_unresolved(self) -> None:
        assert await exception_groups.groups(DashboardRange.DAY, 5, NOW) == {
            "groups": [],
            "total": 0,
            "unresolved": 0,
            "ignored": 0,
        }


class TestResolve(ExceptionTestCase):
    async def test_resolving_marks_the_group_resolved(self) -> None:
        await _seed("a", timedelta(hours=1))

        await exception_groups.resolve("a", 3, NOW - timedelta(minutes=5))

        result = await exception_groups.groups(DashboardRange.DAY, 5, NOW)
        state = await Model.db_manager.connection(None).select_one(
            "select resolved_by_user_id from lens_exception_groups where family_hash = ?", ["a"]
        )
        assert result["groups"][0]["resolved"] is True
        assert result["unresolved"] == 0
        assert state["resolved_by_user_id"] == 3

    async def test_a_new_occurrence_after_resolving_reopens_the_group(self) -> None:
        await _seed("a", timedelta(hours=2))
        await exception_groups.resolve("a", None, NOW - timedelta(hours=1))
        await _seed("a", timedelta(minutes=10))

        result = await exception_groups.groups(DashboardRange.DAY, 5, NOW)

        assert result["groups"][0]["resolved"] is False
        assert result["unresolved"] == 1

    async def test_reopening_clears_the_resolution(self) -> None:
        await _seed("a", timedelta(hours=1))
        await exception_groups.resolve("a", None, NOW - timedelta(minutes=5))

        await exception_groups.reopen("a")

        assert (await exception_groups.groups(DashboardRange.DAY, 5, NOW))["groups"][0]["resolved"] is False


class TestDetail(ExceptionTestCase):
    async def _detail(self, entry_uuid: str, user: str | None = None) -> dict:
        entry = await EntryModel.where("uuid", entry_uuid).first()

        return await exception_groups.detail(entry, DashboardRange.DAY, user, NOW)

    async def test_group_facts_span_every_occurrence(self) -> None:
        ada = {"id": 1, "name": "Ada", "email": "ada@example.com", "tags": ["admin"]}
        await _seed("a", timedelta(days=10), source="POST /api/lexemes/{lexeme}/audio", hostname="web-0")
        await _seed("a", timedelta(hours=30), user=ada, python_version="3.12.4")
        await _seed("a", timedelta(hours=2), user={"id": 2, "name": "Bo", "email": "bo@example.com", "tags": []})
        latest = await _seed("a", timedelta(minutes=30), handled=True, user=ada)
        await _seed("other", timedelta(minutes=5))

        detail = await self._detail(latest)

        assert detail["family_hash"] == "a"
        assert detail["first_seen"] == (NOW - timedelta(days=10)).isoformat()
        assert detail["last_seen"] == (NOW - timedelta(minutes=30)).isoformat()
        assert detail["first_reported_in"] == "POST /api/lexemes/{lexeme}/audio"
        assert detail["python_versions"] == ["3.12.4", "3.13.1"]
        assert detail["startkit_versions"] == ["0.58.0"]
        assert detail["servers"] == ["web-0", "web-1"]
        assert detail["impacted_users"] == 2
        assert detail["occurrences_7d"] == 3
        assert detail["occurrences_24h"] == 2
        assert detail["user"] == ada
        assert detail["resolved_at"] is None
        assert [occurrence["uuid"] for occurrence in detail["occurrences"]][0] == latest
        assert len(detail["occurrences"]) == 2

    async def test_buckets_split_handled_from_unhandled(self) -> None:
        await _seed("a", timedelta(minutes=30), handled=True)
        await _seed("a", timedelta(minutes=20))
        entry_uuid = await _seed("a", timedelta(hours=12, minutes=30))

        buckets = (await self._detail(entry_uuid))["buckets"]

        assert len(buckets) == 24
        assert buckets[0]["start"] == (NOW - timedelta(hours=24)).isoformat()
        assert buckets[23] == {"start": (NOW - timedelta(hours=1)).isoformat(), "handled": 1, "unhandled": 1}
        assert buckets[11]["unhandled"] == 1

    async def test_the_user_filter_narrows_occurrences_but_not_facts(self) -> None:
        ada = {"id": 1, "name": "Ada", "email": "ada@example.com", "tags": []}
        await _seed("a", timedelta(hours=1), user=ada)
        latest = await _seed("a", timedelta(minutes=10), user={"id": 2, "name": "Bo", "email": "b@e.com", "tags": []})

        detail = await self._detail(latest, user="1")

        assert [occurrence["user"] for occurrence in detail["occurrences"]] == [ada]
        assert detail["occurrences_24h"] == 1
        assert sum(bucket["unhandled"] for bucket in detail["buckets"]) == 1
        assert detail["impacted_users"] == 2

    async def test_occurrences_link_to_their_request(self) -> None:
        request_uuid = str(uuid.uuid4())
        await EntryModel.insert(
            {
                "uuid": request_uuid,
                "batch_id": "batch-1",
                "type": EntryType.REQUEST,
                "content": json.dumps({"method": "POST", "status_code": 500}),
                "tags": json.dumps([]),
                "created_at": NOW,
                "updated_at": NOW,
            }
        )
        entry_uuid = await _seed("a", timedelta(minutes=10), batch_id="batch-1")

        occurrence = (await self._detail(entry_uuid))["occurrences"][0]

        assert occurrence["request_uuid"] == request_uuid

    async def test_a_resolved_group_reports_when_it_was_resolved(self) -> None:
        entry_uuid = await _seed("a", timedelta(hours=1))
        await exception_groups.resolve("a", None, NOW - timedelta(minutes=5))

        assert (await self._detail(entry_uuid))["resolved_at"] == (NOW - timedelta(minutes=5)).isoformat()

    async def test_legacy_entries_are_a_group_of_one(self) -> None:
        entry_uuid = await _seed(None, timedelta(hours=1), source=None, method="GET", path="/x")
        await _seed(None, timedelta(hours=2))

        detail = await self._detail(entry_uuid)

        assert detail["family_hash"] is None
        assert detail["occurrences_24h"] == 1
        assert detail["occurrences"][0]["source"] == "GET /x"


class TestEndpoints(ExceptionTestCase):
    async def test_groups_endpoint_returns_groups(self) -> None:
        await _seed("a", timedelta(minutes=1), anchor=datetime.now(UTC))

        response = await self.get("/lens/api/exceptions/groups?range=1h")

        response.assert_ok()
        assert response.json()["unresolved"] == 1

    async def test_unknown_ranges_are_rejected(self) -> None:
        (await self.get("/lens/api/exceptions/groups?range=2y")).assert_status(422)

    async def test_group_endpoint_returns_the_detail(self) -> None:
        entry_uuid = await _seed("a", timedelta(minutes=1), anchor=datetime.now(UTC))

        response = await self.get(f"/lens/api/exceptions/{entry_uuid}/group?range=24h&user=5")

        response.assert_ok()
        assert response.json()["family_hash"] == "a"
        assert response.json()["occurrences"] == []

    async def test_group_endpoint_404s_for_unknown_entries(self) -> None:
        (await self.get(f"/lens/api/exceptions/{uuid.uuid4()}/group")).assert_status(404)

    async def test_resolve_and_reopen_answer_no_content(self) -> None:
        await _seed("a", timedelta(minutes=1))

        (await self.post("/lens/api/exceptions/a/resolve", headers=WRITE)).assert_status(204)
        (await self.delete("/lens/api/exceptions/a/resolve", headers=WRITE)).assert_status(204)

    async def test_resolve_and_reopen_require_the_ajax_header(self) -> None:
        await _seed("a", timedelta(minutes=1))

        (await self.post("/lens/api/exceptions/a/resolve")).assert_status(403)
        (await self.delete("/lens/api/exceptions/a/resolve")).assert_status(403)

    async def test_resolving_an_unknown_group_404s(self) -> None:
        (await self.post("/lens/api/exceptions/missing/resolve", headers=WRITE)).assert_status(404)

    async def test_the_entry_payload_carries_the_family_hash(self) -> None:
        entry_uuid = await _seed("a", timedelta(minutes=1))

        response = await self.get(f"/lens/entries/{entry_uuid}")

        assert response.json()["family_hash"] == "a"

    async def test_the_exception_page_is_served(self) -> None:
        (await self.get(f"/lens/exceptions/{uuid.uuid4()}")).assert_ok()

    async def test_every_exception_endpoint_is_behind_the_lens_gate(self) -> None:
        Authorize.using(lambda request: False)
        entry_uuid = await _seed("a", timedelta(minutes=1))

        for response in (
            await self.get(f"/lens/exceptions/{entry_uuid}"),
            await self.get("/lens/api/exceptions/groups"),
            await self.get(f"/lens/api/exceptions/{entry_uuid}/group"),
            await self.post("/lens/api/exceptions/a/resolve", headers=WRITE),
            await self.delete("/lens/api/exceptions/a/resolve", headers=WRITE),
        ):
            response.assert_status(403)


class TestGroupFilters(ExceptionTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        await _seed(
            "handled",
            timedelta(hours=1),
            handled=True,
            source="GET /health",
            **{"class": "NotFound", "message": "No route"},
        )
        await _seed("unhandled", timedelta(hours=2), user={"id": 5, "name": "Ada"})
        await _seed("mixed", timedelta(hours=3), handled=True, **{"class": "Batch100%_Done", "message": "secret"})
        await _seed("mixed", timedelta(hours=4), **{"class": "Batch100%_Done", "message": "secret"})

    async def _hashes(self, **filters) -> list[str]:
        result = await exception_groups.groups(DashboardRange.DAY, 10, NOW, exception_groups.GroupFilter(**filters))

        return [group["family_hash"] for group in result["groups"]]

    async def test_the_handled_tab_keeps_groups_that_were_only_ever_handled(self) -> None:
        assert await self._hashes(status=exception_groups.GroupStatus.HANDLED) == ["handled"]

    async def test_the_unhandled_tab_keeps_groups_with_any_unhandled_occurrence(self) -> None:
        assert await self._hashes(status=exception_groups.GroupStatus.UNHANDLED) == ["unhandled", "mixed"]

    async def test_the_resolved_tab_keeps_resolved_groups(self) -> None:
        await exception_groups.resolve("mixed", None, NOW)

        assert await self._hashes(status=exception_groups.GroupStatus.RESOLVED) == ["mixed"]

    async def test_the_user_filter_keeps_groups_that_user_hit(self) -> None:
        assert await self._hashes(user="5") == ["unhandled"]

    async def test_search_matches_the_class_and_location(self) -> None:
        assert await self._hashes(search="notfound") == ["handled"]
        assert await self._hashes(search="lexemes/{lexeme}") == ["unhandled", "mixed"]

    async def test_search_does_not_match_the_raw_message(self) -> None:
        assert await self._hashes(search="secret") == []

    async def test_search_treats_like_wildcards_literally(self) -> None:
        assert await self._hashes(search="%_") == ["mixed"]
        assert await self._hashes(search="0_d") == []

    async def test_groups_carry_handled_and_unhandled_counts(self) -> None:
        mixed = (await exception_groups.groups(DashboardRange.DAY, 10, NOW))["groups"][2]

        assert (mixed["count"], mixed["handled"], mixed["unhandled"]) == (2, 1, 1)

    async def test_users_count_distinct_users(self) -> None:
        await _seed("unhandled", timedelta(minutes=30), user={"id": 5, "name": "Ada"})
        await _seed("unhandled", timedelta(minutes=20), user={"id": 6, "name": "Bo"})

        unhandled = (await exception_groups.groups(DashboardRange.DAY, 10, NOW))["groups"][0]

        assert unhandled["users"] == 2

    async def test_the_row_shows_the_newest_occurrence_like_the_overview(self) -> None:
        await _seed("late", timedelta(minutes=5), message="newest")
        await _seed("late", timedelta(minutes=50), message="inserted last but older")

        row = (await exception_groups.groups(DashboardRange.DAY, 10, NOW))["groups"][0]
        overview = await exception_groups.overview(
            await EntryModel.where("uuid", row["uuid"]).first(), DashboardRange.DAY, None, NOW
        )

        assert row["message"] == "newest"
        assert overview["uuid"] == row["uuid"]

    async def test_the_sparkline_counts_occurrences_per_bucket(self) -> None:
        mixed = (await exception_groups.groups(DashboardRange.DAY, 10, NOW))["groups"][2]

        assert mixed["sparkline"] == [0] * 20 + [1, 1, 0, 0]


class TestIgnore(ExceptionTestCase):
    async def test_ignored_groups_leave_the_default_view_and_the_unresolved_count(self) -> None:
        await _seed("a", timedelta(hours=1))
        await _seed("b", timedelta(hours=2))

        await exception_groups.ignore("a", 3, NOW)

        result = await exception_groups.groups(DashboardRange.DAY, 5, NOW)
        assert [group["family_hash"] for group in result["groups"]] == ["b"]
        assert (result["total"], result["unresolved"], result["ignored"]) == (1, 1, 1)

    async def test_ignored_groups_are_listed_under_the_ignored_tab(self) -> None:
        await _seed("a", timedelta(hours=1))
        await exception_groups.ignore("a", None, NOW)

        filters = exception_groups.GroupFilter(status=exception_groups.GroupStatus.IGNORED)
        result = await exception_groups.groups(DashboardRange.DAY, 5, NOW, filters)

        assert [(group["family_hash"], group["ignored"]) for group in result["groups"]] == [("a", True)]

    async def test_a_new_occurrence_keeps_an_ignored_group_ignored(self) -> None:
        await _seed("a", timedelta(hours=2))
        await exception_groups.ignore("a", None, NOW - timedelta(hours=1))
        await _seed("a", timedelta(minutes=5))

        assert (await exception_groups.groups(DashboardRange.DAY, 5, NOW))["ignored"] == 1

    async def test_unignoring_brings_the_group_back(self) -> None:
        await _seed("a", timedelta(hours=1))
        await exception_groups.ignore("a", None, NOW)

        await exception_groups.unignore("a", NOW)

        result = await exception_groups.groups(DashboardRange.DAY, 5, NOW)
        assert [group["family_hash"] for group in result["groups"]] == ["a"]
        assert result["ignored"] == 0

    async def test_ignoring_keeps_the_resolution(self) -> None:
        await _seed("a", timedelta(hours=1))
        await exception_groups.resolve("a", None, NOW)
        await exception_groups.ignore("a", None, NOW)
        await exception_groups.unignore("a", NOW)

        assert (await exception_groups.groups(DashboardRange.DAY, 5, NOW))["groups"][0]["resolved"] is True


class TestSummary(ExceptionTestCase):
    async def test_totals_split_handled_from_unhandled_and_count_users(self) -> None:
        await _seed("a", timedelta(minutes=50), handled=True, user={"id": 5, "name": "Ada"})
        await _seed("a", timedelta(minutes=50), user={"id": 6, "name": "Bo"})
        await _seed("b", timedelta(minutes=110), user={"id": 5, "name": "Ada"})
        await _seed("c", timedelta(days=2))

        summary = await exception_groups.summary(DashboardRange.DAY, None, NOW)

        assert summary["totals"] == {"count": 3, "handled": 1, "unhandled": 2, "users": 2}
        assert len(summary["buckets"]) == 24
        assert (summary["buckets"][23]["handled"], summary["buckets"][23]["unhandled"]) == (1, 1)
        assert (summary["buckets"][22]["handled"], summary["buckets"][22]["unhandled"]) == (0, 1)
        assert summary["users"] == [{"id": "5", "name": "Ada"}, {"id": "6", "name": "Bo"}]

    async def test_ignored_groups_are_left_out_of_the_totals(self) -> None:
        await _seed("a", timedelta(hours=1))
        await _seed("b", timedelta(hours=1))
        await exception_groups.ignore("b", None, NOW)

        summary = await exception_groups.summary(DashboardRange.DAY, None, NOW)

        assert summary["totals"]["count"] == 1

    async def test_the_user_filter_narrows_the_totals_but_not_the_user_options(self) -> None:
        await _seed("a", timedelta(hours=1), user={"id": 5, "name": "Ada"})
        await _seed("a", timedelta(hours=1), user={"id": 6, "name": "Bo"})

        summary = await exception_groups.summary(DashboardRange.DAY, "6", NOW)

        assert summary["totals"]["count"] == 1
        assert len(summary["users"]) == 2


class TestOverview(ExceptionTestCase):
    FRAMES = [
        {"name": "run", "file": "starlette/routing.py", "line": 10, "is_vendor": True},
        {"name": "store", "file": "app/services/audio.py", "line": 20, "is_vendor": False, "context": ["secret"]},
        {"name": "save", "file": "boto3/s3.py", "line": 30, "is_vendor": True, "locals": {"token": "abc"}},
        {"name": "load", "file": "app/lexemes.py", "line": 40, "is_vendor": False, "code": "token = 'abc'"},
    ]

    async def _overview(self, entry_uuid: str) -> dict:
        entry = await EntryModel.where("uuid", entry_uuid).first()

        return await exception_groups.overview(entry, DashboardRange.DAY, None, NOW)

    async def test_frames_list_app_frames_first_innermost_first_without_code(self) -> None:
        entry_uuid = await _seed("a", timedelta(hours=1), frames=self.FRAMES)

        frames = (await self._overview(entry_uuid))["frames"]

        assert frames == [
            {"function": "load", "file": "app/lexemes.py", "line": 40, "is_vendor": False},
            {"function": "store", "file": "app/services/audio.py", "line": 20, "is_vendor": False},
            {"function": "save", "file": "boto3/s3.py", "line": 30, "is_vendor": True},
            {"function": "run", "file": "starlette/routing.py", "line": 10, "is_vendor": True},
        ]

    async def test_the_message_is_redacted(self) -> None:
        entry_uuid = await _seed(
            "a", timedelta(hours=1), message="Card 4111111111111111 of lexeme 42 failed with password=hunter2"
        )

        message = (await self._overview(entry_uuid))["message"]

        assert "4111111111111111" not in message
        assert "hunter2" not in message
        assert "[digits]" in message
        assert "lexeme 42" in message

    async def test_asyncpg_invalid_argument_literals_are_masked(self) -> None:
        message = "invalid input for query argument $1: 'alice@example.com hunter2' (expected int, got str)"
        entry_uuid = await _seed("a", timedelta(hours=1), message=message)

        assert (await self._overview(entry_uuid))["message"] == "invalid input for query argument $1: [redacted]"

    async def test_postgres_invalid_syntax_literals_are_masked(self) -> None:
        message = 'invalid input syntax for type uuid: "hunter2-secret"'
        entry_uuid = await _seed("a", timedelta(hours=1), message=message)

        assert (await self._overview(entry_uuid))["message"] == "invalid input syntax for type uuid: [redacted]"

    async def test_sql_parameters_are_dropped_even_with_brackets_inside(self) -> None:
        message = "boom [SQL: select 1]\n[parameters: ('a][b hunter2', 'c'"
        entry_uuid = await _seed("a", timedelta(hours=1), message=message)

        redacted = (await self._overview(entry_uuid))["message"]

        assert redacted.endswith("[parameters: [redacted]]")
        assert "hunter2" not in redacted

    async def test_short_password_style_assignments_are_masked(self) -> None:
        message = "login failed pwd=abc passwd=def auth=ghi credentials=jkl input_value=mno"
        entry_uuid = await _seed("a", timedelta(hours=1), message=message)

        redacted = (await self._overview(entry_uuid))["message"]

        assert not any(value in redacted for value in ("abc", "def", "ghi", "jkl", "mno"))

    async def test_postgres_invalid_enum_values_are_masked(self) -> None:
        message = 'invalid input value for enum "public"."learner_role": "hunter2"'
        entry_uuid = await _seed("a", timedelta(hours=1), message=message)

        redacted = (await self._overview(entry_uuid))["message"]

        assert redacted == 'invalid input value for enum "public"."learner_role": [redacted]'

    async def test_long_schema_qualified_enum_values_are_masked(self) -> None:
        name = f'"{"s" * 63}"."{"e" * 63}"'
        entry_uuid = await _seed("a", timedelta(hours=1), message=f'invalid input value for enum {name}: "hunter2"')

        redacted = (await self._overview(entry_uuid))["message"]

        assert redacted == f"invalid input value for enum {name}: [redacted]"

    async def test_percent_encoded_emails_in_the_message_are_masked(self) -> None:
        entry_uuid = await _seed("a", timedelta(hours=1), message="No route for /users/ada%40example.com")

        assert (await self._overview(entry_uuid))["message"] == "No route for /users/[email]"

    async def test_emails_with_unusual_local_parts_are_masked_whole(self) -> None:
        entry_uuid = await _seed("a", timedelta(hours=1), message="no learner o'brien@example.com or ada!x@example.com")

        assert (await self._overview(entry_uuid))["message"] == "no learner [email] or [email]"

    async def test_emails_in_the_message_are_masked(self) -> None:
        entry_uuid = await _seed("a", timedelta(hours=1), message="no learner for bob.smith+fr@example.co.uk")

        assert (await self._overview(entry_uuid))["message"] == "no learner for [email]"

    async def test_sqlalchemy_parameters_are_dropped(self) -> None:
        message = (
            "duplicate key [SQL: INSERT INTO users (email, password) VALUES (%s, %s)]\n"
            "[parameters: ('alice@example.com', 'hunter2secret')]\n"
            "(Background on this error at: https://sqlalche.me/e/20/gkpj)"
        )
        entry_uuid = await _seed("a", timedelta(hours=1), message=message)

        redacted = (await self._overview(entry_uuid))["message"]

        assert "[parameters: [redacted]]" in redacted
        assert "hunter2secret" not in redacted
        assert "alice" not in redacted
        assert "(Background on this error at:" in redacted

    async def test_asyncpg_row_details_are_dropped(self) -> None:
        message = (
            'null value in column "cefr" violates not-null constraint\n'
            "DETAIL:  Failing row contains (1, fr, bonjour, word, null)."
        )
        entry_uuid = await _seed("a", timedelta(hours=1), message=message)

        redacted = (await self._overview(entry_uuid))["message"]

        assert redacted.endswith("DETAIL: [redacted]")
        assert "bonjour" not in redacted

    async def test_unique_violation_key_values_are_dropped(self) -> None:
        message = "duplicate key value violates unique constraint Key (email, slug)=(ada, x-1) already exists."
        entry_uuid = await _seed("a", timedelta(hours=1), message=message)

        redacted = (await self._overview(entry_uuid))["message"]

        assert "Key (email, slug)=([redacted]) already exists." in redacted
        assert "ada" not in redacted

    async def test_functional_index_key_values_are_dropped(self) -> None:
        message = "duplicate key value violates unique constraint Key (lower(name::text))=(ada (x)) already exists."
        entry_uuid = await _seed("a", timedelta(hours=1), message=message)

        redacted = (await self._overview(entry_uuid))["message"]

        assert "Key (lower(name::text))=([redacted]) already exists." in redacted
        assert "ada" not in redacted

    async def test_key_values_with_unbalanced_parentheses_are_dropped(self) -> None:
        message = "duplicate key value violates unique constraint Key (name)=(hunter2) pass) already exists."
        entry_uuid = await _seed("a", timedelta(hours=1), message=message)

        redacted = (await self._overview(entry_uuid))["message"]

        assert "Key (name)=([redacted])" in redacted
        assert "hunter2" not in redacted
        assert "pass" not in redacted

    async def test_assignments_to_key_token_or_secret_names_are_masked(self) -> None:
        message = "upstream refused key=AIzaSECRET sig=abc123 webhook_secret='s3' page=2 x-api-key: live_42"
        entry_uuid = await _seed("a", timedelta(hours=1), message=message)

        redacted = (await self._overview(entry_uuid))["message"]

        assert redacted == (
            "upstream refused key=[redacted] sig=[redacted] webhook_secret=[redacted] page=2 x-api-key: [redacted]"
        )

    async def test_the_overview_spans_the_group_and_follows_the_latest_occurrence(self) -> None:
        first = await _seed("a", timedelta(days=3))
        await _seed("a", timedelta(hours=2), handled=True, user={"id": 5, "name": "Ada"})
        latest = await _seed("a", timedelta(hours=1), message="newest")

        overview = await self._overview(first)

        assert overview["uuid"] == latest
        assert overview["message"] == "newest"
        assert overview["location"] == "POST /api/lexemes/{lexeme}/audio"
        assert overview["first_seen"] == (NOW - timedelta(days=3)).isoformat()
        assert overview["last_seen"] == (NOW - timedelta(hours=1)).isoformat()
        assert (overview["total"], overview["handled"], overview["unhandled"], overview["users"]) == (2, 1, 1, 1)
        assert overview["latest"]["kind"] is None

    async def test_the_latest_occurrence_names_its_failed_job(self) -> None:
        job_uuid = str(uuid.uuid4())
        await EntryModel.insert(
            {
                "uuid": job_uuid,
                "batch_id": "batch-job",
                "type": EntryType.JOB,
                "content": json.dumps({"status": "failed", "duration_ms": 19.45}),
                "tags": json.dumps([]),
                "created_at": NOW,
                "updated_at": NOW,
            }
        )
        entry_uuid = await _seed("a", timedelta(minutes=10), batch_id="batch-job")

        latest = (await self._overview(entry_uuid))["latest"]

        assert latest["kind"] == "job"
        assert latest["target_uuid"] == job_uuid
        assert (latest["status"], latest["duration_ms"]) == ("failed", 19.45)

    async def test_the_overview_reports_resolved_and_ignored_state(self) -> None:
        entry_uuid = await _seed("a", timedelta(hours=1))
        await exception_groups.resolve("a", None, NOW)
        await exception_groups.ignore("a", None, NOW)

        overview = await self._overview(entry_uuid)

        assert (overview["resolved"], overview["ignored"]) == (True, True)


class TestUnmatchedRoutes(ExceptionTestCase):
    async def _visit(self, *paths: str) -> None:
        app = FastAPI()

        @app.get("/lexemes/{lexeme}")
        async def missing_lexeme(lexeme: int) -> None:
            raise HTTPException(status_code=404)

        app.add_middleware(LensMiddleware)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
            for path in paths:
                await client.post(path, json={"password": "hunter2", "note": "scan"})

    async def test_unmatched_routes_are_recorded_as_one_handled_group(self) -> None:
        await self._visit("/wp-admin", "/.env", "/phpmyadmin/index.php")

        entries = await EntryModel.where("type", EntryType.EXCEPTION).get()
        content = entries[0].payload()

        assert len(entries) == 3
        assert len({entry.family_hash for entry in entries}) == 1
        assert content["class"] == "NotFound"
        assert content["handled"] is True
        assert content["traceback"] == ""
        assert exception_report.location(content) == "Unmatched routes"

    async def test_unmatched_routes_do_not_store_request_or_response_bodies(self) -> None:
        await self._visit("/.env")

        request = (await EntryModel.where("type", EntryType.REQUEST).first()).payload()

        assert request["payload"] is None
        assert request["response"] is None
        assert "scan" not in json.dumps(request)

    async def test_token_and_id_segments_of_unmatched_paths_are_masked_when_recorded(self) -> None:
        jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.sig"
        await self._visit(f"/reset/{jwt}/a1B2c3D4e5F6g7H8i9J0k/4111111111/help")

        entry = await EntryModel.where("type", EntryType.EXCEPTION).first()
        stored = json.dumps(entry.payload())

        assert entry.payload()["path"] == "/reset/[token]/[token]/[digits]/help"
        assert "eyJ" not in stored
        assert "4111111111" not in stored

    async def test_email_segments_of_unmatched_paths_are_masked_when_recorded(self) -> None:
        await self._visit("/users/ada%40example.com/profile/bob@example.org")

        content = (await EntryModel.where("type", EntryType.EXCEPTION).first()).payload()

        assert content["path"] == "/users/[email]/profile/[email]"
        assert "example" not in json.dumps(content)

    async def test_a_long_token_is_masked_before_the_path_is_cut(self) -> None:
        await self._visit("/x" * 95 + "/" + "a1B2c3D4e5" * 10)

        path = (await EntryModel.where("type", EntryType.EXCEPTION).first()).payload()["path"]

        assert "a1B2" not in path

    async def test_long_unmatched_paths_are_cut(self) -> None:
        await self._visit("/ab" * 2000)

        content = (await EntryModel.where("type", EntryType.EXCEPTION).first()).payload()

        assert len(content["path"]) == exception_report.MAX_NOT_FOUND_PATH_CHARS

    async def test_a_matched_route_answering_404_keeps_its_bodies_and_is_not_an_exception(self) -> None:
        app = FastAPI()

        @app.post("/lexemes/{lexeme}")
        async def missing_lexeme(lexeme: int) -> None:
            raise HTTPException(status_code=404)

        app.add_middleware(LensMiddleware)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
            assert (await client.post("/lexemes/9", json={"word": "bonjour"})).status_code == 404

        request = (await EntryModel.where("type", EntryType.REQUEST).first()).payload()

        assert await EntryModel.where("type", EntryType.EXCEPTION).count() == 0
        assert request["payload"] == {"word": "bonjour"}
        assert request["response"] == {"detail": "Not Found"}
        assert request["response_skipped"] is None

    async def test_the_switch_turns_unmatched_route_recording_off(self) -> None:
        config = _config()
        config.record_not_found = False
        Lens.configure(config, DatabaseEntriesRepository())

        await self._visit("/wp-admin")

        assert await EntryModel.where("type", EntryType.EXCEPTION).count() == 0
        assert await EntryModel.where("type", EntryType.REQUEST).count() == 1


class TestExceptionsPageEndpoints(ExceptionTestCase):
    async def test_groups_accept_status_search_and_user(self) -> None:
        await _seed("a", timedelta(minutes=1), anchor=datetime.now(UTC), user={"id": 5, "name": "Ada"})

        response = await self.get("/lens/api/exceptions/groups?range=1h&status=unhandled&search=Lexeme&user=5")

        response.assert_ok()
        assert [group["family_hash"] for group in response.json()["groups"]] == ["a"]

    async def test_unknown_statuses_are_rejected(self) -> None:
        (await self.get("/lens/api/exceptions/groups?status=muted")).assert_status(422)

    async def test_summary_endpoint_returns_totals(self) -> None:
        await _seed("a", timedelta(minutes=1), anchor=datetime.now(UTC))

        response = await self.get("/lens/api/exceptions/summary?range=1h")

        response.assert_ok()
        assert response.json()["totals"]["count"] == 1

    async def test_overview_endpoint_returns_the_overview(self) -> None:
        entry_uuid = await _seed("a", timedelta(minutes=1), anchor=datetime.now(UTC))

        response = await self.get(f"/lens/api/exceptions/{entry_uuid}/overview?range=24h")

        response.assert_ok()
        assert response.json()["family_hash"] == "a"

    async def test_overview_endpoint_404s_for_unknown_entries(self) -> None:
        (await self.get(f"/lens/api/exceptions/{uuid.uuid4()}/overview")).assert_status(404)

    async def test_ignore_and_unignore_answer_no_content(self) -> None:
        await _seed("a", timedelta(minutes=1), anchor=datetime.now(UTC))

        (await self.post("/lens/api/exceptions/a/ignore", headers=WRITE)).assert_status(204)
        assert (await exception_groups.groups(DashboardRange.DAY, 5))["ignored"] == 1
        (await self.delete("/lens/api/exceptions/a/ignore", headers=WRITE)).assert_status(204)
        assert (await exception_groups.groups(DashboardRange.DAY, 5))["ignored"] == 0

    async def test_ignore_and_unignore_require_the_ajax_header(self) -> None:
        await _seed("a", timedelta(minutes=1))

        (await self.post("/lens/api/exceptions/a/ignore")).assert_status(403)
        (await self.delete("/lens/api/exceptions/a/ignore")).assert_status(403)

    async def test_ignoring_an_unknown_group_404s(self) -> None:
        (await self.post("/lens/api/exceptions/missing/ignore", headers=WRITE)).assert_status(404)

    async def test_the_exceptions_page_is_served(self) -> None:
        (await self.get("/lens/exceptions")).assert_ok()

    async def test_the_new_endpoints_are_behind_the_lens_gate(self) -> None:
        Authorize.using(lambda request: False)
        entry_uuid = await _seed("a", timedelta(minutes=1))

        for response in (
            await self.get("/lens/exceptions"),
            await self.get("/lens/api/exceptions/summary"),
            await self.get(f"/lens/api/exceptions/{entry_uuid}/overview"),
            await self.post("/lens/api/exceptions/a/ignore", headers=WRITE),
            await self.delete("/lens/api/exceptions/a/ignore", headers=WRITE),
        ):
            response.assert_status(403)



