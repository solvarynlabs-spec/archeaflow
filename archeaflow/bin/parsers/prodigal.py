#!/usr/bin/env python3
"""
prodigal.py – ArcheaFlow parser for Prodigal GFF gene-calling output.

New parser, written to ArcheaFlow Parser Contract v1.0 (see common.py) —
no legacy version existed to revise (bin/parsers/README.md listed this
as "not yet written"). Added because it was a genuine blocking gap, not
a stylistic one: the GENE and PROTEIN canonical entities (see
docs/DATA_CONTRACTS.md) have no other data source in this pipeline —
Prodigal is the only gene-calling tool ArcheaFlow runs, so without this
parser those two entities cannot be populated from real data at all.

Targets the GFF written by `prodigal -f gff` (see modules/local/prodigal/
main.nf's script block — `-f gff -o ${prefix}.gff`), a standard 9-column
GFF3-shaped file with one CDS feature row per predicted gene and Prodigal's
own key=value attributes in column 9. Parsed the same way barrnap.py parses
its GFF3 (Rule B: this is a genuinely headerless-by-specification format —
positional column access for the 9 GFF columns themselves is the documented
exception, not a Rule B violation; the *attribute* fields are extracted by
key name, never by position within column 9).

IMPORTANT — identity note (see docs/DATA_CONTRACTS.md "Identity model"):
Prodigal's own `ID=` attribute (e.g. "1_1", "1_2", ...) is only unique
*within one Prodigal run*, i.e. within one genome — it restarts at 1 for
every genome. It is NOT globally unique across a multi-genome pipeline run.
This parser preserves it verbatim as `gene_id`, exactly as every other
ArcheaFlow parser preserves a tool's own identifier — it does NOT prefix
or combine it with sample_id to manufacture a globally-unique value (that
would be normalization the parser has no business doing silently, and it
would break the fact that dbCAN/eggNOG-mapper/InterProScan's own output
also uses this exact same Prodigal-local ID as *their* gene/protein
identifier — see bin/parsers/dbcan_overview.py, eggnog.py, interproscan.py).
The compound key (sample_id, gene_id) is what's globally unique; building
tables that join correctly on that compound key is builder-layer work
(bin/builders/build_gene_table.py, build_protein_table.py).

`gene_length` is deliberately NOT computed here even though it's a
GENE canonical field (docs/DATA_CONTRACTS.md) — it's a trivial
`end - start + 1` derivation, but per Rule H that shaping is builder
work, not parsing; this parser reports start/end exactly as Prodigal
wrote them and nothing else.

Usage:
    python prodigal.py --input genome.prodigal.gff --sample-id my_sample
"""

import argparse
import sys
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd
from common import ParserResult

__version__ = "1.0.0"

GFF3_COLUMNS = ["seq_id", "source", "feature", "start", "end", "score", "strand", "phase", "attributes"]
NUMERIC_COLUMNS = ["start", "end"]

# Identity/positional fields Prodigal always writes for every predicted
# gene — absence of any of these means the row isn't usable.
REQUIRED_COLUMNS = ["seq_id", "start", "end", "strand", "gene_id"]

# Prodigal's standard per-gene attributes (prodigal.c / the -f gff writer).
# All are expected in normal operation, but kept optional-not-required
# per the same defensive convention as every other parser here — a future
# Prodigal release changing its attribute set shouldn't hard-fail the parse,
# it should drop the missing ones with a warning (Rule D).
#
# NOTE: Prodigal's attributes column also carries its own `score=` key,
# duplicating the native GFF score column (column 6, already captured as
# `score` below) — sometimes with slightly different string formatting
# (e.g. "246.7" vs "246.70") but the same value. Deliberately NOT included
# here to avoid a duplicate `score` column; the GFF column is kept as the
# single source for it.
ATTRIBUTE_FIELDS = [
    "partial", "start_type", "rbs_motif", "rbs_spacer", "gc_cont",
    "conscore", "cscore", "sscore", "rscore", "uscore", "tscore",
]


def _parse_attributes(attr_string: str) -> Dict[str, str]:
    """Parse a GFF3 attributes column (';'-separated key=value pairs) into a dict."""
    result: Dict[str, str] = {}
    for part in attr_string.strip().split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        key, _, value = part.partition("=")
        result[key.strip()] = value.strip()
    return result


