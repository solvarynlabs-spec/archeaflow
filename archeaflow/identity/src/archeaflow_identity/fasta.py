"""AF-FASTA-1 content normalization and digests.

Bytes-only implementation: filenames and compression suffixes are never
inspected. Gzip is detected exclusively by the 1f 8b magic bytes.
"""

from __future__ import annotations

import gzip
import io
import unicodedata

from .digests import H_bytes
from .errors import FASTAError

_GZIP_MAGIC = b"\x1f\x8b"
_REMOVED_SEQUENCE_WHITESPACE = {"\t", "\n", "\v", "\f", "\r", " "}


def _decompress_if_gzip(data: bytes) -> bytes:
    if not data.startswith(_GZIP_MAGIC):
        return data
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data), mode="rb") as stream:
            return stream.read()
    except Exception as exc:
        raise FASTAError("invalid gzip input") from exc


def _clean_sequence_line(line: str) -> str:
    cleaned = "".join(
        char for char in line if char not in _REMOVED_SEQUENCE_WHITESPACE
    )
    for char in cleaned:
        if unicodedata.category(char) == "Cc":
            raise FASTAError("invalid control character in sequence")
    return cleaned


def normalize_fasta(data: bytes) -> bytes:
    """Normalize FASTA bytes under AF-FASTA-1."""
    if type(data) is not bytes:
        raise TypeError("normalize_fasta expects bytes")
    if not data:
        raise FASTAError("empty FASTA input")

    raw = _decompress_if_gzip(data)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FASTAError("invalid UTF-8 in FASTA input") from exc

    text = text.replace("\r\n", "\n").replace("\r", "\n")

    records: list[tuple[str, str]] = []
    seen_ids: set[bytes] = set()
    current_id: str | None = None
    current_parts: list[str] = []

    def finalize_current() -> None:
        if current_id is None:
            return
        sequence = "".join(current_parts)
        if sequence == "":
            raise FASTAError(f"empty sequence for record {current_id!r}")
        records.append((current_id, sequence))

    for line in text.split("\n"):
        if line == "":
            continue
        if line.startswith(">"):
            finalize_current()
            tokens = line[1:].split()
            if not tokens:
                raise FASTAError("missing FASTA record ID")
            record_id = tokens[0]
            encoded_id = record_id.encode("utf-8")
            if encoded_id in seen_ids:
                raise FASTAError(f"duplicate FASTA record ID: {record_id!r}")
            seen_ids.add(encoded_id)
            current_id = record_id
            current_parts = []
            continue

        if current_id is None:
            raise FASTAError("sequence line before first FASTA header")
        current_parts.append(_clean_sequence_line(line))

    finalize_current()

    if not records:
        raise FASTAError("no FASTA records found")

    records.sort(key=lambda record: record[0].encode("utf-8"))

    output = bytearray()
    for record_id, sequence in records:
        output.extend(f">{record_id}\n".encode("utf-8"))
        output.extend(sequence.encode("utf-8"))
        output.extend(b"\n")
    return bytes(output)


def fasta_digest(data: bytes) -> str:
    """Return H_bytes(AF-FASTA-1 normalized bytes)."""
    return H_bytes(normalize_fasta(data))
