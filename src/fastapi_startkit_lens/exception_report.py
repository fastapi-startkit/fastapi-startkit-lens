import hashlib
import linecache
import platform
import re
import socket
import sys
import sysconfig
import traceback
from functools import cache
from importlib import metadata
from pathlib import Path

from fastapi_startkit_lens import redaction
from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.incoming_entry import IncomingEntry

MAX_TRACEBACK_CHARS = 8000

MAX_FRAMES = 60

CONTEXT_RADIUS = 5

MAX_LINE_CHARS = 300

MAX_ENTRYPOINT_CHARS = 200

VENDOR_MARKERS = ("site-packages", "dist-packages", ".venv")

TRACEBACK_FRAME = re.compile(r'^File "(?P<file>[^"]+)", line (?P<line>\d+), in (?P<function>.+)$')

GROUP_MARGIN = re.compile(r"^[ |]*")

GROUP_MEMBER = re.compile(r"^\+[-+]* \d+ -+$")

CHAINED = ("The above exception was the direct cause", "During handling of the above exception")

PROJECT_ROOT = Path.cwd().resolve()

STDLIB_ROOT = Path(sysconfig.get_paths()["stdlib"]).resolve()

HOME = Path.home()

UNMATCHED_ROUTES = "Unmatched routes"

NOT_FOUND = "NotFound"

MAX_NOT_FOUND_PATH_CHARS = 200


def entry(
    raised: BaseException,
    request=None,
    handled: bool = True,
    source: str | None = None,
    batch_id: str | None = None,
) -> IncomingEntry:
    exception = culprit(raised)
    frames = stack_frames(exception)
    trace = "".join(traceback.format_exception(exception))
    user = request_user(request)

    incoming = IncomingEntry.make(
        EntryType.EXCEPTION,
        {
            "class": type(exception).__name__,
            "module": type(exception).__module__,
            "message": str(exception),
            "traceback": trace[-MAX_TRACEBACK_CHARS:],
            "traceback_truncated": len(trace) > MAX_TRACEBACK_CHARS,
            "method": getattr(request, "method", None),
            "path": str(request.url.path) if request is not None else None,
            "route": request_route(request),
            "source": source or request_source(request),
            "handled": handled,
            "user_id": user["id"] if user else None,
            "user": user,
            **runtime(),
            "frames": frames,
        },
    )
    incoming.family_hash = fingerprint(type(exception), frames, location(incoming.content))

    return incoming.with_batch_id(batch_id)


def not_found(request, batch_id: str | None = None) -> IncomingEntry:
    user = request_user(request)
    path = redaction.path(str(request.url.path)[: MAX_NOT_FOUND_PATH_CHARS * 4])[:MAX_NOT_FOUND_PATH_CHARS]

    incoming = IncomingEntry.make(
        EntryType.EXCEPTION,
        {
            "class": NOT_FOUND,
            "module": None,
            "message": f"No route matches {request.method} {path}",
            "traceback": "",
            "traceback_truncated": False,
            "method": request.method,
            "path": path,
            "route": None,
            "source": None,
            "handled": True,
            "user_id": user["id"] if user else None,
            "user": user,
            **runtime(),
            "frames": [],
        },
    )
    incoming.family_hash = fingerprint(NOT_FOUND, [], UNMATCHED_ROUTES)

    return incoming.with_batch_id(batch_id)


def location(content: dict) -> str | None:
    if content.get("method"):
        return f"{content['method']} {content['route']}" if content.get("route") else UNMATCHED_ROUTES

    return content.get("source")


def fingerprint(exception_class: type[BaseException] | str, frames: list[dict], where: str | None) -> str:
    class_name = exception_class if isinstance(exception_class, str) else _qualified(exception_class)
    origin = _origin(frames)
    signature = "|".join([class_name, where or "", f"{origin['file']}:{origin['name']}" if origin else ""])

    return hashlib.sha1(signature.encode()).hexdigest()


def frames_of(content: dict) -> list[dict]:
    return content.get("frames") or _frames_from_text(content.get("traceback") or "")


def fingerprint_from_content(content: dict) -> str:
    frames = frames_of(content)
    class_name = f"{content.get('module')}.{content.get('class')}" if content.get("module") else content.get("class")

    return fingerprint(str(class_name), frames, location(content))


def _frames_from_text(text: str) -> list[dict]:
    frames = [
        {
            "file": relative_path(match["file"]),
            "name": match["function"],
            "is_vendor": is_vendor(match["file"]),
        }
        for match in map(TRACEBACK_FRAME.match, innermost_trace(text))
        if match
    ]

    return frames[-MAX_FRAMES:]


