"""Dialect-aware reader for ArcheaFlow canonical TSV files.

ArcheaFlow publishes TSV files in three different shapes, and reading any of
them with the wrong assumption silently corrupts a count. All three were
confirmed against a real published run directory:

``COMMENTED``
    A single leading ``#`` line carrying artefact provenance, then a header
    row. Nine of the count and presence/absence matrices are written this way,
    for example::

        # archeaflow cazyme count matrix; tier=resolved; level=cazy_subfamily
        genome_id    AA1    AA2    AA3

``PLAIN``
    A header row immediately, as in ``amp_table.tsv``.

``HEADERLESS``
    No header row at all. ``genome_ids.tsv`` is the identity manifest that
    ``validate_canonical.py`` treats as the authoritative universe; it is two
    bare columns, ``genome_id<TAB>staged_filename``, and the validator reads
    it by splitting each line on the first tab with no header skip.

This reader is written independently rather than imported from
``bin/build_cazyme_report.py``, which implements a comparable skip-comment
read. Importing it would couple the agent to that module and, in this
working tree, to uncommitted changes in it.

Two properties are deliberate:

*It fails closed.* A file whose dialect cannot be determined raises
:class:`~ai_agent.errors.ParseError`. Returning a best-effort structure would
be worse than failing, because a mis-parsed row count is indistinguishable
from a genuinely short table.

*It never interprets.* The reader reports a header, a dialect, and provenance
comment text as observations. It does not decide whether a header is correct,
whether a table is complete, or whether the values are valid — those are the
validator's and the reviewer's jobs.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from .errors import ParseError


class TsvDialect(str, Enum):
    """The three canonical TSV shapes."""

    COMMENTED = "COMMENTED"
    """One leading ``#`` provenance line, then a header row."""

    PLAIN = "PLAIN"
    """Header row first, no leading comment."""

    HEADERLESS = "HEADERLESS"
    """No header row. Used by ``genome_ids.tsv``."""


@dataclass(frozen=True)
class TsvTable:
    """An observed canonical TSV file.

    Attributes:
        path: Where the file was read from.
        dialect: Which of the three shapes it was found in.
        header: Column names, or ``None`` when the file is headerless.
        rows: Data rows as lists of strings. Empty strings are preserved.
        provenance_comment: The leading ``#`` line without its marker, or
            ``None``. Left as text; parsing ``tier=``/``level=`` out of it is
            the caller's decision, not this reader's.
        ragged_rows: Data row numbers whose width differs from the header,
            1-based counting data rows. Rows are never padded, so a ragged
            file stays readable, but the mismatch is reported rather than
            silently normalised — a row short of the header is missing a
            measurement, and padding it would invent one.
        truncated: Always ``False`` here. Present so a caller that limits
            context can propagate truncation explicitly rather than implying
            completeness.
    """

    path: Path
    dialect: TsvDialect
    header: Optional[List[str]]
    rows: List[List[str]]
    provenance_comment: Optional[str] = None
    ragged_rows: List[int] = field(default_factory=list)
    truncated: bool = False

    @property
    def column_count(self) -> int:
        if self.header is not None:
            return len(self.header)
        return len(self.rows[0]) if self.rows else 0

    @property
    def row_count(self) -> int:
        """Number of data rows. For a headerless file this includes every line."""
        return len(self.rows)

    @property
    def is_ragged(self) -> bool:
        """True when some row's width differs from the header's."""
        return bool(self.ragged_rows)

    def column_index(self, name: str) -> int:
        """Index of a named column.

        Raises:
            ParseError: if the file has no header or the column is absent.
                A missing column must not silently become a missing value,
                because that would let an absent measurement look like an
                unmeasured one.
        """
        if self.header is None:
            raise ParseError(
                f"{self.path}: cannot look up column {name!r} in a headerless table"
            )
        try:
            return self.header.index(name)
        except ValueError as exc:
            raise ParseError(
                f"{self.path}: no column {name!r}; observed header has "
                f"{len(self.header)} column(s)"
            ) from exc

    def values(self, name: str) -> List[str]:
        """Every value in a named column, in file order."""
        index = self.column_index(name)
        return [row[index] for row in self.rows]

    def as_dicts(self) -> List[Dict[str, str]]:
        """Rows keyed by column name.

        Raises:
            ParseError: if the file is headerless, since there are no names to
                key by and positional keys would invent a schema.
        """
        if self.header is None:
            raise ParseError(
                f"{self.path}: cannot key rows by name; the file is headerless"
            )
        return [dict(zip(self.header, row)) for row in self.rows]


def _split(text: str) -> List[List[str]]:
    """Split TSV text, tolerating a trailing newline and ragged rows."""
    reader = csv.reader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE)
    return [list(row) for row in reader]


