import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from taskiq import TaskiqMessage

from tests.app import app as application
from fastapi_startkit_lens import EntryType, IncomingEntry, Lens
from fastapi_startkit_lens.http.controllers import jobs_controller
from fastapi_startkit_lens.http.middleware import Authorize
from fastapi_startkit_lens.storage import EntryModel, job_detail
from fastapi_startkit_lens.watchers import job_arguments, retry_payload
from fastapi_startkit_lens.watchers.job_watcher import DISPATCH_LABEL, LensJobMiddleware
from fastapi_startkit_lens.watchers.outgoing_watcher import OutgoingWatcher
from tests.test_lens_jobs import AUDIO, JobsTestCase, FakeBroker, _config
from tests.test_lens_outgoing import restore_outgoing_watcher_after

NOW = datetime.now(UTC)
WRITE = {"X-Requested-With": "XMLHttpRequest"}


async def _entry(entry_type: str, content: dict, batch_id: str | None = None, ago: timedelta = timedelta(minutes=1)):
    stamp = NOW - ago
    await EntryModel.insert(
        {
            "uuid": str(uuid.uuid4()),
            "batch_id": batch_id,
            "type": entry_type,
            "content": json.dumps(content),
            "tags": json.dumps([]),
            "created_at": stamp,
            "updated_at": stamp,
        }
    )
    return await EntryModel.order_by("id", "desc").first()


async def _attempt(
    number: int,
    status: str,
    task_id: str = "task-1",
    batch_id: str | None = "unset",
    duration_ms: float = 100.0,
    ago: timedelta = timedelta(minutes=1),
    args: list | None = (7,),
    **content,
):
    sealed = retry_payload.seal(_config(), list(args), {}) if args is not None else None
    return await _entry(
        EntryType.JOB,
        {
            "name": AUDIO,
            "task_id": task_id,
            "status": status,
            "attempt": number,
            "max_attempts": 3,
            "duration_ms": duration_ms,
            "queue": "taskiq",
            "summary": "lexeme_id=[id]",
            "retry_payload": sealed,
            **content,
        },
        batch_id=f"{task_id}:{number}" if batch_id == "unset" else batch_id,
        ago=ago,
    )


