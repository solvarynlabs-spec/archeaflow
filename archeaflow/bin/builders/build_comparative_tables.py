#!/usr/bin/env python3

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from itertools import product
from pathlib import Path
from typing import Iterable


SCHEMA_VERSION = "1.0.0"
PARSER_VERSION = "1.1.0"

MASH_FIELDS = [
    "genome_i",
    "genome_j",
    "mash_distance",
    "p_value",
    "shared_hashes",
]

FASTANI_FIELDS = [
    "genome_i",
    "genome_j",
    "ani",
    "aligned_fragments",
    "total_query_fragments",
    "status",
]


def fail(message: str) -> None:
    raise ValueError(message)


def load_manifest(path: Path) -> tuple[list[str], dict[str, str]]:
    genome_ids: list[str] = []
    staged_to_genome: dict[str, str] = {}

    with path.open() as fh:
        for line_no, raw in enumerate(fh, start=1):
            line = raw.strip()

            if not line:
                continue

            fields = line.split("\t")
            if len(fields) != 2:
                fail(
                    f"{path}: line {line_no}: expected "
                    f"2 tab-separated columns (genome_id, staged_filename)"
                )

            genome_id, staged = (x.strip() for x in fields)

            if not genome_id:
                fail(f"{path}: line {line_no}: empty genome_id")

            if not staged:
                fail(f"{path}: line {line_no}: empty staged filename")

            if genome_id in genome_ids:
                fail(f"{path}: duplicate genome_id: {genome_id}")

            if staged in staged_to_genome:
                fail(f"{path}: duplicate staged filename: {staged}")

            genome_ids.append(genome_id)
            staged_to_genome[staged] = genome_id

    if not genome_ids:
        fail(f"{path}: manifest is empty")

    # Deterministic canonical genome order.
    genome_ids = sorted(genome_ids)

    return genome_ids, staged_to_genome


def expected_pairs(genomes: Iterable[str]) -> list[tuple[str, str]]:
    ordered = sorted(genomes)
    return list(product(ordered, ordered))


def parse_mash(
    path: Path,
    staged_to_genome: dict[str, str],
) -> dict[tuple[str, str], dict[str, str]]:
    rows: dict[tuple[str, str], dict[str, str]] = {}

    with path.open() as fh:
        reader = csv.reader(fh, delimiter="\t")

        for line_no, raw in enumerate(reader, start=1):
            if not raw:
                continue

            if len(raw) != 5:
                fail(
                    f"{path}: line {line_no}: expected 5 columns, "
                    f"got {len(raw)}"
                )

            ref, query, distance, pvalue, shared = raw

            if ref not in staged_to_genome:
                fail(
                    f"{path}: line {line_no}: unknown reference "
                    f"filename {ref!r}"
                )

            if query not in staged_to_genome:
                fail(
                    f"{path}: line {line_no}: unknown query "
                    f"filename {query!r}"
                )

            try:
                d = float(distance)
            except ValueError:
                fail(
                    f"{path}: line {line_no}: invalid MASH distance {distance!r}"
                )

            if d < 0:
                fail(
                    f"{path}: line {line_no}: negative MASH distance {d}"
                )

            try:
                float(pvalue)
            except ValueError:
                fail(
                    f"{path}: line {line_no}: invalid MASH p-value {pvalue!r}"
                )

            if "/" not in shared:
                fail(
                    f"{path}: line {line_no}: malformed shared-hash field "
                    f"{shared!r}"
                )

            genome_i = staged_to_genome[ref]
            genome_j = staged_to_genome[query]
            key = (genome_i, genome_j)

            if key in rows:
                fail(
                    f"{path}: duplicate MASH pair: "
                    f"{genome_i} -> {genome_j}"
                )

            rows[key] = {
                "genome_i": genome_i,
                "genome_j": genome_j,
                "mash_distance": distance,
                "p_value": pvalue,
                "shared_hashes": shared,
            }

    return rows


def parse_fastani(
    path: Path,
    staged_to_genome: dict[str, str],
) -> dict[tuple[str, str], dict[str, str]]:
    rows: dict[tuple[str, str], dict[str, str]] = {}

    with path.open() as fh:
        reader = csv.reader(fh, delimiter="\t")

        for line_no, raw in enumerate(reader, start=1):
            if not raw:
                continue

            if len(raw) != 5:
                fail(
                    f"{path}: line {line_no}: expected 5 columns, "
                    f"got {len(raw)}"
                )

            query, reference, ani, aligned, total = raw

            if query not in staged_to_genome:
                fail(
                    f"{path}: line {line_no}: unknown query "
                    f"filename {query!r}"
                )

            if reference not in staged_to_genome:
                fail(
                    f"{path}: line {line_no}: unknown reference "
                    f"filename {reference!r}"
                )

            try:
                ani_value = float(ani)
            except ValueError:
                fail(
                    f"{path}: line {line_no}: invalid ANI {ani!r}"
                )

            if not 0.0 <= ani_value <= 100.0:
                fail(
                    f"{path}: line {line_no}: ANI outside [0,100]: {ani}"
                )

            try:
                aligned_n = int(aligned)
                total_n = int(total)
            except ValueError:
                fail(
                    f"{path}: line {line_no}: fragment counts must be integers"
                )

            if aligned_n < 0 or total_n < 0:
                fail(
                    f"{path}: line {line_no}: fragment counts cannot be negative"
                )

            if aligned_n > total_n:
                fail(
                    f"{path}: line {line_no}: aligned fragments "
                    f"({aligned_n}) exceed total fragments ({total_n})"
                )

            genome_i = staged_to_genome[query]
            genome_j = staged_to_genome[reference]
            key = (genome_i, genome_j)

            if key in rows:
                fail(
                    f"{path}: duplicate FastANI pair: "
                    f"{genome_i} -> {genome_j}"
                )

            rows[key] = {
                "genome_i": genome_i,
                "genome_j": genome_j,
                "ani": ani,
                "aligned_fragments": aligned,
                "total_query_fragments": total,
                "status": "OK",
            }

    return rows


