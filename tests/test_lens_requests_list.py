import json
import uuid
from datetime import UTC, datetime, timedelta

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens import EntryType, Lens
from fastapi_startkit_lens.config import LensConfig
from fastapi_startkit_lens.http.middleware import Authorize
from fastapi_startkit_lens.storage import DatabaseEntriesRepository, EntryModel
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange
from fastapi_startkit_lens.storage.request_list import RequestFilter, RequestListQuery, entries_query
from tests.test_case import DatabaseTestCase

ENDPOINT = "/lens/request"


def _config() -> LensConfig:
    config = LensConfig()
    config.enabled = True
    config.watchers = {"requests": True}
    return config


async def _seed(
    path: str = "/api/lexemes/1",
    status_code: int = 200,
    duration_ms: float = 10,
    ago: timedelta = timedelta(minutes=5),
    entry_type: str = EntryType.REQUEST,
    at: datetime | None = None,
    batch_id: str | None = None,
) -> str:
    created_at = at or datetime.now(UTC) - ago
    entry_uuid = str(uuid.uuid4())
    content = {
        "method": "GET",
        "path": path,
        "route": "/api/lexemes/{lexeme}",
        "status_code": status_code,
        "duration_ms": duration_ms,
    }

    await EntryModel.insert(
        {
            "uuid": entry_uuid,
            "batch_id": batch_id,
            "type": entry_type,
            "content": json.dumps(content),
            "tags": json.dumps([]),
            "created_at": created_at,
            "updated_at": created_at,
        }
    )

    return entry_uuid


class RequestListTestCase(DatabaseTestCase):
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

    async def _list(self, query: str = "") -> dict:
        response = await self.get(f"{ENDPOINT}{query}")
        response.assert_ok()
        return response.json()


