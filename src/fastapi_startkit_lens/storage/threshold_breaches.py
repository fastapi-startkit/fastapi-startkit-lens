from dataclasses import dataclass
from datetime import datetime

from fastapi_startkit.masoniteorm.models import Model

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.storage import job_dashboard, request_dashboard
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange, Window
from fastapi_startkit_lens.storage.threshold_model import Metric, ThresholdModel
from fastapi_startkit_lens.lens import Lens

REQUEST_METRICS = {Metric.REQUEST_P95_MS, Metric.ERROR_RATE}

SLOW_QUERIES = """
    with queries as (
        select cast(content->>'duration_ms' as double precision) as duration_ms
        from lens_entries
        where type = ? and created_at > ? and created_at <= ?
    )
    select limits.value as value,
           count(*) filter (where queries.duration_ms > limits.value) as breaches,
           max(queries.duration_ms) as current
    from unnest(cast(? as double precision[])) as limits(value)
    left join queries on true
    group by limits.value
"""


@dataclass(frozen=True)
class Series:
    current: float | None
    buckets: list[float | None]

    def breaches(self, value: float) -> int:
        return sum(1 for measured in self.buckets if measured is not None and measured > value)


@dataclass(frozen=True)
class SlowQueries:
    current: float | None
    breaches_by_value: dict[float, int]

    def breaches(self, value: float) -> int:
        return self.breaches_by_value[value]


async def evaluate(thresholds: list[ThresholdModel], window: DashboardRange, now: datetime | None = None) -> list[dict]:
    bounds = Window.ending(window, now)
    metrics = {Metric(threshold.metric) for threshold in thresholds}

    with Lens.without_recording():
        connection = Model.db_manager.connection(None)
        series = {}
        if Metric.QUERY_MS in metrics:
            series[Metric.QUERY_MS] = await _slow_queries(connection, bounds, _values(thresholds, Metric.QUERY_MS))
        if metrics & REQUEST_METRICS:
            series.update(await _request_series(connection, bounds))
        if Metric.FAILED_JOBS in metrics:
            series[Metric.FAILED_JOBS] = await _failed_job_series(connection, bounds)

    return [_evaluate(threshold, series[Metric(threshold.metric)]) for threshold in thresholds]


def _evaluate(threshold: ThresholdModel, measured: Series | SlowQueries) -> dict:
    value = float(threshold.value)

    return {
        "id": threshold.id,
        "metric": threshold.metric,
        "value": value,
        "label": threshold.label,
        "breaches": measured.breaches(value),
        "current": None if measured.current is None else round(float(measured.current), 2),
    }


def _values(thresholds: list[ThresholdModel], metric: Metric) -> list[float]:
    return sorted({float(threshold.value) for threshold in thresholds if threshold.metric == metric})


async def _slow_queries(connection, bounds: Window, values: list[float]) -> SlowQueries:
    rows = await connection.select(SLOW_QUERIES, [EntryType.QUERY, bounds.start, bounds.end, values])

    return SlowQueries(rows[0]["current"], {row["value"]: row["breaches"] for row in rows})


async def _request_series(connection, bounds: Window) -> dict[Metric, Series]:
    scope = [EntryType.REQUEST, bounds.start, bounds.end]
    totals = await connection.select_one(request_dashboard.TOTALS, scope)
    buckets = await connection.select(request_dashboard.BUCKETS, [*scope, *bounds.bucket_scope])

    return {
        Metric.REQUEST_P95_MS: Series(totals["p95"], [row["p95_ms"] for row in buckets]),
        Metric.ERROR_RATE: Series(_error_rate(totals), [_error_rate(row) for row in buckets]),
    }


async def _failed_job_series(connection, bounds: Window) -> Series:
    scope = [EntryType.JOB, bounds.start, bounds.end]
    totals = await connection.select_one(job_dashboard.TOTALS, scope)
    buckets = await connection.select(job_dashboard.BUCKETS, [*scope, *bounds.bucket_scope])

    return Series(totals[job_dashboard.FAILED], [row[job_dashboard.FAILED] for row in buckets])


def _error_rate(row: dict) -> float | None:
    count = row["ok"] + row["client_error"] + row["server_error"]

    return None if count == 0 else row["server_error"] * 100 / count
