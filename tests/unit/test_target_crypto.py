from __future__ import annotations

import base64

import pytest
from pydantic import SecretStr

from eval_platform.config import get_settings
from eval_target.crypto import decrypt_credential, encrypt_credential, token_fingerprint
from eval_target.errors import InvalidTarget, TargetMasterKeyMissing


def test_credential_roundtrip_and_fingerprint() -> None:
    settings = get_settings()
    ciphertext, key_id, fingerprint = encrypt_credential(settings, "secret-token")
    assert ciphertext.startswith(f"v1:{key_id}:")
    assert "secret-token" not in ciphertext
    assert decrypt_credential(settings, ciphertext) == "secret-token"
    assert fingerprint == token_fingerprint("secret-token")
    assert len(fingerprint) == 16


def test_credential_rejects_tampering() -> None:
    settings = get_settings()
    ciphertext, _, _ = encrypt_credential(settings, "secret-token")
    prefix, body = ciphertext.rsplit(":", 1)
    replacement = "A" if body[0] != "A" else "B"
    with pytest.raises(TargetMasterKeyMissing):
        decrypt_credential(settings, prefix + ":" + replacement + body[1:])


def test_credential_requires_configured_key() -> None:
    settings = get_settings().model_copy(update={"master_key": None})
    with pytest.raises(TargetMasterKeyMissing):
        encrypt_credential(settings, "secret-token")
    with pytest.raises(TargetMasterKeyMissing):
        decrypt_credential(settings, "v1:deadbeef:AAAA")


def test_master_key_must_decode_to_32_bytes() -> None:
    settings = get_settings().model_copy(
        update={"master_key": SecretStr(base64.b64encode(b"short").decode())}
    )
    with pytest.raises(InvalidTarget):
        encrypt_credential(settings, "secret-token")
