from fastapi import HTTPException, Query, Request, Response, status

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.http import resources
from fastapi_startkit_lens.storage import exception_groups
from fastapi_startkit_lens.storage.entry_model import EntryModel
from fastapi_startkit_lens.storage.entry_query_options import EntryQueryOptions
from fastapi_startkit_lens.storage.exception_groups import GroupFilter, GroupStatus
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange
from fastapi_startkit_lens.lens import Lens
from fastapi_startkit_lens.lens_service_provider import repository

MAX_GROUPS = 100

MAX_SEARCH_CHARS = 200


async def index(request: Request) -> dict:
    options = EntryQueryOptions.from_request(request.query_params).for_type(EntryType.EXCEPTION)
    entries = await repository().get(options)

    return {"entries": [resources.entry(model) for model in entries]}


async def groups(
    window: str = Query(DashboardRange.DAY, alias="range"),
    limit: int = Query(5, ge=1, le=MAX_GROUPS),
    user: str | None = Query(None),
    search: str | None = Query(None, max_length=MAX_SEARCH_CHARS),
    state: str = Query(GroupStatus.ALL, alias="status"),
) -> dict:
    if state not in GroupStatus:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unknown status")

    filters = GroupFilter(user=user, search=search, status=GroupStatus(state))

    return await exception_groups.groups(_range(window), limit, filters=filters)


async def summary(
    window: str = Query(DashboardRange.DAY, alias="range"),
    user: str | None = Query(None),
) -> dict:
    return await exception_groups.summary(_range(window), user)


async def group(
    uuid: str,
    window: str = Query(DashboardRange.DAY, alias="range"),
    user: str | None = Query(None),
) -> dict:
    return await exception_groups.detail(await _exception(uuid), _range(window), user)


async def overview(
    uuid: str,
    window: str = Query(DashboardRange.DAY, alias="range"),
    user: str | None = Query(None),
) -> dict:
    return await exception_groups.overview(await _exception(uuid), _range(window), user)


async def resolve(family_hash: str, request: Request) -> Response:
    await _ensure_group(family_hash)
    viewer = await Lens.user(request) or {}
    await exception_groups.resolve(family_hash, viewer.get("id"))

    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def reopen(family_hash: str) -> Response:
    await _ensure_group(family_hash)
    await exception_groups.reopen(family_hash)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def ignore(family_hash: str, request: Request) -> Response:
    await _ensure_group(family_hash)
    viewer = await Lens.user(request) or {}
    await exception_groups.ignore(family_hash, viewer.get("id"))

    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def unignore(family_hash: str) -> Response:
    await _ensure_group(family_hash)
    await exception_groups.unignore(family_hash)

    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _exception(uuid: str) -> EntryModel:
    entry = await repository().find(uuid)

    if entry is None or entry.type != EntryType.EXCEPTION:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exception not found")

    return entry


async def _ensure_group(family_hash: str) -> None:
    if not await exception_groups.exists(family_hash):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exception group not found")


def _range(window: str) -> DashboardRange:
    if window not in DashboardRange:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unknown range")

    return DashboardRange(window)
