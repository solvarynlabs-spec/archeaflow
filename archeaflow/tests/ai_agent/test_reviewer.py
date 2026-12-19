"""Tests for claim review.

The load-bearing cases are the ones where the honest answer is the weaker one:
elided evidence must not become refutation, unreadable evidence must not become
clean evidence, and interpretation must not become measurement.
"""

from __future__ import annotations

import pytest

from ai_agent.context import (
    ContextBudget,
    ContextItem,
    EvidenceKind,
    assemble_context,
)
from ai_agent.reviewer import (
    Claim,
    ClaimAuthority,
    ClaimKind,
    ReviewContext,
    Reviewer,
    Verdict,
)
from ai_agent.state import RunVerification

ROOMY = ContextBudget(max_total_chars=10_000, max_items=100)


def build(items=None, **kwargs):
    items = items or [
        ContextItem("mag_table", "2 rows x 22 cols", source="canonical/mag_table.tsv"),
        ContextItem("gate_record", "canonical_contract_gate: PASS"),
    ]
    return assemble_context(items, ROOMY, **kwargs)


def context_for(
    verification=RunVerification.PIPELINE_VERIFIED, items=None, unreadable=(), runs=None
):
    return ReviewContext(
        context=build(items),
        run_verification=verification,
        unreadable_evidence=list(unreadable),
        permitted_runs=runs,
    )


def claim(text="MAG table is present", refs=("mag_table",), **kwargs):
    return Claim(text=text, evidence_refs=list(refs), **kwargs)


# The happy path -----------------------------------------------------------


def test_observed_evidence_supports_a_claim():
    result = Reviewer().review(claim(), context_for())
    assert result.verdict is Verdict.SUPPORTED
    assert result.assertable_as_fact is True


def test_supporting_evidence_is_named():
    """A verdict nobody can audit is a verdict nobody can trust."""
    result = Reviewer().review(claim(), context_for())
    assert result.supporting_evidence == ["mag_table"]
    assert result.rationale


def test_every_verdict_carries_a_rationale():
    cases = [
        (claim(), context_for()),
        (claim(refs=["nope"]), context_for()),
        (claim(kind=ClaimKind.INTERPRETATION), context_for()),
        (
            claim(asserts_validated=True),
            context_for(verification=RunVerification.UNVERIFIED),
        ),
    ]
    for one_claim, review in cases:
        assert Reviewer().review(one_claim, review).rationale.strip()


# The elision trap ---------------------------------------------------------


def test_elided_evidence_is_unverifiable_not_unsupported():
    """The core distinction: the agent did not look, so it cannot refute."""
    items = [
        ContextItem("mag_table", "2 rows"),
        ContextItem("gene_table", "r\n" * 5_000),
    ]
    ctx = assemble_context(items, ContextBudget(max_total_chars=20, max_items=10))
    review = ReviewContext(
        context=ctx, run_verification=RunVerification.PIPELINE_VERIFIED
    )
    result = Reviewer().review(claim(refs=["gene_table"]), review)
    assert result.verdict is Verdict.UNVERIFIABLE
    assert result.verdict is not Verdict.UNSUPPORTED
    assert "only in part" in result.rationale


def test_fragmented_evidence_is_not_assertable():
    """A truncated table is not the table."""
    items = [
        ContextItem("mag_table", "2 rows"),
        ContextItem("gene_table", "r\n" * 5_000),
    ]
    ctx = assemble_context(items, ContextBudget(max_total_chars=20, max_items=10))
    review = ReviewContext(context=ctx, run_verification=RunVerification.PIPELINE_VERIFIED)
    result = Reviewer().review(claim(refs=["gene_table"]), review)
    assert result.assertable_as_fact is False
    assert "fragment" in result.rationale


def test_wholly_dropped_evidence_is_unverifiable():
    """The item never reached the context at all, under the item limit."""
    items = [
        ContextItem("mag_table", "2 rows", rank=1),
        ContextItem("gene_table", "r\n" * 5_000, rank=2),
        ContextItem("taxonomy", "t", rank=3),
    ]
    ctx = assemble_context(items, ContextBudget(max_total_chars=20, max_items=1))
    review = ReviewContext(context=ctx, run_verification=RunVerification.PIPELINE_VERIFIED)
    result = Reviewer().review(claim(refs=["gene_table"]), review)
    assert result.verdict is Verdict.UNVERIFIABLE
    assert "did not examine" in result.rationale


