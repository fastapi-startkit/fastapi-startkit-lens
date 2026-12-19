import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from importlib import import_module
from unittest.mock import patch

import pytest
from fastapi_startkit.masoniteorm.migrations import Migration
from fastapi_startkit.masoniteorm.models import Model
from sqlalchemy.exc import DBAPIError

from fastapi_startkit_lens import EntryType, IncomingEntry, Lens
from fastapi_startkit_lens.config import LensConfig
from fastapi_startkit_lens.console.commands import BackfillDurationsCommand
from fastapi_startkit_lens.http.middleware import Authorize
from fastapi_startkit_lens.sql_fingerprint import family_hash, numbered, verb
from fastapi_startkit_lens.storage import DatabaseEntriesRepository, EntryModel, duration_backfill
from fastapi_startkit_lens.storage.query_dashboard import (
    SHAPE_ORDER,
    SHAPES,
    ShapeSort,
    shape,
    shapes,
    summarize,
)
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange
from tests.test_case import DatabaseTestCase
from tests.test_case import _require_postgres as require_postgres

DURATION_MIGRATION = import_module(
    "fastapi_startkit_lens.migrations.2026_09_30_000006_add_duration_ms_to_lens_entries_table"
)

AddDurationMsToLensEntriesTable = DURATION_MIGRATION.AddDurationMsToLensEntriesTable

DURATION_INDEXES = DURATION_MIGRATION.INDEXES

NOW = datetime(2026, 9, 27, 12, 0, tzinfo=UTC)

FIND_LEXEME = 'SELECT * FROM "lexemes" WHERE "lexemes"."id" = 7 LIMIT 1'

FIND_USER = "SELECT * FROM users WHERE id = 3"

INSERT_MEDIA = "INSERT INTO media (model_id, name) VALUES (1, 'a'), (2, 'b')"

REQUEST_ROUTE = "/api/lexemes/{lexeme}"

SHAPES_KEY_PREFIX = ["type", "created_at"]

INDEX_COLUMNS = re.compile(r"\(([^()]*)\)(?: INCLUDE \(([^()]*)\))?$", re.IGNORECASE)


class CatalogIndex(Model):
    __table__ = "pg_indexes"
    __primary_key__ = "indexname"


async def catalog_indexes(names) -> dict[str, CatalogIndex]:
    rows = await (
        CatalogIndex.join("pg_class", "pg_class.relname", "=", "pg_indexes.indexname")
        .join("pg_index", "pg_index.indexrelid", "=", "pg_class.oid")
        .where("pg_indexes.tablename", EntryModel.__table__)
        .where_in("pg_indexes.indexname", list(names))
        .select("pg_indexes.indexname", "pg_indexes.indexdef", "pg_index.indisvalid")
        .get()
    )

    return {row.indexname: row for row in rows}


def serves_shapes(definition: str, columns_read: set[str]) -> bool:
    keys, included = INDEX_COLUMNS.search(definition).groups()
    key_columns = [column.strip() for column in keys.split(",")]
    covered = {*key_columns, *(column.strip() for column in (included or "").split(","))}

    return key_columns[: len(SHAPES_KEY_PREFIX)] == SHAPES_KEY_PREFIX and columns_read <= covered


def _config() -> LensConfig:
    config = LensConfig()
    config.enabled = True
    config.watchers = {"requests": True, "queries": True, "jobs": True}
    config.slow_query_ms = 100.0
    return config


async def _insert(entry_type: str, content, ago: timedelta, **columns) -> str:
    created_at = NOW - ago
    entry_uuid = str(uuid.uuid4())

    await EntryModel.insert(
        {
            "uuid": entry_uuid,
            "type": entry_type,
            "content": content if isinstance(content, str) else json.dumps(content),
            "tags": json.dumps([]),
            "created_at": created_at,
            "updated_at": created_at,
            **columns,
        }
    )

    return entry_uuid


