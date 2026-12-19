import uuid
from datetime import datetime
from decimal import Decimal
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from taskiq import TaskiqMessage, TaskiqResult

from fastapi_startkit.masoniteorm.models import Model
from tests.auth_helpers import User
from fastapi_startkit_lens import EntryType, IncomingEntry, Lens, redaction
from fastapi_startkit_lens.config import DEFAULT_REDACT_KEYS, REDACTED, LensConfig
from fastapi_startkit_lens.http.middleware import Authorize
from fastapi_startkit_lens.storage import DatabaseEntriesRepository, EntryModel
from fastapi_startkit_lens.watchers import JobWatcher, QueryWatcher, LensJobMiddleware
from fastapi_startkit_lens.watchers.query_watcher import MAX_BINDING_CHARS, MAX_BINDINGS
from fastapi_startkit_lens.watchers.request_watcher import LensMiddleware
from tests.test_case import DatabaseTestCase

WATCHING_EVERYTHING = {"requests": True, "exceptions": True, "queries": True, "jobs": True}


def _config(**overrides) -> LensConfig:
    config = LensConfig()
    config.enabled = overrides.pop("enabled", True)
    config.watchers = overrides.pop("watchers", dict(WATCHING_EVERYTHING))
    config.slow_query_ms = overrides.pop("slow_query_ms", 10_000.0)
    for key, value in overrides.items():
        setattr(config, key, value)
    return config


async def _select_seven() -> dict | None:
    return await Model.db_manager.connection(None).select_one("select cast(? as int) as n", [7])


async def _queries_then_respond(request):
    await _select_seven()
    await _select_seven()
    await EntryModel.count()
    return JSONResponse({"ok": True})


async def _many_queries(request):
    for _ in range(5):
        await _select_seven()
    return JSONResponse({"ok": True})


async def _mixed_bindings(request):
    await Model.db_manager.connection(None).select_one(
        "select cast(? as int) as i, cast(? as float) as f, cast(? as boolean) as b, cast(? as text) as n, "
        "cast(? as text) as s",
        [3, 1.5, True, None, "it's"],
    )
    return JSONResponse({"ok": True})


def _interpolate(sql: str, bindings: list) -> str:
    for value in bindings:
        sql = sql.replace("?", _literal(value), 1)
    return sql


