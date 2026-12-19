import json
from html.parser import HTMLParser

from fastapi_startkit_lens.http.views import render

HOSTILE_NAME = "</script><script>alert(1)</script>\u2028\u2029&<!--"


class ConfigScriptReader(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.config: str | None = None
        self.reading = False

    def handle_starttag(self, tag: str, attrs: list) -> None:
        self.reading = tag == "script" and ("id", "lens-config") in attrs

    def handle_endtag(self, tag: str) -> None:
        self.reading = False

    def handle_data(self, data: str) -> None:
        if self.reading:
            self.config = (self.config or "") + data


def render_for(user: dict) -> str:
    return render(types=["request"], enabled=True, watchers={}, app_name=HOSTILE_NAME, user=user)


class TestLensConfigScript:
    def test_a_hostile_user_name_cannot_close_the_config_script(self) -> None:
        html = render_for({"name": HOSTILE_NAME, "email": "a@example.com"})

        assert "<script>alert(1)" not in html
        assert "<!--" not in html
        assert html.count("</script>") == 2

    def test_a_hostile_user_name_round_trips_through_the_config_script(self) -> None:
        user = {"name": HOSTILE_NAME, "email": "a&b@example.com"}
        reader = ConfigScriptReader()
        reader.feed(render_for(user))

        config = json.loads(reader.config or "")

        assert config["user"] == user
        assert config["app_name"] == HOSTILE_NAME
