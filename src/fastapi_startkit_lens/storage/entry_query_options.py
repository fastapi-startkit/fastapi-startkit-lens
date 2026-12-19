from dataclasses import dataclass


@dataclass
class EntryQueryOptions:

    type: str | None = None
    batch_id: str | None = None
    tag: str | None = None
    before_id: int | None = None
    limit: int = 50

    @classmethod
    def from_request(cls, params) -> "EntryQueryOptions":
        return cls(
            type=params.get("type"),
            batch_id=params.get("batch_id"),
            tag=params.get("tag"),
            before_id=int(params["before_id"]) if params.get("before_id") else None,
            limit=min(int(params.get("limit", 50)), 200),
        )

    def for_type(self, entry_type: str) -> "EntryQueryOptions":
        self.type = entry_type
        return self