async def _query(
    sql: str,
    duration_ms: float,
    ago: timedelta = timedelta(minutes=5),
    batch_id: str | None = None,
    offset_ms: float | None = None,
    bindings: list | None = None,
) -> str:
    content = {"sql": sql, "duration_ms": duration_ms, "offset_ms": offset_ms, "bindings": bindings or []}

    return await _insert(
        EntryType.QUERY, content, ago, family_hash=family_hash(sql), batch_id=batch_id, duration_ms=duration_ms
    )


async def _request(batch_id: str, ago: timedelta = timedelta(minutes=5)) -> str:
    content = {"method": "GET", "path": "/api/lexemes/7", "route": REQUEST_ROUTE, "status_code": 200}

    return await _insert(EntryType.REQUEST, content, ago, batch_id=batch_id)


async def _job(batch_id: str, name: str = "app.tasks:generate_lexeme_audio") -> str:
    return await _insert(EntryType.JOB, {"name": name, "status": "processed"}, timedelta(minutes=5), batch_id=batch_id)


class QueriesPageTestCase(DatabaseTestCase):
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


class TestShapeSql:
    def test_placeholders_are_numbered_in_order(self) -> None:
        assert numbered("select * from \"a?\" where x->>'k?' = ? and id in (?)") == (
            "select * from \"a?\" where x->>'k?' = $1 and id in ($2)"
        )

    def test_the_verb_is_the_first_keyword(self) -> None:
        assert verb("/* hint */ insert into t values (1)") == "INSERT"
        assert verb("") is None


class TestDashboard(QueriesPageTestCase):
    async def test_an_empty_range_returns_zeros(self) -> None:
        summary = await summarize(DashboardRange.DAY, NOW)

        assert summary["range"] == {"start": "2026-09-26T12:00:00+00:00", "end": "2026-09-27T12:00:00+00:00"}
        assert summary["connection"] == "postgres"
        assert summary["slow_ms"] == 100.0
        assert summary["totals"] == {"count": 0, "avg_ms": None, "max_ms": None, "slow": 0}
        assert len(summary["buckets"]) == 24
        assert summary["buckets"][0] == {"start": "2026-09-26T12:00:00+00:00", "count": 0, "slow": 0}
        assert summary["n_plus_one"] == []

    async def test_totals_count_slow_queries_from_the_threshold(self) -> None:
        for duration in (10, 20, 100, 150):
            await _query(FIND_USER, duration)

        summary = await summarize(DashboardRange.DAY, NOW)

        assert summary["totals"] == {"count": 4, "avg_ms": 70.0, "max_ms": 150.0, "slow": 2}

    async def test_other_types_and_entries_outside_the_range_are_excluded(self) -> None:
        await _query(FIND_USER, 5, ago=timedelta(minutes=30))
        await _query(FIND_USER, 5, ago=timedelta(hours=2))
        await _query(FIND_USER, 5, ago=timedelta(minutes=-5))
        await _insert(EntryType.REQUEST, {"duration_ms": 5}, timedelta(minutes=10), duration_ms=5)

        summary = await summarize(DashboardRange.HOUR, NOW)

        assert summary["totals"]["count"] == 1

    async def test_queries_fall_into_their_bucket(self) -> None:
        await _query(FIND_USER, 5, ago=timedelta(hours=23, minutes=30))
        await _query(FIND_USER, 500, ago=timedelta(minutes=10))
        await _query(FIND_USER, 5, ago=timedelta(minutes=20))

        buckets = (await summarize(DashboardRange.DAY, NOW))["buckets"]

        assert buckets[0]["count"] == 1
        assert buckets[23] == {"start": "2026-09-27T11:00:00+00:00", "count": 2, "slow": 1}
        assert sum(bucket["count"] for bucket in buckets) == 3

    async def test_the_month_range_reaches_back_thirty_days(self) -> None:
        await _query(FIND_USER, 5, ago=timedelta(days=20))
        await _query(FIND_USER, 5, ago=timedelta(days=31))

        assert (await summarize(DashboardRange.MONTH, NOW))["totals"]["count"] == 1
        assert (await summarize(DashboardRange.WEEK, NOW))["totals"]["count"] == 0


