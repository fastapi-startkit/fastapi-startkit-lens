from datetime import timedelta
from unittest.mock import patch

from tests.auth_helpers import UserRole
from fastapi_startkit_lens import EntryType
from fastapi_startkit_lens.config import LensConfig
from fastapi_startkit_lens.storage import threshold_breaches
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange
from fastapi_startkit_lens.storage.threshold_model import ThresholdModel
from tests.test_case import DatabaseTestCase
from tests.auth_helpers import _bearer, _login, _make_user
from tests.test_lens_aggregations import NOW, _insert, _job, _query
from tests.test_lens_queries import LensQueriesTestCase

THRESHOLDS = "/lens/api/thresholds"

WRITE = {"X-Requested-With": "XMLHttpRequest"}


async def _request(status_code: int, duration_ms: float, ago: timedelta) -> None:
    await _insert(EntryType.REQUEST, {"status_code": status_code, "duration_ms": duration_ms}, ago)


async def _threshold(metric: str, value: float) -> ThresholdModel:
    return await ThresholdModel.create({"metric": metric, "value": value})


async def _evaluate(metric: str, value: float, window: DashboardRange = DashboardRange.DAY) -> dict:
    [evaluated] = await threshold_breaches.evaluate([await _threshold(metric, value)], window, NOW)
    return evaluated


class TestThresholdBreaches(LensQueriesTestCase):
    async def test_every_query_slower_than_the_threshold_is_a_breach(self) -> None:
        await _query("select 1", 50)
        await _query("select 2", 150)
        await _query("select 3", 250.456)
        await _query("select 4", 900, timedelta(days=2))

        evaluated = await _evaluate("query_ms", 100)

        assert (evaluated["breaches"], evaluated["current"]) == (2, 250.46)
        assert evaluated["label"] == "Query slower than 100ms"

    async def test_several_query_thresholds_are_evaluated_together(self) -> None:
        await _query("select 1", 50)
        await _query("select 2", 150)
        await _query("select 3", 250)
        thresholds = [await _threshold("query_ms", value) for value in (100, 200, 100, 300)]

        evaluated = await threshold_breaches.evaluate(thresholds, DashboardRange.DAY, NOW)

        assert [(item["value"], item["breaches"], item["current"]) for item in evaluated] == [
            (100.0, 2, 250.0),
            (200.0, 1, 250.0),
            (100.0, 2, 250.0),
            (300.0, 0, 250.0),
        ]

    async def test_request_p95_breaches_are_counted_per_bucket(self) -> None:
        await _request(200, 900, timedelta(hours=23, minutes=30))
        await _request(200, 100, timedelta(minutes=30))
        await _request(200, 800, timedelta(minutes=20))

        evaluated = await _evaluate("request_p95_ms", 500)

        assert evaluated["breaches"] == 2
        assert evaluated["current"] > 500

    async def test_error_rate_is_the_percentage_of_server_errors(self) -> None:
        await _request(200, 10, timedelta(minutes=30))
        await _request(404, 10, timedelta(minutes=30))
        await _request(500, 10, timedelta(minutes=30))
        await _request(200, 10, timedelta(hours=12))

        evaluated = await _evaluate("error_rate", 1.5)

        assert (evaluated["breaches"], evaluated["current"]) == (1, 25.0)
        assert evaluated["label"] == "Error rate above 1.5%"

    async def test_failed_jobs_are_counted_per_bucket(self) -> None:
        for _ in range(3):
            await _job("send_email", "failed", timedelta(minutes=10))
        await _job("send_email", "failed", timedelta(hours=10))
        await _job("send_email", "processed", timedelta(hours=10))

        evaluated = await _evaluate("failed_jobs", 2)

        assert (evaluated["breaches"], evaluated["current"]) == (1, 4.0)

    async def test_a_quiet_range_has_no_breaches(self) -> None:
        evaluated = [await _evaluate(metric, 1) for metric in ("query_ms", "request_p95_ms", "error_rate")]
        failed_jobs = await _evaluate("failed_jobs", 1)

        assert [(item["breaches"], item["current"]) for item in evaluated] == [(0, None)] * 3
        assert (failed_jobs["breaches"], failed_jobs["current"]) == (0, 0.0)

    async def test_entries_outside_the_range_are_ignored(self) -> None:
        await _query("select 1", 500, timedelta(hours=2))

        evaluated = await _evaluate("query_ms", 100, DashboardRange.HOUR)

        assert (evaluated["breaches"], evaluated["current"]) == (0, None)


