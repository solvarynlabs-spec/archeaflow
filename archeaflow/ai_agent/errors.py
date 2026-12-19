"""Exception taxonomy for the Parent Agent.

One rule governs this module: **a failed scientific check is a result, never
an exception.** ``validate_canonical.py`` reports failing checks by exiting
non-zero while still having completed its work; that outcome is returned as
``AgentRevalidationStatus.FAILED`` in a ``ValidationResult``. Nothing in this
module signals "the data disagreed with its contracts".

Exceptions here mean only *the agent could not obtain or trust a result*:

* the caller asked for something outside the permitted scope,
* the evidence could not be read,
* the attestation was missing or did not describe this run,
* the validator could not be run, or its output could not be read.

The distinction matters because the frozen contract requires that an
execution error is never reported as a failed scientific test, and that
missing evidence is never reported as validation. Keeping every operational
failure in exceptions and every scientific outcome in return values makes
that separation structural rather than a matter of discipline at the call
site.

All exceptions derive from :class:`AgentError`, so a caller that wants to
fail closed on anything can catch that single type.
"""

from __future__ import annotations


class AgentError(Exception):
    """Base class for every error raised by the Parent Agent."""


# --------------------------------------------------------------------------
# Scope and policy
# --------------------------------------------------------------------------


class PolicyError(AgentError):
    """A requested operation is not permitted by the active policy."""


class ScopeViolation(PolicyError):
    """The requested path resolves outside the permitted inspection scope.

    Raised instead of reading anything, so a directory the agent was not
    granted never has its existence or contents disclosed.
    """


class ToolNotPermitted(PolicyError):
    """A tool was requested that the policy layer does not expose."""


# --------------------------------------------------------------------------
# Reading evidence
# --------------------------------------------------------------------------


class EvidenceError(AgentError):
    """Evidence could not be read or parsed."""


class EvidenceUnavailable(EvidenceError):
    """An expected artefact exists in principle but cannot be read.

    Distinct from an artefact that is simply absent. A directory the agent
    cannot read is *unknown*, which must never be downgraded to ``UNVERIFIED``
    as though the run had been inspected and found unvalidated.
    """


class ParseError(EvidenceError):
    """A file was readable but did not match its established format.

    The parser fails closed: it raises rather than returning a partial or
    best-effort structure, because a half-read table is indistinguishable
    from a short table and would silently corrupt a row count.
    """


# --------------------------------------------------------------------------
# Attestation
# --------------------------------------------------------------------------


class AttestationError(AgentError):
    """The completion attestation is missing, malformed, or mismatched.

    An attestation is external proof that a run directory is finished and
    stable. The agent never manufactures, infers, or defaults one, so every
    way of failing to obtain a valid one raises rather than degrading into a
    guess.
    """


class AttestationAbsent(AttestationError):
    """Revalidation was requested without a completion attestation.

    Maps to ``REVALIDATION_NOT_SAFE``. This is not an execution failure: the
    agent declined to validate rather than failing to validate.
    """


class AttestationMalformed(AttestationError):
    """The attestation is missing a required field or has a wrong type."""


class AttestationMismatch(AttestationError):
    """The attestation describes a different run directory than the one requested.

    Never treated as satisfying the request. An attestation for some other run
    says nothing about this one.
    """


# --------------------------------------------------------------------------
# Validator invocation
# --------------------------------------------------------------------------


class ValidationError(AgentError):
    """Base for failures of the revalidation operation itself.

    Every subclass maps to ``AgentRevalidationStatus.ERROR``. None of them
    maps to ``FAILED``, because none of them establishes that the data
    disagrees with its contracts.
    """


class ValidatorInvocationError(ValidationError):
    """The validator could not be started, or did not exit normally.

    Covers an unavailable interpreter, a timeout, or a process killed by a
    signal. ``ValidationResult.exit_status`` carries the detail.
    """


class ValidationOutputUnparseable(ValidationError):
    """The validator ran but its result could not be read with confidence.

    Raised when the frozen summary line
    ``^(\\d+) passed, (\\d+) failed, (\\d+) skipped$`` does not appear exactly
    once in stdout. Zero matches and multiple matches both fail closed here,
    because either way the agent cannot state how many checks were skipped —
    and without that number it may not claim a passing result.
    """


class ValidatorMissing(ValidationError):
    """The canonical validator was not found at its expected path."""


# --------------------------------------------------------------------------
# Context assembly
# --------------------------------------------------------------------------


class ContextBudgetError(AgentError):
    """The context budget was configured with an impossible value.

    Raised for negative limits or non-integer ones. An *unset* limit is not an
    error here — it is handled by refusing content, because "unknown" is a
    legitimate answer and defaulting it to a guess would not be.
    """


# --------------------------------------------------------------------------
# State machine
# --------------------------------------------------------------------------


class UnknownTransition(AgentError):
    """A (gate, revalidation) pair has no defined derived state.

    Only reachable by a programming error: a new enum member added without a
    corresponding entry in the transition table. It raises rather than
    defaulting, because a silent default would let an unmodelled combination
    degrade into a weaker — and therefore stronger-sounding — claim.
    """


__all__ = [
    "AgentError",
    "PolicyError",
    "ScopeViolation",
    "ToolNotPermitted",
    "EvidenceError",
    "EvidenceUnavailable",
    "ParseError",
    "AttestationError",
    "AttestationAbsent",
    "AttestationMalformed",
    "AttestationMismatch",
    "ValidationError",
    "ValidatorInvocationError",
    "ValidationOutputUnparseable",
    "ValidatorMissing",
    "ContextBudgetError",
    "UnknownTransition",
]
