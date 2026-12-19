"""Focused tests: planner authorizes MAG-derived FUNCScan (fail-closed input).

Covers: reads-only MAG sample gets funcscan_from_mag; FASTA samples do
not; FASTA+reads samples never double-dispatch; parent-declared results
stay authoritative; view is deterministic.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "bin"))

from capability_planner import plan

STAGES = {"qc": True, "gtdbtk": False, "annotation": True, "dbcan": True}


def _request(samples, caps=("amp", "arg", "bgc")):
    return {
        "version": 1,
        "requested_capabilities": list(caps),
        "run_context": {"parent_stages": dict(STAGES)},
        "samples": samples,
    }


def _view(result, sample_id):
    return result["samples"][
        [s["sample_id"] for s in result["samples"]].index(sample_id)]


def _reads_only(sample_id="Guerrero_A5_10M"):
    return {"sample_id": sample_id, "has_fasta": False,
            "has_raw_reads": True, "has_assembly_input": False}


def _fasta_only(sample_id="sample1"):
    return {"sample_id": sample_id, "has_fasta": True,
            "has_raw_reads": False, "has_assembly_input": False}


class TestFuncscanFromMag:
    def test_reads_only_mag_sample_authorizes_from_mag(self):
        result = plan(_request([_reads_only()]))

        view = _view(result, "Guerrero_A5_10M")
        assert view["funcscan"] == []
        assert view["funcscan_from_mag"] == ["amp", "arg", "bgc"]
        assert view["mag"] == {"dispatch": True,
                               "input_mode": "raw_reads"}

    def test_fasta_sample_has_no_from_mag(self):
        result = plan(_request([_fasta_only()]))

        view = _view(result, "sample1")
        assert view["funcscan"] == ["amp", "arg", "bgc"]
        assert view["funcscan_from_mag"] == []
        assert view["mag"] is None

    def test_fasta_plus_reads_never_double_dispatches(self):
        both = {"sample_id": "both", "has_fasta": True,
                "has_raw_reads": True, "has_assembly_input": False}
        result = plan(_request([both]))

        view = _view(result, "both")
        assert view["funcscan"] == ["amp", "arg", "bgc"]
        # Original FASTA authoritative: no second screening via MAG.
        assert view["funcscan_from_mag"] == []
        assert view["mag"] == {"dispatch": True,
                               "input_mode": "raw_reads"}

    def test_parent_declared_result_stays_authoritative(self):
        row = _reads_only()
        row["parent_results"] = ["amp"]
        result = plan(_request([row]))

        view = _view(result, "Guerrero_A5_10M")
        assert "amp" not in view["funcscan_from_mag"]
        assert view["funcscan_from_mag"] == ["arg", "bgc"]

    def test_unrequested_capability_never_authorized(self):
        result = plan(_request([_reads_only()], caps=("amp",)))

        view = _view(result, "Guerrero_A5_10M")
        assert view["funcscan_from_mag"] == ["amp"]

    def test_no_mag_dispatch_means_no_from_mag(self):
        row = {"sample_id": "lonely", "has_fasta": False,
               "has_raw_reads": False, "has_assembly_input": False}
        result = plan(_request([row]))

        assert _view(result, "lonely")["funcscan_from_mag"] == []
