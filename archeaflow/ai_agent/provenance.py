"""Provenance reading and the frozen conflict model.

ArcheaFlow carries provenance in four separate places, and conflating them is
the most likely way for the agent to state something false about a run:

``<run_dir>/provenance.yml``
    Published by the ``PROVENANCE`` module at the run root
    (``modules/local/provenance/main.nf:41``). Under the frozen contract this
    is the *only* authoritative Tier 3 source.

``canonical/provenance.yml``
    A separately observed secondary artefact. It is what
    ``validate_canonical.py`` reads, because ``check_provenance`` resolves
    ``Path(canonical_dir) / "provenance.yml"`` and fails when it is missing.
    It never overrides root provenance.

Table provenance columns
    Per-row stamps carried inside ordinary tables, for example the trailing
    ``funcscan`` / ``nf-core/funcscan`` / version / hash / report-path columns
    of ``amp_table.tsv``.

Matrix provenance headers
    The leading ``#`` comment of a commented TSV, such as
    ``# archeaflow cazyme count matrix; tier=resolved; level=cazy_subfamily``.

The asymmetry between the first two is not hypothetical. In an inspected real
run directory, ``canonical/provenance.yml`` is present and root
``provenance.yml`` is absent — so the validator depends on the artefact the
frozen contract demotes to secondary, while authoritative Tier 3 is missing.
The agent reports both facts and reconciles neither.

``provenance.yml`` is read with a deliberately minimal parser rather than a
YAML dependency. ArcheaFlow's own reader in ``validate_canonical.py``
(``parse_simple_yaml``) documents the shape it needs: a two-level mapping of
scalars. Matching that shape keeps the agent's parse consistent with the
validator's instead of introducing a second interpretation of the same file.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

from .errors import ParseError

ROOT_PROVENANCE = "provenance.yml"
CANONICAL_PROVENANCE = "canonical/provenance.yml"


class ProvenanceStanding(str, Enum):
    """How much authority a provenance artefact carries."""

    AUTHORITATIVE = "AUTHORITATIVE"
    """Root ``provenance.yml``. The only Tier 3 source."""

    SECONDARY = "SECONDARY"
    """``canonical/provenance.yml``. Observed, never overriding."""


class ProvenanceDivergence(str, Enum):
    """Relationship between the root and canonical provenance records."""

    NONE = "NONE"
    """Both present and in agreement on the run identity fields."""

    CONFLICTING = "CONFLICTING"
    """Both present and they disagree. Reported, never resolved."""

    ROOT_ABSENT_CANONICAL_ONLY = "ROOT_ABSENT_CANONICAL_ONLY"
    """Only the secondary artefact exists.

    Not a conflict and not a pass. The authoritative source is missing, so the
    run derives ``UNVERIFIED`` with a provenance note. A validator can still
    succeed here, because it reads the canonical copy; the agent reports that
    asymmetry instead of collapsing it.
    """

    CANONICAL_ABSENT_ROOT_ONLY = "CANONICAL_ABSENT_ROOT_ONLY"
    """Only the authoritative artefact exists."""


#: Run-identity fields compared between the two records. Chosen because they
#: identify *which run* produced the tables; database fingerprints are checked
#: per-record and compared separately when both are present.
RUN_IDENTITY_FIELDS = (
    "run_id",
    "run_id_short",
    "pipeline_version",
    "nextflow_version",
    "started_at",
    "container_engine",
)


def parse_simple_yaml(text: str, *, path: Path | str = "<memory>") -> Dict[str, Any]:
    """Parse the two-level scalar mapping ArcheaFlow provenance uses.

    Supports the subset the validator's ``parse_simple_yaml`` needs:
    top-level keys with either scalar values or nested block mappings two
    spaces deep, plus ``#`` comment lines.

    Deliberately strict. Anything outside that subset raises rather than being
    approximated, so a mis-read provenance record cannot become a confidently
    stated database fingerprint.
    """
    root: Dict[str, Any] = {}
    current_top: Optional[str] = None
    current_nested: Optional[str] = None

    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.split("#", 1)[0].rstrip() if raw.lstrip().startswith("#") else raw.rstrip()
        if not line.strip():
            continue

        indent = len(line) - len(line.lstrip(" "))
        stripped = line.strip()

        if indent == 0:
            if stripped.startswith("-"):
                raise ParseError(f"{path}: line {number}: unsupported list syntax")
            key, sep, value = stripped.partition(":")
            if not sep or not key.strip():
                raise ParseError(f"{path}: line {number}: not a key/value pair: {stripped!r}")
            key = key.strip()
            value = value.strip()
            if value:
                root[key] = _coerce(value)
                current_top = None
                current_nested = None
            else:
                root[key] = {}
                current_top = key
                current_nested = None
            continue

        if indent <= 2 and current_top is not None:
            key, sep, value = stripped.partition(":")
            if not sep or not key.strip():
                raise ParseError(f"{path}: line {number}: not a key/value pair: {stripped!r}")
            key = key.strip()
            value = value.strip()
            if value:
                root[current_top][key] = _coerce(value)
                current_nested = None
            else:
                root[current_top][key] = {}
                current_nested = key
            continue

        if indent <= 4 and current_top is not None and current_nested is not None:
            key, sep, value = stripped.partition(":")
            if not sep:
                raise ParseError(f"{path}: line {number}: deeper nesting is unsupported")
            root[current_top][current_nested][key.strip()] = _coerce(value.strip())
            continue

        raise ParseError(
            f"{path}: line {number}: nesting deeper than the established "
            f"provenance shape (indent {indent})"
        )

    return root


def _coerce(value: str) -> Any:
    """Interpret a scalar. Quoted values stay strings; bare words stay strings.

    Nothing is coerced to bool or null: a provenance value that reads ``null``
    is the literal word a pipeline wrote, and reinterpreting it as Python's
    ``None`` would invent a semantic the file does not state.
    """
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


@dataclass(frozen=True)
class ProvenanceRecord:
    """One observed provenance artefact."""

    standing: ProvenanceStanding
    path: Optional[Path]
    present: bool
    document: Optional[Dict[str, Any]] = None

    @property
    def run(self) -> Dict[str, Any]:
        if not self.document:
            return {}
        run = self.document.get("run")
        return run if isinstance(run, dict) else {}

    @property
    def databases(self) -> Dict[str, Any]:
        if not self.document:
            return {}
        dbs = self.document.get("databases")
        return dbs if isinstance(dbs, dict) else {}

    def fingerprinted_databases(self) -> List[str]:
        """Database names whose status is exactly ``FINGERPRINTED``.

        Mirrors ``check_provenance``, which counts only databases stamped
        FINGERPRINTED and treats merely-listed ones as not established.
        """
        return sorted(
            name
            for name, spec in self.databases.items()
            if isinstance(spec, dict) and spec.get("status") == "FINGERPRINTED"
        )

    def run_id(self) -> Optional[str]:
        value = self.run.get("run_id")
        return value if isinstance(value, str) else None


@dataclass(frozen=True)
class ProvenanceConflict:
    """The relationship between the two provenance records.

    Frozen decision: ``ROOT_ABSENT_CANONICAL_ONLY`` yields ``UNVERIFIED`` plus
    a provenance note. It is deliberately *not* ``CONFLICTING_EVIDENCE``,
    because nothing disagrees — the authoritative record is simply missing.
    """

    divergence: ProvenanceDivergence
    root: ProvenanceRecord
    canonical: ProvenanceRecord
    fields_differing: List[str] = field(default_factory=list)

    @property
    def authoritative_available(self) -> bool:
        return self.root.present

    @property
    def requires_provenance_note(self) -> bool:
        """True when the agent must annotate a Tier 3 claim with this state."""
        return self.divergence in (
            ProvenanceDivergence.ROOT_ABSENT_CANONICAL_ONLY,
            ProvenanceDivergence.CONFLICTING,
        )

    @property
    def is_unresolved(self) -> bool:
        """True when the agent may not present Tier 3 as satisfied."""
        return self.divergence in (
            ProvenanceDivergence.ROOT_ABSENT_CANONICAL_ONLY,
            ProvenanceDivergence.CONFLICTING,
        )

    def note(self) -> str:
        """A short, factual description for a claim or trajectory."""
        if self.divergence is ProvenanceDivergence.NONE:
            return "root provenance.yml present and in agreement with canonical/provenance.yml"
        if self.divergence is ProvenanceDivergence.ROOT_ABSENT_CANONICAL_ONLY:
            return (
                "authoritative root provenance.yml is absent; only the secondary "
                "canonical/provenance.yml is present, so Tier 3 is unsatisfied "
                "even if the canonical validator can read the secondary record"
            )
        if self.divergence is ProvenanceDivergence.CANONICAL_ABSENT_ROOT_ONLY:
            return (
                "authoritative root provenance.yml is present; the validator's "
                "canonical/provenance.yml is absent, so revalidation would fail "
                "at its provenance check"
            )
        return (
            "root and canonical provenance disagree on: "
            + ", ".join(self.fields_differing)
            + "; reported, not reconciled"
        )


def read_provenance(path: Path, *, standing: ProvenanceStanding) -> ProvenanceRecord:
    """Read one provenance artefact if present.

    A missing file is a legitimate observation, not a parse failure.
    """
    path = Path(path)
    if not path.is_file():
        return ProvenanceRecord(standing=standing, path=path, present=False)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ParseError(f"{path}: cannot read provenance ({exc})") from exc
    document = parse_simple_yaml(text, path=path)
    return ProvenanceRecord(
        standing=standing, path=path, present=True, document=document
    )


def inspect_provenance(run_dir: Path) -> ProvenanceConflict:
    """Read both provenance artefacts and describe their relationship.

    Never resolves a disagreement and never lets the secondary record stand in
    for the authoritative one.
    """
    run_dir = Path(run_dir)
    root = read_provenance(
        run_dir / ROOT_PROVENANCE, standing=ProvenanceStanding.AUTHORITATIVE
    )
    canonical = read_provenance(
        run_dir / CANONICAL_PROVENANCE, standing=ProvenanceStanding.SECONDARY
    )

    if root.present and canonical.present:
        differing = [
            name
            for name in RUN_IDENTITY_FIELDS
            if _normalise(root.run.get(name)) != _normalise(canonical.run.get(name))
        ]
        divergence = (
            ProvenanceDivergence.CONFLICTING
            if differing
            else ProvenanceDivergence.NONE
        )
        return ProvenanceConflict(
            divergence=divergence,
            root=root,
            canonical=canonical,
            fields_differing=differing,
        )

    if not root.present and canonical.present:
        divergence = ProvenanceDivergence.ROOT_ABSENT_CANONICAL_ONLY
    elif root.present and not canonical.present:
        divergence = ProvenanceDivergence.CANONICAL_ABSENT_ROOT_ONLY
    else:
        # Neither present. Treated as its own case rather than a "NONE"
        # agreement, because two absent records do not agree that the run is
        # described; they agree that it is not.
        divergence = ProvenanceDivergence.ROOT_ABSENT_CANONICAL_ONLY

    return ProvenanceConflict(divergence=divergence, root=root, canonical=canonical)


def _normalise(value: Any) -> Optional[str]:
    if value is None:
        return None
    return str(value).strip()


__all__ = [
    "ROOT_PROVENANCE",
    "CANONICAL_PROVENANCE",
    "ProvenanceStanding",
    "ProvenanceDivergence",
    "ProvenanceRecord",
    "ProvenanceConflict",
    "RUN_IDENTITY_FIELDS",
    "parse_simple_yaml",
    "read_provenance",
    "inspect_provenance",
]