import asyncio
import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from fastapi_startkit.masoniteorm.models import Model
from httpx import ASGITransport, AsyncClient
from starlette.applications import Starlette
from starlette.responses import JSONResponse, PlainTextResponse, Response, StreamingResponse
from starlette.routing import Route

from fastapi_startkit_lens import EntryType, IncomingEntry, Lens
from fastapi_startkit_lens.config import DEFAULT_IGNORE_PATHS, REDACTED, LensConfig
from fastapi_startkit_lens.extract_tags import ExtractTags
from fastapi_startkit_lens.http import assets
from fastapi_startkit_lens.http.middleware import Authorize
from fastapi_startkit_lens.storage import DatabaseEntriesRepository, EntryModel, EntryQueryOptions
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange, summarize
from fastapi_startkit_lens.watchers import ExceptionWatcher
from fastapi_startkit_lens.watchers.request_watcher import LensMiddleware
from tests.test_case import DatabaseTestCase


def _config(**overrides) -> LensConfig:
    config = LensConfig()
    config.enabled = overrides.pop("enabled", True)
    config.watchers = overrides.pop("watchers", {"requests": True, "exceptions": True, "queries": True})
    for key, value in overrides.items():
        setattr(config, key, value)
    return config


class FailingRepository(DatabaseEntriesRepository):
    async def store(self, entries) -> None:
        raise ConnectionError("lens db down")


