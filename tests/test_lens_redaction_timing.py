import time

import pytest

from fastapi_startkit_lens import redaction
from fastapi_startkit_lens.config import DEFAULT_REDACT_BODY_KEYS, DEFAULT_REDACT_KEYS
from fastapi_startkit_lens.watchers import job_arguments
from fastapi_startkit_lens.watchers.outgoing_watcher import url_template

HOSTILE_SIZE = 64 * 1024

BUDGET_SECONDS = 0.5

HOSTILE_UNITS = [
    "a",
    "%",
    "a%4",
    "a%40",
    "'o",
    "a@",
    "a@b.",
    " ",
    "1 ",
    "key=",
    '\\"',
    "a/",
    "Key (",
    "Key (a)=(",
    "Key ((",
    "Key (a)=(b)) ",
    "[parameters: ",
    "DETAIL:",
    "invalid input value for enum ",
    "invalid input syntax for type ",
    "invalid input for query argument $1",
]

REDACTORS = {
    "message": lambda value: redaction.message(value, DEFAULT_REDACT_KEYS),
    "path": redaction.path,
    "job_arguments": job_arguments._text_placeholder,
    "http_url": lambda value: redaction.http_url(f"https://api.test/{value}?{value}", DEFAULT_REDACT_BODY_KEYS),
    "http_query": lambda value: redaction.http_query(value, DEFAULT_REDACT_BODY_KEYS),
    "http_json_body": lambda value: redaction.http_body(value, "application/json", DEFAULT_REDACT_BODY_KEYS),
    "http_form_body": lambda value: redaction.http_body(
        value, "application/x-www-form-urlencoded", DEFAULT_REDACT_BODY_KEYS
    ),
    "url_template": url_template,
}


def _hostile(unit: str) -> str:
    return (unit * (HOSTILE_SIZE // len(unit) + 1))[:HOSTILE_SIZE]


@pytest.mark.parametrize("redactor", REDACTORS)
@pytest.mark.parametrize("unit", HOSTILE_UNITS)
def test_redaction_stays_fast_on_hostile_input(redactor: str, unit: str) -> None:
    value = _hostile(unit)

    started = time.perf_counter()
    REDACTORS[redactor](value)

    assert time.perf_counter() - started < BUDGET_SECONDS


@pytest.mark.parametrize("unit", ["a", "a ", '"a" ', "a in ", "a  "])
def test_compared_column_stays_fast_on_hostile_input(unit: str) -> None:
    value = _hostile(unit)

    started = time.perf_counter()
    redaction.COMPARED_COLUMN.search(value)

    assert time.perf_counter() - started < BUDGET_SECONDS
