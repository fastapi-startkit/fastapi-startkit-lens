from fastapi_startkit.masoniteorm import Model

from fastapi_startkit_lens.lens import Lens
from fastapi_startkit_lens.timestamps import iso

ENTRIES = "select count(*) as entries, min(created_at) as oldest from lens_entries"

TABLE_BYTES = """
    select coalesce(sum(pg_total_relation_size(tables.oid)), 0) as bytes
    from pg_class as tables
    join pg_namespace as schemas on schemas.oid = tables.relnamespace
    where tables.relkind = 'r'
      and tables.relname like 'lens\\_%'
      and schemas.nspname = current_schema()
"""


async def summary() -> dict:
    connection = Model.db_manager.connection(None)

    with Lens.without_recording():
        entries = await connection.select_one(ENTRIES, [])
        size = await connection.select_one(TABLE_BYTES, [])

    return {
        "entries": int(entries["entries"]),
        "oldest_at": iso(entries["oldest"]),
        "bytes": int(size["bytes"]),
    }
