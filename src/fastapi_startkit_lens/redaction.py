import functools
import json
import re
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

from fastapi_startkit_lens.config import DEFAULT_REDACT_HEADERS, DEFAULT_REDACT_KEYS, REDACTED

SECRET_SUFFIXES = ("_password", "_token", "_secret", "_key")

NON_SECRET_KEYS = frozenset({"cache_key", "idempotency_key", "sort_key"})

PLACEHOLDER = re.compile(r"\$\d+|\?|%s|(?<!:):[A-Za-z_]\w*")

COMPARED_COLUMN = re.compile(r'(?<!\w)"?(\w+)"?\s*(?:=|<>|!=|<=|>=|<|>|\s(?:i?like|in)\s*\(?)\s*$', re.IGNORECASE)

INSERT_COLUMNS = re.compile(r"insert\s+into\s+\S+\s*\(([^)]*)\)\s*values", re.IGNORECASE)

COMPARISON_WINDOW = 120

BEARER = re.compile(r"\b(bearer|basic)(\s+)[\w\-.~+/=]+", re.IGNORECASE)

ONE_TIME_CODE = "code"

ONE_TIME_CODE_VALUE = re.compile(r"^[\d\s-]+$")

OAUTH_CODE_PARAM = re.compile(r"((?:^|[?&])code=)[^&#\s\"']+")

SECRET_HEADER = re.compile(
    r"token|secret|passw|signature|session|cookie|authorization|api[-_]?key|(?:^|[-_])key$", re.I
)

CREDENTIAL_SHAPE = r"(?:sk|pk|rk|ek)[-_][\w-]{16,}|eyJ[\w-]{8,}\.[\w-]+\.[\w-]+"

CREDENTIAL = re.compile(rf"^(?:{CREDENTIAL_SHAPE})$")

EMBEDDED_CREDENTIAL = re.compile(rf"(?<![\w-])(?:{CREDENTIAL_SHAPE})(?![\w-])")

CREDENTIAL_SCHEME = re.compile(r"^\s*(bearer|basic|token|digest)\s+\S", re.IGNORECASE)

DIGIT_LIMIT = 7

DIGITS = "[digits]"

TOKEN = re.compile(r"^(?:eyJ\S*|[A-Za-z0-9_\-+/=.]{20,})$")

TOKENS = "[token]"

EMAIL = re.compile(r"(?<![\w.!#$%&'*+?^`{|}~-])[\w.!#$%&'*+?^`{|}~-]+(?:@|%40)[\w-]+(?:\.[\w-]+)+")

EMAILS = "[email]"

SQL_PARAMETERS = re.compile(r"\[parameters: .*?(?=\s\(Background on this error|\Z)", re.DOTALL)

INVALID_INPUT = re.compile(
    r"(invalid input (?:for query argument \$\d+|syntax for type [\w ]{1,64}?|value for enum [^:\n]{1,160}?):)[^\n]*"
)

SQL_DETAIL = re.compile(r"(DETAIL:)[^\n]*")

PARENTHESISED = r"\((?:[^()\n]|\([^()\n]*\))*\)"

SQL_KEY_VALUES = re.compile(
    rf"(Key {PARENTHESISED}=)(?:{PARENTHESISED}(?= already| is not|\.|$)|\([^\n]*)", re.MULTILINE
)

NUMERIC_TEXT = re.compile(r"^\+?[\d\s().-]+$")

ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

DECIMAL = re.compile(r"^\d+\.\d+$")

EMBEDDED_DIGITS = re.compile(r"(?<![\w.:-])\+?\d[\d\s().-]*\d(?![\w:-])")

CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")

ASSIGNMENT = re.compile(r"""(?<![\w-])([\w-]+)(\\?["']?\s*[:=]\s*)""")

SCALAR = re.compile(
    r""""(?:\\.|[^"\\])*(?:"|\\?\Z)|\\"(?:[^\\"]|\\[^"])*(?:\\"|(?=")|\\?\Z)|'[^']*(?:'|\Z)|[^\s,;&)}\]]+"""
)

