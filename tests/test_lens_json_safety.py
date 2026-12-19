import json
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse, Response
from starlette.routing import Route

from fastapi_startkit_lens import EntryType, Lens, redaction
from fastapi_startkit_lens.console.commands import RepairJsonCommand
from fastapi_startkit_lens.incoming_entry import IncomingEntry
from fastapi_startkit_lens.storage import EntryModel
from fastapi_startkit_lens.storage.json_repair import repair
from fastapi_startkit_lens.storage.json_safe import REPLACEMENT_CHARACTER, json_safe
from fastapi_startkit_lens.storage.request_dashboard import DashboardRange, summarize
from fastapi_startkit_lens.storage.request_list import RequestFilter, RequestListQuery, page
from fastapi_startkit_lens.watchers.request_watcher import LensMiddleware
from tests.test_lens_package import LensTestCase

LEGACY_CONTENT = '{"method": "POST", "path": "/", "status_code": 405, "duration_ms": 1.5, "payload": "x\\u0000y"}'

LONE_SURROGATE_CONTENT = '{"method": "POST", "path": "/", "status_code": 422, "duration_ms": 1, "payload": "a\\udc80b"}'

SURROGATE_PAIR_CONTENT = (
    '{"method": "GET", "path": "/", "status_code": 200, "duration_ms": 1, "payload": "\\ud83d\\ude00"}'
)

CLEAN_CONTENT = '{"method": "GET", "path": "/", "status_code": 200, "duration_ms": 2}'


def _app() -> Starlette:
    async def handler(request):
        await request.body()
        return PlainTextResponse("ok\x00done")

    app = Starlette(routes=[Route("/probe", handler, methods=["GET", "POST"])])
    app.add_middleware(LensMiddleware)
    return app


async def _post(content: bytes, headers: dict | None = None, path: str = "/probe"):
    async with AsyncClient(transport=ASGITransport(app=_app()), base_url="http://test") as client:
        return await client.post(path, content=content, headers=headers or {})


async def _recorded() -> dict:
    entry = await EntryModel.where("type", EntryType.REQUEST).first()
    return entry.payload()


async def _forget_entries() -> None:
    await EntryModel.where_not_null("id").delete()


async def _legacy_row(content: str = LEGACY_CONTENT) -> int:
    now = datetime.now(UTC)
    await EntryModel.insert(
        {
            "uuid": str(uuid.uuid4()),
            "type": EntryType.REQUEST,
            "content": content,
            "tags": json.dumps([]),
            "created_at": now,
            "updated_at": now,
        }
    )
    entry = await EntryModel.order_by("id", "desc").first()
    return entry.id


async def _stored_text(entry_id: int) -> str:
    row = await EntryModel.db_manager.connection(None).select_one(
        "select cast(content as text) as content from lens_entries where id = ?", [entry_id]
    )
    return row["content"]


async def _dashboard() -> dict:
    return await summarize(DashboardRange.DAY, datetime.now(UTC) + timedelta(seconds=1))


