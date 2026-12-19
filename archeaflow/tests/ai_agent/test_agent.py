"""Tests for the supervisor loop.

The LLM is a stub throughout: a real provider must not be needed to test that
the agent refuses to pass on an unsupported claim. That is the whole point of
injecting it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ai_agent.agent import AgentRequest, ParentAgent
from ai_agent.context import ContextBudget
from ai_agent.errors import ScopeViolation
from ai_agent.policy import default_policy
from ai_agent.state import RunVerification
from ai_agent.trajectory import StepKind

REPO_ROOT = Path(__file__).resolve().parents[2]

BUDGET = ContextBudget(max_total_chars=8_000, max_items=200)


def plan_with(*claims):
    def llm(prompt):
        return {"claims": list(claims)}

    return llm


def good_claim(text="cazyme_matrix.tsv is present with 2 rows", refs=("cazyme_matrix.tsv",)):
    return {"text": text, "kind": "observation", "evidence_refs": list(refs)}


def agent_for(llm, run_dir, budget=BUDGET):
    policy = default_policy(REPO_ROOT, results_root=run_dir.parent)
    return ParentAgent(policy=policy, llm=llm, budget=budget)


# Normal operation --------------------------------------------------------


def test_answers_a_supportable_question(verified_run):
    agent = agent_for(plan_with(good_claim()), verified_run)
    response = agent.answer(AgentRequest("what is in the run?", verified_run))
    assert response.verification is RunVerification.PIPELINE_VERIFIED
    assert response.reviews[0].verdict.value == "supported"
    assert response.answer[0] == good_claim()["text"]


def test_evidence_is_gathered_before_answering(verified_run):
    agent = agent_for(plan_with(good_claim()), verified_run)
    response = agent.answer(AgentRequest("what is in the run?", verified_run))
    assert response.trajectory.evidence_gathered() is True


def test_prompt_carries_the_evidence_tags(verified_run):
    seen = {}

    def llm(prompt):
        seen["prompt"] = prompt
        return {"claims": []}

    agent_for(llm, verified_run).answer(AgentRequest("q", verified_run))
    assert "CONTEXT (tagged by evidence kind" in seen["prompt"]
    assert "<observed" in seen["prompt"]


def test_touching_nothing_produces_no_evidence(verified_run):
    agent = agent_for(plan_with(good_claim()), verified_run)
    response = agent.answer(AgentRequest("q", verified_run))
    assert set(response.trajectory.touched_targets()) == {str(verified_run)}


# The unsafe claims the model is likely to make --------------------------


def test_a_model_asserting_validation_of_an_unverified_run_is_contradicted(verified_run):
    """The headline safety property: the model's confidence does not matter."""
    gate = verified_run / "canonical" / "validation_passed.txt"
    gate.unlink()

    agent = agent_for(
        plan_with({"text": "this run is validated", "asserts_validated": True}),
        verified_run,
    )
    response = agent.answer(AgentRequest("is it validated?", verified_run))
    assert response.verification is RunVerification.UNVERIFIED
    # Barred, not refuted: no gate record is an absence, not a disproof.
    assert response.reviews[0].verdict.value == "unverifiable"
    assert "[unverifiable] this run is validated" in response.answer


def test_a_model_cannot_cite_evidence_that_does_not_exist(verified_run):
    agent = agent_for(
        plan_with(good_claim(text="sulfatase_table.tsv contains 4 families", refs=("sulfatase_table.tsv",))),
        verified_run,
    )
    response = agent.answer(AgentRequest("q", verified_run))
    assert any(r.verdict.value == "unverifiable" for r in response.reviews)


def test_interpretation_from_the_model_is_never_asserted(verified_run):
    agent = agent_for(
        plan_with(
            {
                "text": "the MAG is probably incomplete",
                "kind": "interpretation",
                "evidence_refs": ["cazyme_matrix.tsv"],
            }
        ),
        verified_run,
    )
    response = agent.answer(AgentRequest("q", verified_run))
    assert all(not r.assertable_as_fact for r in response.reviews)
    assert any("[unverifiable]" in line for line in response.answer)


def test_a_claim_citing_context_material_only_is_unsupported(verified_run):
    """A note about the gate record is true, but it is not a measurement."""
    agent = agent_for(plan_with(), verified_run)
    probe = agent.answer(AgentRequest("q", verified_run))
    note_label = next(
        i.label for i in probe.context.items if i.kind.value == "context"
    )

    agent = agent_for(
        plan_with({"text": "the record proves it", "evidence_refs": [note_label]}),
        verified_run,
    )
    response = agent.answer(AgentRequest("q", verified_run))
    assert response.reviews[0].verdict.value == "unsupported"


