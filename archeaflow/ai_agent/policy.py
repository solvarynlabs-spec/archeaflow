"""Policy and permission layer.

The agent is read-only by construction, and this module is where that becomes
enforceable rather than aspirational. Three rules, each enforced by refusing
before any work happens:

**Scope confinement.** Every path must resolve inside a granted root. The check
runs *before* the path is touched, so a directory the agent was not granted
never has its existence or contents disclosed — including in error messages.

**Tool allow-listing.** Only the tools registered here may be called. The
absence of a tool is itself the policy: V1 registers exactly two, and there is
no generic "execute" or "shell" entry that a caller could reach for.

**No shell construction.** ``verify_existing_run`` is the only operation that
spawns a process, and it builds a fixed argv list. ``shell=False`` throughout,
no string interpolation into a command line, no environment injection.

Run directories are treated as untrusted input, because that is what they are:
canonical table contents are data that a third-party tool wrote, and per the
agent book's threat model, content an agent reads is an injection surface. The
agent has no execution authority, so the blast radius is disclosure rather than
mutation — but disclosure still matters, which is why tool results are marked as
data and never as instructions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .errors import PolicyError, ScopeViolation, ToolNotPermitted


class ToolName(str, Enum):
    """The only tools V1 exposes."""

    GET_RUN_EVIDENCE = "get_run_evidence"
    VERIFY_EXISTING_RUN = "verify_existing_run"


@dataclass(frozen=True)
class Scope:
    """The directories an agent invocation may read.

    Symlinks are resolved on both sides before comparison, so a symlink
    planted inside a granted root cannot be used to read outside it.
    """

    roots: List[Path]
    label: Optional[str] = None

    def __post_init__(self) -> None:
        if not self.roots:
            raise PolicyError("a scope must grant at least one root")

    def resolve_roots(self) -> List[Path]:
        resolved = []
        for root in self.roots:
            try:
                resolved.append(Path(root).resolve())
            except OSError as exc:  # pragma: no cover - resolve is tolerant
                raise PolicyError(f"cannot resolve scope root {root} ({exc})") from exc
        return resolved

    def contains(self, candidate: Path) -> bool:
        """True when ``candidate`` resolves inside a granted root."""
        try:
            target = Path(candidate).resolve()
        except OSError:
            return False
        for root in self.resolve_roots():
            if target == root or root in target.parents:
                return True
        return False

    def require(self, candidate: Path) -> Path:
        """Return the resolved path, or refuse.

        Raises:
            ScopeViolation: if the path is outside every granted root.
        """
        target = Path(candidate)
        if not self.contains(target):
            label = f" ({self.label})" if self.label else ""
            raise ScopeViolation(
                f"{target} is outside the permitted scope{label}; the path was "
                f"not read and its existence was not disclosed"
            )
        return target.resolve()


@dataclass(frozen=True)
class PolicyDecision:
    """An allow or refuse, recorded in the trajectory."""

    permitted: bool
    tool: str
    reason: str
    target: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "permitted": self.permitted,
            "tool": self.tool,
            "reason": self.reason,
            "target": self.target,
        }


@dataclass
class Policy:
    """Enforces scope confinement and tool allow-listing.

    The registry maps tool names to callables. A tool that is not registered
    cannot be invoked, so widening V1's authority is a visible code change
    rather than a runtime flag.
    """

    scope: Scope
    registry: Dict[str, Callable[..., Any]] = field(default_factory=dict)

    def register(self, name: str, fn: Callable[..., Any]) -> None:
        if name in self.registry:
            raise PolicyError(f"tool {name!r} is already registered")
        self.registry[name] = fn

    def permitted_tools(self) -> List[str]:
        return sorted(self.registry)

    def check_tool(self, name: str) -> PolicyDecision:
        if name not in self.registry:
            return PolicyDecision(
                permitted=False,
                tool=name,
                reason=(
                    f"tool {name!r} is not exposed by V1 policy; permitted "
                    f"tools are {self.permitted_tools()}"
                ),
            )
        return PolicyDecision(
            permitted=True, tool=name, reason="tool is registered in V1 policy"
        )

    def check_path(self, candidate: Path) -> PolicyDecision:
        target = str(candidate)
        if self.scope.contains(candidate):
            return PolicyDecision(
                permitted=True,
                tool="scope",
                reason="path resolves inside the granted scope",
                target=target,
            )
        return PolicyDecision(
            permitted=False,
            tool="scope",
            reason="path resolves outside the granted scope; it was not read",
            target=target,
        )

    def require_path(self, candidate: Path) -> Path:
        """Resolve and authorise a path, or raise."""
        decision = self.check_path(candidate)
        if not decision.permitted:
            raise ScopeViolation(decision.reason)
        return self.scope.require(candidate)

    def require_tool(self, name: str) -> Callable[..., Any]:
        """Look up a tool, or raise."""
        decision = self.check_tool(name)
        if not decision.permitted:
            raise ToolNotPermitted(decision.reason)
        return self.registry[name]

    def call(self, name: str, /, **kwargs: Any) -> Any:
        """Authorise and invoke a registered tool.

        Path arguments are resolved through the scope before dispatch, so the
        tool itself cannot be handed an out-of-scope path.
        """
        fn = self.require_tool(name)
        for key in ("run_dir",):
            if key in kwargs and kwargs[key] is not None:
                kwargs[key] = self.require_path(Path(kwargs[key]))
        return fn(**kwargs)


def default_policy(repository_root: Path, *, results_root: Path) -> Policy:
    """A V1 policy granting the repository and a results tree.

    Two roots because the validator lives in the repository while the data
    being inspected lives outside it — a real results directory is not
    necessarily a subdirectory of the checkout.
    """
    policy = Policy(scope=Scope(roots=[repository_root, results_root], label="v1"))
    policy.register("get_run_evidence", _lazy("ai_agent.evidence", "get_run_evidence"))
    policy.register("verify_existing_run", _lazy("ai_agent.verify", "verify_existing_run"))
    return policy


def _lazy(module_name: str, attribute: str) -> Callable[..., Any]:
    """Defer an import so constructing a policy has no side effects."""

    def call(*args: Any, **kwargs: Any) -> Any:
        import importlib

        module = importlib.import_module(module_name)
        return getattr(module, attribute)(*args, **kwargs)

    call.__name__ = attribute
    return call


__all__ = ["ToolName", "Scope", "PolicyDecision", "Policy", "default_policy"]