from dataclasses import dataclass, field

from fastapi_startkit.environment import env, value

DEFAULT_IGNORE_PATHS = ["/lens", "/vendor/lens", "/media", "/storage", "/build", "/favicon.ico", "/.well-known"]

REDACTED = "[redacted]"

DEFAULT_LOG_EXCLUDE = ["sqlalchemy.engine", "asyncpg", "uvicorn.access"]

DEFAULT_REDACT_HEADERS = ["authorization", "cookie", "set-cookie", "x-api-key", "proxy-authorization"]

DEFAULT_REDACT_KEYS = [
    "password",
    "password_confirmation",
    "hashed_password",
    "password_hash",
    "token",
    "access_token",
    "refresh_token",
    "remember_token",
    "secret",
    "client_secret",
    "code_verifier",
    "api_key",
    "key",
    "sig",
    "signature",
    "passwd",
    "pwd",
    "auth",
    "credentials",
    "input_value",
    "recovery_code",
    "recovery_codes",
    "challenge_token",
    "two_factor_secret",
    "two_factor_recovery_codes",
    "otpauth_url",
    "qr_code_svg",
    "excerpt",
]

DEFAULT_REDACT_BODY_KEYS = [*DEFAULT_REDACT_KEYS, "session", "session_id", "cookie", "authorization"]


@dataclass
class LensConfig:
    enabled: bool = env("LENS_ENABLED", False)

    worker_enabled: bool = env("LENS_WORKER_ENABLED", True)

    path: str = env("LENS_PATH", "lens")

    app_name: str | None = env("APP_NAME", None)

    environment: str | None = env("APP_ENV", None)

    restrict_to_local: bool = env("LENS_RESTRICT_TO_LOCAL", True)

    watchers: dict[str, bool] = field(
        default_factory=lambda: {
            "requests": value(env("LENS_WATCH_REQUESTS", True)),
            "exceptions": value(env("LENS_WATCH_EXCEPTIONS", True)),
            "queries": value(env("LENS_WATCH_QUERIES", True)),
            "jobs": value(env("LENS_WATCH_JOBS", True)),
            "logs": value(env("LENS_WATCH_LOGS", True)),
            "outgoing": value(env("LENS_OUTGOING_REQUESTS", value(env("LENS_WATCH_OUTGOING", True)))),
        }
    )

    record_not_found: bool = env("LENS_RECORD_NOT_FOUND", True)

    ignore_paths: list[str] = field(
        default_factory=lambda: _split(value(env("LENS_IGNORE_PATHS", ""))) or list(DEFAULT_IGNORE_PATHS)
    )

    max_body_bytes: int = env("LENS_MAX_BODY_BYTES", 16384)

    record_responses: bool = env("LENS_RECORD_RESPONSES", True)

    response_size_limit: int = field(default_factory=lambda: int(value(env("LENS_RESPONSE_SIZE_LIMIT", 65536))))

    prune_hours: int = field(default_factory=lambda: int(value(env("LENS_PRUNE_HOURS", 24))))

    slow_query_ms: float = field(default_factory=lambda: float(value(env("LENS_SLOW_QUERY_MS", 100))))

    query_limit: int = field(default_factory=lambda: int(value(env("LENS_QUERY_LIMIT", 500))))

    job_modules: list[str] = field(default_factory=lambda: _split(value(env("LENS_JOB_MODULES", "app.tasks"))))

    payload_key: str = field(
        default_factory=lambda: value(env("LENS_PAYLOAD_KEY", "")) or value(env("WEB_SESSION_SECRET", ""))
    )

    slow_outgoing_ms: float = field(default_factory=lambda: float(value(env("LENS_SLOW_OUTGOING_MS", 2000))))

    log_limit: int = field(default_factory=lambda: int(value(env("LENS_LOG_LIMIT", 200))))

    log_exclude: list[str] = field(
        default_factory=lambda: _split(value(env("LENS_LOG_EXCLUDE", ""))) or list(DEFAULT_LOG_EXCLUDE)
    )

    log_buffer_size: int = field(default_factory=lambda: int(value(env("LENS_LOG_BUFFER_SIZE", 1000))))

    log_level: str = field(default_factory=lambda: value(env("LENS_LOG_LEVEL", None)) or _default_log_level())

    redact_headers: list[str] = field(default_factory=lambda: list(DEFAULT_REDACT_HEADERS))

    redact_keys: list[str] = field(default_factory=lambda: list(DEFAULT_REDACT_KEYS))

    redact_body_keys: list[str] = field(default_factory=lambda: list(DEFAULT_REDACT_BODY_KEYS))

    def is_local(self) -> bool:
        return value(env("APP_ENV", "local")) in ("local", "testing")


def _default_log_level() -> str:
    return "DEBUG" if value(env("APP_ENV", "local")) in ("local", "testing") else "INFO"


def _split(raw: str) -> list[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]
