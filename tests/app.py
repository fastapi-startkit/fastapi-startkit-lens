from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi_startkit import Application
from fastapi_startkit.environment import env, value
from fastapi_startkit.fastapi import FastAPIProvider
from fastapi_startkit.masoniteorm import DatabaseProvider, PostgresConfig
from fastapi_startkit.masoniteorm.config.database import DatabaseConfig as BaseDatabaseConfig
from taskiq import InMemoryBroker, SmartRetryMiddleware

from fastapi_startkit_lens import Lens, LensServiceProvider, lens_router
from fastapi_startkit_lens.http.middleware import Authorize
from tests.auth_helpers import User, lens_test_gate, lens_test_user

BASE_PATH = Path(__file__).resolve().parent.parent


@dataclass
class TestDatabaseConfig(BaseDatabaseConfig):
    default: str = "postgres"
    connections: dict[str, PostgresConfig] = field(
        default_factory=lambda: {
            "postgres": PostgresConfig(
                host=value(env("DB_HOST", "localhost")),
                port=int(value(env("DB_PORT", 5432))),
                database=value(env("DB_DATABASE", "lens_test")),
                username=value(env("DB_USERNAME", "postgres")),
                password=value(env("DB_PASSWORD", "postgres")),
            ),
        }
    )
    migrations: dict[str, str] = field(
        default_factory=lambda: {
            "table": "migrations",
            "directory": "src/fastapi_startkit_lens/migrations",
        }
    )


def build_application() -> Application:
    app = Application(
        base_path=BASE_PATH,
        fastapi=FastAPI(title="Lens Test App"),
        providers=[
            (DatabaseProvider, TestDatabaseConfig),
            FastAPIProvider,
            LensServiceProvider,
        ],
    )
    broker = InMemoryBroker()
    broker.queue_name = "default"
    broker.add_middlewares(SmartRetryMiddleware(default_retry_count=3, default_retry_label=False))
    app.bind("broker", broker)

    Lens.resolve_user_using(lens_test_user)
    Authorize.using(lens_test_gate)

    @app.fastapi.post("/login")
    async def login(request: Request):
        body = await request.json()
        email = body.get("email", "")
        user = await User.where("email", email).first()
        if user is None:
            return JSONResponse({"detail": "invalid credentials"}, status_code=401)
        response = JSONResponse({"ok": True, "user_id": user.id})
        response.set_cookie("lens_test_user", user.email)
        return response

    app.fastapi.include_router(lens_router())
    return app


app = build_application()
