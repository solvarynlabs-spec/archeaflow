"""Minimal YAML read/write for the versions.yml shape. NO third-party imports.

WHY THIS EXISTS
---------------
`collate_versions.py` runs in EVERY execution mode, including a `-stub` run
with no container and no conda environment, where the only interpreter
available is the host's bare `python3`. macOS's system python3 ships no
PyYAML, which made SOFTWARE_VERSIONS the single process unable to complete a
stub run (observed: exit 1 after 144 ms, 32/33 processes otherwise
COMPLETED).

Provisioning a conda environment just to read this file would be the wrong
fix: it would make version collation depend on the very software
provisioning that a stub run exists to avoid, and it would fail again on any
system where that environment cannot be solved.

SCOPE
-----
This handles exactly the nf-core `versions.yml` shape the modules write:

    "PROCESS:NAME":
        tool: version
        other_tool: version

and the flat/nested mapping this script emits. It is NOT a general YAML
implementation and does not pretend to be: anything outside that shape
raises, because a malformed versions.yml is a real provenance defect that
must be reported rather than silently dropped.
"""

__version__ = "1.0.0"

_QUOTE_TRIGGERS = set(':#\n"\'')
_QUOTE_LEADERS = set("&*!|>%@`[]{},")


def parse_versions_yaml(text, path="<input>"):
    """Parse `versions.yml` content into {process: {tool: version}}."""
    versions = {}
    current = None
    base = None
    for lineno, raw in enumerate(text.splitlines(), start=1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        if base is None:
            # The first entry fixes the template indentation. Modules normally
            # write their process key at column 0, but some write the whole
            # file uniformly indented (an indented heredoc). Tolerate that, so
            # a valid {process: {tool: version}} file is never rejected for
            # whitespace alone -- but only when the first line is a *process
            # key*, never a stranded tool line.
            base = indent
            if indent > 0 and not raw.rstrip().endswith(":"):
                raise ValueError(
                    f"{path}:{lineno}: indented entry before any process key: {raw!r}"
                )
        if indent == base:
            key = raw.strip()
            if not key.endswith(":"):
                raise ValueError(
                    f"{path}:{lineno}: expected a process key ending in ':', "
                    f"got {raw!r}"
                )
            current = key[:-1].strip().strip('"').strip("'")
            versions.setdefault(current, {})
            continue
        if current is None:
            raise ValueError(
                f"{path}:{lineno}: indented entry before any process key: {raw!r}"
            )
        if ":" not in raw:
            raise ValueError(
                f"{path}:{lineno}: expected 'tool: version', got {raw!r}"
            )
        tool, _, version = raw.partition(":")
        versions[current][tool.strip()] = version.strip().strip('"').strip("'")
    return versions


def _scalar(value):
    text = str(value)
    needs_quote = (
        not text
        or text != text.strip()
        or any(c in text for c in _QUOTE_TRIGGERS)
        or text[0] in _QUOTE_LEADERS
    )
    if needs_quote:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return text


def emit_yaml(record, indent=0):
    """Emit the mapping subset this script produces. Returns a list of lines."""
    lines = []
    pad = "  " * indent
    for key, value in record.items():
        if isinstance(value, dict):
            lines.append(f"{pad}{_scalar(key)}:")
            lines.extend(emit_yaml(value, indent + 1))
        elif isinstance(value, (list, tuple)):
            lines.append(f"{pad}{_scalar(key)}:")
            for item in value:
                lines.append(f"{pad}  - {_scalar(item)}")
        elif value is None:
            # `null`, never "" or 0 -- an absent version must stay
            # distinguishable from a captured empty one.
            lines.append(f"{pad}{_scalar(key)}: null")
        else:
            lines.append(f"{pad}{_scalar(key)}: {_scalar(value)}")
    return lines


def dump_yaml(record):
    return "\n".join(emit_yaml(record)) + "\n"
