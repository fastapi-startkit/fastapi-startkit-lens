from fastapi_startkit.masoniteorm.migrations import Migration

from fastapi_startkit_lens.storage.prune_schedule import PruneSettingsModel

SEVEN_DAYS_IN_HOURS = 168


class CapLensPruneHoursAtSevenDays(Migration):
    async def up(self):
        await PruneSettingsModel.where("hours", ">", SEVEN_DAYS_IN_HOURS).update({"hours": SEVEN_DAYS_IN_HOURS})

    async def down(self):
        pass
