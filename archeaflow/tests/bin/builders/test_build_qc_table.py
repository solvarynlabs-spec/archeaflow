"""Tests for build_qc_table.py's classify_mimag() — the actual gating logic."""

import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "bin" / "builders"))
import build_qc_table as qc  # noqa: E402

THRESHOLDS_PATH = Path(__file__).resolve().parents[3] / "assets" / "qc_thresholds.yml"


@pytest.fixture
def thresholds():
    with open(THRESHOLDS_PATH) as fh:
        return yaml.safe_load(fh)


def test_high_quality_requires_all_four_criteria(thresholds):
    # Completeness/contamination/rRNA all pass but tRNA count (5) is below
    # the min_trna: 18 threshold in assets/qc_thresholds.yml -> not high_quality.
    assert qc.classify_mimag(98.0, 0.5, True, 5, thresholds) == "medium_quality"
    # Now give it enough tRNAs -> high_quality.
    assert qc.classify_mimag(98.0, 0.5, True, 20, thresholds) == "high_quality"


def test_high_quality_denied_without_confirmed_rrna(thresholds):
    # rrna_all_present=NA (Barrnap didn't run) must NOT be treated as "pass" —
    # see build_qc_table.py's classify_mimag() docstring.
    assert qc.classify_mimag(98.0, 0.5, pd.NA, 20, thresholds) == "medium_quality"
    assert qc.classify_mimag(98.0, 0.5, False, 20, thresholds) == "medium_quality"


def test_medium_quality_band(thresholds):
    assert qc.classify_mimag(60.0, 8.0, False, 2, thresholds) == "medium_quality"


def test_low_quality_band(thresholds):
    # Below medium's min_completeness (50) but within low's max_contamination (10).
    assert qc.classify_mimag(30.0, 9.0, False, 0, thresholds) == "low_quality"


def test_fail_on_high_contamination(thresholds):
    # Contamination above even low_quality's ceiling -> fail regardless of completeness.
    assert qc.classify_mimag(99.0, 15.0, True, 20, thresholds) == "fail"


def test_unclassified_when_core_numbers_missing(thresholds):
    assert qc.classify_mimag(pd.NA, 1.0, True, 20, thresholds) == "unclassified"
    assert qc.classify_mimag(90.0, pd.NA, True, 20, thresholds) == "unclassified"


def test_kraken2_top_hit_prefers_species_level(tmp_path):
    report = tmp_path / "s.kraken2.report.txt"
    report.write_text(
        "100.00\t5000\t0\tR\t1\troot\n"
        "100.00\t5000\t0\tD\t2157\t  Archaea\n"
        "60.00\t3000\t10\tG\t2261\t    Natrialba\n"
        "55.00\t2750\t2750\tS\t32004\t      Natrialba asiatica\n"
    )
    taxon, rank, pct = qc._kraken2_top_hit(str(report), "s")
    assert taxon == "Natrialba asiatica"
    assert rank == "S"
    assert pct == 55.0


def test_kraken2_top_hit_falls_back_when_no_species_level(tmp_path):
    report = tmp_path / "s2.kraken2.report.txt"
    report.write_text(
        "100.00\t5000\t0\tR\t1\troot\n"
        "100.00\t5000\t0\tD\t2157\t  Archaea\n"
        "70.00\t3500\t3500\tG\t2261\t    Natrialba\n"  # only genus-level, no species
    )
    taxon, rank, pct = qc._kraken2_top_hit(str(report), "s2")
    assert taxon == "Natrialba"
    assert rank == "G"
    assert pct == 70.0


def test_trnascan_count_excludes_pseudogenes(tmp_path):
    trna = tmp_path / "s.trnascan.txt"
    trna.write_text(
        "Sequence\t\ttRNA\tBounds\ttRNA\tAnti\tIntron Bounds\tInf\t\n"
        "Name\t\t#\tBegin\tEnd\tType\tCodon\tBegin\tEnd\tScore\tNote\n"
        "--------\t------\t-----\t------\t----\t-----\t-----\t---\t------\t----\n"
        "contig_1\t1\t100\t175\tAla\tTGC\t0\t0\t65.3\t\n"
        "contig_1\t2\t300\t375\tPseudo\tTCG\t0\t0\t20.1\tpseudogene\n"
    )
    assert qc._trnascan_count(str(trna), "s") == 1  # the Pseudo row is excluded
