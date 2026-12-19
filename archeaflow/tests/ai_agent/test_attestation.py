"""Tests for the completion attestation gate.

Every test here is really asserting the same negative: that ArcheaFlow has no
machine-readable completion evidence, so the agent must refuse to infer
stability and must depend on an external statement instead.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ai_agent.attestation import REQUIRED_FIELDS, Attestation, require_attestation
from ai_agent.errors import (
    AttestationAbsent,
    AttestationMalformed,
    AttestationMismatch,
)

RUN_DIR = Path("/tmp/results")


def make(**overrides) -> Attestation:
    fields = {
        "attestation_id": "att-001",
        "issuer": "batch-scheduler",
        "issued_at": "2026-09-30T12:00:00Z",
        "subject_run_dir": str(RUN_DIR),
        "completion_asserted": True,
        "method": "nextflow session 4821 exited 0 and the scheduler closed the dir",
    }
    fields.update(overrides)
    return Attestation(**fields)


# The gate ------------------------------------------------------------------


def test_valid_attestation_is_returned():
    attestation = make()
    assert require_attestation(attestation, RUN_DIR) is attestation


def test_absent_attestation_raises_not_safe():
    """Revalidation without attestation is NOT_SAFE, not an execution failure."""
    with pytest.raises(AttestationAbsent):
        require_attestation(None, RUN_DIR)


def test_absent_is_not_a_validation_error():
    """Declining to validate is not failing to validate."""
    from ai_agent.errors import ValidationError

    assert not issubclass(AttestationAbsent, ValidationError)


def test_absent_message_names_the_missing_evidence():
    with pytest.raises(AttestationAbsent) as exc:
        require_attestation(None, RUN_DIR)
    message = str(exc.value)
    assert "machine-readable completion evidence" in message
    assert "cannot be established by inference" in message


# Malformed ----------------------------------------------------------------


@pytest.mark.parametrize("field", [f for f in REQUIRED_FIELDS if f != "completion_asserted"])
def test_empty_required_field_rejected(field):
    with pytest.raises(AttestationMalformed):
        require_attestation(make(**{field: "  "}), RUN_DIR)


def test_completion_not_asserted_rejected():
    with pytest.raises(AttestationMalformed):
        require_attestation(make(completion_asserted=False), RUN_DIR)


def test_withheld_completion_is_explicit():
    """An attestation that declines to assert completion authorises nothing."""
    with pytest.raises(AttestationMalformed) as exc:
        require_attestation(make(completion_asserted=False), RUN_DIR)
    assert "withholds completion" in str(exc.value)


def test_none_field_rejected():
    attestation = make()
    object.__setattr__(attestation, "issuer", None)
    with pytest.raises(AttestationMalformed):
        require_attestation(attestation, RUN_DIR)


# Mismatch -----------------------------------------------------------------


def test_attestation_for_another_run_rejected(tmp_path):
    other = make(subject_run_dir=str(tmp_path / "elsewhere"))
    with pytest.raises(AttestationMismatch):
        require_attestation(other, RUN_DIR)


def test_symlinked_path_still_matches(tmp_path):
    """The same directory via two paths is the same run."""
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    attestation = make(subject_run_dir=str(real))
    assert require_attestation(attestation, link) is attestation


def test_mismatch_is_not_absent():
    """A mismatch is a wrong attestation, not a missing one."""
    assert not issubclass(AttestationMismatch, AttestationAbsent)


# Serialisation ------------------------------------------------------------


def test_to_dict_is_auditable():
    data = make(evidence_ref="scheduler/job/4821").to_dict()
    assert data["attestation_id"] == "att-001"
    assert data["issuer"] == "batch-scheduler"
    assert data["completion_asserted"] is True
    assert data["evidence_ref"] == "scheduler/job/4821"


def test_summary_names_the_directory_and_method():
    text = make().summary()
    assert "att-001" in text
    assert str(RUN_DIR) in text
    assert "scheduler" in text


def test_evidence_ref_is_optional():
    assert make().to_dict()["evidence_ref"] is None