class TestThresholdEndpoints(LensQueriesTestCase):
    async def test_a_threshold_is_created_listed_and_deleted(self) -> None:
        created = await self.post(THRESHOLDS, json={"metric": "query_ms", "value": 100}, headers=WRITE)

        created.assert_status(201)
        threshold = created.json()
        assert threshold == {
            "id": threshold["id"],
            "metric": "query_ms",
            "value": 100.0,
            "label": "Query slower than 100ms",
            "breaches": 0,
            "current": None,
        }
        assert (await self.get(f"{THRESHOLDS}?range=7d")).json() == {"thresholds": [threshold]}

        (await self.delete(f"{THRESHOLDS}/{threshold['id']}", headers=WRITE)).assert_status(204)
        assert (await self.get(THRESHOLDS)).json() == {"thresholds": []}

    async def test_the_creator_and_a_timezone_aware_creation_time_are_recorded(self) -> None:
        admin = await _make_user("admin@example.com", UserRole.ADMIN)
        await _login(self, admin.email)

        threshold = (await self.post(THRESHOLDS, json={"metric": "failed_jobs", "value": 3}, headers=WRITE)).json()

        stored = await ThresholdModel.find(threshold["id"])
        assert stored.created_by == admin.id
        assert stored.created_at.utcoffset() is not None

    async def test_the_largest_allowed_values_are_accepted_and_labelled_plainly(self) -> None:
        for body, label in (
            ({"metric": "query_ms", "value": 3_600_000}, "Query slower than 3600000ms"),
            ({"metric": "request_p95_ms", "value": 250.5}, "Request p95 slower than 250.5ms"),
            ({"metric": "error_rate", "value": 100}, "Error rate above 100%"),
            ({"metric": "failed_jobs", "value": 100_000}, "More than 100000 failed jobs"),
        ):
            response = await self.post(THRESHOLDS, json=body, headers=WRITE)

            response.assert_status(201)
            assert response.json()["label"] == label

    async def test_invalid_thresholds_are_rejected(self) -> None:
        for body in (
            {"metric": "memory_mb", "value": 10},
            {"metric": "query_ms", "value": 0},
            {"metric": "query_ms", "value": -5},
            {"metric": "query_ms", "value": 1e300},
            {"metric": "query_ms", "value": 3_600_001},
            {"metric": "request_p95_ms", "value": "5e9"},
            {"metric": "request_p95_ms", "value": "100"},
            {"metric": "query_ms", "value": True},
            {"metric": "error_rate", "value": 101},
            {"metric": "failed_jobs", "value": 2.5},
            {"metric": "failed_jobs", "value": 100_001},
            {"metric": "query_ms", "value": None},
            {"metric": "query_ms"},
            {"metric": "query_ms", "value": 10, "created_by": 1},
        ):
            (await self.post(THRESHOLDS, json=body, headers=WRITE)).assert_status(422)

        assert await ThresholdModel.count() == 0

    async def test_writes_without_the_ajax_header_are_forbidden(self) -> None:
        threshold = await _threshold("query_ms", 100)

        (await self.post(THRESHOLDS, json={"metric": "query_ms", "value": 1})).assert_status(403)
        (await self.delete(f"{THRESHOLDS}/{threshold.id}")).assert_status(403)
        (await self.get(THRESHOLDS)).assert_ok()
        assert await ThresholdModel.count() == 1

    async def test_unknown_ranges_are_rejected(self) -> None:
        (await self.get(f"{THRESHOLDS}?range=2d")).assert_status(422)

    async def test_deleting_a_missing_threshold_is_not_found(self) -> None:
        (await self.delete(f"{THRESHOLDS}/999", headers=WRITE)).assert_status(404)


class TestThresholdsBehindTheRealGate(DatabaseTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self._outside_local = patch.object(LensConfig, "is_local", return_value=False)
        self._outside_local.start()

    async def asyncTearDown(self):
        self._outside_local.stop()
        await super().asyncTearDown()

    async def _assert_forbidden(self, headers: dict) -> None:
        threshold = await _threshold("query_ms", 100)

        (await self.get(THRESHOLDS, headers=headers, follow_redirects=False)).assert_status(403)
        (await self.post(THRESHOLDS, json={"metric": "query_ms", "value": 1}, headers=headers)).assert_status(403)
        (await self.delete(f"{THRESHOLDS}/{threshold.id}", headers=headers)).assert_status(403)
        assert await ThresholdModel.count() == 1

    async def test_a_guest_cannot_change_thresholds(self) -> None:
        await self._assert_forbidden(WRITE)

    async def test_a_non_admin_session_cannot_change_thresholds(self) -> None:
        await _make_user("learner@example.com")
        await _login(self, "learner@example.com")

        await self._assert_forbidden(WRITE)

    async def test_a_bearer_token_admin_cannot_change_thresholds(self) -> None:
        admin = await _make_user("mobile-admin@example.com", UserRole.ADMIN)

        await self._assert_forbidden({**WRITE, **_bearer(admin)})

    async def test_an_admin_session_can_change_thresholds(self) -> None:
        await _make_user("admin@example.com", UserRole.ADMIN)
        await _login(self, "admin@example.com")

        created = await self.post(THRESHOLDS, json={"metric": "query_ms", "value": 1}, headers=WRITE)

        created.assert_status(201)
        (await self.delete(f"{THRESHOLDS}/{created.json()['id']}", headers=WRITE)).assert_status(204)
