import json
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo


from fastapi_startkit_lens import EntryType
from fastapi_startkit_lens.console.commands import PruneCommand
from fastapi_startkit_lens.storage import (
    EntryModel,
    database_entries_repository,
    exception_groups,
    prune_schedule,
)
from fastapi_startkit_lens.storage.prune_schedule import Frequency
from tests.test_lens_package import LensTestCase

SUNDAY_THREE_AM = datetime(2026, 10, 18, 3, 0, tzinfo=UTC)


async def _seed(entry_type: str, created_at: datetime, family_hash: str | None = None) -> str:
    entry_uuid = str(uuid.uuid4())
    await EntryModel.insert(
        {
            "uuid": entry_uuid,
            "type": entry_type,
            "family_hash": family_hash,
            "content": json.dumps({"method": "GET", "path": "/a", "status_code": 200}),
            "tags": json.dumps([]),
            "created_at": created_at,
            "updated_at": created_at,
        }
    )
    return entry_uuid


async def _seed_request(created_at: datetime) -> str:
    return await _seed(EntryType.REQUEST, created_at)


async def _remaining() -> set[str]:
    return {entry.uuid for entry in await EntryModel.all()}


class TestScheduledPrune(LensTestCase):
    async def test_the_saved_retention_decides_what_is_removed(self) -> None:
        await prune_schedule.save(True, 48, Frequency.HOURLY, False)
        kept = await _seed_request(SUNDAY_THREE_AM - timedelta(hours=30))
        await _seed_request(SUNDAY_THREE_AM - timedelta(hours=50))

        removed = await prune_schedule.run_scheduled(SUNDAY_THREE_AM)

        assert removed == 1
        assert await _remaining() == {kept}

    async def test_a_daily_schedule_only_prunes_at_three_utc(self) -> None:
        await prune_schedule.save(True, 24, Frequency.DAILY, False)
        await prune_schedule.run_scheduled(SUNDAY_THREE_AM - timedelta(days=1))
        await _seed_request(SUNDAY_THREE_AM - timedelta(hours=30))

        assert await prune_schedule.run_scheduled(SUNDAY_THREE_AM - timedelta(hours=1)) is None
        assert await EntryModel.count() == 1

        assert await prune_schedule.run_scheduled(SUNDAY_THREE_AM) == 1

    async def test_a_weekly_schedule_only_prunes_on_sunday_at_three_utc(self) -> None:
        await prune_schedule.save(True, 24, Frequency.WEEKLY, False)
        await prune_schedule.run_scheduled(SUNDAY_THREE_AM - timedelta(days=7))
        await _seed_request(SUNDAY_THREE_AM - timedelta(days=3))

        assert await prune_schedule.run_scheduled(SUNDAY_THREE_AM - timedelta(days=1)) is None
        assert await EntryModel.count() == 1

        assert await prune_schedule.run_scheduled(SUNDAY_THREE_AM) == 1

    async def test_a_missed_daily_slot_is_caught_up_once(self) -> None:
        await prune_schedule.save(True, 24, Frequency.DAILY, False)
        await prune_schedule.run_scheduled(SUNDAY_THREE_AM - timedelta(days=1))
        await _seed_request(SUNDAY_THREE_AM - timedelta(hours=30))

        assert await prune_schedule.run_scheduled(SUNDAY_THREE_AM + timedelta(hours=2)) == 1

        await _seed_request(SUNDAY_THREE_AM - timedelta(hours=30))
        assert await prune_schedule.run_scheduled(SUNDAY_THREE_AM + timedelta(hours=3)) is None
        assert await EntryModel.count() == 1

    async def test_a_second_run_in_the_same_slot_does_nothing(self) -> None:
        await prune_schedule.run_scheduled(SUNDAY_THREE_AM)
        await _seed_request(SUNDAY_THREE_AM - timedelta(days=3))

        assert await prune_schedule.run_scheduled(SUNDAY_THREE_AM + timedelta(minutes=40)) is None
        assert await EntryModel.count() == 1

        assert await prune_schedule.run_scheduled(SUNDAY_THREE_AM + timedelta(hours=1)) == 1

    async def test_a_failed_run_releases_its_slot_for_the_retry(self) -> None:
        await _seed_request(SUNDAY_THREE_AM - timedelta(days=3))

        with patch.object(prune_schedule, "prune", side_effect=RuntimeError("database went away")):
            with self.assertRaises(RuntimeError):
                await prune_schedule.run_scheduled(SUNDAY_THREE_AM)

        assert (await prune_schedule.current()).last_run_at is None
        assert await prune_schedule.run_scheduled(SUNDAY_THREE_AM) == 1

    async def test_saving_and_recording_runs_keep_a_single_settings_row(self) -> None:
        await prune_schedule.save(True, 48, Frequency.DAILY, False)
        await prune_schedule.prune(48, keep_exceptions=False, now=SUNDAY_THREE_AM)
        await prune_schedule.save(True, 24, Frequency.WEEKLY, True)

        assert await prune_schedule.PruneSettingsModel.count() == 1
        assert await prune_schedule.current() == prune_schedule.PruneSchedule(
            True, 24, Frequency.WEEKLY, True, last_run_at=SUNDAY_THREE_AM, last_removed=0
        )

    async def test_large_prunes_delete_in_bounded_chunks(self) -> None:
        kept = await _seed_request(SUNDAY_THREE_AM - timedelta(hours=1))
        for _ in range(5):
            await _seed_request(SUNDAY_THREE_AM - timedelta(days=3))

        with patch.object(database_entries_repository, "PRUNE_CHUNK_SIZE", 2):
            removed = await prune_schedule.prune(24, keep_exceptions=False, now=SUNDAY_THREE_AM)

        assert removed == 5
        assert await _remaining() == {kept}

    async def test_a_disabled_schedule_never_prunes(self) -> None:
        await prune_schedule.save(False, 24, Frequency.HOURLY, False)
        await _seed_request(SUNDAY_THREE_AM - timedelta(days=3))

        assert await prune_schedule.run_scheduled(SUNDAY_THREE_AM) is None
        assert await EntryModel.count() == 1

    async def test_each_run_records_its_time_and_removed_count(self) -> None:
        await _seed_request(SUNDAY_THREE_AM - timedelta(days=3))
        await _seed_request(SUNDAY_THREE_AM - timedelta(days=2))

        await prune_schedule.run_scheduled(SUNDAY_THREE_AM)

        schedule = await prune_schedule.current()
        assert schedule.last_removed == 2
        assert schedule.last_run_at == SUNDAY_THREE_AM

    async def test_the_next_run_follows_the_frequency(self) -> None:
        moment = SUNDAY_THREE_AM + timedelta(minutes=10)
        hourly = prune_schedule.PruneSchedule(True, 24, Frequency.HOURLY, False)
        daily = prune_schedule.PruneSchedule(True, 24, Frequency.DAILY, False)
        weekly = prune_schedule.PruneSchedule(True, 24, Frequency.WEEKLY, False)
        disabled = prune_schedule.PruneSchedule(False, 24, Frequency.HOURLY, False)

        assert hourly.next_run(moment) == SUNDAY_THREE_AM + timedelta(hours=1)
        assert daily.next_run(moment) == SUNDAY_THREE_AM + timedelta(days=1)
        assert weekly.next_run(moment) == SUNDAY_THREE_AM + timedelta(days=7)
        assert disabled.next_run(moment) is None

    async def test_the_next_weekly_run_stays_on_sunday_utc_whatever_the_viewer_zone(self) -> None:
        saturday_evening_in_vancouver = datetime(2026, 10, 10, 19, 30, tzinfo=ZoneInfo("America/Vancouver"))
        weekly = prune_schedule.PruneSchedule(True, 24, Frequency.WEEKLY, False)

        next_run = weekly.next_run(saturday_evening_in_vancouver)

        assert next_run == datetime(2026, 10, 11, 3, 0, tzinfo=UTC)
        assert weekly.describe(saturday_evening_in_vancouver)["next_run_at"] == "2026-10-11T03:00:00+00:00"

    async def test_the_schedule_describes_its_command_and_cron(self) -> None:
        schedule = prune_schedule.PruneSchedule(True, 48, Frequency.DAILY, True)

        assert (schedule.command, schedule.cron) == ("lens:prune --hours=48 --keep-exceptions", "0 3 * * *")
        assert prune_schedule.PruneSchedule(True, 24, Frequency.WEEKLY, False).command == "lens:prune --hours=24"