def parse(input_path: str, sample_id: Optional[str] = None) -> ParserResult:
    """
    Parse a Prodigal GFF output file.

    Parameters
    ----------
    input_path : str
        Path to the Prodigal GFF output (`prodigal -f gff`).
    sample_id : str, optional
        Identifier for the genome this Prodigal run was called on;
        attached to every row. See the identity note in the module
        docstring — this is what makes `gene_id` globally unique,
        `gene_id` alone is only unique within this one file.

    Returns
    -------
    ParserResult
        .data columns: sample_id, seq_id, gene_id, start, end, strand,
        score, phase, plus whichever of ATTRIBUTE_FIELDS this run's
        attributes column included, and raw_attributes (the full
        unparsed string, preserved alongside per Rule F). One row per
        predicted CDS.
    """
    warnings: List[str] = []
    file_path = str(input_path)

    if not Path(file_path).exists():
        raise FileNotFoundError(f"Prodigal GFF not found: {file_path}")

    records = []
    attrs_seen: set = set()
    with open(file_path) as fh:
        for line_no, line in enumerate(fh, start=1):
            line = line.rstrip("\n")
            if not line.strip() or line.startswith("#"):
                continue
            fields = line.split("\t")
            if len(fields) != len(GFF3_COLUMNS):
                warnings.append(
                    f"Line {line_no}: expected {len(GFF3_COLUMNS)} GFF3 fields, "
                    f"got {len(fields)} — skipped."
                )
                continue
            row = dict(zip(GFF3_COLUMNS, fields))
            if row["feature"] != "CDS":
                # Prodigal's own -f gff output only ever writes CDS features,
                # but tolerate (and preserve, not drop) anything else it
                # might write rather than assuming — just don't silently
                # merge a non-CDS row into a table shaped for genes.
                warnings.append(
                    f"Line {line_no}: feature type '{row['feature']}' is not "
                    "'CDS' — kept, but this parser's schema targets Prodigal's "
                    "CDS calls specifically."
                )
            attrs = _parse_attributes(row.pop("attributes"))
            gene_id = attrs.get("ID", "")
            if not gene_id:
                warnings.append(f"Line {line_no}: no ID= attribute found; gene_id left empty.")
            record = {
                "seq_id": row["seq_id"],
                "gene_id": gene_id,
                "start": row["start"],
                "end": row["end"],
                "strand": row["strand"],
                "score": row["score"],
                "phase": row["phase"],
            }
            for field in ATTRIBUTE_FIELDS:
                if field in attrs:
                    record[field] = attrs[field]
                    attrs_seen.add(field)
            record["raw_attributes"] = ";".join(f"{k}={v}" for k, v in attrs.items())
            if sample_id is not None:
                record = {"sample_id": sample_id, **record}
            records.append(record)

    missing_attrs = [f for f in ATTRIBUTE_FIELDS if f not in attrs_seen]
    if missing_attrs and records:
        warnings.append(
            f"Attribute(s) not present on any row, omitted from output: {missing_attrs} "
            "(Prodigal version-dependent; never fabricated)."
        )

    cols = (["sample_id"] if sample_id is not None else []) + [
        "seq_id", "gene_id", "start", "end", "strand", "score", "phase",
    ] + [f for f in ATTRIBUTE_FIELDS if f in attrs_seen] + ["raw_attributes"]
    data = pd.DataFrame(records, columns=cols)

    for col in NUMERIC_COLUMNS:
        if col in data.columns:
            data[col] = pd.to_numeric(data[col], errors="coerce")
    if "score" in data.columns:
        data["score"] = pd.to_numeric(data["score"], errors="coerce")
    if "gc_cont" in data.columns:
        data["gc_cont"] = pd.to_numeric(data["gc_cont"], errors="coerce")

    if data.empty:
        warnings.append("No CDS features found in Prodigal output.")

    return ParserResult(
        data=data,
        sample_id=sample_id,
        source=file_path,
        parser="prodigal",
        parser_version=__version__,
        warnings=warnings,
        metadata={"tool": "Prodigal", "output_type": "gff"},
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(
        description="Parse a Prodigal GFF file into canonical format."
    )
    parser.add_argument("--input", "-i", required=True, help="Path to Prodigal GFF output")
    parser.add_argument("--sample-id", "-s", default=None, help="Sample identifier")
    args = parser.parse_args()

    result = parse(args.input, args.sample_id)
    result.data.to_csv(sys.stdout, sep="\t", index=False)
    if result.warnings:
        for w in result.warnings:
            print(f"# WARNING: {w}", file=sys.stderr)


if __name__ == "__main__":
    main()
