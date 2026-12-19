from fastapi_startkit.masoniteorm.migrations import Migration


class DropTypeCreatedAtIndexFromLensEntriesTable(Migration):
    async def up(self):
        async with await self.schema.table("lens_entries") as table:
            table.drop_index("lens_entries_type_created_at_index")

    async def down(self):
        async with await self.schema.table("lens_entries") as table:
            table.index(["type", "created_at"])
