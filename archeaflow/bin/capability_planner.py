#!/usr/bin/env python3
"""
capability_planner.py — the single decision source for adapter capability
selection (Stage 2D).

WHY THIS EXISTS (it is not an extra layer for its own sake):

Before this file, capability selection was split across the request producers:
FUNCSCAN_REQUEST owned a hard-coded skeleton (only amp/arg/bgc requestable,
CAZyme fails loud) and MAG05_REQUEST decided its own input_mode from the reads
row. Two producers, two copies of the policy, no single place that could answer
"who produces capability X for this sample, and who must NOT be asked to
duplicate it?". The capability planner is that place. It answers, for every
(owner, capability, sample-context) triple, exactly what is needed at the
adapter seam:

    REUSE_PARENT       the authoritative parent declares it produces this
                       capability for this sample (never dispatch an adapter).
    REUSE_INPUT        the artifact already exists as a caller-supplied input
                       (e.g. an assembled genome: nothing to assemble).
    DISPATCH_ADAPTER   the owning adapter must run; `adapter` names it and
                       `context` carries the mode the request producer needs.
    DEFER              the capability is real but its prerequisites are missing
                       for this sample (e.g. AMP without an assembled FASTA).
    BLOCKED            the capability can never run here — parent-owned yet not
                       produced this run, or outside this boundary's scope.

THE DUPLICATE-EXECUTION RULE (always ON)

The rule is encoded in `owner`, not in per-run parameters:

    cazyme, substrate, sulfatase, cgc, taxonomy   owned by ArcheaFlow.
    amp,     arg,       bgc                       owned by FUNCScan.
    mag                                           owned by MAG05.

A capability owned by ArcheaFlow is either produced by its authoritative parent
stage (REUSE_PARENT) or never executed (BLOCKED/DEFER) — no adapter is ever
dispatched for it. This is unconditional: it does not depend on the plan shape,
the adapter gate, or which capability list a caller happened to pass. An
adapter only ever receives DISPATCH_ADAPTER for a capability it owns.

WHAT IS KNOWN AT PLANNING TIME (and what is not)

The planner runs at the adapter boundary, before QC, annotation and the adapters
have produced anything. It therefore distinguishes:

    declared parent production   parent stages enabled this run (run_context)
                                 combined with the sample's available input
                                 context (an assembled FASTA), not runtime
                                 results that do not exist yet.
    explicit parent results      an optional per-sample `parent_results` list
                                 in the request that OVERRIDES the declaration.
                                 Nothing in this boundary fabricates a parent
                                 result; the per-sample list is the seam that a
                                 later results registry will populate, and the
                                 planner applies it verbatim.

TAXONOMY OVERLAP (resolved decision)

The parent QC stage runs GTDB-Tk on the ASSEMBLED genome when
--skip_gtdbtk=false, so assembly-level taxonomy is parent-owned. MAG05 also
exposes a GTDB-Tk track, but on BINS: a different biological level. The planner
therefore never dispatches `taxonomy` to MAG05 at this boundary; requesting it
plans REUSE_PARENT when the parent GTDB-Tk path is enabled and BLOCKED (with a
reason that names the bin-level boundary) when it is not.

INPUT SHAPE

The Nextflow CAPABILITY_PLANNING subworkflow builds one request per workflow
invocation (never per sample):

    {
      "version": 1,
      "requested_capabilities": ["amp", "arg", "bgc"],
      "run_context": {
        "parent_stages": {"qc": true, "gtdbtk": false,
                          "annotation": true, "dbcan": true}
      },
      "samples": [
        {"sample_id": "s1",
         "has_fasta": true, "has_raw_reads": false, "has_assembly_input": false}
      ]
    }

Capability names are normalized (stripped, lower-cased) and de-duplicated
deterministically; unknown names and empty sample identities fail loud. The
output plan is JSON with a sorted `decisions` list (the auditable record) and a
per-sample `samples` view that the request producers consume:

    {
      "version": 1,
      "decisions": [
        {"sample_id": "s1", "capability": "amp", "owner": "funcscan",
         "action": "DISPATCH_ADAPTER", "adapter": "funcscan",
         "reason": "...", "context": {"input_mode": "genome"}},
        ...
      ],
      "samples": [
        {"sample_id": "s1", "genome_id": "", "funcscan": ["amp", ...],
         "funcscan_from_mag": ["amp", ...],
         "mag": {"dispatch": true, "input_mode": "raw_reads"} | null}
      ]
    }

`funcscan` dispatches from an ORIGINAL assembled FASTA and is consumed
immediately at dispatch time. `funcscan_from_mag` authorizes the SAME
FUNCScan-owned capabilities for a reads-only sample whose MAG assembly is
expected to become its functional-analysis input: it is non-empty only
when the sample has raw reads, has NO original FASTA (the original is
authoritative whenever present, so a sample with both never double
dispatches), dispatches MAG05, and requested the capability without a
parent-declared result for it. The MAG assembly feedback path consumes
`funcscan_from_mag` together with the validated MAG handoff — never
synthesizing a request the plan did not authorize.

The planner is a pure function of its request JSON: no filesystem besides the
explicit --request/--output files it is told to read and write, no database, no
biological parsing. It is unit-testable without Nextflow and deterministic:
planning order does not depend on channel completion order.

Usage:

    python3 bin/capability_planner.py plan \\
        --request request.json --output capability_plan.json
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from typing import Any, Dict, List, Optional

__version__ = "1.0.0"

PLAN_VERSION = 1

ACTIONS = (
    "REUSE_PARENT",
    "REUSE_INPUT",
    "DISPATCH_ADAPTER",
    "DEFER",
    "BLOCKED",
)

OWNER_ARCHEAFLOW = "archeaflow"
OWNER_FUNCSCAN = "funcscan"
OWNER_MAG = "mag"
OWNER_TAXPROFILER = "taxprofiler"
OWNER_INPUT = "input"

FUNCSCAN_DISPATCHABLE = ("amp", "arg", "bgc")


def _catalog_capabilities() -> Dict[str, "Capability"]:
    entries = (
        Capability("amp", OWNER_FUNCSCAN, "funcscan", None, True, "antimicrobial peptide screening"),
        Capability("arg", OWNER_FUNCSCAN, "funcscan", None, True, "antibiotic resistance gene screening"),
        Capability("bgc", OWNER_FUNCSCAN, "funcscan", None, True, "biosynthetic gene cluster screening"),
        Capability("cazyme", OWNER_ARCHEAFLOW, None, "dbcan", True, "CAZyme annotation"),
        Capability("cgc", OWNER_ARCHEAFLOW, None, "dbcan", True, "CAZyme gene cluster annotation"),
        Capability("substrate", OWNER_ARCHEAFLOW, None, "dbcan", True, "CAZyme substrate prediction"),
        Capability("sulfatase", OWNER_ARCHEAFLOW, None, "dbcan", True, "sulfatase annotation"),
        Capability("taxonomy", OWNER_ARCHEAFLOW, None, "gtdbtk", True, "assembly-level GTDB-Tk taxonomy"),
        Capability("taxonomic_profiling", OWNER_TAXPROFILER, "taxprofiler", None, False,
                   "read-level taxonomic profiling (Kraken2/Bracken via nf-core/taxprofiler)"),
        Capability("assembly", OWNER_INPUT, None, None, False, "assembled genome context"),
        Capability("mag", OWNER_MAG, "mag", None, False, "MAG assembly and binning"),
    )
    return {cap.name: cap for cap in entries}


def _catalog() -> Dict[str, "Capability"]:
    """Capabilities keyed by normalized name. Built once per process: the set is
    fixed by the ownership policy above, never by run parameters."""
    cached = getattr(_catalog, "_cache", None)
    if cached is None:
        cached = _catalog_capabilities()
        _catalog._cache = cached
    return cached


@dataclasses.dataclass(frozen=True)
class Capability:
    """One entry of the capability catalog: who owns it, which adapter (if any)
    may be dispatched for it, which parent stage produces it authoritatively,
    and whether it needs an assembled-FASTA sample context."""

    name: str
    owner: str
    adapter: Optional[str]
    parent_stage: Optional[str]
    requires_fasta: bool
    label: str


@dataclasses.dataclass(frozen=True)
class SampleContext:
    """What is actually known about one sample at planning time: which artifacts
    its samplesheet row provides and which parent results are declared for it."""

    sample_id: str
    has_fasta: bool
    has_raw_reads: bool
    has_assembly_input: bool
    parent_results: frozenset


@dataclasses.dataclass(frozen=True)
class CapabilityDecision:
    """One resolved action for one (sample, capability) pair. Immutable: a plan
    is a fixed record, never a live structure that a later consumer mutates."""

    sample_id: str
    capability: str
    owner: str
    action: str
    adapter: Optional[str]
    reason: str
    context: Dict[str, Any]


class PlannerError(Exception):
    """Raised when the request cannot be planned (invalid request or unknown
    capability). Distinguishes a *planning* failure from a biological one."""


def _normalize_capability(value: object) -> str:
    if not isinstance(value, str):
        raise PlannerError(f"capability must be a string, got {value!r}")
    normalized = value.strip().lower()
    if not normalized:
        raise PlannerError("capability names must not be empty")
    return normalized


def _normalize_unique(names: List[object]) -> List[str]:
    """Normalize, strip and de-duplicate a capability list, preserving first
    occurrence order — duplicate requests collapse deterministically."""
    seen: List[str] = []
    for value in names:
        normalized = _normalize_capability(value)
        if normalized not in seen:
            seen.append(normalized)
    return seen


def _require_version(request: Dict[str, Any]) -> None:
    version = request.get("version")
    if version != PLAN_VERSION:
        raise PlannerError(
            f"unsupported request version {version!r}; this planner speaks "
            f"version {PLAN_VERSION}"
        )


def _validate_requested(request: Dict[str, Any]) -> List[str]:
    catalog = _catalog()
    requested = request.get("requested_capabilities", [])
    if not isinstance(requested, list):
        raise PlannerError("requested_capabilities must be a list")
    requested = _normalize_unique(requested)
    unknown = [name for name in requested if name not in catalog]
    if unknown:
        raise PlannerError(
            "unknown capability(s) " + ", ".join(repr(name) for name in unknown)
            + "; catalog is " + ", ".join(sorted(catalog))
        )
    return requested


def _parse_samples(request: Dict[str, Any]) -> List[SampleContext]:
    raw_samples = request.get("samples")
    if not isinstance(raw_samples, list):
        raise PlannerError("samples must be a list")
    samples: List[SampleContext] = []
    for raw in raw_samples:
        if not isinstance(raw, dict):
            raise PlannerError(f"samples entries must be mappings, got {raw!r}")
        sample_id = raw.get("sample_id")
        if not isinstance(sample_id, str) or not sample_id.strip():
            raise PlannerError("every sample must carry a non-empty sample_id")
        if any(existing.sample_id == sample_id for existing in samples):
            raise PlannerError(f"duplicate sample_id in request: {sample_id!r}")
        parent_results = raw.get("parent_results", [])
        if not isinstance(parent_results, list):
            raise PlannerError(f"sample {sample_id!r} parent_results must be a list")
        samples.append(
            SampleContext(
                sample_id=sample_id,
                has_fasta=bool(raw.get("has_fasta")),
                has_raw_reads=bool(raw.get("has_raw_reads")),
                has_assembly_input=bool(raw.get("has_assembly_input")),
                parent_results=frozenset(_normalize_unique(parent_results)),
            )
        )
    samples.sort(key=lambda sample: sample.sample_id)
    return samples


def _enabled_parent_stages(request: Dict[str, Any]) -> frozenset:
    run_context = request.get("run_context", {})
    if not isinstance(run_context, dict):
        raise PlannerError("run_context must be a mapping")
    stages = run_context.get("parent_stages", {})
    if not isinstance(stages, dict):
        raise PlannerError("run_context.parent_stages must be a mapping")
    return frozenset(
        name for name, enabled in stages.items() if bool(enabled)
    )


def _declared_parent_results(sample: SampleContext, enabled: frozenset) -> frozenset:
    """The parent results the planner may reuse. An explicit per-sample
    `parent_results` list overrides the run-level declaration (the seam a
    runtime results registry will later feed); otherwise the declaration is
    derived from the enabled parent stages and the sample's assembled-FASTA
    context. Declared results must name real catalog capabilities."""
    if sample.parent_results:
        unknown = [name for name in sample.parent_results if name not in _catalog()]
        if unknown:
            raise PlannerError(
                f"sample {sample.sample_id!r} declares unknown parent result(s) "
                + ", ".join(repr(name) for name in unknown)
            )
        return sample.parent_results
    declared = set()
    if sample.has_fasta:
        for capability in _catalog().values():
            if (
                capability.parent_stage
                and capability.owner == OWNER_ARCHEAFLOW
                and capability.parent_stage in enabled
            ):
                declared.add(capability.name)
    return frozenset(declared)


def _auto_capabilities(sample: SampleContext, requested: List[str]) -> List[str]:
    """Capabilities every valid sample context deserves a decision for, in
    addition to the explicit request: MAG05 for rows with a raw-read pair,
    and the assembly context for every sample. De-duplicated against the
    explicit request so a caller cannot change the answer by spelling one
    twice."""
    auto: List[str] = []
    if sample.has_raw_reads:
        auto.append("mag")
    auto.append("assembly")
    return [name for name in auto if name not in requested]


def _decide(sample: SampleContext, capability: str, declared: frozenset) -> CapabilityDecision:
    catalog = _catalog()
    capdef = catalog[capability]

    if capdef.owner == OWNER_ARCHEAFLOW:
        if capability in declared:
            return CapabilityDecision(
                sample_id=sample.sample_id,
                capability=capability,
                owner=OWNER_ARCHEAFLOW,
                action="REUSE_PARENT",
                adapter=None,
                reason=(
                    f"authoritative parent stage {capdef.parent_stage!r} produces "
                    f"{capdef.label} for this assembled genome"
                ),
                context={},
            )
        if not sample.has_fasta:
            return CapabilityDecision(
                sample_id=sample.sample_id,
                capability=capability,
                owner=OWNER_ARCHEAFLOW,
                action="DEFER",
                adapter=None,
                reason=(
                    f"{capdef.label} needs an assembled FASTA context, which "
                    f"neither the parent's {capdef.parent_stage!r} stage nor any "
                    f"adapter has for this sample"
                ),
                context={},
            )
        if capability == "taxonomy":
            return CapabilityDecision(
                sample_id=sample.sample_id,
                capability=capability,
                owner=OWNER_ARCHEAFLOW,
                action="BLOCKED",
                adapter=None,
                reason=(
                    "assembly-level taxonomy is ArcheaFlow-owned; its parent "
                    "GTDB-Tk stage is disabled this run (skip_gtdbtk=true) and "
                    "MAG05's bin-level taxonomy is out of scope at this boundary "
                    "(MAG05 canonical registration is a later milestone)"
                ),
                context={},
            )
        return CapabilityDecision(
            sample_id=sample.sample_id,
            capability=capability,
            owner=OWNER_ARCHEAFLOW,
            action="BLOCKED",
            adapter=None,
            reason=(
                f"{capdef.label} is ArcheaFlow-owned (parent stage "
                f"{capdef.parent_stage!r}); the parent does not produce it this "
                f"run and no adapter may be dispatched for it"
            ),
            context={},
        )

    if capdef.owner == OWNER_FUNCSCAN:
        if capability in declared:
            return CapabilityDecision(
                sample_id=sample.sample_id,
                capability=capability,
                owner=OWNER_FUNCSCAN,
                action="REUSE_PARENT",
                adapter=None,
                reason=(
                    "the parent declares an authoritative result for this "
                    "FUNCScan-owned capability; FUNCScan must not duplicate it"
                ),
                context={},
            )
        if not sample.has_fasta:
            return CapabilityDecision(
                sample_id=sample.sample_id,
                capability=capability,
                owner=OWNER_FUNCSCAN,
                action="DEFER",
                adapter=None,
                reason=(
                    f"{capdef.label} requires an assembled FASTA context, which "
                    f"this sample's reads-only row does not provide"
                ),
                context={},
            )
        return CapabilityDecision(
            sample_id=sample.sample_id,
            capability=capability,
            owner=OWNER_FUNCSCAN,
            action="DISPATCH_ADAPTER",
            adapter="funcscan",
            reason="assembled FASTA context available; FUNCScan owns this screening",
            context={"input_mode": "genome"},
        )

    if capdef.owner == OWNER_MAG:
        if not sample.has_raw_reads:
            return CapabilityDecision(
                sample_id=sample.sample_id,
                capability=capability,
                owner=OWNER_MAG,
                action="DEFER",
                adapter=None,
                reason=(
                    "MAG05 must assemble and bin from a raw-read pair, which "
                    "this sample does not provide"
                ),
                context={},
            )
        mode = (
            "raw_reads_plus_assembly" if sample.has_assembly_input else "raw_reads"
        )
        return CapabilityDecision(
            sample_id=sample.sample_id,
            capability=capability,
            owner=OWNER_MAG,
            action="DISPATCH_ADAPTER",
            adapter="mag",
            reason=(
                "raw-read pair present"
                + ("; caller-supplied assembly is reused, not re-assembled" if sample.has_assembly_input else "")
            ),
            context={"input_mode": mode},
        )

    if capdef.owner == OWNER_TAXPROFILER:
        if capability in declared:
            return CapabilityDecision(
                sample_id=sample.sample_id,
                capability=capability,
                owner=OWNER_TAXPROFILER,
                action="REUSE_PARENT",
                adapter=None,
                reason=(
                    "the parent declares an authoritative result for this "
                    "TaxProfiler-owned capability; the adapter must not "
                    "duplicate it"
                ),
                context={},
            )
        if not sample.has_raw_reads:
            return CapabilityDecision(
                sample_id=sample.sample_id,
                capability=capability,
                owner=OWNER_TAXPROFILER,
                action="DEFER",
                adapter=None,
                reason=(
                    "read-level taxonomic profiling profiles a raw-read pair, "
                    "which this sample does not provide"
                ),
                context={},
            )
        return CapabilityDecision(
            sample_id=sample.sample_id,
            capability=capability,
            owner=OWNER_TAXPROFILER,
            action="DISPATCH_ADAPTER",
            adapter="taxprofiler",
            reason="raw-read pair present; TaxProfiler owns read-level profiling",
            context={"input_mode": "reads"},
        )

    if capdef.owner == OWNER_INPUT:
        if sample.has_assembly_input or sample.has_fasta:
            return CapabilityDecision(
                sample_id=sample.sample_id,
                capability=capability,
                owner=OWNER_INPUT,
                action="REUSE_INPUT",
                adapter=None,
                reason=(
                    "assembled genome already provided as "
                    + ("assembly input" if sample.has_assembly_input else "FASTA input")
                    + "; nothing for an adapter to assemble"
                ),
                context={},
            )
        if sample.has_raw_reads:
            return CapabilityDecision(
                sample_id=sample.sample_id,
                capability=capability,
                owner=OWNER_INPUT,
                action="DISPATCH_ADAPTER",
                adapter="mag",
                reason="raw reads present; MAG05 assembles the genome",
                context={"input_mode": "raw_reads"},
            )
        return CapabilityDecision(
            sample_id=sample.sample_id,
            capability=capability,
            owner=OWNER_INPUT,
            action="DEFER",
            adapter=None,
            reason="no assembled genome and no raw-read pair to assemble from",
            context={},
        )

    raise PlannerError(
        f"capability {capability!r} has a catalog owner {capdef.owner!r} "
        "with no decision rule"
    )


def _samples_view(samples: List[SampleContext], decisions: List[CapabilityDecision]) -> List[Dict[str, Any]]:
    view = []
    for sample in samples:
        funcscan = sorted(
            decision.capability
            for decision in decisions
            if decision.sample_id == sample.sample_id
            and decision.action == "DISPATCH_ADAPTER"
            and decision.adapter == "funcscan"
        )
        mag = next(
            (
                decision
                for decision in decisions
                if decision.sample_id == sample.sample_id
                and decision.capability == "mag"
            ),
            None,
        )
        if mag is None or mag.action != "DISPATCH_ADAPTER":
            mag_view = None
        else:
            mag_view = {"dispatch": True, "input_mode": mag.context["input_mode"]}
        # MAG-derived FUNCScan authorization: the requested FUNCScan-owned
        # capabilities that DEFERred for lack of an assembled FASTA, on a
        # reads-only sample whose MAG05 dispatch will produce the assembly.
        # A sample WITH an original FASTA always resolves through `funcscan`
        # above, so `funcscan_from_mag` stays empty and no sample is ever
        # screened twice. Parent-declared results (REUSE_PARENT) are
        # excluded: the parent is authoritative for those.
        if (
            sample.has_raw_reads
            and not sample.has_fasta
            and mag_view is not None
        ):
            funcscan_from_mag = sorted(
                decision.capability
                for decision in decisions
                if decision.sample_id == sample.sample_id
                and decision.action == "DEFER"
                and decision.owner == OWNER_FUNCSCAN
                and decision.capability in FUNCSCAN_DISPATCHABLE
            )
        else:
            funcscan_from_mag = []
        taxprofiler = sorted(
            decision.capability
            for decision in decisions
            if decision.sample_id == sample.sample_id
            and decision.action == "DISPATCH_ADAPTER"
            and decision.adapter == "taxprofiler"
        )
        view.append(
            {
                "sample_id": sample.sample_id,
                "genome_id": "",
                "funcscan": funcscan,
                "funcscan_from_mag": funcscan_from_mag,
                "taxprofiler": taxprofiler,
                "mag": mag_view,
            }
        )
    return view


def plan(request: Dict[str, Any]) -> Dict[str, Any]:
    """Compute a full capability plan for one workflow request.

    Returns the deterministic plan mapping (`decisions` sorted by sample_id
    then capability; `samples` in request order, which is already sorted by
    sample_id). Raises PlannerError for any request the catalog cannot answer.

    Parameters:
        request -- the plan-request mapping described in the module docstring.
    Returns:
        the plan mapping consumed by the Nextflow request producers.
    """
    _require_version(request)
    requested = _validate_requested(request)
    samples = _parse_samples(request)
    enabled_parent_stages = _enabled_parent_stages(request)

    decisions: List[CapabilityDecision] = []
    for sample in samples:
        declared = _declared_parent_results(sample, enabled_parent_stages)
        target = requested + _auto_capabilities(sample, requested)
        for capability in target:
            decisions.append(_decide(sample, capability, declared))

    decisions.sort(key=lambda decision: (decision.sample_id, decision.capability))

    return {
        "version": PLAN_VERSION,
        "decisions": [dataclasses.asdict(decision) for decision in decisions],
        "samples": _samples_view(samples, decisions),
    }


def _read_request(path: str) -> Dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as fh:
            loaded = json.load(fh)
    except (OSError, ValueError) as exc:
        raise PlannerError(f"cannot read request {path!r}: {exc}") from exc
    if not isinstance(loaded, dict):
        raise PlannerError(f"request {path!r} is not a JSON mapping")
    return loaded


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="capability_planner.py",
        description=(
            "Single decision source for adapter capability selection. "
            "The catalog (owners, adapters, parent stages) and the action "
            "vocabulary are fixed policy; this program is a pure function of "
            "its request JSON."
        ),
    )
    parser.add_argument(
        "--version", action="version", version=f"capability_planner {__version__}"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    plan_parser = subparsers.add_parser("plan", help="compute a capability plan")
    plan_parser.add_argument("--request", required=True, help="plan-request JSON file")
    plan_parser.add_argument("--output", required=True, help="plan JSON output file")

    args = parser.parse_args(argv)

    if args.command == "plan":
        try:
            result = plan(_read_request(args.request))
        except PlannerError as exc:
            sys.stderr.write(f"capability_planner: {exc}\n")
            return 2
        try:
            with open(args.output, "w", encoding="utf-8") as fh:
                json.dump(result, fh, indent=2, sort_keys=True)
                fh.write("\n")
        except OSError as exc:
            sys.stderr.write(f"capability_planner: cannot write {args.output!r}: {exc}\n")
            return 2
        return 0

    parser.print_help(sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())