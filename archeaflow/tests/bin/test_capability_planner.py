"""Tests for capability_planner.py (Stage 2D, D1).

The planner is the single decision source for adapter capability selection. It
is a pure function of its request JSON, so every decision rule the integration
tests can only observe indirectly is exercised here directly: ownership vs
availability, the duplicate-execution rule (always ON), deterministic ordering,
and the taxonomy overlap decision.
"""

import dataclasses
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bin"))
import capability_planner as cp  # noqa: E402

PLANNER = Path(__file__).resolve().parents[2] / "bin" / "capability_planner.py"


def _req(samples, requested=("amp", "arg", "bgc"), parent_stages=None, **extra):
    body = {
        "version": 1,
        "requested_capabilities": list(requested),
        "run_context": {"parent_stages": parent_stages or {}},
        "samples": list(samples),
    }
    body.update(extra)
    return body


def _sample(sample_id="s1", fasta=False, reads=False, assembly=False, parent_results=None):
    sample = {"sample_id": sample_id,
              "has_fasta": fasta,
              "has_raw_reads": reads,
              "has_assembly_input": assembly}
    if parent_results is not None:
        sample["parent_results"] = parent_results
    return sample


def _decisions(result):
    return {(d["sample_id"], d["capability"]): d for d in result["decisions"]}


def _funcscan(result, sample_id="s1"):
    return result["samples"][[s["sample_id"] for s in result["samples"]].index(sample_id)]["funcscan"]


class TestFuncscanOwnedCapabilities:
    def test_amp_with_assembled_fasta_dispatches_funcscan(self):
        result = cp.plan(_req([_sample(fasta=True)]))
        decision = _decisions(result)[("s1", "amp")]
        assert decision["action"] == cp.ACTIONS[2]  # DISPATCH_ADAPTER
        assert decision["adapter"] == "funcscan"
        assert decision["owner"] == cp.OWNER_FUNCSCAN
        assert decision["context"] == {"input_mode": "genome"}
        assert _funcscan(result) == ["amp", "arg", "bgc"]

    def test_amp_without_assembled_fasta_defers(self):
        result = cp.plan(_req([_sample(reads=True)]))
        decision = _decisions(result)[("s1", "amp")]
        assert decision["action"] == "DEFER"
        assert decision["adapter"] is None
        assert "assembled FASTA" in decision["reason"]
        # A deferred capability is not dispatched: the funcscan slice is empty.
        assert _funcscan(result) == []

    def test_arg_and_bgc_only_selection(self):
        result = cp.plan(_req([_sample(fasta=True)], requested=["arg"]))
        assert _funcscan(result) == ["arg"]

    def test_empty_selection_dispatches_nothing(self):
        result = cp.plan(_req([_sample(fasta=True)], requested=[]))
        assert _funcscan(result) == []


