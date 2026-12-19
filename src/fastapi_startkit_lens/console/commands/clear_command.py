import asyncio

from fastapi_startkit.console import Command


class ClearCommand(Command):
    name = "lens:clear"
    description = "Delete every recorded Lens entry."

    def handle(self) -> None:
        asyncio.run(self.handle_async())

    async def handle_async(self) -> None:
        from fastapi_startkit_lens.lens_service_provider import repository

        removed = await repository().clear()

        self.line(f"Cleared <info>{removed}</info> Lens entr{'y' if removed == 1 else 'ies'}.")
