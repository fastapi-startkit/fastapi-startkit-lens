import asyncio

from cleo.helpers import option
from fastapi_startkit.console import Command


class BackfillJobAttemptsCommand(Command):
    name = "lens:backfill-job-attempts"
    description = "Number the attempts of jobs recorded before attempt tracking and mark their retries as retrying."

    options = [
        option("apply", None, description="Write the changes; without it only the counts are shown.", flag=True),
    ]

    def handle(self) -> None:
        asyncio.run(self.handle_async())

    async def handle_async(self) -> None:
        from fastapi_startkit_lens.storage import job_backfill

        pending = await job_backfill.plan()

        self.line(
            f"<info>{pending.attempts}</info> legacy job attempts across <info>{pending.runs}</info> runs; "
            f"<info>{pending.retried}</info> of them are retries recorded as failed."
        )

        if not self.option("apply"):
            self.line("Dry run: nothing was changed. Re-run with --apply to write.")
            return

        upgraded = await job_backfill.apply()

        self.line(f"Upgraded <info>{upgraded}</info> job attempt{'' if upgraded == 1 else 's'}.")
