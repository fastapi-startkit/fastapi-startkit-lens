from fastapi import HTTPException, Request, status

from fastapi_startkit_lens.http import resources
from fastapi_startkit_lens.storage.entry_query_options import EntryQueryOptions
from fastapi_startkit_lens.lens_service_provider import repository

BATCH_LIMIT = 200


async def index(request: Request) -> dict:
    options = EntryQueryOptions.from_request(request.query_params)
    entries = await repository().get(options)

    return {"entries": [resources.entry(model) for model in entries]}


async def show(uuid: str) -> dict:
    model = await repository().find(uuid)

    if model is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Entry not found")

    return {**resources.entry(model, full=True), "batch": await _batch(model)}


async def _batch(model) -> list[dict]:
    if not model.batch_id:
        return []

    related = await repository().get(EntryQueryOptions(batch_id=model.batch_id, limit=BATCH_LIMIT))

    return [resources.entry(entry) for entry in reversed(related) if str(entry.uuid) != str(model.uuid)]
