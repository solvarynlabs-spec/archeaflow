"""Tests for the TaxProfiler canonical registration (Stage 2I).

Two layers are covered together because the defect they close crossed the
boundary between them:

  - ``bin/taxprofiler_handoff.py`` splits a run-scoped, multi-sample
    normalized handoff into one per-sample handoff directory. Before it
    existed, ADAPTER_RESULT_CONSUMER copied the whole records file into every
    per-sample handoff, and the builder refused the cross-sample leak.
  - ``bin/builders/build_taxprofiler_table.py`` registers the split handoff.
    A records file with a header and no data rows is a validated zero
    (NO_HITS), not a malformed file; a SUCCESS stage with zero rows is still
    a contradiction.

Every case is written from a handoff on disk, so the tests exercise the real
manifest/records format rather than a reconstruction of it.
"""

import csv
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

BIN = Path(__file__).resolve().parents[3] / "bin"
sys.path.insert(0, str(BIN))
sys.path.insert(0, str(BIN / "builders"))

import build_taxprofiler_table as btt  # noqa: E402
import taxprofiler_handoff as th  # noqa: E402

HEADER = [
    "sample_id", "tool", "db_name", "taxon_id", "count", "count_semantics",
    "run_id", "pipeline", "pipeline_version", "source_file",
]
RUN_ID = "tp-run-1"