def write_tsv(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=fields,
            delimiter="\t",
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(rows)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def build(
    manifest: Path,
    mash_input: Path,
    fastani_input: Path,
    outdir: Path,
) -> dict:
    genomes, staged_to_genome = load_manifest(manifest)
    pairs = expected_pairs(genomes)
    expected = set(pairs)

    mash_native = parse_mash(mash_input, staged_to_genome)

    mash_extra = set(mash_native) - expected
    if mash_extra:
        fail(
            "MASH contains pairs outside the manifest: "
            + ", ".join(f"{a}->{b}" for a, b in sorted(mash_extra))
        )

    mash_missing = expected - set(mash_native)
    if mash_missing:
        fail(
            "MASH completeness failure. Missing pairs: "
            + ", ".join(f"{a}->{b}" for a, b in sorted(mash_missing))
        )

    fastani_native = parse_fastani(fastani_input, staged_to_genome)

    fastani_extra = set(fastani_native) - expected
    if fastani_extra:
        fail(
            "FastANI contains pairs outside the manifest: "
            + ", ".join(f"{a}->{b}" for a, b in sorted(fastani_extra))
        )

    mash_rows = [
        mash_native[pair]
        for pair in pairs
    ]

    fastani_rows: list[dict[str, str]] = []

    for pair in pairs:
        if pair in fastani_native:
            fastani_rows.append(fastani_native[pair])
        else:
            fastani_rows.append(
                {
                    "genome_i": pair[0],
                    "genome_j": pair[1],
                    "ani": "",
                    "aligned_fragments": "",
                    "total_query_fragments": "",
                    "status": "NO_RESULT",
                }
            )

    # Strict status contract.
    for row in fastani_rows:
        if row["status"] == "OK":
            if not row["ani"] or not row["aligned_fragments"] or not row["total_query_fragments"]:
                fail(
                    f"FastANI OK row contains missing numeric fields: "
                    f"{row['genome_i']} -> {row['genome_j']}"
                )

        elif row["status"] == "NO_RESULT":
            if any(
                row[field]
                for field in (
                    "ani",
                    "aligned_fragments",
                    "total_query_fragments",
                )
            ):
                fail(
                    f"FastANI NO_RESULT row contains numeric data: "
                    f"{row['genome_i']} -> {row['genome_j']}"
                )
        else:
            fail(
                f"Unknown FastANI status: {row['status']}"
            )

    outdir.mkdir(parents=True, exist_ok=True)

    mash_path = outdir / "mash_table.tsv"
    fastani_path = outdir / "fastani_table.tsv"

    write_tsv(mash_path, MASH_FIELDS, mash_rows)
    write_tsv(fastani_path, FASTANI_FIELDS, fastani_rows)

    no_result = sum(
        row["status"] == "NO_RESULT"
        for row in fastani_rows
    )
    ok = len(fastani_rows) - no_result

    summary = {
        "schema_version": SCHEMA_VERSION,
        "parser_version": PARSER_VERSION,
        "genome_ids": genomes,
        "n_genomes": len(genomes),
        "mash": {
            "expected_pairs": len(pairs),
            "observed_pairs": len(mash_native),
            "status_counts": {
                "OK": len(mash_native),
            },
            "complete": len(mash_native) == len(pairs),
            "sha256": sha256(mash_path),
        },
        "fastani": {
            "expected_pairs": len(pairs),
            "native_results": len(fastani_native),
            "canonical_rows": len(fastani_rows),
            "status_counts": {
                "OK": ok,
                "NO_RESULT": no_result,
            },
            "no_result_pairs": no_result,
            "complete_numeric_matrix": no_result == 0,
            "sha256": sha256(fastani_path),
        },
    }

    summary_path = outdir / "comparative_summary.json"

    with summary_path.open("w") as fh:
        json.dump(
            summary,
            fh,
            indent=2,
            sort_keys=True,
        )
        fh.write("\n")

    print(
        f"MASH: {len(mash_native)}/{len(pairs)} pairs"
    )
    print(
        f"FastANI: {ok} native results + {no_result} NO_RESULT"
    )
    print("COMPARATIVE CANONICALIZATION: PASS")

    return summary


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build deterministic canonical MASH/FastANI tables."
    )
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--mash", required=True)
    parser.add_argument("--fastani", required=True)
    parser.add_argument("--outdir", required=True)

    args = parser.parse_args()

    build(
        manifest=Path(args.manifest),
        mash_input=Path(args.mash),
        fastani_input=Path(args.fastani),
        outdir=Path(args.outdir),
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