UNICODE_ESCAPE = re.compile(r"\\u([0-9a-fA-F]{4})")

CLOSING = {"{": "}", "[": "]"}


def headers(raw: dict, secret_names: list[str]) -> dict:
    lowered = {name.lower() for name in secret_names}

    return {
        key: (
            credential(value)
            if key.lower() in lowered or SECRET_HEADER.search(key)
            else text(str(value), DEFAULT_REDACT_KEYS)
        )
        for key, value in raw.items()
    }


def credential(value) -> str:
    scheme = CREDENTIAL_SCHEME.match(str(value))

    return f"{scheme.group(1)} {REDACTED}" if scheme else REDACTED


def decoded(raw: str, secret_keys: list[str]):
    try:
        return body(json.loads(raw), secret_keys)
    except (ValueError, TypeError, RecursionError):
        return _masked_digits(_masked_credentials(text(_word_escapes_decoded(raw), secret_keys)))


def _word_escapes_decoded(raw: str) -> str:
    def decoded_char(match: re.Match) -> str:
        char = chr(int(match.group(1), 16))
        return char if char.isalnum() or char in "_-" else match.group()

    return UNICODE_ESCAPE.sub(decoded_char, raw)


def body(value, secret_keys: list[str]):
    return _masked_strings(payload(value, secret_keys), secret_keys)


def _masked_strings(value, secret_keys: list[str]):
    if isinstance(value, dict):
        return {key: _masked_strings(item, secret_keys) for key, item in value.items()}

    if isinstance(value, list):
        return [_masked_strings(item, secret_keys) for item in value]

    if isinstance(value, str):
        return sensitive_string(value) or _masked_credentials(text(value, secret_keys))

    return value


def _masked_credentials(value: str) -> str:
    return EMBEDDED_CREDENTIAL.sub("[token]", BEARER.sub(rf"\1\2{REDACTED}", value))


def _masked_digits(value: str) -> str:
    def masked(match: re.Match) -> str:
        found = match.group()
        kept = ISO_DATE.match(found) or DECIMAL.match(found) or _digits(found) < DIGIT_LIMIT

        return found if kept else DIGITS

    return EMBEDDED_DIGITS.sub(masked, value)


def _digits(value: str) -> int:
    return sum(map(str.isdigit, value))


def sensitive_string(value: str) -> str | None:
    if CREDENTIAL.match(value):
        return "[token]"

    if NUMERIC_TEXT.match(value) and not ISO_DATE.match(value) and _digits(value) >= DIGIT_LIMIT:
        return DIGITS

    return None


def payload(value, secret_keys: list[str]):
    names = _names(tuple(secret_keys))

    if isinstance(value, dict):
        return {
            key: (REDACTED if _is_secret_entry(str(key), item, names) else payload(item, secret_keys))
            for key, item in value.items()
        }

    if isinstance(value, list):
        return [payload(item, secret_keys) for item in value]

    return value


def _is_secret_entry(name: str, value, names: frozenset[str]) -> bool:
    return is_secret(name, names) or (
        snake(name) == ONE_TIME_CODE and isinstance(value, str) and bool(ONE_TIME_CODE_VALUE.match(value))
    )


def is_secret(name: str, names: frozenset[str]) -> bool:
    name = snake(name)

    if name in names:
        return True

    if name in NON_SECRET_KEYS:
        return False

    return name.endswith(SECRET_SUFFIXES)


def text(value: str, secret_keys: list[str], secret_headers: list[str] = DEFAULT_REDACT_HEADERS) -> str:
    masked = BEARER.sub(rf"\1\2{REDACTED}", value)
    masked = OAUTH_CODE_PARAM.sub(rf"\1{REDACTED}", masked)
    masked = _header_pattern(tuple(name.lower() for name in secret_headers)).sub(rf"\1{REDACTED}", masked)

    return _masked_assignments(masked, _names(tuple(secret_keys)))


