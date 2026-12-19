import re

MIN_ELIDED_CHARS = 1024

BASE64 = re.compile(r"[A-Za-z0-9+/_-]+={0,2}")

ENCODED_ALPHABETS = (re.compile(r"[A-Z]"), re.compile(r"[a-z]"), re.compile(r"[0-9]"))

DATA_URL = re.compile(r"data:([\w.+-]+/[\w.+-]+)?(?:;[\w=.+-]+)*;base64,(.*)", re.DOTALL)

MEDIA_TYPE_KEYS = ("mimeType", "mime_type", "media_type", "mediaType", "content_type", "contentType", "format")


def elided(value, media_type: str | None = None):
    if isinstance(value, dict):
        sibling_type = _media_type(value)
        return {key: elided(item, sibling_type) for key, item in value.items()}

    if isinstance(value, list):
        return [elided(item) for item in value]

    if isinstance(value, str) and len(value) >= MIN_ELIDED_CHARS:
        return _elided_string(value, media_type)

    return value


def _elided_string(value: str, media_type: str | None) -> str:
    data_url = DATA_URL.fullmatch(value)

    if data_url and is_base64(data_url.group(2)):
        return placeholder(data_url.group(2), data_url.group(1) or media_type)

    if is_base64(value):
        return placeholder(value, media_type)

    return value


def is_base64(value: str) -> bool:
    return bool(BASE64.fullmatch(value)) and all(alphabet.search(value) for alphabet in ENCODED_ALPHABETS)


def placeholder(encoded: str, media_type: str | None) -> str:
    kilobytes = max(1, round(len(encoded) * 3 / 4 / 1024))
    described = f"{media_type} " if media_type else ""

    return f"<base64 {described}{kilobytes} KB elided>"


def _media_type(fields: dict) -> str | None:
    for key in MEDIA_TYPE_KEYS:
        if isinstance(fields.get(key), str):
            return fields[key]

    return None
