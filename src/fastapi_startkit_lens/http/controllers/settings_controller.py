from datetime import UTC, datetime

from fastapi import HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, StrictBool, field_validator

from fastapi_startkit_lens.storage import prune_schedule, storage_stats, time_display
from fastapi_startkit_lens.storage.prune_schedule import Frequency, RetentionHours
from fastapi_startkit_lens.storage.time_display import Clock
from fastapi_startkit_lens.lens import Lens

DELETE_CONFIRMATION = "delete"

DELETING_ROLES = {"owner", "admin"}


class SettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool
    hours: RetentionHours
    frequency: Frequency
    keep_exceptions: StrictBool
    timezone: str
    clock: Clock

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, timezone: str) -> str:
        if not time_display.is_timezone(timezone):
            raise ValueError("Choose a timezone from the list")
        return timezone


class ClearRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation: str = ""


async def show(request: Request) -> dict:
    schedule = await prune_schedule.current()

    return {
        "stats": await storage_stats.summary(),
        "schedule": schedule.describe(datetime.now(UTC)),
        "display": (await time_display.current()).describe(),
        "can_delete": await _is_owner_or_admin(request),
    }


async def update(request: Request, body: SettingsRequest) -> dict:
    if not await _is_owner_or_admin(request):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only an owner or admin can change settings")

    await prune_schedule.upsert(
        {
            **prune_schedule.schedule_values(body.enabled, body.hours, body.frequency, body.keep_exceptions),
            **time_display.display_values(body.timezone, body.clock),
        }
    )

    return {
        "schedule": (await prune_schedule.current()).describe(datetime.now(UTC)),
        "display": (await time_display.current()).describe(),
    }


async def clear(request: Request, body: ClearRequest) -> dict:
    from fastapi_startkit_lens.lens_service_provider import repository

    if not await _is_owner_or_admin(request):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only an owner or admin can delete entries")

    if body.confirmation != DELETE_CONFIRMATION:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"Type {DELETE_CONFIRMATION} to confirm"
        )

    return {"removed": await repository().clear()}


async def _is_owner_or_admin(request: Request) -> bool:
    user = await Lens.user(request) or {}

    return user.get("role") in DELETING_ROLES
