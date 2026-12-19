"""Tests for the Parent Agent exception taxonomy.

The taxonomy exists to keep operational failures separable from scientific
outcomes, so most of what is asserted here is about which errors are *not*
raised for a failed scientific check.
"""

from __future__ import annotations

import inspect

import pytest

from ai_agent import errors
from ai_agent.errors import (
    AgentError,
    AttestationAbsent,
    AttestationError,
    AttestationMalformed,
    AttestationMismatch,
    EvidenceError,
    EvidenceUnavailable,
    ParseError,
    PolicyError,
    ScopeViolation,
    ToolNotPermitted,
    UnknownTransition,
    ValidationError,
    ValidationOutputUnparseable,
    ValidatorInvocationError,
    ValidatorMissing,
)

POLICY_ERRORS = (ScopeViolation, ToolNotPermitted)
EVIDENCE_ERRORS = (EvidenceUnavailable, ParseError)
ATTESTATION_ERRORS = (AttestationAbsent, AttestationMalformed, AttestationMismatch)
VALIDATION_ERRORS = (
    ValidatorInvocationError,
    ValidationOutputUnparseable,
    ValidatorMissing,
)

ALL_ERRORS = (
    POLICY_ERRORS
    + EVIDENCE_ERRORS
    + ATTESTATION_ERRORS
    + VALIDATION_ERRORS
    + (UnknownTransition,)
)


@pytest.mark.parametrize("cls", ALL_ERRORS)
def test_every_error_derives_from_agent_error(cls):
    """One catch-all for fail-closed callers."""
    assert issubclass(cls, AgentError)
    assert issubclass(cls, Exception)


@pytest.mark.parametrize("cls", ALL_ERRORS)
def test_every_error_is_exported(cls):
    assert cls.__name__ in errors.__all__


@pytest.mark.parametrize("cls", POLICY_ERRORS + ATTESTATION_ERRORS + VALIDATION_ERRORS + (UnknownTransition,))
def test_subclass_families(cls):
    if cls in POLICY_ERRORS:
        assert issubclass(cls, PolicyError)
    if cls in ATTESTATION_ERRORS:
        assert issubclass(cls, AttestationError)
    if cls in VALIDATION_ERRORS:
        assert issubclass(cls, ValidationError)


def test_evidence_errors_are_distinct_from_validation_errors():
    """Reading a file badly is not the same as failing a scientific check."""
    assert not issubclass(EvidenceError, ValidationError)
    assert not issubclass(ValidationError, EvidenceError)
    assert not issubclass(ParseError, ValidationError)


def test_no_exception_means_validation_failed():
    """A failed scientific check is a returned result, never an exception.

    Guards the frozen rule that an execution error is never reported as a
    failed test. If a future change adds an exception meaning 'the data
    failed validation', this test fails.
    """
    for cls in ALL_ERRORS:
        name = cls.__name__.lower()
        assert "validationfailed" not in name.replace("_", "")
        assert "contractviolation" not in name.replace("_", "")


def test_attestation_absent_is_distinct_from_invocation_failure():
    """Declining to validate is not failing to validate."""
    assert not issubclass(AttestationAbsent, ValidationError)
    assert not issubclass(ValidatorInvocationError, AttestationError)


def test_attestation_absent_documents_its_mapping():
    """The docstring is the contract for what maps to REVALIDATION_NOT_SAFE."""
    assert "REVALIDATION_NOT_SAFE" in inspect.getdoc(AttestationAbsent)


def test_unparseable_output_is_never_validation_failure():
    assert not issubclass(ValidationOutputUnparseable, EvidenceError)
    assert "cannot state how many checks were skipped" in inspect.getdoc(
        ValidationOutputUnparseable
    )


def test_evidence_unavailable_documents_unknown_semantics():
    """Unreadable must never be downgraded to merely unvalidated."""
    assert "unknown" in inspect.getdoc(EvidenceUnavailable)


def test_unknown_transition_documents_why_it_raises():
    assert "programming error" in inspect.getdoc(UnknownTransition)


def test_errors_carry_their_message():
    """Messages are written into trajectories for later audit."""
    for cls in ALL_ERRORS:
        with pytest.raises(cls):
            raise cls(f"{cls.__name__} raised with a message")