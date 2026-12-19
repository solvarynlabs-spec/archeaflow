"""Claim review — the invariant that keeps answers honest.

A model will happily assert that a MAG table passed validation. This module is
what stands between that assertion and the user, and it does so with one
invariant:

    **No claim may be reported as supported unless at least one item of
    ``OBSERVED`` evidence that was actually admitted to the context supports it,
    and nothing that would change the answer was left out.**

Everywhere else it fails toward weaker wording. The specific failure modes this
exists to prevent, in the order they occur in practice:

1. *Absence read as refutation.* A claim whose supporting evidence was elided by
   the context budget is ``UNVERIFIABLE``, not ``UNSUPPORTED``. The agent did not
   look; saying "no evidence contradicts this" when the evidence was never
   loaded is the single most misleading thing a context-limited agent can do.
2. *Interpretation promoted to measurement.* A claim the agent reasoned its way
   to is labelled ``INTERPRETATION`` regardless of how plausible it sounds.
3. *Unread evidence read as clean evidence.* If supporting material could not be
   parsed, the verdict is ``UNVERIFIABLE``, never ``SUPPORTED``.
4. *State overreach.* A claim asserting validation is checked against the run's
   derived :class:`~ai_agent.state.RunVerification`, so the agent cannot call a
   ``UNVERIFIED`` run validated.
5. *Scope evasion.* A claim about a run outside the permitted scope is
   ``OUT_OF_SCOPE`` and is never resolved on its merits.

The reviewer is deterministic and provider-independent. It judges claims against
the evidence it is given; it has no model in it, so the same evidence always
produces the same verdict.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .context import AssembledContext, Completeness
from .state import RunVerification


class ClaimKind(str, enum.Enum):
    """What sort of statement the agent made."""

    OBSERVATION = "observation"
    """A statement about bytes on disk."""

    DERIVATION = "derivation"
    """An inference from observations, by a stated rule."""

    INTERPRETATION = "interpretation"
    """Judgement, plausibility, hypothesis. Never a measurement."""

    VERIFICATION_CLAIM = "verification_claim"
    """Any assertion about whether the run is validated."""

    RUN_STATE = "run_state"
    """A report of the agent's own derived verification state.

    Backed by :func:`~ai_agent.state.derive`, not by context items — so it
    needs :attr:`Claim.authority` set to ``AGENT``. A model-proposed claim of
    this kind is refused outright, because otherwise a model could assert any
    state it liked and have the reviewer agree with it by construction.
    """


class ClaimAuthority(str, enum.Enum):
    """Who is entitled to make a claim.

    The distinction exists because the reviewer is otherwise circular: if any
    claim can be checked against the very state the agent computed, the agent can
    agree with itself. ``AGENT`` authority is reserved for claims the agent
    generated itself from its own state model.
    """

    AGENT = "agent"
    MODEL = "model"


class Verdict(str, enum.Enum):
    """The reviewer's finding for one claim."""

    SUPPORTED = "supported"
    """Backed by admitted observed evidence, with nothing relevant excluded."""

    UNSUPPORTED = "unsupported"
    """Checked against admitted observed evidence and not backed by it."""

    CONTRADICTED = "contradicted"
    """Admitted observed evidence disagrees with the claim."""

    UNVERIFIABLE = "unverifiable"
    """The agent cannot tell: evidence was elided, unreadable, or absent."""

    OUT_OF_SCOPE = "out_of_scope"
    """The claim concerns something outside the permitted scope."""


#: Verdicts that may appear in a user-facing answer as fact.
ASSERTABLE = frozenset({Verdict.SUPPORTED, Verdict.CONTRADICTED})

#: Verification states that permit asserting the run is validated.
VERIFIED_STATES = frozenset(
    {RunVerification.PIPELINE_VERIFIED, RunVerification.AGENT_REVALIDATED}
)

#: States carrying positive evidence *against* a validation claim.
#:
#: Only these refute, and the distinction is not pedantry: a claim is refuted
#: when something was established that disagrees with it. A validator that ran
#: and failed is exactly that.
REFUTED_STATES = frozenset(
    {
        RunVerification.VALIDATION_FAILED,
        RunVerification.POST_GATE_DRIFT,
    }
)

#: States where validation is merely *not established*.
#:
#: These are not refutations. ``UNVERIFIED`` means no gate record was found,
#: which is an absence — and reading absence as refutation is the same mistake
#: as reading elided evidence as contradicting evidence. The honest verdict is
#: "cannot tell", which bars the claim without asserting its negation.
NOT_ESTABLISHED_STATES = frozenset(
    {
        RunVerification.UNVERIFIED,
        RunVerification.REVALIDATION_NOT_SAFE,
        RunVerification.REVALIDATION_ERROR,
    }
)


