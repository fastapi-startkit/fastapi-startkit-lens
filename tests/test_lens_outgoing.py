import json
import threading
import uuid
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi_startkit.masoniteorm.models import Model
from httpx import ASGITransport, AsyncClient
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from taskiq import TaskiqMessage

from tests.app import app as application
from fastapi_startkit_lens import EntryType, Lens, redaction
from fastapi_startkit_lens.config import REDACTED
from fastapi_startkit_lens.http.controllers import outgoing_controller
from fastapi_startkit_lens.storage import EntryModel, outgoing_dashboard
from fastapi_startkit_lens.storage.outgoing_dashboard import CallFilter
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange
from fastapi_startkit_lens.watchers import OutgoingWatcher
from fastapi_startkit_lens.watchers.job_watcher import LensJobMiddleware
from fastapi_startkit_lens.watchers.outgoing_watcher import Probe, http_client_modules, url_template
from fastapi_startkit_lens.watchers.request_watcher import LensMiddleware
from tests.test_lens_jobs import AUDIO
from tests.test_lens_queries import LensQueriesTestCase, _config

API_KEY = "AIzaSyD-provider-key-123"

WATCHING = {"requests": True, "exceptions": True, "queries": False, "jobs": True, "outgoing": True}


def _provider(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/audio":
        return httpx.Response(200, content=b"\xff\xfb" * 600, headers={"content-type": "audio/mpeg"})

    if request.url.path == "/broken":
        return httpx.Response(503, json={"error": "overloaded"})

    return httpx.Response(
        200,
        json={"ok": True, "access_token": "tok-123", "phone": "0612345678", "echo": request.url.params.get("q")},
        headers={"set-cookie": "sid=abc", "x-request-id": "r-1"},
    )


def _timing_out(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectTimeout("timed out connecting", request=request)


def restore_outgoing_watcher_after(case) -> None:
    for client in http_client_modules():
        case.enterContext(patch.object(client.AsyncClient, "send", client.AsyncClient.send))
        case.enterContext(patch.object(client.Client, "send", client.Client.send))
    case.enterContext(patch.object(OutgoingWatcher, "_installed", OutgoingWatcher._installed))


class OutgoingTestCase(LensQueriesTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        Lens.configure(_config(watchers=dict(WATCHING)), self.repository)
        restore_outgoing_watcher_after(self)
        OutgoingWatcher().register(None)

    async def _in_batch(self, work, batch_id: str = "batch-1", source: str = "request"):
        tokens = Lens.open_batch(batch_id, source)
        try:
            return await work()
        finally:
            await Lens.close_batch(tokens)

    @staticmethod
    async def _calls() -> list[dict]:
        rows = await EntryModel.where("type", EntryType.OUTGOING).order_by("id").get()
        return [row.payload() | {"uuid": str(row.uuid), "batch_id": row.batch_id} for row in rows]


class TestCapture(OutgoingTestCase):
    async def test_an_async_call_is_recorded_with_its_request_and_response(self) -> None:
        async def call():
            async with httpx.AsyncClient(transport=httpx.MockTransport(_provider)) as client:
                return await client.post(
                    f"https://api.provider.test/v1/items/123456?q=bonjour&key={API_KEY}",
                    json={"text": "salut", "api_key": "secret-value", "apiKey": "x"},
                    headers={"Authorization": "Bearer sk-live-abcdef", "x-goog-api-key": API_KEY},
                )

        response = await self._in_batch(call)
        [content] = await self._calls()

        assert response.json()["access_token"] == "tok-123"
        assert content["method"] == "POST"
        assert content["host"] == "api.provider.test"
        assert content["url"] == f"https://api.provider.test/v1/items/123456?q=bonjour&key={REDACTED}"
        assert content["url_template"] == "/v1/items/[id]"
        assert content["status"] == 200
        assert content["client"] == "httpx"
        assert content["source"] == "request"
        assert content["duration_ms"] >= 0
        assert content["request_headers"]["authorization"] == f"Bearer {REDACTED}"
        assert content["request_headers"]["x-goog-api-key"] == REDACTED
        assert content["request_body"] == {"text": "salut", "api_key": REDACTED, "apiKey": REDACTED}
        assert content["request_size"] == len(response.request.content)
        assert content["response_headers"]["set-cookie"] == REDACTED
        assert content["response_body"]["access_token"] == REDACTED
        assert content["response_body"]["phone"] == "[digits]"
        assert content["response_size"] == len(response.content)
        assert API_KEY not in json.dumps(content)

    async def test_a_sync_call_is_recorded(self) -> None:
        async def call():
            with httpx.Client(transport=httpx.MockTransport(_provider)) as client:
                return client.get("https://api.provider.test/broken")

        await self._in_batch(call)
        [content] = await self._calls()

        assert content["method"] == "GET"
        assert content["status"] == 503
        assert content["response_body"] == {"error": "overloaded"}

    async def test_a_gemini_call_masks_its_key_and_billing_project(self) -> None:
        async def call():
            async with httpx.AsyncClient(transport=httpx.MockTransport(_provider)) as client:
                return await client.post(
                    f"https://generativelanguage.googleapis.test/v1beta/models/gemini:generateContent?key={API_KEY}&alt=sse",
                    json={"contents": []},
                    headers={
                        "x-goog-api-key": API_KEY,
                        "x-goog-user-project": "salut-billing-42",
                        "x-goog-api-client": "google-genai-sdk/1.0",
                    },
                )

        await self._in_batch(call)
        [content] = await self._calls()

        assert content["url"].endswith(f"generateContent?key={REDACTED}&alt=sse")
        assert content["request_headers"]["x-goog-api-key"] == REDACTED
        assert content["request_headers"]["x-goog-user-project"] == REDACTED
        assert content["request_headers"]["x-goog-api-client"] == "google-genai-sdk/1.0"
        assert API_KEY not in json.dumps(content)
        assert "salut-billing-42" not in json.dumps(content)

    async def test_nul_characters_in_outgoing_bodies_are_stored_as_replacement_characters(self) -> None:
        def echo(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=b"heard a\x00b", headers={"content-type": "text/plain"})

        async def call():
            async with httpx.AsyncClient(transport=httpx.MockTransport(echo)) as client:
                await client.post("https://api.provider.test/transcribe", json={"text": "salut\x00ça va"})
                await client.post(
                    "https://api.provider.test/notes", content=b"a\x00b", headers={"content-type": "text/plain"}
                )

        await self._in_batch(call)
        document, plain = await self._calls()

        assert document["request_body"] == {"text": "salut�ça va"}
        assert plain["request_body"] == "a�b"
        assert plain["response_body"] == "heard a�b"
        assert "\x00" not in json.dumps(document) + json.dumps(plain)

    async def test_a_lone_surrogate_in_a_json_response_does_not_drop_the_batch(self) -> None:
        def surrogate(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200, content=b'{"t": "\\ud800", "u": "\\udc80"}', headers={"content-type": "application/json"}
            )

        async def call():
            async with httpx.AsyncClient(transport=httpx.MockTransport(surrogate)) as client:
                await client.get("https://api.provider.test/transcript")
            async with httpx.AsyncClient(transport=httpx.MockTransport(_provider)) as client:
                await client.get("https://api.provider.test/ok")

        await self._in_batch(call)
        broken, healthy = await self._calls()

        assert broken["response_body"] == {"t": "�", "u": "�"}
        assert healthy["status"] == 200

    async def test_a_binary_body_is_a_marker_and_never_stored(self) -> None:
        async def call():
            async with httpx.AsyncClient(transport=httpx.MockTransport(_provider)) as client:
                return await client.get("https://tts.provider.test/audio")

        await self._in_batch(call)
        [content] = await self._calls()

        assert content["response_body"] is None
        assert content["response_body_skipped"] == "binary"
        assert content["response_content_type"] == "audio/mpeg"
        assert content["response_size"] == 1200

    async def test_a_large_text_payload_and_reply_are_recorded_whole(self) -> None:
        payload = "a" * 100_000
        reply = "b" * 100_000

        def echo(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text=reply, headers={"content-type": "text/plain"})

        async def call():
            async with httpx.AsyncClient(transport=httpx.MockTransport(echo)) as client:
                return await client.post(
                    "https://api.provider.test/x", content=payload.encode(), headers={"content-type": "text/plain"}
                )

        await self._in_batch(call)
        [content] = await self._calls()

        assert content["request_body"] == payload
        assert content["request_size"] == 100_000
        assert content["response_body"] == reply
        assert content["response_size"] == 100_000

    async def test_a_timeout_is_recorded_with_its_error_class_and_reraised(self) -> None:
        async def call():
            async with httpx.AsyncClient(transport=httpx.MockTransport(_timing_out)) as client:
                await client.get(f"https://slow.provider.test/v1?key={API_KEY}")

        with self.assertRaises(httpx.ConnectTimeout):
            await self._in_batch(call)

        [content] = await self._calls()

        assert content["status"] is None
        assert content["error"]["class"] == "ConnectTimeout"
        assert content["response_headers"] == {}

    async def test_a_streamed_response_is_not_read(self) -> None:
        async def call():
            async with httpx.AsyncClient(transport=httpx.MockTransport(_provider)) as client:
                async with client.stream("GET", "https://api.provider.test/stream") as response:
                    return await response.aread()

        body = await self._in_batch(call)
        [content] = await self._calls()

        assert json.loads(body)["ok"] is True
        assert content["response_body_skipped"] == "streamed"
        assert content["response_body"] is None

    async def test_a_recording_failure_never_breaks_the_call(self) -> None:
        async def call():
            async with httpx.AsyncClient(transport=httpx.MockTransport(_provider)) as client:
                return await client.get("https://api.provider.test/ok")

        with patch.object(Probe, "_content", side_effect=RuntimeError("boom")):
            response = await self._in_batch(call)

        assert response.status_code == 200
        assert await self._calls() == []

    async def test_calls_outside_a_batch_or_while_not_recording_are_ignored(self) -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(_provider)) as client:
            await client.get("https://api.provider.test/outside")

        async def quiet():
            with Lens.without_recording():
                async with httpx.AsyncClient(transport=httpx.MockTransport(_provider)) as client:
                    await client.get("https://api.provider.test/quiet")

        await self._in_batch(quiet)

        assert await self._calls() == []

    async def test_lens_own_endpoints_are_never_recorded(self) -> None:
        async def call():
            async with httpx.AsyncClient(transport=httpx.MockTransport(_provider)) as client:
                await client.get("http://localhost/lens/api/outgoing/dashboard")

        await self._in_batch(call)

        assert await self._calls() == []

    async def test_the_watcher_can_be_switched_off(self) -> None:
        Lens.config.watchers["outgoing"] = False

        async def call():
            async with httpx.AsyncClient(transport=httpx.MockTransport(_provider)) as client:
                await client.get("https://api.provider.test/ok")

        await self._in_batch(call)

        assert await self._calls() == []


class _Provider(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:
        body = b'{"ok": true}'
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        return None


class TestTiming(OutgoingTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Provider)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    async def asyncTearDown(self):
        self.server.shutdown()
        self.server.server_close()
        await super().asyncTearDown()

    async def test_phases_come_from_the_connection_trace_for_async_clients(self) -> None:
        traced = []

        async def existing(name, info):
            traced.append(name)

        async def call():
            async with httpx.AsyncClient() as client:
                return await client.get(f"{self.base}/ping", extensions={"trace": existing})

        await self._in_batch(call)
        [content] = await self._calls()

        assert content["timing"]["dns"] is None
        assert content["timing"]["connect"] is not None
        assert content["timing"]["waiting"] is not None
        assert content["timing"]["download"] is not None
        assert content["timing"]["reused"] is False
        assert "http11.receive_response_headers.complete" in traced

    async def test_sync_clients_are_traced_and_reused_connections_are_flagged(self) -> None:
        async def call():
            with httpx.Client() as client:
                client.get(f"{self.base}/one")
                client.get(f"{self.base}/two")

        await self._in_batch(call)
        first, second = await self._calls()

        assert first["timing"]["reused"] is False
        assert second["timing"]["reused"] is True
        assert second["timing"]["connect"] == 0.0


class TestTriggers(OutgoingTestCase):
    async def test_a_call_made_while_serving_a_request_links_to_it(self) -> None:
        async def endpoint(request):
            async with httpx.AsyncClient(transport=httpx.MockTransport(_provider)) as client:
                await client.get("https://api.provider.test/ok")
            return JSONResponse({"ok": True})

        app = Starlette(routes=[Route("/lessons/{lesson_id}", endpoint)])
        app.add_middleware(LensMiddleware)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.get("/lessons/5")

        [call] = await self._calls()
        detail = await outgoing_dashboard.show(call["uuid"])

        assert detail["trigger"]["type"] == "request"
        assert detail["trigger"]["name"] in ("GET /lessons/5", "GET /lessons/{lesson_id}")
        request = await EntryModel.where("type", EntryType.REQUEST).first()
        assert detail["trigger"]["uuid"] == str(request.uuid)

    async def test_a_call_made_by_a_job_attempt_links_to_that_attempt(self) -> None:
        middleware = LensJobMiddleware()
        middleware.set_broker(application.make("broker"))
        message = TaskiqMessage(
            task_id="task-7",
            task_name=AUDIO,
            labels={"retry_on_error": "True", "max_retries": 3, "_retries": 1},
            args=[1],
            kwargs={},
        )

        middleware.pre_execute(message)
        async with httpx.AsyncClient(transport=httpx.MockTransport(_provider)) as client:
            await client.get("https://tts.provider.test/audio")
        await middleware.post_execute(message, SimpleNamespace(is_err=False, error=None, return_value=None))

        [call] = await self._calls()
        detail = await outgoing_dashboard.show(call["uuid"])
        job = await EntryModel.where("type", EntryType.JOB).first()

        assert call["source"] == "job"
        assert call["batch_id"] == f"task-7:{job.payload()['attempt']}"
        assert detail["trigger"] == {
            "type": "job",
            "uuid": str(job.uuid),
            "name": AUDIO,
            "attempt": job.payload()["attempt"],
            "max_attempts": job.payload()["max_attempts"],
        }


async def _seed(host: str, status: int | None, duration_ms: float, ago: timedelta, batch_id: str | None = None) -> str:
    stamp = datetime.now(UTC) - ago
    entry_uuid = str(uuid.uuid4())
    await EntryModel.insert(
        {
            "uuid": entry_uuid,
            "batch_id": batch_id,
            "type": EntryType.OUTGOING,
            "content": json.dumps(
                {
                    "method": "POST",
                    "host": host,
                    "url": f"https://{host}/v1/items/9",
                    "url_template": "/v1/items/[id]",
                    "status": status,
                    "error": None if status else {"class": "ReadTimeout", "message": "timed out"},
                    "duration_ms": duration_ms,
                }
            ),
            "tags": json.dumps([]),
            "created_at": stamp,
            "updated_at": stamp,
        }
    )
    return entry_uuid


class TestDashboard(OutgoingTestCase):
    async def test_totals_status_classes_and_percentiles_are_aggregated(self) -> None:
        for index in range(1, 21):
            await _seed("api.openai.com", 200, index * 100.0, timedelta(minutes=index))
        await _seed("api.openai.com", 429, 50.0, timedelta(minutes=30))
        await _seed("api.openai.com", 500, 50.0, timedelta(minutes=31))
        await _seed("api.openai.com", None, 50.0, timedelta(minutes=32))
        await _seed("api.openai.com", 200, 1.0, timedelta(hours=3))

        summary = await outgoing_dashboard.summarize(DashboardRange.HOUR)

        assert summary["totals"] == {"count": 23, "ok": 20, "client_error": 1, "server_error": 2}
        assert summary["duration"]["min"] == 50.0
        assert summary["duration"]["max"] == 2000.0
        assert 1800.0 < summary["duration"]["p95"] <= 2000.0
        assert sum(bucket["ok"] for bucket in summary["buckets"]) == 20
        assert len(summary["buckets"]) == 24

    async def test_hosts_report_calls_failures_p95_and_health(self) -> None:
        for index in range(10):
            await _seed("healthy.test", 200, 100.0, timedelta(minutes=index + 1))
        for index in range(10):
            await _seed("failing.test", 503 if index < 4 else 200, 100.0, timedelta(minutes=index + 1))
        for index in range(20):
            await _seed("watch.test", 500 if index == 0 else 200, 100.0, timedelta(minutes=index + 1))

        hosts = {host["host"]: host for host in (await outgoing_dashboard.summarize(DashboardRange.DAY))["hosts"]}

        assert hosts["healthy.test"] == {
            "host": "healthy.test",
            "count": 10,
            "failed": 0,
            "p95_ms": 100.0,
            "health": "healthy",
        }
        assert hosts["failing.test"]["failed"] == 4
        assert hosts["failing.test"]["health"] == "failing"
        assert hosts["watch.test"]["health"] == "watch"

    async def test_health_only_counts_the_most_recent_calls(self) -> None:
        for index in range(30):
            await _seed("recovered.test", 500, 10.0, timedelta(hours=2, minutes=index))
        for index in range(20):
            await _seed("recovered.test", 200, 10.0, timedelta(minutes=index + 1))

        [host] = (await outgoing_dashboard.summarize(DashboardRange.DAY))["hosts"]

        assert host["failed"] == 30
        assert host["health"] == "healthy"

    async def test_recent_calls_can_be_narrowed_to_errors_or_slow_calls(self) -> None:
        ok = await _seed("a.test", 200, 100.0, timedelta(minutes=1))
        failed = await _seed("a.test", 502, 100.0, timedelta(minutes=2))
        timed_out = await _seed("a.test", None, 100.0, timedelta(minutes=3))
        slow = await _seed("a.test", 200, 2500.0, timedelta(minutes=4))

        def uuids(summary):
            return [call["uuid"] for call in summary["recent"]]

        assert uuids(await outgoing_dashboard.summarize(DashboardRange.DAY)) == [ok, failed, timed_out, slow]
        assert uuids(await outgoing_dashboard.summarize(DashboardRange.DAY, CallFilter.ERRORS)) == [failed, timed_out]
        assert uuids(await outgoing_dashboard.summarize(DashboardRange.DAY, CallFilter.SLOW)) == [slow]

    async def test_the_detail_flags_the_slowest_call_of_the_day_and_lists_recent_calls(self) -> None:
        await _seed("b.test", 200, 100.0, timedelta(minutes=1))
        slowest = await _seed("b.test", 200, 900.0, timedelta(minutes=2))
        await _seed("other.test", 200, 5000.0, timedelta(minutes=3))

        detail = await outgoing_dashboard.show(slowest)

        assert detail["slowest_today"] is True
        assert [call["current"] for call in detail["recent"]] == [False, True]
        assert detail["trigger"] is None

    async def test_an_unknown_call_is_not_found(self) -> None:
        from fastapi import HTTPException

        with self.assertRaises(HTTPException) as raised:
            await outgoing_controller.show(str(uuid.uuid4()))

        assert raised.exception.status_code == 404


class TestHelpers(OutgoingTestCase):
    def test_ids_are_templated_out_of_paths(self) -> None:
        assert url_template("/v1/voices/21m00Tcm4TlvDq8ikWAM/stream") == "/v1/voices/[id]/stream"
        assert (
            url_template("/v1beta/models/gemini-2.5-flash:generateContent")
            == "/v1beta/models/gemini-2.5-flash:generateContent"
        )
        assert url_template("/users/42/items/0f8fad5b-d9cb-469f-a165-70867728950e") == "/users/[id]/items/[id]"

    def test_signed_query_parameters_and_credentials_are_masked(self) -> None:
        url = redaction.http_url(
            "https://user:pw@bucket.s3.test/a.mp3?X-Amz-Signature=abc&X-Amz-Credential=c&token=t&lang=fr",
            Lens.config.redact_body_keys,
        )

        assert (
            url
            == f"https://bucket.s3.test/a.mp3?X-Amz-Signature={REDACTED}&X-Amz-Credential={REDACTED}&token={REDACTED}&lang=fr"
        )

    def test_camel_case_query_secrets_are_masked(self) -> None:
        url = redaction.http_url(
            "https://api.test/v1?apiKey=k&APIKey=a&accessToken=t&sessionId=s&page=2", Lens.config.redact_body_keys
        )

        assert (
            url
            == f"https://api.test/v1?apiKey={REDACTED}&APIKey={REDACTED}&accessToken={REDACTED}&sessionId={REDACTED}&page=2"
        )

    def test_form_bodies_are_masked_field_by_field(self) -> None:
        body = redaction.http_body(
            "grant_type=refresh&client_secret=s3&refresh_token=r&scope=a",
            "application/x-www-form-urlencoded",
            Lens.config.redact_body_keys,
        )

        assert body == f"grant_type=refresh&client_secret={REDACTED}&refresh_token={REDACTED}&scope=a"

    def test_signed_google_urls_are_masked(self) -> None:
        url = redaction.http_url(
            "https://storage.googleapis.test/b/a.mp3?X-Goog-Algorithm=GOOG4-RSA-SHA256&X-Goog-Credential=sa"
            "&X-Goog-Signature=abc123&alt=media",
            Lens.config.redact_body_keys,
        )

        assert url == (
            f"https://storage.googleapis.test/b/a.mp3?X-Goog-Algorithm={REDACTED}&X-Goog-Credential={REDACTED}"
            f"&X-Goog-Signature={REDACTED}&alt=media"
        )

    def test_oauth_code_exchanges_are_masked_in_form_and_json_bodies(self) -> None:
        form = redaction.http_body(
            "grant_type=authorization_code&code=4%2F0Ab&code_verifier=v3r&redirect_uri=https%3A%2F%2Fapp.test",
            "application/x-www-form-urlencoded",
            Lens.config.redact_body_keys,
        )
        document = redaction.http_body(
            json.dumps({"grant_type": "authorization_code", "code": "4/0Ab", "code_verifier": "v3r"}),
            "application/json",
            Lens.config.redact_body_keys,
        )

        assert form == (
            f"grant_type=authorization_code&code={REDACTED}&code_verifier={REDACTED}"
            "&redirect_uri=https%3A%2F%2Fapp.test"
        )
        assert document == {"grant_type": "authorization_code", "code": REDACTED, "code_verifier": REDACTED}

    def test_error_codes_outside_an_oauth_exchange_are_kept(self) -> None:
        body = redaction.http_body(
            json.dumps({"error": {"code": 429, "status": "RESOURCE_EXHAUSTED"}}),
            "application/json",
            Lens.config.redact_body_keys,
        )

        assert body == {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED"}}

    def test_openai_account_headers_are_masked(self) -> None:
        masked = redaction.http_headers(
            {"OpenAI-Organization": "org-abc", "OpenAI-Project": "proj_123", "content-type": "application/json"},
            Lens.config.redact_headers,
        )

        assert masked == {
            "OpenAI-Organization": REDACTED,
            "OpenAI-Project": REDACTED,
            "content-type": "application/json",
        }

    async def test_the_host_lookup_uses_the_index_under_a_generic_plan(self) -> None:
        connection = Model.db_manager.connection(None)

        await connection.statement("set plan_cache_mode = force_generic_plan")
        await connection.statement("set enable_seqscan = off")
        try:
            plan = await connection.select(f"explain {outgoing_dashboard.SLOWEST}", ["api.test", datetime.now(UTC)])
        finally:
            await connection.statement("set enable_seqscan = on")
            await connection.statement("reset plan_cache_mode")

        text = "\n".join(str(next(iter(row.values()))) for row in plan)
        assert "lens_entries_outgoing_host_created_at_index" in text
