import base64

import httpx

from fastapi_startkit_lens.media_elision import elided
from tests.test_lens_outgoing import OutgoingTestCase

AUDIO = base64.b64encode(bytes(range(256)) * 1200).decode()

PROMPT = "Bonjour, comment allez-vous aujourd'hui ? " * 50


def _gemini_tts(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [
                {"content": {"parts": [{"inlineData": {"mimeType": "audio/wav", "data": AUDIO}}], "role": "model"}}
            ],
            "usageMetadata": {"promptTokenCount": 12},
        },
    )


class TestElision:
    def test_inline_data_is_replaced_with_its_media_type_and_size(self) -> None:
        body = {"inlineData": {"mimeType": "audio/wav", "data": AUDIO}}

        assert elided(body) == {"inlineData": {"mimeType": "audio/wav", "data": "<base64 audio/wav 300 KB elided>"}}

    def test_a_data_url_keeps_its_own_media_type(self) -> None:
        body = {"image_url": {"url": f"data:image/png;base64,{AUDIO}"}}

        assert elided(body) == {"image_url": {"url": "<base64 image/png 300 KB elided>"}}

    def test_a_blob_without_a_media_type_names_only_its_size(self) -> None:
        assert elided({"b64_json": AUDIO}) == {"b64_json": "<base64 300 KB elided>"}

    def test_an_audio_format_sibling_describes_the_blob(self) -> None:
        assert elided({"audio": {"format": "wav", "data": AUDIO}}) == {
            "audio": {"format": "wav", "data": "<base64 wav 300 KB elided>"}
        }

    def test_text_short_tokens_and_other_fields_stay_whole(self) -> None:
        body = {"prompt": PROMPT, "id": "a" * 64, "count": 3, "parts": [PROMPT, None]}

        assert elided(body) == body

    def test_a_bare_base64_body_is_elided(self) -> None:
        assert elided(AUDIO) == "<base64 300 KB elided>"


class TestOutgoingElision(OutgoingTestCase):
    async def test_a_gemini_audio_reply_is_stored_without_its_base64_audio(self) -> None:
        async def call():
            async with httpx.AsyncClient(transport=httpx.MockTransport(_gemini_tts)) as client:
                return await client.post(
                    "https://generativelanguage.googleapis.com/v1beta/models/tts:generateContent",
                    json={"contents": [{"parts": [{"text": PROMPT}]}]},
                )

        await self._in_batch(call)
        [content] = await self._calls()

        assert content["request_body"] == {"contents": [{"parts": [{"text": PROMPT}]}]}
        assert content["response_body"] == {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"inlineData": {"mimeType": "audio/wav", "data": "<base64 audio/wav 300 KB elided>"}}
                        ],
                        "role": "model",
                    }
                }
            ],
            "usageMetadata": {"promptTokenCount": 12},
        }
        assert content["response_size"] > 400_000
