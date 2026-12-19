from fastapi_startkit_lens.storage import prune_schedule
from fastapi_startkit_lens.storage.prune_schedule import PruneSettingsModel
from tests.migration_helpers import _migration_class

CAP_MIGRATION = "2026_11_29_000101_cap_lens_prune_hours_at_seven_days"


async def _saved_hours() -> int:
    return int((await PruneSettingsModel.order_by("id").first()).hours)


async def _run_cap(manager) -> None:
    await _migration_class(CAP_MIGRATION)(connection="default", schema=manager.get_schema_builder()).up()


class TestCapLensPruneHours:
    async def test_a_saved_thirty_day_retention_is_lowered_to_seven_days(self, migrated_db) -> None:
        await prune_schedule.upsert({"hours": 720})

        await _run_cap(migrated_db)

        assert await _saved_hours() == 168

    async def test_a_retention_within_seven_days_is_kept(self, migrated_db) -> None:
        await prune_schedule.upsert({"hours": 48})

        await _run_cap(migrated_db)

        assert await _saved_hours() == 48
