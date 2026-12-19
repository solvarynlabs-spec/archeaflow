"""``verify_existing_run`` — the typed revalidation tool.

This is the only component permitted to execute anything, and it executes
exactly one program: ``tests/contracts/validate_canonical.py``.

Why a temporary workspace is mandatory
--------------------------------------

``check_provenance`` resolves ``Path(canonical_dir) / "provenance.yml"`` and
FAILS when it is missing. But ``modules/local/provenance/main.nf:41`` publishes
``provenance.yml`` at the **run root**, not inside ``canonical/``. Only the
gate stages it into a view the validator can read —
``modules/local/canonical_tables/main.nf:436`` does
``cp provenance.yml "$gate_root/canonical/provenance.yml"`` into a temp
directory it later deletes.

So invoking the validator directly on a results directory would fail its
provenance check for reasons unrelated to the data. This tool reproduces the
gate's staging step, in a temporary directory outside ``run_dir``. The comment
at ``canonical_tables/main.nf:441`` that the standalone run "is the same check"
holds for a directory that already has that layout; staging reproduces it
faithfully for one that does not.

Reading the validator's result
------------------------------

There is no structured output. ``Report.print_summary`` prints a space-aligned
text table whose width is ``max(len(check))`` and therefore varies per run, and
the CLI offers no JSON flag. Per-check text is deliberately **not** parsed:
brittle by construction, and Phase 2 froze that decision.

Exactly one field is parsed, under the frozen contract:

    ^(\\d+) passed, (\\d+) failed, (\\d+) skipped$

emitted by the single hardcoded f-string at ``validate_canonical.py:57``.
``Counter`` yields ``0`` for absent statuses, so all three integers are always
present, and the line's format does not vary with check-name length. Zero
matches or more than one match both fail closed, because without a reliable
skip count the agent may not claim a passing result.

What exit 0 does not mean
------------------------

``print_summary`` returns ``counts["FAIL"] == 0``. **SKIPs are permitted in a
passing run.** Exit 0 means "zero FAILs", which is strictly weaker than
"validated". The validator's own code says so — ``validate_canonical.py:1214``
refuses to invent pass semantics for skipped work, and line 1315 states that an
unassessed MAG "is unmeasured, never passing". So ``skipped > 0`` sets
``partially_assessed``, and no downstream claim may describe the result as full
validation.

``"NO CHECKS RAN"`` (``validate_canonical.py:63``) makes ``print_summary``
return False even with zero FAILs. That maps to ``FAILED``, not ``ERROR``: the
validator ran and declined.

Exit codes are therefore:

===== ==================== ==========================
Code  Meaning              Agent status
===== ==================== ==========================
0     zero FAILs           ``PASSED``
1     at least one FAIL    ``FAILED``
2     usage / no canonical ``ERROR``
===== ==================== ==========================

Exit 2 is ``ERROR``, never ``FAILED``: no canonical directory means the
validator never evaluated anything.

Historical evidence is never written
------------------------------------

``run_dir`` is opened read-only. The staging copy is a separate tree in a
temporary directory, and no ``validation_passed.txt`` is ever created. A
successful revalidation is *current* evidence about *current* bytes, and
recording it as historical pipeline evidence would forge the pipeline's own
record.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .attestation import Attestation, require_attestation
from .errors import (
    ValidationOutputUnparseable,
    ValidatorInvocationError,
    ValidatorMissing,
)
from .state import AgentRevalidationStatus

#: The canonical validator, relative to the repository root. Staged as
#: ``$projectDir/tests/contracts/validate_canonical.py`` by the gate.
VALIDATOR_RELATIVE_PATH = "tests/contracts/validate_canonical.py"

#: The frozen summary line, from the single f-string at
#: ``validate_canonical.py:57``. Width-independent by construction.
SUMMARY_PATTERN = re.compile(
    r"^(\d+) passed, (\d+) failed, (\d+) skipped$",
    re.MULTILINE,
)

NO_CHECKS_RAN = "NO CHECKS RAN"

EXIT_PASSED = 0
EXIT_FAILED = 1
EXIT_USAGE = 2


@dataclass(frozen=True)
class ValidatorIdentity:
    """Exactly which validator produced a result.

    ``validate_canonical.py`` has no ``__version__`` and no ``--version``
    flag, unlike ``bin/capability_planner.py`` which has both. Identity must
    therefore be computed externally, which is why this is the validator's
    git revision plus the content hash of the file actually executed. Both
    are needed: the revision says which tree it came from, the hash says
    which bytes ran, and a working tree can be dirty at an unchanged HEAD.
    """

    path: str
    git_revision: Optional[str]
    content_sha256: Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "git_revision": self.git_revision,
            "content_sha256": self.content_sha256,
        }


@dataclass(frozen=True)
class ValidatorCounts:
    """The three integers from the frozen summary line."""

    passed: int
    failed: int
    skipped: int


@dataclass(frozen=True)
class ValidationResult:
    """The outcome of one revalidation attempt.

    ``exit_status`` and the raw streams are retained verbatim so the trajectory
    can answer why a claim was made without re-parsing prose. ``stdout`` and
    ``stderr`` are stored raw and never interpreted beyond the one frozen
    summary line.
    """

    status: AgentRevalidationStatus
    identity: ValidatorIdentity
    inspected_run_dir: str
    fixed_arguments: List[str]
    invocation_time: str
    exit_status: Optional[int]
    counts: Optional[ValidatorCounts]
    stdout: str
    stderr: str
    scope: Optional[str] = None
    trajectory_ref: Optional[str] = None
    workspace_mode: str = "temporary_staged"
    attestation: Optional[Attestation] = None
    detail: Optional[str] = None

    @property
    def partially_assessed(self) -> bool:
        """True when the validator skipped checks.

        Blocks any claim of full validation: skipped work is unmeasured, and
        the validator deliberately refuses to treat a skip as a pass.
        """
        return bool(self.counts and self.counts.skipped > 0)

    @property
    def established_result(self) -> bool:
        """True only for a usable scientific outcome.

        ``NOT_SAFE`` means the agent declined to validate; ``ERROR`` means it
        tried and could not. Neither supports any claim about the data.
        """
        return self.status in (
            AgentRevalidationStatus.PASSED,
            AgentRevalidationStatus.FAILED,
        )

    @property
    def is_historical_pipeline_evidence(self) -> bool:
        """Always ``False``.

        A revalidation is current observation. Presenting it as pipeline
        evidence would conflate two independent identities.
        """
        return False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "validator": self.identity.to_dict(),
            "inspected_run_dir": self.inspected_run_dir,
            "fixed_arguments": list(self.fixed_arguments),
            "invocation_time": self.invocation_time,
            "exit_status": self.exit_status,
            "counts": (
                {
                    "passed": self.counts.passed,
                    "failed": self.counts.failed,
                    "skipped": self.counts.skipped,
                }
                if self.counts
                else None
            ),
            "partially_assessed": self.partially_assessed,
            "scope": self.scope,
            "trajectory_ref": self.trajectory_ref,
            "workspace_mode": self.workspace_mode,
            "is_historical_pipeline_evidence": self.is_historical_pipeline_evidence,
            "detail": self.detail,
        }


def validator_path(repository_root: Path) -> Path:
    """Locate the canonical validator.

    Raises:
        ValidatorMissing: if it is not present. Never falls back to another
            file; validating with a substitute would make the recorded
            identity meaningless.
    """
    path = Path(repository_root) / VALIDATOR_RELATIVE_PATH
    if not path.is_file():
        raise ValidatorMissing(
            f"canonical validator not found at {path}; revalidation cannot "
            f"proceed with an unidentified validator"
        )
    return path


def validator_identity(path: Path, repository_root: Path) -> ValidatorIdentity:
    """Compute validator identity externally.

    The validator cannot self-report, so the SHA-256 is of the exact file
    executed and the revision is the repository HEAD. A missing git binary
    degrades to ``None`` rather than failing: the content hash alone still
    identifies the bytes.
    """
    try:
        digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError as exc:
        raise ValidatorMissing(f"cannot hash validator {path} ({exc})") from exc

    revision: Optional[str] = None
    try:
        completed = subprocess.run(
            ["git", "-C", str(repository_root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        if completed.returncode == 0:
            revision = completed.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        revision = None

    return ValidatorIdentity(
        path=str(path),
        git_revision=revision,
        content_sha256=digest,
    )


def parse_summary(stdout: str) -> ValidatorCounts:
    """Extract the three counts under the frozen fail-closed contract.

    Raises:
        ValidationOutputUnparseable: unless exactly one summary line is
            present. Both zero and multiple matches fail closed: without a
            reliable skip count the agent cannot claim a passing result, and
            guessing which line is the summary would be worse than refusing.
    """
    matches = SUMMARY_PATTERN.findall(stdout)
    if len(matches) != 1:
        raise ValidationOutputUnparseable(
            f"expected exactly one '{SUMMARY_PATTERN.pattern}' line in "
            f"validator stdout, found {len(matches)}"
        )
    passed, failed, skipped = matches[0]
    return ValidatorCounts(passed=int(passed), failed=int(failed), skipped=int(skipped))


def classify(
    exit_status: int,
    stdout: str,
    stderr: str,
    identity: ValidatorIdentity,
    run_dir: Path,
    fixed_arguments: List[str],
    invocation_time: str,
    *,
    scope: Optional[str] = None,
    attestation: Optional[Attestation] = None,
    detail: Optional[str] = None,
) -> ValidationResult:
    """Map a completed validator invocation onto an agent status.

    Separation that matters: ``FAILED`` is the validator reporting that data
    disagrees with its contracts; ``ERROR`` is the agent being unable to
    obtain a result. Exit 2 is ``ERROR``, because with no canonical directory
    the validator never evaluated anything.
    """
    if exit_status == EXIT_USAGE:
        return ValidationResult(
            status=AgentRevalidationStatus.ERROR,
            identity=identity,
            inspected_run_dir=str(run_dir),
            fixed_arguments=fixed_arguments,
            invocation_time=invocation_time,
            exit_status=exit_status,
            counts=None,
            stdout=stdout,
            stderr=stderr,
            scope=scope,
            attestation=attestation,
            detail=detail or "validator exited 2: no canonical/ directory to validate",
        )

    try:
        counts = parse_summary(stdout)
    except ValidationOutputUnparseable as exc:
        return ValidationResult(
            status=AgentRevalidationStatus.ERROR,
            identity=identity,
            inspected_run_dir=str(run_dir),
            fixed_arguments=fixed_arguments,
            invocation_time=invocation_time,
            exit_status=exit_status,
            counts=None,
            stdout=stdout,
            stderr=stderr,
            scope=scope,
            attestation=attestation,
            detail=str(exc),
        )

    if NO_CHECKS_RAN in stdout:
        status = AgentRevalidationStatus.FAILED
        note = detail or "validator ran no checks and declined to pass"
    elif exit_status == EXIT_PASSED:
        status = AgentRevalidationStatus.PASSED
        note = detail or "validator reported zero FAILs"
    elif exit_status == EXIT_FAILED:
        status = AgentRevalidationStatus.FAILED
        note = detail or "validator reported at least one FAIL"
    else:
        return ValidationResult(
            status=AgentRevalidationStatus.ERROR,
            identity=identity,
            inspected_run_dir=str(run_dir),
            fixed_arguments=fixed_arguments,
            invocation_time=invocation_time,
            exit_status=exit_status,
            counts=counts,
            stdout=stdout,
            stderr=stderr,
            scope=scope,
            attestation=attestation,
            detail=f"unexpected validator exit status {exit_status}",
        )

    return ValidationResult(
        status=status,
        identity=identity,
        inspected_run_dir=str(run_dir),
        fixed_arguments=fixed_arguments,
        invocation_time=invocation_time,
        exit_status=exit_status,
        counts=counts,
        stdout=stdout,
        stderr=stderr,
        scope=scope,
        attestation=attestation,
        detail=note,
    )


def not_safe_result(
    reason: str,
    run_dir: Path,
    identity: Optional[ValidatorIdentity] = None,
    *,
    scope: Optional[str] = None,
    attestation: Optional[Attestation] = None,
) -> ValidationResult:
    """The result of declining to revalidate.

    Recorded rather than raised so the agent's trajectory shows that it
    considered revalidation and stopped, rather than never having tried.
    Identity is present-but-unused: no validator was run.
    """
    return ValidationResult(
        status=AgentRevalidationStatus.NOT_SAFE,
        identity=identity
        or ValidatorIdentity(
            path="", git_revision=None, content_sha256=None
        ),
        inspected_run_dir=str(run_dir),
        fixed_arguments=[],
        invocation_time=datetime.now(timezone.utc).isoformat(),
        exit_status=None,
        counts=None,
        stdout="",
        stderr="",
        scope=scope,
        attestation=attestation,
        detail=reason,
    )


def stage_workspace(run_dir: Path, destination: Path) -> Path:
    """Reproduce the gate's staging layout in a temporary directory.

    Mirrors ``modules/local/canonical_tables/main.nf:430-437``: copy
    ``canonical/*`` and the root ``provenance.yml`` into the same directory,
    with provenance landing at ``canonical/provenance.yml`` where
    ``check_provenance`` looks for it.

    The source tree is only ever read. Nothing is written into ``run_dir``.
    """
    run_dir = Path(run_dir)
    source_canonical = run_dir / "canonical"
    if not source_canonical.is_dir():
        raise ValidatorInvocationError(
            f"{run_dir}: no canonical/ directory to stage"
        )

    target_canonical = destination / "canonical"
    target_canonical.mkdir(parents=True, exist_ok=True)

    for entry in sorted(source_canonical.iterdir()):
        if entry.is_file():
            shutil.copy2(entry, target_canonical / entry.name)

    root_provenance = run_dir / "provenance.yml"
    if root_provenance.is_file():
        shutil.copy2(root_provenance, target_canonical / "provenance.yml")

    return destination


def verify_existing_run(
    run_dir: Path,
    *,
    attestation: Optional[Attestation],
    scope: Optional[str] = None,
    repository_root: Optional[Path] = None,
    timeout: int = 300,
) -> ValidationResult:
    """Revalidate a completed, attested run directory against the validator.

    Read-only with respect to ``run_dir``. The validator runs against a
    temporary staged copy, and no ``validation_passed.txt`` is ever created.

    Args:
        run_dir: The run to revalidate.
        attestation: External proof the directory is stable. ``None`` yields
            ``NOT_SAFE``.
        scope: Opaque label recording the permitted scope this call was made
            under.
        repository_root: Repository root, used to locate the validator and
            read its git revision. Defaults to ``run_dir``'s inferred root.
        timeout: Seconds allowed for the validator.

    Returns:
        ValidationResult. Never raises for an unavailable attestation; that is
        reported as ``NOT_SAFE`` so the trajectory records the decision.
    """
    run_dir = Path(run_dir)

    from .errors import AttestationError

    try:
        validated_attestation = require_attestation(attestation, run_dir)
    except AttestationError as exc:
        return not_safe_result(
            str(exc), run_dir, scope=scope, attestation=attestation
        )

    if repository_root is None:
        repository_root = _infer_repository_root(run_dir)

    try:
        validator = validator_path(repository_root)
        identity = validator_identity(validator, repository_root)
    except ValidatorMissing as exc:
        raise exc

    invocation_time = datetime.now(timezone.utc).isoformat()

    with tempfile.TemporaryDirectory(prefix="archeaflow_verify_") as workspace:
        staged_root = stage_workspace(run_dir, Path(workspace))
        fixed_arguments = [str(staged_root)]

        try:
            completed = subprocess.run(
                [sys.executable, str(validator), *fixed_arguments],
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout,
                cwd=str(repository_root),
            )
        except subprocess.TimeoutExpired as exc:
            raise ValidatorInvocationError(
                f"validator exceeded {timeout}s for {run_dir}"
            ) from exc
        except OSError as exc:
            raise ValidatorInvocationError(
                f"cannot execute validator {validator} ({exc})"
            ) from exc

        return classify(
            exit_status=completed.returncode,
            stdout=completed.stdout or "",
            stderr=completed.stderr or "",
            identity=identity,
            run_dir=run_dir,
            fixed_arguments=fixed_arguments,
            invocation_time=invocation_time,
            scope=scope,
            attestation=validated_attestation,
        )


def _infer_repository_root(run_dir: Path) -> Path:
    """Find the repository root by walking up from ``run_dir``.

    Falls back to the current directory when ``run_dir`` is not inside a
    repository, which keeps the failure message about a missing validator
    rather than about path inference.
    """
    current = Path(run_dir).resolve()
    for candidate in [current, *current.parents]:
        if (candidate / VALIDATOR_RELATIVE_PATH).is_file():
            return candidate
    return Path.cwd()


__all__ = [
    "VALIDATOR_RELATIVE_PATH",
    "SUMMARY_PATTERN",
    "ValidatorIdentity",
    "ValidatorCounts",
    "ValidationResult",
    "validator_path",
    "validator_identity",
    "parse_summary",
    "classify",
    "not_safe_result",
    "stage_workspace",
    "verify_existing_run",
]