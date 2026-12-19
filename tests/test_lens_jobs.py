import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from fastapi_startkit.masoniteorm.connections.postgres_connection import PostgresConnection
from fastapi_startkit.masoniteorm.models import Model
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from taskiq import TaskiqMessage
from taskiq.exceptions import NoResultError

from tests import tasks
from tests.app import app as application
from fastapi_startkit_lens import EntryType, Lens
from fastapi_startkit_lens.config import LensConfig
from fastapi_startkit_lens.http.controllers import jobs_controller
from fastapi_startkit_lens.http.middleware import Authorize
from fastapi_startkit_lens.storage import DatabaseEntriesRepository, EntryModel, job_dashboard, job_runs
from fastapi_startkit_lens.storage.job_runs import RETRY_BATCH, JobRunsQuery, JobStatus
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange
from fastapi_startkit_lens.watchers import job_arguments, retry_payload
from fastapi_startkit_lens.watchers.job_watcher import LensJobMiddleware
from tests.test_case import DatabaseTestCase

NOW = datetime.now(UTC)
AUDIO = f"{tasks.generate_lexeme_audio.task_name}"
STREAK = "app.tasks:update_streak"


def _config() -> LensConfig:
    config = LensConfig()
    config.enabled = True
    config.watchers = {"jobs": True}
    config.payload_key = "test-payload-key"
    return config


async def _run(
    name: str = AUDIO,
    status: str = "processed",
    duration_ms: float = 10.0,
    ago: timedelta = timedelta(minutes=5),
    args: list | None = (1,),
    kwargs: dict | None = None,
    **content,
) -> int:
    sealed = retry_payload.seal(_config(), list(args), kwargs or {}) if args is not None else None
    created_at = NOW - ago
    await EntryModel.insert(
        {
            "uuid": str(uuid.uuid4()),
            "type": EntryType.JOB,
            "content": json.dumps(
                {
                    "name": name,
                    "status": status,
                    "duration_ms": duration_ms,
                    "attempt": 1,
                    "max_attempts": 3,
                    "queue": "taskiq",
                    "summary": "lexeme_id=1",
                    "retry_payload": sealed,
                    **content,
                }
            ),
            "tags": json.dumps([]),
            "created_at": created_at,
            "updated_at": created_at,
        }
    )
    return (await EntryModel.order_by("id", "desc").first()).id


def _other_key_config() -> LensConfig:
    config = _config()
    config.payload_key = "another-key"
    return config


class JobsTestCase(DatabaseTestCase):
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


