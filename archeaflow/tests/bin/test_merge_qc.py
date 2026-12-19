"""
Tests for bin/merge_qc.py — specifically the kraken2 top-hit fix found by
directly comparing merge_qc.py against bin/builders/build_qc_table.py on
the same fixtures (docs/AUDIT_REPORT.md's merge_qc comparison).

Not a full test suite for merge_qc.py (out of scope for this pass — see
docs/DATA_CONTRACTS.md "QC" -> "Relationship to merge_qc.py"); just a
regression test for the one real, verified divergence this pass found
and fixed, so it doesn't silently come back.
"""

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bin"))
import merge_qc  # noqa: E402


def test_kraken2_top_hit_prefers_species_over_higher_percent_genus(tmp_path):
    # Regression test: an earlier version pooled S (species) and G (genus)
    # rows together and took the raw highest percentage, which picks a
    # less-specific genus-level hit whenever it happens to have a higher
    # percentage than the species-level one — exactly this shape, found
    # via a real fixture, not a hypothetical.
    report = tmp_path / "sample2.kraken2.report.txt"
    report.write_text(
        "100.00\t3000\t0\tR\t1\troot\n"
        "100.00\t3000\t0\tD\t2157\t  Archaea\n"
        "80.00\t2400\t20\tP\t28890\t    Euryarchaeota\n"
        "60.00\t1800\t15\tG\t2261\t      Natrialba\n"
        "55.00\t1650\t1650\tS\t32004\t        Natrialba asiatica\n"
        "15.00\t450\t450\tU\t0\tunclassified\n"
    )
    result = merge_qc.parse_kraken2(str(tmp_path))
    assert result["sample2"]["kraken2_top_taxon"] == "Natrialba asiatica"
    assert result["sample2"]["kraken2_top_pct"] == 55.0


def test_kraken2_top_hit_falls_back_to_genus_when_no_species_level(tmp_path):
    report = tmp_path / "sample3.kraken2.report.txt"
    report.write_text(
        "100.00\t3000\t0\tR\t1\troot\n"
        "100.00\t3000\t0\tD\t2157\t  Archaea\n"
        "70.00\t2100\t2100\tG\t2261\t    Natrialba\n"
    )
    result = merge_qc.parse_kraken2(str(tmp_path))
    assert result["sample3"]["kraken2_top_taxon"] == "Natrialba"
    assert result["sample3"]["kraken2_top_pct"] == 70.0


def test_merge_qc_and_build_qc_table_agree_on_kraken2_top_hit():
    # Cross-check against the canonical builder on the actual committed
    # fixture tree both this pass's comparison and build_qc_table's own
    # tests use — not just isolated unit tests of each in turn.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bin" / "builders"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bin" / "parsers"))
    import build_qc_table

    fixtures = Path(__file__).resolve().parents[2] / "tests" / "bin" / "builders" / "test_data"
    merge_result = merge_qc.parse_kraken2(str(fixtures / "kraken2"))

    taxon, rank, pct = build_qc_table._kraken2_top_hit(
        str(fixtures / "kraken2" / "sample2.kraken2.report.txt"), "sample2"
    )
    assert merge_result["sample2"]["kraken2_top_taxon"] == taxon
    assert merge_result["sample2"]["kraken2_top_pct"] == pct


# ---------------------------------------------------------------------------
# MIMAG evidence handling — second verified divergence between merge_qc.py
# and bin/builders/build_qc_table.py, found the same way as the kraken2 one
# above (running both against identical inputs and diffing the verdicts).
# See docs/FINAL_DEBUG_AUDIT.md §3 (DEF-04).
# ---------------------------------------------------------------------------
import yaml  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bin" / "builders"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bin" / "parsers"))
import build_qc_table  # noqa: E402

_THRESHOLDS_PATH = (
    Path(__file__).resolve().parents[2] / "assets" / "qc_thresholds.yml"
)


def _thresholds():
    return yaml.safe_load(_THRESHOLDS_PATH.read_text())


def test_missing_trna_evidence_does_not_confer_high_quality():
    # The defect: `trna_count is None or trna_count >= min_trna` let a
    # genome with NO tRNAscan-SE result satisfy MIMAG's >=18-tRNA
    # high-quality criterion purely because the evidence was absent.
    # Absent evidence must block high_quality, never grant it.
    row = {
        "completeness": 98.5,
        "contamination": 0.8,
        "rrna_all_present": True,
        "trna_count": None,
    }
    assert merge_qc.classify_mimag(row, _thresholds()) == "medium_quality"


def test_missing_trna_evidence_as_nan_is_treated_as_absent():
    # A merged pandas row carries NaN, not None, for a tool that produced
    # nothing. NaN comparisons are all False and `NaN is None` is False,
    # so absence has to be normalised explicitly.
    row = {
        "completeness": 98.5,
        "contamination": 0.8,
        "rrna_all_present": True,
        "trna_count": float("nan"),
    }
    assert merge_qc.classify_mimag(row, _thresholds()) == "medium_quality"


def test_confirmed_trna_and_rrna_still_reach_high_quality():
    # Guard against over-correcting: real, present evidence must still
    # produce high_quality.
    row = {
        "completeness": 98.5,
        "contamination": 0.8,
        "rrna_all_present": True,
        "trna_count": 25,
    }
    assert merge_qc.classify_mimag(row, _thresholds()) == "high_quality"


@pytest.mark.parametrize(
    "completeness,contamination,rrna,trna",
    [
        (98.5, 0.8, True, 25),      # high quality
        (98.5, 0.8, True, None),    # HQ metrics, tRNA evidence absent
        (98.5, 0.8, None, 25),      # HQ metrics, rRNA evidence absent
        (76.2, 3.1, True, 20),      # medium
        (12.0, 2.0, False, 1),      # low
        (95.0, 30.0, True, 25),     # fail on contamination
        (None, 0.8, True, 25),      # no CheckM2 numbers at all
    ],
)
def test_merge_qc_and_build_qc_table_agree_on_mimag(
    completeness, contamination, rrna, trna
):
    # The two implementations are allowed to coexist (see this file's
    # module docstring) but they must never disagree on a genome's MIMAG
    # band — merge_qc.py is the one wired into the Nextflow DAG, so a
    # divergence means the pipeline reports a different verdict than the
    # canonical builder layer does.
    th = _thresholds()
    from_merge = merge_qc.classify_mimag(
        {
            "completeness": completeness,
            "contamination": contamination,
            "rrna_all_present": rrna,
            "trna_count": trna,
        },
        th,
    )
    from_builder = build_qc_table.classify_mimag(
        pd.NA if completeness is None else completeness,
        pd.NA if contamination is None else contamination,
        rrna,
        pd.NA if trna is None else trna,
        th,
    )
    assert from_merge == from_builder
