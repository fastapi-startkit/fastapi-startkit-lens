import json
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import ANY

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from tests.auth_helpers import User
from tests.auth_helpers import UserRole
from tests.auth_helpers import get_password_hash
from fastapi_startkit_lens import EntryType, Lens
from fastapi_startkit_lens.config import LensConfig
from fastapi_startkit_lens.http.middleware import Authorize
from fastapi_startkit_lens.storage import DatabaseEntriesRepository, EntryModel
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange, summarize
from fastapi_startkit_lens.watchers.request_watcher import LensMiddleware
from tests.test_case import DatabaseTestCase

NOW = datetime(2026, 9, 27, 12, 0, tzinfo=UTC)

ENDPOINT = "/lens/api/requests/dashboard"


def _config() -> LensConfig:
    config = LensConfig()
    config.enabled = True
    config.watchers = {"requests": True, "exceptions": True, "queries": True}
    return config


async def _seed(
    ago: timedelta,
    status_code: int,
    duration_ms: float,
    route: str | None = "/api/lexemes/{lexeme}",
    method: str = "GET",
    entry_type: str = EntryType.REQUEST,
) -> None:
    created_at = NOW - ago
    content = {"method": method, "path": "/api/lexemes/1", "status_code": status_code, "duration_ms": duration_ms}
    if route is not None:
        content["route"] = route

    await EntryModel.insert(
        {
            "uuid": str(uuid.uuid4()),
            "type": entry_type,
            "content": json.dumps(content),
            "tags": json.dumps([]),
            "created_at": created_at,
            "updated_at": created_at,
        }
    )


