import asyncio

from cleo.helpers import option
from fastapi_startkit.console import Command

from fastapi_startkit_lens.config import LensConfig


class PruneCommand(Command):
    name = "lens:prune"
    description = "Delete Lens entries older than the given age."

    options = [
        option("hours", "H", description="Prune entries older than this many hours (default LENS_PRUNE_HOURS, 24).", flag=False),
        option("keep-exceptions", None, description="Keep exceptions until they are resolved.", flag=True),
    ]

    def handle(self) -> None:
        asyncio.run(self.handle_async())

    async def handle_async(self) -> None:
        from fastapi_startkit_lens.storage import prune_schedule

        hours = int(self.option("hours") or LensConfig().prune_hours)
        keep_exceptions = bool(self.option("keep-exceptions"))

        removed = await prune_schedule.prune(hours, keep_exceptions)

        kept = ", keeping unresolved exceptions" if keep_exceptions else ""
        self.line(f"Pruned <info>{removed}</info> Lens entr{'y' if removed == 1 else 'ies'} older than {hours}h{kept}.")
