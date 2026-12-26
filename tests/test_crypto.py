"""Unit tests for AES-256-GCM payload/binary encryption and kid key rotation."""

from __future__ import annotations

import base64
import json
import os

import pytest

from serving.core.config import Settings
from serving.core.crypto import PayloadCipher
from serving.core.errors import ErrorCode, ServingError


def _gen_key_b64() -> str:
    return base64.b64encode(os.urandom(32)).decode("ascii")


def test_encrypt_decrypt_json_and_key_rotation() -> None:
    old_key = _gen_key_b64()
    new_key = _gen_key_b64()

    old_cipher = PayloadCipher.from_settings(
        Settings(
            payload_encryption_enabled=True,
            payload_encryption_kid="v0",
            payload_encryption_key_b64=old_key,
        )
    )
    rotated_cipher = PayloadCipher.from_settings(
        Settings(
            payload_encryption_enabled=True,
            payload_encryption_kid="v1",
            payload_encryption_key_b64=new_key,
            payload_encryption_previous_keys_json=json.dumps({"v0": old_key}),
        )
    )

    payload = {"prompt": "secret prompt", "steps": 24}
    old_env = old_cipher.encrypt_dict(payload)
    assert old_env.kid == "v0"
    assert rotated_cipher.decrypt_dict(old_env) == payload

    new_env = rotated_cipher.encrypt_dict(payload)
    assert new_env.kid == "v1"
    assert rotated_cipher.decrypt_dict(new_env) == payload


def test_tampered_ciphertext_rejected() -> None:
    cipher = PayloadCipher.from_settings(
        Settings(
            payload_encryption_enabled=True,
            payload_encryption_kid="v1",
            payload_encryption_key_b64=_gen_key_b64(),
        )
    )
    env = cipher.encrypt_dict({"hello": "world"})
    raw = bytearray(base64.b64decode(env.ciphertext))
    raw[0] ^= 0xFF
    env.ciphertext = base64.b64encode(bytes(raw)).decode("ascii")

    with pytest.raises(ServingError) as exc:
        cipher.decrypt_dict(env)
    assert exc.value.code == ErrorCode.DECRYPT_FAILED


def test_invalid_key_length_fails_preflight() -> None:
    short_key = base64.b64encode(b"too-short").decode("ascii")
    with pytest.raises(ServingError) as exc:
        PayloadCipher.from_settings(
            Settings(
                payload_encryption_enabled=True,
                payload_encryption_key_b64=short_key,
            )
        )
    assert exc.value.code == ErrorCode.PREFLIGHT_FAILED
