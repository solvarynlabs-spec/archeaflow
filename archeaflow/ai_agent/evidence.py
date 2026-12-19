"""``get_run_evidence`` — the pure-read evidence tool.

This module reports what is *observably present* in a completed run directory.
It never executes the validator, never writes, and never decides whether the
run is correct. Its single obligation is to be honest about the difference
between "this file exists" and "this run was verified", because the frozen
contract makes that difference load-bearing: a directory with no
``validation_passed.txt`` is ``UNVERIFIED``, never a Tier 2 fall-through.

The published gate record is a four-line ``key: value`` text file, written by
``modules/local/canonical_tables/main.nf``. A confirmed real instance::

    canonical_contract_gate: PASS
    checked_at: 2026-09-29T19:25:18Z
    validator: canonical/validate_canonical.py
    validated: 29 file(s) + provenance.yml

Note the ``validator:`` value. It records a *staged task path*, not the
validator's true source at ``$projectDir/tests/contracts/validate_canonical.py``
(the staging is at ``canonical_tables/main.nf:80``). Per the frozen decision on
historical evidence, that value is preserved exactly as recorded and its true
identity may remain ``UNKNOWN``. The agent reports the recorded string and does
not "correct" it, because rewriting a historical record to look tidier would
destroy the only evidence of what the pipeline actually claimed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .errors import EvidenceError, EvidenceUnavailable, ParseError
from .provenance import (
    ProvenanceConflict,
    ProvenanceDivergence,
    inspect_provenance,
)
from .state import AgentRevalidationStatus, PipelineGateStatus, RunVerification, derive
from .tsv import TsvDialect, identity_universe, read_id_manifest, read_tsv

CANONICAL_DIR = "canonical"
VALIDATION_RECORD = "canonical/validation_passed.txt"
IDENTITY_MANIFEST = "canonical/genome_ids.tsv"

#: Tables whose dialect is headerless. ``genome_ids.tsv`` is the identity
#: manifest that ``validate_canonical.py`` reads by splitting each line on the
#: first tab with no header skip, so treating its first line as a header would
#: silently drop a genome from the authoritative universe.
HEADERLESS_TABLES = frozenset({"genome_ids.tsv"})


@dataclass(frozen=True)
class TableObservation:
    """One canonical table as found on disk.

    Reports shape and size. It asserts nothing about correctness — that is the
    validator's role, and a table that is present but wrong is precisely the
    case this module must not paper over.
    """

    name: str
    present: bool
    dialect: Optional[TsvDialect] = None
    header: Optional[List[str]] = None
    row_count: Optional[int] = None
    column_count: Optional[int] = None
    provenance_comment: Optional[str] = None
    unreadable: bool = False
    ragged_rows: List[int] = field(default_factory=list)

    @property
    def is_ragged(self) -> bool:
        """True when a row's width differs from the header's.

        Reported rather than repaired: a short row is missing a measurement,
        and padding it would invent one.
        """
        return bool(self.ragged_rows)

    @property
    def header_observed(self) -> bool:
        """False for headerless tables, which have no header to observe."""
        return self.dialect is not None and self.dialect is not TsvDialect.HEADERLESS


@dataclass(frozen=True)
class RunEvidence:
    """Everything ``get_run_evidence`` could observe, and nothing more.

    Attributes:
        run_dir: The directory inspected.
        canonical_exists: Whether ``canonical/`` is present at all. Its absence
            is distinct from it being present but empty, and both are distinct
            from being unreadable.
        validation_record_present: Whether the Tier 1 file exists.
        validation_record: Parsed Tier 1 fields, or ``None``.
        pipeline_gate_status: VERIFIED only when the Tier 1 file is present.
        provenance: The four-carrier provenance relationship.
        tables: Observed canonical tables, sorted by name.
        identity_universe: Genome ids from ``genome_ids.tsv``, if readable.
        identity_manifest_present: Whether that manifest exists.
        notes: Factual observations worth surfacing. Not conclusions.
        unreadable: Paths that exist but could not be read.
    """

    run_dir: Path
    canonical_exists: bool
    validation_record_present: bool
    validation_record: Optional[Dict[str, str]]
    pipeline_gate_status: PipelineGateStatus
    provenance: ProvenanceConflict
    tables: List[TableObservation] = field(default_factory=list)
    identity_universe: Optional[List[str]] = None
    identity_manifest_present: bool = False
    notes: List[str] = field(default_factory=list)
    unreadable: List[str] = field(default_factory=list)

    @property
    def revalidation_status(self) -> AgentRevalidationStatus:
        """Always ``NOT_ATTEMPTED``.

        Reading evidence is not revalidating it. Only
        ``verify_existing_run`` can move this off its initial value, which is
        what keeps ``NOT_SAFE`` from becoming an ambient state for runs nobody
        asked the agent to check.
        """
        return AgentRevalidationStatus.NOT_ATTEMPTED

    @property
    def run_verification(self) -> RunVerification:
        """Derived state from gate plus the never-attempted revalidation."""
        return derive(self.pipeline_gate_status, self.revalidation_status)

    @property
    def provenance_satisfied(self) -> bool:
        """True only when authoritative root provenance is available and agrees."""
        return (
            self.provenance.authoritative_available
            and self.provenance.divergence is ProvenanceDivergence.NONE
        )

    def table(self, name: str) -> Optional[TableObservation]:
        for observation in self.tables:
            if observation.name == name:
                return observation
        return None

    def table_names(self) -> List[str]:
        return [t.name for t in self.tables]


def parse_validation_record(text: str, *, path: Path) -> Dict[str, str]:
    """Parse the Tier 1 gate record's ``key: value`` lines.

    Fails closed on an unparseable record. A gate file the agent cannot read
    is not a passing gate: treating unreadable as ``VERIFIED`` would let a
    truncated or corrupt record certify a run.
    """
    fields: Dict[str, str] = {}
    for number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, sep, value = stripped.partition(":")
        if not sep or not key.strip():
            raise ParseError(
                f"{path}: line {number} is not a key/value pair: {stripped!r}"
            )
        fields[key.strip()] = value.strip()
    if not fields:
        raise ParseError(f"{path}: validation record contains no fields")
    return fields


def read_validation_record(run_dir: Path) -> Optional[Dict[str, str]]:
    """Read ``canonical/validation_passed.txt`` if present.

    Returns ``None`` when absent. Raises on unreadable or malformed, so that
    "present but not parseable" never silently becomes ``VERIFIED``.
    """
    path = run_dir / VALIDATION_RECORD
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise EvidenceUnavailable(f"{path}: gate record unreadable ({exc})") from exc
    return parse_validation_record(text, path=path)


def observe_table(path: Path) -> TableObservation:
    """Observe one canonical table's shape and size."""
    headerless = path.name in HEADERLESS_TABLES
    if headerless:
        table = read_id_manifest(path)
    else:
        table = read_tsv(path)
    return TableObservation(
        name=path.name,
        present=True,
        dialect=table.dialect,
        header=table.header,
        row_count=table.row_count,
        column_count=table.column_count,
        provenance_comment=table.provenance_comment,
        ragged_rows=list(table.ragged_rows),
    )


