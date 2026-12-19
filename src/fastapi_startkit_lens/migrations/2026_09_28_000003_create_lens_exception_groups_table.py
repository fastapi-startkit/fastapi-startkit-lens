from fastapi_startkit.masoniteorm.migrations import Migration


class CreateLensExceptionGroupsTable(Migration):

    async def up(self):
        async with await self.schema.create("lens_exception_groups") as table:
            table.string("family_hash").primary()
            table.datetime("resolved_at", nullable=True)
            table.integer("resolved_by_user_id").nullable()

            table.timestamps()

        async with await self.schema.table("lens_entries") as table:
            table.index(["family_hash", "created_at"])

    async def down(self):
        async with await self.schema.table("lens_entries") as table:
            table.drop_index("lens_entries_family_hash_created_at_index")

        await self.schema.drop("lens_exception_groups")
