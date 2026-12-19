import json
import uuid
from datetime import UTC, datetime, timedelta

from fastapi_startkit_lens import EntryType
from fastapi_startkit_lens.http.middleware import Authorize
from fastapi_startkit_lens.sql_fingerprint import family_hash, normalize
from fastapi_startkit_lens.storage import EntryModel, job_dashboard, slow_queries
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange
from tests.test_lens_queries import LensQueriesTestCase

NOW = datetime(2026, 9, 27, 12, 0, tzinfo=UTC)


async def _insert(
    entry_type: str, content: dict, ago: timedelta, hash_: str | None = None, origin: datetime = NOW
) -> str:
    created_at = origin - ago
    entry_uuid = str(uuid.uuid4())

    await EntryModel.insert(
        {
            "uuid": entry_uuid,
            "type": entry_type,
            "family_hash": hash_,
            "content": json.dumps(content),
            "tags": json.dumps([]),
            "created_at": created_at,
            "updated_at": created_at,
        }
    )

    return entry_uuid


async def _query(sql: str, duration_ms: float, ago: timedelta = timedelta(minutes=5), origin: datetime = NOW) -> str:
    return await _insert(EntryType.QUERY, {"sql": sql, "duration_ms": duration_ms}, ago, family_hash(sql), origin)


async def _job(name: str, status: str, ago: timedelta = timedelta(minutes=5), origin: datetime = NOW) -> None:
    await _insert(EntryType.JOB, {"name": name, "status": status, "duration_ms": 3.0}, ago, origin=origin)


class TestSqlFingerprint:
    def test_literal_only_differences_share_a_family(self) -> None:
        assert family_hash("select * from users where id = 1 and email = 'a@b.c'") == family_hash(
            "select  *  from users\n where id = 42 and email = 'O''Brien'"
        )

    def test_placeholder_styles_share_a_family(self) -> None:
        shapes = {
            normalize(sql)
            for sql in (
                "select * from users where id = $1",
                "select * from users where id = ?",
                "select * from users where id = %s",
                "select * from users where id = %(id)s",
                "select * from users where id = :id",
            )
        }

        assert shapes == {"select * from users where id = ?"}

    def test_in_lists_of_any_length_share_a_family(self) -> None:
        assert family_hash("select * from t where id in ($1)") == family_hash("select * from t where id in (1, 2, 3)")

    def test_multi_row_inserts_share_a_family(self) -> None:
        assert family_hash("insert into t (a, b) values ($1, $2)") == family_hash(
            "insert into t (a, b) values ($1, $2), ($3, $4)"
        )

    def test_different_tables_and_columns_stay_apart(self) -> None:
        hashes = {
            family_hash("select * from users where id = 1"),
            family_hash("select * from lexemes where id = 1"),
            family_hash("select * from users where email = 1"),
            family_hash("select id from users where id = 1"),
        }

        assert len(hashes) == 4

    def test_json_keys_and_quoted_identifiers_are_structure_not_literals(self) -> None:
        assert family_hash("select content->>'status' from t") != family_hash("select content->>'name' from t")
        assert family_hash('select "col 1" from t') != family_hash('select "col 2" from t')

    def test_digits_inside_identifiers_and_casts_are_kept(self) -> None:
        assert normalize("select t1.col2, created_at::date from t1 limit 10") == (
            "select t1.col2, created_at::date from t1 limit ?"
        )

    def test_an_apostrophe_inside_a_comment_does_not_swallow_the_query(self) -> None:
        users_x = "select id -- user's rows\nfrom users where id = 'x'"
        users_y = "select id -- user's rows\nfrom users where id = 'y'"
        orders_x = "select id -- user's rows\nfrom orders where total = 'x'"

        assert normalize(users_x) == "select id from users where id = ?"
        assert family_hash(users_x) == family_hash(users_y)
        assert family_hash(users_x) != family_hash(orders_x)

    def test_comment_only_differences_share_a_family(self) -> None:
        assert family_hash("select /* a */ 1") == family_hash("select /* it's b */ 1")
        assert family_hash("select 1 -- hi") == family_hash("select 1 -- bye")

    def test_comment_markers_inside_literals_are_just_literals(self) -> None:
        assert normalize("select * from t where a = '-- no' and b = '/* no */'") == (
            "select * from t where a = ? and b = ?"
        )

    def test_function_arity_is_kept(self) -> None:
        assert family_hash("select f($1)") != family_hash("select f($1, $2)")


class TestQueryFamilyRecording(LensQueriesTestCase):
    async def test_recorded_queries_carry_their_family_hash(self) -> None:
        await self._request()

        queries = await self._queries()

        assert queries[0].family_hash == family_hash(queries[0].payload()["sql"])
        assert queries[0].family_hash == queries[1].family_hash


