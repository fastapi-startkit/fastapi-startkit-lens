from fastapi import Depends, HTTPException, Query, status

from fastapi_startkit_lens.http.dashboard_range import dashboard_range
from fastapi_startkit_lens.storage import outgoing_dashboard
from fastapi_startkit_lens.storage.outgoing_dashboard import CallFilter
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange


async def dashboard(
    window: DashboardRange = Depends(dashboard_range),
    call_filter: str = Query(CallFilter.ALL, alias="filter"),
) -> dict:
    if call_filter not in CallFilter:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unknown filter")

    return await outgoing_dashboard.summarize(window, CallFilter(call_filter))


async def show(uuid: str) -> dict:
    call = await outgoing_dashboard.show(uuid)

    if call is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Outgoing request not found")

    return call
