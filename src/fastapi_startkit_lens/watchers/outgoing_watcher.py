from __future__ import annotations

import contextlib
import importlib
import logging
import re
import time
from types import ModuleType
from typing import TYPE_CHECKING, TypeAlias

import httpx

from fastapi_startkit_lens import media_elision, redaction
from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.incoming_entry import IncomingEntry
from fastapi_startkit_lens.lens import Lens
from fastapi_startkit_lens.watchers.response_capture import (
    SKIPPED_BINARY,
    SKIPPED_STREAMED,
    is_textual,
    media_type_of,
)
from fastapi_startkit_lens.watchers.watcher import Watcher

if TYPE_CHECKING:
    import httpx2

    OutgoingRequest: TypeAlias = httpx.Request | httpx2.Request
    OutgoingResponse: TypeAlias = httpx.Response | httpx2.Response
    OutgoingHeaders: TypeAlias = httpx.Headers | httpx2.Headers

logger = logging.getLogger(__name__)

CLIENT_MODULES = ("httpx", "httpx2")

ID_SEGMENT = re.compile(
    r"\d+|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{16,}|(?=[A-Za-z_-]*\d)[A-Za-z0-9_-]{20,}",
    re.IGNORECASE,
)

MAX_ERROR_CHARS = 500


def http_client_modules() -> list[ModuleType]:
    modules = []

    for name in CLIENT_MODULES:
        with contextlib.suppress(ImportError):
            modules.append(importlib.import_module(name))

    return modules


REQUEST_NOT_READ = tuple(client.RequestNotRead for client in http_client_modules())

RESPONSE_NOT_READ = tuple(client.ResponseNotRead for client in http_client_modules())


class OutgoingWatcher(Watcher):
    name = "outgoing"

    _installed = False

    def register(self, app) -> None:
        if OutgoingWatcher._installed:
            return

        for client in http_client_modules():
            client.AsyncClient.send = _observed_async(client.AsyncClient.send, client.__name__)
            client.Client.send = _observed_sync(client.Client.send, client.__name__)
        OutgoingWatcher._installed = True


def _observed_async(send, client: str):
    async def observed(self, request, **kwargs):
        probe = Probe.attach(request, asynchronous=True, client=client)

        if probe is None:
            return await send(self, request, **kwargs)

        try:
            response = await send(self, request, **kwargs)
        except Exception as exception:
            probe.finish(error=exception)
            raise

        probe.finish(response=response, streamed=kwargs.get("stream", False))
        return response

    return observed


def _observed_sync(send, client: str):
    def observed(self, request, **kwargs):
        probe = Probe.attach(request, asynchronous=False, client=client)

        if probe is None:
            return send(self, request, **kwargs)

        try:
            response = send(self, request, **kwargs)
        except Exception as exception:
            probe.finish(error=exception)
            raise

        probe.finish(response=response, streamed=kwargs.get("stream", False))
        return response

    return observed


def _prefixed(side: str, captured: dict) -> dict:
    return {
        f"{side}_body": captured["body"],
        f"{side}_body_skipped": captured["skipped"],
    }


def url_template(path: str) -> str:
    return "/".join("[id]" if ID_SEGMENT.fullmatch(segment) else segment for segment in path.split("/"))


