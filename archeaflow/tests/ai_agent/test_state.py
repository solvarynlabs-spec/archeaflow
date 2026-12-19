"""Tests for the Parent Agent state model.

Covers the eight frozen transitions, the exhaustiveness guarantee, and the
invariant that ``NOT_SAFE``/``ERROR`` are unreachable without a revalidation
request.
"""

from __future__ import annotations

import itertools

import pytest

from ai_agent.errors import UnknownTransition
from ai_agent.state import (
    AgentRevalidationStatus,
    PipelineGateStatus,
    RunVerification,
    derive,
    initial_state,
    is_agent_generated,
)

FROZEN = {
    (PipelineGateStatus.VERIFIED, AgentRevalidationStatus.NOT_ATTEMPTED): RunVerification.PIPELINE_VERIFIED,
    (PipelineGateStatus.VERIFIED, AgentRevalidationStatus.PASSED): RunVerification.PIPELINE_VERIFIED,
    (PipelineGateStatus.VERIFIED, AgentRevalidationStatus.FAILED): RunVerification.POST_GATE_DRIFT,
    (PipelineGateStatus.VERIFIED, AgentRevalidationStatus.NOT_SAFE): RunVerification.REVALIDATION_NOT_SAFE,
    (PipelineGateStatus.VERIFIED, AgentRevalidationStatus.ERROR): RunVerification.REVALIDATION_ERROR,
    (PipelineGateStatus.ABSENT, AgentRevalidationStatus.NOT_ATTEMPTED): RunVerification.UNVERIFIED,
    (PipelineGateStatus.ABSENT, AgentRevalidationStatus.PASSED): RunVerification.AGENT_REVALIDATED,
    (PipelineGateStatus.ABSENT, AgentRevalidationStatus.FAILED): RunVerification.VALIDATION_FAILED,
    (PipelineGateStatus.ABSENT, AgentRevalidationStatus.NOT_SAFE): RunVerification.REVALIDATION_NOT_SAFE,
    (PipelineGateStatus.ABSENT, AgentRevalidationStatus.ERROR): RunVerification.REVALIDATION_ERROR,
}


@pytest.mark.parametrize("pair,expected", sorted(FROZEN.items(), key=lambda kv: (kv[0][0].value, kv[0][1].value)))
def test_frozen_transition(pair, expected):
    assert derive(*pair) is expected


def test_transition_table_covers_every_pair():
    """No wildcard, no default: all 2x5 combinations are defined."""
    every = set(itertools.product(PipelineGateStatus, AgentRevalidationStatus))
    assert every == set(FROZEN)
    assert len(FROZEN) == 10


def test_post_gate_drift_is_not_validation_failed():
    """The two states that both mean 'failed' must never collapse."""
    drift = derive(PipelineGateStatus.VERIFIED, AgentRevalidationStatus.FAILED)
    plain = derive(PipelineGateStatus.ABSENT, AgentRevalidationStatus.FAILED)
    assert drift is RunVerification.POST_GATE_DRIFT
    assert plain is RunVerification.VALIDATION_FAILED
    assert drift is not plain


def test_absent_gate_does_not_become_verified():
    """Absence of the gate record must never fall through to a validated state."""
    state = derive(PipelineGateStatus.ABSENT, AgentRevalidationStatus.NOT_ATTEMPTED)
    assert state is RunVerification.UNVERIFIED
    assert state is not RunVerification.PIPELINE_VERIFIED


def test_passed_revalidation_without_gate_does_not_claim_pipeline_verified():
    """Agent revalidation is not a pipeline gate, however clean the result."""
    state = derive(PipelineGateStatus.ABSENT, AgentRevalidationStatus.PASSED)
    assert state is RunVerification.AGENT_REVALIDATED
    assert state is not RunVerification.PIPELINE_VERIFIED


def test_gate_verified_survives_successful_revalidation():
    """A passing revalidation adds nothing to an already-verified run."""
    state = derive(PipelineGateStatus.VERIFIED, AgentRevalidationStatus.PASSED)
    assert state is RunVerification.PIPELINE_VERIFIED


def test_not_safe_and_error_ignore_the_gate():
    """An operational outcome outranks the gate for reporting purposes."""
    for gate in PipelineGateStatus:
        for reval, expected in (
            (AgentRevalidationStatus.NOT_SAFE, RunVerification.REVALIDATION_NOT_SAFE),
            (AgentRevalidationStatus.ERROR, RunVerification.REVALIDATION_ERROR),
        ):
            assert derive(gate, reval) is expected


def test_initial_state_is_unverified_not_not_safe():
    """NOT_ATTEMPTED is the initial status; NOT_SAFE must never be ambient."""
    assert initial_state() is RunVerification.UNVERIFIED
    assert AgentRevalidationStatus.NOT_ATTEMPTED.value == "NOT_ATTEMPTED"


def test_not_safe_requires_explicit_request():
    """NOT_SAFE is reachable only from an explicit revalidation attempt."""
    default = AgentRevalidationStatus.NOT_ATTEMPTED
    for gate in PipelineGateStatus:
        assert derive(gate, default) not in (
            RunVerification.REVALIDATION_NOT_SAFE,
            RunVerification.REVALIDATION_ERROR,
        )


def test_unknown_transition_raises_rather_than_defaulting(monkeypatch):
    """An unmodelled pair fails loudly instead of degrading silently."""
    from ai_agent import state as state_module

    original = state_module._TRANSITIONS
    monkeypatch.setattr(
        state_module,
        "_TRANSITIONS",
        dict(original),
    )
    state_module._TRANSITIONS.pop((PipelineGateStatus.ABSENT, AgentRevalidationStatus.PASSED))
    with pytest.raises(UnknownTransition):
        derive(PipelineGateStatus.ABSENT, AgentRevalidationStatus.PASSED)


def test_values_are_stable_strings():
    """Enum values are serialised into trajectories, so they must be stable."""
    assert RunVerification.POST_GATE_DRIFT.value == "POST_GATE_DRIFT"
    assert AgentRevalidationStatus.NOT_ATTEMPTED.value == "NOT_ATTEMPTED"
    assert PipelineGateStatus.VERIFIED.value == "VERIFIED"


@pytest.mark.parametrize(
    "state,expected",
    [
        (RunVerification.PIPELINE_VERIFIED, False),
        (RunVerification.UNVERIFIED, False),
        (RunVerification.AGENT_REVALIDATED, True),
        (RunVerification.VALIDATION_FAILED, True),
        (RunVerification.POST_GATE_DRIFT, True),
        (RunVerification.REVALIDATION_NOT_SAFE, False),
        (RunVerification.REVALIDATION_ERROR, False),
    ],
)
def test_is_agent_generated(state, expected):
    assert is_agent_generated(state) is expected