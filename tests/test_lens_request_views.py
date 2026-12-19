import json
import uuid
from datetime import UTC, datetime, timedelta

from fastapi_startkit_lens import EntryType
from fastapi_startkit_lens.http.middleware import Authorize
from fastapi_startkit_lens.storage import EntryModel
from tests.test_lens_requests_list import RequestListTestCase

LIST = "/lens/request"

ROUTES = "/lens/api/requests/routes"

AUDIO = "/api/visual-check/{clip}/audio"

CLIPS = "/api/visual-check/clips"


async def _record(
    route: str | None = AUDIO,
    method: str = "GET",
    status_code: int = 200,
    duration_ms: float = 10,
    user_id: int | None = 1,
    ago: timedelta = timedelta(minutes=5),
    path: str | None = None,
) -> str:
    created_at = datetime.now(UTC) - ago
    entry_uuid = str(uuid.uuid4())
    content = {
        "method": method,
        "path": path or (route or "/missing").replace("{clip}", "7"),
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


class TestRequestsView(RequestListTestCase):
    async def _uuids(self, query: str = "") -> list[str]:
        response = await self.get(f"{LIST}{query}")
        response.assert_ok()
        return [entry["uuid"] for entry in response.json()["entries"]]

    async def test_a_request_recorded_after_the_first_load_is_listed_first(self) -> None:
        older = await _record(ago=timedelta(minutes=2))
        assert await self._uuids("?range=1h") == [older]

        newest = await _record(ago=timedelta(seconds=1))

        assert await self._uuids("?range=1h") == [newest, older]

    async def test_each_request_reports_its_user(self) -> None:
        await _record(user_id=42)

        response = await self.get(LIST)

        assert response.json()["entries"][0]["user_id"] == 42

    async def test_search_matches_the_status_code(self) -> None:
        missing = await _record(status_code=404)
        await _record(status_code=200)

        assert await self._uuids("?search=404") == [missing]

    async def test_search_matches_a_user(self) -> None:
        signed_in = await _record(user_id=31)
        guest = await _record(user_id=None)

        assert await self._uuids("?search=user:31") == [signed_in]
        assert await self._uuids("?search=31") == [signed_in]
        assert await self._uuids("?search=guest") == [guest]


class TestRoutesView(RequestListTestCase):
    async def _routes(self, query: str = "range=24h") -> list[dict]:
        response = await self.get(f"{ROUTES}?{query}")
        response.assert_ok()
        return response.json()["routes"]

    def _route(self, routes: list[dict], method: str, path: str) -> dict:
        return next(route for route in routes if (route["method"], route["path"]) == (method, path))

    async def test_requests_are_grouped_by_method_and_route_template(self) -> None:
        for duration_ms, status_code in ((10, 200), (20, 201), (30, 404), (40, 500)):
            await _record(
                duration_ms=duration_ms, status_code=status_code, path=f"/api/visual-check/{duration_ms}/audio"
            )
        await _record(method="POST", duration_ms=5)

        routes = await self._routes()

        audio = self._route(routes, "GET", AUDIO)
        assert audio["route"] == AUDIO
        assert (audio["count"], audio["ok"], audio["client_error"], audio["server_error"]) == (4, 2, 1, 1)
        assert audio["avg_ms"] == 25
        assert audio["p95_ms"] == 38.5
        assert audio["max_ms"] == 40
        assert self._route(routes, "POST", AUDIO)["count"] == 1

    async def test_unmatched_requests_share_one_group(self) -> None:
        await _record(route=None, method="GET", path="/nowhere")
        await _record(route=None, method="POST", path="/elsewhere")

        unmatched = self._route(await self._routes(), "ANY", "Unmatched routes")

        assert unmatched["count"] == 2
        assert unmatched["route"] is None

    async def test_the_time_range_excludes_older_requests(self) -> None:
        await _record(ago=timedelta(minutes=10))
        await _record(ago=timedelta(hours=3))

        assert self._route(await self._routes("range=1h"), "GET", AUDIO)["count"] == 1
        assert self._route(await self._routes("range=24h"), "GET", AUDIO)["count"] == 2

    async def test_the_errors_filter_aggregates_only_failed_requests(self) -> None:
        await _record(status_code=200)
        await _record(status_code=422, duration_ms=50)
        await _record(route=CLIPS, status_code=200)

        routes = await self._routes("range=24h&filter=errors")

        assert [(route["path"], route["count"], route["avg_ms"]) for route in routes] == [(AUDIO, 1, 50)]

    async def test_the_slow_filter_aggregates_only_slow_requests(self) -> None:
        await _record(duration_ms=12)
        await _record(duration_ms=900)
        await _record(route=CLIPS, duration_ms=40)

        routes = await self._routes("range=24h&filter=slow")

        assert [(route["path"], route["count"], route["max_ms"]) for route in routes] == [(AUDIO, 1, 900)]

    async def test_the_search_narrows_the_grouped_requests(self) -> None:
        await _record()
        await _record(route=CLIPS)
        await _record(route=CLIPS, status_code=503)

        routes = await self._routes("range=24h&search=clips")

        assert [(route["path"], route["count"], route["server_error"]) for route in routes] == [(CLIPS, 2, 1)]

    async def test_the_busiest_route_comes_first(self) -> None:
        await _record()
        for _ in range(3):
            await _record(route=CLIPS)

        assert [route["path"] for route in await self._routes()] == [CLIPS, AUDIO]

    async def test_unknown_filters_and_ranges_are_rejected(self) -> None:
        (await self.get(f"{ROUTES}?filter=fast")).assert_status(422)
        (await self.get(f"{ROUTES}?range=2y")).assert_status(422)

    async def test_the_routes_are_behind_the_lens_gate(self) -> None:
        Authorize.using(lambda request: False)

        (await self.get(ROUTES)).assert_status(403)