def message(value: str, secret_keys: list[str]) -> str:
    masked = SQL_PARAMETERS.sub(f"[parameters: {REDACTED}]", value)
    masked = INVALID_INPUT.sub(rf"\1 {REDACTED}", masked)
    masked = SQL_DETAIL.sub(rf"\1 {REDACTED}", masked)
    masked = SQL_KEY_VALUES.sub(rf"\1({REDACTED})", masked)
    masked = text(masked, secret_keys)
    masked = EMAIL.sub(EMAILS, masked)

    return _masked_digits(_masked_credentials(masked))


def path(value: str) -> str:
    return "/".join(_path_segment(segment) for segment in value.split("/"))


def _path_segment(segment: str) -> str:
    decoded = unquote(segment)

    if EMAIL.search(decoded):
        return EMAILS

    if TOKEN.match(segment):
        return TOKENS

    return DIGITS if has_many_digits(segment) else segment


def has_many_digits(value: str) -> bool:
    return _digits(value) >= DIGIT_LIMIT


def snake(name: str) -> str:
    return CAMEL_BOUNDARY.sub("_", name).replace("-", "_").lower()


@functools.cache
def _names(keys: tuple[str, ...]) -> frozenset[str]:
    return frozenset(snake(key) for key in keys)


@functools.cache
def _header_pattern(names: tuple[str, ...]) -> re.Pattern:
    alternatives = "|".join(re.escape(name) for name in names)

    return re.compile(rf"(?<![\w-])((?:{alternatives})\s*[:=]\s*)[^\n]+", re.IGNORECASE)


def _masked_assignments(value: str, names: frozenset[str]) -> str:
    parts = []
    position = 0

    while assignment := ASSIGNMENT.search(value, position):
        end = _value_end(value, assignment.end()) if is_secret(assignment.group(1), names) else None
        parts.append(value[position : assignment.end()])
        position = assignment.end()

        if end is not None:
            parts.append(REDACTED)
            position = end

    parts.append(value[position:])

    return "".join(parts)


def _value_end(value: str, start: int) -> int | None:
    if start < len(value) and value[start] in CLOSING:
        return _closing_end(value, start)

    scalar = SCALAR.match(value, start)

    return scalar.end() if scalar else None


def _closing_end(value: str, start: int) -> int:
    expected = []
    quoted = False
    escaped = False

    for index in range(start, len(value)):
        char = value[index]

        if quoted:
            quoted = escaped or char != '"'
            escaped = not escaped and char == "\\"
        elif char == '"':
            quoted = True
        elif char in CLOSING:
            expected.append(CLOSING[char])
        elif char == expected[-1]:
            expected.pop()
            if not expected:
                return index + 1

    return len(value)


def truncate(body: bytes, limit: int) -> tuple[str, bool]:
    if len(body) <= limit:
        return body.decode("utf-8", errors="replace"), False

    return body[:limit].decode("utf-8", errors="replace"), True


def bindings(sql: str, params, secret_keys: list[str]):
    names = _names(tuple(secret_keys))

    if not any(is_secret(name, names) for name in re.findall(r"\w+", sql)):
        return params

    columns = _bound_columns(sql)

    def masked(key, value):
        column = columns.get(key)
        return value if column is not None and not is_secret(column, names) else REDACTED

    if isinstance(params, dict):
        return {key: masked(key, value) for key, value in params.items()}

    if isinstance(params, (list, tuple)) and params and isinstance(params[0], (list, tuple, dict)):
        return [bindings(sql, row, secret_keys) for row in params]

    if isinstance(params, (list, tuple)):
        return [masked(index, value) for index, value in enumerate(params)]

    return REDACTED


