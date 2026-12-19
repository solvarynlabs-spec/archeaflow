#!/usr/bin/env python3
"""
dbcan_diamond.py — ArcheaFlow parser for dbCAN's DIAMOND CAZy search output.

Parses `diamond.out` and returns one canonical record per (gene, CAZy family)
observation, preserving DIAMOND's own alignment statistics.

Parser Contract:
    sample_id
    gene_id
    cazyme_family
    raw_cazyme_hit
    cazy_accession
    ec_number
    subject_source
    percent_identity
    alignment_length
    gene_start
    gene_end
    evalue
    bit_score

Why this file and not overview.tsv
----------------------------------
`overview.tsv` is documented by dbCAN as a *summary*. Its DIAMOND column
concatenates the fields of a subject ID with "+", which is lossy and
ambiguous: "GT1+201643+Melli1_GeneCatalog_proteins_20150227.aa.fasta" cannot be
reliably decomposed, and reading its leading token as "the family" is wrong for
the majority NCBI-style entries, where the family comes LAST.

`diamond.out` is DIAMOND's own tabular output with named columns. The subject
ID arrives intact in a single `CAZy ID` field, and E-value, bit score, percent
identity and alignment coordinates are preserved — all of which overview.tsv
discards. It also carries EC numbers that overview.tsv's own EC# column leaves
as "-".

This parser preserves; it does not filter. dbCAN's own definition of a CAZyme
("predicted by at least 2 tools") is a scientific threshold and belongs to the
builder layer, not here. See docs/ARCHITECTURE.md AF-3 and §2.

The CAZy ID grammar
-------------------
Characterised against all 342 DIAMOND hits in the five-genome reference run.
Four variants occur, and the position of the family is NOT constant:

    fields  count  example                                        family position
    2       285    ULQ52457.1|GH9                                 last
    3        50    GT1|201643|Melli1_...aa.fasta                  leading run
    4         2    AFK20874.1|CBM5|GH18|3.2.1.14                  middle run
    5         5    GH13_22|GH13_22|GT5|2304|Uncre1_...aa.fasta    leading run

Any rule of the form "the family is field N" is therefore wrong for at least
one real variant. Instead every field is CLASSIFIED by its own shape —
accession, family, EC number, or source filename — and the result is checked
for coherence. A subject ID that cannot be classified raises, naming the
offending value, rather than being skipped or guessed at: a silently dropped
DIAMOND hit reads downstream as "this genome lacks this enzyme", which is a
false biological negative.

Note on unclassified families
-----------------------------
GH0, GT0, AA0 and similar are REAL CAZy designations — CAZy maintains a small
number of unclassified families. They are not parse failures and not
placeholders. They are preserved as-is; the builder flags them so that
family-level composition analyses can exclude them deliberately.
"""

import argparse
import re
import sys
from pathlib import Path
from typing import List, Optional, Tuple

import pandas as pd

from common import ParserResult, find_column, read_table


__version__ = "1.0.0"

# The native filename dbCAN writes for its DIAMOND CAZy search output. AF-3:
# a builder locates a tool's output by asking the parser that owns the format,
# so a dbCAN rename is fixed here and nowhere else.
NATIVE_FILENAME = "diamond.out"

# Canonical output schema, shared by the normal and the empty-result paths so
# downstream builders can rely on a stable column set even for zero hits.
CANONICAL_COLUMNS = [
    "sample_id", "gene_id", "cazyme_family", "raw_cazyme_hit",
    "cazy_accession", "ec_number", "subject_source",
    "percent_identity", "alignment_length", "gene_start", "gene_end",
    "evalue", "bit_score",
]


def _is_empty_file(path: str) -> bool:
    """True when the file exists but holds no parseable DIAMOND rows.

    dbCAN writes an empty diamond.out rather than failing when its DIAMOND
    search produces no alignments (or is interrupted before writing), so the
    empty file is the tool's own "zero hits" representation. Whitespace-only
    counts as empty too: a header-less 0-row DIAMOND file is indistinguishable
    from a truly empty one, and read_table() would raise on both.
    """
    path = Path(path)
    if not path.exists():
        return False
    return not path.read_text(errors="replace").strip()


# ---------------------------------------------------------------------------
# Column aliases
# ---------------------------------------------------------------------------

GENE_ID_ALIASES = ["gene id", "gene_id", "query", "qseqid"]
CAZY_ID_ALIASES = ["cazy id", "cazy_id", "subject", "sseqid"]

