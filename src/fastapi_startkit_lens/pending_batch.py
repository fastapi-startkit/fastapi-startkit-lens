import threading
from dataclasses import dataclass, field

from fastapi_startkit_lens.entry_type import EntryType
from fastapi_startkit_lens.extract_tags import ExtractTags
from fastapi_startkit_lens.incoming_entry import IncomingEntry
from fastapi_startkit_lens.timeline import Timeline

DROPPED_QUERIES_TAG = "queries-dropped"

TRUNCATION_LOGGER = "lens"


@dataclass
class PendingBatch:

    query_limit: int
    source: str = "request"
    log_limit: int = 200
    parents: list[IncomingEntry] = field(default_factory=list)
    queries: list[IncomingEntry] = field(default_factory=list)
    logs: list[IncomingEntry] = field(default_factory=list)
    queries_dropped: int = 0
    logs_dropped: int = 0
    truncation_marker: IncomingEntry | None = None
    outgoing: list[IncomingEntry] = field(default_factory=list)
    timeline: Timeline = field(default_factory=Timeline)
    log_lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def add(self, entry: IncomingEntry) -> None:
        if entry.is_log():
            self.add_log(entry)
        elif entry.is_outgoing():
            if len(self.outgoing) < self.query_limit:
                self.outgoing.append(entry)
        elif not entry.is_query():
            self.parents.append(entry)
        elif self.is_full():
            self.drop()
        else:
            self.queries.append(entry)

    def add_log(self, entry: IncomingEntry) -> None:
        with self.log_lock:
            if len(self.logs) < self.log_limit:
                self.logs.append(entry)
                return

            if self.truncation_marker is None:
                self.truncation_marker = self.marker(entry)
                self.logs.append(self.truncation_marker)

            self.logs_dropped += 1

    def marker(self, last: IncomingEntry) -> IncomingEntry:
        marker = IncomingEntry.make(
            EntryType.LOG,
            {
                "level": "WARNING",
                "logger": TRUNCATION_LOGGER,
                "message": "",
                "context": {},
                "source": self.source,
            },
        )
        marker.recorded(last.recorded_at).with_batch_id(last.batch_id)

        return marker.tag(ExtractTags.From(marker))

    def is_full(self) -> bool:
        return len(self.queries) >= self.query_limit

    def drop(self) -> None:
        self.queries_dropped += 1

    def entries(self) -> list[IncomingEntry]:
        if self.queries_dropped:
            for parent in self.parents:
                parent.content["queries_dropped"] = self.queries_dropped
                parent.tag([DROPPED_QUERIES_TAG])

        if self.truncation_marker is not None:
            self.truncation_marker.content["message"] = (
                f"Log limit of {self.log_limit} reached; {self.logs_dropped} further log entries in this batch were dropped"
            )

        return [*self.parents, *self.queries, *self.outgoing, *self.logs]
