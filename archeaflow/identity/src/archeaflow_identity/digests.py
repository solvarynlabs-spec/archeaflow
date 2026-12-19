"""SHA-256 and structured identity helpers."""

from __future__ import annotations

import hashlib
import re

from .cjson import canonical_json

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


def sha256_hex(data: bytes) -> str:
    """Return lowercase 64-character SHA-256 hex for raw bytes."""
    if type(data) is not bytes:
        raise TypeError("sha256_hex expects bytes")
    return hashlib.sha256(data).hexdigest()


def H(value: object) -> str:
    """Return H(value) = lowercase-hex SHA-256(AF-CJSON-1(value))."""
    return sha256_hex(canonical_json(value))


def H_bytes(data: bytes) -> str:
    """Return lowercase-hex SHA-256(raw bytes)."""
    return sha256_hex(data)


def is_sha256_hex(value: object) -> bool:
    """Return True only for a lowercase 64-character SHA-256 hex string."""
    return type(value) is str and bool(_SHA256_HEX_RE.fullmatch(value))


def require_sha256_hex(value: object, name: str) -> str:
    """Return ``value`` only when it is a lowercase 64-character SHA-256 hex."""
    if not is_sha256_hex(value):
        raise ValueError(f"{name} must be lowercase 64-character SHA-256 hex")
    return value
