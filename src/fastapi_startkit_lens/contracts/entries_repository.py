from abc import ABC, abstractmethod


class EntriesRepository(ABC):

    @abstractmethod
    async def find(self, uuid: str): ...

    @abstractmethod
    async def get(self, options) -> list: ...

    @abstractmethod
    async def store(self, entries: list) -> None: ...


class ClearableRepository(ABC):

    @abstractmethod
    async def clear(self) -> int: ...


class PrunableRepository(ABC):

    @abstractmethod
    async def prune(self, before, keep_unresolved_exceptions: bool = False) -> int: ...
