from datetime import datetime
from enum import StrEnum

from fastapi_startkit.masoniteorm import Model


class Metric(StrEnum):
    QUERY_MS = "query_ms"
    REQUEST_P95_MS = "request_p95_ms"
    ERROR_RATE = "error_rate"
    FAILED_JOBS = "failed_jobs"


LABELS = {
    Metric.QUERY_MS: "Query slower than {value}ms",
    Metric.REQUEST_P95_MS: "Request p95 slower than {value}ms",
    Metric.ERROR_RATE: "Error rate above {value}%",
    Metric.FAILED_JOBS: "More than {value} failed jobs",
}

ONE_HOUR_MS = 3_600_000

MAXIMUMS = {
    Metric.QUERY_MS: ONE_HOUR_MS,
    Metric.REQUEST_P95_MS: ONE_HOUR_MS,
    Metric.ERROR_RATE: 100,
    Metric.FAILED_JOBS: 100_000,
}

WHOLE_NUMBER_METRICS = {Metric.FAILED_JOBS}


def readable(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(float(value))


class ThresholdModel(Model):
    __table__ = "lens_thresholds"
    __timestamps__ = False

    id: int
    metric: str
    value: float
    created_at: datetime

    @property
    def label(self) -> str:
        return LABELS[Metric(self.metric)].format(value=readable(self.value))
