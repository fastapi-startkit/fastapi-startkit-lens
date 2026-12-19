import json
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from tests.auth_helpers import UserRole
from fastapi_startkit_lens import EntryType
from fastapi_startkit_lens.storage import EntryModel, exception_groups, prune_schedule, time_display
from fastapi_startkit_lens.storage.prune_schedule import Frequency
from fastapi_startkit_lens.storage.time_display import Clock, TimeDisplay
from tests.auth_helpers import _login, _make_user
from tests.test_lens_package import LensTestCase
from tests.test_lens_prune import _seed

SETTINGS = "/lens/api/settings"

CLEAR = f"{SETTINGS}/clear"

WRITE = {"X-Requested-With": "XMLHttpRequest"}

SCHEDULE = {"enabled": True, "hours": 48, "frequency": "daily", "keep_exceptions": True}

DISPLAY = {"timezone": "America/Vancouver", "clock": "12h"}

BODY = {**SCHEDULE, **DISPLAY}


async def _seed_every_type() -> None:
    for entry_type in (
        EntryType.REQUEST,
        EntryType.JOB,
        EntryType.QUERY,
        EntryType.EXCEPTION,
        EntryType.LOG,
        EntryType.OUTGOING,
    ):
        await _seed(entry_type, datetime.now(UTC) - timedelta(hours=2))