class TestUnstorableTextIsNeverStored(LensTestCase):
    async def test_a_textual_body_and_query_with_nul_are_stored_cleanly(self) -> None:
        response = await _post(b'{"note": "a\\u0000b"}', {"content-type": "application/json"}, "/probe?q=%00x")
        content = await _recorded()

        assert response.status_code == 200
        assert content["payload"] == {"note": f"a{REPLACEMENT_CHARACTER}b"}
        assert content["query"] == {"q": f"{REPLACEMENT_CHARACTER}x"}
        assert content["response"] == f"ok{REPLACEMENT_CHARACTER}done"
        assert (await _dashboard())["totals"]["count"] == 1

    async def test_a_lone_surrogate_in_a_json_body_is_stored_cleanly(self) -> None:
        response = await _post(b'{"note": "a\\udc80b", "k\\ud800": 1}', {"content-type": "application/json"})
        content = await _recorded()

        assert response.status_code == 200
        assert content["payload"] == {"note": f"a{REPLACEMENT_CHARACTER}b", f"k{REPLACEMENT_CHARACTER}": 1}
        assert (await _dashboard())["totals"]["count"] == 1

    async def test_a_binary_body_without_a_content_type_is_recorded_as_a_marker(self) -> None:
        body = b"\x16\x03\x01\x00\xa5\x01\x00\x00\xa1\x03\x03"

        await _post(body)
        content = await _recorded()

        assert content["payload"] is None
        assert content["payload_skipped"] == "binary"
        assert content["payload_size"] == len(body)
        assert (await _dashboard())["totals"]["count"] == 1

    async def test_a_binary_media_type_body_is_recorded_as_a_marker(self) -> None:
        await _post(b"ID3\x04\x00\xff\xfb", {"content-type": "audio/mpeg"})
        content = await _recorded()

        assert content["payload"] is None
        assert content["payload_skipped"] == "binary"

    async def test_a_textual_body_under_an_unlisted_media_type_is_recorded(self) -> None:
        for media_type in ("application/csp-report", "application/x-ndjson", "application/graphql", "text/yaml"):
            await _forget_entries()

            await _post(b"kind: probe", {"content-type": media_type})

            assert (await _recorded())["payload"] == "kind: probe", media_type

    async def test_a_multipart_form_of_text_fields_is_recorded(self) -> None:
        body = b'--b\r\ncontent-disposition: form-data; name="note"\r\n\r\nhello\r\n--b--\r\n'

        await _post(body, {"content-type": "multipart/form-data; boundary=b"})

        assert "hello" in (await _recorded())["payload"]

    async def test_a_form_body_is_still_recorded(self) -> None:
        await _post(b"name=ada", {"content-type": "application/x-www-form-urlencoded"})

        assert (await _recorded())["payload"] == "name=ada"

    async def test_every_entry_type_is_cleaned_at_the_storage_layer(self) -> None:
        for entry_type in EntryType.all():
            entry = IncomingEntry.make(
                entry_type,
                {"headers": {"x-probe\x00": "a\ud800b"}, "bindings": ["c\x00", 1, None], "raw": b"\x00"},
            ).tag(["tag\udfff"])
            await self.repository.store([entry])

        rows = await EntryModel.db_manager.connection(None).select(
            "select content->'headers'->>? as header, tags->>0 as tag from lens_entries",
            [f"x-probe{REPLACEMENT_CHARACTER}"],
        )

        assert len(rows) == len(EntryType.all())
        assert {row["header"] for row in rows} == {f"a{REPLACEMENT_CHARACTER}b"}
        assert {row["tag"] for row in rows} == {f"tag{REPLACEMENT_CHARACTER}"}

    def test_json_safe_walks_nested_values(self) -> None:
        replaced = REPLACEMENT_CHARACTER

        assert json_safe({"a\x00": ["b\udc80", ("c\ud800",), 1, None]}) == {
            f"a{replaced}": [f"b{replaced}", [f"c{replaced}"], 1, None]
        }

    def test_json_safe_keeps_characters_outside_the_basic_plane(self) -> None:
        assert json_safe("smile \U0001f600") == "smile \U0001f600"