# Optional alignment statistics. Absent columns become empty fields rather than
# parse failures, because DIAMOND's column set is configurable.
OPTIONAL_COLUMNS = {
    "percent_identity": ["% identical", "%identical", "pident", "percent identical"],
    "alignment_length": ["length", "alignment length"],
    "gene_start": ["gene start", "qstart"],
    "gene_end": ["gene end", "qend"],
    "evalue": ["e value", "evalue", "e-value"],
    "bit_score": ["bit score", "bitscore"],
}


# ---------------------------------------------------------------------------
# Field shape classification
# ---------------------------------------------------------------------------

# A CAZy family token: letters, digits, optional subfamily suffix in either the
# official CAZy form (GH5_4) or the dbCAN-sub eCAMI form (GH5_e123).
FAMILY_RE = re.compile(r"^[A-Za-z]{2,4}\d+(?:_e?\d+)?$")

# An EC number, including partial forms such as 3.2.1.- .
EC_RE = re.compile(r"^\d+\.\d+\.\d+\.[\d-]+$")

# A source proteome filename. JGI-derived CAZyDB entries carry one.
SOURCE_FILE_RE = re.compile(r"\.(?:fasta|fa|faa)$", re.IGNORECASE)

# A sequence accession: GenBank style (ULQ52457.1, AFK20874.1), RefSeq
# protein style (WP_020529975.1 — observed in the 10M run's diamond.out
# against the current CAZyDB, whose subject IDs the original 342-hit
# grammar never saw), or a bare numeric JGI protein ID (201643, 2304).
ACCESSION_RE = re.compile(r"^(?:[A-Za-z]{2,3}\d{4,}(?:\.\d+)?|WP_\d+(?:\.\d+)?|\d{3,})$")

FIELD_FAMILY = "family"
FIELD_EC = "ec"
FIELD_SOURCE = "source"
FIELD_ACCESSION = "accession"


def classify_field(field: str) -> Optional[str]:
    """
    Classify one "|"-delimited field of a CAZy ID by its own shape.

    Order matters. Source filenames are tested first because a filename may
    contain digits that would otherwise look accession-like, and EC numbers
    before accessions because a bare numeric accession must not swallow a
    dotted EC.

    Returns None for a field matching no known shape, which the caller turns
    into a loud failure.
    """
    if SOURCE_FILE_RE.search(field):
        return FIELD_SOURCE
    if EC_RE.match(field):
        return FIELD_EC
    if FAMILY_RE.match(field):
        return FIELD_FAMILY
    if ACCESSION_RE.match(field):
        return FIELD_ACCESSION
    return None


def parse_cazy_id(cazy_id: str) -> Tuple[List[str], str, str, str]:
    """
    Decompose a CAZy ID into (families, accession, ec_number, source_file).

    Every field is classified independently, so the parser is indifferent to
    field ORDER — which is essential, because the family comes last in NCBI
    entries and first in JGI entries.

    Raises ValueError when a field cannot be classified, or when no family is
    present at all. Both indicate the grammar has changed and needs review, not
    that the hit should be discarded.
    """
    if not isinstance(cazy_id, str) or not cazy_id.strip():
        raise ValueError("Empty CAZy ID.")

    fields = [f.strip() for f in cazy_id.strip().split("|") if f.strip()]
    if not fields:
        raise ValueError(f"CAZy ID {cazy_id!r} contains no usable fields.")

    families: List[str] = []
    accession = ""
    ec_number = ""
    source_file = ""

    for field in fields:
        kind = classify_field(field)

        if kind == FIELD_FAMILY:
            families.append(field)
        elif kind == FIELD_EC:
            # Multiple ECs are possible in principle; keep them all, joined the
            # way dbCAN joins multi-valued fields elsewhere.
            ec_number = f"{ec_number};{field}" if ec_number else field
        elif kind == FIELD_SOURCE:
            source_file = field
        elif kind == FIELD_ACCESSION:
            if accession:
                raise ValueError(
                    f"CAZy ID {cazy_id!r} has more than one accession-like field "
                    f"({accession!r} and {field!r}); the grammar has changed."
                )
            accession = field
        else:
            raise ValueError(
                f"CAZy ID {cazy_id!r} contains an unrecognised field {field!r}. "
                f"The CAZyDB subject-ID format may have changed. Review "
                f"bin/parsers/dbcan_diamond.py rather than ignoring this hit — "
                f"a dropped DIAMOND hit reads downstream as a missing enzyme."
            )

    if not families:
        raise ValueError(
            f"CAZy ID {cazy_id!r} yielded no CAZy family token. Every DIAMOND "
            f"hit against CAZyDB must name at least one family."
        )

    return families, accession, ec_number, source_file


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

