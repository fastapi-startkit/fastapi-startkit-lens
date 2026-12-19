import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from taskiq import TaskiqMessage

from taskiq import SmartRetryMiddleware
from taskiq.kicker import AsyncKicker


class RetryJobMiddleware(SmartRetryMiddleware):
    def __init__(self, attempts: int, delay_seconds: float, max_delay_seconds: float) -> None:
        super().__init__(
            default_retry_count=attempts,
            default_retry_label=False,
            default_delay=delay_seconds,
            max_delay_exponent=max_delay_seconds,
        )

    async def on_send(self, kicker: AsyncKicker, message, delay: float) -> None:
        await asyncio.sleep(delay)
        await kicker.kiq(*message.args, **message.kwargs)

from tests.app import app as application
from fastapi_startkit_lens import EntryType, IncomingEntry, Lens
from fastapi_startkit_lens.console.commands import BackfillJobAttemptsCommand
from fastapi_startkit_lens.storage import EntryModel, job_backfill, job_dashboard, job_runs
from fastapi_startkit_lens.storage.job_runs import JobRunsQuery, JobStatus
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange
from fastapi_startkit_lens.watchers.job_watcher import LensJobMiddleware
from tests.test_lens_jobs import AUDIO, JobsTestCase

BACKOFF_SECONDS = 0.3

SECRET = "abc123secret"


class FailingJob:
    def __init__(self, attempts: int = 3) -> None:
        broker = application.make("broker")
        self.lens = LensJobMiddleware()
        self.lens.set_broker(broker)
        self.retry = RetryJobMiddleware(attempts=attempts, delay_seconds=0, max_delay_seconds=0)
        self.retry.set_broker(broker)
        self.labels = {"retry_on_error": "True", "max_retries": attempts}

    async def attempt(self, error: BaseException) -> None:
        message = TaskiqMessage(task_id="task-9", task_name=AUDIO, labels=dict(self.labels), args=[7], kwargs={})
        self.lens.pre_execute(message)
        self.retry.pre_execute(message)
        Lens.collect(
            IncomingEntry.make(EntryType.QUERY, {"sql": "select 1", "duration_ms": 1.0, "offset_ms": 0.1})
        )
        result = SimpleNamespace(is_err=True, error=error)

        self.lens.on_error(message, result, error)
        await self.retry.on_error(message, result, error)
        await self.lens.post_execute(message, result)
        self.retry.post_execute(message, result)
        self.labels = dict(message.labels)


async def _sleeping_send(middleware, kicker, message, delay) -> None:
    await asyncio.sleep(BACKOFF_SECONDS)


async def _run_failing_job(attempts: int = 3) -> list[dict]:
    job = FailingJob(attempts)

    with patch.object(RetryJobMiddleware, "on_send", _sleeping_send):
        for _ in range(attempts):
            await job.attempt(FileNotFoundError(2, f"No such file or directory api_token={SECRET}"))

    return [
        row.payload() | {"batch_id": row.batch_id}
        for row in await EntryModel.where("type", EntryType.JOB).order_by("id").get()
    ]


async def _legacy(task_id: str, status: str, error: str | None = None, ago: timedelta = timedelta(minutes=5)) -> None:
    stamp = datetime.now(UTC) - ago
    await EntryModel.insert(
        {
            "uuid": str(uuid.uuid4()),
            "batch_id": task_id,
            "type": EntryType.JOB,
            "content": json.dumps(
                {"name": AUDIO, "task_id": task_id, "status": status, "duration_ms": 5.0, "error": error}
            ),
            "tags": json.dumps([]),
            "created_at": stamp,
            "updated_at": stamp,
        }
    )


