from fastapi_startkit_lens.lens import Lens
from fastapi_startkit_lens.watchers.watcher import Watcher


class ExceptionWatcher(Watcher):

    name = "exceptions"

    def register(self, app) -> None:
        return None

    @staticmethod
    async def record(exception: BaseException, request=None, batch_id: str | None = None) -> None:
        await Lens.report_exception(exception, handled=False, request=request, batch_id=batch_id)