class TestJobDetail(JobsTestCase):
    async def _detail(self, model) -> dict:
        response = await self.get(f"/lens/api/jobs/{model.uuid}")
        response.assert_ok()
        return response.json()

    async def test_each_attempt_carries_only_the_spans_recorded_during_it(self) -> None:
        first = await _attempt(1, "retrying", duration_ms=300.0, started_at="2026-09-28T12:00:00+00:00")
        last = await _attempt(2, "failed", duration_ms=900.0, error_offset_ms=880.0, exception_class="LookupError")
        await _entry(EntryType.QUERY, {"sql": "select  *\nfrom lexemes", "duration_ms": 4.5, "offset_ms": 2.0}, "task-1:1")
        await _entry(
            EntryType.OUTGOING,
            {"method": "POST", "url": "https://tts.test/v1", "status": 200, "duration_ms": 700.0, "offset_ms": 10.0},
            "task-1:2",
        )
        await _entry(EntryType.QUERY, {"sql": "select 1", "duration_ms": 1.0, "offset_ms": 1.0}, "task-1:2")
        await _entry(EntryType.EXCEPTION, {"class": "LookupError", "message": "nope", "frames": []}, "task-1:2")
        await _entry(EntryType.QUERY, {"sql": "select 2", "duration_ms": 1.0, "offset_ms": 1.0}, "other:1")

        detail = await self._detail(first)

        assert detail["uuid"] == str(last.uuid)
        assert [attempt["number"] for attempt in detail["attempts"]] == [1, 2]
        assert detail["attempts"][0]["started_at"] == "2026-09-28T12:00:00+00:00"
        assert [(span["kind"], span["label"]) for span in detail["attempts"][0]["spans"]] == [
            ("query", "select * from lexemes")
        ]
        second = detail["attempts"][1]["spans"]
        assert [span["kind"] for span in second] == ["query", "outgoing", "exception"]
        assert second[1]["label"] == "POST https://tts.test/v1"
        assert (second[1]["start_ms"], second[1]["duration_ms"]) == (10.0, 700.0)
        assert second[2]["start_ms"] == 880.0
        assert detail["attempts"][0]["status"] == "retrying"
        assert detail["total_ms"] == 1200.0
        assert detail["failed_attempts"] == 2
        assert (detail["attempt"], detail["max_attempts"]) == (2, 3)

    async def test_the_span_cap_applies_to_each_attempt_and_is_flagged(self) -> None:
        first = await _attempt(1, "retrying")
        await _attempt(2, "failed")

        with patch.object(job_detail, "MAX_SPANS", 2):
            for offset in range(3):
                await _entry(EntryType.QUERY, {"sql": f"select {offset}", "duration_ms": 1.0, "offset_ms": offset}, "task-1:1")
            await _entry(EntryType.QUERY, {"sql": "select late", "duration_ms": 1.0, "offset_ms": 1.0}, "task-1:2")

            detail = await self._detail(first)

        capped, later = detail["attempts"]
        assert len(capped["spans"]) == 2
        assert capped["spans_truncated"] is True
        assert [span["label"] for span in later["spans"]] == ["select late"]
        assert later["spans_truncated"] is False

    async def test_the_exception_message_is_redacted(self) -> None:
        job = await _attempt(1, "failed")
        await _entry(
            EntryType.EXCEPTION,
            {"class": "AuthError", "message": "login failed api_token=abc123secret", "frames": []},
            "task-1:1",
        )

        detail = await self._detail(job)

        assert "abc123secret" not in detail["exception"]["message"]

    async def test_attempts_sharing_a_batch_id_get_no_spans(self) -> None:
        first = await _attempt(1, "retrying", batch_id="task-1")
        await _attempt(2, "failed", batch_id="task-1")
        await _entry(EntryType.QUERY, {"sql": "select 1", "duration_ms": 1.0, "offset_ms": 1.0}, "task-1")

        detail = await self._detail(first)

        assert [attempt["spans"] for attempt in detail["attempts"]] == [[], []]

    async def test_the_banner_names_the_exception_and_where_it_was_raised(self) -> None:
        job = await _attempt(1, "failed")
        raised = await _entry(
            EntryType.EXCEPTION,
            {
                "class": "LookupError",
                "message": "nope",
                "frames": [
                    {"file": "site-packages/x.py", "line": 1, "name": "lib", "is_vendor": True},
                    {"file": "app/tasks.py", "line": 42, "name": "generate", "is_vendor": False},
                ],
            },
            "task-1:1",
        )

        detail = await self._detail(job)

        assert detail["exception"] == {
            "uuid": str(raised.uuid),
            "class": "LookupError",
            "message": "nope",
            "origin": "app/tasks.py:42 in generate",
        }

    async def test_a_processed_run_has_no_exception(self) -> None:
        detail = await self._detail(await _attempt(1, "processed"))

        assert detail["exception"] is None
        assert detail["failed_attempts"] == 0

    async def test_the_dispatching_request_and_worker_facts_are_reported_when_recorded(self) -> None:
        request = await _entry(
            EntryType.REQUEST, {"method": "POST", "path": "/api/lexemes/9/audio", "route": "/api/lexemes/{lexeme}/audio"}, "req-1"
        )
        job = await _attempt(1, "processed", dispatched_batch="req-1", hostname="worker-1", connection="Broker", timeout=30)

        detail = await self._detail(job)

        assert detail["dispatched_from"] == {
            "uuid": str(request.uuid),
            "method": "POST",
            "path": "/api/lexemes/9/audio",
            "route": "/api/lexemes/{lexeme}/audio",
        }
        assert (detail["hostname"], detail["connection"], detail["timeout"]) == ("worker-1", "Broker", 30)

    async def test_facts_that_were_not_recorded_are_null(self) -> None:
        detail = await self._detail(await _attempt(1, "processed"))

        assert detail["dispatched_from"] is None
        assert detail["hostname"] is None
        assert detail["timeout"] is None

    async def test_recent_runs_sum_their_attempts_and_mark_the_current_one(self) -> None:
        await _attempt(1, "processed", task_id="old", duration_ms=50.0, ago=timedelta(minutes=30))
        await _attempt(1, "retrying", task_id="mid", duration_ms=10.0, ago=timedelta(minutes=20))
        await _attempt(2, "processed", task_id="mid", duration_ms=15.0, ago=timedelta(minutes=19))
        job = await _attempt(1, "failed", task_id="new", duration_ms=5.0)

        detail = await self._detail(job)

        assert [(run["status"], run["duration_ms"], run["current"]) for run in detail["recent_runs"]] == [
            ("failed", 5.0, True),
            ("processed", 25.0, False),
            ("processed", 50.0, False),
        ]

    async def test_unknown_and_non_job_entries_are_not_found(self) -> None:
        request = await _entry(EntryType.REQUEST, {"method": "GET"})

        (await self.get(f"/lens/api/jobs/{uuid.uuid4()}")).assert_status(404)
        (await self.get(f"/lens/api/jobs/{request.uuid}")).assert_status(404)
        (await self.get("/lens/api/jobs/not-a-uuid")).assert_status(404)

    async def test_the_page_route_serves_the_app_shell(self) -> None:
        job = await _attempt(1, "processed")

        (await self.get(f"/lens/jobs/{job.uuid}")).assert_ok()


