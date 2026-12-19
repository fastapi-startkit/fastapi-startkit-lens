from fastapi_startkit.masoniteorm.migrations import Migration


class CreateLensPruneSettingsTable(Migration):
    async def up(self):
        async with await self.schema.create("lens_prune_settings") as table:
            table.increments("id")
            table.boolean("singleton").default(True).unique()
            table.boolean("enabled").default(True)
            table.integer("hours")
            table.enum("frequency", ["hourly", "daily", "weekly"]).default("hourly")
            table.boolean("keep_exceptions").default(False)
            table.datetime("last_run_at").nullable()
            table.integer("last_removed").nullable()
            table.timestamps()

    async def down(self):
        await self.schema.drop("lens_prune_settings")