class TestJobWatcherContent(JobsTestCase):
    def _middleware(self) -> LensJobMiddleware:
        middleware = LensJobMiddleware()
        middleware.set_broker(application.make("broker"))
        return middleware

    async def _record(self, message: TaskiqMessage, error: Exception | None = None, retried: bool = False) -> dict:
        middleware = self._middleware()
        middleware.pre_execute(message)
        result = SimpleNamespace(is_err=error is not None, error=error)

        if error is not None:
            middleware.on_error(message, result, error)

        if retried:
            result.error = NoResultError()

        await middleware.post_execute(message, result)

        return (await EntryModel.where("type", EntryType.JOB).order_by("id", "desc").first()).payload()

    def _message(self, retries: int = 0, args=(12,), kwargs=None) -> TaskiqMessage:
        return TaskiqMessage(
            task_id="task-1",
            task_name=AUDIO,
            labels={"retry_on_error": "True", "_retries": retries},
            args=list(args),
            kwargs=kwargs or {},
        )

    async def test_a_processed_job_records_its_attempt_queue_and_arguments(self) -> None:
        content = await self._record(self._message())

        assert content["status"] == "processed"
        assert content["attempt"] == 1
        assert content["max_attempts"] == 3
        assert content["queue"] == application.make("broker").queue_name
        assert content["summary"] == "lexeme_id=[id]"
        assert retry_payload.unseal(Lens.config, content["retry_payload"]) == ([12], {})
        assert "args" not in content
        assert "kwargs" not in content
        assert content["exception_class"] is None

    async def test_a_retried_attempt_is_retrying_with_the_raised_exception_class(self) -> None:
        content = await self._record(self._message(), LookupError("nope"), retried=True)

        assert content["status"] == "retrying"
        assert content["exception_class"] == "LookupError"

    async def test_the_last_attempt_is_failed(self) -> None:
        content = await self._record(self._message(retries=2), LookupError("nope"))

        assert content["status"] == "failed"
        assert (content["attempt"], content["max_attempts"]) == (3, 3)
        assert content["exception_class"] == "LookupError"

    async def test_secret_keys_and_sensitive_looking_values_are_masked_in_the_summary(self) -> None:
        message = self._message(
            args=("jane@example.com", "x" * 30, "a free text note that is long"),
            kwargs={"api_key": "sk-live", "count": 3},
        )
        content = await self._record(message)

        for leaked in ("sk-live", "jane@example.com", "a free text note", "x" * 30):
            assert leaked not in content["summary"]
            assert leaked not in json.dumps(content)
        assert "count=3" in content["summary"]

    async def test_short_digit_runs_are_masked_in_the_summary(self) -> None:
        message = self._message(args=("+1 415-555-0132", "123-45-6789", "fr"), kwargs={"count": 3})
        content = await self._record(message)

        for leaked in ("415", "555-0132", "6789"):
            assert leaked not in content["summary"]
        assert content["summary"].count("[digits]") == 2
        assert "count=3" in content["summary"]

    async def test_the_retry_payload_is_opaque_and_keeps_the_original_arguments(self) -> None:
        message = self._message(args=("jane@example.com",), kwargs={"note": "hunter2"})
        content = await self._record(message)

        assert "hunter2" not in content["retry_payload"]
        assert retry_payload.unseal(Lens.config, content["retry_payload"]) == (
            ["jane@example.com"],
            {"note": "hunter2"},
        )
        assert retry_payload.unseal(_other_key_config(), content["retry_payload"]) is None

    async def test_a_job_with_a_redacted_keyword_is_never_sealed(self) -> None:
        for name in ("password", "excerpt", "stripe_token", "privateKey"):
            content = await self._record(self._message(args=(12,), kwargs={name: "hunter2"}))

            assert content["retry_payload"] is None, name

    async def test_allowlisted_key_suffixes_are_still_sealed(self) -> None:
        content = await self._record(self._message(args=(12,), kwargs={"cache_key": "warm"}))

        assert retry_payload.unseal(Lens.config, content["retry_payload"]) == ([12], {"cache_key": "warm"})

    async def test_without_a_payload_key_nothing_replayable_is_stored(self) -> None:
        Lens.config.payload_key = ""
        content = await self._record(self._message())

        assert content["retry_payload"] is None

    async def test_a_failure_while_describing_arguments_still_records_the_job(self) -> None:
        with patch.object(job_arguments, "describe", side_effect=RuntimeError("boom")):
            content = await self._record(self._message())

        assert content["status"] == "processed"
        assert content["summary"] is None
        assert content["retry_payload"] is None

    async def test_a_failure_while_recording_never_reaches_the_job(self) -> None:
        middleware = self._middleware()
        message = self._message()
        middleware.pre_execute(message)

        with patch.object(LensJobMiddleware, "_queue", side_effect=ValueError("bad label")):
            await middleware.post_execute(message, SimpleNamespace(is_err=False, error=None))

        assert await EntryModel.where("type", EntryType.JOB).count() == 0

    def test_long_arguments_are_shortened_in_the_summary(self) -> None:
        described = job_arguments.describe(None, "x", [1] * 200, {}, _config())

        assert len(described["summary"]) <= job_arguments.SUMMARY_LIMIT


