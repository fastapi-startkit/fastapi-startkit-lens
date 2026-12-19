from datetime import datetime

from fastapi_startkit.masoniteorm import Model


class EntryModel(Model):

    __table__ = "lens_entries"
    __timestamps__ = ["created_at", "updated_at"]

    id: int
    uuid: str
    batch_id: str
    family_hash: str
    type: str
    content: dict
    tags: list
    created_at: datetime
    updated_at: datetime

    def payload(self) -> dict:
        return self.content if isinstance(self.content, dict) else {}

    def tag_list(self) -> list[str]:
        return self.tags if isinstance(self.tags, list) else []