def _literal(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + value.replace("'", "''") + "'"


async def _create_user(request):
    await User.create({"email": "secret@example.com", "hashed_password": "hash-value", "is_active": True})
    await User.where("email", "secret@example.com").update({"hashed_password": "new-hash-value"})
    return JSONResponse({"ok": True})


class LensQueriesTestCase(DatabaseTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self._config = Lens.config
        self._repository = Lens.repository
        self._gate = Authorize.gate()
        Authorize.forget()
        self.repository = DatabaseEntriesRepository()
        Lens.configure(_config(), self.repository)
        QueryWatcher().register(None)

    async def asyncTearDown(self):
        Authorize.using(self._gate)
        Lens.start_recording()
        Lens.configure(self._config, self._repository)
        await super().asyncTearDown()

    @staticmethod
    async def _request(path: str = "/probe", headers: dict | None = None, endpoint=_queries_then_respond) -> None:
        app = Starlette(routes=[Route("/probe", endpoint)])
        app.add_middleware(LensMiddleware)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get(path, headers=headers or {})

        assert response.status_code == 200

    @staticmethod
    async def _queries() -> list[EntryModel]:
        return list(await EntryModel.where("type", EntryType.QUERY).order_by("id", "asc").get())


class TestRequestQueries(LensQueriesTestCase):
    async def test_queries_run_during_a_request_are_recorded_with_their_details(self) -> None:
        await self._request()

        queries = await self._queries()

        assert len(queries) == 2
        content = queries[0].payload()
        assert "cast(" in content["sql"]
        assert content["bindings"] == [7]
        assert content["connection"] == "postgres"
        assert isinstance(content["duration_ms"], float)
        assert content["slow"] is False

    async def test_queries_are_linked_to_their_request_entry(self) -> None:
        await self._request(headers={"X-Request-Id": "req-42"})

        request_entry = await EntryModel.where("type", EntryType.REQUEST).first()

        assert request_entry.batch_id == "req-42"
        assert {query.batch_id for query in await self._queries()} == {"req-42"}

    async def test_a_request_without_an_id_still_gets_its_own_batch(self) -> None:
        await self._request()
        await self._request()

        request_batches = [entry.batch_id for entry in await EntryModel.where("type", EntryType.REQUEST).get()]
        query_batches = [query.batch_id for query in await self._queries()]

        assert len(set(request_batches)) == 2
        assert None not in request_batches
        assert sorted(query_batches) == sorted(request_batches * 2)

    async def test_queries_above_the_slow_threshold_are_flagged_and_tagged(self) -> None:
        Lens.configure(_config(slow_query_ms=0.0), self.repository)

        await self._request()

        query = (await self._queries())[0]
        assert query.payload()["slow"] is True
        assert "slow" in query.tag_list()

    async def test_the_detail_view_lists_the_queries_of_its_request(self) -> None:
        await self._request()
        request_entry = await EntryModel.where("type", EntryType.REQUEST).first()

        response = await self.get(f"/lens/entries/{request_entry.uuid}")

        response.assert_ok()
        batch = response.json()["batch"]
        assert [entry["type"] for entry in batch] == [EntryType.QUERY, EntryType.QUERY]
        assert "[postgres]" in batch[0]["summary"]


class TestBatchLimits(LensQueriesTestCase):
    async def test_queries_over_the_limit_are_dropped_and_counted_on_the_parent(self) -> None:
        Lens.configure(_config(query_limit=3), self.repository)

        await self._request(endpoint=_many_queries)

        request_entry = await EntryModel.where("type", EntryType.REQUEST).first()
        assert len(await self._queries()) == 3
        assert request_entry.payload()["queries_dropped"] == 2

    async def test_the_parent_has_no_drop_count_under_the_limit(self) -> None:
        await self._request()

        request_entry = await EntryModel.where("type", EntryType.REQUEST).first()
        assert "queries_dropped" not in request_entry.payload()

    async def test_the_parent_is_tagged_when_queries_are_dropped(self) -> None:
        Lens.configure(_config(query_limit=3), self.repository)

        await self._request(endpoint=_many_queries)

        request_entry = await EntryModel.where("type", EntryType.REQUEST).first()
        assert "queries-dropped" in request_entry.tag_list()

    async def test_the_parent_is_not_tagged_under_the_limit(self) -> None:
        await self._request()

        request_entry = await EntryModel.where("type", EntryType.REQUEST).first()
        assert "queries-dropped" not in request_entry.tag_list()

    async def test_no_further_query_work_happens_once_the_cap_is_reached(self) -> None:
        Lens.configure(_config(query_limit=3), self.repository)

        with patch(
            "fastapi_startkit_lens.watchers.query_watcher.redaction.bindings",
            wraps=redaction.bindings,
        ) as bindings_spy:
            await self._request(endpoint=_many_queries)

        assert bindings_spy.call_count == 3

    async def test_large_batches_are_stored_in_chunks(self) -> None:
        entries = [IncomingEntry.make(EntryType.QUERY, {"sql": f"select {index}"}) for index in range(1200)]

        await self.repository.store(entries)

        assert await EntryModel.count() == 1200


class _FakeBroker:
    def __init__(self):
        self.middlewares = []

    def add_middlewares(self, *middlewares):
        self.middlewares.extend(middlewares)


class _FakeApp:
    def __init__(self, broker=None):
        self.broker = broker

    def has(self, key):
        return key == "broker" and self.broker is not None

    def make(self, key):
        return self.broker


class TestJobWatcherRegistration(LensQueriesTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self._installed = JobWatcher._installed
        JobWatcher._installed = False

    async def asyncTearDown(self):
        JobWatcher._installed = self._installed
        await super().asyncTearDown()

    def test_the_job_middleware_is_added_to_the_broker_once(self) -> None:
        broker = _FakeBroker()

        JobWatcher().register(_FakeApp(broker))
        JobWatcher().register(_FakeApp(broker))

        assert len(broker.middlewares) == 1
        assert isinstance(broker.middlewares[0], LensJobMiddleware)

    def test_nothing_is_registered_without_a_broker(self) -> None:
        JobWatcher().register(_FakeApp())

        assert JobWatcher._installed is False


class TestJobQueries(LensQueriesTestCase):
    @staticmethod
    def _message() -> TaskiqMessage:
        return TaskiqMessage(task_id="job-7", task_name="app.tasks.demo", labels={}, args=[], kwargs={})

    async def _run_job(self, result: TaskiqResult) -> None:
        middleware = LensJobMiddleware()
        message = middleware.pre_execute(self._message())
        await _select_seven()
        await middleware.post_execute(message, result)

    async def test_queries_run_during_a_job_are_linked_to_the_job_entry(self) -> None:
        await self._run_job(TaskiqResult(is_err=False, return_value=None, execution_time=0.1))

        job = await EntryModel.where("type", EntryType.JOB).first()
        queries = await self._queries()

        assert job.batch_id == "job-7:1"
        assert job.payload()["name"] == "app.tasks.demo"
        assert job.payload()["status"] == "processed"
        assert [query.batch_id for query in queries] == ["job-7:1"]

    async def test_a_failed_job_is_recorded_with_its_error(self) -> None:
        await self._run_job(
            TaskiqResult(is_err=True, return_value=None, execution_time=0.1, error=RuntimeError("boom"))
        )

        job = await EntryModel.where("type", EntryType.JOB).first()

        assert job.payload()["status"] == "failed"
        assert job.payload()["error"] == "boom"
        assert "status:failed" in job.tag_list()

    async def test_jobs_are_listed_on_their_own_endpoint(self) -> None:
        await self._run_job(TaskiqResult(is_err=False, return_value=None, execution_time=0.1))

        response = await self.get("/lens/job")

        response.assert_ok()
        assert [entry["type"] for entry in response.json()["entries"]] == [EntryType.JOB]


class TestQueryRecordingBoundaries(LensQueriesTestCase):
    async def test_nothing_is_recorded_when_lens_is_disabled(self) -> None:
        Lens.configure(_config(enabled=False), self.repository)

        await self._request()

        assert await EntryModel.count() == 0

    async def test_queries_are_not_recorded_when_the_query_watcher_is_off(self) -> None:
        Lens.configure(_config(watchers={**WATCHING_EVERYTHING, "queries": False}), self.repository)

        await self._request()

        assert await self._queries() == []
        assert await EntryModel.where("type", EntryType.REQUEST).count() == 1

    async def test_queries_outside_a_request_or_job_are_not_recorded(self) -> None:
        await _select_seven()

        assert await EntryModel.count() == 0

    async def test_lens_never_records_queries_about_its_own_storage(self) -> None:
        await self._request()
        await self._request()

        statements = [query.payload()["sql"] for query in await self._queries()]

        assert len(statements) == 4
        assert not any("lens_entries" in statement for statement in statements)


class TestBindingRedaction(LensQueriesTestCase):
    async def test_secret_columns_written_by_the_orm_are_redacted(self) -> None:
        await self._request(endpoint=_create_user)

        recorded = [query.payload() for query in await self._queries()]
        insert = next(content for content in recorded if content["sql"].upper().startswith("INSERT"))
        update = next(content for content in recorded if content["sql"].upper().startswith("UPDATE"))
        bindings = [value for content in recorded for value in content["bindings"]]

        assert "hash-value" not in bindings
        assert "new-hash-value" not in bindings
        assert REDACTED in insert["bindings"] and "secret@example.com" in insert["bindings"]
        assert update["bindings"] == [REDACTED, "secret@example.com"]

    def test_bindings_of_statements_without_secret_columns_are_kept(self) -> None:
        sql = 'SELECT * FROM "users" WHERE "users"."email" = $1 LIMIT 1'

        assert redaction.bindings(sql, ("a@b.c",), DEFAULT_REDACT_KEYS) == ("a@b.c",)

    def test_comparisons_against_secret_columns_are_redacted(self) -> None:
        sql = 'SELECT * FROM "tokens" WHERE "token" = $2 AND "user_id" = $1'

        assert redaction.bindings(sql, (7, "abc"), DEFAULT_REDACT_KEYS) == [7, REDACTED]

    def test_insert_values_are_matched_to_their_columns_across_rows(self) -> None:
        sql = 'INSERT INTO "users" ("email", "hashed_password") VALUES (?, ?), (?, ?)'

        redacted = redaction.bindings(sql, ["a@x", "h1", "b@x", "h2"], DEFAULT_REDACT_KEYS)

        assert redacted == ["a@x", REDACTED, "b@x", REDACTED]

    def test_named_bindings_are_matched_by_name(self) -> None:
        sql = "UPDATE users SET password = :p0 WHERE id = :p1"

        assert redaction.bindings(sql, {"p0": "pw", "p1": 3}, DEFAULT_REDACT_KEYS) == {"p0": REDACTED, "p1": 3}

    def test_unmapped_bindings_of_a_secret_statement_are_redacted(self) -> None:
        sql = "SELECT * FROM sessions WHERE lower(token) = $1 AND id = $2"

        assert redaction.bindings(sql, ("abc", 4), DEFAULT_REDACT_KEYS) == [REDACTED, 4]

    def test_insert_values_are_matched_by_position_not_placeholder_number(self) -> None:
        sql = 'INSERT INTO "users" ("hashed_password", "email") VALUES ($2, $1)'

        assert redaction.bindings(sql, ("a@x", "hash"), DEFAULT_REDACT_KEYS) == ["a@x", REDACTED]

    def test_insert_values_skip_expressions_when_matching_columns(self) -> None:
        sql = "INSERT INTO users (email, created_at, hashed_password) VALUES ($1, now(), $2)"

        assert redaction.bindings(sql, ("a@x", "hash"), DEFAULT_REDACT_KEYS) == ["a@x", REDACTED]

    def test_placeholders_inside_insert_expressions_are_redacted(self) -> None:
        sql = "INSERT INTO users (email, hashed_password) VALUES (lower($1), $2)"

        assert redaction.bindings(sql, ("a@x", "hash"), DEFAULT_REDACT_KEYS) == [REDACTED, REDACTED]

    def test_columns_with_secret_suffixes_are_redacted(self) -> None:
        sql = 'UPDATE "integrations" SET "stripe_api_key" = $1 WHERE "id" = $2'

        assert redaction.bindings(sql, ("sk_live", 3), DEFAULT_REDACT_KEYS) == [REDACTED, 3]

    def test_payload_keys_with_secret_suffixes_are_redacted(self) -> None:
        body = {"github_token": "t", "input_tokens": 12}

        assert redaction.payload(body, DEFAULT_REDACT_KEYS) == {"github_token": REDACTED, "input_tokens": 12}

    def test_token_count_columns_are_not_mistaken_for_secrets(self) -> None:
        sql = 'UPDATE "token_usages" SET "input_tokens" = $1 WHERE "id" = $2'

        assert redaction.bindings(sql, (120, 9), DEFAULT_REDACT_KEYS) == (120, 9)

    def test_allowlisted_key_columns_are_kept_in_bindings(self) -> None:
        sql = 'SELECT * FROM "cache_entries" WHERE "cache_key" = $1'

        assert redaction.bindings(sql, ("warm",), DEFAULT_REDACT_KEYS) == ("warm",)

        insert_sql = 'INSERT INTO "idempotency_records" ("idempotency_key", "sort_key") VALUES ($1, $2)'

        assert redaction.bindings(insert_sql, ("idem-1", "z9"), DEFAULT_REDACT_KEYS) == ("idem-1", "z9")

    def test_real_key_suffixed_columns_are_still_redacted_in_bindings(self) -> None:
        sql = 'UPDATE "integrations" SET "private_key" = $1, "access_key" = $2 WHERE "id" = $3'

        assert redaction.bindings(sql, ("pem", "a", 3), DEFAULT_REDACT_KEYS) == [REDACTED, REDACTED, 3]

    def test_password_hash_columns_are_redacted_in_bindings(self) -> None:
        sql = 'UPDATE "users" SET "password_hash" = $1 WHERE "id" = $2'

        assert redaction.bindings(sql, ("hash", 7), DEFAULT_REDACT_KEYS) == [REDACTED, 7]


class TestTypedBindings(LensQueriesTestCase):
    def test_json_native_values_keep_their_type(self) -> None:
        assert QueryWatcher.bindings((7, 1.5, True, False, None, "x")) == [7, 1.5, True, False, None, "x"]

    def test_other_values_are_stored_as_strings(self) -> None:
        moment = datetime(2026, 9, 27, 12, 30)
        identifier = uuid.UUID("11111111-1111-1111-1111-111111111111")

        bindings = QueryWatcher.bindings((moment, Decimal("2.50"), identifier, b"raw"))

        assert bindings == [str(moment), "2.50", str(identifier), str(b"raw")]

    def test_non_finite_floats_are_stored_as_strings(self) -> None:
        assert QueryWatcher.bindings((float("nan"), float("inf"))) == ["nan", "inf"]

    def test_only_strings_are_truncated(self) -> None:
        bindings = QueryWatcher.bindings(("x" * 500, 10**30))

        assert bindings == ["x" * MAX_BINDING_CHARS, 10**30]

    def test_the_number_of_bindings_is_capped(self) -> None:
        assert len(QueryWatcher.bindings(tuple(range(MAX_BINDINGS + 10)))) == MAX_BINDINGS

    def test_named_bindings_are_an_object_keyed_by_name(self) -> None:
        assert QueryWatcher.bindings({"id": 3, "email": "a@b.c", "deleted_at": None}) == {
            "id": 3,
            "email": "a@b.c",
            "deleted_at": None,
        }

    def test_a_single_scalar_becomes_a_one_item_list(self) -> None:
        assert QueryWatcher.bindings(5) == [5]
        assert QueryWatcher.bindings(None) == []

    def test_redacted_values_stay_the_redacted_string(self) -> None:
        sql = 'UPDATE "users" SET "hashed_password" = $1, "login_count" = $2 WHERE "id" = $3'

        bindings = QueryWatcher.bindings(redaction.bindings(sql, ("hash", 4, 9), DEFAULT_REDACT_KEYS))

        assert bindings == [REDACTED, 4, 9]

    def test_redacted_named_values_stay_the_redacted_string(self) -> None:
        sql = "UPDATE users SET password = :p0 WHERE id = :p1"

        bindings = QueryWatcher.bindings(redaction.bindings(sql, {"p0": "pw", "p1": 3}, DEFAULT_REDACT_KEYS))

        assert bindings == {"p0": REDACTED, "p1": 3}

    async def test_recorded_bindings_keep_their_types_through_storage(self) -> None:
        await self._request(endpoint=_mixed_bindings)

        content = (await self._queries())[0].payload()

        assert content["bindings"] == [3, 1.5, True, None, "it's"]
        assert _interpolate("select ?, ?, ?, ?, ?", content["bindings"]) == "select 3, 1.5, TRUE, NULL, 'it''s'"

    async def test_a_login_style_write_stores_no_password_or_hash(self) -> None:
        await self._request(endpoint=_create_user)

        recorded = [query.payload() for query in await self._queries()]
        values = [value for content in recorded for value in content["bindings"]]

        assert "hash-value" not in values
        assert "new-hash-value" not in values
        assert any(value is True for value in values)
