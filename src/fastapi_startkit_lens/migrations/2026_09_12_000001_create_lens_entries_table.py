from fastapi_startkit.masoniteorm.migrations import Migration


class CreateLensEntriesTable(Migration):

    async def up(self):
        async with await self.schema.create("lens_entries") as table:
            table.increments("id")

            table.uuid("uuid").unique()
            table.string("batch_id").nullable()
            table.string("family_hash").nullable()
            table.string("type")
            table.json("content")
            table.json("tags").nullable()

            table.timestamps()

            table.index("type")
            table.index("batch_id")
            table.index("family_hash")
            table.index(["type", "id"])

    async def down(self):
        await self.schema.drop("lens_entries")
