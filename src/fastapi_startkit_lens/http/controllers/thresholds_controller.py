from fastapi import Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, model_validator

from fastapi_startkit_lens.http.dashboard_range import dashboard_range
from fastapi_startkit_lens.storage import threshold_breaches
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange
from fastapi_startkit_lens.storage.threshold_model import (
    MAXIMUMS,
    WHOLE_NUMBER_METRICS,
    Metric,
    ThresholdModel,
    readable,
)
from fastapi_startkit_lens.lens import Lens


class ThresholdRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: Metric
    value: StrictFloat = Field(gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def value_fits_the_metric(self) -> "ThresholdRequest":
        if self.value > MAXIMUMS[self.metric]:
            raise ValueError(f"{self.metric} cannot exceed {readable(MAXIMUMS[self.metric])}")
        if self.metric in WHOLE_NUMBER_METRICS and not self.value.is_integer():
            raise ValueError(f"{self.metric} must be a whole number")
        return self


async def index(window: DashboardRange = Depends(dashboard_range)) -> dict:
    with Lens.without_recording():
        thresholds = list(await ThresholdModel.order_by("id").get())

    return {"thresholds": await threshold_breaches.evaluate(thresholds, window)}


async def store(request: Request, body: ThresholdRequest) -> dict:
    user = await Lens.user(request) or {}

    with Lens.without_recording():
        threshold = await ThresholdModel.create(
            {"metric": str(body.metric), "value": body.value, "created_by": user.get("id")}
        )
        threshold = await ThresholdModel.find(threshold.id)

    [evaluated] = await threshold_breaches.evaluate([threshold], DashboardRange.DAY)

    return evaluated


async def destroy(threshold_id: int) -> Response:
    with Lens.without_recording():
        threshold = await ThresholdModel.find(threshold_id)
        if threshold is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Threshold not found")
        await ThresholdModel.where("id", threshold_id).delete()

    return Response(status_code=status.HTTP_204_NO_CONTENT)