class TestParentOwnedCapabilities:
    def test_cazyme_with_enabled_parent_reuses_parent_result(self):
        result = cp.plan(_req(
            [_sample(fasta=True)], requested=["cazyme"],
            parent_stages={"dbcan": True},
        ))
        decision = _decisions(result)[("s1", "cazyme")]
        assert decision["action"] == "REUSE_PARENT"
        assert decision["owner"] == cp.OWNER_ARCHEAFLOW
        assert decision["adapter"] is None
        assert "dbcan" in decision["reason"]
        # Reuse suppresses the duplicate execution path: no FUNCScan dispatch.
        assert _funcscan(result) == []

    def test_parent_result_suppresses_duplicate(self):
        result = cp.plan(_req(
            [_sample(fasta=True)], requested=["cazyme", "amp"],
            parent_stages={"dbcan": True},
        ))
        decisions = _decisions(result)
        assert decisions[("s1", "cazyme")]["action"] == "REUSE_PARENT"
        assert decisions[("s1", "amp")]["action"] == "DISPATCH_ADAPTER"
        assert _funcscan(result) == ["amp"]

    def test_cazyme_with_disabled_parent_blocks_never_delegates(self):
        result = cp.plan(_req([_sample(fasta=True)], requested=["cazyme"]))
        decision = _decisions(result)[("s1", "cazyme")]
        assert decision["action"] == "BLOCKED"
        assert decision["adapter"] is None
        assert "ArcheaFlow-owned" in decision["reason"]
        assert _funcscan(result) == []

    def test_cazyme_without_fasta_defers(self):
        result = cp.plan(_req(
            [_sample(reads=True)], requested=["cazyme"],
            parent_stages={"dbcan": True},
        ))
        decision = _decisions(result)[("s1", "cazyme")]
        assert decision["action"] == "DEFER"
        assert decision["reason"].startswith("CAZyme annotation")

    def test_explicit_parent_results_override_run_declaration(self):
        # The per-sample override is the documented seam a runtime results
        # registry will feed. It applies verbatim even when the run-level
        # parent stage appears disabled.
        result = cp.plan(_req(
            [_sample(fasta=True, parent_results=["cazyme", "sulfatase"])],
            requested=["cazyme"],
            parent_stages={},
        ))
        decisions = _decisions(result)
        assert decisions[("s1", "cazyme")]["action"] == "REUSE_PARENT"
        # Unknown capabilities in the override fail loud rather than silently
        # being ignored.
        with pytest.raises(cp.PlannerError) as exc:
            cp.plan(_req(
                [_sample(fasta=True, parent_results=["not_a_capability"])],
                requested=[],
            ))
        assert "unknown parent result" in str(exc.value)

    def test_sulfatase_substrate_cgc_parent_owned(self):
        requested = ["sulfatase", "substrate", "cgc", "cazyme"]
        result = cp.plan(_req(
            [_sample(fasta=True)], requested=requested,
            parent_stages={"dbcan": True},
        ))
        decisions = _decisions(result)
        for capability in requested:
            assert decisions[("s1", capability)]["action"] == "REUSE_PARENT"
        assert _funcscan(result) == []


class TestTaxonomyOverlap:
    def test_taxonomy_reuses_parent_when_gtdbtk_enabled(self):
        result = cp.plan(_req(
            [_sample(fasta=True)], requested=["taxonomy"],
            parent_stages={"qc": True, "gtdbtk": True},
        ))
        decision = _decisions(result)[("s1", "taxonomy")]
        assert decision["action"] == "REUSE_PARENT"
        assert "GTDB-Tk" in decision["reason"]

    def test_taxonomy_blocks_when_gtdbtk_disabled(self):
        result = cp.plan(_req([_sample(fasta=True)], requested=["taxonomy"]))
        decision = _decisions(result)[("s1", "taxonomy")]
        assert decision["action"] == "BLOCKED"
        assert decision["adapter"] is None
        # The decision names the bin-level boundary: MAG05 taxonomy is a
        # different biological level, never dispatched at this seam.
        assert "bin-level" in decision["reason"]
        assert _funcscan(result) == []

    def test_taxonomy_defers_without_fasta_even_when_gtdbtk_enabled(self):
        result = cp.plan(_req(
            [_sample(reads=True)], requested=["taxonomy"],
            parent_stages={"qc": True, "gtdbtk": True},
        ))
        decision = _decisions(result)[("s1", "taxonomy")]
        assert decision["action"] == "DEFER"


