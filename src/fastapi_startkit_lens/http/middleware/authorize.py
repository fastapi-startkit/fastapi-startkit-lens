import inspect
from collections.abc import Awaitable, Callable

from fastapi import HTTPException, Request, status

from fastapi_startkit_lens.lens import Lens

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

AJAX_HEADER = "X-Requested-With"

AJAX_HEADER_VALUE = "XMLHttpRequest"


class Authorize:
    """Gate for the Lens dashboard.

    Mirrors ``Lens::auth()`` — the host application supplies a callback
    that decides who may view recorded entries. With no callback registered the
    dashboard is available only while the app is not in production.
    """

    _gate: Callable[[Request], bool | Awaitable[bool]] | None = None

    @classmethod
    def using(cls, gate: Callable[[Request], bool | Awaitable[bool]] | None) -> None:
        cls._gate = gate

    @classmethod
    def forget(cls) -> None:
        cls._gate = None

    @classmethod
    def gate(cls) -> Callable[[Request], bool | Awaitable[bool]] | None:
        return cls._gate

    @classmethod
    async def authorize(cls, request: Request) -> None:
        if cls._gate is not None:
            allowed = cls._gate(request)
            if inspect.isawaitable(allowed):
                allowed = await allowed
            if not allowed:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
            return

        config = Lens.config
        if config is not None and config.restrict_to_local and not config.is_local():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    @classmethod
    async def dependency(cls, request: Request) -> None:
        await cls.authorize(request)

        if request.method not in SAFE_METHODS and request.headers.get(AJAX_HEADER) != AJAX_HEADER_VALUE:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"{AJAX_HEADER} header required")