def parse(input_path: str, sample_id: Optional[str] = None) -> ParserResult:
    """
    Parse dbCAN's diamond.out into the canonical ArcheaFlow schema.

    One record per (gene, family) pair. A subject protein carrying several
    domains — e.g. GH13_22|GH13_22|GT5 — therefore produces several records
    from one DIAMOND hit, each retaining that hit's alignment statistics. The
    repeated family in that example is not deduplicated: the reference protein
    genuinely carries two GH13_22 domains, and collapsing them would discard a
    real observation.
    """
    warnings: List[str] = []
    file_path = str(input_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(f"DIAMOND output not found: {file_path}")

    # dbCAN degrades gracefully when its DIAMOND CAZy search fails or returns
    # no alignments: it writes an EMPTY diamond.out and falls back to HMMER-only
    # evidence (documented in the DBCAN process preflight). An empty file is
    # therefore a real result -- "no DIAMOND hits" -- not a missing one. Absence
    # of the file and absence of hits are different outcomes (AF-6), and the
    # builder distinguishes them: empty is zero, missing is "tool did not run".
    # Raising here would crash the whole canonical build on a legitimate
    # zero-hit genome (observed in the C.4 combined run for sample_2, whose
    # diamond.out was 0 bytes after the DIAMOND step was OOM-killed).
    if _is_empty_file(file_path):
        data = pd.DataFrame(columns=CANONICAL_COLUMNS)
        return ParserResult(
            data=data,
            sample_id=sample_id,
            source=file_path,
            parser="dbcan_diamond",
            parser_version=__version__,
            warnings=["No DIAMOND CAZyme hits detected."],
            metadata={"tool": "dbCAN", "output_type": "diamond"},
        )

    try:
        df = read_table(file_path)
    except Exception as exc:
        raise ValueError(f"Failed to read DIAMOND output: {exc}") from exc

    gene_col = find_column(df, GENE_ID_ALIASES)
    if gene_col is None:
        raise ValueError(
            f"No gene ID column found. Looked for {GENE_ID_ALIASES}. "
            f"Available columns: {list(df.columns)}"
        )

    cazy_col = find_column(df, CAZY_ID_ALIASES)
    if cazy_col is None:
        raise ValueError(
            f"No CAZy ID column found. Looked for {CAZY_ID_ALIASES}. "
            f"Available columns: {list(df.columns)}"
        )

    optional_cols = {}
    for name, aliases in OPTIONAL_COLUMNS.items():
        resolved = find_column(df, aliases)
        optional_cols[name] = resolved
        if resolved is None:
            warnings.append(f"No {name} column found; field will be empty.")

    records = []

    for row_number, (_, row) in enumerate(df.iterrows(), start=2):
        gene_id = str(row[gene_col]).strip()
        cazy_id = str(row[cazy_col]).strip()

        if not gene_id or not cazy_id:
            continue

        try:
            families, accession, ec_number, source_file = parse_cazy_id(cazy_id)
        except ValueError as exc:
            # Re-raise with the file and line, so a grammar change is
            # immediately locatable instead of merely reported.
            raise ValueError(f"{file_path} line {row_number}: {exc}") from exc

        extras = {
            name: ("" if col is None else str(row[col]).strip())
            for name, col in optional_cols.items()
        }

        for family in families:
            records.append({
                "sample_id": sample_id,
                "gene_id": gene_id,
                "cazyme_family": family,
                "raw_cazyme_hit": cazy_id,
                "cazy_accession": accession,
                "ec_number": ec_number,
                "subject_source": source_file,
                **extras,
            })

    canonical_columns = CANONICAL_COLUMNS

    data = pd.DataFrame(records, columns=canonical_columns)

    if data.empty:
        warnings.append("No DIAMOND CAZyme hits detected.")

    return ParserResult(
        data=data,
        sample_id=sample_id,
        source=file_path,
        parser="dbcan_diamond",
        parser_version=__version__,
        warnings=warnings,
        metadata={"tool": "dbCAN", "output_type": "diamond"},
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Parse dbCAN diamond.out into the canonical ArcheaFlow CAZyme table."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to diamond.out")
    parser.add_argument("--sample-id", "-s", default=None, help="Sample/genome identifier")
    args = parser.parse_args()

    result = parse(args.input, args.sample_id)
    result.data.to_csv(sys.stdout, sep="\t", index=False)

    for warning in result.warnings:
        print(f"# WARNING: {warning}", file=sys.stderr)


if __name__ == "__main__":
    main()
