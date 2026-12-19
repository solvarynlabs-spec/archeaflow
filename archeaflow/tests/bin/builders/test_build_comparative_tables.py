from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

import importlib.util

BUILDER = (
    Path(__file__).resolve().parents[3]
    / "bin"
    / "builders"
    / "build_comparative_tables.py"
)

spec = importlib.util.spec_from_file_location(
    "build_comparative_tables",
    BUILDER,
)

module = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(module)

build = module.build


def write_manifest(path: Path) -> None:
    path.write_text(
        "\n".join(
            [
                "sample1\tsample1.fasta",
                "sample2\tsample2.fasta",
                "sample3\tsample3.fasta",
                "sample4\tsample4.fasta",
                "sample5\tsample5.fasta",
            ]
        )
        + "\n"
    )


def write_mash(path: Path) -> None:
    rows = []

    genomes = [
        "sample1.fasta",
        "sample2.fasta",
        "sample3.fasta",
        "sample4.fasta",
        "sample5.fasta",
    ]

    for ref in genomes:
        for query in genomes:
            distance = "0" if ref == query else "0.25"
            rows.append(
                "\t".join(
                    [
                        ref,
                        query,
                        distance,
                        "1e-10",
                        "100/10000",
                    ]
                )
            )

    path.write_text("\n".join(rows) + "\n")


def write_fastani(path: Path) -> None:
    rows = []

    genomes = [
        "sample1.fasta",
        "sample2.fasta",
        "sample3.fasta",
        "sample4.fasta",
        "sample5.fasta",
    ]

    no_result = {
        ("sample4.fasta", "sample5.fasta"),
        ("sample5.fasta", "sample3.fasta"),
        ("sample5.fasta", "sample4.fasta"),
    }

    for query in genomes:
        for ref in genomes:
            if (query, ref) in no_result:
                continue

            ani = "100" if query == ref else "80.0"

            rows.append(
                "\t".join(
                    [
                        query,
                        ref,
                        ani,
                        "100",
                        "100",
                    ]
                )
            )

    path.write_text("\n".join(rows) + "\n")


def test_real_five_genome_contract(tmp_path: Path):
    manifest = tmp_path / "genome_ids.tsv"
    mash = tmp_path / "mash.tsv"
    fastani = tmp_path / "fastani.tsv"
    outdir = tmp_path / "out"

    write_manifest(manifest)
    write_mash(mash)
    write_fastani(fastani)

    summary = build(
        manifest=manifest,
        mash_input=mash,
        fastani_input=fastani,
        outdir=outdir,
    )

    assert summary["n_genomes"] == 5

    assert summary["mash"]["expected_pairs"] == 25
    assert summary["mash"]["observed_pairs"] == 25
    assert summary["mash"]["complete"] is True

    assert summary["fastani"]["expected_pairs"] == 25
    assert summary["fastani"]["native_results"] == 22
    assert summary["fastani"]["canonical_rows"] == 25
    assert summary["fastani"]["no_result_pairs"] == 3
    assert summary["fastani"]["complete_numeric_matrix"] is False

    with (outdir / "fastani_table.tsv").open() as fh:
        rows = list(csv.DictReader(fh, delimiter="\t"))

    assert len(rows) == 25

    ok = [r for r in rows if r["status"] == "OK"]
    no_result = [r for r in rows if r["status"] == "NO_RESULT"]

    assert len(ok) == 22
    assert len(no_result) == 3

    observed_no_result = {
        (r["genome_i"], r["genome_j"])
        for r in no_result
    }

    assert observed_no_result == {
        ("sample4", "sample5"),
        ("sample5", "sample3"),
        ("sample5", "sample4"),
    }

    # Deterministic pair order
    expected_order = [
        (f"sample{i}", f"sample{j}")
        for i in range(1, 6)
        for j in range(1, 6)
    ]

    observed_order = [
        (r["genome_i"], r["genome_j"])
        for r in rows
    ]

    assert observed_order == expected_order

    summary_json = json.loads(
        (outdir / "comparative_summary.json").read_text()
    )

    assert summary_json["schema_version"] == "1.0.0"
    assert summary_json["parser_version"] == "1.1.0"
    assert "sha256" in summary_json["mash"]
    assert "sha256" in summary_json["fastani"]


def test_unknown_mash_genome_fails(tmp_path: Path):
    manifest = tmp_path / "genome_ids.tsv"
    mash = tmp_path / "mash.tsv"
    fastani = tmp_path / "fastani.tsv"

    write_manifest(manifest)
    write_mash(mash)
    write_fastani(fastani)

    mash.write_text(
        "sample1.fasta\tUNKNOWN.fasta\t0.2\t1e-5\t10/10000\n"
    )

    with pytest.raises(ValueError, match="unknown query"):
        build(
            manifest=manifest,
            mash_input=mash,
            fastani_input=fastani,
            outdir=tmp_path / "out",
        )


def test_duplicate_fastani_pair_fails(tmp_path: Path):
    manifest = tmp_path / "genome_ids.tsv"
    mash = tmp_path / "mash.tsv"
    fastani = tmp_path / "fastani.tsv"

    write_manifest(manifest)
    write_mash(mash)
    write_fastani(fastani)

    with fastani.open("a") as fh:
        fh.write("sample1.fasta\tsample2.fasta\t80\t100\t100\n")

    with pytest.raises(ValueError, match="duplicate FastANI pair"):
        build(
            manifest=manifest,
            mash_input=mash,
            fastani_input=fastani,
            outdir=tmp_path / "out",
        )


def test_invalid_ani_fails(tmp_path: Path):
    manifest = tmp_path / "genome_ids.tsv"
    mash = tmp_path / "mash.tsv"
    fastani = tmp_path / "fastani.tsv"

    write_manifest(manifest)
    write_mash(mash)
    write_fastani(fastani)

    lines = fastani.read_text().splitlines()
    lines[0] = "sample1.fasta\tsample1.fasta\t120\t100\t100"
    fastani.write_text("\n".join(lines) + "\n")

    with pytest.raises(ValueError, match="ANI outside"):
        build(
            manifest=manifest,
            mash_input=mash,
            fastani_input=fastani,
            outdir=tmp_path / "out",
        )


def test_invalid_fastani_status_contract_fails(tmp_path: Path):
    manifest = tmp_path / "genome_ids.tsv"
    mash = tmp_path / "mash.tsv"
    fastani = tmp_path / "fastani.tsv"

    write_manifest(manifest)
    write_mash(mash)
    write_fastani(fastani)

    # Corrupt a native row so aligned fragments exceed total fragments.
    lines = fastani.read_text().splitlines()
    lines[0] = "sample1.fasta\tsample1.fasta\t100\t101\t100"
    fastani.write_text("\n".join(lines) + "\n")

    with pytest.raises(ValueError, match="exceed total fragments"):
        build(
            manifest=manifest,
            mash_input=mash,
            fastani_input=fastani,
            outdir=tmp_path / "out",
        )
