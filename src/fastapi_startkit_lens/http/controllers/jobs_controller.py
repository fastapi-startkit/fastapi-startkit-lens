import logging
from importlib import import_module

from fastapi import Depends, HTTPException, Query, Request, status
from fastapi_startkit.application import app
from pydantic import BaseModel

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.http import resources
from fastapi_startkit_lens.http.dashboard_range import dashboard_range
from fastapi_startkit_lens.storage import job_dashboard, job_detail, job_runs
from fastapi_startkit_lens.storage.entry_query_options import EntryQueryOptions
from fastapi_startkit_lens.storage.job_runs import MAX_LIMIT, JobRunsQuery, JobStatus, RetryOutcome
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange
from fastapi_startkit_lens.lens import Lens
from fastapi_startkit_lens.lens_service_provider import repository

RETRY_REFUSALS = {
    RetryOutcome.UNAVAILABLE: (status.HTTP_409_CONFLICT, "This job can no longer be retried"),
    RetryOutcome.UNREPLAYABLE: (status.HTTP_422_UNPROCESSABLE_CONTENT, "This job could not be re-enqueued"),
}

logger = logging.getLogger(__name__)


async def index(request: Request) -> dict:
    options = EntryQueryOptions.from_request(request.query_params).for_type(EntryType.JOB)
    entries = await repository().get(options)

    return {"entries": [resources.entry(model) for model in entries]}


async def dashboard(window: DashboardRange = Depends(dashboard_range)) -> dict:
    return await job_dashboard.summarize(window)


async def classes(window: DashboardRange = Depends(dashboard_range)) -> dict:
    return await job_dashboard.classes(window)


async def runs(
    window: DashboardRange = Depends(dashboard_range),
    status_filter: str = Query(JobStatus.ALL, alias="status"),
    search: str = "",
    queue: str = "",
    before_id: int | None = None,
    limit: int = 50,
) -> dict:
    query = JobRunsQuery(
        window=window,
        status=_status(status_filter),
        search=search,
        queue=queue,
        before_id=before_id,
        limit=max(1, min(limit, MAX_LIMIT)),
    )
    result = await job_runs.page(query)

    return {
        "total": result["total"],
        "has_more": result["has_more"],
        "entries": [resources.job_run(model) for model in result["entries"]],
    }


class RetryFilter(BaseModel):
    range: str = "24h"
    search: str = ""
    queue: str = ""


async def retryable(window: DashboardRange = Depends(dashboard_range), search: str = "", queue: str = "") -> dict:
    query = JobRunsQuery(window=window, status=JobStatus.FAILED, search=search, queue=queue)

    return {"count": await job_runs.retryable_count(query), "batch": job_runs.RETRY_BATCH}


async def retry(payload: RetryFilter) -> dict:
    query = JobRunsQuery(
        window=dashboard_range(payload.range), status=JobStatus.FAILED, search=payload.search, queue=payload.queue
    )

    return await job_runs.retry_failed(query, _enqueuer())


async def show(uuid: str) -> dict:
    return await job_detail.build(await _job(uuid))


async def retry_one(uuid: str) -> dict:
    model = await _job(uuid)
    outcome = await job_runs.retry_one(str(model.uuid), _enqueuer())

    if outcome in RETRY_REFUSALS:
        code, detail = RETRY_REFUSALS[outcome]
        raise HTTPException(status_code=code, detail=detail)

    return {"retried": 1}


async def _job(uuid: str):
    model = await repository().find(uuid)

    if model is None or model.type != EntryType.JOB:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")

    return model


def _enqueuer():
    broker = _broker()

    if broker is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Queue is not available")

    async def enqueue(name: str, args: list, kwargs: dict) -> bool:
        task = broker.find_task(name)

        if task is None:
            return False

        try:
            await task.kiq(*args, **kwargs)
        except Exception:
            logger.exception("Unable to re-enqueue job %s", name)
            return False

        return True

    return enqueue


def _broker():
    if not app().has("broker"):
        return None

    for module in Lens.config.job_modules:
        import_module(module)

    return app().make("broker")


def _status(value: str) -> JobStatus:
    if value not in JobStatus:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unknown status")

    return JobStatus(value)