def innermost_trace(text: str) -> list[str]:
    lines = []

    for raw in text.splitlines():
        line = GROUP_MARGIN.sub("", raw)

        if line.startswith(CHAINED) or GROUP_MEMBER.match(line):
            lines = []
        else:
            lines.append(line)

    return lines


def culprit(exception: BaseException) -> BaseException:
    while isinstance(exception, BaseExceptionGroup) and len(exception.exceptions) == 1:
        exception = exception.exceptions[0]

    return exception


def stack_frames(exception: BaseException) -> list[dict]:
    walked = list(traceback.walk_tb(exception.__traceback__))

    return [_frame(frame, line) for frame, line in walked[-MAX_FRAMES:]]


def is_vendor(filename: str) -> bool:
    path = Path(filename)

    if not path.is_absolute() or any(marker in path.parts for marker in VENDOR_MARKERS):
        return True

    return not path.resolve().is_relative_to(PROJECT_ROOT)


def relative_path(filename: str) -> str:
    path = Path(filename)

    for marker in VENDOR_MARKERS[:2]:
        if marker in path.parts:
            return Path(*path.parts[path.parts.index(marker) + 1 :]).as_posix()

    resolved = path.resolve()

    for root in (PROJECT_ROOT, STDLIB_ROOT):
        if resolved.is_relative_to(root):
            return resolved.relative_to(root).as_posix()

    return f"~/{path.relative_to(HOME).as_posix()}" if path.is_relative_to(HOME) else filename


def request_source(request) -> str | None:
    if request is None:
        return None

    return f"{request.method} {request_route(request) or request.url.path}"


def request_route(request) -> str | None:
    if request is None:
        return None

    return getattr(request.scope.get("route"), "path", None)


def request_user(request) -> dict | None:
    user = getattr(getattr(request, "state", None), "user", None)

    if user is None or getattr(user, "id", None) is None:
        return None

    email = getattr(user, "email", None)
    role = getattr(user, "role", None)

    return {
        "id": user.id,
        "name": getattr(user, "full_name", None) or getattr(user, "name", None) or email,
        "email": email,
        "tags": [str(role)] if role else [],
    }


@cache
def runtime() -> dict:
    return {
        "python_version": platform.python_version(),
        "startkit_version": _startkit_version(),
        "hostname": socket.gethostname(),
        "entrypoint": _entrypoint(),
    }


def _frame(frame, line: int | None) -> dict:
    code = frame.f_code
    filename = code.co_filename
    vendor = is_vendor(filename)
    module = _module_label(frame.f_globals.get("__name__") or "")

    return {
        "file": relative_path(filename),
        "line": line,
        "name": code.co_name,
        "function": f"{module}.{code.co_qualname}" if module else code.co_qualname,
        "args": _arguments(code),
        "code": linecache.getline(filename, line or 0).strip()[:MAX_LINE_CHARS] or None,
        "is_vendor": vendor,
        "package": module.split(".")[0] if vendor and module else None,
        "context": None if vendor else _context(filename, line),
    }


def _module_label(module: str) -> str:
    return relative_path(module) if "/" in module or "\\" in module else module


def _arguments(code) -> str:
    count = code.co_argcount + code.co_kwonlyargcount

    return f"({', '.join(code.co_varnames[:count])})"


def _context(filename: str, line: int | None) -> dict | None:
    lines = linecache.getlines(filename)

    if not line or not lines:
        return None

    start = max(1, line - CONTEXT_RADIUS)

    return {
        "start": start,
        "lines": [text.rstrip("\n")[:MAX_LINE_CHARS] for text in lines[start - 1 : line + CONTEXT_RADIUS]],
    }


def _origin(frames: list[dict]) -> dict | None:
    in_app = [frame for frame in frames if not frame["is_vendor"]]

    return (in_app or frames or [None])[-1]


def _qualified(exception_class: type[BaseException]) -> str:
    return f"{exception_class.__module__}.{exception_class.__name__}"


def _startkit_version() -> str | None:
    try:
        return metadata.version("fastapi-startkit")
    except metadata.PackageNotFoundError:
        return None


def _entrypoint() -> str:
    if not sys.argv:
        return ""

    positional = [argument for argument in sys.argv[1:] if not argument.startswith("-")]

    return " ".join([Path(sys.argv[0]).name, *positional])[:MAX_ENTRYPOINT_CHARS]