class Probe:
    def __init__(self, request: OutgoingRequest, asynchronous: bool, client: str = "httpx"):
        self.request = request
        self.client = client
        self.extensions = request.extensions
        self.chained = request.extensions.get("trace")
        self.marks: dict[str, float] = {}
        self.started_at = time.perf_counter()
        trace = self._async_trace if asynchronous else self._sync_trace
        request.extensions = {**request.extensions, "trace": trace}

    @classmethod
    def attach(cls, request: OutgoingRequest, asynchronous: bool, client: str = "httpx") -> Probe | None:
        try:
            if not Lens.collecting(OutgoingWatcher.name) or cls._is_own(request):
                return None

            return cls(request, asynchronous, client)
        except Exception:
            logger.debug("Lens could not observe an outgoing request", exc_info=True)
            return None

    @staticmethod
    def _is_own(request: OutgoingRequest) -> bool:
        prefix = "/" + Lens.config.path.strip("/")

        return request.url.path == prefix or request.url.path.startswith(prefix + "/")

    def _mark(self, name: str) -> None:
        stage, _, phase = name.rpartition(".")
        self.marks[f"{stage.rpartition('.')[2]}.{phase}"] = time.perf_counter()

    def _sync_trace(self, name: str, info: dict) -> None:
        self._mark(name)

        if self.chained is not None:
            self.chained(name, info)

    async def _async_trace(self, name: str, info: dict) -> None:
        self._mark(name)

        if self.chained is not None:
            await self.chained(name, info)

    def finish(
        self, response: OutgoingResponse | None = None, error: BaseException | None = None, streamed: bool = False
    ) -> None:
        finished_at = time.perf_counter()

        try:
            self.request.extensions = self.extensions
            Lens.collect(
                IncomingEntry.make(EntryType.OUTGOING, self._content(response, error, streamed, finished_at))
            )
        except Exception:
            logger.debug("Lens could not record an outgoing request", exc_info=True)

    def _content(
        self, response: OutgoingResponse | None, error: BaseException | None, streamed: bool, finished_at: float
    ) -> dict:
        config = Lens.config
        request = self.request
        url = redaction.http_url(str(request.url), config.redact_body_keys)
        timeline = Lens.timeline()
        request_body = self._request_body(config)
        response_body = self._response_body(response, streamed, config)

        return {
            "method": request.method,
            "url": url,
            "host": request.url.host,
            "path": request.url.path,
            "url_template": url_template(request.url.path),
            "status": response.status_code if response is not None else None,
            "error": self._error(error, str(request.url), url),
            "duration_ms": round((finished_at - self.started_at) * 1000, 2),
            "offset_ms": timeline.offset_ms(self.started_at) if timeline else None,
            "client": self.client,
            "source": Lens.batch_source(),
            "request_headers": redaction.http_headers(request.headers, config.redact_headers),
            "request_content_type": request.headers.get("content-type"),
            "request_size": request_body.pop("size"),
            **_prefixed("request", request_body),
            "response_headers": {}
            if response is None
            else redaction.http_headers(response.headers, config.redact_headers),
            "response_content_type": response.headers.get("content-type") if response is not None else None,
            "response_size": response_body.pop("size"),
            **_prefixed("response", response_body),
            "timing": self._timing(),
        }

    def _request_body(self, config) -> dict:
        try:
            raw = self.request.content
        except REQUEST_NOT_READ:
            return self._streamed(self.request.headers)

        return self._captured(raw, self.request.headers.get("content-type"), config)

    def _response_body(self, response: OutgoingResponse | None, streamed: bool, config) -> dict:
        if response is None:
            return {"body": None, "skipped": None, "size": None}

        if streamed:
            return self._streamed(response.headers)

        try:
            raw = response.content
        except RESPONSE_NOT_READ:
            return self._streamed(response.headers)

        return self._captured(raw, response.headers.get("content-type"), config)

    @staticmethod
    def _captured(raw: bytes, content_type: str | None, config) -> dict:
        if not raw:
            return {"body": None, "skipped": None, "size": 0}

        kind = media_type_of(content_type)
        textual = redaction.is_form(kind) or is_textual(kind)

        if not textual:
            return {"body": None, "skipped": SKIPPED_BINARY, "size": len(raw)}

        content = raw.decode("utf-8", errors="replace")
        body = media_elision.elided(redaction.http_body(content, content_type, config.redact_body_keys))

        return {"body": body, "skipped": None, "size": len(raw)}

    @staticmethod
    def _streamed(headers: OutgoingHeaders) -> dict:
        declared = headers.get("content-length")

        return {
            "body": None,
            "skipped": SKIPPED_STREAMED,
            "size": int(declared) if declared and declared.isdigit() else None,
        }

    @staticmethod
    def _error(error: BaseException | None, raw_url: str, url: str) -> dict | None:
        if error is None:
            return None

        message = redaction.text(str(error).replace(raw_url, url), Lens.config.redact_keys)

        return {"class": type(error).__name__, "message": message[:MAX_ERROR_CHARS]}

    def _timing(self) -> dict | None:
        if not self.marks:
            return None

        reused = "connect_tcp.started" not in self.marks
        tls = self._between("start_tls.started", "start_tls.complete")

        return {
            "dns": None,
            "connect": 0.0 if reused else self._between("connect_tcp.started", "connect_tcp.complete"),
            "tls": 0.0 if reused and tls is None else tls,
            "waiting": self._between("send_request_headers.started", "receive_response_headers.complete"),
            "download": self._between("receive_response_body.started", "receive_response_body.complete"),
            "reused": reused,
        }

    def _between(self, start: str, end: str) -> float | None:
        if start not in self.marks or end not in self.marks:
            return None

        return round((self.marks[end] - self.marks[start]) * 1000, 2)
