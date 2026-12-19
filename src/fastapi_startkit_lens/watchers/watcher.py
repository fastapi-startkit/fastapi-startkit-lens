from abc import ABC, abstractmethod


class Watcher(ABC):

    name: str = ""

    def __init__(self, options: dict | None = None) -> None:
        self.options = options or {}

    @abstractmethod
    def register(self, app) -> None: ...

    def option(self, key: str, default=None):
        return self.options.get(key, default)
