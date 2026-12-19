import time

from starlette.datastructures import Headers

from fastapi_startkit_lens import redaction
from fastapi_startkit_lens.config import LensConfig

TEXTUAL_MEDIA_TYPES = ("text/", "application/json", "application/javascript", "application/xml")

TEXTUAL_MEDIA_SUFFIXES = ("+json", "+xml")

SKIPPED_BINARY = "binary"

SKIPPED_ENCODED = "encoded"

SKIPPED_FILE = "file"

SKIPPED_HTML = "html"

SKIPPED_STREAMED = "streamed"


class ResponseCapture:
    def __init__(self, config: LensConfig, started_at: float) -> None:
        self.recording = config.record_responses
        self.limit = config.response_size_limit
        self.secret_keys = config.redact_body_keys
        self.started_at = started_at
        self.status_code: int | None = None
        self.answered_ms: float | None = None
        self.headers: dict[str, str] = {}
        self.content_type: str | None = None
        self.skipped: str | None = None
        self.size = 0
        self.kept: list[bytes] = []
        self.kept_size = 0
        self.truncated = False

    def observe(self, message: dict) -> None:
        kind = message.get("type")

        if kind == "http.response.start":
            self._start(message)
        elif kind == "http.response.body":
            self._body(message.get("body", b""))
        elif kind == "http.response.pathsend":
            self.skipped = SKIPPED_FILE

    def duration_ms(self) -> float:
        if self.answered_ms is not None:
            return self.answered_ms

        return (time.perf_counter() - self.started_at) * 1000

    def result(self) -> dict:
        if not self.recording:
            return {
                "headers": {},
                "body": None,
                "truncated": False,
                "skipped": None,
                "size": None,
                "content_type": None,
            }

        skipped = self.skipped if self.size or self.skipped == SKIPPED_FILE else None
        captured = self.size > 0 and skipped is None

        return {
            "headers": self.headers,
            "body": redaction.decoded(b"".join(self.kept).decode("utf-8", errors="replace"), self.secret_keys)
            if captured
            else None,
            "truncated": bool(captured and self.truncated),
            "skipped": skipped,
            "size": self.size,
            "content_type": self.content_type,
        }

    def _start(self, message: dict) -> None:
        self.status_code = message["status"]
        self.answered_ms = (time.perf_counter() - self.started_at) * 1000

        if not self.recording:
            return

        headers = Headers(raw=message.get("headers", []))
        self.headers = self._joined(headers)
        self.content_type = headers.get("content-type")
        self.skipped = self._skip_reason(headers)

    def _body(self, chunk: bytes) -> None:
        self.size += len(chunk)

        if not self.recording or self.skipped is not None:
            return

        room = max(self.limit - self.kept_size, 0)

        if room:
            self.kept.append(chunk[:room])
            self.kept_size += min(len(chunk), room)

        if len(chunk) > room:
            self.truncated = True

    @staticmethod
    def _joined(headers: Headers) -> dict[str, str]:
        joined: dict[str, str] = {}

        for name, value in headers.items():
            joined[name] = f"{joined[name]}, {value}" if name in joined else value

        return joined

    @classmethod
    def _skip_reason(cls, headers: Headers) -> str | None:
        media_type = media_type_of(headers.get("content-type"))

        if headers.get("content-encoding"):
            return SKIPPED_ENCODED

        if headers.get("content-disposition"):
            return SKIPPED_FILE

        if media_type == "text/html":
            return SKIPPED_HTML

        if media_type == "text/event-stream" or headers.get("content-length") is None:
            return SKIPPED_STREAMED

        if not is_textual(media_type):
            return SKIPPED_BINARY

        return None


def media_type_of(content_type: str | None) -> str:
    return (content_type or "").split(";")[0].strip().lower()


def is_textual(media_type: str) -> bool:
    return media_type.startswith(TEXTUAL_MEDIA_TYPES) or media_type.endswith(TEXTUAL_MEDIA_SUFFIXES)
