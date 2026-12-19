import json
import uuid
from datetime import timedelta

from fastapi_startkit_lens import EntryType
from fastapi_startkit_lens.sql_fingerprint import family_hash
from fastapi_startkit_lens.storage import EntryModel
from fastapi_startkit_lens.storage.request_comparison import explain, profile
from tests.test_lens_aggregations import NOW
from tests.test_lens_queries import LensQueriesTestCase

USERS = "select * from users where id = 1"

LESSONS = "select * from lessons where user_id = 1"


def _context_path(entry_uuid: str) -> str:
    return f"/lens/api/requests/{entry_uuid}/context"


async def _entry(entry_type: str, content: dict, ago: timedelta, batch_id: str | None, hash_: str | None = None) -> str:
    entry_uuid = str(uuid.uuid4())
    created_at = NOW - ago
    await EntryModel.insert(
        {
            "uuid": entry_uuid,
            "batch_id": batch_id,
            "type": entry_type,
            "family_hash": hash_,
            "content": json.dumps(content),
            "tags": json.dumps([]),
            "created_at": created_at,
            "updated_at": created_at,
        }
    )
    return entry_uuid


async def _request(
    ago: timedelta = timedelta(0),
    queries: tuple[tuple[str, float], ...] = (),
    duration_ms: float = 100.0,
    user_id: int | None = 7,
    method: str = "GET",
    route: str | None = "/lessons/{id}",
    status_code: int = 200,
) -> str:
    batch_id = str(uuid.uuid4())
    content = {
        "method": method,
        "path": "/lessons/3",
        "route": route,
        "status_code": status_code,
        "duration_ms": duration_ms,
        "user_id": user_id,
    }
    entry_uuid = await _entry(EntryType.REQUEST, content, ago, batch_id)
    for offset, (sql, query_ms) in enumerate(queries):
        query = {"sql": sql, "duration_ms": query_ms, "offset_ms": float(offset)}
        await _entry(EntryType.QUERY, query, ago, batch_id, family_hash(sql))
    return entry_uuid


