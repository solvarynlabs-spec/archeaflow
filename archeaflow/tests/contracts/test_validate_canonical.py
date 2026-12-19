"""Contract tests for the canonical validator's MAG and identity checks.

`validate_canonical.py` is now a workflow gate: CANONICAL_TABLES runs it over
the dataset it just published and a non-zero exit fails the run. That makes it
load-bearing infrastructure, and until now it had no test file of its own — the
only exercise it ever got was a human running it by hand against a real result
directory, which is exactly how the C.1 identity failure survived: the check
was correct, it was simply never run by the pipeline, and its one real failure
(`Guerrero_A5_2M` reported as outside the reference) was caused by pointing at
the wrong reference universe.

These tests exercise `check_mag_tables` / `check_funcscan_tables` directly
against synthetic tables, so the failure modes are asserted as contract rather
than inferred from a real run. The properties pinned here are:

  * MAG genome_id is checked against the run's id-manifest, not genome_table.
    A raw-reads sample is binned into MAGs without ever producing a
    genome_table row, so a genome_table reference fails correct runs.
  * An absent manifest is a FAIL, not a SKIP. A MAG row whose identity cannot
    be checked is not a MAG row that passed.
  * The 1.2 quality verdict is one of exactly two tokens, and it must agree
    with the evidence: UNASSESSED carries no values, ASSESSED carries both,
    and neither contradicts binqc_status. An unmeasured MAG must never be
    readable as a MAG that passed.
  * A wrong header is reported as a contract failure instead of raising
    KeyError, because this now runs unattended inside a run.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "tests" / "contracts")
)
import validate_canonical as vc  # noqa: E402


#: The 23 columns of the 1.2 MAG contract, in order. Written out here rather
#: than imported so that a change to the validator's own header cannot silently
#: redefine what these tests claim to assert.
HEADER = [
    "genome_id", "sample_id", "mag_id", "bin_fasta", "source_assembly",
    "pipeline", "pipeline_version", "binner", "assembler", "run_id",
    "native_bin_id", "completeness", "contamination", "binqc_status",
    "mag_qc_status", "classification", "taxonomy_status", "taxonomy_framework",
    "taxonomy_tool", "taxonomy_database", "taxonomy_database_release",
    "taxonomy_marker_set", "taxonomy_tool_version",
]

SAMPLE = "Guerrero_A5_2M"


def _row(**over):
    """One MAG row, defaults describing an unmeasured recovered bin."""
    row = {
        "genome_id": SAMPLE,
        "sample_id": SAMPLE,
        "mag_id": "MEGAHIT-MetaBAT2-Guerrero_A5_2M.1",
        "bin_fasta": f"bins/{SAMPLE}/MAG_001.fa",
        "source_assembly": f"assembly/{SAMPLE}/{SAMPLE}.contigs.fa",
        "pipeline": "nf-core/mag",
        "pipeline_version": "5.5.0",
        "binner": "metabat2",
        "assembler": "SPAdes",
        "run_id": "mag-Guerrero_A5_2M-reverent_mcclintock",
        "native_bin_id": "SPAdes-SemiBin2-sample1.0.fa",
        "completeness": "",
        "contamination": "",
        "binqc_status": "SKIPPED",
        "mag_qc_status": "UNASSESSED",
        "classification": "",
        "taxonomy_status": "SKIPPED",
        "taxonomy_framework": "",
        "taxonomy_tool": "",
        "taxonomy_database": "",
        "taxonomy_database_release": "",
        "taxonomy_marker_set": "",
        "taxonomy_tool_version": "",
    }
    row.update(over)
    return row


def _assessed_row(**over):
    return _row(
        completeness="91.5",
        contamination="0.0",
        binqc_status="",
        mag_qc_status="ASSESSED",
        **over,
    )


def _run(tmp_path, rows, manifest=(SAMPLE, "sample1", "sample2", "sample3", "sample4")):
    """Invoke the MAG check over `rows` and return (report, failures)."""
    canonical = tmp_path / "canonical"
    canonical.mkdir(parents=True, exist_ok=True)
    if manifest is not None:
        (canonical / "genome_ids.tsv").write_text(
            "".join(f"{gid}\t{gid}.fa\n" for gid in manifest)
        )
    report = vc.Report()
    vc.check_mag_tables({"mag_table": rows}, report, canonical)
    failures = {check: detail for check, status, detail in report.rows
                if status == "FAIL"}
    return report, failures


# ---------------------------------------------------------------------------
# Header / shape
# ---------------------------------------------------------------------------

def test_valid_unassessed_table_passes(tmp_path):
    report, failures = _run(tmp_path, [_row()])
    assert failures == {}, f"unexpected failures: {failures}"
    assert any("frozen 23-column header" in c and s == "PASS"
               for c, s, _ in report.rows)


def test_header_is_exactly_23_columns():
    assert len(HEADER) == 23, (
        "the 1.2 contract is 23 columns; the validator's frozen header, the "
        "schema and the builder COLUMNS tuple must all agree"
    )
    # The new column sits between the stage statuses and classification, so the
    # verdict is adjacent to the evidence columns it qualifies.
    assert HEADER.index("mag_qc_status") == HEADER.index("binqc_status") + 1


def test_header_agrees_across_builder_schema_and_validator():
    """Three sources of truth for one column list, pinned together.

    The MAG contract is written down three times: the builder's COLUMNS tuple
    (what is actually written), the schema (what is promised) and the
    validator's frozen header (what is enforced). The C.1 remediation had to
    touch all three, and nothing would have told us if one were missed until a
    real run failed. This asserts they cannot drift.
    """
    import yaml

    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "bin" / "builders"))
    import build_mag_table as bmt

    schema = yaml.safe_load(
        (root / "core" / "canonical" / "schemas" / "mag.schema.yml").read_text()
    )
    schema_cols = [c["name"] for c in schema["columns"]]

    assert list(bmt.COLUMNS) == HEADER, "builder COLUMNS drifted from the contract"
    assert schema_cols == HEADER, "mag.schema.yml drifted from the contract"
    assert str(schema["version"]) == "1.2", (
        "the additive mag_qc_status column is the 1.2 contract"
    )

    # The adapter handoff contract is deliberately untouched: 1.2 is a canonical
    # table change only, so no adapter change is required to satisfy it.
    assert "manifest_version" not in HEADER


# ---------------------------------------------------------------------------
# Quality verdict discipline
# ---------------------------------------------------------------------------

def test_assessed_row_with_evidence_passes(tmp_path):
    _, failures = _run(tmp_path, [_assessed_row()])
    assert failures == {}, f"unexpected failures: {failures}"


def test_unknown_verdict_token_fails(tmp_path):
    _, failures = _run(tmp_path, [_row(mag_qc_status="PASS")])
    assert "MAG table mag_qc_status discipline" in failures
    assert "PASS" in failures["MAG table mag_qc_status discipline"]


def test_unassessed_row_with_values_fails_fabrication(tmp_path):
    """A value on an UNASSESSED row is a measurement the run never made."""
    _, failures = _run(tmp_path, [_row(completeness="99.9")])
    assert "MAG table UNASSESSED rows carry no QC values" in failures
    # "UNASSESSED" is itself a valid token, so the token check must stay quiet:
    # what makes this row wrong is the contradiction with the evidence, and the
    # dedicated check is the only thing that should report it.
    assert "MAG table mag_qc_status discipline" not in failures


def test_assessed_row_without_values_fails_missing_evidence(tmp_path):
    _, failures = _run(tmp_path, [_row(mag_qc_status="ASSESSED")])
    assert "MAG table ASSESSED rows carry both QC values" in failures


def test_verdict_contradicting_binqc_status_fails(tmp_path):
    _, failures = _run(tmp_path, [_row(mag_qc_status="UNASSESSED",
                                       binqc_status="")])
    assert "MAG table quality verdict agrees with binqc_status" in failures


def test_mixed_table_keeps_every_bin_and_flags_only_the_bad_one(tmp_path):
    """Assessed and unassessed bins coexist; the verdict is per-MAG.

    This is the real C.1 shape: nf-core/mag recovered three bins, one with QC
    evidence and the fragments without, because the contamination stage was
    disabled. No bin may be dropped for being unmeasured, and a fragment must
    not be reported as measured.
    """
    rows = [
        _assessed_row(mag_id="MAG_001"),
        _row(mag_id="MAG_002"),
        _row(mag_id="MAG_003", completeness="10.3"),  # fabricated
    ]
    _, failures = _run(tmp_path, rows)
    detail = failures["MAG table UNASSESSED rows carry no QC values"]
    assert "MAG_003" in detail
    assert "MAG_002" not in detail, "the clean fragment must not be implicated"
    assert "MAG_001" not in detail


# ---------------------------------------------------------------------------
# Identity against the id-manifest
# ---------------------------------------------------------------------------

def test_raw_reads_sample_whose_genome_row_is_absent_still_validates(tmp_path):
    """The C.1 failure, inverted into a regression test.

    Guerrero_A5_2M produced MAGs but no genome_table row, because genome_table
    only holds samples with QUAST+CheckM2 output. Validating MAG identity
    against genome_table therefore failed a correct run. Against the
    id-manifest, which covers every sample, it must pass with genome_table
    entirely absent.
    """
    report, failures = _run(tmp_path, [_row()], manifest=[SAMPLE, "sample1"])
    assert failures == {}, f"unexpected failures: {failures}"
    detail = dict((c, d) for c, _, d in report.rows)["MAG table subset identity"]
    assert "1 genome(s) against 2" in detail


def test_absent_manifest_fails_rather_than_skipping(tmp_path):
    """A MAG identity that cannot be checked has not been verified."""
    _, failures = _run(tmp_path, [_row()], manifest=None)
    assert "MAG table subset identity" in failures
    assert "absent" in failures["MAG table subset identity"]


def test_genome_id_outside_the_manifest_fails(tmp_path):
    _, failures = _run(tmp_path, [_row(genome_id="SMUGGLED")])
    assert "MAG table subset identity" in failures
    assert "SMUGGLED" in failures["MAG table subset identity"]


def test_manifest_reference_is_not_genome_table(tmp_path):
    """A genome_table that disagrees with the manifest must not win.

    Guards the specific regression: if the check is ever pointed back at
    genome_table, a MAG from a raw-reads sample fails again even though the
    manifest vouches for it.
    """
    canonical = tmp_path / "canonical"
    canonical.mkdir(parents=True)
    (canonical / "genome_ids.tsv").write_text(f"{SAMPLE}\t{SAMPLE}.fa\n")
    # A genome_table present but missing the MAG's sample, as in a
    # raw-reads-only run.
    genome = [{"genome_id": "sample1"}]
    report = vc.Report()
    vc.check_mag_tables({"mag_table": [_row()], "genome_table": genome},
                        report, canonical)
    failures = {c for c, s, _ in report.rows if s == "FAIL"}
    assert "MAG table subset identity" not in failures


# ---------------------------------------------------------------------------
# Malformed input must report, not crash
# ---------------------------------------------------------------------------

def test_wrong_header_reports_instead_of_raising(tmp_path):
    """A malformed table is a contract failure, not a traceback.

    This check now runs unattended at the end of every run, so a KeyError
    would replace an actionable contract message with a stack trace.
    """
    bad = {k: v for k, v in _row().items() if k != "mag_qc_status"}
    report = vc.Report()
    canonical = tmp_path / "canonical"
    canonical.mkdir()
    (canonical / "genome_ids.tsv").write_text(f"{SAMPLE}\t{SAMPLE}.fa\n")
    vc.check_mag_tables({"mag_table": [bad]}, report, canonical)
    checks = {c: s for c, s, _ in report.rows}
    assert checks["MAG table frozen 23-column header"] == "FAIL"
    assert checks["MAG table columns usable"] == "FAIL"
    assert "mag_qc_status" in dict((c, d) for c, _, d in report.rows)[
        "MAG table columns usable"
    ]
    # It must stop, not continue into checks that would raise.
    assert "MAG table subset identity" not in checks


def test_absent_mag_table_skips_rather_than_fails(tmp_path):
    report = vc.Report()
    vc.check_mag_tables({"mag_table": None}, report, tmp_path)
    assert all(s == "SKIP" for _, s, _ in report.rows)


# ---------------------------------------------------------------------------
# The YAML reader, and a crash it used to cause
# ---------------------------------------------------------------------------

def test_empty_scalar_parses_as_empty_string_not_a_dict():
    """Regression: `key: ""` must not parse as `{}`.

    The flat parser cannot tell "a key with no content" from "a key introducing
    a nested block", and it resolved that ambiguity by always producing a dict.
    So `run_id_short: ""` became `{}`, and check_provenance's
    `{run_id_short}` set comparison raised "unhashable type: dict".

    That was invisible while this script was only ever run by hand against a
    real result directory. Wiring it in as a workflow gate turned it into a
    crash on any run whose provenance record had an empty field — the gate
    failing for the wrong reason, or worse, appearing to fail a correct run.
    """
    document = vc.parse_simple_yaml(
        'run:\n'
        '  run_id: abc\n'
        '  run_id_short: ""\n'
    )
    assert document["run"]["run_id_short"] == ""
    assert isinstance(document["run"]["run_id_short"], str)
    # And the value must be usable in the set comparison that used to raise.
    assert {document["run"]["run_id_short"]} == {""}


def test_nested_blocks_still_parse_after_the_empty_scalar_change():
    """The fix must not break the shape the real provenance.yml actually uses."""
    document = vc.parse_simple_yaml(
        "run:\n"
        "  run_id: 521e340d-0000\n"
        "  run_id_short: 521e340d\n"
        "  pipeline_version: 0.1.0-dev\n"
        "databases:\n"
        "  dbcan:\n"
        "    path: /data/dbcan\n"
        "    status: FINGERPRINTED\n"
    )
    assert document["run"]["run_id_short"] == "521e340d"
    assert document["run"]["pipeline_version"] == "0.1.0-dev"
    assert isinstance(document["databases"], dict)
    assert document["databases"]["dbcan"]["status"] == "FINGERPRINTED"


def _provenance(tmp_path, body, name="provenance.yml"):
    canonical = tmp_path / "canonical"
    canonical.mkdir(parents=True, exist_ok=True)
    (canonical / name).write_text(body)
    return canonical


def test_provenance_without_run_id_short_skips_the_cross_check(tmp_path):
    """No declared run id means nothing to compare — reported, not crashed.

    This is what lets the CANONICAL_TABLES module test stage a static
    provenance fixture: nf-test runs inside a real workflow, so the tables
    carry that session's id and no fixed fixture can name it. SKIP is the honest
    outcome for missing information, matching how this validator already treats
    other uncheckable cross-references.
    """
    canonical = _provenance(tmp_path, 'run:\n  run_id: r1\n  run_id_short: ""\n')
    report = vc.Report()
    vc.check_provenance({"gene_table": [{"run_id": "abcdef12"}]}, report, canonical)
    outcomes = {c: s for c, s, _ in report.rows}
    assert outcomes["tables match the provenance run"] == "SKIP"
    # The record must still be required to name a run at all.
    assert outcomes["provenance names a run"] == "PASS"


def test_provenance_run_id_mismatch_fails(tmp_path):
    """A declared run id that disagrees with the tables is a real violation."""
    canonical = _provenance(
        tmp_path, 'run:\n  run_id: r1\n  run_id_short: deadbeef\n'
    )
    report = vc.Report()
    vc.check_provenance({"gene_table": [{"run_id": "abcdef12"}]}, report, canonical)
    outcomes = {c: s for c, s, _ in report.rows}
    assert outcomes["tables match the provenance run"] == "FAIL"


def test_provenance_absent_fails_rather_than_skipping(tmp_path):
    """A dataset that cannot say what produced it is not a passing dataset."""
    canonical = tmp_path / "canonical"
    canonical.mkdir()
    report = vc.Report()
    vc.check_provenance({}, report, canonical)
    outcomes = {c: s for c, s, _ in report.rows}
    assert outcomes["provenance record present"] == "FAIL"


def test_as_text_never_raises_on_an_unexpected_shape():
    """A malformed record must become a reported violation, not a traceback."""
    for value in (None, {}, [], (), {"a": 1}, 0, 7, True):
        assert isinstance(vc._as_text(value), str)
    assert vc._as_text("abc") == "abc"
    assert vc._as_text(None) == ""
    assert vc._as_text({}) == ""


# ---------------------------------------------------------------------------
# TAXPROFILER (Stage 2I): the zero-taxa rules must agree between the builder
# and the canonical validator. A header-only profile is a validated zero only
# beside a non-SUCCESS status row; a missing status, an empty status table or
# a SUCCESS/NO_HITS contradiction is a FAIL.
# ---------------------------------------------------------------------------

TP_PROFILE_HEADER = [
    "genome_id", "sample_id", "tool", "db_name", "taxon_id", "count",
    "count_semantics", "pipeline", "pipeline_version", "run_id",
    "source_file", "profile_status",
]
TP_STATUS_HEADER = [
    "genome_id", "sample_id", "tool", "db_name", "status", "taxa_count",
    "total_count", "count_semantics", "pipeline", "pipeline_version",
    "run_id",
]


def _tp_profile_row(**over):
    row = {
        "genome_id": SAMPLE, "sample_id": SAMPLE, "tool": "kraken2",
        "db_name": "kdb", "taxon_id": "562", "count": "10",
        "count_semantics": "classified_reads",
        "pipeline": "nf-core/taxprofiler", "pipeline_version": "2.0.1",
        "run_id": "tp-run-1", "source_file": "evidence/taxpasta/kraken2.tsv",
        "profile_status": "SUCCESS",
    }
    row.update(over)
    return row


def _tp_status_row(**over):
    row = {
        "genome_id": SAMPLE, "sample_id": SAMPLE, "tool": "kraken2",
        "db_name": "kdb", "status": "SUCCESS", "taxa_count": "1",
        "total_count": "10", "count_semantics": "classified_reads",
        "pipeline": "nf-core/taxprofiler", "pipeline_version": "2.0.1",
        "run_id": "tp-run-1",
    }
    row.update(over)
    return row


def _tp_canonical_dir(tmp_path, profile_rows, status_rows):
    canonical = tmp_path / "canonical"
    canonical.mkdir()
    (canonical / "genome_ids.tsv").write_text(
        f"{SAMPLE}\t{SAMPLE}.fastq.gz\n", encoding="utf-8"
    )
    for name, header, rows in (
        ("taxonomic_profile_table.tsv", TP_PROFILE_HEADER, profile_rows),
        ("taxonomic_profile_status.tsv", TP_STATUS_HEADER, status_rows),
    ):
        lines = ["\t".join(header)]
        lines += ["\t".join(str(row[column]) for column in header) for row in rows]
        (canonical / name).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return canonical


def _tp_checks(outcomes):
    return {check: status for check, status, _ in outcomes}


def test_taxprofiler_header_only_profile_with_nohits_status_passes(tmp_path):
    status = [_tp_status_row(status="NO_HITS", taxa_count="0", total_count="0")]
    canonical = _tp_canonical_dir(tmp_path, [], status)
    report = vc.Report()
    vc.check_taxprofiler_tables(
        {"taxonomic_profile_table": [], "taxonomic_profile_status": status},
        report, canonical,
    )
    checks = _tp_checks(report.rows)
    assert checks["TAXPROFILER header-only profile is a validated zero"] == "PASS"
    assert all(status != "FAIL" for _, status, _ in report.rows), report.rows


def test_taxprofiler_header_only_profile_with_success_status_fails(tmp_path):
    """A SUCCESS outcome needs the profile rows that justify it."""
    status = [_tp_status_row(status="SUCCESS", taxa_count="0", total_count="0")]
    canonical = _tp_canonical_dir(tmp_path, [], status)
    report = vc.Report()
    vc.check_taxprofiler_tables(
        {"taxonomic_profile_table": [], "taxonomic_profile_status": status},
        report, canonical,
    )
    checks = _tp_checks(report.rows)
    assert checks["TAXPROFILER header-only profile is a validated zero"] == "FAIL"
    assert checks["TAXPROFILER status agrees with counts"] == "FAIL"


def test_taxprofiler_profile_without_status_table_fails(tmp_path):
    """A validated zero is only readable beside its recorded outcome."""
    profile = [_tp_profile_row()]
    canonical = _tp_canonical_dir(tmp_path, profile, [])
    report = vc.Report()
    vc.check_taxprofiler_tables(
        {"taxonomic_profile_table": profile, "taxonomic_profile_status": None},
        report, canonical,
    )
    outcomes = {c: s for c, s, _ in report.rows}
    assert outcomes["TAXPROFILER tables"] == "FAIL"


def test_taxprofiler_empty_status_table_fails(tmp_path):
    """Every registered profile has a status row, including NO_HITS."""
    profile = [_tp_profile_row()]
    canonical = _tp_canonical_dir(tmp_path, profile, [])
    report = vc.Report()
    vc.check_taxprofiler_tables(
        {"taxonomic_profile_table": profile, "taxonomic_profile_status": []},
        report, canonical,
    )
    outcomes = {c: s for c, s, _ in report.rows}
    assert outcomes["TAXPROFILER status table"] == "FAIL"


def test_taxprofiler_nohits_status_with_positive_counts_fails(tmp_path):
    """NO_HITS with a non-zero total is a fabricated outcome."""
    profile = [_tp_profile_row(status="NO_HITS")]
    status = [_tp_status_row(status="NO_HITS", total_count="10")]
    canonical = _tp_canonical_dir(tmp_path, profile, status)
    report = vc.Report()
    vc.check_taxprofiler_tables(
        {"taxonomic_profile_table": profile, "taxonomic_profile_status": status},
        report, canonical,
    )
    checks = _tp_checks(report.rows)
    assert checks["TAXPROFILER status agrees with counts"] == "FAIL"
