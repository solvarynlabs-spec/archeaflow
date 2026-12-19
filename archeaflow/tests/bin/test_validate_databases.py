"""Tests for bin/validate_databases.py.

The property that matters most: the validator must NEVER report a state it
has not actually established. Directory inspection can reach
STRUCTURALLY_VALID and no further; EXECUTED / OUTPUT_VALIDATED /
PRODUCTION_READY require the pipeline to run, and no arrangement of files on
disk may produce them.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
VALIDATOR = REPO / "bin" / "validate_databases.py"

sys.path.insert(0, str(REPO / "bin"))
import validate_databases as vd  # noqa: E402

# The required set reflects OBSERVED dbCAN 5.1.2 behaviour, not just its
# constants: step-1 components (first three) fail SILENTLY into an empty
# overview.tsv, and step-2 components (last four) crash the run outright.
DBCAN_REQUIRED = ["dbCAN.hmm", "dbCAN-sub.hmm", "CAZy.dmnd",
                  "TCDB.dmnd", "STP.hmm", "sulfatlas_db.dmnd",
                  "peptidase_db.dmnd"]
DBCAN_OPTIONAL = ["PUL.dmnd", "dbCAN-PUL.xlsx", "fam-substrate-mapping.tsv",
                  "TF.hmm"]


def make_db(tmp_path, name, files, size=2_000_000):
    d = tmp_path / name
    d.mkdir(parents=True, exist_ok=True)
    for f in files:
        (d / f).write_bytes(b"x" * size)
    return str(d)


def run(tmp_path, **paths):
    argv = [sys.executable, str(VALIDATOR), "-o", str(tmp_path / "report")]
    for param, value in paths.items():
        argv += [f"--{param.replace('_', '-')}", value]
    proc = subprocess.run(argv, capture_output=True, text=True)
    report = json.loads((tmp_path / "report.json").read_text())
    return proc, {d["name"]: d for d in report["databases"]}


def state_of(entry):
    return entry["state"]


# --- the central guarantee --------------------------------------------------

def test_a_complete_database_stops_at_structurally_valid(tmp_path):
    # Every file present and non-empty is still NOT proof the tool can use it.
    path = make_db(tmp_path, "dbcan", DBCAN_REQUIRED + DBCAN_OPTIONAL)
    _, dbs = run(tmp_path, dbcan_db=path)
    assert state_of(dbs["dbCAN"]) == vd.STRUCTURALLY_VALID


def test_no_arrangement_of_files_reaches_production_ready(tmp_path):
    path = make_db(tmp_path, "dbcan", DBCAN_REQUIRED + DBCAN_OPTIONAL)
    _, dbs = run(tmp_path, dbcan_db=path)
    for entry in dbs.values():
        assert entry["state"] not in (
            vd.EXECUTED, vd.OUTPUT_VALIDATED, vd.PRODUCTION_READY)


# --- failure detection ------------------------------------------------------

def test_missing_required_component_is_an_error(tmp_path):
    path = make_db(tmp_path, "dbcan", ["dbCAN.hmm", "dbCAN-sub.hmm"])
    proc, dbs = run(tmp_path, dbcan_db=path)
    assert state_of(dbs["dbCAN"]) == vd.ACQUIRED
    assert any("CAZy.dmnd" in e for e in dbs["dbCAN"]["errors"])
    assert proc.returncode == 1


def test_empty_required_component_is_an_error(tmp_path):
    path = make_db(tmp_path, "dbcan", DBCAN_REQUIRED)
    (Path(path) / "CAZy.dmnd").write_bytes(b"")   # present but 0 bytes
    _, dbs = run(tmp_path, dbcan_db=path)
    assert any("EMPTY" in e for e in dbs["dbCAN"]["errors"])


def test_empty_directory_is_an_error(tmp_path):
    path = tmp_path / "empty"
    path.mkdir()
    _, dbs = run(tmp_path, dbcan_db=str(path))
    assert state_of(dbs["dbCAN"]) == vd.DECLARED
    assert any("empty" in e for e in dbs["dbCAN"]["errors"])


def test_a_file_where_a_directory_is_required_is_an_error(tmp_path):
    f = tmp_path / "notadir"
    f.write_text("x")
    _, dbs = run(tmp_path, dbcan_db=str(f))
    assert any("not a directory" in e for e in dbs["dbCAN"]["errors"])


def test_a_nonexistent_path_is_an_error(tmp_path):
    _, dbs = run(tmp_path, dbcan_db=str(tmp_path / "nope"))
    assert any("does not exist" in e for e in dbs["dbCAN"]["errors"])


def test_unconfigured_database_is_not_configured(tmp_path):
    _, dbs = run(tmp_path, dbcan_db=make_db(tmp_path, "d", DBCAN_REQUIRED))
    assert state_of(dbs["Kraken2"]) == vd.NOT_CONFIGURED


# --- warnings that must not become failures ---------------------------------

def test_missing_optional_component_warns_but_still_validates(tmp_path):
    path = make_db(tmp_path, "dbcan", DBCAN_REQUIRED)
    proc, dbs = run(tmp_path, dbcan_db=path)
    assert state_of(dbs["dbCAN"]) == vd.STRUCTURALLY_VALID
    assert any("optional" in w for w in dbs["dbCAN"]["warnings"])
    assert proc.returncode == 0


def test_placeholder_sized_tree_warns_rather_than_fails(tmp_path):
    path = make_db(tmp_path, "dbcan", DBCAN_REQUIRED, size=10)
    _, dbs = run(tmp_path, dbcan_db=path)
    assert state_of(dbs["dbCAN"]) == vd.STRUCTURALLY_VALID
    assert any("placeholder" in w for w in dbs["dbCAN"]["warnings"])


def test_production_database_inside_the_fixture_tree_is_flagged(tmp_path):
    # Guards a real mistake: a multi-GB database placed at
    # tests/workflow/test_data/dummy_db/ will be picked up by `git add`.
    path = make_db(tmp_path, "tests/workflow/test_data/dummy_db/dbcan",
                   DBCAN_REQUIRED)
    _, dbs = run(tmp_path, dbcan_db=path)
    assert any("fixture tree" in w for w in dbs["dbCAN"]["warnings"])


def test_a_database_with_no_verified_layout_says_so(tmp_path):
    # InterProScan's expected layout was never verified against a prepared
    # data directory. The validator must admit that rather than implying a
    # structural check it did not perform.
    path = make_db(tmp_path, "ips", ["something"])
    _, dbs = run(tmp_path, interproscan_db=path)
    assert any("not verified" in w or "only 'non-empty directory'" in w
               for w in dbs["InterProScan"]["warnings"])


# --- registry integrity -----------------------------------------------------

def test_registry_covers_all_seven_databases():
    assert len(vd.REGISTRY) == 7
    assert {e["param"] for e in vd.REGISTRY} == {
        "dbcan_db", "eggnog_db", "interproscan_db", "gtdbtk_db",
        "checkm2_db", "busco_lineage", "kraken2_db"}


def test_every_registry_entry_declares_its_marker_confidence():
    for entry in vd.REGISTRY:
        assert entry["confidence"] in {"source", "docs", "layout"}, entry["name"]


def test_dbcan_required_set_covers_both_silent_and_crashing_failures():
    # Step-1 components fail silently (empty overview.tsv); step-2 components
    # crash. Both must be required, for different reasons.
    entry = next(e for e in vd.REGISTRY if e["param"] == "dbcan_db")
    assert entry["confidence"] == "source"
    required = set(entry["required"])
    assert {"dbCAN.hmm", "dbCAN-sub.hmm", "CAZy.dmnd"} <= required, "step 1"
    assert {"TCDB.dmnd", "STP.hmm", "sulfatlas_db.dmnd",
            "peptidase_db.dmnd"} <= required, "step 2"


def test_substrate_only_components_are_not_required():
    # Without these, CAZyme annotation is still valid -- only substrate
    # prediction is lost. Blocking the run would be disproportionate.
    entry = next(e for e in vd.REGISTRY if e["param"] == "dbcan_db")
    assert "PUL.dmnd" in entry["optional"]
    assert "fam-substrate-mapping.tsv" in entry["optional"]


def test_every_entry_has_an_acquisition_command():
    for entry in vd.REGISTRY:
        assert entry["acquire"], entry["name"]


@pytest.mark.parametrize("param", ["dbcan_db", "kraken2_db", "eggnog_db"])
def test_registry_entries_name_how_the_database_is_passed(param):
    entry = next(e for e in vd.REGISTRY if e["param"] == param)
    assert entry["consumed_as"]