class TestJobsDashboard(JobsTestCase):
    async def test_kpis_include_duration_and_bucket_series(self) -> None:
        await _run(duration_ms=10)
        await _run(status="failed", duration_ms=30)
        await _run(status="retrying", duration_ms=50)

        summary = await job_dashboard.summarize(DashboardRange.DAY, NOW)

        assert summary["totals"] == {"processed": 1, "failed": 1}
        assert summary["duration"]["min"] == 10
        assert summary["duration"]["max"] == 50
        assert summary["duration"]["avg"] == 30
        assert any(bucket["avg_ms"] for bucket in summary["buckets"])

    async def test_classes_are_aggregated_per_job_name(self) -> None:
        await _run(AUDIO, duration_ms=10)
        await _run(AUDIO, "failed", duration_ms=30)
        await _run(STREAK, duration_ms=5)
        await _run(STREAK, duration_ms=7, ago=timedelta(hours=30))

        payload = await job_dashboard.classes(DashboardRange.DAY, NOW)

        by_name = {item["name"]: item for item in payload["classes"]}
        assert set(by_name) == {AUDIO, STREAK}
        assert by_name[AUDIO]["processed"] == 1
        assert by_name[AUDIO]["failed"] == 1
        assert by_name[AUDIO]["avg_ms"] == 20
        assert by_name[STREAK]["processed"] == 1
        assert by_name[STREAK]["last_run"]

    async def test_the_class_and_run_endpoints_return_real_data(self) -> None:
        await _run(ago=timedelta(minutes=1))

        classes = (await self.get("/lens/api/jobs/classes?range=1h")).json()

        assert classes["classes"][0]["name"] == AUDIO


class TestJobRuns(JobsTestCase):
    async def _list(self, query: str = "") -> dict:
        response = await self.get(f"/lens/job/runs{query}")
        response.assert_ok()
        return response.json()

    async def test_runs_list_newest_first_with_real_fields(self) -> None:
        await _run(ago=timedelta(minutes=3))
        await _run(
            STREAK,
            "failed",
            ago=timedelta(minutes=2),
            attempt=3,
            max_attempts=3,
            queue="mail",
            exception_class="ValueError",
            summary="user_id=1",
        )

        payload = await job_runs.page(JobRunsQuery(DashboardRange.HOUR), NOW)

        assert [entry.payload()["name"] for entry in payload["entries"]] == [STREAK, AUDIO]
        assert payload["total"] == 2
        assert payload["has_more"] is False

    async def test_status_and_search_filters_narrow_the_runs(self) -> None:
        await _run(AUDIO, "processed")
        await _run(AUDIO, "failed")
        await _run(STREAK, "retrying", summary="user_id=42")

        failed = await job_runs.page(JobRunsQuery(DashboardRange.HOUR, JobStatus.FAILED), NOW)
        searched = await job_runs.page(JobRunsQuery(DashboardRange.HOUR, JobStatus.RETRYING, search="user_id=42"), NOW)
        by_name = await job_runs.page(JobRunsQuery(DashboardRange.HOUR, JobStatus.RETRYING, search="update_streak"), NOW)
        wildcard = await job_runs.page(JobRunsQuery(DashboardRange.HOUR, search="%"), NOW)

        assert failed["total"] == 1
        assert searched["total"] == 1
        assert by_name["total"] == 1
        assert wildcard["total"] == 0

    async def test_the_range_excludes_older_runs(self) -> None:
        await _run(ago=timedelta(minutes=30))
        await _run(ago=timedelta(hours=2))

        payload = await job_runs.page(JobRunsQuery(DashboardRange.HOUR), NOW)

        assert payload["total"] == 1

    async def test_pages_follow_the_created_at_and_id_cursor_without_gaps_or_duplicates(self) -> None:
        same_moment = timedelta(minutes=10)
        ids = [await _run(ago=same_moment) for _ in range(3)]
        ids.append(await _run(ago=timedelta(minutes=20)))

        first = await job_runs.page(JobRunsQuery(DashboardRange.HOUR, limit=2), NOW)
        cursor = first["entries"][-1].id
        second = await job_runs.page(JobRunsQuery(DashboardRange.HOUR, limit=2, before_id=cursor), NOW)

        assert first["has_more"] is True
        assert second["has_more"] is False
        assert second["total"] is None
        seen = [entry.id for entry in [*first["entries"], *second["entries"]]]
        assert seen == [ids[2], ids[1], ids[0], ids[3]]

    async def test_unknown_filters_are_rejected(self) -> None:
        (await self.get("/lens/job/runs?status=bogus")).assert_status(422)
        (await self.get("/lens/job/runs?range=2d")).assert_status(422)


