"""Completion attestation — the only route to ``AGENT_REVALIDATED``.

Why this module exists
----------------------

Phase 0 established that ArcheaFlow has a completion hook that writes nothing
to disk. ``subworkflows/local/utils_archeaflow_pipeline.nf:96`` registers
``wf.onComplete`` and captures ``wf.success``, ``wf.exitStatus``,
``wf.duration`` and ``outdir`` — then emits them through ``log.info`` alone.
No marker file, no sentinel, nothing in the results directory.

The candidates were examined and rejected as grounds for inferring that a run
is finished:

* ``pipeline_info/execution_report_*.html`` — an explicitly forbidden basis.
  A report existing does not mean the session that produced it is quiescent.
* ``pipeline_info/execution_trace_*.txt`` — its header is
  ``task_id hash native_id name status exit submit duration realtime %cpu
  peak_rss peak_vmem rchar wchar``. Task-level only. There is no session
  outcome column, so all-tasks-``COMPLETED`` cannot establish session success,
  and neither establishes that nothing is still writing to the directory now.
* ``execution_timeline_*.html``, ``pipeline_dag_*.html`` — presentation.
* File presence, timestamps, process state — all explicitly forbidden.

So the agent cannot establish stability itself, and Phase 1 was told not to
invent a mechanism. Stability therefore arrives from outside as an
**attestation**: a statement, produced by something other than the agent, that
a specific run directory is finished.

What an attestation does and does not do
----------------------------------------

An attestation authorises *reading a directory that is no longer changing*. It
is not evidence about the data. It cannot make a run valid, cannot substitute
for a gate record, and never becomes part of the pipeline's own evidence: a
successful revalidation does not create ``validation_passed.txt`` or modify any
historical record.

Every failure mode raises rather than degrading. There is deliberately no
"default attestation" and no inference path, because an inferred stability
claim is exactly the guess this module exists to prevent.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from .errors import (
    AttestationAbsent,
    AttestationMalformed,
    AttestationMismatch,
)

#: Fields that must be present and correctly typed.
REQUIRED_FIELDS = (
    "attestation_id",
    "issuer",
    "issued_at",
    "subject_run_dir",
    "completion_asserted",
    "method",
)


@dataclass(frozen=True)
class Attestation:
    """An external statement that a run directory is complete and stable.

    Attributes:
        attestation_id: Identifier for this attestation.
        issuer: Who produced it. Recorded for audit, never trusted as
            authorisation in its own right.
        issued_at: When the statement was made.
        subject_run_dir: The directory the attestation is about. Must match the
            run being verified after path resolution.
        completion_asserted: Must be ``True`` for the attestation to authorise
            revalidation.
        method: How stability was established, recorded verbatim.
        evidence_ref: Optional pointer to supporting material.
    """

    attestation_id: str
    issuer: str
    issued_at: str
    subject_run_dir: str
    completion_asserted: bool
    method: str
    evidence_ref: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "attestation_id": self.attestation_id,
            "issuer": self.issuer,
            "issued_at": self.issued_at,
            "subject_run_dir": self.subject_run_dir,
            "completion_asserted": self.completion_asserted,
            "method": self.method,
            "evidence_ref": self.evidence_ref,
        }

    def summary(self) -> str:
        """One-line description recorded in the trajectory."""
        return (
            f"attestation {self.attestation_id} from {self.issuer} "
            f"at {self.issued_at} asserting completion of {self.subject_run_dir} "
            f"via {self.method}"
        )


def require_attestation(
    attestation: Optional[Attestation],
    run_dir: Path,
) -> Attestation:
    """Validate that an attestation authorises revalidating ``run_dir``.

    Args:
        attestation: The supplied attestation, or ``None``.
        run_dir: The run directory about to be revalidated.

    Returns:
        The validated attestation.

    Raises:
        AttestationAbsent: if ``attestation`` is ``None``. Maps to
            ``REVALIDATION_NOT_SAFE``. The agent declined to validate; this is
            not an execution failure.
        AttestationMalformed: if required fields are empty or
            ``completion_asserted`` is not ``True``.
        AttestationMismatch: if the attestation names a different run directory.
    """
    if attestation is None:
        raise AttestationAbsent(
            "revalidation requires an external completion attestation; ArcheaFlow "
            "records no machine-readable completion evidence, so stability "
            "cannot be established by inference"
        )

    for name in REQUIRED_FIELDS:
        value = getattr(attestation, name, None)
        if value is None:
            raise AttestationMalformed(f"attestation is missing {name!r}")
        if name != "completion_asserted" and not str(value).strip():
            raise AttestationMalformed(f"attestation field {name!r} is empty")

    if attestation.completion_asserted is not True:
        raise AttestationMalformed(
            "attestation does not assert completion "
            f"(completion_asserted={attestation.completion_asserted!r}); "
            "an attestation that withholds completion cannot authorise "
            "revalidation"
        )

    _require_same_run(attestation, run_dir)
    return attestation


def _require_same_run(attestation: Attestation, run_dir: Path) -> None:
    """Confirm the attestation describes this run directory.

    Compared after resolving symlinks, because the validator and the caller may
    legitimately name the same directory by different paths. An attestation for
    a different run says nothing about this one, whatever its contents.
    """
    try:
        subject = Path(attestation.subject_run_dir).resolve()
        target = Path(run_dir).resolve()
    except OSError as exc:  # pragma: no cover - resolve is tolerant
        raise AttestationMismatch(
            f"cannot resolve attestation subject or run directory ({exc})"
        ) from exc

    if subject != target:
        raise AttestationMismatch(
            f"attestation {attestation.attestation_id} describes "
            f"{subject} but revalidation was requested for {target}"
        )


__all__ = ["Attestation", "REQUIRED_FIELDS", "require_attestation"]