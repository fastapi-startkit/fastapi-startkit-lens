from datetime import datetime

from fastapi import Depends, HTTPException, Query, status

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.http import resources
from fastapi_startkit_lens.http.dashboard_range import dashboard_range
from fastapi_startkit_lens.storage import log_dashboard, log_list, log_related
from fastapi_startkit_lens.storage.log_levels import LEVELS
from fastapi_startkit_lens.storage.log_list import MAX_LIMIT, LogListQuery
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange
from fastapi_startkit_lens.lens_service_provider import repository


async def index(
    window: DashboardRange = Depends(dashboard_range),
    level: list[str] = Query(default_factory=list),
    logger: str = "",
    search: str = "",
    before_at: datetime | None = None,
    before_id: int | None = None,
    limit: int = 50,
) -> dict:
    if (before_at is None) != (before_id is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="before_at and before_id go together"
        )

    if unknown := [name for name in level if name not in LEVELS]:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"Unknown level {unknown[0]}")

    result = await log_list.page(
        LogListQuery(
            window=window,
            levels=tuple(level),
            logger=logger,
            search=search,
            before_at=before_at,
            before_id=before_id,
            limit=max(1, min(limit, MAX_LIMIT)),
        )
    )

    return {"has_more": result["has_more"], "entries": [resources.log_entry(model) for model in result["entries"]]}


async def dashboard(window: DashboardRange = Depends(dashboard_range)) -> dict:
    return await log_dashboard.summarize(window)


async def loggers(window: DashboardRange = Depends(dashboard_range)) -> dict:
    return {"loggers": await log_list.loggers(window)}


async def related(uuid: str) -> dict:
    model = await repository().find(uuid)

    if model is None or model.type != EntryType.LOG:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Log not found")

    return await log_related.find(model)
