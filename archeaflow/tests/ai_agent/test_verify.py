"""Tests for ``verify_existing_run``.

Every fixture is synthetic and built in ``tmp_path``. The MAG-only run is
never read, copied, or executed against, per the standing instruction to leave
it untouched.

The validator is the real ``tests/contracts/validate_canonical.py`` wherever a
result must come from actual execution, because a mocked validator would not
exercise the thing this module exists to get right: the staging layout and the
summary-line contract.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from ai_agent.errors import (
    AttestationAbsent,
    ValidationOutputUnparseable,
    ValidatorInvocationError,
    ValidatorMissing,
)
from ai_agent.state import AgentRevalidationStatus
from ai_agent.verify import (
    NO_CHECKS_RAN,
    SUMMARY_PATTERN,
    VALIDATOR_RELATIVE_PATH,
    ValidatorCounts,
    ValidatorIdentity,
    classify,
    not_safe_result,
    parse_summary,
    stage_workspace,
    validator_identity,
    validator_path,
    verify_existing_run,
)

from fixtures import PROVENANCE

REPO_ROOT = Path(__file__).resolve().parents[2]

IDENTITY = ValidatorIdentity(
    path="tests/contracts/validate_canonical.py",
    git_revision="5c0a8cb",
    content_sha256="deadbeef",
)


def attest(run_dir: Path) -> "object":
    from ai_agent.attestation import Attestation

    return Attestation(
        attestation_id="att-001",
        issuer="test-harness",
        issued_at="2026-09-30T12:00:00Z",
        subject_run_dir=str(run_dir.resolve()),
        completion_asserted=True,
        method="synthetic fixture: directory is not being written",
    )


def classify_exit(code, stdout, stderr="", run_dir=Path("/tmp/results")):
    return classify(
        exit_status=code,
        stdout=stdout,
        stderr=stderr,
        identity=IDENTITY,
        run_dir=run_dir,
        fixed_arguments=["/tmp/staged"],
        invocation_time="2026-09-30T12:00:00+00:00",
    )


# The frozen summary-line contract -----------------------------------------


def test_parses_the_single_summary_line():
    counts = parse_summary("10 passed, 0 failed, 2 skipped\n")
    assert counts == ValidatorCounts(passed=10, failed=0, skipped=2)


def test_pattern_is_the_frozen_one():
    assert SUMMARY_PATTERN.pattern == r"^(\d+) passed, (\d+) failed, (\d+) skipped$"


def test_summary_line_parses_regardless_of_surrounding_table_width():
    """Width varies per run; the counts line does not."""
    stdout = (
        "CHECK                                        STATUS  DETAIL\n"
        "--------------------------------------------------\n"
        "a very long check name indeed                    PASS    ok\n"
        "3 passed, 0 failed, 1 skipped\n"
    )
    assert parse_summary(stdout).passed == 3


def test_zero_matches_fails_closed():
    with pytest.raises(ValidationOutputUnparseable):
        parse_summary("nothing resembling a summary here\n")


def test_multiple_matches_fail_closed():
    with pytest.raises(ValidationOutputUnparseable):
        parse_summary("1 passed, 0 failed, 0 skipped\n1 passed, 0 failed, 0 skipped\n")


def test_empty_output_fails_closed():
    with pytest.raises(ValidationOutputUnparseable):
        parse_summary("")


def test_per_check_text_is_not_parsed():
    """Frozen decision: only the counts line is read, never the table."""
    stdout = (
        "CHECK     STATUS  DETAIL\n"
        "mag table columns usable   FAIL    22 columns\n"
        "5 passed, 1 failed, 0 skipped\n"
    )
    counts = parse_summary(stdout)
    assert counts.failed == 1


# Exit-code mapping --------------------------------------------------------


def test_exit_zero_is_passed():
    result = classify_exit(0, "5 passed, 0 failed, 0 skipped\n")
    assert result.status is AgentRevalidationStatus.PASSED


def test_exit_zero_is_not_called_all_validated():
    """Exit 0 means zero FAILs. SKIPs may be present."""
    result = classify_exit(0, "5 passed, 0 failed, 3 skipped\n")
    assert result.status is AgentRevalidationStatus.PASSED
    assert result.partially_assessed is True


def test_exit_one_is_failed():
    result = classify_exit(1, "5 passed, 1 failed, 0 skipped\n")
    assert result.status is AgentRevalidationStatus.FAILED


def test_exit_two_is_error_not_failed():
    """No canonical/ means nothing was evaluated."""
    result = classify_exit(2, "", stderr="No canonical/ directory")
    assert result.status is AgentRevalidationStatus.ERROR
    assert result.status is not AgentRevalidationStatus.FAILED


def test_unparseable_output_is_error_not_failed():
    result = classify_exit(0, "garbage with no counts\n")
    assert result.status is AgentRevalidationStatus.ERROR
    assert result.counts is None


def test_no_checks_ran_is_failed_not_error():
    """The validator ran and declined. That is a result, not a malfunction."""
    stdout = (
        "CHECK  STATUS  DETAIL\n"
        "0 passed, 0 failed, 0 skipped\n"
        f"{NO_CHECKS_RAN} — treating as failure. Is this the right directory?\n"
    )
    result = classify_exit(0, stdout)
    assert result.status is AgentRevalidationStatus.FAILED


def test_unexpected_exit_code_is_error():
    result = classify_exit(42, "1 passed, 0 failed, 0 skipped\n")
    assert result.status is AgentRevalidationStatus.ERROR


# Partial assessment ------------------------------------------------------


def test_no_skips_means_not_partially_assessed():
    assert classify_exit(0, "9 passed, 0 failed, 0 skipped\n").partially_assessed is False


def test_skips_mean_partially_assessed():
    assert classify_exit(0, "9 passed, 0 failed, 1 skipped\n").partially_assessed is True


# Result semantics --------------------------------------------------------


def test_revalidation_is_never_historical_evidence():
    result = classify_exit(0, "9 passed, 0 failed, 0 skipped\n")
    assert result.is_historical_pipeline_evidence is False


def test_only_established_results_support_claims():
    assert classify_exit(0, "9 passed, 0 failed, 0 skipped\n").established_result is True
    assert classify_exit(1, "9 passed, 1 failed, 0 skipped\n").established_result is True
    assert classify_exit(2, "").established_result is False


def test_not_safe_result_is_not_established():
    result = not_safe_result("no attestation", Path("/tmp/results"))
    assert result.status is AgentRevalidationStatus.NOT_SAFE
    assert result.established_result is False
    assert result.exit_status is None
    assert "no attestation" in result.detail


def test_result_serialises_all_required_fields():
    data = classify_exit(0, "9 passed, 0 failed, 0 skipped\n").to_dict()
    for field in (
        "status",
        "validator",
        "inspected_run_dir",
        "fixed_arguments",
        "invocation_time",
        "exit_status",
        "counts",
        "partially_assessed",
        "workspace_mode",
    ):
        assert field in data
    assert data["validator"]["git_revision"] == "5c0a8cb"
    assert data["counts"] == {"passed": 9, "failed": 0, "skipped": 0}


def test_raw_streams_are_retained():
    stdout = "9 passed, 0 failed, 0 skipped\nsome extra prose\n"
    result = classify_exit(0, stdout, stderr="warning: something\n")
    assert "some extra prose" in result.stdout
    assert result.stderr == "warning: something\n"


# Validator identity ------------------------------------------------------


def test_validator_is_found_at_the_staged_source_path():
    path = validator_path(REPO_ROOT)
    assert path.name == "validate_canonical.py"
    assert str(path).endswith(VALIDATOR_RELATIVE_PATH)


def test_missing_validator_raises_rather_than_substituting():
    with pytest.raises(ValidatorMissing):
        validator_path(Path("/nonexistent-repo"))


def test_identity_is_computed_externally():
    """The validator cannot self-report, so identity is hash plus revision."""
    identity = validator_identity(
        validator_path(REPO_ROOT), REPO_ROOT
    )
    expected = hashlib.sha256(
        (REPO_ROOT / VALIDATOR_RELATIVE_PATH).read_bytes()
    ).hexdigest()
    assert identity.content_sha256 == expected
    assert identity.git_revision is not None


# Staging -----------------------------------------------------------------


def test_staging_places_provenance_where_the_validator_looks(tmp_path):
    """check_provenance reads canonical/provenance.yml; production writes it
    at the run root. Staging reproduces the gate's layout."""
    from fixtures import make_run

    run = make_run(tmp_path / "src", root_provenance=True, canonical_provenance=False)
    workspace = tmp_path / "staged"
    workspace.mkdir()

    staged = stage_workspace(run, workspace)
    assert (staged / "canonical" / "provenance.yml").is_file()
    assert (staged / "canonical" / "genome_ids.tsv").is_file()


