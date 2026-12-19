import logging
import time
import uuid
from collections.abc import Awaitable

from starlette.datastructures import Headers
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fastapi_startkit_lens import exception_report, redaction
from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.incoming_entry import IncomingEntry
from fastapi_startkit_lens.lens import Lens
from fastapi_startkit_lens.watchers.exception_watcher import ExceptionWatcher
from fastapi_startkit_lens.watchers.response_capture import (
    SKIPPED_BINARY,
    ResponseCapture,
    is_textual,
    media_type_of,
)
from fastapi_startkit_lens.watchers.watcher import Watcher

logger = logging.getLogger(__name__)

MAX_BATCH_ID_CHARS = 255

READ_BODY_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

SERVER_ERROR_STATUS = 500

NOT_FOUND_STATUS = 404

UNREAD = {"body": None, "truncated": False}

FORM_MEDIA_TYPE = "application/x-www-form-urlencoded"

NUL_BYTE = b"\x00"

SKIPPED_UNMATCHED = "unmatched-route"

UNMATCHED_RESPONSE = {"body": None, "truncated": False, "skipped": SKIPPED_UNMATCHED}


class RequestWatcher(Watcher):
    name = "requests"

    def register(self, app) -> None:
        app.add_middleware(LensMiddleware)


class LensMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not Lens.enabled() or Lens.config is None:
            return await self.app(scope, receive, send)

        request = Request(scope)

        if Lens.ignores(request.url.path):
            with Lens.without_recording():
                return await self.app(scope, receive, send)

        batch_id = self._batch_id(request)
        tokens = Lens.open_batch(batch_id)

        try:
            await self._observe(scope, receive, send, batch_id)
        finally:
            await self._without_failing(Lens.close_batch(tokens))

    async def _observe(self, scope: Scope, receive: Receive, send: Send, batch_id: str) -> None:
        body, receive = await self._body(scope, receive)
        request = Request(scope, receive)
        timeline = Lens.timeline()
        capture = ResponseCapture(Lens.config, timeline.started_at if timeline else time.perf_counter())

        async def observed_send(message: Message) -> None:
            self._safely_observe(capture, message)
            await send(message)

        try:
            await self.app(scope, receive, observed_send)
        except Exception as exception:
            await self._without_failing(self._escaped(request, body, capture, exception, batch_id))
            raise

        status_code = capture.status_code or SERVER_ERROR_STATUS
        unmatched = self._is_unmatched(request, status_code)

        if unmatched:
            self._collect_unmatched(request, batch_id)

        self._collect(request, UNREAD if unmatched else body, status_code, capture, unmatched)

    @staticmethod
    def _is_unmatched(request: Request, status_code: int) -> bool:
        return status_code == NOT_FOUND_STATUS and request.scope.get("route") is None

    @staticmethod
    def _collect_unmatched(request: Request, batch_id: str) -> None:
        if not Lens.config.record_not_found:
            return

        try:
            Lens.collect(exception_report.not_found(request, batch_id))
        except Exception:
            logger.warning("Lens could not record an unmatched route", exc_info=True)

    @staticmethod
    def _safely_observe(capture: ResponseCapture, message: Message) -> None:
        try:
            capture.observe(message)
        except Exception:
            logger.warning("Lens could not observe a response message", exc_info=True)

    async def _escaped(
        self, request: Request, body: dict, capture: ResponseCapture, exception: Exception, batch_id: str
    ) -> None:
        self._collect(request, body, capture.status_code or SERVER_ERROR_STATUS, capture)
        await ExceptionWatcher.record(exception, request=request, batch_id=batch_id)

    @staticmethod
    async def _without_failing(work: Awaitable) -> None:
        try:
            await work
        except Exception:
            logger.warning("Lens failed while recording a request", exc_info=True)

    def _collect(
        self, request: Request, body: dict, status_code: int, capture: ResponseCapture, unmatched: bool = False
    ) -> None:
        try:
            captured = {**capture.result(), **UNMATCHED_RESPONSE} if unmatched else capture.result()
            content = self._content(request, status_code, body, captured, capture.duration_ms())
            Lens.collect(IncomingEntry.make(EntryType.REQUEST, content))
        except Exception:
            logger.warning("Lens could not record a request", exc_info=True)

    @staticmethod
    def _batch_id(request: Request) -> str:
        return (getattr(request.state, "request_id", None) or request.headers.get("X-Request-Id") or str(uuid.uuid4()))[
            :MAX_BATCH_ID_CHARS
        ]

    @staticmethod
    async def _body(scope: Scope, receive: Receive) -> tuple[dict, Receive]:
        if scope["method"] not in READ_BODY_METHODS:
            return UNREAD, receive

        messages: list[Message] = []

        while True:
            message = await receive()
            messages.append(message)

            if message["type"] != "http.request" or not message.get("more_body", False):
                break

        async def replay() -> Message:
            return messages.pop(0) if messages else await receive()

        raw = b"".join(message.get("body", b"") for message in messages if message["type"] == "http.request")

        if not raw:
            return UNREAD, replay

        if LensMiddleware._is_binary(Headers(scope=scope).get("content-type"), raw):
            return {"body": None, "truncated": False, "skipped": SKIPPED_BINARY, "size": len(raw)}, replay

        config = Lens.config
        text, truncated = redaction.truncate(raw, config.max_body_bytes)

        return {"body": redaction.decoded(text, config.redact_body_keys), "truncated": truncated}, replay

    @staticmethod
    def _is_binary(content_type: str | None, raw: bytes) -> bool:
        media_type = media_type_of(content_type)

        if is_textual(media_type) or media_type == FORM_MEDIA_TYPE:
            return False

        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            return True

        return NUL_BYTE in raw

    @staticmethod
    def _content(request: Request, status_code: int, body: dict, captured: dict, duration_ms: float) -> dict:
        config = Lens.config
        user = getattr(request.state, "user", None)
        route = getattr(request.scope.get("route"), "path", None)
        timeline = Lens.timeline()
        duration_ms = round(duration_ms, 2)

        return {
            "method": request.method,
            "path": request.url.path,
            "route": route,
            "query": redaction.body(dict(request.query_params), config.redact_body_keys),
            "status_code": status_code,
            "duration_ms": duration_ms,
            "headers": redaction.headers(dict(request.headers), config.redact_headers),
            "payload": body["body"],
            "payload_truncated": body["truncated"],
            "payload_skipped": body.get("skipped"),
            "payload_size": body.get("size"),
            "response_headers": redaction.headers(captured["headers"], config.redact_headers),
            "response": captured["body"],
            "response_truncated": captured["truncated"],
            "response_skipped": captured["skipped"],
            "response_size": captured["size"],
            "response_content_type": captured["content_type"],
            "user_id": getattr(user, "id", None),
            "ip": request.client.host if request.client else None,
            "handler": timeline.handler if timeline else None,
            "spans": timeline.spans(f"{request.method} {route or request.url.path}", duration_ms) if timeline else [],
        }
