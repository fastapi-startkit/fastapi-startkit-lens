import json
from pathlib import Path

from fastapi_startkit_lens.http import assets
from fastapi_startkit_lens.storage.time_display import TimeDisplay

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
LAYOUT = PACKAGE_ROOT / "resources" / "views" / "layout.html"

SCRIPT_SAFE_JSON = str.maketrans(
    {
        "<": "\\u003c",
        ">": "\\u003e",
        "&": "\\u0026",
        "\u2028": "\\u2028",
        "\u2029": "\\u2029",
    }
)


def script_json(value: dict) -> str:
    return json.dumps(value).translate(SCRIPT_SAFE_JSON)


def render(
    types: list[str],
    enabled: bool,
    watchers: dict,
    base: str = "/lens",
    app_name: str | None = None,
    environment: str | None = None,
    user: dict | None = None,
    display: dict | None = None,
) -> str:
    config = {
        "types": types,
        "enabled": bool(enabled),
        "watchers": watchers,
        "base": base,
        "display": display or TimeDisplay().describe(),
    }
    optional = {"app_name": app_name, "environment": environment, "user": user}
    config.update({key: value for key, value in optional.items() if value})

    return LAYOUT.read_text().replace("__ASSETS__", assets.URL).replace("__CONFIG__", script_json(config))