class TestKeepingUnresolvedExceptions(LensTestCase):
    async def test_old_exceptions_stay_until_their_group_is_resolved(self) -> None:
        old = SUNDAY_THREE_AM - timedelta(days=3)
        unresolved = await _seed(EntryType.EXCEPTION, old, "unresolved-family")
        ungrouped = await _seed(EntryType.EXCEPTION, old)
        resolved = await _seed(EntryType.EXCEPTION, old, "resolved-family")
        ignored = await _seed(EntryType.EXCEPTION, old, "ignored-family")
        regressed = await _seed(EntryType.EXCEPTION, old, "regressed-family")
        regression = await _seed(EntryType.EXCEPTION, SUNDAY_THREE_AM - timedelta(hours=1), "regressed-family")
        await _seed_request(old)
        await exception_groups.resolve("resolved-family", None, old + timedelta(hours=1))
        await exception_groups.ignore("ignored-family", None, old + timedelta(hours=1))
        await exception_groups.resolve("regressed-family", None, old + timedelta(hours=1))

        removed = await prune_schedule.prune(24, keep_exceptions=True, now=SUNDAY_THREE_AM)

        assert removed == 3
        assert await _remaining() == {unresolved, ignored, regressed, regression}
        assert resolved not in await _remaining() and ungrouped not in await _remaining()

    async def test_without_the_flag_old_exceptions_are_pruned_too(self) -> None:
        old = SUNDAY_THREE_AM - timedelta(days=3)
        await _seed(EntryType.EXCEPTION, old, "unresolved-family")

        assert await prune_schedule.prune(24, keep_exceptions=False, now=SUNDAY_THREE_AM) == 1
        assert await EntryModel.count() == 0


class TestPruneCommand(LensTestCase):
    async def _run(self, hours: str | None, keep_exceptions: bool) -> list[str]:
        options = {"hours": hours, "keep-exceptions": keep_exceptions}
        with (
            patch.object(PruneCommand, "option", side_effect=options.get),
            patch.object(PruneCommand, "line") as line,
        ):
            await PruneCommand().handle_async()
        return [call.args[0] for call in line.call_args_list]

    async def test_the_command_honours_hours_and_keep_exceptions(self) -> None:
        now = datetime.now(UTC)
        kept_exception = await _seed(EntryType.EXCEPTION, now - timedelta(hours=60), "open-family")
        recent = await _seed_request(now - timedelta(hours=30))
        await _seed_request(now - timedelta(hours=60))

        output = await self._run("48", True)

        assert output == ["Pruned <info>1</info> Lens entry older than 48h, keeping unresolved exceptions."]
        assert await _remaining() == {kept_exception, recent}
        assert (await prune_schedule.current()).last_removed == 1
