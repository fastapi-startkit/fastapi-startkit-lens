import os

import pytest
from fastapi_startkit.fastapi.testing import HttpTestCase
from fastapi_startkit.masoniteorm.models import Model
from fastapi_startkit.masoniteorm.testing import DatabaseTransaction
from sqlalchemy import text

from tests.app import app as application


class TestCase(HttpTestCase):
    @pytest.fixture(autouse=True)
    async def app(self):
        self.application = self.get_application()

    def get_application(self):
        return application


class DatabaseTestCase(TestCase, DatabaseTransaction):
    async def asyncStartTestRun(self):
        await _require_postgres()
        await super().asyncStartTestRun()

    async def asyncStopTestRun(self):
        await super().asyncStopTestRun()
        await Model.db_manager.clear()


_preflight_passed = False


async def _require_postgres() -> None:
    global _preflight_passed
    if _preflight_passed:
        return

    connection = Model.db_manager.connection(None)
    dialect = connection.engine.dialect.name
    assert dialect == "postgresql", f"Expected postgresql, got {dialect!r}"

    try:
        async with connection.engine.connect() as handle:
            await handle.execute(text("SELECT 1"))
    except Exception as error:
        database = os.environ.get("DB_DATABASE")
        raise RuntimeError(f"PostgreSQL unreachable for database {database}: {error}") from error

    _preflight_passed = True
