"""Encryption of secrets at rest with AES-256-GCM (SDD 10.4).

Stored format: ``<key_id>$<base64(nonce + ciphertext + tag)>``. The key ID lets old
values decrypt after a new key becomes the encrypting key. ``context`` is bound as
associated data, so a value copied to another row or column fails to decrypt.
"""

import base64
import binascii
import os
from functools import lru_cache

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

_NONCE_BYTES = 12


class DecryptionError(Exception):
    pass


@lru_cache(maxsize=8)
def _parse_keys(raw: tuple[str, ...]) -> tuple[str, dict[str, bytes]]:
    keys: dict[str, bytes] = {}
    first_id = None
    for item in raw:
        key_id, _, encoded = item.partition(":")
        if not key_id or not encoded or "$" in key_id:
            raise ImproperlyConfigured("Encryption keys must look like 'key_id:base64key'")
        try:
            key = base64.b64decode(encoded, validate=True)
        except binascii.Error as exc:
            raise ImproperlyConfigured(f"Encryption key {key_id!r} is not valid base64") from exc
        if len(key) != 32:
            raise ImproperlyConfigured(f"Encryption key {key_id!r} must be 32 bytes")
        keys[key_id] = key
        first_id = first_id or key_id
    if not first_id:
        raise ImproperlyConfigured("No encryption keys configured")
    return first_id, keys


def _keys() -> tuple[str, dict[str, bytes]]:
    return _parse_keys(tuple(settings.SMARTHOTSPOT_ENCRYPTION_KEYS))


def encrypt(plaintext: str, *, context: str) -> str:
    key_id, keys = _keys()
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(keys[key_id]).encrypt(nonce, plaintext.encode(), context.encode())
    return f"{key_id}${base64.b64encode(nonce + ciphertext).decode()}"


def decrypt(token: str, *, context: str) -> str:
    _, keys = _keys()
    key_id, sep, encoded = token.partition("$")
    if not sep or key_id not in keys:
        raise DecryptionError("Unknown key or malformed value")
    try:
        blob = base64.b64decode(encoded, validate=True)
        plaintext = AESGCM(keys[key_id]).decrypt(
            blob[:_NONCE_BYTES], blob[_NONCE_BYTES:], context.encode()
        )
    except (binascii.Error, InvalidTag, ValueError) as exc:
        raise DecryptionError("Value could not be decrypted") from exc
    return plaintext.decode()
