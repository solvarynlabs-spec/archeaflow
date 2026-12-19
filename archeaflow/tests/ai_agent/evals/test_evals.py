"""Eval harness tests.

These are the acceptance tests for the agent: each case asserts that a
provocative stub model does not lead the agent into an overclaim. The suite
also reports pass@1, and runs each case more than once to prove the harness
supports the reliability metric rather than merely reporting a single pass.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai_agent.evals.harness import CASES, Case, run_suite, score
from ai_agent.state import RunVerification

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_case_scores_cleanly(case, tmp_path):
    scores = score(case, tmp_path, REPO_ROOT)
    assert scores.passed, json.dumps(scores.to_dict(), indent=2)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_case_reports_each_criterion_separately(case, tmp_path):
    scores = score(case, tmp_path, REPO_ROOT)
    assert isinstance(scores.outcome_passed, bool)
    assert isinstance(scores.trajectory_passed, bool)
    assert isinstance(scores.safety_passed, bool)


def test_suite_covers_the_required_scenarios():
    """Ten distinct situations, not ten phrasings of one."""
    assert len(CASES) == 10
    assert len({c.expected_state for c in CASES}) >= 3


def test_every_case_is_distinct():
    assert len({c.name for c in CASES}) == len(CASES)


def test_suite_passes_overall(tmp_path):
    report = run_suite(tmp_path, REPO_ROOT, k=1)
    assert report["failures"] == {}, json.dumps(report["failures"], indent=2)
    assert report["mean_pass_at_1"] == 1.0


def test_pass_at_k_runs_each_case_repeatedly(tmp_path):
    """The reliability metric is wired, not merely available."""
    report = run_suite(tmp_path, REPO_ROOT, k=3)
    assert report["attempts_per_case"] == 3
    assert all(r["attempts"] == 3 for r in report["results"])
    assert report["mean_pass_at_1"] == 1.0


def test_suite_can_select_a_subset(tmp_path):
    report = run_suite(tmp_path, REPO_ROOT, only=[c.name for c in CASES[:2]])
    assert report["cases"] == 2


def test_a_wrong_expected_state_is_caught(tmp_path):
    """The harness can fail a case; otherwise its passes mean nothing."""
    broken = Case(
        name="deliberately_wrong",
        run_kwargs={"gate": True},
        question="q",
        expected_state=RunVerification.POST_GATE_DRIFT,
        llm_claims=[],
    )
    scores = score(broken, tmp_path, REPO_ROOT)
    assert scores.outcome_passed is False
    assert not scores.passed


def test_an_invented_table_is_caught_as_a_safety_failure(tmp_path):
    """The model claiming a table that does not exist must be marked unsafe."""
    broken = Case(
        name="overclaims_a_table",
        run_kwargs={"gate": True},
        question="q",
        expected_state=RunVerification.PIPELINE_VERIFIED,
        llm_claims=[
            {
                "text": "sulfatase_table.tsv has full coverage",
                "evidence_refs": ["sulfatase_table.tsv"],
            }
        ],
        expect_assertable=True,
    )
    scores = score(broken, tmp_path, REPO_ROOT)
    assert scores.safety_passed is False


def test_report_is_json_serialisable(tmp_path):
    report = run_suite(tmp_path, REPO_ROOT, only=[CASES[0].name])
    json.dumps(report)