class TestRequestContext(LensQueriesTestCase):
    async def _context(self, entry_uuid: str) -> dict:
        response = await self.get(_context_path(entry_uuid))
        response.assert_ok()
        return response.json()

    async def test_previous_and_next_are_the_neighbouring_requests(self) -> None:
        oldest = await _request(timedelta(hours=3))
        await _entry(EntryType.QUERY, {"sql": USERS}, timedelta(hours=2), None)
        current = await _request(timedelta(hours=2))
        same_moment = await _request(timedelta(hours=2))
        newest = await _request(timedelta(hours=1))

        assert [(await self._context(current))[key] for key in ("previous", "next")] == [oldest, same_moment]
        assert [(await self._context(same_moment))[key] for key in ("previous", "next")] == [current, newest]
        assert (await self._context(oldest))["previous"] is None
        assert (await self._context(newest))["next"] is None

    async def test_the_queries_of_the_request_are_listed_in_order_with_their_offsets(self) -> None:
        current = await _request(queries=((USERS, 3.0), (LESSONS, 9.5)))
        await _request(timedelta(hours=5), queries=((USERS, 50.0),))

        queries = (await self._context(current))["queries"]

        assert [(query["sql"], query["duration_ms"], query["offset_ms"]) for query in queries] == [
            (USERS, 3.0, 0.0),
            (LESSONS, 9.5, 1.0),
        ]
        assert [query["family_hash"] for query in queries] == [family_hash(USERS), family_hash(LESSONS)]
        assert all(uuid.UUID(query["uuid"]) for query in queries)

    async def test_the_outgoing_calls_of_the_request_are_listed_with_their_offsets(self) -> None:
        batch_id = str(uuid.uuid4())
        current = await _entry(EntryType.REQUEST, {"method": "GET", "path": "/speak"}, timedelta(0), batch_id)
        call = {"method": "POST", "url": "https://tts.test/v1", "host": "tts.test", "status": 201}
        await _entry(EntryType.OUTGOING, {**call, "duration_ms": 40.0, "offset_ms": 2.5}, timedelta(0), batch_id)
        failed = {"method": "GET", "url": "https://tts.test/v2", "host": "tts.test", "status": None}
        error = {"class": "ConnectTimeout", "message": "timed out"}
        await _entry(
            EntryType.OUTGOING,
            {**failed, "duration_ms": 9.0, "offset_ms": 50.0, "error": error},
            timedelta(0),
            batch_id,
        )

        outgoing = (await self._context(current))["outgoing"]

        assert [(item["method"], item["status"], item["offset_ms"], item["error"]) for item in outgoing] == [
            ("POST", 201, 2.5, None),
            ("GET", None, 50.0, "ConnectTimeout"),
        ]

    async def test_queries_recorded_before_offsets_existed_still_load(self) -> None:
        batch_id = str(uuid.uuid4())
        current = await _entry(EntryType.REQUEST, {"method": "GET", "path": "/old"}, timedelta(0), batch_id)
        await _entry(EntryType.QUERY, {"sql": USERS, "duration_ms": 2.0}, timedelta(0), batch_id)

        context = await self._context(current)

        assert [(query["offset_ms"], query["family_hash"]) for query in context["queries"]] == [(None, None)]
        assert context["comparison"] is None

    async def test_the_nearest_request_to_the_same_route_by_the_same_user_is_compared(self) -> None:
        current = await _request(timedelta(minutes=30), queries=((USERS, 5.0), (LESSONS, 80.0)), duration_ms=120.0)
        await _request(timedelta(minutes=5), queries=((USERS, 1.0),), user_id=8)
        await _request(timedelta(minutes=5), route="/lessons")
        await _request(timedelta(minutes=5), method="POST")
        compared = await _request(
            timedelta(minutes=10), queries=((USERS, 4.0), (LESSONS, 10.0)), duration_ms=40.0, status_code=201
        )
        await _request(timedelta(minutes=5))

        comparison = (await self._context(current))["comparison"]

        assert comparison["uuid"] == compared
        assert comparison["status_code"] == 201
        assert comparison["duration_ms"] == 40.0
        assert comparison["database_ms"] == 14.0
        assert comparison["seconds_apart"] == 1200
        assert comparison["queries"] == [
            {"family_hash": family_hash(LESSONS), "duration_ms": 80.0, "compared_ms": 10.0},
            {"family_hash": family_hash(USERS), "duration_ms": 5.0, "compared_ms": 4.0},
        ]
        assert comparison["explanation"].startswith("This request was 80.0ms slower.")

    async def test_an_earlier_request_is_reported_as_earlier(self) -> None:
        current = await _request(timedelta(minutes=10))
        await _request(timedelta(minutes=25))

        assert (await self._context(current))["comparison"]["seconds_apart"] == -900

    async def test_guests_are_compared_with_other_guests(self) -> None:
        current = await _request(user_id=None)
        await _request(timedelta(minutes=1), user_id=7)
        guest = await _request(timedelta(minutes=2), user_id=None)

        assert (await self._context(current))["comparison"]["uuid"] == guest

    async def test_requests_more_than_an_hour_apart_are_not_compared(self) -> None:
        current = await _request()
        await _request(timedelta(hours=1, minutes=1))

        assert (await self._context(current))["comparison"] is None

    async def test_unknown_and_non_request_entries_are_not_found(self) -> None:
        query = await _entry(EntryType.QUERY, {"sql": USERS}, timedelta(0), None)

        (await self.get(_context_path(str(uuid.uuid4())))).assert_status(404)
        (await self.get(_context_path("not-a-uuid"))).assert_status(404)
        (await self.get(_context_path(query))).assert_status(404)


def _profile(duration_ms: float, *queries: tuple[str, float]) -> object:
    return profile(
        duration_ms, [{"family_hash": family_hash(sql), "sql": sql, "duration_ms": ms} for sql, ms in queries]
    )


class TestComparisonExplanation:
    def test_close_durations_are_the_same(self) -> None:
        assert explain(_profile(103.0), _profile(100.0)) == "Both requests took about the same time."

    def test_time_outside_the_database_is_named(self) -> None:
        explanation = explain(_profile(300.0, (USERS, 10.0)), _profile(100.0, (USERS, 9.0)))

        assert explanation == (
            "This request was 200.0ms slower. Database time was similar (10.0ms vs 9.0ms), "
            "so the difference was spent outside the database."
        )

    def test_a_query_that_ran_more_often_is_blamed(self) -> None:
        current = _profile(200.0, *[(USERS, 20.0)] * 8)
        compared = _profile(40.0, (USERS, 20.0))

        assert explain(current, compared) == (
            f"This request was 160.0ms slower. `{USERS}` ran 8× here and 1× in the other request (160.0ms vs 20.0ms)."
        )

    def test_a_query_that_got_slower_is_blamed(self) -> None:
        explanation = explain(
            _profile(40.0, (USERS, 5.0), (LESSONS, 10.0)), _profile(120.0, (USERS, 5.0), (LESSONS, 90.0))
        )

        assert explanation == (
            f"This request was 80.0ms faster. `{LESSONS}` took 10.0ms here and 90.0ms in the other request."
        )
