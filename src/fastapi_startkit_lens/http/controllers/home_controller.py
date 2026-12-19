from fastapi import Request
from fastapi.responses import HTMLResponse

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.http.views import render
from fastapi_startkit_lens.storage import time_display
from fastapi_startkit_lens.lens import Lens


async def index(request: Request) -> HTMLResponse:
    config = Lens.config

    return HTMLResponse(
        render(
            types=EntryType.all(),
            enabled=Lens.enabled(),
            watchers=config.watchers if config else {},
            app_name=config.app_name if config else None,
            environment=config.environment if config else None,
            user=await Lens.user(request),
            display=(await time_display.current()).describe(),
        )
    )
