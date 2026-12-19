import json
import re

REPLACEMENT_CHARACTER = "�"

UNSTORABLE = re.compile("[\x00\ud800-\udfff]")


def json_safe_dumps(value) -> str:
    return json.dumps(json_safe(value), default=lambda unknown: json_safe(str(unknown)))


def json_safe(value):
    if isinstance(value, str):
        return UNSTORABLE.sub(REPLACEMENT_CHARACTER, value)

    if isinstance(value, dict):
        return {json_safe(key): json_safe(item) for key, item in value.items()}

    if isinstance(value, list | tuple):
        return [json_safe(item) for item in value]

    return value