class RequestDashboardTestCase(DatabaseTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self._config = Lens.config
        self._repository = Lens.repository
        self._gate = Authorize.gate()
        Authorize.forget()
        Lens.configure(_config(), DatabaseEntriesRepository())

    async def asyncTearDown(self):
        Authorize.using(self._gate)
        Lens.start_recording()
        Lens.configure(self._config, self._repository)
        await super().asyncTearDown()


class TestSummary(RequestDashboardTestCase):
    async def test_empty_data_returns_zeros_and_empty_arrays(self) -> None:
        summary = await summarize(DashboardRange.DAY, NOW)

        assert summary["range"] == {"start": "2026-09-26T12:00:00+00:00", "end": "2026-09-27T12:00:00+00:00"}
        assert summary["totals"] == {"count": 0, "ok": 0, "client_error": 0, "server_error": 0}
        assert summary["duration"] == {"min": None, "max": None, "avg": None, "p95": None}
        assert summary["routes"] == []
        assert len(summary["buckets"]) == 24
        assert summary["buckets"][0] == {
            "start": "2026-09-26T12:00:00+00:00",
            "ok": 0,
            "client_error": 0,
            "server_error": 0,
            "avg_ms": 0,
            "p95_ms": None,
        }
        assert summary["buckets"][23]["start"] == "2026-09-27T11:00:00+00:00"

    async def test_statuses_are_split_into_ok_client_and_server_errors(self) -> None:
        for status_code in (101, 200, 302, 404, 422, 500):
            await _seed(timedelta(minutes=5), status_code, 10)

        summary = await summarize(DashboardRange.DAY, NOW)

        assert summary["totals"] == {"count": 6, "ok": 3, "client_error": 2, "server_error": 1}

    async def test_duration_statistics(self) -> None:
        for duration in range(1, 21):
            await _seed(timedelta(minutes=5), 200, duration)

        summary = await summarize(DashboardRange.DAY, NOW)

        assert summary["duration"] == {"min": 1.0, "max": 20.0, "avg": 10.5, "p95": 19.05}

    async def test_p95_of_a_single_entry_is_that_entry(self) -> None:
        await _seed(timedelta(minutes=5), 200, 42.5)

        summary = await summarize(DashboardRange.DAY, NOW)

        assert summary["duration"] == {"min": 42.5, "max": 42.5, "avg": 42.5, "p95": 42.5}
        assert summary["routes"][0]["p95_ms"] == 42.5

    async def test_p95_of_a_small_sample_interpolates(self) -> None:
        for duration in (10, 20):
            await _seed(timedelta(minutes=5), 200, duration)

        summary = await summarize(DashboardRange.DAY, NOW)

        assert summary["duration"]["p95"] == 19.5

    async def test_entries_outside_the_range_and_other_types_are_excluded(self) -> None:
        await _seed(timedelta(minutes=30), 200, 10)
        await _seed(timedelta(hours=2), 500, 10)
        await _seed(timedelta(minutes=-5), 500, 10)
        await _seed(timedelta(minutes=10), 500, 10, entry_type=EntryType.QUERY)

        summary = await summarize(DashboardRange.HOUR, NOW)

        assert summary["totals"] == {"count": 1, "ok": 1, "client_error": 0, "server_error": 0}

    async def test_an_entry_on_the_period_boundary_is_counted_once(self) -> None:
        await _seed(timedelta(hours=1), 200, 10)

        summary = await summarize(DashboardRange.HOUR, NOW)

        assert summary["totals"]["count"] + summary["previous"]["totals"]["count"] == 1

    async def test_the_previous_period_of_equal_length_is_summarized(self) -> None:
        await _seed(timedelta(minutes=30), 200, 10)
        await _seed(timedelta(minutes=90), 500, 40)
        await _seed(timedelta(minutes=100), 200, 20)
        await _seed(timedelta(minutes=150), 500, 10)

        summary = await summarize(DashboardRange.HOUR, NOW)

        assert summary["totals"] == {"count": 1, "ok": 1, "client_error": 0, "server_error": 0}
        assert summary["previous"]["totals"] == {"count": 2, "ok": 1, "client_error": 0, "server_error": 1}
        assert summary["previous"]["duration"]["max"] == 40.0

    async def test_entries_fall_into_their_time_bucket(self) -> None:
        await _seed(timedelta(hours=23, minutes=30), 200, 10)
        await _seed(timedelta(hours=23, minutes=10), 500, 30)
        await _seed(timedelta(hours=12, minutes=30), 404, 7)
        await _seed(timedelta(minutes=1), 200, 4)
        await _seed(timedelta(0), 200, 6)

        buckets = (await summarize(DashboardRange.DAY, NOW))["buckets"]

        assert buckets[0] == {
            "start": "2026-09-26T12:00:00+00:00",
            "ok": 1,
            "client_error": 0,
            "server_error": 1,
            "avg_ms": 20.0,
            "p95_ms": 29.0,
        }
        assert buckets[11]["client_error"] == 1
        assert buckets[11]["avg_ms"] == 7.0
        assert buckets[11]["p95_ms"] == 7.0
        assert buckets[23]["ok"] == 2
        assert buckets[23]["avg_ms"] == 5.0
        assert buckets[23]["p95_ms"] == 5.9
        assert buckets[5]["p95_ms"] is None
        assert sum(bucket["ok"] + bucket["client_error"] + bucket["server_error"] for bucket in buckets) == 5

    async def test_every_range_spans_24_buckets(self) -> None:
        spans = {
            "1h": timedelta(hours=1),
            "24h": timedelta(hours=24),
            "7d": timedelta(days=7),
            "14d": timedelta(days=14),
            "30d": timedelta(days=30),
        }

        for window, span in spans.items():
            summary = await summarize(DashboardRange(window), NOW)

            assert summary["range"]["start"] == (NOW - span).isoformat()
            assert [bucket["start"] for bucket in summary["buckets"]] == [
                (NOW - span + span / 24 * index).isoformat() for index in range(24)
            ]

    async def test_routes_are_grouped_by_pattern_and_sorted_by_count(self) -> None:
        await _seed(timedelta(minutes=5), 200, 10, route="/api/users")
        for duration, status_code in ((10, 200), (20, 404), (30, 500)):
            await _seed(timedelta(minutes=5), status_code, duration)
        await _seed(timedelta(minutes=5), 404, 2, route=None, method="POST")
        await _seed(timedelta(minutes=5), 404, 4, route=None, method="GET")

        routes = (await summarize(DashboardRange.DAY, NOW))["routes"]

        assert routes == [
            {
                "method": "GET",
                "path": "/api/lexemes/{lexeme}",
                "route": "/api/lexemes/{lexeme}",
                "count": 3,
                "ok": 1,
                "client_error": 1,
                "server_error": 1,
                "avg_ms": 20.0,
                "p95_ms": 29.0,
                "max_ms": 30.0,
            },
            {
                "method": "ANY",
                "path": "Unmatched routes",
                "route": None,
                "count": 2,
                "ok": 0,
                "client_error": 2,
                "server_error": 0,
                "avg_ms": 3.0,
                "p95_ms": 3.9,
                "max_ms": 4.0,
            },
            {
                "method": "GET",
                "path": "/api/users",
                "route": "/api/users",
                "count": 1,
                "ok": 1,
                "client_error": 0,
                "server_error": 0,
                "avg_ms": 10.0,
                "p95_ms": 10.0,
                "max_ms": 10.0,
            },
        ]

    async def test_the_same_pattern_with_different_methods_is_split(self) -> None:
        await _seed(timedelta(minutes=5), 200, 10, method="GET")
        await _seed(timedelta(minutes=5), 200, 10, method="DELETE")

        routes = (await summarize(DashboardRange.DAY, NOW))["routes"]

        assert [(route["method"], route["path"]) for route in routes] == [
            ("DELETE", "/api/lexemes/{lexeme}"),
            ("GET", "/api/lexemes/{lexeme}"),
        ]


class TestEndpoint(RequestDashboardTestCase):
    async def test_defaults_to_the_last_24_hours(self) -> None:
        response = await self.get(ENDPOINT)

        response.assert_ok()
        payload = response.json()
        assert set(payload) == {"range", "totals", "duration", "previous", "buckets", "routes"}
        start = datetime.fromisoformat(payload["range"]["start"])
        end = datetime.fromisoformat(payload["range"]["end"])
        assert end - start == timedelta(hours=24)
        assert len(payload["buckets"]) == 24

    async def test_every_range_is_accepted(self) -> None:
        for window in ("1h", "24h", "7d", "14d", "30d"):
            response = await self.get(f"{ENDPOINT}?range={window}")

            response.assert_ok()
            assert len(response.json()["buckets"]) == 24

    async def test_unknown_ranges_are_rejected(self) -> None:
        response = await self.get(f"{ENDPOINT}?range=2d")

        response.assert_status(422)

    async def test_recorded_requests_are_counted(self) -> None:
        await Lens.record_request(
            {"method": "GET", "path": "/a", "route": "/a", "status_code": 503, "duration_ms": 12.5}
        )

        response = await self.get(f"{ENDPOINT}?range=1h")

        response.assert_ok()
        payload = response.json()
        assert payload["totals"]["server_error"] == 1
        assert payload["routes"][0]["path"] == "/a"

    async def test_the_endpoint_is_behind_the_lens_gate(self) -> None:
        Authorize.using(lambda request: False)

        response = await self.get(ENDPOINT)

        response.assert_status(403)


class TestRouteRecording(RequestDashboardTestCase):
    async def test_the_matched_route_pattern_is_recorded(self) -> None:
        app = FastAPI()

        @app.get("/items/{item}")
        async def show(item: int) -> dict:
            return {"item": item}

        app.add_middleware(LensMiddleware)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.get("/items/7")
            await client.get("/missing")

        entries = list(await EntryModel.where("type", EntryType.REQUEST).order_by("id", "asc").get())

        assert [entry.payload()["route"] for entry in entries] == ["/items/{item}", None]
        assert entries[0].payload()["path"] == "/items/7"


def _page_config(html: str) -> dict:
    start = html.index('id="lens-config">') + len('id="lens-config">')

    return json.loads(html[start : html.index("</script>", start)])


class TestRequestsPage(RequestDashboardTestCase):
    async def test_the_requests_page_serves_the_dashboard(self) -> None:
        response = await self.get("/lens/requests")

        response.assert_ok()
        assert "<title>Lens</title>" in response.text

    async def test_the_requests_page_is_behind_the_lens_gate(self) -> None:
        Authorize.using(lambda request: False)

        response = await self.get("/lens/requests")

        response.assert_status(403)

    async def test_the_page_config_names_the_app_and_environment(self) -> None:
        config = _config()
        config.app_name = "Salut Keera"
        config.environment = "staging"
        Lens.configure(config, DatabaseEntriesRepository())

        response = await self.get("/lens/requests")

        page = _page_config(response.text)
        assert page["app_name"] == "Salut Keera"
        assert page["environment"] == "staging"

    async def test_the_page_config_omits_an_unset_app_name_and_environment(self) -> None:
        config = _config()
        config.app_name = None
        config.environment = None
        Lens.configure(config, DatabaseEntriesRepository())

        response = await self.get("/lens")

        page = _page_config(response.text)
        assert "app_name" not in page
        assert "environment" not in page


async def _login(test: DatabaseTestCase, full_name: str | None, admin: bool = False) -> None:
    user = await User.create(
        {
            "email": "viewer@example.com",
            "hashed_password": get_password_hash("password123"),
            "full_name": full_name,
            "is_active": True,
        }
    )
    if admin:
        await user.set_role(UserRole.ADMIN)

    response = await test.post("/login", json={"email": "viewer@example.com", "password": "password123"})
    assert response.status_code < 400


class TestPageUser(RequestDashboardTestCase):
    async def test_the_page_config_omits_the_user_without_a_session(self) -> None:
        response = await self.get("/lens/requests")

        response.assert_ok()
        assert "user" not in _page_config(response.text)

    async def test_the_page_config_names_the_session_user_and_role(self) -> None:
        await _login(self, "Ada Lovelace", admin=True)

        response = await self.get("/lens/requests")

        response.assert_ok()
        assert _page_config(response.text)["user"] == {"id": ANY, "name": "Ada Lovelace", "role": "admin"}

    async def test_the_user_name_falls_back_to_the_email(self) -> None:
        await _login(self, None)

        response = await self.get("/lens")

        assert _page_config(response.text)["user"] == {"id": ANY, "name": "viewer@example.com", "role": "user"}

    async def test_the_session_user_does_not_bypass_the_lens_gate(self) -> None:
        await _login(self, "Ada Lovelace", admin=True)
        Authorize.using(lambda request: False)

        response = await self.get("/lens/requests")

        response.assert_status(403)
