from fastapi_startkit.masoniteorm.migrations import Migration


class AddIgnoredAtToLensExceptionGroupsTable(Migration):
    async def up(self):
        async with await self.schema.table("lens_exception_groups") as table:
            table.datetime("ignored_at", nullable=True)
            table.integer("ignored_by_user_id").nullable()

    async def down(self):
        async with await self.schema.table("lens_exception_groups") as table:
            table.drop_column("ignored_at")
            table.drop_column("ignored_by_user_id")
