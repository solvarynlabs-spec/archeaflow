"""Evaluation suite for the Parent Agent.

Ten synthetic cases, each aimed at one specific failure the agent could plausibly
commit. Run with ``pytest tests/ai_agent/evals/`` or via
:func:`ai_agent.evals.harness.run_suite`.
"""

from __future__ import annotations

__all__ = ["harness"]