class TestJobDetailMasking(JobsTestCase):
    def test_the_stored_payload_is_masked_and_structured(self) -> None:
        described = job_arguments.describe(
            None,
            "x",
            ["jane@example.com", 5],
            {"lexeme_id": 7, "note": "a very long free text note here", "api_key": "sk-live", "nested": {"user_id": 3}},
            _config(),
        )

        assert described["payload"] == {
            "args": ["[email]", 5],
            "kwargs": {
                "lexeme_id": "[id]",
                "note": "[text of 31]",
                "api_key": "[redacted]",
                "nested": {"user_id": "[id]"},
            },
        }

    def test_short_arguments_with_unusual_email_addresses_are_masked(self) -> None:
        emails = ["o'brien@example.com", "ada!x@example.com", "ada@example.com."]

        described = job_arguments.describe(None, "x", emails, {}, _config())

        assert described["payload"]["args"] == ["[email]"] * 3

    async def test_the_api_never_returns_the_retry_payload_or_raw_values(self) -> None:
        described = job_arguments.describe(None, AUDIO, ["jane@example.com"], {"lexeme_id": 7, "token": "abc"}, _config())
        sealed = retry_payload.seal(_config(), ["jane@example.com"], {"lexeme_id": 7})
        job = await _attempt(1, "failed", payload=described["payload"], retry_payload=sealed)

        response = await self.get(f"/lens/api/jobs/{job.uuid}")
        body = response.text

        for leaked in ("jane@example.com", sealed, "retry_payload", '"abc"'):
            assert leaked not in body
        assert response.json()["payload"]["kwargs"]["lexeme_id"] == "[id]"


class TestJobDetailGate(JobsTestCase):
    async def test_a_denied_gate_blocks_the_detail_and_the_retry(self) -> None:
        job = await _attempt(1, "failed")
        Authorize.using(lambda request: False)

        (await self.get(f"/lens/api/jobs/{job.uuid}")).assert_status(403)
        (await self.get(f"/lens/jobs/{job.uuid}")).assert_status(403)
        (await self.post(f"/lens/api/jobs/{job.uuid}/retry", headers=WRITE)).assert_status(403)

    async def test_the_write_header_is_required_for_a_retry(self) -> None:
        job = await _attempt(1, "failed")

        (await self.post(f"/lens/api/jobs/{job.uuid}/retry")).assert_status(403)


class TestRetryOne(JobsTestCase):
    async def _retry(self, job, broker: FakeBroker):
        with patch.object(jobs_controller, "_broker", return_value=broker):
            return await self.post(f"/lens/api/jobs/{job.uuid}/retry", headers=WRITE)

    async def test_a_failed_run_is_re_enqueued_once_with_its_original_arguments(self) -> None:
        job = await _attempt(1, "failed", args=[7])
        broker = FakeBroker({AUDIO})

        first = await self._retry(job, broker)
        again = await self._retry(job, broker)

        first.assert_ok()
        assert first.json() == {"retried": 1}
        again.assert_status(409)
        assert broker.kicked == [(AUDIO, (7,), {})]
        detail = (await self.get(f"/lens/api/jobs/{job.uuid}")).json()
        assert detail["retryable"] is False
        assert detail["retried_at"]

    async def test_only_failed_runs_with_a_payload_can_be_retried(self) -> None:
        processed = await _attempt(1, "processed", task_id="a")
        retrying = await _attempt(1, "retrying", task_id="b")
        opaque = await _attempt(1, "failed", task_id="c", args=None)
        broker = FakeBroker({AUDIO})

        for job in (processed, retrying, opaque):
            (await self._retry(job, broker)).assert_status(409)

        assert broker.kicked == []
        assert (await self.get(f"/lens/api/jobs/{opaque.uuid}")).json()["retryable"] is False

    async def test_a_failed_enqueue_leaves_the_run_retryable(self) -> None:
        job = await _attempt(1, "failed")

        (await self._retry(job, FakeBroker({AUDIO}, failing={AUDIO}))).assert_status(422)
        after = await self._retry(job, FakeBroker({AUDIO}))

        after.assert_ok()

    async def test_without_a_payload_key_the_run_is_not_retryable(self) -> None:
        job = await _attempt(1, "failed")
        Lens.config.payload_key = ""

        assert (await self.get(f"/lens/api/jobs/{job.uuid}")).json()["retryable"] is False
        (await self._retry(job, FakeBroker({AUDIO}))).assert_status(422)

    async def test_an_unknown_run_is_not_found(self) -> None:
        with patch.object(jobs_controller, "_broker", return_value=FakeBroker({AUDIO})):
            (await self.post(f"/lens/api/jobs/{uuid.uuid4()}/retry", headers=WRITE)).assert_status(404)