class TestMAGAndAssembly:
    def test_assembly_missing_but_raw_reads_present_dispatches_mag(self):
        result = cp.plan(_req([_sample(reads=True)]))
        mag = _decisions(result)[("s1", "mag")]
        assert mag["action"] == "DISPATCH_ADAPTER"
        assert mag["adapter"] == "mag"
        assert mag["context"] == {"input_mode": "raw_reads"}
        assert result["samples"][0]["mag"] == {"dispatch": True, "input_mode": "raw_reads"}

    def test_explicit_assembly_reuses_input(self):
        result = cp.plan(_req([_sample(reads=True, assembly=True)]))
        assembly = _decisions(result)[("s1", "assembly")]
        assert assembly["action"] == "REUSE_INPUT"
        assert "assembly input" in assembly["reason"]
        # ... and MAG05 still runs over the reads, reusing the assembly.
        mag = _decisions(result)[("s1", "mag")]
        assert mag["action"] == "DISPATCH_ADAPTER"
        assert mag["context"] == {"input_mode": "raw_reads_plus_assembly"}
        assert result["samples"][0]["mag"]["input_mode"] == "raw_reads_plus_assembly"

    def test_explicit_fasta_reuses_assembly_input(self):
        result = cp.plan(_req([_sample(fasta=True)]))
        assembly = _decisions(result)[("s1", "assembly")]
        assert assembly["action"] == "REUSE_INPUT"
        assert "FASTA input" in assembly["reason"]

    def test_mag_without_raw_reads_defers(self):
        result = cp.plan(_req([_sample(fasta=True)], requested=["mag"]))
        decision = _decisions(result)[("s1", "mag")]
        assert decision["action"] == "DEFER"
        assert "raw-read pair" in decision["reason"]

    def test_fasta_and_reads_on_same_sample_dispatch_both_adapters(self):
        result = cp.plan(_req([_sample(fasta=True, reads=True)]))
        decisions = _decisions(result)
        assert decisions[("s1", "amp")]["action"] == "DISPATCH_ADAPTER"
        assert decisions[("s1", "mag")]["action"] == "DISPATCH_ADAPTER"
        assert _funcscan(result) == ["amp", "arg", "bgc"]
        assert result["samples"][0]["mag"] == {"dispatch": True, "input_mode": "raw_reads"}


class TestRobustnessAndDeterminism:
    def test_duplicate_requested_capabilities_collapse(self):
        result = cp.plan(_req([_sample(fasta=True)],
                              requested=["amp", "amp", "arg", "BGC"]))
        decisions = _decisions(result)
        assert {"amp", "arg", "bgc"} <= set(
            decision["capability"]
            for (sample_id, _capability), decision in decisions.items()
            if sample_id == "s1"
        )
        assert _funcscan(result) == ["amp", "arg", "bgc"]

    def test_capability_names_normalize_consistently(self):
        result = cp.plan(_req([_sample(fasta=True)], requested=["AMP", " Arg "]))
        assert _funcscan(result) == ["amp", "arg"]

    def test_unknown_capability_fails_loud(self):
        with pytest.raises(cp.PlannerError) as exc:
            cp.plan(_req([_sample(fasta=True)], requested=["foo"]))
        assert "unknown capability" in str(exc.value)
        assert "foo" in str(exc.value)

    def test_empty_sample_id_fails_loud(self):
        with pytest.raises(cp.PlannerError) as exc:
            cp.plan(_req([_sample(sample_id="  ")]))
        assert "sample_id" in str(exc.value)

    def test_duplicate_sample_id_fails_loud(self):
        with pytest.raises(cp.PlannerError) as exc:
            cp.plan(_req([_sample("s1"), _sample("s1")]))
        assert "duplicate sample_id" in str(exc.value)

    def test_unsupported_version_fails_loud(self):
        with pytest.raises(cp.PlannerError) as exc:
            cp.plan({"version": 999, "requested_capabilities": [], "samples": []})
        assert "version" in str(exc.value)

    def test_output_is_deterministic_regardless_of_input_sample_order(self):
        forward = cp.plan(_req([_sample("s2", fasta=True), _sample("s1", reads=True)]))
        reversed_input = cp.plan(_req([_sample("s1", reads=True), _sample("s2", fasta=True)]))
        assert json.dumps(forward, sort_keys=True) == json.dumps(reversed_input, sort_keys=True)
        # Samples surface sorted by sample_id, decisions sorted by (sample, capability).
        assert [s["sample_id"] for s in forward["samples"]] == ["s1", "s2"]
        pairs = [(d["sample_id"], d["capability"]) for d in forward["decisions"]]
        assert pairs == sorted(pairs)

    def test_decisions_are_immutable_records(self):
        result = cp.plan(_req([_sample(fasta=True)]))
        for raw in result["decisions"]:
            decision = cp.CapabilityDecision(**raw)
            with pytest.raises(dataclasses.FrozenInstanceError):
                decision.action = "BLOCKED"

    def test_auto_mag_not_duplicated_by_explicit_request(self):
        result = cp.plan(_req([_sample(reads=True)], requested=["mag"]))
        mags = [
            decision
            for decision in result["decisions"]
            if decision["capability"] == "mag" and decision["sample_id"] == "s1"
        ]
        assert len(mags) == 1
        assert mags[0]["action"] == "DISPATCH_ADAPTER"