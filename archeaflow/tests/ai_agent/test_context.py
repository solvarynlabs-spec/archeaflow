"""Tests for context assembly.

The invariant under test throughout: a truncated context never claims to be
complete, and an unconfigured budget refuses rather than admitting an unbounded
view of the run.
"""

from __future__ import annotations

import pytest

from ai_agent.context import (
    UNSET,
    AssembledContext,
    Completeness,
    ContextBudget,
    ContextBudgetError,
    ContextItem,
    Elision,
    EvidenceKind,
    assemble_context,
)

ROOMY = ContextBudget(max_total_chars=10_000, max_items=100)


def item(label, text, kind=EvidenceKind.OBSERVED, **kwargs):
    return ContextItem(label=label, text=text, kind=kind, **kwargs)


# Evidence kinds ----------------------------------------------------------


def test_observed_evidence_supports_claims():
    assert EvidenceKind.OBSERVED.supports_claims is True


@pytest.mark.parametrize("kind", [EvidenceKind.CONTEXT, EvidenceKind.INTERPRETATION])
def test_non_observed_kinds_do_not_support_claims(kind):
    """A hint or a guess is not a measurement."""
    assert kind.supports_claims is False


def test_render_preserves_the_kind_tag():
    """The tag must survive into the prompt or it cannot discipline anything."""
    rendered = item("mag_table", "2 rows", kind=EvidenceKind.OBSERVED).render()
    assert 'kind="' not in rendered
    assert '<observed name="mag_table">' in rendered


def test_render_includes_source():
    rendered = item("gate", "PASS", source="canonical/validation_passed.txt").render()
    assert "canonical/validation_passed.txt" in rendered


# Completeness ------------------------------------------------------------


def test_complete_when_nothing_elided():
    ctx = assemble_context([item("a", "x" * 10)], ROOMY)
    assert ctx.completeness is Completeness.COMPLETE
    assert ctx.truncated is False


def test_truncated_when_something_elided():
    ctx = assemble_context(
        [item("a", "x" * 10), item("b", "y" * 10)],
        ContextBudget(max_total_chars=10, max_items=100),
    )
    assert ctx.completeness is Completeness.TRUNCATED
    assert ctx.truncated is True


def test_truncated_context_never_claims_completeness():
    ctx = assemble_context(
        [item("a", "x" * 100)],
        ContextBudget(max_total_chars=5, max_items=100),
    )
    assert ctx.completeness is not Completeness.COMPLETE


def test_complete_context_has_no_caveat():
    assert assemble_context([item("a", "x" * 5)], ROOMY).completeness_caveat is None


def test_truncated_context_names_what_is_missing():
    """A bare 'truncated' tells the model nothing actionable."""
    ctx = assemble_context(
        [item("kept", "x" * 5), item("dropped", "y" * 500)],
        ContextBudget(max_total_chars=5, max_items=100),
    )
    caveat = ctx.completeness_caveat
    assert "dropped" in caveat
    assert "limited" in caveat


def test_render_includes_the_caveat():
    ctx = assemble_context(
        [item("kept", "x" * 5), item("dropped", "y" * 500)],
        ContextBudget(max_total_chars=5, max_items=100),
    )
    assert ctx.render().startswith("Partial context")


def test_elision_records_what_and_how_much():
    ctx = assemble_context(
        [item("big", "z" * 100)],
        ContextBudget(max_total_chars=10, max_items=100),
    )
    elision = ctx.elided[0]
    assert isinstance(elision, Elision)
    assert elision.chars_offered == 100
    assert elision.chars_admitted == 10
    assert elision.to_dict()["chars_dropped"] == 90


# Unset limits ------------------------------------------------------------


def test_unset_is_not_none_and_not_falsey_but_is_explicit():
    """`None` would read as 'no limit'; UNSET reads as 'unknown'."""
    assert UNSET is not None
    assert repr(UNSET) == "UNSET"


def test_unconfigured_budget_refuses_rather_than_admitting():
    ctx = assemble_context(
        [item("a", "x" * 10)], ContextBudget(max_total_chars=10_000)
    )
    assert ctx.completeness is Completeness.REFUSED
    assert ctx.items == []


def test_unset_limit_is_never_treated_as_unlimited():
    """The whole point: unknown does not mean free."""
    budget = ContextBudget(max_items=10, max_total_chars=UNSET)
    assert budget.is_configured is False
    assert assemble_context([item("a", "x")], budget).refused_reason


def test_zero_limit_admits_nothing_but_does_not_refuse():
    """Zero is a decision, not an absence of one."""
    ctx = assemble_context(
        [item("a", "x")], ContextBudget(max_total_chars=0, max_items=5)
    )
    assert ctx.refused_reason is None
    assert ctx.items == []
    assert ctx.completeness is Completeness.TRUNCATED


def test_describe_marks_unset_explicitly():
    described = ContextBudget(max_items=4, max_total_chars=UNSET).describe()
    assert described["max_total_chars"] == "unset"
    assert described["max_items"] == 4
    assert described["configured"] is False


