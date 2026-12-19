from fastapi import Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.http import resources
from fastapi_startkit_lens.http.dashboard_range import dashboard_range
from fastapi_startkit_lens.http.controllers import home_controller
from fastapi_startkit_lens.storage import query_dashboard, slow_queries
from fastapi_startkit_lens.storage.entry_query_options import EntryQueryOptions
from fastapi_startkit_lens.storage.query_dashboard import MAX_SHAPES, ShapeSort
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange
from fastapi_startkit_lens.lens_service_provider import repository


async def index(request: Request) -> dict:
    options = EntryQueryOptions.from_request(request.query_params).for_type(EntryType.QUERY)
    entries = await repository().get(options)

    return {"entries": [resources.entry(model) for model in entries]}


async def show(request: Request, uuid: str) -> HTMLResponse:
    model = await repository().find(uuid)

    if model is None or model.type != EntryType.QUERY:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Query not found")

    return await home_controller.index(request)


async def slow(window: DashboardRange = Depends(dashboard_range)) -> dict:
    return await slow_queries.slowest(window)


async def dashboard(window: DashboardRange = Depends(dashboard_range)) -> dict:
    return await query_dashboard.summarize(window)


async def shapes(
    window: DashboardRange = Depends(dashboard_range),
    sort: str = ShapeSort.TOTAL,
    limit: int = 100,
) -> dict:
    if sort not in ShapeSort:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unknown sort")

    return await query_dashboard.shapes(window, ShapeSort(sort), max(1, min(limit, MAX_SHAPES)))


async def shape(family_hash: str, window: DashboardRange = Depends(dashboard_range)) -> dict:
    detail = await query_dashboard.shape(family_hash, window)

    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Query shape not found")

    return detail