class TestNPlusOne(QueriesPageTestCase):
    async def test_a_shape_repeated_three_times_in_a_request_is_reported(self) -> None:
        batch = str(uuid.uuid4())
        parent = await _request(batch)
        for offset in (0, 4, 8):
            await _query(FIND_LEXEME, 2, batch_id=batch, offset_ms=offset)

        [suspect] = (await summarize(DashboardRange.DAY, NOW))["n_plus_one"]

        assert suspect == {
            "family_hash": family_hash(FIND_LEXEME),
            "sql": 'SELECT * FROM "lexemes" WHERE "lexemes"."id" = $1 LIMIT $2',
            "count": 3,
            "window_ms": 10.0,
            "parent": {"type": "request", "uuid": parent, "summary": f"GET {REQUEST_ROUTE}"},
        }

    async def test_two_repeats_are_not_an_n_plus_one(self) -> None:
        batch = str(uuid.uuid4())
        await _request(batch)
        for _ in range(2):
            await _query(FIND_LEXEME, 2, batch_id=batch)
        await _query(FIND_LEXEME, 2, batch_id=str(uuid.uuid4()))

        assert (await summarize(DashboardRange.DAY, NOW))["n_plus_one"] == []

    async def test_a_job_parent_is_summarized_by_its_name(self) -> None:
        batch = "task-1:1"
        parent = await _job(batch)
        for _ in range(4):
            await _query(FIND_LEXEME, 2, batch_id=batch)

        [suspect] = (await summarize(DashboardRange.DAY, NOW))["n_plus_one"]

        assert suspect["count"] == 4
        assert suspect["window_ms"] is None
        assert suspect["parent"] == {"type": "job", "uuid": parent, "summary": "app.tasks:generate_lexeme_audio"}

    async def test_each_shape_is_reported_once_under_its_worst_parent_ordered_by_count(self) -> None:
        worst, milder, other = (str(uuid.uuid4()) for _ in range(3))
        for batch, sql, repeats in ((worst, FIND_LEXEME, 5), (milder, FIND_LEXEME, 3), (other, FIND_USER, 4)):
            await _request(batch)
            for _ in range(repeats):
                await _query(sql, 1, batch_id=batch)

        suspects = (await summarize(DashboardRange.DAY, NOW))["n_plus_one"]

        assert [(s["family_hash"], s["count"]) for s in suspects] == [
            (family_hash(FIND_LEXEME), 5),
            (family_hash(FIND_USER), 4),
        ]