def test_staging_copies_every_canonical_file(tmp_path):
    from fixtures import make_run

    run = make_run(tmp_path / "src")
    workspace = tmp_path / "staged"
    workspace.mkdir()
    staged = stage_workspace(run, workspace)
    for entry in (run / "canonical").iterdir():
        assert (staged / "canonical" / entry.name).is_file()


def test_staging_does_not_write_into_the_run(tmp_path):
    from fixtures import make_run

    def tree_hash(root):
        h = hashlib.sha256()
        for path in sorted(p for p in root.rglob("*")):
            h.update(str(path.relative_to(root)).encode())
            if path.is_file():
                h.update(path.read_bytes())
        return h.hexdigest()

    run = make_run(tmp_path / "src")
    before = tree_hash(run)
    stage_workspace(run, tmp_path / "staged")
    assert tree_hash(run) == before


def test_staging_requires_canonical(tmp_path):
    from fixtures import make_run

    run = make_run(tmp_path / "src", canonical=False)
    with pytest.raises(ValidatorInvocationError):
        stage_workspace(run, tmp_path / "staged")


# End to end against the real validator -----------------------------------


def test_absent_attestation_yields_not_safe(verified_run):
    result = verify_existing_run(
        verified_run, attestation=None, repository_root=REPO_ROOT
    )
    assert result.status is AgentRevalidationStatus.NOT_SAFE
    assert result.established_result is False


