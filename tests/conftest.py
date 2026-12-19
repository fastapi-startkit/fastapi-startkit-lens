import asyncio
import os

os.environ["APP_ENV"] = "testing"
os.environ["DB_CONNECTION"] = "postgres"
os.environ.setdefault("DB_DATABASE", "lens_test")
os.environ.setdefault("DB_HOST", "localhost")
os.environ.setdefault("DB_PORT", "5432")
os.environ.setdefault("DB_USERNAME", "postgres")
os.environ.setdefault("DB_PASSWORD", "postgres")
os.environ["LENS_ENABLED"] = "false"

import pytest
from fastapi_startkit.masoniteorm.models import Model

from tests.app import app as application

if application.make("lens.config").enabled:
    raise RuntimeError("Lens booted enabled during tests.")

BASE_DATABASE = os.environ["DB_DATABASE"]
TARGET_DATABASE = f"{BASE_DATABASE}_{os.getpid()}"
os.environ["DB_DATABASE"] = TARGET_DATABASE
Model.db_manager.config.connections["postgres"].database = TARGET_DATABASE


async def _run_on_maintenance_database(statement: str) -> None:
    import asyncpg

    connection = await asyncpg.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ["DB_PORT"]),
        user=os.environ["DB_USERNAME"],
        password=os.environ["DB_PASSWORD"],
        database="postgres",
    )
    try:
        await connection.execute(statement)
    finally:
        await connection.close()


def _drop_target_database() -> None:
    asyncio.run(_run_on_maintenance_database(f'DROP DATABASE IF EXISTS "{TARGET_DATABASE}" WITH (FORCE)'))


async def _create_and_migrate_target_database() -> None:
    from tests.migration_helpers import MIGRATIONS_DIR, _migration_class

    await _run_on_maintenance_database(f'DROP DATABASE IF EXISTS "{TARGET_DATABASE}" WITH (FORCE)')
    await _run_on_maintenance_database(f'CREATE DATABASE "{TARGET_DATABASE}"')
    schema = Model.db_manager.get_schema_builder()
    for path in sorted(MIGRATIONS_DIR.glob("[0-9]*.py")):
        migration_cls = _migration_class(path.stem)
        await migration_cls(connection="default", schema=schema).up()
    async with await schema.create("users") as table:
        table.increments("id")
        table.string("email").unique()
        table.string("hashed_password")
        table.string("full_name").nullable()
        table.string("role").default("user")
        table.boolean("is_active").default(True)
        table.timestamps()
    await Model.db_manager.clear()


_target_database_created = False


def pytest_collection_finish(session):
    global _target_database_created
    if session.config.option.collectonly:
        return
    asyncio.run(_create_and_migrate_target_database())
    _target_database_created = True


def pytest_sessionfinish(session, exitstatus):
    if _target_database_created:
        _drop_target_database()


@pytest.fixture
async def migrated_db():
    connection = Model.db_manager.connection(None)
    transaction = connection.transaction()
    await transaction.__aenter__()
    try:
        yield Model.db_manager
    finally:
        await transaction.rollback()
        await transaction.__aexit__(None, None, None)