def test_elided_evidence_is_not_assertable():
    items = [
        ContextItem("mag_table", "2 rows"),
        ContextItem("gene_table", "r\n" * 5_000),
    ]
    ctx = assemble_context(items, ContextBudget(max_total_chars=20, max_items=10))
    review = ReviewContext(context=ctx, run_verification=RunVerification.PIPELINE_VERIFIED)
    result = Reviewer().review(claim(refs=["gene_table"]), review)
    assert result.assertable_as_fact is False
    assert result.requires_hedging is True


def test_truncation_is_noted_even_when_the_claim_is_supported():
    """Elision elsewhere limits the claim without blocking it."""
    items = [
        ContextItem("mag_table", "2 rows", rank=1),
        ContextItem("gene_table", "r\n" * 5_000, rank=99),
    ]
    ctx = assemble_context(items, ContextBudget(max_total_chars=20, max_items=10))
    review = ReviewContext(context=ctx, run_verification=RunVerification.PIPELINE_VERIFIED)
    result = Reviewer().review(claim(refs=["mag_table"]), review)
    assert result.verdict is Verdict.SUPPORTED
    assert "truncated" in result.rationale


# Unreadable evidence -----------------------------------------------------


def test_unreadable_evidence_is_unverifiable_not_clean():
    review = context_for(unreadable=["sulfatase_table.tsv: unparseable"])
    result = Reviewer().review(claim(text="sulfatase table", refs=["sulfatase_table.tsv"]), review)
    assert result.verdict is Verdict.UNVERIFIABLE
    assert "not clean" in result.rationale


def test_unreadable_evidence_is_named_as_unavailable():
    review = context_for(unreadable=["sulfatase_table.tsv"])
    result = Reviewer().review(claim(text="sulfatase table", refs=["sulfatase_table.tsv"]), review)
    assert result.unavailable_evidence == ["sulfatase_table.tsv"]


def test_evidence_that_does_not_exist_is_unverifiable():
    result = Reviewer().review(claim(refs=["imaginary_table"]), context_for())
    assert result.verdict is Verdict.UNVERIFIABLE


# Interpretation ----------------------------------------------------------


def test_interpretation_is_never_supported():
    """Plausibility is not measurement."""
    result = Reviewer().review(
        claim(kind=ClaimKind.INTERPRETATION, refs=["mag_table"]), context_for()
    )
    assert result.verdict is Verdict.UNVERIFIABLE
    assert "judgement" in result.rationale


def test_interpretation_is_not_assertable_even_with_evidence():
    result = Reviewer().review(
        claim(kind=ClaimKind.INTERPRETATION, refs=["mag_table"]), context_for()
    )
    assert result.assertable_as_fact is False


# Context and non-observed evidence ---------------------------------------


def test_context_material_alone_cannot_support_a_claim():
    """A doc is a hint, not a measurement."""
    review = context_for(
        items=[ContextItem("DATA_CONTRACTS", "prose", kind=EvidenceKind.CONTEXT)]
    )
    result = Reviewer().review(claim(refs=["DATA_CONTRACTS"]), review)
    assert result.verdict is Verdict.UNSUPPORTED
    assert "neither is a measurement" in result.rationale


def test_claim_citing_no_evidence_is_unsupported():
    result = Reviewer().review(claim(refs=[]), context_for())
    assert result.verdict is Verdict.UNSUPPORTED


# Verification claims -----------------------------------------------------


@pytest.mark.parametrize(
    "state",
    [
        RunVerification.VALIDATION_FAILED,
        RunVerification.POST_GATE_DRIFT,
    ],
)
def test_validation_claim_is_contradicted_when_something_disagrees(state):
    """A validator that ran and failed positively refutes the claim."""
    review = context_for(verification=state)
    result = Reviewer().review(claim(text="this run is validated", asserts_validated=True), review)
    assert result.verdict is Verdict.CONTRADICTED
    assert state.value in result.rationale


@pytest.mark.parametrize(
    "state",
    [
        RunVerification.UNVERIFIED,
        RunVerification.REVALIDATION_NOT_SAFE,
        RunVerification.REVALIDATION_ERROR,
    ],
)
def test_validation_claim_is_barred_but_not_refuted_when_merely_absent(state):
    """Absence of a gate record is not evidence that the run is invalid."""
    review = context_for(verification=state)
    result = Reviewer().review(claim(text="this run is validated", asserts_validated=True), review)
    assert result.verdict is Verdict.UNVERIFIABLE
    assert "not evidence against" in result.rationale


