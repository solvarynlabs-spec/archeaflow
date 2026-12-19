"""Run verification state model.

Two independent identities describe a run directory, and the whole point of
keeping them apart is that neither can stand in for the other.

``pipeline_gate_status``
    What ArcheaFlow itself recorded at run time. Derived solely from the
    presence of ``canonical/validation_passed.txt``.

``agent_revalidation_status``
    What the agent observed when it ran the standalone validator against the
    directory *as it exists now*, under an externally supplied completion
    attestation.

The first is historical evidence about an execution that has ended. The
second is current evidence about bytes on disk. They are combined only here,
by :func:`derive`, and never merged into a single "validated" notion.

Two asymmetries are load-bearing:

* ``ABSENT`` is not a weaker ``VERIFIED``. A directory with no gate record has
  an *unknown* verification status, so it derives ``UNVERIFIED`` rather than
  falling through to inspecting the tables and calling them validated.
* ``POST_GATE_DRIFT`` is distinct from ``VALIDATION_FAILED``. When the gate
  says the run passed and the current directory fails revalidation, the two
  records disagree about the same run. That is a fact about the discrepancy,
  and nothing in the available evidence establishes whether it arose from
  tampering, corruption, or ordinary editing. This module records the
  disagreement and asserts no cause.

Every ``(gate, revalidation)`` pair is enumerated explicitly. There is no
wildcard row and no default branch: an unmodelled pair raises
:class:`~ai_agent.errors.UnknownTransition` rather than degrading to some
weaker state whose name would read as a stronger claim.
"""

from __future__ import annotations

from enum import Enum
from typing import Dict

from .errors import UnknownTransition


class PipelineGateStatus(str, Enum):
    """What the pipeline recorded about itself. Historical."""

    VERIFIED = "VERIFIED"
    """``canonical/validation_passed.txt`` is present."""

    ABSENT = "ABSENT"
    """No gate record. Says nothing either way about the tables."""


class AgentRevalidationStatus(str, Enum):
    """What the agent observed about the directory now. Current."""

    NOT_ATTEMPTED = "NOT_ATTEMPTED"
    """The initial state, and the correct state when revalidation was not asked for.

    This is deliberately *not* an error and deliberately *not* ``NOT_SAFE``.
    Most runs are never revalidated by the agent, and reporting those as
    unsafe would misrepresent an ordinary verified or unverified run.
    """

    PASSED = "PASSED"
    """The standalone validator reported zero FAILs against the current directory."""

    FAILED = "FAILED"
    """The standalone validator reported at least one FAIL.

    A scientific outcome, not an error: the validator ran and the data
    disagreed with their contracts.
    """

    NOT_SAFE = "NOT_SAFE"
    """Revalidation was requested but stability could not be established.

    Reached only when a revalidation request arrives without an explicit
    external attestation. The agent declined to validate; it did not fail to.
    """

    ERROR = "ERROR"
    """Revalidation was attempted but no result could be obtained.

    The validator could not run, or its output could not be read with
    confidence. Never interchangeable with ``FAILED``.
    """


class RunVerification(str, Enum):
    """The derived, agent-facing verification state."""

    PIPELINE_VERIFIED = "PIPELINE_VERIFIED"
    """The pipeline recorded a passing gate for this run."""

    POST_GATE_DRIFT = "POST_GATE_DRIFT"
    """A recorded passing gate disagrees with the directory as it stands now."""

    UNVERIFIED = "UNVERIFIED"
    """No gate record and no revalidation. Tables may be observed, never endorsed."""

    AGENT_REVALIDATED = "AGENT_REVALIDATED"
    """No gate record, but the current directory independently passed the validator."""

    VALIDATION_FAILED = "VALIDATION_FAILED"
    """No gate record, and the current directory failed the validator."""

    REVALIDATION_NOT_SAFE = "REVALIDATION_NOT_SAFE"
    """Revalidation was requested without a usable completion attestation."""

    REVALIDATION_ERROR = "REVALIDATION_ERROR"
    """Revalidation was attempted and produced no usable result."""


#: Exhaustive ``(gate, revalidation) -> derived`` mapping. All ten pairs are
#: listed so that adding an enum member without a rule is a visible failure.
_TRANSITIONS: Dict[
    tuple, RunVerification
] = {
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


def derive(
    gate: PipelineGateStatus,
    revalidation: AgentRevalidationStatus,
) -> RunVerification:
    """Combine the two identities into one agent-facing state.

    Raises:
        UnknownTransition: if the pair has no defined rule. Never defaults.
    """
    try:
        return _TRANSITIONS[(gate, revalidation)]
    except KeyError as exc:  # pragma: no cover - guards future enum members
        raise UnknownTransition(
            f"no defined RunVerification for gate={gate!r} revalidation={revalidation!r}"
        ) from exc


def initial_state() -> RunVerification:
    """The state of a run the agent has only inspected.

    A recorded gate yields ``PIPELINE_VERIFIED``; no gate yields
    ``UNVERIFIED``. ``NOT_ATTEMPTED`` is the initial revalidation status, so
    neither ``NOT_SAFE`` nor ``ERROR`` can appear without a revalidation
    request having been made.
    """
    return derive(PipelineGateStatus.ABSENT, AgentRevalidationStatus.NOT_ATTEMPTED)


def is_agent_generated(state: RunVerification) -> bool:
    """True when the state depends on the agent's own revalidation.

    ``PIPELINE_VERIFIED`` and ``UNVERIFIED`` rest entirely on pipeline
    evidence; ``AGENT_REVALIDATED`` and ``VALIDATION_FAILED`` rest entirely on
    the agent's. ``POST_GATE_DRIFT`` is the only state that depends on both.
    """
    return state in (
        RunVerification.AGENT_REVALIDATED,
        RunVerification.VALIDATION_FAILED,
        RunVerification.POST_GATE_DRIFT,
    )


__all__ = [
    "PipelineGateStatus",
    "AgentRevalidationStatus",
    "RunVerification",
    "derive",
    "initial_state",
    "is_agent_generated",
]