class TestLensSettings(LensTestCase):
    async def _sign_in_as_admin(self) -> None:
        admin = await _make_user("settings-admin@example.com", UserRole.ADMIN)
        await _login(self, admin.email)

    async def test_the_settings_report_real_storage_stats(self) -> None:
        oldest = datetime.now(UTC) - timedelta(days=2)
        await _seed(EntryType.REQUEST, oldest)
        await _seed(EntryType.QUERY, datetime.now(UTC))

        stats = (await self.get(SETTINGS)).json()["stats"]

        assert stats["entries"] == 2
        assert stats["bytes"] > 0
        assert datetime.fromisoformat(stats["oldest_at"]) == oldest

    async def test_the_default_schedule_prunes_hourly_with_the_configured_retention(self) -> None:
        schedule = (await self.get(SETTINGS)).json()["schedule"]

        assert schedule["enabled"] is True
        assert (schedule["frequency"], schedule["keep_exceptions"]) == ("hourly", False)
        assert schedule["cron"] == "0 * * * *"
        assert (schedule["last_run_at"], schedule["last_removed"]) == (None, None)

    async def test_saving_the_schedule_persists_it(self) -> None:
        await self._sign_in_as_admin()
        response = await self.put(SETTINGS, json=BODY, headers=WRITE)

        response.assert_ok()
        saved = response.json()["schedule"]
        assert saved["command"] == "lens:prune --hours=48 --keep-exceptions"
        assert saved["cron"] == "0 3 * * *"
        assert datetime.fromisoformat(saved["next_run_at"]).hour == 3
        assert (await self.get(SETTINGS)).json()["schedule"] == saved
        assert await prune_schedule.current() == prune_schedule.PruneSchedule(True, 48, Frequency.DAILY, True)

    async def test_times_default_to_the_browser_zone_on_a_24_hour_clock(self) -> None:
        assert (await self.get(SETTINGS)).json()["display"] == {"timezone": "browser", "clock": "24h"}

    async def test_saving_the_time_display_persists_it(self) -> None:
        await self._sign_in_as_admin()
        response = await self.put(SETTINGS, json=BODY, headers=WRITE)

        response.assert_ok()
        assert response.json()["display"] == DISPLAY
        assert (await self.get(SETTINGS)).json()["display"] == DISPLAY
        assert await time_display.current() == TimeDisplay("America/Vancouver", Clock.TWELVE_HOUR)

    async def test_the_browser_zone_can_be_stored(self) -> None:
        await self._sign_in_as_admin()
        body = {**BODY, "timezone": "browser", "clock": "24h"}

        (await self.put(SETTINGS, json=body, headers=WRITE)).assert_ok()

        assert await time_display.current() == TimeDisplay()

    async def test_saving_the_time_display_keeps_the_last_run(self) -> None:
        await _seed(EntryType.REQUEST, datetime.now(UTC) - timedelta(days=3))
        await prune_schedule.prune(24, keep_exceptions=False)
        await self._sign_in_as_admin()

        (await self.put(SETTINGS, json=BODY, headers=WRITE)).assert_ok()

        assert (await prune_schedule.current()).last_removed == 1

    async def test_the_schedule_and_the_display_are_written_in_one_statement(self) -> None:
        await self._sign_in_as_admin()

        with patch.object(prune_schedule, "upsert", wraps=prune_schedule.upsert) as upsert:
            (await self.put(SETTINGS, json=BODY, headers=WRITE)).assert_ok()

        upsert.assert_awaited_once()
        assert set(upsert.await_args.args[0]) == {
            "enabled",
            "hours",
            "frequency",
            "keep_exceptions",
            "timezone",
            "clock",
        }

    async def test_unknown_timezones_and_clocks_are_rejected(self) -> None:
        await self._sign_in_as_admin()
        for body in (
            {**BODY, "timezone": "Mars/Olympus_Mons"},
            {**BODY, "timezone": ""},
            {**BODY, "clock": "36h"},
        ):
            (await self.put(SETTINGS, json=body, headers=WRITE)).assert_status(422)

        assert await time_display.current() == TimeDisplay()

    async def test_the_page_config_carries_the_stored_time_display(self) -> None:
        await time_display.save("Europe/Paris", Clock.TWELVE_HOUR)

        html = (await self.get("/lens")).text
        start = html.index('id="lens-config">') + len('id="lens-config">')

        config = json.loads(html[start : html.index("</script>", start)])
        assert config["display"] == {"timezone": "Europe/Paris", "clock": "12h"}

    async def test_the_last_run_is_reported_with_its_removed_count(self) -> None:
        await _seed(EntryType.REQUEST, datetime.now(UTC) - timedelta(days=3))
        await prune_schedule.prune(24, keep_exceptions=False)

        schedule = (await self.get(SETTINGS)).json()["schedule"]

        assert schedule["last_removed"] == 1
        assert schedule["last_run_at"] is not None

    async def test_unsupported_schedules_are_rejected(self) -> None:
        await self._sign_in_as_admin()
        for body in (
            {**BODY, "hours": 12},
            {**BODY, "frequency": "monthly"},
            {**BODY, "enabled": "yes"},
            {**BODY, "extra": 1},
            SCHEDULE,
        ):
            (await self.put(SETTINGS, json=body, headers=WRITE)).assert_status(422)

    async def test_saving_without_the_ajax_header_is_forbidden(self) -> None:
        await self._sign_in_as_admin()
        (await self.put(SETTINGS, json=BODY)).assert_status(403)

    async def test_only_an_owner_or_admin_can_change_the_schedule(self) -> None:
        (await self.put(SETTINGS, json=BODY, headers=WRITE)).assert_status(403)

        await _make_user("schedule-learner@example.com")
        await _login(self, "schedule-learner@example.com")
        (await self.put(SETTINGS, json=BODY, headers=WRITE)).assert_status(403)

        assert await prune_schedule.PruneSettingsModel.count() == 0

    async def test_an_admin_deletes_every_entry_after_confirming(self) -> None:
        await self._sign_in_as_admin()
        await _seed_every_type()

        assert (await self.get(SETTINGS)).json()["can_delete"] is True
        response = await self.post(CLEAR, json={"confirmation": "delete"}, headers=WRITE)

        response.assert_ok()
        assert response.json() == {"removed": 6}
        assert await EntryModel.count() == 0

    async def test_deleting_everything_also_forgets_exception_groups(self) -> None:
        await self._sign_in_as_admin()
        await _seed(EntryType.EXCEPTION, datetime.now(UTC), "settings-cleared-family")
        await exception_groups.resolve("settings-cleared-family", None)

        (await self.post(CLEAR, json={"confirmation": "delete"}, headers=WRITE)).assert_ok()

        assert await exception_groups._state("settings-cleared-family") is None

    async def test_deleting_without_typing_delete_is_refused(self) -> None:
        await self._sign_in_as_admin()
        await _seed_every_type()

        for body in ({}, {"confirmation": "DELETE"}, {"confirmation": "yes"}):
            (await self.post(CLEAR, json=body, headers=WRITE)).assert_status(422)

        assert await EntryModel.count() == 6

    async def test_deleting_without_an_owner_or_admin_is_forbidden(self) -> None:
        await _seed_every_type()

        assert (await self.get(SETTINGS)).json()["can_delete"] is False
        (await self.post(CLEAR, json={"confirmation": "delete"}, headers=WRITE)).assert_status(403)

        assert await EntryModel.count() == 6

    async def test_a_learner_cannot_delete_entries(self) -> None:
        await _make_user("settings-learner@example.com")
        await _login(self, "settings-learner@example.com")
        await _seed_every_type()

        (await self.post(CLEAR, json={"confirmation": "delete"}, headers=WRITE)).assert_status(403)

        assert await EntryModel.count() == 6
