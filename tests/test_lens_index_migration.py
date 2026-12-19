
from tests.migration_helpers import _migration_class, _names

DROP_MIGRATION = "2026_10_01_000004_drop_type_created_at_index_from_lens_entries_table"
PLAIN_INDEX = "lens_entries_type_created_at_index"
COVERING_INDEX = "lens_entries_type_created_at_covering_index"


async def _indexes(manager) -> dict[str, str]:
    rows = await manager.connection().select(
        "select indexname, indexdef from pg_indexes where tablename = ?", ("lens_entries",)
    )

    return {row["indexname"]: row["indexdef"] for row in rows}


class TestDropTypeCreatedAtIndex:
    def test_the_migration_is_present(self) -> None:
        assert DROP_MIGRATION in _names()

    async def test_only_the_covering_index_remains(self, migrated_db) -> None:
        indexes = await _indexes(migrated_db)

        assert PLAIN_INDEX not in indexes
        assert "(type, created_at)" in indexes[COVERING_INDEX]

    async def test_it_is_reversible(self, migrated_db) -> None:
        migration = _migration_class(DROP_MIGRATION)(connection="default", schema=migrated_db.get_schema_builder())

        await migration.down()
        restored = await _indexes(migrated_db)
        await migration.up()
        dropped = await _indexes(migrated_db)

        assert restored[PLAIN_INDEX].endswith("(type, created_at)")
        assert PLAIN_INDEX not in dropped
        assert COVERING_INDEX in dropped