def get_run_evidence(run_dir: Path) -> RunEvidence:
    """Inspect a completed run directory. Pure read: no execution, no writes.

    Reads the Tier 1 gate record, both provenance artefacts, every canonical
    table's shape, and the identity universe.

    Args:
        run_dir: A results directory containing ``canonical/``.

    Returns:
        RunEvidence describing only what was observed.

    Raises:
        EvidenceUnavailable: if ``run_dir`` itself cannot be read. An
            unreadable directory is *unknown*, which must never be reported as
            ``UNVERIFIED`` — that would claim an inspection that never
            happened.
        ParseError: if a Tier 1 record or table cannot be parsed.
    """
    run_dir = Path(run_dir)

    if not run_dir.exists():
        raise EvidenceUnavailable(f"{run_dir}: run directory does not exist")
    if not run_dir.is_dir():
        raise EvidenceUnavailable(f"{run_dir}: not a directory")
    try:
        list(run_dir.iterdir())
    except OSError as exc:
        raise EvidenceUnavailable(f"{run_dir}: cannot list ({exc})") from exc

    canonical = run_dir / CANONICAL_DIR
    canonical_exists = canonical.is_dir()

    notes: List[str] = []
    unreadable: List[str] = []

    record = read_validation_record(run_dir)
    gate = PipelineGateStatus.VERIFIED if record is not None else PipelineGateStatus.ABSENT
    if record is not None:
        recorded_path = record.get("validator")
        if recorded_path:
            notes.append(
                f"gate record names validator {recorded_path!r}; this is the value "
                f"the pipeline recorded and its true source identity is not "
                f"established by the record itself"
            )

    provenance = inspect_provenance(run_dir)
    if provenance.divergence is ProvenanceDivergence.ROOT_ABSENT_CANONICAL_ONLY:
        notes.append(provenance.note())
    elif provenance.divergence is ProvenanceDivergence.CONFLICTING:
        notes.append(provenance.note())
    elif provenance.divergence is ProvenanceDivergence.CANONICAL_ABSENT_ROOT_ONLY:
        notes.append(provenance.note())

    tables: List[TableObservation] = []
    if canonical_exists:
        for entry in sorted(canonical.iterdir()):
            if not entry.is_file() or entry.suffix not in (".tsv", ".json"):
                continue
            if entry.name == "validation_passed.txt":
                continue
            try:
                tables.append(observe_table(entry))
            except ParseError as exc:
                unreadable.append(str(exc))
                tables.append(
                    TableObservation(name=entry.name, present=True, unreadable=True)
                )
            except EvidenceError as exc:
                unreadable.append(str(exc))
                tables.append(
                    TableObservation(name=entry.name, present=True, unreadable=True)
                )

    identity_present = (canonical / "genome_ids.tsv").is_file()
    identity_ids: Optional[List[str]] = None
    if identity_present:
        try:
            identity_ids = identity_universe(canonical / "genome_ids.tsv")
        except (ParseError, EvidenceError) as exc:
            unreadable.append(str(exc))
            notes.append("identity manifest could not be read")

    if not canonical_exists:
        notes.append(
            "no canonical/ directory: this is not a completed canonical run, and "
            "no tier of canonical evidence can be observed"
        )

    return RunEvidence(
        run_dir=run_dir,
        canonical_exists=canonical_exists,
        validation_record_present=record is not None,
        validation_record=record,
        pipeline_gate_status=gate,
        provenance=provenance,
        tables=tables,
        identity_universe=identity_ids,
        identity_manifest_present=identity_present,
        notes=notes,
        unreadable=unreadable,
    )


__all__ = [
    "CANONICAL_DIR",
    "VALIDATION_RECORD",
    "IDENTITY_MANIFEST",
    "HEADERLESS_TABLES",
    "TableObservation",
    "RunEvidence",
    "parse_validation_record",
    "read_validation_record",
    "observe_table",
    "get_run_evidence",
]