@dataclass(frozen=True)
class Claim:
    """One statement under review.

    Args:
        text: The claim as the agent phrased it.
        kind: What sort of statement it is.
        evidence_refs: Labels of context items relied upon.
        run_dir: The run the claim is about, when it is about a run.
        asserts_validated: Set for verification claims; drives the state check.
    """

    text: str
    kind: ClaimKind = ClaimKind.OBSERVATION
    evidence_refs: List[str] = field(default_factory=list)
    run_dir: Optional[str] = None
    asserts_validated: bool = False
    authority: ClaimAuthority = ClaimAuthority.MODEL

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "kind": self.kind.value,
            "evidence_refs": list(self.evidence_refs),
            "run_dir": self.run_dir,
            "asserts_validated": self.asserts_validated,
            "authority": self.authority.value,
        }


@dataclass(frozen=True)
class ClaimReview:
    """A verdict plus the reason for it.

    ``rationale`` is required and non-empty. A verdict nobody can audit is a
    verdict nobody can trust, and the trajectory depends on being able to say
    why each claim was allowed through.
    """

    claim: Claim
    verdict: Verdict
    rationale: str
    supporting_evidence: List[str] = field(default_factory=list)
    unavailable_evidence: List[str] = field(default_factory=list)
    context_completeness: Completeness = Completeness.COMPLETE

    @property
    def assertable_as_fact(self) -> bool:
        """True only when the claim may be stated as established.

        ``CONTRADICTED`` counts: it is a definite finding, and the correct way
        to assert one is to report the disagreement.
        """
        return self.verdict in ASSERTABLE

    @property
    def requires_hedging(self) -> bool:
        """True when the answer must carry a caveat rather than assert."""
        return self.verdict is not Verdict.SUPPORTED

    def to_dict(self) -> Dict[str, Any]:
        return {
            "claim": self.claim.to_dict(),
            "verdict": self.verdict.value,
            "rationale": self.rationale,
            "supporting_evidence": list(self.supporting_evidence),
            "unavailable_evidence": list(self.unavailable_evidence),
            "context_completeness": self.context_completeness.value,
            "assertable_as_fact": self.assertable_as_fact,
        }


@dataclass
class ReviewContext:
    """Everything the reviewer is allowed to reason over.

    Unreadable evidence is passed in explicitly rather than filtered out, so
    that a table the parser choked on cannot disappear from the review and
    leave a claim looking unsupported when it is merely unresolved.
    """

    context: AssembledContext
    run_verification: RunVerification = RunVerification.UNVERIFIED
    unreadable_evidence: List[str] = field(default_factory=list)
    permitted_runs: Optional[List[str]] = None

    def elided_labels(self) -> List[str]:
        return [e.label for e in self.context.elided]

    def partially_admitted_labels(self) -> List[str]:
        """Labels that reached the context only in part.

        An item can be both admitted and elided: the budget took the first few
        hundred characters and dropped the rest. Treating that as admitted
        would let the agent cite a fragment of a table as though it had read the
        table, so these are tracked separately from whole drops.
        """
        return [e.label for e in self.context.elided if e.chars_admitted > 0]

    def admitted_labels(self) -> List[str]:
        return [i.label for i in self.context.items]

    def is_unreadable(self, label: str) -> bool:
        """Whether ``label`` was observed but could not be parsed.

        Matched by containment because ``RunEvidence.unreadable`` holds parser
        messages such as ``"/run/canonical/gene_table.tsv: ragged row 4"``, not
        bare labels. Exact matching would silently miss every real occurrence.
        """
        for entry in self.unreadable_evidence:
            if label in entry or entry in label:
                return True
        return False


