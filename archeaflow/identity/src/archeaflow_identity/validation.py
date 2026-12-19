from .errors import IdentityError


def validate_utf8_text(value: object, name: str) -> str:
    """Return ``value`` only when it is a strict-UTF-8-encodable ``str``."""
    if type(value) is not str:
        raise TypeError(f"{name} must be a str")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise IdentityError(f"{name} contains invalid Unicode") from exc
    return value


def require_nonempty_text(value: object, name: str) -> str:
    """Return a strict-UTF-8 ``str`` that is not empty."""
    text = validate_utf8_text(value, name)
    if text == "":
        raise ValueError(f"{name} must not be empty")
    return text
