from fastapi_startkit.masoniteorm.migrations import Migration


class CreateLensThresholdsTable(Migration):
    async def up(self):
        async with await self.schema.create("lens_thresholds") as table:
            table.increments("id")
            table.enum("metric", ["query_ms", "request_p95_ms", "error_rate", "failed_jobs"])
            table.double("value")
            table.integer("created_by").nullable()
            table.datetime("created_at", now=True)

    async def down(self):
        await self.schema.drop("lens_thresholds")