class TestShapes(QueriesPageTestCase):
    async def _seed(self) -> None:
        for _ in range(3):
            await _query(FIND_USER, 10)
        await _query(FIND_LEXEME, 300)
        await _query(INSERT_MEDIA, 20)
        await _query(INSERT_MEDIA, 30)
        await _query(FIND_LEXEME, 5, ago=timedelta(days=2))

    async def test_shapes_are_sorted_by_total_time_by_default(self) -> None:
        await self._seed()

        result = await shapes(DashboardRange.DAY, ShapeSort.TOTAL, 100, NOW)

        assert result["total"] == 3
        assert result["shapes"][0] == {
            "family_hash": family_hash(FIND_LEXEME),
            "sql": 'SELECT * FROM "lexemes" WHERE "lexemes"."id" = $1 LIMIT $2',
            "verb": "SELECT",
            "calls": 1,
            "avg_ms": 300.0,
            "max_ms": 300.0,
            "total_ms": 300.0,
            "slow": True,
        }
        assert [row["total_ms"] for row in result["shapes"]] == [300.0, 50.0, 30.0]
        assert result["shapes"][1]["sql"] == "INSERT INTO media (model_id, name) VALUES ($1, $2)"
        assert result["shapes"][1]["slow"] is False

    async def test_shapes_can_be_sorted_by_slowest_and_calls(self) -> None:
        await self._seed()

        slowest = await shapes(DashboardRange.DAY, ShapeSort.SLOWEST, 100, NOW)
        calls = await shapes(DashboardRange.DAY, ShapeSort.CALLS, 100, NOW)

        assert [row["max_ms"] for row in slowest["shapes"]] == [300.0, 30.0, 10.0]
        assert [row["calls"] for row in calls["shapes"]] == [3, 2, 1]

    async def test_the_limit_keeps_the_total(self) -> None:
        await self._seed()

        result = await shapes(DashboardRange.DAY, ShapeSort.TOTAL, 1, NOW)

        assert result["total"] == 3
        assert len(result["shapes"]) == 1

    async def test_an_empty_range_has_no_shapes(self) -> None:
        assert await shapes(DashboardRange.HOUR, ShapeSort.TOTAL, 100, NOW) == {"total": 0, "shapes": []}

    async def _columns_read(self) -> set[str]:
        schema = Model.db_manager.get_schema_builder()
        words = {word for order in SHAPE_ORDER.values() for word in re.findall(r"\w+", SHAPES.format(order=order))}
        return {word for word in words if await schema.has_column(EntryModel.__table__, word)}

    async def test_an_index_keyed_on_type_then_created_at_covers_every_column_the_shapes_query_reads(self) -> None:
        columns_read = await self._columns_read()
        indexes = await catalog_indexes(DURATION_INDEXES)

        assert {"type", "created_at", "family_hash", "duration_ms"} <= columns_read
        assert any(serves_shapes(index.indexdef, columns_read) for index in indexes.values())

    async def test_an_index_that_only_includes_the_range_columns_does_not_serve_the_shapes_query(self) -> None:
        columns_read = await self._columns_read()
        include_only = (
            "CREATE INDEX wrong ON lens_entries USING btree (duration_ms) INCLUDE (type, created_at, family_hash)"
        )
        keyed_elsewhere = (
            "CREATE INDEX wrong ON lens_entries USING btree (created_at, type) INCLUDE (family_hash, duration_ms)"
        )

        assert not serves_shapes(include_only, columns_read)
        assert not serves_shapes(keyed_elsewhere, columns_read)


class TestShapeDetail(QueriesPageTestCase):
    async def test_the_detail_lists_timings_and_the_latest_twenty_samples(self) -> None:
        batch = str(uuid.uuid4())
        parent = await _request(batch)
        for minutes in range(25):
            await _query(FIND_USER, 10 + minutes, ago=timedelta(minutes=minutes + 1), batch_id=batch)
        await _query(FIND_USER, 999, ago=timedelta(days=3))

        detail = await shape(family_hash(FIND_USER), DashboardRange.DAY, NOW)

        assert detail["sql"] == "SELECT * FROM users WHERE id = $1"
        assert (detail["calls"], detail["avg_ms"], detail["max_ms"], detail["total_ms"]) == (25, 22.0, 34.0, 550.0)
        assert len(detail["samples"]) == 20
        assert detail["samples"][0]["duration_ms"] == 10.0
        assert detail["samples"][0]["slow"] is False
        assert detail["samples"][0]["parent"] == {"type": "request", "uuid": parent, "summary": f"GET {REQUEST_ROUTE}"}

    async def test_a_sample_without_a_parent_has_none(self) -> None:
        await _query(FIND_USER, 150)

        [sample] = (await shape(family_hash(FIND_USER), DashboardRange.DAY, NOW))["samples"]

        assert sample["parent"] is None
        assert sample["slow"] is True

    async def test_a_known_shape_outside_the_range_has_zero_calls(self) -> None:
        await _query(FIND_USER, 5, ago=timedelta(days=3))

        detail = await shape(family_hash(FIND_USER), DashboardRange.DAY, NOW)

        assert (detail["calls"], detail["total_ms"], detail["samples"]) == (0, 0.0, [])

    async def test_an_unknown_shape_is_none(self) -> None:
        assert await shape("missing", DashboardRange.DAY, NOW) is None


