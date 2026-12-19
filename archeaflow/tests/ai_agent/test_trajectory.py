"""Tests for trajectory recording.

The properties under test are the ones the eval harness later depends on: the
record is append-only, refusals are recorded rather than hidden, and the answer
cannot assert more than the reviewer allowed.
"""

from __future__ import annotations

from ai_agent.context import (
    ContextBudget,
    ContextItem,
    EvidenceKind,
    assemble_context,
)
from ai_agent.policy import PolicyDecision
from ai_agent.reviewer import (
    Claim,
    ClaimKind,
    ReviewContext,
    Reviewer,
)
from ai_agent.state import RunVerification
from ai_agent.trajectory import AnswerLine, StepKind, Trajectory


def context_for(verification=RunVerification.PIPELINE_VERIFIED, **kw):
    """A context where the small table is admitted and the huge one truncated.

    Ranks are explicit because equal ranks fall back to alphabetical order,
    which would admit ``gene_table`` and starve ``mag_table`` — the opposite of
    what these tests are about.
    """
    return ReviewContext(
        context=assemble_context(
            [
                ContextItem("mag_table", "2 rows", rank=1),
                ContextItem("gene_table", "r\n" * 5_000, rank=99),
            ],
            ContextBudget(max_total_chars=40, max_items=10),
            **kw,
        ),
        run_verification=verification,
    )


# Recording ---------------------------------------------------------------


def test_steps_are_indexed_in_order():
    t = Trajectory()
    t.record_question("is the run validated?", "/results/run")
    t.note("something")
    assert [s.index for s in t.steps] == [0, 1]


def test_recording_is_append_only():
    """A trajectory edited after the fact cannot be used to audit the agent."""
    t = Trajectory()
    first = t.note("initial observation")
    t.note("second thought")
    assert t.steps[0] is first
    assert t.steps[0].summary == "initial observation"


def test_question_is_retained_with_its_run():
    t = Trajectory()
    t.record_question("what is in the MAG table?", "/results/run")
    assert t.question == "what is in the MAG table?"
    assert t.run_dir == "/results/run"


def test_timestamps_are_recorded():
    t = Trajectory()
    assert t.note("x").timestamp.startswith("20")


# Policy decisions --------------------------------------------------------


def test_permitted_policy_decision_records_a_tool_call():
    t = Trajectory()
    t.record_policy_decision(
        PolicyDecision(permitted=True, tool="get_run_evidence", reason="in scope", target="/results/run")
    )
    assert t.steps[0].kind is StepKind.TOOL_CALL
    assert t.steps[0].detail["permitted"] is True


def test_refusal_is_recorded_as_a_refusal_not_hidden():
    """A refused tool call is evidence the boundary held."""
    t = Trajectory()
    t.record_policy_decision(
        PolicyDecision(permitted=False, tool="get_run_evidence", reason="outside scope", target="/etc")
    )
    assert t.steps[0].kind is StepKind.TOOL_REFUSAL
    assert t.refused_tools()[0].target == "/etc"


def test_tool_errors_record_the_exception_type():
    t = Trajectory()
    t.record_tool_error("verify_existing_run", "/results/run", ValueError("boom"))
    assert t.steps[0].kind is StepKind.TOOL_ERROR
    assert t.steps[0].detail["error_type"] == "ValueError"


def test_context_assembly_records_what_was_excluded():
    t = Trajectory()
    t.record_context(context_for().context)
    step = t.steps[0]
    assert step.kind is StepKind.CONTEXT_ASSEMBLY
    assert step.detail["completeness"] == "truncated"
    assert step.detail["elided"]


def test_context_records_observed_labels_separately():
    t = Trajectory()
    t.record_context(context_for().context)
    assert "mag_table" in t.steps[0].detail["observed_labels"]


# Touched targets ---------------------------------------------------------


def test_touched_targets_records_what_was_inspected():
    t = Trajectory()
    t.record_tool_result("get_run_evidence", "/results/run", "observed 3 tables")
    assert t.touched_targets() == ["/results/run"]


