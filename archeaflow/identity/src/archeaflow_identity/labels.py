"""AF-LABEL-1 versioned sample-label normalization."""

from __future__ import annotations

import re
import unicodedata

from .errors import IdentityError
from .validation import validate_utf8_text

AF_LABEL_VERSION = "AF-LABEL-1"

_ASCII_WHITESPACE_RUN = re.compile(r"[\t\n\v\f\r ]+")
_ASCII_WHITESPACE = frozenset("\t\n\v\f\r ")


def normalize_label(value: object, name: str = "label") -> str:
    """Return a stable AF-LABEL-1 label.

    The transformation is NFC normalization, Unicode-aware trimming, collapse of
    internal ASCII whitespace runs to one space, and preservation of case.  A
    control character that is not one of the permitted ASCII whitespace
    characters is rejected.
    """
    text = validate_utf8_text(value, name)
    text = unicodedata.normalize("NFC", text)

    for char in text:
        if unicodedata.category(char) == "Cc" and char not in _ASCII_WHITESPACE:
            raise IdentityError(f"{name} contains a control character")

    text = text.strip()
    if not text:
        raise IdentityError(f"{name} must not be empty")

    return _ASCII_WHITESPACE_RUN.sub(" ", text)
