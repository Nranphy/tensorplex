"""Optional application-layer AES-256-GCM payload encryption with key-ID rotation.

The inference engine itself runs strictly on 127.0.0.1 and stays unaware of encryption.
"""

from __future__ import annotations

import base64
import json
import os
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from serving.core.config import Settings
from serving.core.errors import ErrorCode, ServingError
from serving.core.schemas import EncryptedEnvelope

NONCE_SIZE_BYTES = 12
KEY_SIZE_BYTES = 32


def _decode_key(key_b64: str, kid: str) -> bytes:
    try:
        raw = base64.b64decode(key_b64.strip(), validate=True)
    except Exception as exc:
        raise ServingError(
            ErrorCode.PREFLIGHT_FAILED,
            f"Encryption key for kid='{kid}' is not valid Base64.",
        ) from exc
    if len(raw) != KEY_SIZE_BYTES:
        raise ServingError(
            ErrorCode.PREFLIGHT_FAILED,
            f"Encryption key for kid='{kid}' must decode to exactly 32 bytes (AES-256-GCM).",
        )
    return raw


class PayloadCipher:
    """AES-256-GCM symmetric cipher supporting active + historical keys via `kid`."""

    def __init__(self, *, enabled: bool, active_kid: str, keyring: dict[str, bytes]) -> None:
        self.enabled = enabled
        self.active_kid = active_kid
        self._keyring = keyring

    @classmethod
    def from_settings(cls, settings: Settings) -> PayloadCipher:
        enabled = settings.payload_encryption_enabled or settings.output_encryption_enabled
        if not enabled:
            return cls(enabled=False, active_kid="", keyring={})

        if settings.is_placeholder_secret(settings.payload_encryption_key_b64):
            raise ServingError(
                ErrorCode.PREFLIGHT_FAILED,
                "Encryption requires a valid PAYLOAD_ENCRYPTION_KEY_B64 when "
                "PAYLOAD_ENCRYPTION_ENABLED=true or OUTPUT_ENCRYPTION_ENABLED=true.",
            )

        active_kid = settings.payload_encryption_kid.strip() or "v1"
        keyring: dict[str, bytes] = {
            active_kid: _decode_key(settings.payload_encryption_key_b64, active_kid)
        }

        if settings.payload_encryption_previous_keys_json.strip():
            try:
                previous = json.loads(settings.payload_encryption_previous_keys_json)
            except json.JSONDecodeError as exc:
                raise ServingError(
                    ErrorCode.PREFLIGHT_FAILED,
                    "PAYLOAD_ENCRYPTION_PREVIOUS_KEYS_JSON must be valid JSON object.",
                ) from exc
            if not isinstance(previous, dict):
                raise ServingError(
                    ErrorCode.PREFLIGHT_FAILED,
                    "PAYLOAD_ENCRYPTION_PREVIOUS_KEYS_JSON must map kid -> base64 key.",
                )
            for kid, key_b64 in previous.items():
                if not isinstance(kid, str) or not isinstance(key_b64, str):
                    raise ServingError(
                        ErrorCode.PREFLIGHT_FAILED,
                        "All entries in PAYLOAD_ENCRYPTION_PREVIOUS_KEYS_JSON must be strings.",
                    )
                keyring[kid] = _decode_key(key_b64, kid)

        return cls(enabled=True, active_kid=active_kid, keyring=keyring)

    def decrypt_dict(self, envelope: EncryptedEnvelope) -> dict[str, Any]:
        """Decrypt an EncryptedEnvelope into a JSON dictionary."""
        if not self.enabled:
            raise ServingError(
                ErrorCode.INVALID_PAYLOAD,
                "Payload encryption is disabled on this server.",
            )
        key = self._keyring.get(envelope.kid)
        if key is None:
            raise ServingError(
                ErrorCode.DECRYPT_FAILED,
                f"Unknown encryption key id: '{envelope.kid}'.",
            )
        try:
            nonce = base64.b64decode(envelope.nonce, validate=True)
            ciphertext = base64.b64decode(envelope.ciphertext, validate=True)
            aad = base64.b64decode(envelope.aad, validate=True) if envelope.aad else None
            if len(nonce) != NONCE_SIZE_BYTES:
                raise ValueError("Invalid nonce length")
            plaintext = AESGCM(key).decrypt(nonce, ciphertext, aad)
            data = json.loads(plaintext.decode("utf-8"))
        except InvalidTag as exc:
            raise ServingError(ErrorCode.DECRYPT_FAILED, "Authentication tag verification failed.") from exc
        except Exception as exc:
            raise ServingError(ErrorCode.DECRYPT_FAILED, "Failed to decrypt payload envelope.") from exc

        if not isinstance(data, dict):
            raise ServingError(ErrorCode.DECRYPT_FAILED, "Decrypted payload must be a JSON object.")
        return data

    def encrypt_dict(self, payload: dict[str, Any], *, aad: bytes | None = None) -> EncryptedEnvelope:
        """Encrypt a JSON dictionary using the active key id."""
        if not self.enabled:
            raise ServingError(
                ErrorCode.ENCRYPT_FAILED,
                "Payload encryption is not enabled.",
            )
        key = self._keyring[self.active_kid]
        try:
            nonce = os.urandom(NONCE_SIZE_BYTES)
            plaintext = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            ciphertext = AESGCM(key).encrypt(nonce, plaintext, aad)
        except Exception as exc:
            raise ServingError(ErrorCode.ENCRYPT_FAILED, "Failed to encrypt response payload.") from exc

        return EncryptedEnvelope(
            kid=self.active_kid,
            alg="AES-256-GCM",
            nonce=base64.b64encode(nonce).decode("ascii"),
            ciphertext=base64.b64encode(ciphertext).decode("ascii"),
            aad=base64.b64encode(aad).decode("ascii") if aad else None,
        )

    def encrypt_bytes(self, data: bytes, *, aad: bytes | None = None) -> tuple[str, bytes, bytes]:
        """Encrypt raw bytes using the active key. Returns (kid, nonce, ciphertext)."""
        if not self.enabled:
            raise ServingError(ErrorCode.ENCRYPT_FAILED, "Encryption is not enabled.")
        key = self._keyring[self.active_kid]
        try:
            nonce = os.urandom(NONCE_SIZE_BYTES)
            ciphertext = AESGCM(key).encrypt(nonce, data, aad)
            return self.active_kid, nonce, ciphertext
        except Exception as exc:
            raise ServingError(ErrorCode.ENCRYPT_FAILED, "Failed to encrypt binary data.") from exc

    def decrypt_bytes(
        self,
        *,
        kid: str,
        nonce: bytes,
        ciphertext: bytes,
        aad: bytes | None = None,
    ) -> bytes:
        """Decrypt raw bytes using the specified key ID."""
        if not self.enabled:
            raise ServingError(ErrorCode.INVALID_PAYLOAD, "Encryption is disabled on this server.")
        key = self._keyring.get(kid)
        if key is None:
            raise ServingError(ErrorCode.DECRYPT_FAILED, f"Unknown encryption key id: '{kid}'.")
        try:
            if len(nonce) != NONCE_SIZE_BYTES:
                raise ValueError("Invalid nonce length")
            return AESGCM(key).decrypt(nonce, ciphertext, aad)
        except InvalidTag as exc:
            raise ServingError(ErrorCode.DECRYPT_FAILED, "Authentication tag verification failed.") from exc
        except Exception as exc:
            raise ServingError(ErrorCode.DECRYPT_FAILED, "Failed to decrypt binary data.") from exc
