import inspect
import json
import re

from fastapi_startkit_lens import redaction
from fastapi_startkit_lens.config import LensConfig
from fastapi_startkit_lens.watchers import retry_payload

SUMMARY_LIMIT = 120

SHORT_TEXT_LIMIT = 24

MAX_DEPTH = 3

MAX_ITEMS = 20

ID_PLACEHOLDER = "[id]"

ID_NAME = re.compile(r"(^|_)id$")


def describe(broker, task_name: str, args: list, kwargs: dict, config: LensConfig) -> dict:
    named = redaction.payload(_named(broker, task_name, args, kwargs), config.redact_keys)

    return {
        "summary": _summary(named),
        "payload": {
            "args": [_masked(value) for value in args[:MAX_ITEMS]],
            "kwargs": _masked(redaction.payload(kwargs, config.redact_keys)),
        },
        "retry_payload": retry_payload.seal(config, args, kwargs),
    }


def _named(broker, task_name: str, args: list, kwargs: dict) -> dict:
    task = broker.find_task(task_name) if broker is not None else None

    if task is not None:
        try:
            return dict(inspect.signature(task.original_func).bind_partial(*args, **kwargs).arguments)
        except (TypeError, ValueError):
            pass

    return {**{f"arg{index}": value for index, value in enumerate(args)}, **kwargs}


def _summary(named: dict) -> str:
    text = ", ".join(f"{name}={_mask(value, name)}" for name, value in named.items())

    return text if len(text) <= SUMMARY_LIMIT else f"{text[: SUMMARY_LIMIT - 1]}…"


def _mask(value, name: str | None = None) -> str:
    if _is_identifier(value, name):
        return ID_PLACEHOLDER

    if isinstance(value, str):
        return _text_placeholder(value) or json.dumps(value)

    if isinstance(value, bool | int | float) or value is None:
        return json.dumps(value)

    if isinstance(value, dict | list | tuple | set):
        return f"[{type(value).__name__} of {len(value)}]"

    return f"[{type(value).__name__}]"


def _masked(value, name: str | None = None, depth: int = 0):
    if _is_identifier(value, name):
        return ID_PLACEHOLDER

    if isinstance(value, str):
        return _text_placeholder(value) or value

    if isinstance(value, bool | int | float) or value is None:
        return value

    if isinstance(value, dict | list | tuple | set) and depth >= MAX_DEPTH:
        return f"[{type(value).__name__} of {len(value)}]"

    if isinstance(value, dict):
        return {str(key): _masked(item, str(key), depth + 1) for key, item in list(value.items())[:MAX_ITEMS]}

    if isinstance(value, list | tuple | set):
        return [_masked(item, None, depth + 1) for item in list(value)[:MAX_ITEMS]]

    return f"[{type(value).__name__}]"


def _is_identifier(value, name: str | None) -> bool:
    return (
        name is not None
        and ID_NAME.search(name) is not None
        and isinstance(value, str | int)
        and not isinstance(value, bool)
    )


def _text_placeholder(value: str) -> str | None:
    if redaction.EMAIL.search(value):
        return "[email]"

    if redaction.TOKEN.match(value):
        return redaction.TOKENS

    if redaction.has_many_digits(value):
        return redaction.DIGITS

    if len(value) > SHORT_TEXT_LIMIT:
        return f"[text of {len(value)}]"

    return None