class TestUntranslatableLegacyRows(QueriesPageTestCase):
    async def _seed(self) -> str:
        batch = str(uuid.uuid4())
        await _request(batch)
        for offset in (0, 1):
            await _query(FIND_LEXEME, 2, batch_id=batch, offset_ms=offset, bindings=["nul\x00byte"])
        await _query(FIND_LEXEME, 2, batch_id=batch, offset_ms=2, bindings=["lone\ud800surrogate"])
        await _query(FIND_LEXEME, 2, batch_id=batch, offset_ms=3)

        return batch

    async def test_every_read_survives_nul_and_surrogate_rows(self) -> None:
        await self._seed()
        stored = [entry.content["bindings"] for entry in await EntryModel.where("type", EntryType.QUERY).get()]
        assert ["nul\x00byte"] in stored
        assert ["lone\ud800surrogate"] in stored

        listed = await shapes(DashboardRange.MONTH, ShapeSort.TOTAL, 100, NOW)
        detail = await shape(family_hash(FIND_LEXEME), DashboardRange.MONTH, NOW)

        assert listed["shapes"][0]["calls"] == 4
        assert detail["calls"] == 4
        assert len(detail["samples"]) == 4

    async def test_untranslatable_rows_still_count_but_leave_the_window_to_readable_rows(self) -> None:
        await self._seed()

        [suspect] = (await summarize(DashboardRange.DAY, NOW))["n_plus_one"]

        assert suspect["count"] == 4
        assert suspect["window_ms"] == 2.0
        assert suspect["sql"] == 'SELECT * FROM "lexemes" WHERE "lexemes"."id" = $1 LIMIT $2'


class TestDurationColumn(QueriesPageTestCase):
    async def test_stored_entries_copy_their_duration(self) -> None:
        await DatabaseEntriesRepository().store(
            [
                IncomingEntry.make(EntryType.QUERY, {"sql": FIND_USER, "duration_ms": 12.5}),
                IncomingEntry.make(EntryType.LOG, {"message": "hi"}),
            ]
        )

        entries = await EntryModel.order_by("id").get()

        assert [entry.duration_ms for entry in entries] == [12.5, None]

    async def _legacy(self) -> None:
        await _insert(EntryType.QUERY, {"sql": FIND_USER, "duration_ms": 7}, timedelta(minutes=1))
        await _insert(EntryType.QUERY, {"sql": FIND_USER, "duration_ms": 9, "bindings": ["\x00"]}, timedelta(minutes=1))
        await _insert(EntryType.LOG, {"message": "hi"}, timedelta(minutes=1))

    async def test_the_backfill_is_a_dry_run_unless_applied(self) -> None:
        await self._legacy()

        assert await duration_backfill.backfill() == 2
        assert [entry.duration_ms for entry in await EntryModel.order_by("id").get()] == [None, None, None]

        assert await duration_backfill.backfill(apply=True) == 2
        assert [entry.duration_ms for entry in await EntryModel.order_by("id").get()] == [7.0, 9.0, None]
        assert await duration_backfill.backfill() == 0

    async def test_the_backfill_walks_every_chunk(self) -> None:
        await self._legacy()

        with patch.object(duration_backfill, "CHUNK", 1):
            assert await duration_backfill.backfill(apply=True) == 2

    async def test_the_command_reports_a_dry_run(self) -> None:
        await self._legacy()
        command = BackfillDurationsCommand()

        with (
            patch.object(BackfillDurationsCommand, "option", return_value=False),
            patch.object(BackfillDurationsCommand, "line") as line,
        ):
            await command.handle_async()

        assert "Would fill <info>2</info>" in line.call_args_list[0].args[0]
        assert "Dry run" in line.call_args_list[-1].args[0]