class FakeBroker:
    def __init__(self, known: set[str], failing: set[str] | None = None) -> None:
        self.known = known
        self.failing = failing or set()
        self.kicked: list[tuple[str, tuple, dict]] = []

    def find_task(self, name: str):
        if name not in self.known:
            return None

        async def kiq(*args, **kwargs):
            if name in self.failing:
                raise ConnectionError("redis down")
            self.kicked.append((name, args, kwargs))

        return SimpleNamespace(kiq=kiq)


class TestRetryFailed(JobsTestCase):
    async def _retry(self, broker: FakeBroker, body: dict | None = None):
        with patch.object(jobs_controller, "_broker", return_value=broker):
            return await self.post(
                "/lens/api/jobs/retry",
                json=body or {"range": "24h"},
                headers={"X-Requested-With": "XMLHttpRequest"},
            )

    async def test_failed_runs_are_re_enqueued_with_their_original_arguments(self) -> None:
        await _run(AUDIO, "failed", ago=timedelta(minutes=1), args=[7], kwargs={"force": True})
        await _run(AUDIO, "processed", ago=timedelta(minutes=1))
        await _run(AUDIO, "retrying", ago=timedelta(minutes=1))
        broker = FakeBroker({AUDIO})

        response = await self._retry(broker)

        response.assert_ok()
        assert response.json() == {"retried": 1, "skipped": 0, "capped": False}
        assert broker.kicked == [(AUDIO, (7,), {"force": True})]

    async def test_a_run_is_never_re_enqueued_twice(self) -> None:
        await _run(AUDIO, "failed", ago=timedelta(minutes=1))
        broker = FakeBroker({AUDIO})

        await self._retry(broker)
        again = await self._retry(broker)

        assert again.json() == {"retried": 0, "skipped": 0, "capped": False}
        assert len(broker.kicked) == 1

    async def test_the_filter_limits_which_failed_runs_are_retried(self) -> None:
        await _run(AUDIO, "failed", ago=timedelta(minutes=1))
        await _run(STREAK, "failed", ago=timedelta(minutes=1), summary="user_id=9")
        await _run(AUDIO, "failed", ago=timedelta(hours=3))
        broker = FakeBroker({AUDIO, STREAK})

        response = await self._retry(broker, {"range": "1h", "search": "update_streak"})

        assert response.json()["retried"] == 1
        assert [call[0] for call in broker.kicked] == [STREAK]

    async def test_runs_that_cannot_be_replayed_are_skipped_and_reported(self) -> None:
        await _run(AUDIO, "failed", ago=timedelta(minutes=1), args=None, kwargs=None)
        await _run("app.tasks:removed", "failed", ago=timedelta(minutes=1))
        await _run(STREAK, "failed", ago=timedelta(minutes=1))
        broker = FakeBroker({AUDIO, STREAK}, failing={STREAK})

        response = await self._retry(broker)

        assert response.json() == {"retried": 0, "skipped": 3, "capped": False}
        assert broker.kicked == []

        broker.failing.clear()
        after_recovery = await self._retry(broker)

        assert after_recovery.json()["retried"] == 1

    async def test_the_write_header_is_required(self) -> None:
        response = await self.post("/lens/api/jobs/retry", json={"range": "24h"})

        response.assert_status(403)

    async def test_the_retryable_count_follows_the_filter(self) -> None:
        await _run(AUDIO, "failed", ago=timedelta(minutes=1))
        await _run(STREAK, "failed", ago=timedelta(minutes=1), summary="user_id=9")
        await _run(STREAK, "failed", ago=timedelta(minutes=1), args=None)
        await _run(AUDIO, "processed", ago=timedelta(minutes=1))

        everything = await self.get("/lens/api/jobs/retryable?range=24h")
        narrowed = await self.get("/lens/api/jobs/retryable?range=24h&search=update_streak")

        assert everything.json() == {"count": 2, "batch": RETRY_BATCH}
        assert narrowed.json()["count"] == 1

    async def test_a_rotated_payload_key_skips_unreadable_runs_without_crashing(self) -> None:
        await _run(AUDIO, "failed", ago=timedelta(minutes=1))
        Lens.config.payload_key = "rotated-key"

        result = await self._retry(FakeBroker({AUDIO}))

        assert (result.json()["retried"], result.json()["skipped"]) == (0, 1)
        assert await EntryModel.where_raw("content->>'retried_at' is not null").count() == 0

    async def test_the_derived_key_depends_on_the_configured_secret(self) -> None:
        sealed = retry_payload.seal(_config(), [1], {})

        assert retry_payload.unseal(_config(), sealed) == ([1], {})
        assert retry_payload.unseal(_other_key_config(), sealed) is None

    async def test_a_batch_that_hits_the_cap_is_reported(self) -> None:
        for _ in range(3):
            await _run(AUDIO, "failed", ago=timedelta(minutes=1))
        broker = FakeBroker({AUDIO})

        with patch.object(job_runs, "RETRY_BATCH", 2):
            capped = await self._retry(broker)
        rest = await self._retry(broker)

        assert (capped.json()["retried"], capped.json()["capped"]) == (2, True)
        assert (rest.json()["retried"], rest.json()["capped"]) == (1, False)

    async def test_a_crash_while_enqueueing_leaves_every_run_retryable(self) -> None:
        for _ in range(2):
            await _run(AUDIO, "failed", ago=timedelta(minutes=1))
        query = JobRunsQuery(window=DashboardRange.DAY, status=JobStatus.FAILED)
        enqueued: list[str] = []

        async def crashing(name: str, args: list, kwargs: dict) -> bool:
            if enqueued:
                raise RuntimeError("worker killed")
            enqueued.append(name)
            return True

        with self.assertRaises(RuntimeError):
            await job_runs.retry_failed(query, crashing)

        assert await EntryModel.where_raw("content->>'retried_at' is not null").count() == 0

        recovered = await job_runs.retry_failed(query, self._accepting)

        assert recovered["retried"] == 2

    async def test_concurrent_retries_never_claim_the_same_run(self) -> None:
        engine = Model.db_manager.connection(None).engine
        first_db = PostgresConnection(create_async_engine(engine.url), {})
        second_db = PostgresConnection(create_async_engine(engine.url), {})
        content = json.dumps(
            {
                "name": AUDIO,
                "status": "failed",
                "retry_payload": retry_payload.seal(_config(), [1], {}),
            }
        )
        async with first_db.engine.begin() as setup:
            for _ in range(3):
                await setup.execute(
                    text(
                        "insert into lens_entries (uuid, type, content, created_at, updated_at) "
                        "values (:uuid, 'job', :content, now(), now())"
                    ),
                    {"uuid": str(uuid.uuid4()), "content": content},
                )

        query = JobRunsQuery(window=DashboardRange.DAY, status=JobStatus.FAILED)
        holding = asyncio.Event()
        release = asyncio.Event()
        second_calls: list[str] = []

        async def slow(name: str, args: list, kwargs: dict) -> bool:
            holding.set()
            await release.wait()
            return True

        async def fast(name: str, args: list, kwargs: dict) -> bool:
            second_calls.append(name)
            return True

        try:
            first = asyncio.create_task(job_runs.retry_failed(query, slow, connection=first_db))
            await holding.wait()
            second = await job_runs.retry_failed(query, fast, connection=second_db)
            release.set()
            first_result = await first
            third = await job_runs.retry_failed(query, fast, connection=second_db)
        finally:
            async with first_db.engine.begin() as cleanup:
                await cleanup.execute(text("delete from lens_entries where content::text like :name"), {"name": f"%{AUDIO}%"})
            await first_db.engine.dispose()
            await second_db.engine.dispose()

        assert first_result["retried"] == 3
        assert second["retried"] == 0
        assert third["retried"] == 0
        assert second_calls == []

    @staticmethod
    async def _accepting(name: str, args: list, kwargs: dict) -> bool:
        return True
