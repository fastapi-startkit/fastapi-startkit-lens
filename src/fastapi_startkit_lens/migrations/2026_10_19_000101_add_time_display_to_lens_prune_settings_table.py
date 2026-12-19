from fastapi_startkit.masoniteorm.migrations import Migration


class AddTimeDisplayToLensPruneSettingsTable(Migration):
    async def up(self):
        async with await self.schema.table("lens_prune_settings") as table:
            table.string("timezone").default("browser")
            table.enum("clock", ["12h", "24h"]).default("24h")

    async def down(self):
        async with await self.schema.table("lens_prune_settings") as table:
            table.drop_column("clock")
            table.drop_column("timezone")
