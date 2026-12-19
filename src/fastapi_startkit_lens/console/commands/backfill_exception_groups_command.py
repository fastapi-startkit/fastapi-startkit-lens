import asyncio

from cleo.helpers import option
from fastapi_startkit.console import Command

LEGACY_TRUNCATION_NOTE = (
    "Note: tracebacks recorded before exception grouping were cut from the top when very long, "
    "so such an exception may form a separate group from its later occurrences."
)

DRY_RUN_NOTE = "Dry run: nothing was written. Re-run with --apply to update the rows."

REGROUP_NOTE = "Resolved and ignored state saved under a previous fingerprint no longer applies to regrouped rows."


class BackfillExceptionGroupsCommand(Command):
    name = "lens:backfill-exception-groups"
    description = "Fingerprint recorded exceptions (dry run unless --apply is given)."
    options = [
        option("all", None, description="Re-fingerprint every recorded exception, not only ungrouped ones."),
        option("apply", None, description="Write the new fingerprints instead of only counting them."),
    ]

    def handle(self) -> None:
        asyncio.run(self.handle_async(everything=bool(self.option("all")), apply=bool(self.option("apply"))))

    async def handle_async(self, everything: bool = False, apply: bool = False) -> None:
        from fastapi_startkit_lens.storage import exception_groups

        changed = await exception_groups.backfill(everything=everything, apply=apply)
        noun = f"Lens exception{'' if changed == 1 else 's'}"

        self.line(f"{'Grouped' if apply else 'Would group'} <info>{changed}</info> {noun}.")

        if not apply:
            self.line(DRY_RUN_NOTE)

        if changed:
            self.line(REGROUP_NOTE if everything else LEGACY_TRUNCATION_NOTE)
