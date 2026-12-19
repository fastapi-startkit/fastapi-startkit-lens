import functools
import inspect
from dataclasses import replace

import fastapi.routing as fastapi_routing
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from fastapi_startkit_lens.lens import Lens


class LensRoute(APIRoute):
    def get_route_handler(self):
        context_var = getattr(fastapi_routing, "_effective_route_context_var", None)
        effective = context_var.get() if context_var is not None else None
        target = effective if effective is not None and effective.original_route is self else self
        dependant = target.dependant
        target.dependant = replace(dependant, call=_timed_endpoint(dependant))
        try:
            handler = super().get_route_handler()
        finally:
            target.dependant = dependant

        return _timed_route(handler, handler_name(self.endpoint))


def handler_name(endpoint) -> str:
    qualname = getattr(endpoint, "__qualname__", None) or type(endpoint).__qualname__
    module = (getattr(endpoint, "__module__", None) or "").rsplit(".", 1)[-1]

    return f"{module}.{qualname}" if module else qualname


def _timed_route(handler, name: str):
    async def timed(request):
        timeline = Lens.timeline()
        if timeline is None:
            return await handler(request)

        timeline.enter_route(name)
        try:
            return await handler(request)
        finally:
            timeline.return_route()

    return timed


def _timed_endpoint(dependant: Dependant):
    call = dependant.call

    if inspect.iscoroutinefunction(call):

        @functools.wraps(call)
        async def timed(*args, **kwargs):
            result = await call(*args, **kwargs)
            _endpoint_returned()
            return result

        return timed

    @functools.wraps(call)
    def timed_sync(*args, **kwargs):
        result = call(*args, **kwargs)
        _endpoint_returned()
        return result

    return timed_sync


def _endpoint_returned() -> None:
    timeline = Lens.timeline()
    if timeline is not None:
        timeline.return_endpoint()