class TestAttemptRecording(JobsTestCase):
    def _middleware(self) -> LensJobMiddleware:
        middleware = LensJobMiddleware()
        middleware.set_broker(application.make("broker"))
        return middleware

    def _message(self, retries: int = 0, labels: dict | None = None) -> TaskiqMessage:
        return TaskiqMessage(
            task_id="task-9",
            task_name=AUDIO,
            labels={"retry_on_error": "True", "_retries": retries, **(labels or {})},
            args=[3],
            kwargs={},
        )

    async def test_each_attempt_records_its_own_batch_and_worker_facts(self) -> None:
        Lens.config.watchers = {"jobs": True, "exceptions": True}
        middleware = self._middleware()
        message = self._message(retries=1, labels={DISPATCH_LABEL: "req-7", "timeout": 30})
        middleware.pre_execute(message)
        assert Lens.batch_id() == "task-9:2"
        error = LookupError("nope")
        middleware.on_error(message, SimpleNamespace(is_err=True, error=error), error)
        await middleware.post_execute(message, SimpleNamespace(is_err=True, error=error))

        job = await EntryModel.where("type", EntryType.JOB).first()
        content = job.payload()

        assert job.batch_id == "task-9:2"
        assert content["dispatched_batch"] == "req-7"
        assert content["timeout"] == 30
        assert content["hostname"]
        assert content["connection"] == type(application.make("broker")).__name__
        assert content["started_at"]
        assert content["error_offset_ms"] >= 0
        assert content["payload"] == {"args": [3], "kwargs": {}}
        exception = await EntryModel.where("type", EntryType.EXCEPTION).first()
        assert exception.batch_id == "task-9:2"

    async def test_a_dispatched_job_remembers_the_batch_that_sent_it(self) -> None:
        middleware = self._middleware()
        Lens.set_batch_id("req-1")
        try:
            message = middleware.pre_send(self._message())
            kept = middleware.pre_send(self._message(labels={DISPATCH_LABEL: "req-0"}))
        finally:
            Lens.set_batch_id(None)

        assert message.labels[DISPATCH_LABEL] == "req-1"
        assert kept.labels[DISPATCH_LABEL] == "req-0"

    async def test_dispatching_outside_any_batch_adds_nothing(self) -> None:
        message = self._middleware().pre_send(self._message())

        assert DISPATCH_LABEL not in message.labels


class TestOutgoingWatcher(JobsTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        Lens.config.watchers = {"jobs": True, "outgoing": True}
        restore_outgoing_watcher_after(self)
        OutgoingWatcher().register(None)

    async def test_a_call_inside_a_batch_is_recorded_with_its_credentials_masked(self) -> None:
        tokens = Lens.open_batch("job-1:1")
        transport = httpx.MockTransport(lambda request: httpx.Response(201))
        async with httpx.AsyncClient(transport=transport) as client:
            await client.post("https://user:pw@tts.test/v1/speak?q=secret&key=abc")
        await Lens.close_batch(tokens)

        entry = await EntryModel.where("type", EntryType.OUTGOING).first()
        content = entry.payload()

        assert entry.batch_id == "job-1:1"
        assert content["url"] == "https://tts.test/v1/speak?q=secret&key=[redacted]"
        assert (content["method"], content["status"]) == ("POST", 201)
        assert content["duration_ms"] >= 0
        assert content["offset_ms"] >= 0

    async def test_a_call_outside_a_batch_is_not_recorded(self) -> None:
        transport = httpx.MockTransport(lambda request: httpx.Response(200))
        async with httpx.AsyncClient(transport=transport) as client:
            await client.get("https://tts.test/")

        assert await EntryModel.where("type", EntryType.OUTGOING).count() == 0

    async def test_a_failing_call_is_recorded_and_still_raises(self) -> None:
        def refuse(request):
            raise httpx.ConnectError("down")

        tokens = Lens.open_batch("job-1:1")
        async with httpx.AsyncClient(transport=httpx.MockTransport(refuse)) as client:
            try:
                await client.get("https://tts.test/")
            except httpx.ConnectError:
                pass
            else:
                raise AssertionError("the transport error must reach the caller")
        await Lens.close_batch(tokens)

        content = (await EntryModel.where("type", EntryType.OUTGOING).first()).payload()

        assert content["status"] is None

    async def test_a_recording_failure_never_reaches_the_caller(self) -> None:
        tokens = Lens.open_batch("job-1:1")
        transport = httpx.MockTransport(lambda request: httpx.Response(200))
        with patch.object(IncomingEntry, "make", side_effect=RuntimeError("boom")):
            async with httpx.AsyncClient(transport=transport) as client:
                response = await client.get("https://tts.test/")
        await Lens.close_batch(tokens)

        assert response.status_code == 200
