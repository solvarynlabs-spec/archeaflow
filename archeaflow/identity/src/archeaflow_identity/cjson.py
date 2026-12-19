"""AF-CJSON-1 canonical JSON serialization.

Profile: strict UTF-8, no BOM, no Unicode normalization, UTF-8-byte sorted
object keys, minimal RFC 8259 string escaping, canonical decimal integers,
and shortest round-trip IEEE-754 binary64 floats with normalized exponents.
"""

from __future__ import annotations

import json
import math

from .errors import CanonicalJSONError, UnsupportedValueError
from .validation import validate_utf8_text

_STRING_ESCAPES = {
    '"': '\\"',
    "\\": "\\\\",
    "\b": "\\b",
    "\t": "\\t",
    "\n": "\\n",
    "\f": "\\f",
    "\r": "\\r",
}


def _quote_string(text: str) -> bytes:
    validate_utf8_text(text, "string value")
    parts = ['"']
    for char in text:
        escaped = _STRING_ESCAPES.get(char)
        if escaped is not None:
            parts.append(escaped)
        elif ord(char) < 0x20:
            parts.append(f"\\u{ord(char):04x}")
        else:
            parts.append(char)
    parts.append('"')
    return "".join(parts).encode("utf-8")


def _normalize_exponent(text: str) -> str:
    if "e" not in text:
        return text
    mantissa, exponent = text.split("e", 1)
    if exponent[:1] in ("+", "-"):
        sign = exponent[0]
        digits = exponent[1:]
    else:
        sign = "+"
        digits = exponent
    digits = digits.lstrip("0") or "0"
    return f"{mantissa}e{sign}{digits}"


def _format_float(value: float) -> str:
    if not math.isfinite(value):
        raise CanonicalJSONError("float must be finite")
    if value == 0.0:
        return "0.0"
    return _normalize_exponent(repr(value))


def canonical_json(value: object) -> bytes:
    """Serialize ``value`` to AF-CJSON-1 bytes.

    Accepted types are exactly ``dict`` (with ``str`` keys), ``list``, ``str``,
    ``bool``, ``None``, ``int``, and finite ``float``. No coercion is performed.
    """
    if value is None:
        return b"null"

    value_type = type(value)
    if value_type is bool:
        return b"true" if value else b"false"
    if value_type is int:
        return str(value).encode("ascii")
    if value_type is float:
        return _format_float(value).encode("ascii")
    if value_type is str:
        return _quote_string(value)

    if value_type is list:
        return b"[" + b",".join(canonical_json(item) for item in value) + b"]"

    if value_type is dict:
        encoded_items = []
        for key, item in value.items():
            if type(key) is not str:
                raise UnsupportedValueError("AF-CJSON-1 object keys must be str")
            encoded_items.append((key.encode("utf-8"), key, item))
        encoded_items.sort(key=lambda entry: entry[0])
        return (
            b"{"
            + b",".join(
                _quote_string(key) + b":" + canonical_json(item)
                for _encoded_key, key, item in encoded_items
            )
            + b"}"
        )

    raise UnsupportedValueError(
        f"unsupported AF-CJSON-1 value type: {value_type.__name__}"
    )


def _reject_constant(token: str) -> None:
    raise CanonicalJSONError(f"non-finite JSON constant is not allowed: {token}")


def _object_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise CanonicalJSONError(f"duplicate object key: {key!r}")
        result[key] = value
    return result


def parse_json_strict(data: bytes | str) -> object:
    """Parse JSON with duplicate keys, BOMs, and non-finite constants rejected."""
    if type(data) is bytes:
        if data.startswith(b"\xef\xbb\xbf"):
            raise CanonicalJSONError("UTF-8 BOM is not allowed")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CanonicalJSONError("input is not strict UTF-8") from exc
    elif type(data) is str:
        if data.startswith("\ufeff"):
            raise CanonicalJSONError("UTF-8 BOM is not allowed")
        text = data
    else:
        raise TypeError("parse_json_strict expects bytes or str")

    try:
        return json.loads(
            text,
            object_pairs_hook=_object_pairs,
            parse_constant=_reject_constant,
        )
    except json.JSONDecodeError as exc:
        raise CanonicalJSONError(f"invalid JSON: {exc.msg}") from exc