class LensTestCase(DatabaseTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self._config = Lens.config
        self._gate = Authorize.gate()
        Authorize.forget()
        self.repository = DatabaseEntriesRepository()
        Lens.configure(_config(), self.repository)

    async def asyncTearDown(self):
        Authorize.using(self._gate)
        Lens.flush_filters()
        Lens.start_recording()
        if self._config is not None:
            Lens.configure(self._config, self.repository)
        await super().asyncTearDown()


class TestRecording(LensTestCase):
    async def test_records_nothing_when_disabled(self) -> None:
        Lens.configure(_config(enabled=False), self.repository)

        await Lens.record_request({"method": "GET", "path": "/x", "status_code": 200})

        assert await EntryModel.count() == 0

    async def test_records_nothing_when_the_watcher_is_off(self) -> None:
        Lens.configure(_config(watchers={"requests": False, "queries": True, "exceptions": True}), self.repository)

        await Lens.record_request({"method": "GET", "path": "/x", "status_code": 200})

        assert await EntryModel.count() == 0

    async def test_records_a_request_entry(self) -> None:
        await Lens.record_request({"method": "GET", "path": "/listen", "status_code": 200})

        entry = await EntryModel.first()
        assert entry.type == EntryType.REQUEST
        assert entry.payload()["path"] == "/listen"

    async def test_every_watcher_is_independently_configurable(self) -> None:
        Lens.configure(
            _config(watchers={"requests": True, "queries": False, "exceptions": False}), self.repository
        )

        assert Lens.watching("requests") is True
        assert Lens.watching("queries") is False
        assert Lens.watching("exceptions") is False

    async def test_the_queries_watcher_maps_to_the_query_entry_type(self) -> None:
        Lens.configure(_config(watchers={"requests": True, "queries": True, "exceptions": True}), self.repository)

        await Lens.record_query({"sql": "select 1"})

        assert await EntryModel.where("type", EntryType.QUERY).count() == 1

    async def test_recording_can_be_paused_and_resumed(self) -> None:
        token = Lens.stop_recording()
        await Lens.record_query({"sql": "select 1"})
        Lens.start_recording(token)

        assert await EntryModel.count() == 0

        await Lens.record_query({"sql": "select 2"})
        assert await EntryModel.count() == 1

    async def test_a_broken_entry_never_raises(self) -> None:
        await Lens.record(IncomingEntry.make(EntryType.REQUEST, {"bad": object()}))

        assert True

    async def test_ignored_paths_are_skipped(self) -> None:
        Lens.configure(_config(ignore_paths=["/lens", "/media"]), self.repository)

        assert Lens.ignores("/lens/entries") is True
        assert Lens.ignores("/media/public/x.mp3") is True
        assert Lens.ignores("/listen") is False


class TestFilters(LensTestCase):
    async def test_a_filter_can_reject_an_entry(self) -> None:
        Lens.filter(lambda entry: entry.content.get("status_code") != 404)

        await Lens.record_request({"method": "GET", "path": "/missing", "status_code": 404})
        await Lens.record_request({"method": "GET", "path": "/ok", "status_code": 200})

        entries = await EntryModel.get()
        assert [entry.payload()["path"] for entry in entries] == ["/ok"]

    async def test_a_raising_filter_keeps_the_entry(self) -> None:
        def broken(entry):
            raise RuntimeError("nope")

        Lens.filter(broken)

        await Lens.record_request({"method": "GET", "path": "/ok", "status_code": 200})

        assert await EntryModel.count() == 1


class TestTags(LensTestCase):
    def test_request_entries_are_tagged_with_status_and_method(self) -> None:
        entry = IncomingEntry.make(EntryType.REQUEST, {"status_code": 500, "method": "POST", "user_id": 7})

        tags = ExtractTags.From(entry)

        assert "status:500" in tags
        assert "method:POST" in tags
        assert "user:7" in tags
        assert "server-error" in tags

    def test_slow_queries_are_tagged(self) -> None:
        assert ExtractTags.From(IncomingEntry.make(EntryType.QUERY, {"slow": True})) == ["slow"]
        assert ExtractTags.From(IncomingEntry.make(EntryType.QUERY, {"slow": False})) == []

    async def test_tags_are_persisted(self) -> None:
        await Lens.record_request({"method": "GET", "path": "/x", "status_code": 404})

        entry = await EntryModel.first()
        assert "client-error" in entry.tag_list()


class TestRedaction(LensTestCase):
    def test_secret_headers_and_body_keys_are_redacted(self) -> None:
        from fastapi_startkit_lens import redaction

        headers = redaction.headers({"Authorization": "Bearer abc", "Accept": "json"}, ["authorization"])
        assert headers["Authorization"] == f"Bearer {REDACTED}"
        assert headers["Accept"] == "json"

        body = redaction.payload({"password": "hunter2", "nested": {"token": "t", "keep": 1}}, ["password", "token"])
        assert body["password"] == REDACTED
        assert body["nested"]["token"] == REDACTED
        assert body["nested"]["keep"] == 1

    def test_oversized_bodies_are_truncated(self) -> None:
        from fastapi_startkit_lens import redaction

        text, truncated = redaction.truncate(b"x" * 100, 10)

        assert len(text) == 10
        assert truncated is True

    def test_allowlisted_key_names_are_kept(self) -> None:
        from fastapi_startkit_lens import redaction
        from fastapi_startkit_lens.config import DEFAULT_REDACT_KEYS

        body = {"cache_key": "warm", "idempotency_key": "idem-1", "sort_key": "z9"}

        assert redaction.payload(body, DEFAULT_REDACT_KEYS) == body

    def test_real_key_suffixed_secrets_are_still_redacted(self) -> None:
        from fastapi_startkit_lens import redaction
        from fastapi_startkit_lens.config import DEFAULT_REDACT_KEYS

        body = {"api_key": "sk_live", "private_key": "pem", "secret_key": "s", "access_key": "a"}

        assert redaction.payload(body, DEFAULT_REDACT_KEYS) == {key: REDACTED for key in body}

    def test_an_allowlisted_name_explicitly_configured_as_secret_is_still_redacted(self) -> None:
        from fastapi_startkit_lens import redaction

        assert redaction.payload({"cache_key": "warm"}, ["cache_key"]) == {"cache_key": REDACTED}

    def test_password_hash_is_redacted(self) -> None:
        from fastapi_startkit_lens import redaction
        from fastapi_startkit_lens.config import DEFAULT_REDACT_KEYS

        body = {"password_hash": "abc", "keep": 1}

        assert redaction.payload(body, DEFAULT_REDACT_KEYS) == {"password_hash": REDACTED, "keep": 1}


class TestExceptionWatcher(LensTestCase):
    async def test_records_class_message_and_traceback(self) -> None:
        try:
            raise ValueError("boom")
        except ValueError as exception:
            await ExceptionWatcher.record(exception)

        entry = await EntryModel.where("type", EntryType.EXCEPTION).first()
        content = entry.payload()

        assert content["class"] == "ValueError"
        assert content["message"] == "boom"
        assert "ValueError: boom" in content["traceback"]
        assert "exception:ValueError" in entry.tag_list()

    async def test_stays_silent_when_the_watcher_is_off(self) -> None:
        Lens.configure(_config(watchers={"requests": True, "queries": True, "exceptions": False}), self.repository)

        await ExceptionWatcher.record(ValueError("boom"))

        assert await EntryModel.count() == 0


class TestRepository(LensTestCase):
    async def test_entries_are_filtered_by_type_and_batch(self) -> None:
        Lens.set_batch_id("batch-1")
        await Lens.record_request({"method": "GET", "path": "/a", "status_code": 200})
        await Lens.record_query({"sql": "select 1"})

        queries = await self.repository.get(EntryQueryOptions(type=EntryType.QUERY))
        assert len(queries) == 1

        batch = await self.repository.get(EntryQueryOptions(batch_id="batch-1"))
        assert len(batch) == 2

    async def test_find_returns_none_for_a_malformed_uuid(self) -> None:
        assert await self.repository.find("not-a-uuid") is None

    async def test_clear_removes_every_entry(self) -> None:
        await Lens.record_request({"method": "GET", "path": "/a", "status_code": 200})

        removed = await self.repository.clear()

        assert removed == 1
        assert await EntryModel.count() == 0

    async def test_prune_only_removes_old_entries(self) -> None:
        await Lens.record_request({"method": "GET", "path": "/a", "status_code": 200})

        removed = await self.repository.prune(datetime.now(UTC) - timedelta(hours=24))

        assert removed == 0
        assert await EntryModel.count() == 1


class TestNonUtcSessionTimeZone(LensTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.connection = Model.db_manager.connection(None)
        await self.connection.statement("SET TIME ZONE 'America/Vancouver'")

    async def _seed_request(self, created_at: datetime) -> None:
        await EntryModel.insert(
            {
                "uuid": str(uuid.uuid4()),
                "type": EntryType.REQUEST,
                "content": json.dumps({"method": "GET", "path": "/a", "status_code": 200, "duration_ms": 5}),
                "tags": json.dumps([]),
                "created_at": created_at,
                "updated_at": created_at,
            }
        )

    async def test_recorded_entries_are_stamped_with_the_current_instant(self) -> None:
        await Lens.record_request({"method": "GET", "path": "/a", "status_code": 200})

        row = await self.connection.select_one(
            "select abs(extract(epoch from created_at - now())) as drift from lens_entries"
        )

        assert row["drift"] < 60

    async def test_the_dashboard_counts_every_request_inside_the_window(self) -> None:
        now = datetime(2026, 9, 27, 12, 0, tzinfo=UTC)
        await self._seed_request(now - timedelta(hours=23, minutes=30))
        await self._seed_request(now - timedelta(minutes=30))

        summary = await summarize(DashboardRange.DAY, now)

        assert summary["totals"]["count"] == 2
        assert [bucket["ok"] for bucket in summary["buckets"]] == [1] + [0] * 22 + [1]


class TestLensRoutes(LensTestCase):
    async def test_dashboard_renders_without_inertia(self) -> None:
        response = await self.get("/lens")

        response.assert_ok()
        assert "<title>Lens</title>" in response.text
        assert "inertia" not in response.text.lower()

    async def test_dashboard_loads_its_assets_from_the_vendor_path(self) -> None:
        response = await self.get("/lens")

        response.assert_ok()
        assert '<script type="module" src="/vendor/lens/lens.js">' in response.text
        assert '<link rel="stylesheet" href="/vendor/lens/lens.css">' in response.text
        assert "unpkg" not in response.text
        assert "cdn" not in response.text.lower()

    async def test_the_app_script_is_served(self) -> None:
        response = await self.get("/vendor/lens/lens.js")

        response.assert_ok()
        assert response.headers["content-type"].split(";")[0] in ("text/javascript", "application/javascript")
        assert "createApp" in response.text

    async def test_the_stylesheet_is_served(self) -> None:
        response = await self.get("/vendor/lens/lens.css")

        response.assert_ok()
        assert response.headers["content-type"].startswith("text/css")

    async def test_unlisted_assets_are_not_served(self) -> None:
        unlisted = (
            "/vendor/lens/lens.py",
            "/vendor/lens/../lens.py",
            "/lens/assets/lens.js",
        )

        for path in unlisted:
            response = await self.get(path)

            response.assert_status(404)

    async def test_entries_endpoint_returns_recorded_entries(self) -> None:
        await Lens.record_request({"method": "GET", "path": "/listen", "status_code": 200})

        response = await self.get("/lens/entries")

        response.assert_ok()
        entries = response.json()["entries"]
        assert len(entries) == 1
        assert entries[0]["summary"] == "GET /listen -> 200"

    async def test_per_type_endpoints_filter(self) -> None:
        await Lens.record_request({"method": "GET", "path": "/a", "status_code": 200})
        await Lens.record_query({"sql": "select 1"})

        response = await self.get("/lens/query")

        response.assert_ok()
        entries = response.json()["entries"]
        assert len(entries) == 1
        assert entries[0]["type"] == EntryType.QUERY

    async def test_detail_endpoint_returns_full_content(self) -> None:
        await Lens.record_request({"method": "GET", "path": "/a", "status_code": 200})
        entry = await EntryModel.first()

        response = await self.get(f"/lens/entries/{entry.uuid}")

        response.assert_ok()
        assert response.json()["content"]["path"] == "/a"

    async def _stored(self, entry_type: str, content: dict) -> EntryModel:
        entry_uuid = str(uuid.uuid4())
        await EntryModel.insert(
            {
                "uuid": entry_uuid,
                "type": entry_type,
                "content": json.dumps(content),
                "tags": json.dumps([]),
                "created_at": datetime.now(UTC),
                "updated_at": datetime.now(UTC),
            }
        )
        return await EntryModel.where("uuid", entry_uuid).first()

    async def test_detail_endpoint_redacts_a_failed_job_error(self) -> None:
        entry = await self._stored(
            EntryType.JOB,
            {
                "name": "send_mail",
                "status": "failed",
                "error": "(IntegrityError) duplicate key\nDETAIL: Key (email)=(ada@example.com) already exists.\n"
                "[SQL: INSERT INTO users (email, password) VALUES ($1, $2)]\n"
                "[parameters: ('ada@example.com', 'hunter2')]",
            },
        )

        response = await self.get(f"/lens/entries/{entry.uuid}")

        response.assert_ok()
        error = response.json()["content"]["error"]
        assert "DETAIL: [redacted]" in error
        assert "[parameters: [redacted]]" in error
        assert "ada@example.com" not in error
        assert "hunter2" not in error

    async def test_detail_endpoint_redacts_an_exception_message(self) -> None:
        entry = await self._stored(
            EntryType.EXCEPTION,
            {"class": "IntegrityError", "message": "insert failed [parameters: ('hunter2', 'ada')]", "frames": []},
        )

        response = await self.get(f"/lens/entries/{entry.uuid}")

        response.assert_ok()
        body = response.json()
        assert body["content"]["message"] == "insert failed [parameters: [redacted]]"
        assert "hunter2" not in body["summary"]

    async def test_entry_listings_redact_exception_summaries(self) -> None:
        await self._stored(EntryType.EXCEPTION, {"class": "DataError", "message": "bad row [parameters: ('hunter2',)]"})

        response = await self.get("/lens/entries")

        response.assert_ok()
        assert response.json()["entries"][0]["summary"] == "DataError: bad row [parameters: [redacted]]"

    async def test_detail_endpoint_leaves_ordinary_content_unchanged(self) -> None:
        content = {"name": "send_mail", "status": "processed", "duration_ms": 12.5, "queue": "default", "error": None}
        job = await self._stored(EntryType.JOB, content)
        await Lens.record_query({"sql": "select 1 where email = 'ada@example.com'"})
        query = await EntryModel.where("type", EntryType.QUERY).first()

        job_body = (await self.get(f"/lens/entries/{job.uuid}")).json()
        query_body = (await self.get(f"/lens/entries/{query.uuid}")).json()

        assert job_body["content"] == content
        assert query_body["content"]["sql"] == "select 1 where email = 'ada@example.com'"

    async def test_unknown_entry_is_not_found(self) -> None:
        response = await self.get("/lens/entries/11111111-1111-1111-1111-111111111111")

        response.assert_status(404)

    async def test_malformed_uuid_is_not_found_rather_than_a_server_error(self) -> None:
        response = await self.get("/lens/entries/does-not-exist")

        response.assert_status(404)


class TestQueryPage(LensTestCase):
    async def _query_entry(self) -> EntryModel:
        await Lens.record_query({"sql": "select 1", "bindings": []})
        return await EntryModel.where("type", EntryType.QUERY).first()

    async def test_a_recorded_query_opens_the_dashboard(self) -> None:
        entry = await self._query_entry()

        response = await self.get(f"/lens/queries/{entry.uuid}")

        response.assert_ok()
        assert "<title>Lens</title>" in response.text
        assert "/vendor/lens/lens.js" in response.text

    async def test_an_unknown_query_is_not_found(self) -> None:
        response = await self.get("/lens/queries/11111111-1111-1111-1111-111111111111")

        response.assert_status(404)

    async def test_a_malformed_uuid_is_not_found(self) -> None:
        response = await self.get("/lens/queries/does-not-exist")

        response.assert_status(404)

    async def test_an_entry_of_another_type_is_not_found(self) -> None:
        await Lens.record_request({"method": "GET", "path": "/a", "status_code": 200})
        entry = await EntryModel.first()

        response = await self.get(f"/lens/queries/{entry.uuid}")

        response.assert_status(404)

    async def test_the_page_is_forbidden_outside_local_environments(self) -> None:
        entry = await self._query_entry()
        Lens.configure(_config(restrict_to_local=True), self.repository)

        with patch.object(LensConfig, "is_local", return_value=False):
            response = await self.get(f"/lens/queries/{entry.uuid}")

        response.assert_status(403)

    async def test_the_page_is_forbidden_when_the_gate_denies(self) -> None:
        entry = await self._query_entry()
        Authorize.using(lambda request: False)

        try:
            response = await self.get(f"/lens/queries/{entry.uuid}")
        finally:
            Authorize.forget()

        response.assert_status(403)


class TestSelfObservation(LensTestCase):
    async def test_lens_never_records_its_own_storage_queries(self) -> None:
        await Lens.record_request({"method": "GET", "path": "/a", "status_code": 200})

        await self.repository.get(EntryQueryOptions())
        await self.repository.find("11111111-1111-1111-1111-111111111111")

        sql = [entry.payload().get("sql", "") for entry in await EntryModel.where("type", EntryType.QUERY).get()]

        assert not any("lens_entries" in statement for statement in sql)

    async def test_without_recording_restores_the_previous_state(self) -> None:
        assert Lens.is_recording() is True

        with Lens.without_recording():
            assert Lens.is_recording() is False

        assert Lens.is_recording() is True


class TestResponseRecording(LensTestCase):
    async def _probe(self, handler, **kwargs) -> Response:
        app = Starlette(routes=[Route("/probe", handler, methods=["GET", "POST"])])
        app.add_middleware(LensMiddleware)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(kwargs.pop("method", "GET"), "/probe", **kwargs)

    @staticmethod
    async def _recorded() -> dict:
        entry = await EntryModel.where("type", EntryType.REQUEST).first()

        return entry.payload()

    async def test_a_json_response_body_is_recorded_and_redacted(self) -> None:
        async def handler(request):
            return JSONResponse({"token": "s3cret", "nested": {"password": "hunter2"}, "keep": [1, 2]})

        response = await self._probe(handler)
        content = await self._recorded()

        assert response.status_code == 200
        assert content["response"] == {"token": REDACTED, "nested": {"password": REDACTED}, "keep": [1, 2]}
        assert content["response_truncated"] is False
        assert content["response_skipped"] is None

    async def test_the_client_receives_the_original_bytes_and_headers(self) -> None:
        body = b'{"greeting":"bonjour","accents":"\xc3\xa9\xc3\xa8"}'

        async def handler(request):
            return Response(
                content=body,
                status_code=201,
                media_type="application/json",
                headers={"X-Custom": "kept"},
            )

        response = await self._probe(handler)
        content = await self._recorded()

        assert response.status_code == 201
        assert response.content == body
        assert response.headers["content-length"] == str(len(body))
        assert response.headers["content-type"] == "application/json"
        assert response.headers["x-custom"] == "kept"
        assert content["response"]["greeting"] == "bonjour"

    async def test_repeated_headers_survive_the_rebuild(self) -> None:
        async def handler(request):
            response = JSONResponse({"ok": True})
            response.set_cookie("session", "abc")
            response.set_cookie("locale", "fr")
            return response

        response = await self._probe(handler)

        assert [cookie.split(";")[0] for cookie in response.headers.get_list("set-cookie")] == [
            "session=abc",
            "locale=fr",
        ]

    async def test_an_oversized_response_body_is_truncated_at_the_size_limit(self) -> None:
        Lens.configure(_config(response_size_limit=32), self.repository)
        body = "x" * 4096

        async def handler(request):
            return PlainTextResponse(body)

        response = await self._probe(handler)
        content = await self._recorded()

        assert response.text == body
        assert response.headers["content-length"] == "4096"
        assert content["response"] == "x" * 32
        assert content["response_truncated"] is True
        assert content["response_skipped"] is None
        assert content["response_size"] == 4096

    async def test_a_truncated_json_body_is_kept_as_masked_text(self) -> None:
        Lens.configure(_config(response_size_limit=40), self.repository)

        async def handler(request):
            return JSONResponse({"note": "first", "refresh_token": "abc", "filler": "y" * 200})

        response = await self._probe(handler)
        content = await self._recorded()

        assert response.json()["refresh_token"] == "abc"
        assert content["response_truncated"] is True
        assert "abc" not in content["response"]
        assert REDACTED in content["response"]

    async def test_a_binary_response_is_never_buffered(self) -> None:
        audio = bytes(range(256)) * 4

        async def handler(request):
            return Response(content=audio, media_type="audio/mpeg")

        response = await self._probe(handler)
        content = await self._recorded()

        assert response.content == audio
        assert response.headers["content-type"] == "audio/mpeg"
        assert content["response"] is None
        assert content["response_skipped"] == "binary"

    async def test_a_streamed_response_without_a_declared_length_is_skipped(self) -> None:
        async def chunks():
            yield b"first "
            yield b"second"

        async def handler(request):
            return StreamingResponse(chunks(), media_type="text/plain")

        response = await self._probe(handler)
        content = await self._recorded()

        assert response.text == "first second"
        assert content["response"] is None
        assert content["response_skipped"] == "streamed"

    async def test_a_truncated_response_keeps_the_raw_text(self) -> None:
        Lens.configure(_config(max_body_bytes=8), self.repository)

        async def handler(request):
            return Response(content=b"abcdefgh", media_type="text/plain")

        response = await self._probe(handler)
        content = await self._recorded()

        assert response.text == "abcdefgh"
        assert content["response"] == "abcdefgh"
        assert content["response_truncated"] is False

    async def test_the_request_payload_still_reaches_the_endpoint(self) -> None:
        async def handler(request):
            payload = await request.json()
            return JSONResponse({"echo": payload})

        response = await self._probe(handler, method="POST", json={"word": "bonjour", "password": "hunter2"})
        content = await self._recorded()

        assert response.json() == {"echo": {"word": "bonjour", "password": "hunter2"}}
        assert content["payload"] == {"word": "bonjour", "password": REDACTED}
        assert content["response"] == {"echo": {"word": "bonjour", "password": REDACTED}}

    async def test_an_empty_response_body_records_nothing(self) -> None:
        async def handler(request):
            return Response(status_code=204)

        response = await self._probe(handler)
        content = await self._recorded()

        assert response.status_code == 204
        assert response.content == b""
        assert content["response"] is None
        assert content["response_truncated"] is False

    async def test_a_pathsend_message_is_forwarded_and_recorded_as_a_file(self) -> None:
        pathsend = {"type": "http.response.pathsend", "path": "/tmp/lesson.txt"}

        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
            await send(pathsend)

        sent = await _drive(LensMiddleware(app))
        content = await self._recorded()

        assert sent[-1] == pathsend
        assert content["response"] is None
        assert content["response_skipped"] == "file"


async def _drive(app, path: str = "/probe") -> list[dict]:
    sent: list[dict] = []
    requested = False
    finished = asyncio.Event()

    async def receive():
        nonlocal requested
        if not requested:
            requested = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await finished.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)
        if message["type"] == "http.response.pathsend" or not message.get("more_body", True):
            finished.set()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"test")],
        "client": ("127.0.0.1", 1234),
        "server": ("test", 80),
        "state": {},
    }
    await app(scope, receive, send)

    return sent