def test_absent_attestation_runs_no_validator(verified_run, monkeypatch):
    """No attestation means the validator must not be executed at all."""
    called = {"n": 0}
    import ai_agent.verify as verify_module

    original = verify_module.stage_workspace

    def spy(*args, **kwargs):
        called["n"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(verify_module, "stage_workspace", spy)
    verify_existing_run(verified_run, attestation=None, repository_root=REPO_ROOT)
    assert called["n"] == 0


def test_real_run_without_canonical_provenance_fails_validation(verified_run):
    """A directory the validator cannot provenance-check must not pass."""
    os.remove(verified_run / "canonical" / "provenance.yml")
    os.remove(verified_run / "provenance.yml")
    result = verify_existing_run(
        verified_run, attestation=attest(verified_run), repository_root=REPO_ROOT
    )
    assert result.status is AgentRevalidationStatus.FAILED
    assert "provenance record present" in result.stdout


def test_revalidation_creates_no_validation_passed_file(run_dir_factory):
    """A successful revalidation must never forge historical evidence."""
    run = run_dir_factory(gate=False, root_provenance=True, canonical_provenance=True)
    gate = run / "canonical" / "validation_passed.txt"
    assert not gate.exists()

    verify_existing_run(
        run, attestation=attest(run), repository_root=REPO_ROOT
    )
    assert not gate.exists()


def test_revalidation_does_not_modify_the_run(run_dir_factory):
    def tree_hash(root):
        h = hashlib.sha256()
        for path in sorted(p for p in root.rglob("*")):
            h.update(str(path.relative_to(root)).encode())
            if path.is_file():
                h.update(path.read_bytes())
        return h.hexdigest()

    run = run_dir_factory(gate=True)
    before = tree_hash(run)
    verify_existing_run(run, attestation=attest(run), repository_root=REPO_ROOT)
    assert tree_hash(run) == before


def test_real_execution_records_full_provenance(run_dir_factory):
    """Identity, arguments, scope and time are all captured."""
    run = run_dir_factory(gate=False)
    result = verify_existing_run(
        run,
        attestation=attest(run),
        scope="tests/ai_agent",
        repository_root=REPO_ROOT,
    )
    data = result.to_dict()
    assert data["validator"]["content_sha256"]
    assert data["validator"]["git_revision"]
    assert data["invocation_time"].startswith("20")
    assert data["scope"] == "tests/ai_agent"
    assert data["workspace_mode"] == "temporary_staged"
    assert data["is_historical_pipeline_evidence"] is False


def test_real_sparse_run_passes_but_is_partially_assessed(run_dir_factory):
    """The central reason exit 0 is not "validated".

    Observed against the real validator on a minimal synthetic run: 8 checks
    pass, 0 fail, and 21 skip because most canonical tables are absent. The
    result is PASSED, yet almost nothing was actually assessed, so
    ``partially_assessed`` must be True and no downstream claim may describe
    this as full validation.
    """
    run = run_dir_factory(gate=False)
    result = verify_existing_run(
        run, attestation=attest(run), repository_root=REPO_ROOT
    )
    assert result.status is AgentRevalidationStatus.PASSED
    assert result.counts.failed == 0
    assert result.counts.skipped > 0
    assert result.partially_assessed is True


def test_real_execution_stages_in_temp_not_in_place(run_dir_factory):
    run = run_dir_factory(gate=False)
    result = verify_existing_run(
        run, attestation=attest(run), repository_root=REPO_ROOT
    )
    staged = result.fixed_arguments[0]
    assert staged != str(run)
    assert "archeaflow_verify_" in staged
    assert not Path(staged).exists()