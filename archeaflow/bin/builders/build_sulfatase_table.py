#!/usr/bin/env python3
"""
build_sulfatase_table.py — builds the canonical SULFATASE table.

Source:
    <genome>/diamond.out.sulfatlas (dbCAN 5.x) or diamond.out.sulfatase (4.x)
    via bin/parsers/dbcan_sulfatase.py.

The parser owns native-format interpretation. This builder adds ArcheaFlow
genome identity, derives explicit SulfAtlas family/subfamily tokens from
`sul_id`, and stamps provenance. No statistical inference is performed here.


The subfamily token, and why a bare number is not usable
--------------------------------------------------------
SulfAtlas identifiers look like `S1_8`: family `S1`, subfamily `8`. The
subfamily number is meaningful ONLY within its family — an `8` from S1 and an
`8` from S3 are unrelated enzymes.

This builder therefore emits two subfamily fields:

    sulfatase_subfamily        the bare number, e.g. "8"    — descriptive only
    sulfatase_subfamily_token  the full token, e.g. "S1_8"  — the matrix column

Only `sulfatase_subfamily_token` may be used as a cross-genome feature.
Pivoting on the bare number silently merges unrelated subfamilies of different
families into one column (docs/DATA_CONTRACTS.md, C-INST).

**Hits with no subfamily are kept at family resolution.** dbCAN reports some
hits as a bare `S3` or `S4`, with no subfamily. Those are real SulfAtlas hits;
their token is simply the family itself. Assigning them
`sulfatase_subfamily_token = "S3"` keeps them in the subfamily matrix instead
of dropping them, which is what makes the aggregation invariant hold exactly:

    family_count[f] == sum of subfamily_count[s] for s under f      (C-AGG)

Measured on sample4: 92 rows, of which 3 are bare family hits. Dropping them —
as an earlier version did — made the family matrix total 92 while the subfamily
matrix totalled 89, breaking C-AGG between two canonical artifacts derived from
the same table.


Genomes with no sulfatase hits
------------------------------
A genome whose sulfatase search returns nothing keeps a row-free but RECORDED
presence: it appears in `genomes_seen`, so the matrix builder can emit a
zero-filled row for it. A genome silently absent from the matrix is
indistinguishable from a genome that was never analysed, which is the AF-6
distinction between "found none" and "did not look".


Note on E-values
----------------
Values such as `3.2199999999999996e-45` come from dbCAN that way — the float
round-trip happens upstream, in dbCAN's own output. The parser reads with
dtype=str and preserves the string exactly; do not "fix" this here.
"""

import argparse
import sys
from typing import Dict, Optional

import pandas as pd

from builder_common import derive_sulfatase_table, load_id_manifest, write_canonical


def build(dbcan_dir: str,
          id_manifest: Optional[Dict[str, str]] = None) -> pd.DataFrame:
    """
    Build the canonical sulfatase evidence table.

    The row-level derivation lives in builder_common.derive_sulfatase_table()
    because the matrix builder re-derives the same table from --dbcan-dir
    (AF-4: no builder imports another); this builder is the thin,
    table-emitting consumer of that shared derivation.
    """
    return derive_sulfatase_table(dbcan_dir, id_manifest=id_manifest)


def main():
    ap = argparse.ArgumentParser(description="Build the canonical SULFATASE table.")
    ap.add_argument("--dbcan-dir", required=True,
                    help="Directory containing per-genome dbCAN output.")
    ap.add_argument("--id-manifest", default=None,
                    help="TSV of genome_id<TAB>staged_filename. When given, genome "
                         "identity comes from workflow metadata rather than filenames.")
    ap.add_argument("--output", "-o", default=None)
    args = ap.parse_args()

    df = build(args.dbcan_dir,
               id_manifest=(load_id_manifest(args.id_manifest) if args.id_manifest else None))

    sort_by = ["sample_id", "target_id", "sul_id"]
    if args.output:
        write_canonical(df, args.output, sort_by=sort_by)
    else:
        df.sort_values(sort_by).to_csv(sys.stdout, sep="\t", index=False)


if __name__ == "__main__":
    main()