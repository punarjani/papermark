"""Encryption of stored secrets (Google refresh tokens, PKCE verifiers). docs/06 §11.

AES-256-GCM with a key from the environment (`TOKEN_ENCRYPTION_KEY`, 32 bytes base64url).
Format: b"v1" + 12-byte nonce + ciphertext||tag. The purpose string is bound as associated
data, so a ciphertext cannot be replayed into another field. The key never reaches the
database, the API responses or the frontend.
"""

from __future__ import annotations

import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

VERSION = b"v1"


class CipherError(Exception):
    pass


def generate_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


class TokenCipher:
    def __init__(self, key_b64: str) -> None:
        try:
            key = base64.urlsafe_b64decode(key_b64 + "=" * (-len(key_b64) % 4))
        except ValueError as exc:
            raise CipherError("TOKEN_ENCRYPTION_KEY is not base64") from exc
        if len(key) != 32:
            raise CipherError("TOKEN_ENCRYPTION_KEY must be 32 bytes (base64url)")
        self._aead = AESGCM(key)

    def encrypt(self, plaintext: str, purpose: str) -> bytes:
        nonce = os.urandom(12)
        return VERSION + nonce + self._aead.encrypt(nonce, plaintext.encode(), purpose.encode())

    def decrypt(self, blob: bytes, purpose: str) -> str:
        if not blob.startswith(VERSION) or len(blob) < 2 + 12 + 16:
            raise CipherError("unknown ciphertext format")
        try:
            return self._aead.decrypt(blob[2:14], blob[14:], purpose.encode()).decode()
        except InvalidTag as exc:
            raise CipherError("ciphertext could not be decrypted (wrong key or tampered)") from exc
