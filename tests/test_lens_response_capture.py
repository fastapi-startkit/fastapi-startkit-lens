import asyncio
import os
import tempfile

from httpx import ASGITransport, AsyncClient
from starlette.applications import Starlette
from starlette.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    Response,
    StreamingResponse,
)
from starlette.routing import Route

from fastapi_startkit_lens import EntryType, Lens, redaction
from fastapi_startkit_lens.config import DEFAULT_REDACT_BODY_KEYS, REDACTED
from fastapi_startkit_lens.storage import EntryModel
from fastapi_startkit_lens.watchers.request_watcher import LensMiddleware
from tests.test_lens_package import LensTestCase, _config, _drive


EPHEMERAL_KEY = "ek_68d1a9b0c8e4819090a1b2c3d4e5f6a7"

JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl"


def _app(*routes: Route) -> Starlette:
    app = Starlette(routes=list(routes))
    app.add_middleware(LensMiddleware)
    return app


async def _get(app, path: str = "/probe", **kwargs):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(path, **kwargs)


async def _recorded() -> dict:
    entry = await EntryModel.where("type", EntryType.REQUEST).first()
    return entry.payload()


class TestResponseMarkers(LensTestCase):
    async def test_a_binary_response_records_its_content_type_and_size(self) -> None:
        audio = bytes(range(256)) * 4

        async def handler(request):
            return Response(content=audio, media_type="audio/mpeg")

        response = await _get(_app(Route("/probe", handler)))
        content = await _recorded()

        assert response.content == audio
        assert content["response"] is None
        assert content["response_skipped"] == "binary"
        assert content["response_content_type"] == "audio/mpeg"
        assert content["response_size"] == len(audio)

    async def test_an_html_response_is_recorded_as_a_marker(self) -> None:
        async def handler(request):
            return HTMLResponse("<html><body data-page='{\"secret\":1}'>hi</body></html>")

        response = await _get(_app(Route("/probe", handler)))
        content = await _recorded()

        assert "hi" in response.text
        assert content["response"] is None
        assert content["response_skipped"] == "html"

    async def test_an_event_stream_is_recorded_as_a_marker_with_its_size(self) -> None:
        async def events():
            yield "data: one\n\n"
            yield "data: two\n\n"

        async def handler(request):
            return StreamingResponse(events(), media_type="text/event-stream")

        response = await _get(_app(Route("/probe", handler)))
        content = await _recorded()

        assert response.text == "data: one\n\ndata: two\n\n"
        assert content["response"] is None
        assert content["response_skipped"] == "streamed"
        assert content["response_size"] == len(response.content)

    async def test_a_file_response_streams_intact_and_is_recorded_as_a_file(self) -> None:
        path = self._file(b"bonjour " * 1000)

        async def handler(request):
            return FileResponse(path, media_type="text/plain", filename="lesson.txt")

        response = await _get(_app(Route("/probe", handler)))
        content = await _recorded()

        assert response.content == b"bonjour " * 1000
        assert content["response"] is None
        assert content["response_skipped"] == "file"
        assert content["response_size"] == 8000

    async def test_a_streaming_response_reaches_the_client_before_it_finishes(self) -> None:
        first_chunk_sent = asyncio.Event()

        async def chunks():
            yield b"first"
            await asyncio.wait_for(first_chunk_sent.wait(), timeout=2)
            yield b"second"

        async def app(scope, receive, send):
            await StreamingResponse(chunks(), media_type="text/plain")(scope, receive, send)

        async def spy(message):
            if message.get("body") == b"first":
                first_chunk_sent.set()

        sent = await _drive(_Tee(LensMiddleware(app), spy))
        content = await _recorded()

        assert [message.get("body") for message in sent if message["type"] == "http.response.body"][:2] == [
            b"first",
            b"second",
        ]
        assert content["response_skipped"] == "streamed"

    def _file(self, data: bytes) -> str:
        handle = tempfile.NamedTemporaryFile(delete=False, suffix=".txt")
        handle.write(data)
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return handle.name


class _Tee:
    def __init__(self, app, spy) -> None:
        self.app = app
        self.spy = spy

    async def __call__(self, scope, receive, send):
        async def teed(message):
            await self.spy(message)
            await send(message)

        await self.app(scope, receive, teed)