def _strip_blank_edges(rows: Sequence[Sequence[str]]) -> List[List[str]]:
    """Drop lines that carry no cells at all, at the edges or between rows.

    An all-empty line is not a record: it has no genome, no sample and no
    measurement, so counting it would inflate a row count with nothing.
    Keeping leading and trailing blanks, however, would make a file that ends
    in a newline look as though it had a final empty row.

    Deliberately asymmetric about *position*: interior blanks are dropped
    alongside the edges because a wholly empty line carries the same absence
    of data wherever it appears. Lines with any populated cell are always
    preserved, including ones whose remaining cells are empty, since an empty
    cell inside a populated row is an unmeasured value and not a missing row.
    """
    return [
        list(r)
        for r in rows
        if not (len(r) == 0 or all(c.strip() == "" for c in r))
    ]


def detect_dialect(rows: Sequence[Sequence[str]]) -> TsvDialect:
    """Infer the shape of an already-split table.

    Raises:
        ParseError: if the table is empty, since no dialect can be
            established and guessing would silently pick a wrong header.
    """
    if not rows:
        raise ParseError("cannot determine dialect: table has no content")
    first = rows[0]
    if first and first[0].lstrip().startswith("#"):
        if len(rows) < 2:
            raise ParseError(
                "cannot determine dialect: comment line present but no header follows"
            )
        return TsvDialect.COMMENTED
    return TsvDialect.PLAIN


def parse_tsv_text(text: str, *, path: Path, headerless: bool = False) -> TsvTable:
    """Parse canonical TSV text that has already been read from disk.

    Args:
        text: File contents.
        path: Used for error messages and stored on the result.
        headerless: Set for ``genome_ids.tsv``. Suppresses header handling so
            the first line is treated as data, matching how
            ``validate_canonical.py`` reads the identity manifest.
    """
    if headerless:
        rows = _strip_blank_edges(_split(text))
        width = max((len(r) for r in rows), default=0)
        ragged = [
            number
            for number, row in enumerate(rows, start=1)
            if len(row) != width
        ]
        return TsvTable(
            path=path,
            dialect=TsvDialect.HEADERLESS,
            header=None,
            rows=rows,
            ragged_rows=ragged,
        )

    raw = _strip_blank_edges(_split(text))
    dialect = detect_dialect(raw)

    if dialect is TsvDialect.COMMENTED:
        comment = raw[0][0].lstrip()
        comment = comment[1:].strip() if comment.startswith("#") else comment
        body = raw[1:]
        if not body:
            raise ParseError(f"{path}: comment line present but no header follows")
        header = [c.strip() for c in body[0]]
        data = body[1:]
    else:
        comment = None
        header = [c.strip() for c in raw[0]]
        data = raw[1:]

    if not header or not any(header):
        raise ParseError(f"{path}: header row is empty")

    # A nameless or duplicated column name is not cosmetic. as_dicts() keys by
    # name, so two empty names (or a repeated one) would silently collapse into
    # a single key and lose a column without any error. Refuse instead.
    unnamed = [i for i, name in enumerate(header) if not name]
    if unnamed:
        raise ParseError(
            f"{path}: header has unnamed column(s) at position(s) "
            f"{[i + 1 for i in unnamed]}; a column that cannot be named "
            f"cannot be referenced without guessing"
        )
    duplicates = sorted({n for n in header if header.count(n) > 1})
    if duplicates:
        raise ParseError(
            f"{path}: header repeats column name(s) {duplicates}; duplicate "
            f"names would collapse when rows are keyed by name"
        )

    ragged = [
        number
        for number, row in enumerate(data, start=1)
        if len(row) != len(header)
    ]

    return TsvTable(
        path=path,
        dialect=dialect,
        header=header,
        rows=[list(r) for r in data],
        provenance_comment=comment,
        ragged_rows=ragged,
    )


def read_tsv(path: Path, *, headerless: bool = False) -> TsvTable:
    """Read and parse one canonical TSV file.

    Raises:
        ParseError: if the file cannot be read or parsed.
    """
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise ParseError(f"{path}: cannot read ({exc})") from exc
    return parse_tsv_text(text, path=Path(path), headerless=headerless)


def read_id_manifest(path: Path) -> TsvTable:
    """Read ``genome_ids.tsv`` as a headerless two-column manifest.

    This is the authoritative identity universe per
    ``tests/contracts/validate_canonical.py``, which reads each line by
    splitting on the first tab. The reader matches that behaviour: there is no
    header to skip, and treating line one as a header would silently drop a
    real genome from the universe.
    """
    return read_tsv(path, headerless=True)


def identity_universe(path: Path) -> List[str]:
    """The genome ids named by ``genome_ids.tsv``, in file order.

    Raises:
        ParseError: if the manifest is unreadable or a row has no id.
    """
    table = read_id_manifest(path)
    ids: List[str] = []
    for index, row in enumerate(table.rows, start=1):
        if not row or not row[0].strip():
            raise ParseError(
                f"{path}: line {index} of the identity manifest has no genome_id"
            )
        ids.append(row[0].strip())
    return ids


__all__ = [
    "TsvDialect",
    "TsvTable",
    "detect_dialect",
    "parse_tsv_text",
    "read_tsv",
    "read_id_manifest",
    "identity_universe",
]