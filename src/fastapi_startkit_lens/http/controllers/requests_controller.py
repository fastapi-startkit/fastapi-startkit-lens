from fastapi import Depends, HTTPException, Query, status

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.http import resources
from fastapi_startkit_lens.http.dashboard_range import dashboard_range
from fastapi_startkit_lens.storage import request_context, request_dashboard, request_list
from fastapi_startkit_lens.storage.request_dashboard import UNMATCHED_METHOD, DashboardRange, RouteScope
from fastapi_startkit_lens.storage.request_list import (
    MAX_LIMIT,
    RequestFilter,
    RequestListQuery,
    StatusClass,
)
from fastapi_startkit_lens.storage.threshold_model import Metric, ThresholdModel
from fastapi_startkit_lens.lens_service_provider import repository


async def index(
    window: str | None = Query(None, alias="range"),
    status_filter: str = Query(RequestFilter.ALL, alias="filter"),
    search: str = "",
    batch_id: str | None = None,
    method: str | None = None,
    route: str | None = None,
    user: str | None = None,
    status_class: str | None = Query(None, alias="status"),
    min_duration_ms: float | None = Query(None, ge=0),
    before_id: int | None = None,
    limit: int = 50,
) -> dict:
    if status_class is not None and status_class not in StatusClass:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unknown status")

    query = RequestListQuery(
        window=dashboard_range(window) if window else None,
        filter=_request_filter(status_filter),
        search=search,
        batch_id=batch_id,
        route=_route_scope(method, route) if method else None,
        user=user or None,
        status=StatusClass(status_class) if status_class else None,
        min_duration_ms=min_duration_ms,
        before_id=before_id,
        limit=max(1, min(limit, MAX_LIMIT)),
    )
    result = await request_list.page(query)

    return {
        "total": result["total"],
        "has_more": result["has_more"],
        "entries": [resources.request_entry(model) for model in result["entries"]],
    }


async def routes(
    window: DashboardRange = Depends(dashboard_range),
    status_filter: str = Query(RequestFilter.ALL, alias="filter"),
    search: str = "",
) -> dict:
    query = RequestListQuery(window=window, filter=_request_filter(status_filter), search=search)

    return {"routes": await request_list.routes(query)}


def _request_filter(value: str) -> RequestFilter:
    if value not in RequestFilter:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unknown filter")

    return RequestFilter(value)


async def dashboard(window: DashboardRange = Depends(dashboard_range)) -> dict:
    return await request_dashboard.summarize(window)


async def route_summary(
    method: str,
    route: str | None = None,
    user: str | None = None,
    window: DashboardRange = Depends(dashboard_range),
) -> dict:
    summary = await request_dashboard.summarize_route(window, _route_scope(method, route), user or None)
    threshold = await ThresholdModel.where("metric", Metric.REQUEST_P95_MS).order_by("value").first()

    return {**summary, "threshold_ms": threshold.value if threshold else None}


def _route_scope(method: str, route: str | None) -> RouteScope:
    scope = RouteScope.of(method.upper(), route)

    if scope.method != UNMATCHED_METHOD and not scope.route:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Missing route")

    return scope


async def context(uuid: str) -> dict:
    model = await repository().find(uuid)

    if model is None or model.type != EntryType.REQUEST:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Request not found")

    return await request_context.build(model)