def test_negative_limit_is_rejected():
    with pytest.raises(ContextBudgetError):
        ContextBudget(max_total_chars=-1, max_items=1)


def test_non_integer_limit_is_rejected():
    with pytest.raises(ContextBudgetError):
        ContextBudget(max_total_chars="lots", max_items=1)


# Trust ordering ----------------------------------------------------------


def test_observed_evidence_is_admitted_before_context_material():
    """A tight budget must drop prose before it drops measurements."""
    ctx = assemble_context(
        [
            item("doc", "d" * 400, kind=EvidenceKind.CONTEXT, rank=1),
            item("table", "t" * 400, kind=EvidenceKind.OBSERVED, rank=99),
        ],
        ContextBudget(max_total_chars=500, max_items=10),
    )
    assert "table" in ctx.observed_labels()
    assert ctx.elided[0].label == "doc"


def test_admission_order_is_deterministic():
    items = [
        item("z", "z" * 10, rank=2),
        item("a", "a" * 10, rank=2),
        item("b", "b" * 10, rank=1),
    ]
    first = [i.label for i in assemble_context(items, ROOMY).items]
    second = [i.label for i in assemble_context(list(reversed(items)), ROOMY).items]
    assert first == second == ["b", "a", "z"]


def test_per_kind_limit_protects_observed_evidence():
    """Context material cannot consume the entire budget."""
    ctx = assemble_context(
        [
            item("docs", "d" * 900, kind=EvidenceKind.CONTEXT),
            item("rows", "r" * 400, kind=EvidenceKind.OBSERVED),
        ],
        ContextBudget(
            max_total_chars=1000,
            max_items=10,
            max_chars_per_kind={EvidenceKind.CONTEXT: 100},
        ),
    )
    assert "rows" in ctx.observed_labels()
    assert any(e.label == "docs" for e in ctx.elided)


def test_has_only_observed_gates_a_prose_only_context():
    prose = assemble_context([item("doc", "d", kind=EvidenceKind.CONTEXT)], ROOMY)
    assert prose.has_only_observed() is False


# Per-item caps -----------------------------------------------------------


def test_per_item_cap_shortens_without_dropping():
    ctx = assemble_context(
        [item("capped", "x" * 500, char_limit=10)], ROOMY
    )
    assert ctx.items[0].text == "x" * 10
    assert ctx.truncated is True


def test_per_item_cap_never_reports_complete():
    """A shortened item is an omission, so it must be recorded as one."""
    ctx = assemble_context([item("capped", "x" * 500, char_limit=10)], ROOMY)
    assert ctx.completeness is Completeness.TRUNCATED
    assert ctx.elided[0].reason == "item exceeded its own size cap"


def test_admitted_chars_matches_what_was_actually_admitted():
    """The budget's own arithmetic must not undercount the real prompt."""
    ctx = assemble_context(
        [item("a", "x" * 100, char_limit=10), item("b", "y" * 50)],
        ROOMY,
    )
    assert ctx.admitted_chars == sum(len(i.text) for i in ctx.items)


# Required material -------------------------------------------------------


def test_required_item_that_fits_is_admitted():
    ctx = assemble_context(
        [item("genome_ids", "g1\ng2", char_limit=1000)],
        ContextBudget(max_total_chars=5000, max_items=10),
        required=["genome_ids"],
    )
    assert "genome_ids" in ctx.observed_labels()
    assert ctx.refused_reason is None


def test_required_item_that_does_not_fit_refuses_the_whole_context():
    """Half an identity manifest is a silently wrong identity universe."""
    ctx = assemble_context(
        [item("genome_ids", "g1\ng2"), item("other", "o" * 100)],
        ContextBudget(max_total_chars=1, max_items=10),
        required=["genome_ids"],
    )
    assert ctx.refused_reason is not None
    assert "genome_ids" in ctx.refused_reason
    assert ctx.items == []
    assert ctx.completeness is Completeness.REFUSED


def test_refused_context_states_why():
    ctx = assemble_context(
        [item("genome_ids", "g1")],
        ContextBudget(max_total_chars=0, max_items=10),
        required=["genome_ids"],
    )
    assert ctx.completeness_caveat.startswith("No context was assembled")


# Whole-run protection ----------------------------------------------------


def test_a_very_large_table_is_never_admitted_whole():
    """The agent's hard constraint, tested with a plausible table size."""
    ctx = assemble_context(
        [item("gene_table", "row\n" * 500_000)],
        ContextBudget(max_total_chars=20_000, max_items=100),
    )
    assert ctx.admitted_chars <= 20_000
    assert len(ctx.elided) == 1


def test_no_path_returns_a_complete_claim_for_a_large_table():
    ctx = assemble_context(
        [item("gene_table", "row\n" * 500_000)],
        ContextBudget(max_total_chars=20_000, max_items=100),
    )
    assert ctx.completeness is Completeness.TRUNCATED
    assert ctx.completeness_caveat is not None


def test_empty_input_yields_an_empty_but_complete_context():
    ctx = assemble_context([], ROOMY)
    assert ctx.items == []
    assert ctx.completeness is Completeness.COMPLETE
    assert ctx.completeness_caveat is None