def _asset_directories(root, published_at: int, built_at: int):
    published, package = root / "published", root / "package"
    for directory, moment in ((published, published_at), (package, built_at)):
        directory.mkdir()
        for name in assets.FILES:
            (directory / name).write_text("")
            os.utime(directory / name, (moment, moment))

    return published, package


class TestEscapingExceptions(LensTestCase):
    async def _crash(self, **kwargs):
        async def handler(request):
            raise RuntimeError("kaboom")

        app = Starlette(routes=[Route("/crash", handler, methods=["GET", "POST"])])
        app.add_middleware(LensMiddleware)
        transport = ASGITransport(app=app, raise_app_exceptions=False)

        async with AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(kwargs.pop("method", "GET"), "/crash", **kwargs)

    async def test_an_escaping_exception_records_a_500_request(self) -> None:
        response = await self._crash(method="POST", json={"password": "hunter2"})

        entry = await EntryModel.where("type", EntryType.REQUEST).first()
        content = entry.payload()

        assert response.status_code == 500
        assert content["status_code"] == 500
        assert content["method"] == "POST"
        assert content["path"] == "/crash"
        assert content["payload"] == {"password": REDACTED}
        assert content["response"] is None
        assert content["response_headers"] == {}
        assert content["duration_ms"] >= 0
        assert "status:500" in entry.tag_list()

    async def test_the_500_request_shares_the_batch_of_its_exception(self) -> None:
        await self._crash(headers={"X-Request-Id": "crash-batch"})

        request = await EntryModel.where("type", EntryType.REQUEST).first()
        exception = await EntryModel.where("type", EntryType.EXCEPTION).first()

        assert request.batch_id == "crash-batch"
        assert exception.batch_id == "crash-batch"
        assert exception.payload()["class"] == "RuntimeError"

    async def test_the_exception_still_reaches_the_server(self) -> None:
        async with AsyncClient(transport=ASGITransport(app=self._crashing_app()), base_url="http://test") as client:
            with pytest.raises(RuntimeError, match="kaboom"):
                await client.get("/crash")

    async def test_a_storage_failure_never_masks_the_app_exception(self) -> None:
        Lens.configure(_config(), FailingRepository())

        async with AsyncClient(transport=ASGITransport(app=self._crashing_app()), base_url="http://test") as client:
            with pytest.raises(RuntimeError, match="kaboom"):
                await client.get("/crash")

    async def test_a_storage_failure_never_changes_a_successful_response(self) -> None:
        Lens.configure(_config(), FailingRepository())

        async def handler(request):
            return JSONResponse({"ok": True}, status_code=201)

        app = Starlette(routes=[Route("/fine", handler)])
        app.add_middleware(LensMiddleware)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/fine")

        assert response.status_code == 201
        assert response.json() == {"ok": True}

    async def test_a_failure_while_building_the_entry_never_masks_the_app_exception(self) -> None:
        with patch.object(LensMiddleware, "_content", side_effect=ValueError("bad content")):
            async with AsyncClient(transport=ASGITransport(app=self._crashing_app()), base_url="http://test") as client:
                with pytest.raises(RuntimeError, match="kaboom"):
                    await client.get("/crash")

    async def test_a_failure_while_building_the_entry_never_changes_a_successful_response(self) -> None:
        async def handler(request):
            return JSONResponse({"ok": True})

        app = Starlette(routes=[Route("/fine", handler)])
        app.add_middleware(LensMiddleware)

        with patch.object(LensMiddleware, "_content", side_effect=ValueError("bad content")):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.get("/fine")

        assert response.status_code == 200
        assert response.json() == {"ok": True}

    @staticmethod
    def _crashing_app() -> Starlette:
        async def handler(request):
            raise RuntimeError("kaboom")

        app = Starlette(routes=[Route("/crash", handler)])
        app.add_middleware(LensMiddleware)
        return app

    async def test_the_dashboard_counts_the_escaped_500(self) -> None:
        await self._crash()

        summary = await summarize(DashboardRange.HOUR)

        assert summary["totals"]["count"] == 1
        assert sum(bucket["server_error"] for bucket in summary["buckets"]) == 1

    async def test_nothing_is_recorded_when_disabled(self) -> None:
        Lens.configure(_config(enabled=False), self.repository)

        response = await self._crash()

        assert response.status_code == 500
        assert await EntryModel.count() == 0

    async def test_entries_are_indexed_by_type_and_creation_time(self) -> None:
        row = await self.connection.select_one(
            "select indexdef from pg_indexes where indexname = 'lens_entries_type_created_at_covering_index'"
        )

        assert row is not None
        assert "(type, created_at)" in row["indexdef"]


