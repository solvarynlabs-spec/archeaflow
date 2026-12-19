"""Tests for ``get_run_evidence``.

Covers the evidence boundary rules: absence of the gate record is never a
fall-through to validated, unreadable is never downgraded to unverified, and
secondary provenance never stands in for authoritative provenance.
"""

from __future__ import annotations

import pytest

from ai_agent.errors import EvidenceUnavailable, ParseError
from ai_agent.evidence import (
    RunEvidence,
    get_run_evidence,
    parse_validation_record,
)
from ai_agent.provenance import ProvenanceDivergence
from ai_agent.state import AgentRevalidationStatus, PipelineGateStatus, RunVerification
from ai_agent.tsv import TsvDialect

from fixtures import PROVENANCE, make_run


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# Gate record parsing -------------------------------------------------------


def test_parses_real_gate_record():
    from pathlib import Path

    text = (
        "canonical_contract_gate: PASS\n"
        "checked_at: 2026-09-29T19:25:18Z\n"
        "validator: canonical/validate_canonical.py\n"
        "validated: 29 file(s) + provenance.yml\n"
    )
    fields = parse_validation_record(text, path=Path("validation_passed.txt"))
    assert fields["canonical_contract_gate"] == "PASS"
    assert fields["checked_at"] == "2026-09-29T19:25:18Z"
    assert fields["validator"] == "canonical/validate_canonical.py"


def test_empty_gate_record_fails_closed():
    from pathlib import Path

    with pytest.raises(ParseError):
        parse_validation_record("\n\n", path=Path("validation_passed.txt"))


def test_malformed_gate_record_fails_closed():
    from pathlib import Path

    with pytest.raises(ParseError):
        parse_validation_record("not a pair\n", path=Path("validation_passed.txt"))


# Presence of the gate record ----------------------------------------------


def test_gate_present_is_verified(verified_run):
    evidence = get_run_evidence(verified_run)
    assert evidence.validation_record_present is True
    assert evidence.pipeline_gate_status is PipelineGateStatus.VERIFIED
    assert evidence.run_verification is RunVerification.PIPELINE_VERIFIED


def test_gate_absent_is_unverified_not_fallthrough(unverified_run):
    """The central boundary rule: absence never becomes a weaker VERIFIED."""
    evidence = get_run_evidence(unverified_run)
    assert evidence.validation_record_present is False
    assert evidence.pipeline_gate_status is PipelineGateStatus.ABSENT
    assert evidence.run_verification is RunVerification.UNVERIFIED
    assert evidence.run_verification is not RunVerification.PIPELINE_VERIFIED


def test_tables_present_but_run_still_unverified(unverified_run):
    """Tables existing changes nothing about verification status."""
    evidence = get_run_evidence(unverified_run)
    assert len(evidence.tables) > 0
    assert evidence.run_verification is RunVerification.UNVERIFIED


def test_reading_evidence_never_revalidates(verified_run):
    evidence = get_run_evidence(verified_run)
    assert evidence.revalidation_status is AgentRevalidationStatus.NOT_ATTEMPTED


def test_evidence_never_reports_not_safe_or_error(verified_run, unverified_run):
    for run in (verified_run, unverified_run):
        state = get_run_evidence(run).run_verification
        assert state not in (
            RunVerification.REVALIDATION_NOT_SAFE,
            RunVerification.REVALIDATION_ERROR,
        )


# Historical gate record is preserved verbatim ---------------------------


def test_recorded_validator_path_is_preserved_not_corrected(verified_run):
    """The agent must not rewrite history to look tidier.

    The recorded value is a staged task path; the true source lives at
    $projectDir. The agent reports what the pipeline claimed and notes that
    the identity is not established.
    """
    evidence = get_run_evidence(verified_run)
    assert evidence.validation_record["validator"] == "canonical/validate_canonical.py"
    joined = " ".join(evidence.notes)
    assert "not" in joined and "established" in joined


# Provenance boundary ------------------------------------------------------


def test_root_provenance_is_authoritative(verified_run):
    evidence = get_run_evidence(verified_run)
    assert evidence.provenance.authoritative_available is True
    assert evidence.provenance_satisfied is True


def test_root_absent_yields_unsatisfied_tier3_with_note(run_dir_factory):
    """The observed real layout: canonical provenance only.

    Tier 3 is unsatisfied and the agent notes it. It must not present the
    secondary record as authoritative.
    """
    run = run_dir_factory(gate=False, root_provenance=False, canonical_provenance=True)
    evidence = get_run_evidence(run)
    assert evidence.provenance.authoritative_available is False
    assert evidence.provenance_satisfied is False
    assert any("authoritative" in note for note in evidence.notes)
    assert evidence.run_verification is RunVerification.UNVERIFIED


