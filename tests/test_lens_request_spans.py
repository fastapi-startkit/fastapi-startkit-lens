import asyncio

import pytest
from fastapi import APIRouter, FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel

from fastapi_startkit_lens import EntryType, Lens
from fastapi_startkit_lens.http.lens_route import LensRoute, handler_name
from fastapi_startkit_lens.storage import EntryModel
from fastapi_startkit_lens.timeline import Timeline
from fastapi_startkit_lens.watchers.request_watcher import LensMiddleware
from tests.test_lens_queries import LensQueriesTestCase, _config, _select_seven

LIFECYCLE = ["request", "middleware", "handler", "serialize", "middleware"]


class Greeting(BaseModel):
    message: str


async def queries_then_greet() -> Greeting:
    await _select_seven()
    await _select_seven()
    return Greeting(message="hello")


def greet_synchronously() -> dict:
    return {"message": "hello"}


async def refuse() -> dict:
    await _select_seven()
    raise HTTPException(status_code=409, detail="conflict")


async def explode() -> dict:
    raise RuntimeError("boom")


def _app(route_class=LensRoute) -> FastAPI:
    router = APIRouter(route_class=route_class)
    router.add_api_route("/greet", queries_then_greet, response_model=Greeting)
    router.add_api_route("/greet-sync", greet_synchronously)
    router.add_api_route("/greet-after-upload", queries_then_greet, methods=["POST"], response_model=Greeting)
    router.add_api_route("/refuse", refuse)
    router.add_api_route("/explode", explode)
    app = FastAPI()
    app.include_router(router)
    app.add_middleware(LensMiddleware)
    return app


async def _call(path: str, route_class=LensRoute):
    async with AsyncClient(transport=ASGITransport(app=_app(route_class)), base_url="http://test") as client:
        return await client.get(path)


async def _slowly_uploaded_body():
    await asyncio.sleep(SLOW_UPLOAD_SECONDS)
    yield b"{}"


async def _post_slowly(path: str):
    async with AsyncClient(transport=ASGITransport(app=_app()), base_url="http://test") as client:
        return await client.post(path, content=_slowly_uploaded_body())


async def _recorded_request() -> dict:
    return (await EntryModel.where("type", EntryType.REQUEST).first()).payload()


ROUNDING_SLACK_MS = 0.02
SLOW_UPLOAD_SECONDS = 0.05


def _by_id(spans: list[dict]) -> dict[str, dict]:
    return {span["id"]: span for span in spans}


def _end(span: dict) -> float:
    return span["start_ms"] + span["duration_ms"]