class TestRequestList(RequestListTestCase):
    async def test_each_request_is_listed_newest_first_with_its_fields(self) -> None:
        older = await _seed("/api/a", 200, 12.5)
        newer = await _seed("/api/b", 404, 3)

        payload = await self._list()

        assert payload["total"] == 2
        assert [entry["uuid"] for entry in payload["entries"]] == [newer, older]
        first = payload["entries"][0]
        assert first["method"] == "GET"
        assert first["path"] == "/api/b"
        assert first["route"] == "/api/lexemes/{lexeme}"
        assert first["status_code"] == 404
        assert first["duration_ms"] == 3
        assert first["created_at"]

    async def test_other_entry_types_are_excluded(self) -> None:
        await _seed()
        await _seed(entry_type=EntryType.QUERY)

        payload = await self._list()

        assert payload["total"] == 1
        assert len(payload["entries"]) == 1

    async def test_the_range_excludes_older_requests(self) -> None:
        recent = await _seed(ago=timedelta(minutes=30))
        await _seed(ago=timedelta(hours=2))

        payload = await self._list("?range=1h")

        assert payload["total"] == 1
        assert [entry["uuid"] for entry in payload["entries"]] == [recent]

    async def test_unknown_ranges_are_rejected(self) -> None:
        response = await self.get(f"{ENDPOINT}?range=2d")

        response.assert_status(422)

    async def test_the_errors_filter_keeps_client_and_server_errors(self) -> None:
        await _seed(status_code=200)
        client = await _seed(status_code=422)
        server = await _seed(status_code=500)

        payload = await self._list("?filter=errors")

        assert payload["total"] == 2
        assert [entry["uuid"] for entry in payload["entries"]] == [server, client]

    async def test_the_slow_filter_keeps_requests_of_at_least_300ms(self) -> None:
        await _seed(duration_ms=299.9)
        slow = await _seed(duration_ms=300)

        payload = await self._list("?filter=slow")

        assert [entry["uuid"] for entry in payload["entries"]] == [slow]

    async def test_unknown_filters_are_rejected(self) -> None:
        response = await self.get(f"{ENDPOINT}?filter=fast")

        response.assert_status(422)

    async def test_search_matches_the_path_case_insensitively(self) -> None:
        match = await _seed("/api/Lexemes/7")
        await _seed("/api/users/1")

        payload = await self._list("?search=lexemes")

        assert [entry["uuid"] for entry in payload["entries"]] == [match]

    async def test_search_treats_like_wildcards_literally(self) -> None:
        match = await _seed("/api/100%_done")
        await _seed("/api/1000_done")

        payload = await self._list("?search=100%25_")

        assert [entry["uuid"] for entry in payload["entries"]] == [match]

    async def test_pages_continue_before_the_last_seen_id(self) -> None:
        uuids = [await _seed(f"/api/{index}") for index in range(3)]

        first = await self._list("?limit=2")
        second = await self._list(f"?limit=2&before_id={first['entries'][-1]['id']}")

        assert first["total"] == 3
        assert first["has_more"] is True
        assert [entry["uuid"] for entry in first["entries"]] == [uuids[2], uuids[1]]
        assert [entry["uuid"] for entry in second["entries"]] == [uuids[0]]
        assert second["has_more"] is False
        assert second["total"] is None

    async def test_a_full_last_page_has_no_more(self) -> None:
        for index in range(2):
            await _seed(f"/api/{index}")

        payload = await self._list("?limit=2")

        assert len(payload["entries"]) == 2
        assert payload["has_more"] is False

    async def test_requests_recorded_between_pages_do_not_stall_paging(self) -> None:
        oldest = await _seed("/api/oldest", ago=timedelta(minutes=3))
        await _seed("/api/middle", ago=timedelta(minutes=2))
        await _seed("/api/newest", ago=timedelta(minutes=1))
        first = await self._list("?limit=2")
        await _seed("/api/arrived-later", ago=timedelta(0))

        second = await self._list(f"?limit=2&before_id={first['entries'][-1]['id']}")

        assert first["has_more"] is True
        assert [entry["uuid"] for entry in second["entries"]] == [oldest]
        assert second["has_more"] is False

    async def test_requests_are_ordered_by_time_then_id(self) -> None:
        moment = datetime.now(UTC) - timedelta(minutes=1)
        late = await _seed("/api/late", at=moment)
        early = await _seed("/api/early", at=moment - timedelta(minutes=5))
        tie_low = await _seed("/api/tie-a", at=moment - timedelta(minutes=2))
        tie_high = await _seed("/api/tie-b", at=moment - timedelta(minutes=2))

        seen = []
        cursor = ""
        while True:
            payload = await self._list(f"?limit=1{cursor}")
            seen += [entry["uuid"] for entry in payload["entries"]]
            if not payload["has_more"]:
                break
            cursor = f"&before_id={payload['entries'][-1]['id']}"

        assert seen == [late, tie_high, tie_low, early]

    async def test_batch_id_limits_the_list_to_one_batch(self) -> None:
        batch = str(uuid.uuid4())
        match = await _seed(batch_id=batch)
        await _seed(batch_id=str(uuid.uuid4()))

        payload = await self._list(f"?batch_id={batch}")

        assert [entry["uuid"] for entry in payload["entries"]] == [match]

    async def test_the_page_query_walks_the_type_and_time_index(self) -> None:
        await _seed()
        query = entries_query(RequestListQuery(window=DashboardRange.HOUR, filter=RequestFilter.ERRORS, before_id=1))
        sql = query.to_qmark()
        connection = Model.db_manager.connection(None)

        await connection.statement("set enable_seqscan = off")
        await connection.statement("set enable_sort = off")
        try:
            plan = await connection.select(f"explain {sql}", list(query.get_bindings()))
        finally:
            await connection.statement("set enable_seqscan = on")
            await connection.statement("set enable_sort = on")

        text = "\n".join(str(next(iter(row.values()))) for row in plan)
        assert "Index Scan Backward using lens_entries_type_created_at_" in text
        assert "Seq Scan" not in text

    async def test_the_limit_is_capped(self) -> None:
        for index in range(3):
            await _seed(f"/api/{index}")

        payload = await self._list("?limit=500")

        assert len(payload["entries"]) == 3

    async def test_the_list_is_behind_the_lens_gate(self) -> None:
        Authorize.using(lambda request: False)

        response = await self.get(ENDPOINT)

        response.assert_status(403)