def test_provenance_conflict_is_surfaced(run_dir_factory):
    from fixtures import PROVENANCE_VARIANT

    run = run_dir_factory(
        gate=True, provenance_text=PROVENANCE, canonical_provenance=True
    )
    write(run / "canonical" / "provenance.yml", PROVENANCE_VARIANT)
    evidence = get_run_evidence(run)
    assert evidence.provenance.divergence is ProvenanceDivergence.CONFLICTING
    assert "pipeline_version" in evidence.provenance.fields_differing
    assert evidence.provenance_satisfied is False
    assert any("not reconciled" in note for note in evidence.notes)


# Table observation --------------------------------------------------------


def test_observes_both_tsv_dialects(verified_run):
    evidence = get_run_evidence(verified_run)
    matrix = evidence.table("cazyme_matrix.tsv")
    amp = evidence.table("amp_table.tsv")
    assert matrix.dialect is TsvDialect.COMMENTED
    assert matrix.header == ["genome_id", "AA1", "AA2", "AA3"]
    assert matrix.row_count == 2
    assert amp.dialect is TsvDialect.PLAIN
    assert amp.row_count == 2


def test_observes_header_provenance_comment(verified_run):
    evidence = get_run_evidence(verified_run)
    matrix = evidence.table("cazyme_matrix.tsv")
    assert matrix.provenance_comment is not None
    assert "tier=resolved" in matrix.provenance_comment


def test_identity_manifest_read_without_header(verified_run):
    """genome_ids.tsv is headerless; skipping a line would drop a genome."""
    evidence = get_run_evidence(verified_run)
    assert evidence.identity_manifest_present is True
    assert evidence.identity_universe == ["Guerrero_A5_2M", "sample1", "sample1"]


def test_missing_identity_manifest_is_absent_not_empty_universe(run_dir_factory):
    run = run_dir_factory(gate=True, genome_ids=None)
    evidence = get_run_evidence(run)
    assert evidence.identity_manifest_present is False
    assert evidence.identity_universe is None


def test_unreadable_table_is_reported_not_hidden(run_dir_factory):
    """A table that cannot be parsed must still appear in the inventory."""
    run = run_dir_factory(tables={"broken.tsv": "# only a comment, no header\n"})
    evidence = get_run_evidence(run)
    broken = evidence.table("broken.tsv")
    assert broken is not None
    assert broken.present is True
    assert broken.unreadable is True
    assert evidence.unreadable


def test_ragged_row_is_reported_not_padded(run_dir_factory):
    """A short row is a missing measurement, so it must stay visible as short.

    Padding it would fabricate a value; dropping it would lose a record.
    """
    run = run_dir_factory(tables={"ragged.tsv": "genome_id\tAA1\tAA2\nsample1\t1\n"})
    evidence = get_run_evidence(run)
    ragged = evidence.table("ragged.tsv")
    assert ragged.unreadable is False
    assert ragged.row_count == 1
    assert ragged.is_ragged is True
    assert ragged.ragged_rows == [1]


# Failure modes ---------------------------------------------------------


def test_missing_run_dir_raises(tmp_path):
    with pytest.raises(EvidenceUnavailable):
        get_run_evidence(tmp_path / "absent")


def test_file_instead_of_dir_raises(tmp_path):
    f = tmp_path / "notadir"
    f.write_text("x", encoding="utf-8")
    with pytest.raises(EvidenceUnavailable):
        get_run_evidence(f)


def test_no_canonical_dir_is_not_verified(run_dir_factory):
    run = run_dir_factory(canonical=False)
    evidence = get_run_evidence(run)
    assert evidence.canonical_exists is False
    assert evidence.tables == []
    assert evidence.pipeline_gate_status is PipelineGateStatus.ABSENT
    assert evidence.run_verification is RunVerification.UNVERIFIED
    assert any("no canonical/ directory" in note for note in evidence.notes)


def test_malformed_gate_record_raises_not_verified(run_dir_factory):
    """Present-but-unparseable is not VERIFIED."""
    run = run_dir_factory(gate=False)
    write(run / "canonical" / "validation_passed.txt", "garbage\n")
    with pytest.raises(ParseError):
        get_run_evidence(run)


def test_get_run_evidence_does_not_write(run_dir_factory):
    """Pure read: no file may be created by inspecting a run."""
    import hashlib

    def tree_hash(root):
        h = hashlib.sha256()
        for path in sorted(Path(p) for p in root.rglob("*")):
            h.update(str(path.relative_to(root)).encode())
            if path.is_file():
                h.update(path.read_bytes())
        return h.hexdigest()

    run = run_dir_factory(gate=True)
    before = tree_hash(run)
    get_run_evidence(run)
    assert tree_hash(run) == before


from pathlib import Path  # noqa: E402  (used by tree_hash test)