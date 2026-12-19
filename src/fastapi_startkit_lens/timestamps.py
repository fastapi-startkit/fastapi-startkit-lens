from datetime import UTC, datetime


def to_utc(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def iso(moment: datetime | str | None, timespec: str = "auto") -> str | None:
    if moment is None:
        return None

    if isinstance(moment, str):
        moment = datetime.fromisoformat(moment)

    return to_utc(moment).isoformat(timespec=timespec)