class TestResponseRedaction(LensTestCase):
    async def test_secret_response_headers_are_redacted(self) -> None:
        async def handler(request):
            response = JSONResponse(
                {"ok": True},
                headers={
                    "X-Auth-Token": "abc123",
                    "X-Api-Key": "key-1",
                    "X-Signing-Secret": "shh",
                    "Location": "/done?token=abc123&page=2",
                    "X-Trace": "kept",
                },
            )
            response.set_cookie("session", "s3cret")
            return response

        response = await _get(_app(Route("/probe", handler)))
        headers = (await _recorded())["response_headers"]

        assert response.headers["x-auth-token"] == "abc123"
        assert headers["set-cookie"] == REDACTED
        assert headers["x-auth-token"] == REDACTED
        assert headers["x-api-key"] == REDACTED
        assert headers["x-signing-secret"] == REDACTED
        assert "abc123" not in headers["location"]
        assert "page=2" in headers["location"]
        assert headers["x-trace"] == "kept"

    async def test_nested_secret_keys_and_credential_values_are_masked(self) -> None:
        async def handler(request):
            return JSONResponse(
                {
                    "value": "ek_68d1a9b0c8e4819090a1b2c3d4e5f6a7",
                    "user": {"phone": "+33 6 12 34 56 78", "session": "sess-1", "cookie": "c=1"},
                    "items": [{"access_token": "a", "api_key": "k", "secret": "s", "word": "bonjour"}],
                    "id": "0b6c2a8e-6f1d-4c1e-9a52-3f8e1c2d4b5a",
                    "created_at": "2026-09-29T10:00:00Z",
                    "day": "2026-09-29",
                }
            )

        await _get(_app(Route("/probe", handler)))
        body = (await _recorded())["response"]

        assert body["value"] == "[token]"
        assert body["user"] == {"phone": "[digits]", "session": REDACTED, "cookie": REDACTED}
        assert body["items"] == [{"access_token": REDACTED, "api_key": REDACTED, "secret": REDACTED, "word": "bonjour"}]
        assert body["id"] == "0b6c2a8e-6f1d-4c1e-9a52-3f8e1c2d4b5a"
        assert body["created_at"] == "2026-09-29T10:00:00Z"
        assert body["day"] == "2026-09-29"

    async def test_an_inertia_json_response_is_recorded(self) -> None:
        async def handler(request):
            return JSONResponse(
                {"component": "Listen", "props": {"password": "x", "word": "chat"}, "url": "/listen"},
                headers={"X-Inertia": "true", "Vary": "X-Inertia"},
            )

        await _get(_app(Route("/probe", handler)), headers={"X-Inertia": "true"})
        content = await _recorded()

        assert content["response"]["props"] == {"password": REDACTED, "word": "chat"}
        assert content["response_headers"]["x-inertia"] == "true"

    def test_the_request_body_keys_extend_the_shared_secret_keys(self) -> None:
        assert redaction.body({"session": {"id": 1}, "keep": "yes"}, DEFAULT_REDACT_BODY_KEYS) == {
            "session": REDACTED,
            "keep": "yes",
        }

    async def test_a_truncated_json_body_masks_credentials_and_nested_secrets(self) -> None:
        Lens.configure(_config(response_size_limit=400), self.repository)

        async def handler(request):
            return JSONResponse(
                {
                    "value": EPHEMERAL_KEY,
                    "jwt": JWT,
                    "token": {"inner": "deep-secret", "list": ["x]", {"y": "z"}]},
                    "accessToken": "camel-secret",
                    "phone": "+33 6 12 34 56 78",
                    "day": "2026-09-29",
                    "filler": "y" * 1000,
                }
            )

        await _get(_app(Route("/probe", handler)))
        content = await _recorded()
        body = content["response"]

        assert content["response_truncated"] is True
        assert isinstance(body, str)
        for secret in (EPHEMERAL_KEY, JWT, "deep-secret", '"z"', "camel-secret", "12 34 56 78"):
            assert secret not in body
        assert '"value": "[token]"' in body or '"value":"[token]"' in body
        assert "2026-09-29" in body
        assert body.count(REDACTED) == 2

    async def test_a_plain_text_body_masks_embedded_credentials(self) -> None:
        async def handler(request):
            return PlainTextResponse(f"your key {EPHEMERAL_KEY} and jwt {JWT}; call +33 6 12 34 56 78 on 2026-09-29")

        await _get(_app(Route("/probe", handler)))
        body = (await _recorded())["response"]

        assert body == "your key [token] and jwt [token]; call [digits] on 2026-09-29"

    def test_a_secret_key_holding_an_unterminated_object_is_redacted_to_the_end(self) -> None:
        assert redaction.decoded('{"keep": 1, "token": {"inner": "deep', DEFAULT_REDACT_BODY_KEYS) == (
            f'{{"keep": 1, "token": {REDACTED}'
        )

    def test_camel_case_and_kebab_case_keys_are_redacted(self) -> None:
        camel = [
            "accessToken",
            "refreshToken",
            "clientSecret",
            "apiKey",
            "authToken",
            "idToken",
            "csrfToken",
            "sessionId",
            "privateKey",
            "x-api-key",
        ]
        payload = {"items": [{name: "leak" for name in camel} | {"userName": "kept"}], "cacheKey": "kept"}

        assert redaction.body(payload, DEFAULT_REDACT_BODY_KEYS) == {
            "items": [{name: REDACTED for name in camel} | {"userName": "kept"}],
            "cacheKey": "kept",
        }

    def test_camel_case_assignments_in_text_are_redacted(self) -> None:
        masked = redaction.text('{"accessToken": "a", "clientSecret": "b", "userName": "c"} apiKey=d', [])

        assert masked == f'{{"accessToken": {REDACTED}, "clientSecret": {REDACTED}, "userName": "c"}} apiKey={REDACTED}'

    def test_a_secret_value_cut_mid_string_is_redacted_to_the_end(self) -> None:
        keys = DEFAULT_REDACT_BODY_KEYS

        assert redaction.decoded('{"a":1,"password":"correct horse battery', keys) == f'{{"a":1,"password":{REDACTED}'
        assert redaction.decoded("{'client_secret': 'abc def ghi", keys) == f"{{'client_secret': {REDACTED}"

    def test_secrets_inside_a_json_encoded_string_value_are_redacted(self) -> None:
        embedded = '{"password": "embedded secret", "access_token": "tok", "word": "chat"}'

        assert redaction.body({"note": embedded}, DEFAULT_REDACT_BODY_KEYS) == {
            "note": f'{{"password": {REDACTED}, "access_token": {REDACTED}, "word": "chat"}}'
        }

    def test_secrets_inside_an_escaped_json_string_are_redacted_when_truncated(self) -> None:
        raw = '{"note": "{\\"password\\": \\"embedded secret\\", \\"word\\": \\"chat\\"}", "more": "cut'

        assert redaction.decoded(raw, DEFAULT_REDACT_BODY_KEYS) == (
            f'{{"note": "{{\\"password\\": {REDACTED}, \\"word\\": \\"chat\\"}}", "more": "cut'
        )

    def test_a_too_deeply_nested_body_falls_back_to_masked_text(self) -> None:
        raw = "[" * 5000 + '{"password": "hunter2"}'

        assert redaction.decoded(raw, DEFAULT_REDACT_BODY_KEYS) == "[" * 5000 + f'{{"password": {REDACTED}}}'

    def test_unicode_escaped_keys_are_redacted_when_truncated(self) -> None:
        raw = '{"\\u0070assword": "x", "\\u0022": 1, "word": "ch'

        assert (
            redaction.decoded(raw, DEFAULT_REDACT_BODY_KEYS) == f'{{"password": {REDACTED}, "\\u0022": 1, "word": "ch'
        )

    def test_acronym_keys_are_redacted(self) -> None:
        assert redaction.body({"APIKey": "x", "XMLHttpRequest": "kept"}, DEFAULT_REDACT_BODY_KEYS) == {
            "APIKey": REDACTED,
            "XMLHttpRequest": "kept",
        }

    def test_bearer_credentials_inside_body_strings_are_masked(self) -> None:
        payload = {
            "authorization": "Bearer abc",
            "note": "sent Bearer sk-live-abcdefghijklmnop",
            "client": EPHEMERAL_KEY,
        }

        assert redaction.body(payload, DEFAULT_REDACT_BODY_KEYS) == {
            "authorization": REDACTED,
            "note": f"sent Bearer {REDACTED}",
            "client": "[token]",
        }


