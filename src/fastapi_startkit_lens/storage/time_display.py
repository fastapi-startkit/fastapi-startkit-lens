from dataclasses import asdict, dataclass
from enum import StrEnum
from functools import cache
from zoneinfo import available_timezones

from fastapi_startkit_lens.storage import prune_schedule
from fastapi_startkit_lens.storage.prune_schedule import PruneSettingsModel
from fastapi_startkit_lens.lens import Lens

BROWSER = "browser"


class Clock(StrEnum):
    TWELVE_HOUR = "12h"
    TWENTY_FOUR_HOUR = "24h"


@dataclass(frozen=True)
class TimeDisplay:
    timezone: str = BROWSER
    clock: Clock = Clock.TWENTY_FOUR_HOUR

    def describe(self) -> dict:
        return {**asdict(self), "clock": str(self.clock)}


@cache
def _known_timezones() -> frozenset[str]:
    return frozenset(available_timezones())


def is_timezone(name: str) -> bool:
    return name == BROWSER or name in _known_timezones()


async def current() -> TimeDisplay:
    with Lens.without_recording():
        row = await PruneSettingsModel.order_by("id").first()

    if row is None:
        return TimeDisplay()

    return TimeDisplay(timezone=row.timezone, clock=Clock(row.clock))


def display_values(timezone: str, clock: Clock) -> dict:
    return {"timezone": timezone, "clock": str(clock)}


async def save(timezone: str, clock: Clock) -> TimeDisplay:
    await prune_schedule.upsert(display_values(timezone, clock))
    return await current()
