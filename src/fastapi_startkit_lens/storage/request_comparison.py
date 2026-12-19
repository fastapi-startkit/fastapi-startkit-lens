import re
from collections import defaultdict
from dataclasses import dataclass, field

SIMILAR_MS = 5.0

SIMILAR_RATIO = 0.1

DATABASE_SHARE = 0.5

SQL_PREVIEW_CHARS = 80


@dataclass
class Family:
    count: int = 0
    duration_ms: float = 0.0
    sql: str = ""


@dataclass(frozen=True)
class Profile:
    duration_ms: float
    families: dict[str, Family] = field(default_factory=dict)

    @property
    def database_ms(self) -> float:
        return sum(family.duration_ms for family in self.families.values())

    @property
    def query_count(self) -> int:
        return sum(family.count for family in self.families.values())


def compare(model, queries: list[dict], sibling: dict, sibling_queries: list[dict]) -> dict:
    sibling_content = sibling["content"]
    current = profile(_number(model.payload().get("duration_ms")), queries)
    compared = profile(_number(sibling_content.get("duration_ms")), sibling_queries)

    return {
        "uuid": str(sibling["uuid"]),
        "status_code": sibling_content.get("status_code"),
        "duration_ms": round(compared.duration_ms, 2),
        "database_ms": round(compared.database_ms, 2),
        "created_at": str(sibling["created_at"]),
        "seconds_apart": round((sibling["created_at"] - model.created_at).total_seconds()),
        "queries": deltas(current, compared),
        "explanation": explain(current, compared),
    }


def profile(duration_ms: float, queries: list[dict]) -> Profile:
    families: dict[str, Family] = defaultdict(Family)

    for query in queries:
        family = families[query.get("family_hash") or query.get("sql") or ""]
        family.count += 1
        family.duration_ms += _number(query.get("duration_ms"))
        family.sql = family.sql or str(query.get("sql") or "")

    return Profile(duration_ms, dict(families))


def deltas(current: Profile, compared: Profile) -> list[dict]:
    hashes = current.families.keys() | compared.families.keys()
    rows = [
        {
            "family_hash": family_hash,
            "duration_ms": round(_family(current, family_hash).duration_ms, 2),
            "compared_ms": round(_family(compared, family_hash).duration_ms, 2),
        }
        for family_hash in hashes
    ]

    return sorted(rows, key=lambda row: (-abs(row["duration_ms"] - row["compared_ms"]), row["family_hash"]))


def explain(current: Profile, compared: Profile) -> str:
    difference = current.duration_ms - compared.duration_ms

    if abs(difference) < max(SIMILAR_MS, compared.duration_ms * SIMILAR_RATIO):
        return "Both requests took about the same time."

    direction = "slower" if difference > 0 else "faster"
    headline = f"This request was {_ms(abs(difference))} {direction}."
    database_difference = current.database_ms - compared.database_ms

    if abs(database_difference) < abs(difference) * DATABASE_SHARE or database_difference * difference <= 0:
        return (
            f"{headline} Database time was similar ({_ms(current.database_ms)} vs {_ms(compared.database_ms)}), "
            "so the difference was spent outside the database."
        )

    return f"{headline} {_database_reason(current, compared, difference)}"


def _database_reason(current: Profile, compared: Profile, difference: float) -> str:
    hashes = current.families.keys() | compared.families.keys()
    culprit = max(
        sorted(hashes),
        key=lambda family_hash: (
            (_family(current, family_hash).duration_ms - _family(compared, family_hash).duration_ms)
            * (1 if difference > 0 else -1)
        ),
    )
    here = _family(current, culprit)
    there = _family(compared, culprit)
    sql = _preview(here.sql or there.sql)

    if here.count != there.count:
        return f"`{sql}` ran {here.count}× here and {there.count}× in the other request ({_ms(here.duration_ms)} vs {_ms(there.duration_ms)})."

    return f"`{sql}` took {_ms(here.duration_ms)} here and {_ms(there.duration_ms)} in the other request."


def _family(profile_: Profile, family_hash: str) -> Family:
    return profile_.families.get(family_hash) or Family()


def _preview(sql: str) -> str:
    collapsed = re.sub(r"\s+", " ", sql).strip()
    return collapsed if len(collapsed) <= SQL_PREVIEW_CHARS else f"{collapsed[: SQL_PREVIEW_CHARS - 1]}…"


def _ms(value: float) -> str:
    return f"{value:.1f}ms"


def _number(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