class TestSlowQueries(LensQueriesTestCase):
    async def test_families_are_aggregated_and_sorted_by_their_slowest_run(self) -> None:
        await _query("select * from users where id = 1", 10, timedelta(minutes=30))
        latest = await _query("select * from users where id = 2", 30, timedelta(minutes=10))
        await _query("select * from lexemes where id = 1", 50)

        queries = (await slow_queries.slowest(DashboardRange.HOUR, NOW))["queries"]

        assert [query["max_ms"] for query in queries] == [50.0, 30.0]
        users = queries[1]
        assert users == {
            "family_hash": family_hash("select * from users where id = 1"),
            "uuid": latest,
            "sql": "select * from users where id = 2",
            "count": 2,
            "avg_ms": 20.0,
            "max_ms": 30.0,
        }

    async def test_only_the_five_slowest_families_are_returned(self) -> None:
        for index in range(7):
            await _query(f"select * from table_{chr(97 + index)} where id = 1", index)

        queries = (await slow_queries.slowest(DashboardRange.HOUR, NOW))["queries"]

        assert [query["max_ms"] for query in queries] == [6.0, 5.0, 4.0, 3.0, 2.0]

    async def test_entries_outside_the_range_or_without_a_family_are_ignored(self) -> None:
        await _query("select 1", 90, timedelta(hours=2))
        await _insert(EntryType.QUERY, {"sql": "select 2", "duration_ms": 80}, timedelta(minutes=5))
        await _insert(EntryType.REQUEST, {"duration_ms": 70}, timedelta(minutes=5), "not-a-query")

        assert await slow_queries.slowest(DashboardRange.HOUR, NOW) == {"queries": []}


class TestJobDashboard(LensQueriesTestCase):
    async def test_empty_range_has_zero_totals_and_no_failing_job(self) -> None:
        summary = await job_dashboard.summarize(DashboardRange.DAY, NOW)

        assert summary["totals"] == {"processed": 0, "failed": 0}
        assert summary["most_failing"] is None
        assert len(summary["buckets"]) == 24
        assert summary["buckets"][0] == {"start": "2026-09-26T12:00:00+00:00", "processed": 0, "failed": 0, "avg_ms": 0, "p95_ms": None}

    async def test_jobs_are_counted_bucketed_and_the_top_failure_named(self) -> None:
        await _job("send_email", "processed", timedelta(hours=23, minutes=30))
        await _job("send_email", "failed", timedelta(minutes=30))
        await _job("generate_audio", "failed", timedelta(minutes=20))
        await _job("generate_audio", "failed", timedelta(minutes=10))
        await _job("generate_audio", "failed", timedelta(hours=30))

        summary = await job_dashboard.summarize(DashboardRange.DAY, NOW)

        assert summary["totals"] == {"processed": 1, "failed": 3}
        assert summary["buckets"][0] == {"start": "2026-09-26T12:00:00+00:00", "processed": 1, "failed": 0, "avg_ms": 3.0, "p95_ms": 3.0}
        assert summary["buckets"][23]["failed"] == 3
        assert summary["most_failing"] == {"name": "generate_audio", "count": 2}
        assert summary["previous"] == {"totals": {"processed": 0, "failed": 1}}

    async def test_other_entry_types_are_ignored(self) -> None:
        await _insert(EntryType.REQUEST, {"status": "failed", "name": "x"}, timedelta(minutes=5))

        summary = await job_dashboard.summarize(DashboardRange.HOUR, NOW)

        assert summary["totals"] == {"processed": 0, "failed": 0}


class TestAggregationEndpoints(LensQueriesTestCase):
    ENDPOINTS = ("/lens/api/jobs/dashboard", "/lens/api/queries/slow")

    async def test_every_range_is_accepted(self) -> None:
        for endpoint in self.ENDPOINTS:
            for window in ("1h", "24h", "7d", "14d", "30d"):
                (await self.get(f"{endpoint}?range={window}")).assert_ok()

    async def test_unknown_ranges_are_rejected(self) -> None:
        for endpoint in self.ENDPOINTS:
            (await self.get(f"{endpoint}?range=2d")).assert_status(422)

    async def test_the_endpoints_return_the_agreed_shapes(self) -> None:
        now = datetime.now(UTC)
        await _query("select * from users where id = 1", 12, origin=now)
        await _job("send_email", "failed", origin=now)

        jobs = (await self.get("/lens/api/jobs/dashboard?range=1h")).json()
        slow = (await self.get("/lens/api/queries/slow?range=1h")).json()

        assert {"totals", "buckets", "most_failing"} <= set(jobs)
        assert jobs["most_failing"] == {"name": "send_email", "count": 1}
        assert set(slow["queries"][0]) == {"family_hash", "uuid", "sql", "count", "avg_ms", "max_ms"}

    async def test_the_endpoints_are_behind_the_lens_gate(self) -> None:
        Authorize.using(lambda request: False)

        for endpoint in self.ENDPOINTS:
            (await self.get(endpoint)).assert_status(403)
