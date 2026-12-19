import asyncio

from cleo.helpers import option
from fastapi_startkit.console import Command

LISTED_IDS = 50


class RepairJsonCommand(Command):
    name = "lens:repair-json"
    description = (
        "Replace NUL characters and lone surrogates in recorded Lens entries (dry run unless --apply is given)."
    )

    options = [
        option("apply", None, description="Write the repaired rows; without it only the counts are shown.", flag=True),
    ]

    def handle(self) -> None:
        asyncio.run(self.handle_async(apply=bool(self.option("apply"))))

    async def handle_async(self, apply: bool = False) -> None:
        from fastapi_startkit_lens.storage import json_repair

        result = await json_repair.repair(apply=apply)
        noun = f"Lens entr{'y' if result.count == 1 else 'ies'}"

        self.line(
            f"{'Repaired' if apply else 'Would repair'} <info>{result.count}</info> {noun} "
            "containing NUL characters or lone surrogates."
        )

        if result.ids:
            listed = ", ".join(str(entry_id) for entry_id in result.ids[:LISTED_IDS])
            more = f" and {result.count - LISTED_IDS} more" if result.count > LISTED_IDS else ""
            self.line(f"Ids: {listed}{more}")

        if not apply:
            self.line("Dry run: nothing was changed. Re-run with --apply to write.")