class TestLegacyRowsAreRepaired(LensTestCase):
    async def test_a_nul_row_breaks_the_dashboard(self) -> None:
        await _legacy_row()

        with self.assertRaisesRegex(Exception, "cannot be converted to text|unsupported Unicode escape sequence"):
            await _dashboard()

    async def test_a_lone_surrogate_row_breaks_the_dashboard(self) -> None:
        await _legacy_row(LONE_SURROGATE_CONTENT)

        with self.assertRaisesRegex(Exception, "surrogate|invalid input syntax for type json"):
            await _dashboard()

    async def test_a_repaired_nul_row_serves_the_dashboard_and_filtered_lists(self) -> None:
        entry_id = await _legacy_row()
        clean_id = await _legacy_row(CLEAN_CONTENT)

        result = await repair(apply=True)
        summary = await _dashboard()
        errors = await page(RequestListQuery(filter=RequestFilter.ERRORS))

        assert result.ids == [entry_id]
        assert json.loads(await _stored_text(entry_id))["payload"] == f"x{REPLACEMENT_CHARACTER}y"
        assert await _stored_text(clean_id) == CLEAN_CONTENT
        assert summary["totals"]["count"] == 2
        assert [entry.id for entry in errors["entries"]] == [entry_id]

    async def test_a_lone_surrogate_row_is_repaired_and_a_surrogate_pair_is_kept(self) -> None:
        entry_id = await _legacy_row(LONE_SURROGATE_CONTENT)
        pair_id = await _legacy_row(SURROGATE_PAIR_CONTENT)

        result = await repair(apply=True)
        summary = await _dashboard()

        assert result.ids == [entry_id]
        assert json.loads(await _stored_text(entry_id))["payload"] == f"a{REPLACEMENT_CHARACTER}b"
        assert await _stored_text(pair_id) == SURROGATE_PAIR_CONTENT
        assert summary["totals"]["count"] == 2

    async def test_a_dry_run_reports_without_writing(self) -> None:
        entry_id = await _legacy_row()
        surrogate_id = await _legacy_row(LONE_SURROGATE_CONTENT)

        result = await repair(apply=False)

        assert result.ids == [entry_id, surrogate_id]
        assert await _stored_text(entry_id) == LEGACY_CONTENT
        assert await _stored_text(surrogate_id) == LONE_SURROGATE_CONTENT

    async def test_a_literal_backslash_sequence_is_left_alone(self) -> None:
        entry_id = await _legacy_row('{"payload": "x\\\\u0000y \\\\udc80"}')

        result = await repair(apply=True)

        assert result.ids == []
        assert await _stored_text(entry_id) == '{"payload": "x\\\\u0000y \\\\udc80"}'

    async def test_repair_walks_every_chunk(self) -> None:
        for count in (5, 4):
            await _forget_entries()
            ids = [await _legacy_row() for _ in range(count)]

            result = await repair(apply=True, chunk_size=2)

            assert result.ids == ids
            assert (await repair(apply=False)).ids == []

    async def test_the_command_is_a_dry_run_unless_applied(self) -> None:
        entry_id = await _legacy_row()
        command = RepairJsonCommand()

        with patch.object(RepairJsonCommand, "line") as line:
            await command.handle_async()

        assert "Would repair <info>1</info> Lens entry containing NUL" in line.call_args_list[0].args[0]
        assert line.call_args_list[1].args[0] == f"Ids: {entry_id}"
        assert "Dry run" in line.call_args_list[2].args[0]
        assert await _stored_text(entry_id) == LEGACY_CONTENT

        with patch.object(RepairJsonCommand, "line") as line:
            await command.handle_async(apply=True)

        assert "Repaired <info>1</info>" in line.call_args_list[0].args[0]
        assert await _stored_text(entry_id) != LEGACY_CONTENT

    async def test_lens_does_not_record_its_own_repair(self) -> None:
        await _legacy_row()

        await repair(apply=True)

        assert await EntryModel.where("type", EntryType.QUERY).count() == 0
        assert Lens.is_recording()


HUGE_INTEGER = "9" * 5000


class TestHugeIntegerBodiesAreRecorded(LensTestCase):
    def test_decoding_a_huge_integer_falls_back_to_masked_text(self) -> None:
        assert redaction.decoded(f'{{"n": {HUGE_INTEGER}}}', []) == '{"n": [digits]}'

    async def test_a_json_request_body_with_a_huge_integer_reaches_the_route(self) -> None:
        response = await _post(f'{{"n": {HUGE_INTEGER}}}'.encode(), {"content-type": "application/json"})
        content = await _recorded()

        assert response.status_code == 200
        assert response.text == "ok\x00done"
        assert content["payload"] == '{"n": [digits]}'
        assert (await _dashboard())["totals"]["count"] == 1

    async def test_a_json_response_body_with_a_huge_integer_is_recorded(self) -> None:
        async def handler(request):
            return Response(f'{{"n": {HUGE_INTEGER}}}', media_type="application/json")

        app = Starlette(routes=[Route("/huge", handler)])
        app.add_middleware(LensMiddleware)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/huge")

        assert response.status_code == 200
        assert response.text == f'{{"n": {HUGE_INTEGER}}}'
        assert (await _recorded())["response"] == '{"n": [digits]}'
