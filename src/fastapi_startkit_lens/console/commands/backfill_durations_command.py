import asyncio

from cleo.helpers import option
from fastapi_startkit.console import Command


class BackfillDurationsCommand(Command):
    name = "lens:backfill-durations"
    description = "Copy recorded durations into the duration_ms column (dry run unless --apply is given)."

    options = [
        option("apply", None, description="Write the durations; without it only the count is shown.", flag=True),
    ]

    def handle(self) -> None:
        asyncio.run(self.handle_async())

    async def handle_async(self) -> None:
        from fastapi_startkit_lens.storage import duration_backfill

        apply = bool(self.option("apply"))
        filled = await duration_backfill.backfill(apply=apply)
        noun = f"Lens entr{'y' if filled == 1 else 'ies'}"

        self.line(f"{'Filled' if apply else 'Would fill'} <info>{filled}</info> {noun}.")

        if not apply:
            self.line("Dry run: nothing was written. Re-run with --apply to update the rows.")
