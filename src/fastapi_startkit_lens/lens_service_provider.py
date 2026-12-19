from pathlib import Path
from typing import final, override

from fastapi.staticfiles import StaticFiles
from fastapi_startkit.support.providers.provider import Provider
from taskiq import TaskiqEvents, TaskiqState

from fastapi_startkit_lens.config import LensConfig
from fastapi_startkit_lens.contracts import EntriesRepository
from fastapi_startkit_lens.http import assets
from fastapi_startkit_lens.storage.database_entries_repository import DatabaseEntriesRepository
from fastapi_startkit_lens.lens import Lens

PACKAGE_ROOT = Path(__file__).resolve().parent
MIGRATIONS = PACKAGE_ROOT / "migrations"

_repository: EntriesRepository | None = None


def repository() -> EntriesRepository:
    global _repository

    if _repository is None:
        _repository = DatabaseEntriesRepository()

    return _repository


def set_repository(instance: EntriesRepository) -> None:
    global _repository
    _repository = instance


@final
class LensServiceProvider(Provider):
    provider_key = "lens"

    @override
    def register(self) -> None:
        resolved = self.resolve_config(LensConfig)
        config = LensConfig(**resolved) if isinstance(resolved, dict) else resolved

        Lens.configure(config, repository())

        self.app.bind("lens.config", config)

        self.publishes(
            {
                str(migration): f"databases/migrations/{migration.name}"
                for migration in sorted(MIGRATIONS.glob("[0-9]*.py"))
            },
            tag="lens-migrations",
        )

        self.publishes(assets.publishable(), tag="lens-assets")

    @override
    def boot(self) -> None:
        from fastapi_startkit_lens.console.commands import (
            BackfillDurationsCommand,
            BackfillExceptionGroupsCommand,
            BackfillJobAttemptsCommand,
            ClearCommand,
            PruneCommand,
            RepairJsonCommand,
        )

        self.commands(
            [
                BackfillDurationsCommand,
                BackfillExceptionGroupsCommand,
                BackfillJobAttemptsCommand,
                ClearCommand,
                PruneCommand,
                RepairJsonCommand,
            ]
        )

        self._mount_assets()
        self._follow_worker_setting()

        if not Lens.enabled():
            return

        for watcher in self._watchers():
            if Lens.watching(watcher.name):
                watcher.register(self.app)

    def _follow_worker_setting(self) -> None:
        if not self.app.has("broker"):
            return

        async def enter_worker(_state: TaskiqState) -> None:
            Lens.enter_worker()

        self.app.make("broker").add_event_handler(TaskiqEvents.WORKER_STARTUP, enter_worker)

    def _mount_assets(self) -> None:
        published = Path(self.app.use_base_path(assets.PUBLISHED_DIRECTORY))

        self.app.fastapi.mount(assets.URL, StaticFiles(directory=assets.directory(published)), name="lens.assets")

    def _watchers(self) -> list:
        from fastapi_startkit_lens.watchers import (
            ExceptionWatcher,
            JobWatcher,
            LogWatcher,
            OutgoingWatcher,
            QueryWatcher,
            RequestWatcher,
        )

        return [RequestWatcher(), JobWatcher(), OutgoingWatcher(), QueryWatcher(), ExceptionWatcher(), LogWatcher()]