class TestRequestSpans(LensQueriesTestCase):
    async def test_the_request_lifecycle_is_recorded_as_consecutive_spans(self) -> None:
        response = await _call("/greet")

        content = await _recorded_request()
        spans = _by_id(content["spans"])

        assert response.json() == {"message": "hello"}
        assert [span["kind"] for span in content["spans"]] == LIFECYCLE
        assert spans["request"] == {
            "id": "request",
            "kind": "request",
            "label": "GET /greet",
            "parent": None,
            "start_ms": 0.0,
            "duration_ms": content["duration_ms"],
        }
        assert {span["parent"] for span in content["spans"][1:]} == {"request"}
        assert spans["middleware"]["start_ms"] == 0.0
        assert spans["handler"]["start_ms"] >= _end(spans["middleware"]) - ROUNDING_SLACK_MS
        assert spans["serialize"]["start_ms"] >= _end(spans["handler"]) - ROUNDING_SLACK_MS
        assert spans["middleware_after"]["start_ms"] >= _end(spans["serialize"]) - ROUNDING_SLACK_MS
        assert _end(spans["middleware_after"]) <= content["duration_ms"] + ROUNDING_SLACK_MS

    async def test_spans_and_duration_share_one_clock_when_the_body_arrives_slowly(self) -> None:
        response = await _post_slowly("/greet-after-upload")

        content = await _recorded_request()
        spans = _by_id(content["spans"])

        assert response.json() == {"message": "hello"}
        assert content["duration_ms"] >= SLOW_UPLOAD_SECONDS * 1000
        assert _end(spans["middleware_after"]) <= content["duration_ms"] + ROUNDING_SLACK_MS

    async def test_the_handler_is_named_after_the_endpoint(self) -> None:
        await _call("/greet")

        content = await _recorded_request()

        assert content["handler"] == "test_lens_request_spans.queries_then_greet"
        assert _by_id(content["spans"])["handler"]["label"] == content["handler"]

    async def test_synchronous_endpoints_are_timed_too(self) -> None:
        response = await _call("/greet-sync")

        content = await _recorded_request()

        assert response.json() == {"message": "hello"}
        assert [span["kind"] for span in content["spans"]] == LIFECYCLE
        assert content["handler"] == "test_lens_request_spans.greet_synchronously"

    async def test_a_refused_request_ends_its_handler_without_serializing(self) -> None:
        response = await _call("/refuse")

        content = await _recorded_request()

        assert response.status_code == 409
        assert [span["kind"] for span in content["spans"]] == ["request", "middleware", "handler", "middleware"]

    async def test_queries_record_their_offset_from_the_start_of_the_request(self) -> None:
        await _call("/greet")

        content = await _recorded_request()
        handler = _by_id(content["spans"])["handler"]
        offsets = [query.payload()["offset_ms"] for query in await self._queries()]

        assert len(offsets) == 2
        assert offsets == sorted(offsets)
        assert all(handler["start_ms"] <= offset <= _end(handler) for offset in offsets)

    async def test_exceptions_record_their_offset_within_the_request(self) -> None:
        with pytest.raises(RuntimeError):
            await _call("/explode")

        content = await _recorded_request()
        recorded = (await EntryModel.where("type", EntryType.EXCEPTION).first()).payload()

        assert recorded["offset_ms"] >= _by_id(content["spans"])["handler"]["start_ms"]

    async def test_the_context_lists_the_timed_exceptions_of_the_request(self) -> None:
        with pytest.raises(RuntimeError):
            await _call("/explode")
        request = await EntryModel.where("type", EntryType.REQUEST).first()

        response = await self.get(f"/lens/api/requests/{request.uuid}/context")

        response.assert_ok()
        [exception] = response.json()["exceptions"]
        assert exception["class"] == "RuntimeError"
        assert exception["message"] == "boom"
        assert exception["offset_ms"] is not None

    async def test_a_plain_route_is_covered_by_the_middleware_span(self) -> None:
        await self._request()

        content = await _recorded_request()

        assert content["handler"] is None
        assert [span["kind"] for span in content["spans"]] == ["request", "middleware"]
        assert _by_id(content["spans"])["middleware"]["duration_ms"] == content["duration_ms"]

    async def test_the_route_behaves_the_same_when_lens_is_disabled(self) -> None:
        Lens.configure(_config(enabled=False), self.repository)

        response = await _call("/greet")

        assert response.json() == {"message": "hello"}
        assert await EntryModel.count() == 0


class TestTimeline:
    def test_spans_are_built_from_the_recorded_marks(self) -> None:
        timeline = Timeline(started_at=10.0, handler="users.show")
        timeline.route_entered_at = 10.002
        timeline.endpoint_returned_at = 10.010
        timeline.route_returned_at = 10.011

        spans = _by_id(timeline.spans("GET /users/{id}", 12.0))

        assert {key: (span["start_ms"], span["duration_ms"]) for key, span in spans.items()} == {
            "request": (0.0, 12.0),
            "middleware": (0.0, 2.0),
            "handler": (2.0, 8.0),
            "serialize": (10.0, 1.0),
            "middleware_after": (11.0, 1.0),
        }
        assert spans["handler"]["label"] == "users.show"

    def test_a_request_that_never_reached_a_route_has_only_middleware(self) -> None:
        spans = Timeline(started_at=0.0).spans("GET /missing", 3.0)

        assert [(span["kind"], span["duration_ms"]) for span in spans] == [("request", 3.0), ("middleware", 3.0)]

    def test_handler_names_include_the_module(self) -> None:
        assert handler_name(queries_then_greet) == "test_lens_request_spans.queries_then_greet"
        assert handler_name(Greeting) == "test_lens_request_spans.Greeting"
