"""AES-256-GCM protection for Target credentials."""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from eval_platform.config import Settings

from .errors import InvalidTarget, TargetMasterKeyMissing

CIPHER_VERSION = "v1"
NONCE_BYTES = 12
KEY_BYTES = 32


def _decode_master_key(settings: Settings) -> tuple[bytes, str]:
    raw = settings.master_key_value
    if not raw:
        raise TargetMasterKeyMissing()
    try:
        key = base64.b64decode(raw, validate=True)
    except (ValueError, TypeError) as exc:
        raise InvalidTarget("EVAL_MASTER_KEY must be base64") from exc
    if len(key) != KEY_BYTES:
        raise InvalidTarget("EVAL_MASTER_KEY must decode to 32 bytes")
    return key, hashlib.sha256(key).hexdigest()[:8]


def token_fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]


def encrypt_credential(settings: Settings, token: str) -> tuple[str, str, str]:
    """Return ciphertext, key_id and fingerprint; plaintext is never stored."""
    value = token.strip()
    if not value:
        raise InvalidTarget("token must not be blank")
    key, key_id = _decode_master_key(settings)
    nonce = os.urandom(NONCE_BYTES)
    sealed = AESGCM(key).encrypt(nonce, value.encode("utf-8"), None)
    body = base64.b64encode(nonce + sealed).decode("ascii")
    return f"{CIPHER_VERSION}:{key_id}:{body}", key_id, token_fingerprint(value)


def decrypt_credential(settings: Settings, ciphertext: str) -> str:
    key, expected_key_id = _decode_master_key(settings)
    try:
        version, key_id, body = ciphertext.split(":", 2)
        blob = base64.b64decode(body, validate=True)
    except (ValueError, TypeError) as exc:
        raise InvalidTarget("malformed credential ciphertext") from exc
    if version != CIPHER_VERSION or key_id != expected_key_id:
        raise TargetMasterKeyMissing("credential was encrypted with another key")
    if len(blob) <= NONCE_BYTES:
        raise InvalidTarget("malformed credential ciphertext")
    try:
        plain = AESGCM(key).decrypt(blob[:NONCE_BYTES], blob[NONCE_BYTES:], None)
    except InvalidTag as exc:
        raise TargetMasterKeyMissing("credential authentication failed") from exc
    return plain.decode("utf-8")
