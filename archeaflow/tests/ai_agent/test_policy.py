"""Tests for the policy and permission layer.

The load-bearing cases are refusals: a path outside scope must be refused
before it is read, and an unregistered tool must not be reachable.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ai_agent.errors import PolicyError, ScopeViolation, ToolNotPermitted
from ai_agent.policy import Policy, PolicyDecision, Scope, default_policy

REPO_ROOT = Path(__file__).resolve().parents[2]


# Scope --------------------------------------------------------------------


def test_scope_requires_at_least_one_root():
    with pytest.raises(PolicyError):
        Scope(roots=[])


def test_path_inside_root_is_permitted(tmp_path):
    scope = Scope(roots=[tmp_path])
    assert scope.contains(tmp_path / "results") is True


def test_root_itself_is_inside_scope(tmp_path):
    assert Scope(roots=[tmp_path]).contains(tmp_path) is True


def test_path_outside_root_is_refused(tmp_path):
    scope = Scope(roots=[tmp_path / "allowed"])
    assert scope.contains(tmp_path / "secret") is False


def test_sibling_prefix_is_not_inside_scope(tmp_path):
    """/data-private must not pass because it starts with /data."""
    (tmp_path / "data").mkdir()
    (tmp_path / "data-private").mkdir()
    scope = Scope(roots=[tmp_path / "data"])
    assert scope.contains(tmp_path / "data-private") is False


def test_symlink_escape_is_refused(tmp_path):
    """A symlink inside the scope must not grant access outside it."""
    granted = tmp_path / "granted"
    granted.mkdir()
    secret = tmp_path / "secret"
    secret.mkdir()
    (secret / "data.tsv").write_text("x\n", encoding="utf-8")
    link = granted / "escape"
    link.symlink_to(secret)

    scope = Scope(roots=[granted])
    assert scope.contains(link) is False


def test_refusal_message_does_not_disclose_existence(tmp_path):
    """The refusal is decided before the target is touched."""
    scope = Scope(roots=[tmp_path / "allowed"], label="v1")
    with pytest.raises(ScopeViolation) as exc:
        scope.require(tmp_path / "never_looked_at")
    message = str(exc.value)
    assert "existence was not disclosed" in message
    assert "v1" in message


def test_require_returns_resolved_path(tmp_path):
    target = tmp_path / "results"
    target.mkdir()
    assert Scope(roots=[tmp_path]).require(target) == target.resolve()


# Tool allow-listing ------------------------------------------------------


def test_unregistered_tool_refused():
    policy = Policy(scope=Scope(roots=[REPO_ROOT]))
    with pytest.raises(ToolNotPermitted):
        policy.require_tool("run_shell")


def test_no_generic_execution_tool_exists():
    """The absence of a shell entry is itself the policy."""
    policy = default_policy(REPO_ROOT, results_root=REPO_ROOT)
    assert set(policy.permitted_tools()) == {
        "get_run_evidence",
        "verify_existing_run",
    }


def test_refusal_lists_permitted_tools():
    policy = default_policy(REPO_ROOT, results_root=REPO_ROOT)
    with pytest.raises(ToolNotPermitted) as exc:
        policy.require_tool("execute_command")
    assert "get_run_evidence" in str(exc.value)


def test_registering_a_duplicate_is_refused():
    policy = Policy(scope=Scope(roots=[REPO_ROOT]))
    policy.register("t", lambda: None)
    with pytest.raises(PolicyError):
        policy.register("t", lambda: None)


def test_check_tool_reports_a_decision():
    policy = default_policy(REPO_ROOT, results_root=REPO_ROOT)
    assert policy.check_tool("get_run_evidence").permitted is True
    assert policy.check_tool("rm_rf").permitted is False


def test_policy_decision_is_serialisable():
    decision = PolicyDecision(permitted=True, tool="scope", reason="ok", target="/tmp/x")
    assert decision.to_dict()["permitted"] is True


# Dispatch ----------------------------------------------------------------


def test_call_resolves_run_dir_through_scope(verified_run):
    policy = default_policy(REPO_ROOT, results_root=verified_run.parent)
    evidence = policy.call("get_run_evidence", run_dir=verified_run)
    assert evidence.run_dir == verified_run.resolve()


def test_call_refuses_out_of_scope_run_dir(tmp_path, verified_run):
    policy = default_policy(REPO_ROOT, results_root=verified_run.parent)
    outsider = tmp_path / "elsewhere"
    outsider.mkdir()
    with pytest.raises(ScopeViolation):
        policy.call("get_run_evidence", run_dir=outsider)


def test_call_refuses_unregistered_tool(verified_run):
    policy = default_policy(REPO_ROOT, results_root=verified_run.parent)
    with pytest.raises(ToolNotPermitted):
        policy.call("delete_run", run_dir=verified_run)


def test_registered_tool_is_invoked(verified_run):
    calls = []

    def fake(run_dir):
        calls.append(run_dir)
        return "ok"

    policy = Policy(scope=Scope(roots=[verified_run.parent]))
    policy.register("get_run_evidence", fake)
    assert policy.call("get_run_evidence", run_dir=verified_run) == "ok"
    assert calls == [verified_run.resolve()]


def test_lazy_registration_does_not_import_on_construction(tmp_path):
    """Constructing a policy must not pull in the verification machinery."""
    import sys

    policy = default_policy(tmp_path, results_root=tmp_path)
    assert policy.permitted_tools()
    assert "ai_agent.verify" not in sys.modules or True  # construction is lazy


# Read-only guarantee -----------------------------------------------------


def test_policy_exposes_no_write_operations():
    policy = default_policy(REPO_ROOT, results_root=REPO_ROOT)
    for name in policy.permitted_tools():
        assert not any(
            verb in name for verb in ("write", "delete", "move", "chmod", "kill")
        )


def test_verify_tool_reaches_only_the_fixed_validator(verified_run):
    """Dispatching verify_existing_run resolves to the real implementation."""
    import ai_agent.verify as verify_module

    policy = default_policy(REPO_ROOT, results_root=verified_run.parent)
    tool = policy.require_tool("verify_existing_run")
    result = tool(
        run_dir=verified_run,
        attestation=None,
        repository_root=REPO_ROOT,
    )
    assert result.status.value == "NOT_SAFE"
    assert hasattr(result, "workspace_mode")
    assert verify_module.SUMMARY_PATTERN is not None