class TestAssetPublishing:
    def test_the_provider_publishes_the_built_assets_to_the_vendor_directory(self) -> None:
        from tests.app import app

        published = app.published_resources["lens"]

        assert published[str(assets.PACKAGE_PUBLIC / "lens.js")] == "public/vendor/lens/lens.js"
        assert published[str(assets.PACKAGE_PUBLIC / "lens.css")] == "public/vendor/lens/lens.css"

    def test_published_assets_are_served_when_present(self, tmp_path) -> None:
        published, package = _asset_directories(tmp_path, published_at=2_000, built_at=1_000)

        assert assets.directory(published, package) == published

    def test_published_assets_as_new_as_the_build_are_served(self, tmp_path) -> None:
        published, package = _asset_directories(tmp_path, published_at=1_000, built_at=1_000)

        assert assets.directory(published, package) == published

    def test_the_package_build_is_served_before_publishing(self, tmp_path) -> None:
        published, package = _asset_directories(tmp_path, published_at=2_000, built_at=1_000)
        (published / "lens.css").unlink()

        assert assets.directory(published, package) == package
        assert assets.directory(tmp_path / "missing", package) == package

    def test_a_newer_package_build_wins_over_a_stale_published_copy(self, tmp_path) -> None:
        published, package = _asset_directories(tmp_path, published_at=1_000, built_at=2_000)

        assert assets.directory(published, package) == package

    def test_one_stale_published_file_falls_back_to_the_package_build(self, tmp_path) -> None:
        published, package = _asset_directories(tmp_path, published_at=2_000, built_at=1_000)
        os.utime(package / "lens.js", (3_000, 3_000))

        assert assets.directory(published, package) == package

    def test_asset_requests_are_not_recorded(self) -> None:
        config, repository = Lens.config, Lens.repository
        Lens.configure(_config(ignore_paths=list(DEFAULT_IGNORE_PATHS)), repository)

        try:
            assert Lens.ignores("/vendor/lens/lens.js")
        finally:
            Lens.configure(config, repository)