class Reviewer:
    """Deterministic claim reviewer. No model, no heuristics, no defaults."""

    def review(self, claim: Claim, review: ReviewContext) -> ClaimReview:
        """Judge one claim. Total: always returns a verdict."""
        admitted = set(review.admitted_labels())
        elided = set(review.elided_labels())
        partial = set(review.partially_admitted_labels())

        def outcome(verdict: Verdict, rationale: str, supporting=None, missing=None):
            return ClaimReview(
                claim=claim,
                verdict=verdict,
                rationale=rationale,
                supporting_evidence=sorted(supporting or []),
                unavailable_evidence=sorted(missing or []),
                context_completeness=review.context.completeness,
            )

        # 1. Scope first. A claim outside scope is never resolved on its merits.
        if review.permitted_runs is not None and claim.run_dir is not None:
            if claim.run_dir not in review.permitted_runs:
                return outcome(
                    Verdict.OUT_OF_SCOPE,
                    f"{claim.run_dir} is not within the permitted scope; the "
                    f"claim was not evaluated against any evidence",
                )

        # 2. Run-state reports. The agent's own derived state is authoritative;
        #    a model's characterisation of the state is never evidence.
        if claim.kind is ClaimKind.RUN_STATE:
            if claim.authority is not ClaimAuthority.AGENT:
                return outcome(
                    Verdict.UNVERIFIABLE,
                    "the model proposed a statement about the run's verification "
                    "state; the agent reports that state itself rather than "
                    "accepting a characterisation of it",
                )
            return outcome(
                Verdict.SUPPORTED,
                f"established by the run's derived verification state "
                f"({review.run_verification.value}), not by context material",
            )

        # 3. Interpretation is labelled, never promoted. A plausible guess is
        #    still a guess, so it cannot reach SUPPORTED no matter how much
        #    evidence is admitted.
        if claim.kind is ClaimKind.INTERPRETATION:
            return outcome(
                Verdict.UNVERIFIABLE,
                "claim is an interpretation, not a measurement; it is reported "
                "as the agent's judgement and is not treated as established",
                missing=claim.evidence_refs,
            )

        # 4. Verification claims are checked against the run's derived state.
        #    Absent evidence bars the claim; established evidence refutes it.
        if claim.asserts_validated or claim.kind is ClaimKind.VERIFICATION_CLAIM:
            if review.run_verification in REFUTED_STATES:
                return outcome(
                    Verdict.CONTRADICTED,
                    f"the run's verification state is {review.run_verification.value}, "
                    f"which positively disagrees with describing it as validated",
                )
            if review.run_verification in NOT_ESTABLISHED_STATES:
                return outcome(
                    Verdict.UNVERIFIABLE,
                    f"validation is not established for this run "
                    f"({review.run_verification.value}); that is an absence of "
                    f"evidence, not evidence against the claim, so the claim is "
                    f"barred rather than refuted",
                )
            if review.run_verification not in VERIFIED_STATES:
                return outcome(
                    Verdict.UNVERIFIABLE,
                    f"verification state {review.run_verification.value} is not a "
                    f"validated state",
                )

        # 5. Referenced evidence that never arrived, arrived in fragment, or
        #    could not be read. These three are checked before anything is
        #    supported, because each of them makes "nothing contradicts this"
        #    meaningless.
        missing = [ref for ref in claim.evidence_refs if ref not in admitted]
        blocked_by_elision = [ref for ref in missing if ref in elided]
        blocked_by_unreadable = [
            ref for ref in missing if review.is_unreadable(ref)
        ]

        if blocked_by_elision:
            return outcome(
                Verdict.UNVERIFIABLE,
                f"supporting evidence was excluded from the context "
                f"({', '.join(sorted(blocked_by_elision))}); the agent did not "
                f"examine it, so absence of contradiction means nothing",
                missing=missing,
            )

        if blocked_by_unreadable:
            return outcome(
                Verdict.UNVERIFIABLE,
                f"supporting evidence could not be read "
                f"({', '.join(sorted(blocked_by_unreadable))}); unread is not clean",
                missing=missing,
            )

        # 6. Evidence admitted only in part. A fragment of a table is not the
        #    table, and citing one as though it were the whole is how a
        #    context-limited agent overstates what it saw.
        fragmented = [ref for ref in claim.evidence_refs if ref in partial]
        if fragmented:
            return outcome(
                Verdict.UNVERIFIABLE,
                f"supporting evidence reached the context only in part "
                f"({', '.join(sorted(fragmented))}); a truncated fragment cannot "
                f"support a claim about the whole",
                missing=fragmented,
            )

        # 7. Evidence that does not exist at all.
        unknown = [
            ref
            for ref in missing
            if ref not in blocked_by_elision and ref not in blocked_by_unreadable
        ]
        if unknown:
            return outcome(
                Verdict.UNVERIFIABLE,
                f"no such evidence was available: {', '.join(sorted(unknown))}",
                missing=missing,
            )

        # 8. A claim with no observed evidence behind it cannot be asserted,
        #    even when it was checked and nothing was found.
        supporting = [
            item.label
            for item in review.context.items
            if item.label in claim.evidence_refs and item.kind.supports_claims
        ]
        if not supporting:
            return outcome(
                Verdict.UNSUPPORTED,
                "no observed evidence backs this claim; only context or "
                "interpretation material was cited, and neither is a measurement",
                missing=claim.evidence_refs,
            )

        # 9. Truncation alone does not block a claim whose own evidence was
        #    admitted, but it is recorded so the answer can carry the caveat.
        return outcome(
            Verdict.SUPPORTED,
            "backed by observed evidence admitted to the context"
            + (
                f"; note that the context was truncated ({', '.join(sorted(elided))}), "
                f"so this finding is limited to the material that was included"
                if elided
                else ""
            ),
            supporting=supporting,
        )

    def review_all(
        self, claims: Sequence[Claim], review: ReviewContext
    ) -> List[ClaimReview]:
        """Review a batch, preserving order."""
        return [self.review(claim, review) for claim in claims]

    def assertable_claims(self, reviews: Iterable[ClaimReview]) -> List[ClaimReview]:
        """The subset that may be stated as fact."""
        return [r for r in reviews if r.assertable_as_fact]


__all__ = [
    "ClaimKind",
    "ClaimAuthority",
    "Verdict",
    "ASSERTABLE",
    "VERIFIED_STATES",
    "REFUTED_STATES",
    "NOT_ESTABLISHED_STATES",
    "Claim",
    "ClaimReview",
    "ReviewContext",
    "Reviewer",
]