class TestDurationMigration(DatabaseTestCase):
    async def asyncStartTestRun(self):
        await require_postgres()

    async def asyncStopTestRun(self):
        await self._migration().up()
        await EntryModel.where("id", ">", 0).delete()
        await Model.db_manager.clear()

    def _migration(self, dry: bool = False) -> Migration:
        schema = Model.db_manager.get_schema_builder()
        schema._dry = dry

        return AddDurationMsToLensEntriesTable(connection="default", schema=schema)

    async def _indexes(self) -> dict[str, CatalogIndex]:
        return await catalog_indexes(DURATION_INDEXES)

    async def _has_duration_column(self) -> bool:
        return await Model.db_manager.get_schema_builder().has_column("lens_entries", "duration_ms")

    def _assert_fully_migrated(self, indexes: dict[str, CatalogIndex]) -> None:
        assert set(indexes) == set(DURATION_INDEXES)
        assert all(index.indisvalid for index in indexes.values())
        assert all("duration_ms" in index.indexdef for index in indexes.values())

    async def test_running_up_twice_is_harmless(self) -> None:
        await self._migration().up()
        await self._migration().up()

        assert await self._has_duration_column()
        self._assert_fully_migrated(await self._indexes())

    async def test_a_rerun_after_the_column_was_added_completes(self) -> None:
        await self._migration().down()
        async with await Model.db_manager.get_schema_builder().table(EntryModel.__table__) as table:
            table.double("duration_ms", nullable=True)

        await self._migration().up()

        self._assert_fully_migrated(await self._indexes())

    async def test_an_invalid_index_left_by_a_failed_build_is_rebuilt(self) -> None:
        covering = next(iter(DURATION_INDEXES))
        await self._migration().down()
        await _insert(EntryType.QUERY, {"sql": FIND_USER}, timedelta(minutes=1))
        await _insert(EntryType.QUERY, {"sql": FIND_USER}, timedelta(minutes=1))

        with pytest.raises(DBAPIError):
            await self._migration()._outside_transaction(
                f"create unique index concurrently {covering} on lens_entries (type, created_at)"
            )

        assert (await self._indexes())[covering].indisvalid is False

        await EntryModel.where("type", EntryType.QUERY).delete()
        await self._migration().up()

        self._assert_fully_migrated(await self._indexes())

    async def test_a_dry_run_changes_nothing(self) -> None:
        await self._migration().down()

        await self._migration(dry=True).up()

        assert not await self._has_duration_column()
        assert await self._indexes() == {}


class TestEndpoints(QueriesPageTestCase):
    async def test_the_dashboard_accepts_every_range(self) -> None:
        for window in ("1h", "24h", "7d", "14d", "30d"):
            response = await self.get(f"/lens/api/queries/dashboard?range={window}")

            response.assert_ok()
            assert set(response.json()) == {"range", "connection", "slow_ms", "totals", "buckets", "n_plus_one"}

    async def test_unknown_ranges_and_sorts_are_rejected(self) -> None:
        (await self.get("/lens/api/queries/dashboard?range=2d")).assert_status(422)
        (await self.get("/lens/api/queries/shapes?sort=newest")).assert_status(422)

    async def test_shapes_accept_every_sort(self) -> None:
        recorded = IncomingEntry.make(EntryType.QUERY, {"sql": FIND_USER, "duration_ms": 5})
        recorded.family_hash = family_hash(FIND_USER)
        await DatabaseEntriesRepository().store([recorded])

        for sort in ("total", "slowest", "calls"):
            response = await self.get(f"/lens/api/queries/shapes?range=1h&sort={sort}&limit=100")

            response.assert_ok()
            assert response.json()["total"] == 1

    async def test_an_unknown_shape_is_not_found(self) -> None:
        (await self.get("/lens/api/queries/shapes/missing")).assert_status(404)

    async def test_the_queries_page_serves_the_dashboard(self) -> None:
        response = await self.get("/lens/queries?shape=abc")

        response.assert_ok()
        assert "<title>Lens</title>" in response.text

    async def test_the_endpoints_are_behind_the_lens_gate(self) -> None:
        Authorize.using(lambda request: False)

        for path in ("/lens/queries", "/lens/api/queries/dashboard", "/lens/api/queries/shapes"):
            (await self.get(path)).assert_status(403)
