from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Literal

from fastapi_startkit.masoniteorm import Model

from fastapi_startkit_lens.config import LensConfig
from fastapi_startkit_lens.lens import Lens
from fastapi_startkit_lens.timestamps import iso, to_utc

RetentionHours = Literal[24, 48, 168]

SCHEDULED_HOUR = 3

SUNDAY = 6


class Frequency(StrEnum):
    HOURLY = "hourly"
    DAILY = "daily"
    WEEKLY = "weekly"


CRONS = {
    Frequency.HOURLY: "0 * * * *",
    Frequency.DAILY: f"0 {SCHEDULED_HOUR} * * *",
    Frequency.WEEKLY: f"0 {SCHEDULED_HOUR} * * 0",
}

PERIODS = {
    Frequency.HOURLY: timedelta(hours=1),
    Frequency.DAILY: timedelta(days=1),
    Frequency.WEEKLY: timedelta(days=7),
}

UPSERT = """
    insert into lens_prune_settings (singleton, {columns}, created_at, updated_at)
    values (true, {placeholders}, ?, ?)
    on conflict (singleton) {on_conflict}
"""

CLAIM_SLOT = """
    update lens_prune_settings
    set last_run_at = ?
    where singleton and (last_run_at is null or last_run_at < ?)
    returning id
"""

RELEASE_SLOT = """
    update lens_prune_settings
    set last_run_at = ?
    where singleton and last_run_at = ?
"""


class PruneSettingsModel(Model):
    __table__ = "lens_prune_settings"
    __timestamps__ = ["created_at", "updated_at"]

    id: int
    enabled: bool
    hours: int
    frequency: str
    keep_exceptions: bool
    timezone: str
    clock: str


@dataclass(frozen=True)
class PruneSchedule:
    enabled: bool
    hours: int
    frequency: Frequency
    keep_exceptions: bool
    last_run_at: datetime | None = None
    last_removed: int | None = None

    @property
    def command(self) -> str:
        keep = " --keep-exceptions" if self.keep_exceptions else ""
        return f"lens:prune --hours={self.hours}{keep}"

    @property
    def cron(self) -> str:
        return CRONS[self.frequency]

    def latest_slot(self, moment: datetime) -> datetime:
        hour = to_utc(moment).replace(minute=0, second=0, microsecond=0)
        if self.frequency == Frequency.HOURLY:
            return hour

        slot = hour.replace(hour=SCHEDULED_HOUR)
        if slot > hour:
            slot -= timedelta(days=1)
        if self.frequency == Frequency.WEEKLY:
            slot -= timedelta(days=(slot.weekday() - SUNDAY) % 7)
        return slot

    def next_run(self, moment: datetime) -> datetime | None:
        if not self.enabled:
            return None

        return self.latest_slot(moment) + PERIODS[self.frequency]

    def describe(self, moment: datetime) -> dict:
        return {
            **asdict(self),
            "frequency": str(self.frequency),
            "last_run_at": iso(self.last_run_at),
            "next_run_at": iso(self.next_run(moment)),
            "command": self.command,
            "cron": self.cron,
        }


def defaults() -> PruneSchedule:
    return PruneSchedule(
        enabled=True, hours=LensConfig().prune_hours, frequency=Frequency.HOURLY, keep_exceptions=False
    )


async def current() -> PruneSchedule:
    with Lens.without_recording():
        row = await PruneSettingsModel.order_by("id").first()

    if row is None:
        return defaults()

    return PruneSchedule(
        enabled=bool(row.enabled),
        hours=int(row.hours),
        frequency=Frequency(row.frequency),
        keep_exceptions=bool(row.keep_exceptions),
        last_run_at=to_utc(row.last_run_at) if row.last_run_at else None,
        last_removed=None if row.last_removed is None else int(row.last_removed),
    )


def schedule_values(enabled: bool, hours: int, frequency: Frequency, keep_exceptions: bool) -> dict:
    return {"enabled": enabled, "hours": hours, "frequency": str(frequency), "keep_exceptions": keep_exceptions}


async def save(enabled: bool, hours: int, frequency: Frequency, keep_exceptions: bool) -> PruneSchedule:
    await upsert(schedule_values(enabled, hours, frequency, keep_exceptions))
    return await current()


async def prune(hours: int, keep_exceptions: bool, now: datetime | None = None) -> int:
    from fastapi_startkit_lens.lens_service_provider import repository

    moment = to_utc(now or datetime.now(UTC))
    removed = await repository().prune(moment - timedelta(hours=hours), keep_unresolved_exceptions=keep_exceptions)
    await upsert({"last_run_at": moment, "last_removed": removed})
    return removed


async def run_scheduled(now: datetime | None = None) -> int | None:
    moment = to_utc(now or datetime.now(UTC))
    schedule = await current()

    if not schedule.enabled:
        return None

    slot = schedule.latest_slot(moment)
    if not await _claim(slot):
        return None

    try:
        return await prune(schedule.hours, schedule.keep_exceptions, moment)
    except Exception:
        await _release(slot, schedule.last_run_at)
        raise


async def _claim(slot: datetime) -> bool:
    await upsert({})

    with Lens.without_recording():
        claimed = await _connection().select_one(CLAIM_SLOT, [slot, slot])

    return claimed is not None


async def _release(slot: datetime, previous: datetime | None) -> None:
    with Lens.without_recording():
        await _connection().statement(RELEASE_SLOT, [previous, slot])


async def upsert(values: dict) -> None:
    fallback = defaults()
    row = {
        "enabled": fallback.enabled,
        "hours": fallback.hours,
        "frequency": str(fallback.frequency),
        "keep_exceptions": fallback.keep_exceptions,
        **values,
    }
    assignments = ", ".join(f"{column} = excluded.{column}" for column in [*values, "updated_at"])
    query = UPSERT.format(
        columns=", ".join(row),
        placeholders=", ".join("?" for _ in row),
        on_conflict=f"do update set {assignments}" if values else "do nothing",
    )
    moment = datetime.now(UTC)

    with Lens.without_recording():
        await _connection().statement(query, [*row.values(), moment, moment])


def _connection():
    return Model.db_manager.connection(None)
