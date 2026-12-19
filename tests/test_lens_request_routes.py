import json
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens import EntryType, Lens
from fastapi_startkit_lens.config import LensConfig
from fastapi_startkit_lens.http.middleware import Authorize
from fastapi_startkit_lens.storage import DatabaseEntriesRepository, EntryModel
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange, RouteScope
from fastapi_startkit_lens.storage.request_list import RequestListQuery, StatusClass, entries_query
from fastapi_startkit_lens.storage.threshold_model import Metric, ThresholdModel
from tests.test_case import DatabaseTestCase

SUMMARY = "/lens/api/requests/route"
LIST = "/lens/request"
LOGIN = {"method": "POST", "route": "/login"}


def _config() -> LensConfig:
    config = LensConfig()
    config.enabled = True
    config.watchers = {"requests": True}
    return config


async def _seed(
    method: str = "POST",
    route: str | None = "/login",
    status_code: int = 200,
    duration_ms: float = 10,
    user_id: int | None = None,
    ago: timedelta = timedelta(minutes=5),
) -> str:
    created_at = datetime.now(UTC) - ago
    entry_uuid = str(uuid.uuid4())
    content = {
        "method": method,
        "path": route or "/missing",
        "route": route,
        "status_code": status_code,
        "duration_ms": duration_ms,
        "user_id": user_id,
    }

    await EntryModel.insert(
        {
            "uuid": entry_uuid,
            "type": EntryType.REQUEST,
            "content": json.dumps(content),
            "tags": json.dumps([]),
            "created_at": created_at,
            "updated_at": created_at,
        }
    )

    return entry_uuid


class RouteTestCase(DatabaseTestCase):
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

    async def _json(self, path: str, **params) -> dict:
        response = await self.get(f"{path}?{urlencode(params)}")
        response.assert_ok()
        return response.json()


class TestRouteSummary(RouteTestCase):
    async def test_only_the_route_and_method_are_summarized(self) -> None:
        await _seed(status_code=302, duration_ms=10)
        await _seed(status_code=422, duration_ms=30)
        await _seed(method="GET", status_code=200, duration_ms=500)
        await _seed(route="/api/media", status_code=500, duration_ms=900)

        payload = await self._json(SUMMARY, range="24h", **LOGIN)

        assert payload["totals"] == {"count": 2, "ok": 1, "client_error": 1, "server_error": 0}
        assert payload["duration"]["avg"] == 20.0
        assert len(payload["buckets"]) == 24
        assert payload["threshold_ms"] is None

    async def test_unmatched_requests_are_summarized_across_methods(self) -> None:
        await _seed(method="GET", route=None, status_code=404)
        await _seed(method="POST", route=None, status_code=405)
        await _seed()

        payload = await self._json(SUMMARY, method="ANY")

        assert payload["totals"]["count"] == 2
        assert payload["totals"]["client_error"] == 2

    async def test_the_user_filter_narrows_the_counts_but_not_the_user_list(self) -> None:
        await _seed(user_id=7)
        await _seed(user_id=9)
        await _seed()

        payload = await self._json(SUMMARY, user="7", **LOGIN)

        assert payload["totals"]["count"] == 1
        assert payload["users"] == ["7", "9"]

    async def test_the_request_p95_threshold_is_reported(self) -> None:
        await ThresholdModel.create({"metric": Metric.REQUEST_P95_MS, "value": 800})

        payload = await self._json(SUMMARY, **LOGIN)

        assert payload["threshold_ms"] == 800

    async def test_a_matched_method_needs_a_route(self) -> None:
        (await self.get(f"{SUMMARY}?method=POST")).assert_status(422)

    async def test_the_summary_is_behind_the_lens_gate(self) -> None:
        Authorize.using(lambda request: False)

        (await self.get(f"{SUMMARY}?{urlencode(LOGIN)}")).assert_status(403)


class TestRouteRequestList(RouteTestCase):
    async def test_the_list_is_limited_to_the_route(self) -> None:
        login = await _seed()
        await _seed(method="GET")
        await _seed(route="/api/media")

        payload = await self._json(LIST, range="24h", **LOGIN)

        assert payload["total"] == 1
        assert [entry["uuid"] for entry in payload["entries"]] == [login]

    async def test_the_unmatched_route_lists_every_unmatched_method(self) -> None:
        await _seed(method="GET", route=None)
        await _seed(method="DELETE", route=None)
        await _seed()

        payload = await self._json(LIST, method="ANY")

        assert payload["total"] == 2

    async def test_the_status_class_filter(self) -> None:
        ok = await _seed(status_code=302)
        client = await _seed(status_code=422)
        server = await _seed(status_code=503)

        for status_class, expected in (("ok", ok), ("client_error", client), ("server_error", server)):
            payload = await self._json(LIST, status=status_class, **LOGIN)
            assert [entry["uuid"] for entry in payload["entries"]] == [expected]

    async def test_unknown_status_classes_are_rejected(self) -> None:
        (await self.get(f"{LIST}?status=teapot")).assert_status(422)

    async def test_the_minimum_duration_filter(self) -> None:
        await _seed(duration_ms=10)
        slow = await _seed(duration_ms=120)

        payload = await self._json(LIST, min_duration_ms=120, **LOGIN)

        assert [entry["uuid"] for entry in payload["entries"]] == [slow]

    async def test_the_user_filter(self) -> None:
        mine = await _seed(user_id=7)
        await _seed(user_id=9)

        payload = await self._json(LIST, user="7", **LOGIN)

        assert [entry["uuid"] for entry in payload["entries"]] == [mine]

    async def test_the_route_query_walks_the_type_and_time_index(self) -> None:
        await _seed()
        query = entries_query(
            RequestListQuery(
                window=DashboardRange.WEEK,
                route=RouteScope.of("POST", "/login"),
                user="7",
                status=StatusClass.CLIENT_ERROR,
                min_duration_ms=10,
                before_id=1,
            )
        )
        connection = Model.db_manager.connection(None)

        await connection.statement("set enable_seqscan = off")
        await connection.statement("set enable_sort = off")
        try:
            plan = await connection.select(f"explain {query.to_qmark()}", list(query.get_bindings()))
        finally:
            await connection.statement("set enable_seqscan = on")
            await connection.statement("set enable_sort = on")

        text = "\n".join(str(next(iter(row.values()))) for row in plan)
        assert "Index Scan Backward using lens_entries_type_created_at_" in text
        assert "Seq Scan" not in text


class TestRoutePage(RouteTestCase):
    async def test_the_route_page_serves_the_spa(self) -> None:
        response = await self.get(f"/lens/requests/routes?{urlencode(LOGIN)}")

        response.assert_ok()
        assert "text/html" in response.headers["content-type"]

    async def test_the_route_page_is_behind_the_lens_gate(self) -> None:
        Authorize.using(lambda request: False)

        (await self.get(f"/lens/requests/routes?{urlencode(LOGIN)}")).assert_status(403)