class AttemptsTestCase(JobsTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        Lens.config.watchers = {"jobs": True, "exceptions": True, "queries": True}


class TestRetriedJobRecording(AttemptsTestCase):
    async def test_each_retry_is_numbered_in_order_and_only_the_last_one_fails(self) -> None:
        attempts = await _run_failing_job()

        assert [(a["attempt"], a["max_attempts"]) for a in attempts] == [(1, 3), (2, 3), (3, 3)]
        assert [a["batch_id"] for a in attempts] == ["task-9:1", "task-9:2", "task-9:3"]
        assert [a["status"] for a in attempts] == ["retrying", "retrying", "failed"]
        assert {a["exception_class"] for a in attempts} == {"FileNotFoundError"}

    async def test_every_attempt_links_its_own_exception_within_the_attempt(self) -> None:
        attempts = await _run_failing_job()

        for attempt in attempts:
            raised = await EntryModel.where("type", EntryType.EXCEPTION).where("batch_id", attempt["batch_id"]).get()
            assert len(raised) == 1
            offset = raised[0].payload()["offset_ms"]
            assert offset is not None and offset <= attempt["duration_ms"]

    async def test_the_retry_backoff_is_not_counted_in_the_attempt_duration(self) -> None:
        attempts = await _run_failing_job()

        assert all(a["duration_ms"] < BACKOFF_SECONDS * 1000 for a in attempts)
        assert all(a["error_offset_ms"] < BACKOFF_SECONDS * 1000 for a in attempts)

    async def test_the_real_broker_queue_is_recorded(self) -> None:
        attempts = await _run_failing_job()

        assert {a["queue"] for a in attempts} == {application.make("broker").queue_name}


class TestRetriedJobViews(AttemptsTestCase):
    async def test_the_detail_page_shows_each_attempt_with_its_redacted_exception(self) -> None:
        await _run_failing_job()
        last = await EntryModel.where("type", EntryType.JOB).order_by("id", "desc").first()

        response = await self.get(f"/lens/api/jobs/{last.uuid}")
        response.assert_ok()
        detail = response.json()

        assert [a["number"] for a in detail["attempts"]] == [1, 2, 3]
        assert [a["status"] for a in detail["attempts"]] == ["retrying", "retrying", "failed"]
        assert {a["exception_class"] for a in detail["attempts"]} == {"FileNotFoundError"}
        assert all("No such file" in a["error"] and SECRET not in a["error"] for a in detail["attempts"])
        assert all(sorted(span["kind"] for span in a["spans"]) == ["exception", "query"] for a in detail["attempts"])
        assert detail["exception"]["class"] == "FileNotFoundError"
        assert SECRET not in detail["exception"]["message"]
        assert (detail["attempt"], detail["max_attempts"], detail["failed_attempts"]) == (3, 3, 3)
        assert detail["queue"] == application.make("broker").queue_name

    async def test_a_job_failing_every_attempt_counts_as_one_failed_run(self) -> None:
        await _run_failing_job()

        summary = await job_dashboard.summarize(DashboardRange.HOUR)
        classes = await job_dashboard.classes(DashboardRange.HOUR)
        runs = await job_runs.page(JobRunsQuery(DashboardRange.HOUR))
        retries = await job_runs.page(JobRunsQuery(DashboardRange.HOUR, JobStatus.RETRYING))

        assert summary["totals"] == {"processed": 0, "failed": 1}
        assert (classes["classes"][0]["processed"], classes["classes"][0]["failed"]) == (0, 1)
        assert runs["total"] == 1
        assert retries["total"] == 2

    async def test_runs_carry_the_redacted_error_and_filter_by_queue(self) -> None:
        await _run_failing_job()
        queue = application.make("broker").queue_name

        listed = (await self.get(f"/lens/job/runs?range=1h&queue={queue}")).json()
        elsewhere = (await self.get("/lens/job/runs?range=1h&queue=elsewhere")).json()
        classes = (await self.get("/lens/api/jobs/classes?range=1h")).json()

        assert listed["total"] == 1
        assert listed["entries"][0]["exception_class"] == "FileNotFoundError"
        assert "No such file" in listed["entries"][0]["error"]
        assert SECRET not in listed["entries"][0]["error"]
        assert elsewhere["total"] == 0
        assert classes["classes"][0]["queues"] == [queue]

    async def test_legacy_attempts_sharing_a_task_are_numbered_by_order(self) -> None:
        await _legacy("old-1", "failed", job_backfill.NO_RESULT, ago=timedelta(minutes=3))
        await _legacy("old-1", "failed", job_backfill.NO_RESULT, ago=timedelta(minutes=2))
        await _legacy("old-1", "failed", "[Errno 2] No such file or directory", ago=timedelta(minutes=1))
        last = await EntryModel.where("type", EntryType.JOB).order_by("id", "desc").first()

        detail = (await self.get(f"/lens/api/jobs/{last.uuid}")).json()

        assert [a["number"] for a in detail["attempts"]] == [1, 2, 3]
        assert detail["attempts"][-1]["error"] == "[Errno 2] No such file or directory"


class TestJobAttemptBackfill(AttemptsTestCase):
    async def _seed(self) -> None:
        await _legacy("old-1", "failed", job_backfill.NO_RESULT, ago=timedelta(minutes=3))
        await _legacy("old-1", "failed", job_backfill.NO_RESULT, ago=timedelta(minutes=2))
        await _legacy("old-1", "failed", "[Errno 2] No such file or directory", ago=timedelta(minutes=1))
        await _legacy("old-2", "processed")
        await _run_failing_job(attempts=1)

    async def _contents(self) -> dict[str, list[dict]]:
        grouped: dict[str, list[dict]] = {}

        for row in await EntryModel.where("type", EntryType.JOB).order_by("id").get():
            grouped.setdefault(row.payload()["task_id"], []).append(row.payload())

        return grouped

    async def test_the_plan_counts_legacy_attempts_runs_and_retries_without_writing(self) -> None:
        await self._seed()
        before = await self._contents()

        pending = await job_backfill.plan()

        assert (pending.attempts, pending.runs, pending.retried) == (4, 2, 2)
        assert await self._contents() == before

    async def test_apply_numbers_attempts_and_reclassifies_retries_in_batches(self) -> None:
        await self._seed()
        untouched = (await self._contents())["task-9"]

        with patch.object(job_backfill, "CHUNK", 1):
            upgraded = await job_backfill.apply()

        contents = await self._contents()
        assert upgraded == 4
        assert [(c["attempt"], c["max_attempts"], c["status"]) for c in contents["old-1"]] == [
            (1, 3, "retrying"),
            (2, 3, "retrying"),
            (3, 3, "failed"),
        ]
        assert contents["old-1"][0]["error"] is None
        assert contents["old-1"][2]["error"] == "[Errno 2] No such file or directory"
        assert [(c["attempt"], c["status"]) for c in contents["old-2"]] == [(1, "processed")]
        assert contents["task-9"] == untouched

    async def test_apply_is_idempotent(self) -> None:
        await self._seed()
        await job_backfill.apply()
        after_first = await self._contents()

        assert await job_backfill.apply() == 0
        assert await self._contents() == after_first
        assert (await job_backfill.plan()).attempts == 0

    async def test_the_command_is_a_dry_run_unless_apply_is_given(self) -> None:
        await self._seed()
        command = BackfillJobAttemptsCommand()

        with (
            patch.object(BackfillJobAttemptsCommand, "option", return_value=False),
            patch.object(BackfillJobAttemptsCommand, "line") as line,
        ):
            await command.handle_async()

        assert (await job_backfill.plan()).attempts == 4
        assert "Dry run" in line.call_args_list[-1].args[0]

        with (
            patch.object(BackfillJobAttemptsCommand, "option", return_value=True),
            patch.object(BackfillJobAttemptsCommand, "line") as line,
        ):
            await command.handle_async()

        assert (await job_backfill.plan()).attempts == 0
        assert "Upgraded <info>4</info>" in line.call_args_list[-1].args[0]
