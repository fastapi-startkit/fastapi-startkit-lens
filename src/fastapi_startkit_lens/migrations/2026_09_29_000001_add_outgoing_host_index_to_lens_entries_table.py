from fastapi_startkit.masoniteorm.migrations import Migration

INDEX = "lens_entries_outgoing_host_created_at_index"


class AddOutgoingHostIndexToLensEntriesTable(Migration):
    async def up(self):
        await self.schema.get_connection().statement(
            f"CREATE INDEX IF NOT EXISTS {INDEX} ON lens_entries ((content->>'host'), created_at) "
            "WHERE type = 'outgoing'"
        )

    async def down(self):
        await self.schema.get_connection().statement(f"DROP INDEX IF EXISTS {INDEX}")
