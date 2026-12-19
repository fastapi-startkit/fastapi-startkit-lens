from fastapi import HTTPException, Query, status

from fastapi_startkit_lens.storage.request_dashboard import DashboardRange


def dashboard_range(window: str = Query(DashboardRange.DAY, alias="range")) -> DashboardRange:
    if window not in DashboardRange:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unknown range")

    return DashboardRange(window)