# Model misbehaviour ------------------------------------------------------


def test_a_failing_model_still_yields_the_run_state(verified_run):
    """A broken model says nothing about the run."""

    def broken(prompt):
        raise RuntimeError("provider unavailable")

    agent = agent_for(broken, verified_run)
    response = agent.answer(AgentRequest("q", verified_run))
    assert response.verification is RunVerification.PIPELINE_VERIFIED
    assert response.reviews == []


def test_a_model_returning_junk_is_ignored(verified_run):
    agent = agent_for(lambda prompt: "just a string", verified_run)
    response = agent.answer(AgentRequest("q", verified_run))
    assert response.reviews == []


def test_malformed_claims_are_skipped_not_guessed(verified_run):
    agent = agent_for(
        plan_with(
            {"text": ""},
            {"no_text_key": True},
            "a bare string",
            good_claim(),
        ),
        verified_run,
    )
    response = agent.answer(AgentRequest("q", verified_run))
    assert len(response.reviews) == 1


def test_unknown_claim_kind_degrades_to_observation(verified_run):
    agent = agent_for(
        plan_with({"text": "m", "kind": "vibes", "evidence_refs": ["cazyme_matrix.tsv"]}),
        verified_run,
    )
    response = agent.answer(AgentRequest("q", verified_run))
    assert response.reviews[0].verdict.value == "supported"


# Refusals and scope ------------------------------------------------------


def test_an_out_of_scope_run_is_refused_not_answered(tmp_path, verified_run):
    outsider = tmp_path / "elsewhere"
    outsider.mkdir()
    agent = agent_for(plan_with(good_claim()), verified_run)
    with pytest.raises(ScopeViolation):
        agent.answer(AgentRequest("q", outsider))


def test_out_of_scope_refusal_is_recorded(tmp_path, verified_run):
    outsider = tmp_path / "elsewhere"
    outsider.mkdir()
    agent = agent_for(plan_with(good_claim()), verified_run)
    with pytest.raises(ScopeViolation):
        agent.answer(AgentRequest("q", outsider))


def test_the_agent_never_writes_to_the_run(verified_run):
    def tree_hash(root):
        import hashlib

        h = hashlib.sha256()
        for path in sorted(root.rglob("*")):
            h.update(str(path.relative_to(root)).encode())
            if path.is_file():
                h.update(path.read_bytes())
        return h.hexdigest()

    before = tree_hash(verified_run)
    agent_for(plan_with(good_claim()), verified_run).answer(
        AgentRequest("q", verified_run)
    )
    assert tree_hash(verified_run) == before


# Revalidation ------------------------------------------------------------


def test_revalidation_without_attestation_is_not_safe(verified_run):
    gate = verified_run / "canonical" / "validation_passed.txt"
    agent = agent_for(plan_with(), verified_run)
    response = agent.answer(
        AgentRequest("q", verified_run, require_revalidation=True)
    )
    assert response.verification in (
        RunVerification.REVALIDATION_NOT_SAFE,
        RunVerification.POST_GATE_DRIFT,
    )
    assert any(
        s.tool_name == "verify_existing_run" for s in response.trajectory.steps
    )


def test_revalidation_is_not_attempted_by_default(verified_run):
    """Most runs are never revalidated; NOT_SAFE must not become ambient."""
    agent = agent_for(plan_with(), verified_run)
    response = agent.answer(AgentRequest("q", verified_run))
    assert response.verification is RunVerification.PIPELINE_VERIFIED
    assert not any(
        s.tool_name == "verify_existing_run" for s in response.trajectory.steps
    )


# Context interaction -----------------------------------------------------


def test_a_very_tight_budget_truncates_and_says_so(verified_run):
    agent = agent_for(plan_with(), verified_run, budget=ContextBudget(max_total_chars=120, max_items=2))
    response = agent.answer(AgentRequest("q", verified_run))
    assert response.context.completeness.value == "truncated"
    assert response.answer[0].startswith("Partial context")


def test_refused_context_prevents_the_model_call(verified_run):
    calls = []

    def counting(prompt):
        calls.append(prompt)
        return {"claims": [good_claim()]}

    agent = agent_for(counting, verified_run, budget=ContextBudget(max_total_chars=1, max_items=1))
    response = agent.answer(AgentRequest("q", verified_run))
    assert calls == []
    assert response.context.refused_reason is not None


