import hashlib
import re
from itertools import count

QUOTED = r"'(?:[^']|'')*'"

LITERALS = re.compile(
    r"(?P<comment>--[^\n]*|/\*[\s\S]*?\*/)"
    rf"|(?P<json_key>(?:(?<=->)|(?<=->>))\s*{QUOTED})"
    rf"|(?P<identifier>\"(?:[^\"]|\"\")*\")"
    rf"|(?<!\w)[EeBbXx]?{QUOTED}|{QUOTED}"
    r"|\$\d+|%\(\w+\)s|%s|(?<![:\w]):\w+|\?"
    r"|(?<![\w.$])-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?\b"
)

PLACEHOLDER_ROW = r"\(\s*\?(?:\s*,\s*\?)*\s*\)"

IN_LIST = re.compile(rf"\b(IN)\s*{PLACEHOLDER_ROW}", re.IGNORECASE)

VALUE_ROWS = re.compile(rf"\b(VALUES\s*)({PLACEHOLDER_ROW})(?:\s*,\s*{PLACEHOLDER_ROW})+", re.IGNORECASE)

WHITESPACE = re.compile(r"\s+")

SHAPE_PLACEHOLDERS = re.compile(rf"(?P<kept>\"(?:[^\"]|\"\")*\"|{QUOTED})|\?")

FIRST_WORD = re.compile(r"[A-Za-z]+")


def normalize(sql: str) -> str:
    shape = LITERALS.sub(_placeholder, sql)
    shape = IN_LIST.sub(r"\1 (?)", shape)
    shape = VALUE_ROWS.sub(r"\1\2", shape)

    return WHITESPACE.sub(" ", shape).strip()


def numbered(shape: str) -> str:
    positions = count(1)

    return SHAPE_PLACEHOLDERS.sub(lambda match: match.group("kept") or f"${next(positions)}", shape)


def verb(sql: str) -> str | None:
    word = FIRST_WORD.search(normalize(sql))

    return word.group(0).upper() if word else None


def family_hash(sql: str) -> str:
    return hashlib.sha1(normalize(sql).encode()).hexdigest()


def _placeholder(match: re.Match) -> str:
    if match.group("comment"):
        return " "

    if match.group("json_key") or match.group("identifier"):
        return match.group(0)

    return "?"