class TestResponseSwitch(LensTestCase):
    async def test_nothing_about_the_response_is_recorded_when_switched_off(self) -> None:
        Lens.configure(_config(record_responses=False), self.repository)

        async def handler(request):
            return JSONResponse({"word": "bonjour"}, status_code=201, headers={"X-Trace": "t"})

        response = await _get(_app(Route("/probe", handler)))
        content = await _recorded()

        assert response.json() == {"word": "bonjour"}
        assert content["status_code"] == 201
        assert content["response"] is None
        assert content["response_headers"] == {}
        assert content["response_skipped"] is None
        assert content["response_size"] is None
        assert content["response_content_type"] is None

    async def test_lens_routes_record_no_response(self) -> None:
        async def handler(request):
            return JSONResponse({"entries": []})

        await _get(_app(Route("/lens/entries", handler)), "/lens/entries")

        assert await EntryModel.count() == 0


class TestResponseConcurrency(LensTestCase):
    async def test_interleaved_requests_keep_their_own_response_bodies(self) -> None:
        both_started = asyncio.Barrier(2)

        async def handler(request):
            word = request.path_params["word"]
            await both_started.wait()
            return JSONResponse({"word": word})

        app = _app(Route("/words/{word}", handler))

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            responses = await asyncio.gather(client.get("/words/chat"), client.get("/words/chien"))

        entries = [entry.payload() for entry in await EntryModel.where("type", EntryType.REQUEST).get()]

        assert [response.json()["word"] for response in responses] == ["chat", "chien"]
        assert sorted((entry["path"], entry["response"]["word"]) for entry in entries) == [
            ("/words/chat", "chat"),
            ("/words/chien", "chien"),
        ]