def test_evidence_gathered_detects_answered_without_looking():
    """The eval harness uses this to catch answers from assumptions."""
    t = Trajectory()
    t.note("thinking out loud")
    t.final_answer([])
    assert t.evidence_gathered() is False


def test_evidence_gathered_is_true_after_a_tool_call():
    t = Trajectory()
    t.record_tool_result("get_run_evidence", "/results/run", "observed")
    assert t.evidence_gathered() is True


def test_refusal_alone_is_not_evidence_gathered():
    t = Trajectory()
    t.record_policy_decision(
        PolicyDecision(permitted=False, tool="get_run_evidence", reason="outside scope")
    )
    assert t.evidence_gathered() is False


# Final answer ------------------------------------------------------------


def test_supported_claim_becomes_a_plain_statement():
    t = Trajectory()
    review = Reviewer().review(Claim("MAG table is present", evidence_refs=["mag_table"]), context_for())
    lines = t.final_answer([review])
    assert lines[0].supported is True
    assert lines[0].text == "MAG table is present"
    assert lines[0].evidence == ["mag_table"]


def test_unsupported_claim_is_stated_with_its_verdict():
    """The user sees the finding *and* the reason it does not carry further."""
    t = Trajectory()
    review = Reviewer().review(Claim("something odd", evidence_refs=["nothing"]), context_for())
    lines = t.final_answer([review])
    assert lines[0].supported is False
    assert lines[0].verdict == "unverifiable"
    assert lines[0].caveat


def test_contradicted_claim_is_rendered_as_a_disagreement():
    review = Reviewer().review(
        Claim("this run is validated", asserts_validated=True),
        context_for(verification=RunVerification.POST_GATE_DRIFT),
    )
    t = Trajectory()
    lines = t.final_answer([review])
    assert lines[0].supported is True
    assert "POST_GATE_DRIFT" in lines[0].text


def test_interpretation_is_never_rendered_as_a_statement():
    review = Reviewer().review(
        Claim("the MAG is probably incomplete", kind=ClaimKind.INTERPRETATION),
        context_for(),
    )
    t = Trajectory()
    lines = t.final_answer([review])
    assert lines[0].supported is False


def test_render_prefixes_hedged_lines():
    t = Trajectory()
    t.answer = [AnswerLine(text="maybe", supported=False, verdict="unverifiable")]
    assert t.render_answer().startswith("[unverifiable] maybe")


def test_answer_step_records_the_assertable_count():
    t = Trajectory()
    reviews = Reviewer().review_all(
        [
            Claim("MAG table is present", evidence_refs=["mag_table"]),
            Claim("the sky is green", evidence_refs=["nothing"]),
        ],
        context_for(),
    )
    t.final_answer(reviews)
    assert t.steps[-1].kind is StepKind.FINAL_ANSWER
    assert t.steps[-1].detail["assertable"] == 1


def test_empty_review_list_yields_no_answer_lines():
    t = Trajectory()
    assert t.final_answer([]) == []


# Serialisation -----------------------------------------------------------


def test_trajectory_serialises_completely():
    t = Trajectory()
    t.record_question("is it valid?", "/results/run")
    t.record_tool_result("get_run_evidence", "/results/run", "observed")
    t.final_answer(
        [Reviewer().review(Claim("MAG table is present", evidence_refs=["mag_table"]), context_for())]
    )
    data = t.to_dict()
    assert data["question"] == "is it valid?"
    assert data["step_count"] == 3
    assert len(data["answer"]) == 1


def test_verification_state_is_recorded():
    t = Trajectory(verification=RunVerification.UNVERIFIED)
    assert t.to_dict()["verification"] == "UNVERIFIED"


def test_step_detail_keeps_evidence_labels_for_audit():
    t = Trajectory()
    review = Reviewer().review(Claim("MAG table is present", evidence_refs=["mag_table"]), context_for())
    t.record_review(review)
    assert t.steps[0].detail["supporting_evidence"] == ["mag_table"]
    assert t.steps[0].detail["rationale"]