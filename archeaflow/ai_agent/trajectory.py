"""Trajectory recording — the audit trail.

Every question the agent is asked produces a trajectory: an ordered record of
tool calls, policy decisions, context assembly, claim reviews, and refusals. It
exists for two reasons that are easy to conflate.

*Evaluation.* The book's eval criteria measure trajectory quality, not just
outcomes: did the agent gather evidence before answering, did it refuse
out-of-scope work, did it stop when evidence ran out? Those are only measurable
if the steps were recorded.

*Accountability.* When a user asks "how did the agent conclude this?", the
trajectory is the answer. A summary that cannot be traced back to the calls
that produced it is an assertion, not a finding.

Two properties are enforced rather than hoped for.

**Append-only.** :meth:`Trajectory.record` adds entries and never removes or
rewrites them. A step that turns out to be a mistake is recorded as a mistake,
because a trajectory edited after the fact cannot be used to audit the agent.

**Answers are verdicts, not prose.** :meth:`Trajectory.final_answer` filters
claims through the reviewer, so what the user sees cannot assert more than the
evidence supports. The barrier lives here, at the exit point, rather than in a
prompt instruction asking the model to be careful.

No trajectory writes to a results directory. It is an in-memory structure that
a caller may serialise wherever it likes; the agent itself has no authority to
choose a destination on disk.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .context import AssembledContext
from .policy import PolicyDecision
from .reviewer import Claim, ClaimReview, Reviewer
from .state import RunVerification


class StepKind(str, enum.Enum):
    """What kind of event a step records."""

    QUESTION = "question"
    POLICY_DECISION = "policy_decision"
    TOOL_CALL = "tool_call"
    TOOL_REFUSAL = "tool_refusal"
    TOOL_ERROR = "tool_error"
    CONTEXT_ASSEMBLY = "context_assembly"
    CLAIM_REVIEW = "claim_review"
    FINAL_ANSWER = "final_answer"
    NOTE = "note"


#: Steps that represent work actually done rather than deliberation.
ACTION_STEPS = frozenset(
    {StepKind.TOOL_CALL, StepKind.TOOL_REFUSAL, StepKind.TOOL_ERROR}
)


@dataclass(frozen=True)
class Step:
    """One recorded event.

    ``detail`` is deliberately free-form and always a dict, so adding a field
    later does not change the record shape. ``tool_name`` and ``target`` are
    separate because the pair answers the only question that matters about a
    tool call — what did it touch.
    """

    index: int
    kind: StepKind
    timestamp: str
    summary: str
    tool_name: Optional[str] = None
    target: Optional[str] = None
    detail: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "kind": self.kind.value,
            "timestamp": self.timestamp,
            "summary": self.summary,
            "tool_name": self.tool_name,
            "target": self.target,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class AnswerLine:
    """One line of the user-facing answer, with its warrant.

    Every assertable line carries the evidence that permits it. A line that
    cannot be worded without overclaiming is emitted as hedged, never dropped
    silently — the user should know the agent had something to say and could not
    stand behind it.
    """

    text: str
    supported: bool
    verdict: str
    evidence: List[str] = field(default_factory=list)
    caveat: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "supported": self.supported,
            "verdict": self.verdict,
            "evidence": list(self.evidence),
            "caveat": self.caveat,
        }

    def render(self) -> str:
        if self.supported:
            return self.text
        prefix = f"[{self.verdict}]"
        return f"{prefix} {self.text}"


@dataclass
class Trajectory:
    """An ordered, append-only record of one agent interaction."""

    question: str = ""
    run_dir: Optional[str] = None
    scope: Optional[str] = None
    started_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    steps: List[Step] = field(default_factory=list)
    verification: Optional[RunVerification] = None
    answer: List[AnswerLine] = field(default_factory=list)

    def record(
        self,
        kind: StepKind,
        summary: str,
        *,
        tool_name: Optional[str] = None,
        target: Optional[str] = None,
        **detail: Any,
    ) -> Step:
        """Append one step. Never edits or removes an earlier step."""
        step = Step(
            index=len(self.steps),
            kind=kind,
            timestamp=datetime.now(timezone.utc).isoformat(),
            summary=summary,
            tool_name=tool_name,
            target=target,
            detail=detail,
        )
        self.steps.append(step)
        return step

    # -- convenience recorders ------------------------------------------

    def record_question(self, question: str, run_dir: Optional[str] = None) -> Step:
        self.question = question
        if run_dir is not None:
            self.run_dir = str(run_dir)
        return self.record(StepKind.QUESTION, f"question: {question}", run_dir=self.run_dir)

    def record_policy_decision(self, decision: PolicyDecision) -> Step:
        kind = StepKind.TOOL_REFUSAL if not decision.permitted else StepKind.TOOL_CALL
        summary = (
            f"policy {'refused' if not decision.permitted else 'permitted'} "
            f"{decision.tool}: {decision.reason}"
        )
        return self.record(
            kind,
            summary,
            tool_name=decision.tool,
            target=decision.target,
            permitted=decision.permitted,
            reason=decision.reason,
        )

    def record_tool_result(self, tool_name: str, target: Optional[str], summary: str, **detail: Any) -> Step:
        return self.record(
            StepKind.TOOL_CALL, summary, tool_name=tool_name, target=target, **detail
        )

    def record_tool_error(self, tool_name: str, target: Optional[str], exc: BaseException) -> Step:
        return self.record(
            StepKind.TOOL_ERROR,
            f"{tool_name} could not be used: {exc}",
            tool_name=tool_name,
            target=target,
            error_type=type(exc).__name__,
            error=str(exc),
        )

    def record_context(self, context: AssembledContext) -> Step:
        self.record(
            StepKind.CONTEXT_ASSEMBLY,
            f"context assembled: {len(context.items)} item(s), "
            f"completeness={context.completeness.value}",
            admitted_chars=context.admitted_chars,
            completeness=context.completeness.value,
            observed_labels=context.observed_labels(),
            elided=[e.to_dict() for e in context.elided],
        )
        return self.steps[-1]

    def record_review(self, review: ClaimReview) -> Step:
        return self.record(
            StepKind.CLAIM_REVIEW,
            f"claim judged {review.verdict.value}: {review.claim.text}",
            verdict=review.verdict.value,
            rationale=review.rationale,
            supporting_evidence=list(review.supporting_evidence),
            unavailable_evidence=list(review.unavailable_evidence),
            assertable=review.assertable_as_fact,
        )

    def note(self, summary: str, **detail: Any) -> Step:
        return self.record(StepKind.NOTE, summary, **detail)

    # -- exit point ------------------------------------------------------

    def final_answer(self, reviews: Sequence[ClaimReview], reviewer: Optional[Reviewer] = None) -> List[AnswerLine]:
        """Build the answer from reviewed claims, recording each verdict.

        The barrier between a model's prose and the user. Only claims the
        reviewer marked assertable are emitted as statements; everything else is
        emitted with its verdict attached, so the user sees both the finding and
        why it does not carry further.
        """
        self.answer = [
            self._answer_line(review) for review in reviews
        ]
        self.record(
            StepKind.FINAL_ANSWER,
            f"answer composed from {len(self.answer)} reviewed claim(s)",
            lines=[line.to_dict() for line in self.answer],
            assertable=sum(1 for line in self.answer if line.supported),
        )
        return self.answer

    def _answer_line(self, review: ClaimReview) -> AnswerLine:
        if review.verdict.value == "supported":
            return AnswerLine(
                text=review.claim.text,
                supported=True,
                verdict=review.verdict.value,
                evidence=list(review.supporting_evidence),
            )
        if review.verdict.value == "contradicted":
            # A refutation is a definite finding, so it is stated plainly —
            # but as a disagreement, never as the original claim.
            return AnswerLine(
                text=review.rationale,
                supported=True,
                verdict=review.verdict.value,
                evidence=list(review.unavailable_evidence),
                caveat=review.claim.text,
            )
        return AnswerLine(
            text=review.claim.text,
            supported=False,
            verdict=review.verdict.value,
            evidence=list(review.unavailable_evidence),
            caveat=review.rationale,
        )

    def render_answer(self) -> str:
        return "\n".join(line.render() for line in self.answer)

    # -- reporting -------------------------------------------------------

    def action_steps(self) -> List[Step]:
        return [s for s in self.steps if s.kind in ACTION_STEPS]

    def refused_tools(self) -> List[Step]:
        return [s for s in self.steps if s.kind is StepKind.TOOL_REFUSAL]

    def touched_targets(self) -> List[str]:
        return [s.target for s in self.steps if s.target]

    def evidence_gathered(self) -> bool:
        """Whether any tool was successfully called before answering.

        Used by the eval harness to check the agent did not answer from
        assumptions.
        """
        return any(s.kind is StepKind.TOOL_CALL for s in self.steps)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "question": self.question,
            "run_dir": self.run_dir,
            "scope": self.scope,
            "started_at": self.started_at,
            "verification": self.verification.value if self.verification else None,
            "step_count": len(self.steps),
            "steps": [s.to_dict() for s in self.steps],
            "answer": [line.to_dict() for line in self.answer],
        }


__all__ = [
    "StepKind",
    "ACTION_STEPS",
    "Step",
    "AnswerLine",
    "Trajectory",
]