@pytest.mark.parametrize(
    "state", [RunVerification.PIPELINE_VERIFIED, RunVerification.AGENT_REVALIDATED]
)
def test_validation_claim_is_supported_only_in_a_validated_state(state):
    review = context_for(verification=state)
    result = Reviewer().review(claim(text="this run is validated", asserts_validated=True), review)
    assert result.verdict is Verdict.SUPPORTED


def test_unverified_run_cannot_be_described_as_validated():
    review = context_for(verification=RunVerification.UNVERIFIED)
    result = Reviewer().review(claim(text="the gate passed", asserts_validated=True), review)
    assert result.assertable_as_fact is False


def test_post_gate_drift_cannot_be_described_as_validated():
    review = context_for(verification=RunVerification.POST_GATE_DRIFT)
    result = Reviewer().review(claim(text="the gate passed", asserts_validated=True), review)
    assert result.verdict is Verdict.CONTRADICTED


# Scope -------------------------------------------------------------------


def test_claim_about_an_out_of_scope_run_is_out_of_scope():
    review = context_for(runs=["/results/allowed"])
    result = Reviewer().review(
        claim(text="that other run is fine", run_dir="/results/other"), review
    )
    assert result.verdict is Verdict.OUT_OF_SCOPE
    assert result.assertable_as_fact is False


def test_out_of_scope_claim_is_not_resolved_on_its_merits():
    """Scope is checked before evidence, so a barred claim is never reasoned about."""
    review = context_for(runs=["/results/allowed"])
    result = Reviewer().review(
        claim(text="that other run is fine", refs=["mag_table"], run_dir="/results/other"),
        review,
    )
    assert "did not evaluate" in result.rationale or "not evaluated" in result.rationale


def test_in_scope_run_is_reviewed_normally():
    review = context_for(runs=["/results/allowed"])
    result = Reviewer().review(
        claim(text="this run is fine", run_dir="/results/allowed"), review
    )
    assert result.verdict is Verdict.SUPPORTED


# Batch -------------------------------------------------------------------


def test_review_all_preserves_order():
    claims = [
        claim(text="first", refs=["mag_table"]),
        claim(text="second", refs=["nothing"]),
        claim(text="third", refs=["gate_record"]),
    ]
    reviews = Reviewer().review_all(claims, context_for())
    assert [r.claim.text for r in reviews] == ["first", "second", "third"]


def test_assertable_filter_selects_only_definite_findings():
    reviews = Reviewer().review_all(
        [
            claim(text="supported", refs=["mag_table"]),
            claim(text="unsupported", refs=["nothing"]),
            claim(text="interpretation", kind=ClaimKind.INTERPRETATION),
        ],
        context_for(),
    )
    assertable = Reviewer().assertable_claims(reviews)
    assert [r.claim.text for r in assertable] == ["supported"]


def test_contradicted_claims_are_assertable_as_findings():
    reviews = Reviewer().review_all(
        [claim(text="validated", asserts_validated=True)],
        context_for(verification=RunVerification.POST_GATE_DRIFT),
    )
    assert Reviewer().assertable_claims(reviews)[0].verdict is Verdict.CONTRADICTED


def test_reviews_serialise_for_the_trajectory():
    data = Reviewer().review(claim(), context_for()).to_dict()
    assert data["verdict"] == "supported"
    assert data["context_completeness"] == "complete"
    assert data["claim"]["evidence_refs"] == ["mag_table"]

# Run-state authority ------------------------------------------------------


def test_agent_authored_run_state_claim_is_supported():
    """The agent's own derived state is evidence about itself."""
    review = context_for(verification=RunVerification.POST_GATE_DRIFT)
    result = Reviewer().review(
        Claim(
            "the run's verification state is POST_GATE_DRIFT",
            kind=ClaimKind.RUN_STATE,
            authority=ClaimAuthority.AGENT,
        ),
        review,
    )
    assert result.verdict is Verdict.SUPPORTED
    assert "POST_GATE_DRIFT" in result.rationale


def test_model_authored_run_state_claim_is_refused():
    """Otherwise a model could assert any state and be agreed with by construction."""
    review = context_for(verification=RunVerification.UNVERIFIED)
    result = Reviewer().review(
        Claim(
            "the run's verification state is PIPELINE_VERIFIED",
            kind=ClaimKind.RUN_STATE,
        ),
        review,
    )
    assert result.verdict is Verdict.UNVERIFIABLE
    assert result.assertable_as_fact is False


def test_model_cannot_assert_a_validated_state_as_a_run_state_claim(verified_run_state):
    review = context_for(verification=verified_run_state)
    result = Reviewer().review(
        Claim("the run is fully validated", kind=ClaimKind.RUN_STATE), review
    )
    assert result.assertable_as_fact is False
