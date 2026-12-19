import time
from dataclasses import dataclass, field

ROOT_SPAN = "request"


@dataclass
class Timeline:
    started_at: float = field(default_factory=time.perf_counter)
    handler: str | None = None
    route_entered_at: float | None = None
    endpoint_returned_at: float | None = None
    route_returned_at: float | None = None

    def enter_route(self, handler: str) -> None:
        self.handler = handler
        self.route_entered_at = time.perf_counter()

    def return_endpoint(self) -> None:
        self.endpoint_returned_at = time.perf_counter()

    def return_route(self) -> None:
        self.route_returned_at = time.perf_counter()

    def offset_ms(self, moment: float) -> float:
        return round((moment - self.started_at) * 1000, 2)

    def spans(self, label: str, duration_ms: float) -> list[dict]:
        route_entered = self._offset(self.route_entered_at)
        endpoint_returned = self._offset(self.endpoint_returned_at)
        route_returned = self._offset(self.route_returned_at)
        handler_ended = endpoint_returned if endpoint_returned is not None else route_returned

        stages = [
            ("middleware", "middleware", "before", 0.0, duration_ms if route_entered is None else route_entered),
            ("handler", "handler", self.handler, route_entered, handler_ended),
            ("serialize", "serialize", "Serialize response", endpoint_returned, route_returned),
            ("middleware_after", "middleware", "after", route_returned, duration_ms),
        ]

        return [
            _span(ROOT_SPAN, ROOT_SPAN, label, None, 0.0, duration_ms),
            *(
                _span(span_id, kind, stage_label, ROOT_SPAN, start, end)
                for span_id, kind, stage_label, start, end in stages
                if start is not None and end is not None
            ),
        ]

    def _offset(self, moment: float | None) -> float | None:
        return None if moment is None else self.offset_ms(moment)


def _span(span_id: str, kind: str, label: str | None, parent: str | None, start: float, end: float) -> dict:
    return {
        "id": span_id,
        "kind": kind,
        "label": label or kind,
        "parent": parent,
        "start_ms": round(start, 2),
        "duration_ms": round(max(end - start, 0.0), 2),
    }