def _bound_columns(sql: str) -> dict:
    keys = {
        match.start(): _placeholder_key(match.group(), ordinal)
        for ordinal, match in enumerate(PLACEHOLDER.finditer(sql))
    }
    columns, values_span = _inserted_columns(sql, keys)

    for start, key in keys.items():
        if values_span[0] <= start < values_span[1]:
            continue

        compared = COMPARED_COLUMN.search(sql[max(0, start - COMPARISON_WINDOW) : start])

        if compared:
            columns[key] = compared.group(1)

    return columns


def _inserted_columns(sql: str, keys: dict) -> tuple[dict, tuple[int, int]]:
    insert = INSERT_COLUMNS.search(sql)

    if insert is None:
        return {}, (0, 0)

    names = [name.strip().strip('"`') for name in insert.group(1).split(",")]
    tuples, end = _values_tuples(sql, insert.end())
    columns = {}

    for items in tuples:
        for position, (start, stop) in enumerate(items):
            item = sql[start:stop].strip()
            placeholder = PLACEHOLDER.fullmatch(item)

            if placeholder and position < len(names):
                columns[keys[start + sql[start:stop].index(item)]] = names[position]

    return columns, (insert.end(), end)


def _values_tuples(sql: str, start: int) -> tuple[list[list[tuple[int, int]]], int]:
    tuples: list[list[tuple[int, int]]] = []
    items: list[tuple[int, int]] = []
    depth = 0
    item_start = start

    for index in range(start, len(sql)):
        char = sql[index]

        if char == "(":
            depth += 1
            if depth == 1:
                items, item_start = [], index + 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                tuples.append([*items, (item_start, index)])
        elif char == "," and depth == 1:
            items.append((item_start, index))
            item_start = index + 1
        elif depth == 0 and not char.isspace() and char != ",":
            return tuples, index

    return tuples, len(sql)


def _placeholder_key(token: str, ordinal: int):
    if token.startswith("$"):
        return int(token[1:]) - 1

    if token.startswith(":"):
        return token[1:]

    return ordinal


HTTP_SECRET_FIELDS = ("apikey", "code_verifier", "device_code", "client_assertion", "assertion")

SIGNED_URL_PREFIXES = ("x-amz-", "x-goog-")

HTTP_SECRET_HEADERS = ("openai-organization", "openai-project", "x-goog-api-key", "x-goog-user-project")

OAUTH_CODE = "code"

OAUTH_GRANT = "grant_type"

FORM_MEDIA_TYPE = "application/x-www-form-urlencoded"


def http_keys(secret_keys: list[str]) -> list[str]:
    return [*secret_keys, *HTTP_SECRET_FIELDS]


def is_http_secret(name: str, secret_keys: list[str]) -> bool:
    return name.lower().startswith(SIGNED_URL_PREFIXES) or is_secret(name, _names(tuple(secret_keys)))


def http_headers(raw: dict, secret_names: list[str]) -> dict:
    return headers(raw, [*secret_names, *HTTP_SECRET_HEADERS])


def http_query(query: str, secret_keys: list[str]) -> str:
    keys = [*http_keys(secret_keys), OAUTH_CODE]
    pairs = parse_qsl(query, keep_blank_values=True)

    return urlencode(
        [(name, REDACTED if is_http_secret(name, keys) else sensitive_string(value) or value) for name, value in pairs],
        safe="[]",
    )


def http_url(url: str, secret_keys: list[str]) -> str:
    parts = urlsplit(url)
    host = parts.hostname or ""
    netloc = f"{host}:{parts.port}" if parts.port else host

    return urlunsplit((parts.scheme, netloc, parts.path, http_query(parts.query, secret_keys), ""))


def is_form(content_type: str | None) -> bool:
    return (content_type or "").split(";")[0].strip().lower() == FORM_MEDIA_TYPE


def http_body(content: str, content_type: str | None, secret_keys: list[str]):
    if is_form(content_type):
        return http_query(content, secret_keys)

    keys = http_keys(secret_keys)
    if OAUTH_GRANT in content:
        keys = [*keys, OAUTH_CODE]

    return decoded(content, keys)
