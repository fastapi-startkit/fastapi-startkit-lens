from fastapi_startkit.masoniteorm.migrations import Migration

INDEXES = {
    "lens_entries_type_created_at_covering_index": (
        "(type, created_at) include (family_hash, batch_id, duration_ms)"
    ),
    "lens_entries_type_family_hash_created_at_index": (
        "(type, family_hash, created_at) include (batch_id, duration_ms)"
    ),
}

INVALID_INDEX = """
    select 1
    from pg_index
    join pg_class on pg_class.oid = pg_index.indexrelid
    where pg_class.relname = '{name}' and not pg_index.indisvalid
"""


class AddDurationMsToLensEntriesTable(Migration):
    async def up(self):
        await self._outside_transaction(
            "alter table lens_entries add column if not exists duration_ms double precision"
        )

        for name, columns in INDEXES.items():
            await self._drop_if_invalid(name)
            await self._outside_transaction(
                f"create index concurrently if not exists {name} on lens_entries {columns}"
            )

    async def down(self):
        for name in INDEXES:
            await self._outside_transaction(f"drop index concurrently if exists {name}")

        await self._outside_transaction("alter table lens_entries drop column if exists duration_ms")

    async def _drop_if_invalid(self, name: str) -> None:
        if await self._is_invalid(name):
            await self._outside_transaction(f"drop index concurrently if exists {name}")

    async def _is_invalid(self, name: str) -> bool:
        if self._dry():
            return False

        async with self.schema.get_connection().engine.connect() as connection:
            result = await connection.exec_driver_sql(INVALID_INDEX.format(name=name))
            return result.first() is not None

    async def _outside_transaction(self, sql: str) -> None:
        if self._dry():
            return

        async with self.schema.get_connection().engine.connect() as connection:
            autocommit = await connection.execution_options(isolation_level="AUTOCOMMIT")
            await autocommit.exec_driver_sql(sql)

    def _dry(self) -> bool:
        return getattr(self.schema, "_dry", False)
