import uuid as uuid_module
from dataclasses import dataclass, field
from datetime import UTC, datetime


@dataclass
class IncomingEntry:

    type: str
    content: dict
    uuid: str = field(default_factory=lambda: str(uuid_module.uuid4()))
    batch_id: str | None = None
    family_hash: str | None = None
    tags: list[str] = field(default_factory=list)
    recorded_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @classmethod
    def make(cls, entry_type: str, content: dict) -> "IncomingEntry":
        return cls(type=entry_type, content=content)

    def with_batch_id(self, batch_id: str | None) -> "IncomingEntry":
        self.batch_id = batch_id
        return self

    def recorded(self, at: datetime) -> "IncomingEntry":
        self.recorded_at = at
        return self

    def tag(self, tags: list[str]) -> "IncomingEntry":
        self.tags = list(dict.fromkeys([*self.tags, *tags]))
        return self

    def is_request(self) -> bool:
        return self.type == "request"

    def is_query(self) -> bool:
        return self.type == "query"

    def is_log(self) -> bool:
        return self.type == "log"
    def is_outgoing(self) -> bool:
        return self.type == "outgoing"

    def is_exception(self) -> bool:
        return self.type == "exception"

    def to_row(self) -> dict:
        return {
            "uuid": self.uuid,
            "batch_id": self.batch_id,
            "family_hash": self.family_hash,
            "type": self.type,
            "content": self.content,
            "tags": self.tags,
        }
