import importlib.util
from pathlib import Path

from fastapi_startkit.masoniteorm.migrations import Migration

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "src" / "fastapi_startkit_lens" / "migrations"


def _migration_class(stem: str) -> type[Migration]:
    path = MIGRATIONS_DIR / f"{stem}.py"
    spec = importlib.util.spec_from_file_location(f"lens_migration_{stem}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for value in vars(module).values():
        if isinstance(value, type) and issubclass(value, Migration) and value is not Migration:
            return value
    raise LookupError(f"No Migration subclass found in {path}")


def _names() -> list[str]:
    return [path.stem for path in sorted(MIGRATIONS_DIR.glob("[0-9]*.py"))]
