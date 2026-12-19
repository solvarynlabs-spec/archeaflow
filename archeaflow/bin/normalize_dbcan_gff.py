#!/usr/bin/env python3

import re
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) != 4:
        print(
            "Usage: normalize_dbcan_gff.py INPUT_FAA INPUT_GFF OUTPUT_GFF",
            file=sys.stderr,
        )
        return 2

    faa_path = Path(sys.argv[1])
    gff_path = Path(sys.argv[2])
    out_path = Path(sys.argv[3])

    mapping = {}

    with faa_path.open() as fh:
        for line in fh:
            if not line.startswith(">"):
                continue

            header = line[1:].strip()
            canonical_id = header.split()[0]

            match = re.search(r"(?:^|\s)ID=([^;\s]+)", header)
            if not match:
                raise SystemExit(
                    f"ERROR: FAA header has no Prodigal ID=: {header}"
                )

            prodigal_id = match.group(1)

            if prodigal_id in mapping:
                raise SystemExit(
                    f"ERROR: duplicate Prodigal FAA ID: {prodigal_id}"
                )

            if canonical_id in mapping.values():
                raise SystemExit(
                    f"ERROR: duplicate canonical protein ID: {canonical_id}"
                )

            mapping[prodigal_id] = canonical_id

    if not mapping:
        raise SystemExit("ERROR: no protein IDs recovered from FAA")

    rewritten = 0
    seen_gff_ids = set()

    with gff_path.open() as fin, out_path.open("w") as fout:
        fout.write("##gff-version 3\n")

        for raw in fin:
            if raw.startswith("#"):
                continue

            cols = raw.rstrip("\n").split("\t")

            if len(cols) != 9:
                raise SystemExit(
                    f"ERROR: malformed GFF record with {len(cols)} columns"
                )

            if cols[2] != "CDS":
                continue

            attrs = cols[8]

            match = re.search(r"(?:^|;)ID=([^;]+)", attrs)
            if not match:
                raise SystemExit(
                    "ERROR: CDS record has no ID attribute:\n" + raw
                )

            old_id = match.group(1)

            if old_id not in mapping:
                raise SystemExit(
                    f"ERROR: GFF ID {old_id} has no matching FAA ID"
                )

            canonical_id = mapping[old_id]

            if canonical_id in seen_gff_ids:
                raise SystemExit(
                    f"ERROR: duplicate canonical GFF protein ID: {canonical_id}"
                )

            seen_gff_ids.add(canonical_id)

            cols[8] = (
                f"ID={canonical_id};"
                f"protein_id={canonical_id}"
            )

            fout.write("\t".join(cols) + "\n")
            rewritten += 1

    faa_ids = set(mapping.values())
    gff_ids = seen_gff_ids

    missing_from_gff = faa_ids - gff_ids
    extra_in_gff = gff_ids - faa_ids

    if missing_from_gff:
        raise SystemExit(
            "ERROR: FAA proteins missing from normalized GFF: "
            + ", ".join(sorted(missing_from_gff)[:10])
        )

    if extra_in_gff:
        raise SystemExit(
            "ERROR: normalized GFF contains proteins absent from FAA: "
            + ", ".join(sorted(extra_in_gff)[:10])
        )

    if len(faa_ids) != len(gff_ids):
        raise SystemExit(
            f"ERROR: FAA/GFF count mismatch: "
            f"FAA={len(faa_ids)} GFF={len(gff_ids)}"
        )

    print(f"Validated FAA proteins : {len(faa_ids)}")
    print(f"Normalized GFF CDS     : {rewritten}")
    print("IDENTITY CONTRACT      : PASS")
    print(f"Output                 : {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
