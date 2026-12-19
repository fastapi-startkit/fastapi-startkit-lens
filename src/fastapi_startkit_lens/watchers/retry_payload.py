import base64
import json

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from fastapi_startkit_lens import redaction
from fastapi_startkit_lens.config import LensConfig

SALT = b"salut-keera-lens"

INFO = b"lens-retry-payload"


def seal(config: LensConfig, args: list, kwargs: dict) -> str | None:
    cipher = _cipher(config)

    if cipher is None or _carries_secrets(config, kwargs):
        return None

    try:
        raw = json.dumps({"args": args, "kwargs": kwargs})
    except (TypeError, ValueError):
        return None

    if len(raw) > config.max_body_bytes:
        return None

    return cipher.encrypt(raw.encode()).decode()


def unseal(config: LensConfig, token: str | None) -> tuple[list, dict] | None:
    cipher = _cipher(config)

    if cipher is None or not token:
        return None

    try:
        payload = json.loads(cipher.decrypt(token.encode()))
    except (InvalidToken, ValueError):
        return None

    return payload["args"], payload["kwargs"]


def _cipher(config: LensConfig) -> Fernet | None:
    if not config.payload_key:
        return None

    derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=SALT, info=INFO).derive(config.payload_key.encode())

    return Fernet(base64.urlsafe_b64encode(derived))


def _carries_secrets(config: LensConfig, kwargs: dict) -> bool:
    names = frozenset(redaction.snake(key) for key in config.redact_keys)

    return any(redaction.is_secret(str(name), names) for name in kwargs)
