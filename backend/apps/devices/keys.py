"""Key and secret generation for router set-up (SDD 6.5, 10.4)."""

import base64
import secrets
import string

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

_SECRET_ALPHABET = string.ascii_letters + string.digits


def wireguard_keypair() -> tuple[str, str]:
    """A WireGuard key pair as base64 strings (private, public), like ``wg genkey``."""
    private = X25519PrivateKey.generate()
    return (
        base64.b64encode(private.private_bytes_raw()).decode(),
        base64.b64encode(private.public_key().public_bytes_raw()).decode(),
    )


def random_secret(length: int = 32) -> str:
    """Letters and digits only, so the value is safe inside RouterOS and SQL strings."""
    return "".join(secrets.choice(_SECRET_ALPHABET) for _ in range(length))