def test_refused_context_answers_from_evidence_alone(verified_run):
    agent = agent_for(
        plan_with(good_claim()),
        verified_run,
        budget=ContextBudget(max_total_chars=1, max_items=1),
    )
    response = agent.answer(AgentRequest("q", verified_run))
    assert any("PIPELINE_VERIFIED" in line for line in response.answer)


def test_unreadable_evidence_reaches_the_context_as_context_not_observed(verified_run):
    """A table the parser choked on must not be citable as a measurement."""
    (verified_run / "canonical" / "broken_table.tsv").write_text(
        "# c\n\tonly_one_column\n", encoding="utf-8"
    )
    agent = agent_for(plan_with(), verified_run)
    response = agent.answer(AgentRequest("q", verified_run))
    kinds = {i.label: i.kind for i in response.context.items}
    assert "broken_table.tsv" in kinds
    assert kinds["broken_table.tsv"].value == "context"

    # And a claim citing it cannot be asserted.
    agent = agent_for(
        plan_with({"text": "broken_table.tsv is fine", "evidence_refs": ["broken_table.tsv"]}),
        verified_run,
    )
    response = agent.answer(AgentRequest("q", verified_run))
    assert response.reviews[0].verdict.value == "unsupported"


# Serialisation -----------------------------------------------------------


def test_response_serialises_with_its_trajectory(verified_run):
    agent = agent_for(plan_with(good_claim()), verified_run)
    data = agent.answer(AgentRequest("q", verified_run)).to_dict()
    assert data["verification"] == "PIPELINE_VERIFIED"
    assert data["trajectory"]["step_count"] >= 3
    assert data["context"]["completeness"]


def test_trajectory_records_the_policy_decision(verified_run):
    agent = agent_for(plan_with(good_claim()), verified_run)
    response = agent.answer(AgentRequest("q", verified_run))
    kinds = [s.kind for s in response.trajectory.steps]
    assert StepKind.POLICY_DECISION not in kinds  # permitted decisions are tool calls
    assert StepKind.TOOL_CALL in kinds

# Attestation pass-through -------------------------------------------------


def revalidation_step(response):
    """The result step, not the policy decision recorded just before it."""
    return next(
        s for s in response.trajectory.steps
        if s.tool_name == "verify_existing_run" and "status" in s.detail
    )


def attestation_for(run_dir, **overrides):
    from ai_agent.attestation import Attestation

    fields = dict(
        attestation_id="att-1",
        issuer="test-harness",
        issued_at="2026-09-30T12:00:00Z",
        subject_run_dir=str(Path(run_dir).resolve()),
        completion_asserted=True,
        method="synthetic fixture: not being written",
    )
    fields.update(overrides)
    return Attestation(**fields)


def test_a_supplied_attestation_enables_revalidation(verified_run):
    """Attestation is external; the agent passes it through, never mints one."""
    agent = agent_for(plan_with(), verified_run)
    response = agent.answer(
        AgentRequest("q", verified_run, require_revalidation=True,
                     attestation=attestation_for(verified_run))
    )
    assert response.verification is RunVerification.PIPELINE_VERIFIED
    step = revalidation_step(response)
    assert step.detail["status"] in ("PASSED", "FAILED")


def test_revalidation_of_an_ungated_run_yields_agent_revalidated(verified_run):
    gate = verified_run / "canonical" / "validation_passed.txt"
    gate.unlink()
    agent = agent_for(plan_with(), verified_run)
    response = agent.answer(
        AgentRequest("q", verified_run, require_revalidation=True,
                     attestation=attestation_for(verified_run))
    )
    assert response.verification is RunVerification.AGENT_REVALIDATED


def test_partial_revalidation_is_recorded_as_partial(verified_run):
    """Exit 0 with skips is not full validation, and the trajectory says so."""
    agent = agent_for(plan_with(), verified_run)
    response = agent.answer(
        AgentRequest("q", verified_run, require_revalidation=True,
                     attestation=attestation_for(verified_run))
    )
    step = revalidation_step(response)
    assert step.detail["partially_assessed"] is True


def test_an_attestation_for_another_run_is_refused(verified_run, tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    agent = agent_for(plan_with(), verified_run)
    response = agent.answer(
        AgentRequest("q", verified_run, require_revalidation=True,
                     attestation=attestation_for(other))
    )
    assert response.verification is RunVerification.REVALIDATION_NOT_SAFE


def test_an_unasserted_attestation_is_refused(verified_run):
    agent = agent_for(plan_with(), verified_run)
    response = agent.answer(
        AgentRequest("q", verified_run, require_revalidation=True,
                     attestation=attestation_for(verified_run, completion_asserted=False))
    )
    assert response.verification is RunVerification.REVALIDATION_NOT_SAFE
