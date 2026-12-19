from pathlib import Path

PACKAGE_PUBLIC = Path(__file__).resolve().parent.parent / "public"

PUBLISHED_DIRECTORY = "public/vendor/lens"

URL = "/vendor/lens"

FILES = ("lens.js", "lens.css")


def publishable() -> dict[str, str]:
    return {str(PACKAGE_PUBLIC / name): f"{PUBLISHED_DIRECTORY}/{name}" for name in FILES}


def directory(published: Path, package: Path = PACKAGE_PUBLIC) -> Path:
    if all(_is_current(published / name, package / name) for name in FILES):
        return published

    return package


def _is_current(published: Path, built: Path) -> bool:
    if not published.is_file():
        return False

    return not built.is_file() or published.stat().st_mtime >= built.stat().st_mtime