def _write_records(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows(rows)


def _record(sample_id, tool, taxon_id, count, source_file):
    semantics = "classified_reads" if tool == "kraken2" else "estimated_reads"
    return [sample_id, tool, "kdb", taxon_id, count, semantics, RUN_ID,
            "nf-core/taxprofiler", "2.0.1", source_file]


def _write_handoff(root, name, *, sample_ids=("s1",), tool_rows=None,
                   stages=None, records_override=None):
    """Write a normalized multi-sample handoff.

    ``tool_rows`` maps tool -> [(sample_id, taxon_id, count), ...]. Evidence
    files are written for every tool so each ``source_file`` resolves.
    """
    handoff = root / name
    handoff.mkdir(parents=True, exist_ok=True)
    tool_rows = tool_rows or {
        "kraken2": [(sample_id, "562", "10") for sample_id in sample_ids],
    }
    profiles = []
    for tool, rows in tool_rows.items():
        evidence = f"evidence/taxpasta/{tool}_kdb.txt"
        (handoff / evidence).parent.mkdir(parents=True, exist_ok=True)
        (handoff / evidence).write_text("taxon\tcount\n", encoding="utf-8")
        records = f"profiles/{tool}__kdb.records.tsv"
        record_rows = records_override if records_override is not None else [
            _record(sample_id, tool, taxon_id, count, evidence)
            for sample_id, taxon_id, count in rows
        ]
        _write_records(handoff / records, record_rows)
        profiles.append({
            "tool": tool,
            "db_name": "kdb",
            "count_semantics": (
                "classified_reads" if tool == "kraken2" else "estimated_reads"
            ),
            "state": "SUCCESS",
            "records": records,
            "evidence": evidence,
            "count": len(record_rows),
        })
    if stages is None:
        stages = {tool: "SUCCESS" for tool in tool_rows}
    manifest = {
        "manifest_version": "1.1",
        "pipeline": "nf-core/taxprofiler",
        "pipeline_version": "2.0.1",
        "run_id": RUN_ID,
        "samples": [
            {"sample_id": sample_id, "run_accession": sample_id,
             "run_accession_source": "supplied", "stages": dict(stages)}
            for sample_id in sample_ids
        ],
        "databases": [],
        "profiles": profiles,
    }
    import yaml
    (handoff / "run_manifest.yml").write_text(
        yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8"
    )
    return handoff


def _read(path):
    return pd.read_csv(path, sep="\t", dtype=str, keep_default_na=False)


# ---------------------------------------------------------------------------
# Per-sample split (B1)
# ---------------------------------------------------------------------------

def test_split_keeps_only_the_declared_sample_and_preserves_the_header(tmp_path):
    source = _write_handoff(
        tmp_path / "run", "s1.taxprofiler",
        sample_ids=("s1", "s2"),
        tool_rows={"kraken2": [
            ("s1", "562", "10"), ("s2", "562", "99"), ("s1", "1280", "4"),
        ]},
    )
    import yaml
    original = yaml.safe_load((source / "run_manifest.yml").read_text())

    filtered = th.filter_handoff_records(str(source), "s1", original["profiles"])

    assert original["profiles"][0]["count"] == 3, "the caller's manifest is never mutated"
    assert filtered[0]["count"] == 2
    with open(source / "profiles/kraken2__kdb.records.tsv", newline="") as fh:
        rows = list(csv.reader(fh, delimiter="\t"))
    assert rows[0] == HEADER
    assert [row[0] for row in rows[1:]] == ["s1", "s1"]
    assert [row[4] for row in rows[1:]] == ["10", "4"]


def test_split_makes_a_sample_without_hits_header_only(tmp_path):
    source = _write_handoff(
        tmp_path / "run", "s1.taxprofiler",
        sample_ids=("s1", "s2"),
        tool_rows={"kraken2": [("s2", "562", "99")]},
    )
    import yaml
    manifest = yaml.safe_load((source / "run_manifest.yml").read_text())

    filtered = th.filter_handoff_records(str(source), "s1", manifest["profiles"])

    assert filtered[0]["count"] == 0
    text = (source / "profiles/kraken2__kdb.records.tsv").read_text()
    assert text == "\t".join(HEADER) + "\n"


def test_split_never_touches_outside_the_handoff(tmp_path):
    handoff = _write_handoff(tmp_path / "run", "s1.taxprofiler")
    import yaml
    manifest = yaml.safe_load((handoff / "run_manifest.yml").read_text())
    manifest["profiles"][0]["records"] = "../escape.records.tsv"

    with pytest.raises(th.HandoffError, match="outside the handoff"):
        th.filter_handoff_records(str(handoff), "s1", manifest["profiles"])


def test_split_rejects_a_records_file_without_a_sample_column(tmp_path):
    handoff = _write_handoff(tmp_path / "run", "s1.taxprofiler")
    path = handoff / "profiles/kraken2__kdb.records.tsv"
    path.write_text("tool\ttaxon_id\tcount\nkraken2\t562\t10\n")
    import yaml
    manifest = yaml.safe_load((handoff / "run_manifest.yml").read_text())

    with pytest.raises(th.HandoffError, match="sample_id"):
        th.filter_handoff_records(str(handoff), "s1", manifest["profiles"])


# ---------------------------------------------------------------------------
# Builder after the split (B1 + M1)
# ---------------------------------------------------------------------------

def test_builder_registers_one_row_per_sample_after_split(tmp_path):
    source = _write_handoff(
        tmp_path / "run", "source.taxprofiler",
        sample_ids=("s1", "s2"),
        tool_rows={"kraken2": [
            ("s1", "562", "10"), ("s2", "562", "99"),
        ]},
    )
    import yaml
    manifest = yaml.safe_load((source / "run_manifest.yml").read_text())

    handoffs = tmp_path / "handoffs"
    handoffs.mkdir()
    for sample_id in ("s1", "s2"):
        dest = handoffs / f"{sample_id}.taxprofiler"
        import shutil
        shutil.copytree(source, dest)
        per_sample = th.filter_handoff_records(str(dest), sample_id, manifest["profiles"])
        data = dict(manifest)
        data["samples"] = [
            sample for sample in manifest["samples"] if sample["sample_id"] == sample_id
        ]
        data["profiles"] = per_sample
        (dest / "run_manifest.yml").write_text(
            yaml.safe_dump(data, sort_keys=False), encoding="utf-8"
        )

    tables = btt.build(
        str(handoffs),
        id_manifest={"s1.taxprofiler": "s1", "s2.taxprofiler": "s2"},
    )

    profile = tables["taxonomic_profile_table"]
    assert sorted((row["genome_id"], row["taxon_id"], row["count"]) for row in profile) == [
        ("s1", "562", "10"), ("s2", "562", "99"),
    ]
    assert {row["genome_id"] for row in profile if row["sample_id"] != row["genome_id"]} == set()
    status = tables["taxonomic_profile_status"]
    assert sorted((row["genome_id"], row["status"], row["total_count"]) for row in status) == [
        ("s1", "SUCCESS", 10), ("s2", "SUCCESS", 99),
    ]


def test_builder_refuses_a_cross_sample_leak_if_the_split_is_bypassed(tmp_path):
    handoff = _write_handoff(
        tmp_path / "handoffs", "s1.taxprofiler",
        sample_ids=("s1",),
        tool_rows={"kraken2": [("s1", "562", "10"), ("s2", "562", "99")]},
    )
    with pytest.raises(btt.HandoffError, match="cross-sample leak"):
        btt.build(str(handoff.parent), id_manifest={"s1.taxprofiler": "s1"})


def test_header_only_profile_is_a_valid_zero(tmp_path):
    handoff = _write_handoff(
        tmp_path / "handoffs", "s1.taxprofiler",
        tool_rows={"kraken2": []}, stages={"kraken2": "NO_HITS"},
    )
    tables = btt.build(str(handoff.parent), id_manifest={"s1.taxprofiler": "s1"})

    assert tables["taxonomic_profile_table"] == []
    (status,) = tables["taxonomic_profile_status"]
    assert status["status"] == "NO_HITS"
    assert status["total_count"] == 0
    assert status["taxa_count"] == 0


def test_success_stage_with_zero_rows_is_still_a_contradiction(tmp_path):
    handoff = _write_handoff(
        tmp_path / "handoffs", "s1.taxprofiler",
        tool_rows={"kraken2": []}, stages={"kraken2": "SUCCESS"},
    )
    with pytest.raises(btt.HandoffError, match="contradicts the transcribed evidence"):
        btt.build(str(handoff.parent), id_manifest={"s1.taxprofiler": "s1"})


def test_records_file_without_a_header_is_a_hard_error(tmp_path):
    """An empty file is not a validated zero: only a header makes a zero real."""
    handoff = _write_handoff(tmp_path / "handoffs", "s1.taxprofiler")
    (handoff / "profiles" / "kraken2__kdb.records.tsv").write_text("", encoding="utf-8")

    with pytest.raises(btt.HandoffError, match="no header"):
        btt.build(str(handoff.parent), id_manifest={"s1.taxprofiler": "s1"})


def test_missing_records_file_is_a_hard_error_not_a_zero(tmp_path):
    """A missing records file is never interpreted as a zero-taxa profile."""
    handoff = _write_handoff(tmp_path / "handoffs", "s1.taxprofiler")
    (handoff / "profiles" / "kraken2__kdb.records.tsv").unlink()

    with pytest.raises(btt.HandoffError, match="does not exist"):
        btt.build(str(handoff.parent), id_manifest={"s1.taxprofiler": "s1"})


def test_header_only_table_is_written_with_its_frozen_header(tmp_path):
    handoff = _write_handoff(
        tmp_path / "handoffs", "s1.taxprofiler",
        tool_rows={"kraken2": []}, stages={"kraken2": "NO_HITS"},
    )
    ids = tmp_path / "ids.tsv"
    ids.write_text("s1\ts1.taxprofiler\n", encoding="utf-8")
    out = tmp_path / "canonical"

    subprocess.run(
        [sys.executable, str(BIN / "builders" / "build_taxprofiler_table.py"),
         "--handoffs-dir", str(handoff.parent),
         "--id-manifest", str(ids),
         "--output-dir", str(out)],
        check=True,
    )

    profile = _read(out / "taxonomic_profile_table.tsv")
    assert list(profile.columns) == list(btt.PROFILE_COLUMNS)
    assert len(profile) == 0
    status = _read(out / "taxonomic_profile_status.tsv")
    assert status.loc[0, "status"] == "NO_HITS"
    assert status.loc[0, "total_count"] == "0"
