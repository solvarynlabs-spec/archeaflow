"""Tests for bin/collate_versions.py and bin/versions_yaml.py.

The property that matters: version collation must work in EVERY execution
mode, including a `-stub` run with no container and no conda environment.
That means no third-party import — the only interpreter guaranteed to be
present is the host's bare python3, and macOS's system python3 ships no
PyYAML. That gap made SOFTWARE_VERSIONS the single failing process in an
otherwise complete 33-process stub run.
"""

import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
COLLATE = REPO / "bin" / "collate_versions.py"

sys.path.insert(0, str(REPO / "bin"))
from versions_yaml import dump_yaml, parse_versions_yaml  # noqa: E402


def _no_pyyaml_env(tmp_path):
    """An environment where `import yaml` raises, as on macOS system python3."""
    import os
    blocker = tmp_path / "noyaml"
    blocker.mkdir(exist_ok=True)
    (blocker / "yaml.py").write_text('raise ImportError("PyYAML unavailable")\n')
    env = dict(os.environ)
    env["PYTHONPATH"] = str(blocker)
    return env


def _versions_files(tmp_path):
    a = tmp_path / "a.yml"
    a.write_text('"ARCHEAFLOW:QC:GENOME_QC:GTDBTK":\n    gtdbtk: 2.7.2\n')
    b = tmp_path / "b.yml"
    b.write_text('"ARCHEAFLOW:FUNCTIONAL_ANNOTATION:DBCAN":\n    dbcan: 5.1.2\n')
    return [str(a), str(b)]


def _run(tmp_path, extra=None, env=None):
    argv = [sys.executable, str(COLLATE), "--inputs", *_versions_files(tmp_path),
            "--pipeline-name", "archeaflow", "--pipeline-version", "0.1.0-dev",
            "--nextflow-version", "26.04.6", "--container-engine", "none",
            "--run-id", "abc", "--stub-run", "false",
            "--out", str(tmp_path / "software_versions.yml"),
            "--out-mqc", str(tmp_path / "software_versions_mqc.yml")]
    if extra:
        argv += extra
    return subprocess.run(argv, capture_output=True, text=True, env=env)


# --- the regression that motivated this ------------------------------------

def test_collation_works_without_pyyaml(tmp_path):
    proc = _run(tmp_path, env=_no_pyyaml_env(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "software_versions.yml").exists()


def test_stub_run_works_without_pyyaml(tmp_path):
    proc = _run(tmp_path, extra=["--stub-run", "true"],
                env=_no_pyyaml_env(tmp_path))
    assert proc.returncode == 0, proc.stderr
    assert "execution: stub" in (tmp_path / "software_versions.yml").read_text()


def test_collate_imports_no_third_party_module():
    # Guards the property directly: a future `import requests` here would
    # break stub runs again, and this test says so before Nextflow does.
    #
    # Parsed with `ast` rather than grepped, because the file legitimately
    # MENTIONS `import yaml` in the comment explaining why it no longer does
    # one -- a substring check flags that explanation as the defect it warns
    # about.
    import ast
    tree = ast.parse(COLLATE.read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])

    stdlib_and_local = {
        "argparse", "os", "sys", "json", "csv", "pathlib", "typing",
        "versions_yaml",
    }
    third_party = imported - stdlib_and_local
    assert not third_party, (
        f"collate_versions.py must import nothing outside the standard "
        f"library: it runs under the host's bare python3 during a -stub run. "
        f"Offending import(s): {sorted(third_party)}"
    )


# --- content correctness ---------------------------------------------------

def test_stub_run_is_marked_and_warned(tmp_path):
    _run(tmp_path, extra=["--stub-run", "true"])
    text = (tmp_path / "software_versions.yml").read_text()
    assert "execution: stub" in text
    assert "stub_run_warning" in text
    assert "not evidence of tool execution" in text or "Do not cite" in text


def test_real_run_is_marked_real(tmp_path):
    _run(tmp_path)
    assert "execution: real" in (tmp_path / "software_versions.yml").read_text()


def test_every_supplied_process_appears(tmp_path):
    _run(tmp_path)
    text = (tmp_path / "software_versions.yml").read_text()
    assert "GTDBTK" in text and "gtdbtk: 2.7.2" in text
    assert "DBCAN" in text and "dbcan: 5.1.2" in text


def test_a_skipped_process_contributes_nothing(tmp_path):
    # The core provenance guarantee: only processes that ran appear.
    _run(tmp_path)
    text = (tmp_path / "software_versions.yml").read_text()
    assert "INTERPROSCAN" not in text


def test_malformed_versions_file_is_an_error_not_a_silent_drop(tmp_path):
    bad = tmp_path / "bad.yml"
    bad.write_text("this is not a versions file\n")
    proc = subprocess.run(
        [sys.executable, str(COLLATE), "--inputs", str(bad),
         "--pipeline-name", "a", "--pipeline-version", "b",
         "--nextflow-version", "c", "--run-id", "d",
         "--out", str(tmp_path / "o.yml"), "--out-mqc", str(tmp_path / "m.yml")],
        capture_output=True, text=True)
    assert proc.returncode != 0


# --- the YAML subset --------------------------------------------------------

def test_parse_handles_the_nf_core_shape():
    parsed = parse_versions_yaml(
        '"ARCHEAFLOW:QC:BUSCO":\n    busco: 6.1.0\n    python: "3.12"\n')
    assert parsed == {"ARCHEAFLOW:QC:BUSCO": {"busco": "6.1.0", "python": "3.12"}}


def test_parse_rejects_an_indented_entry_with_no_process_key():
    with pytest.raises(ValueError, match="before any process key"):
        parse_versions_yaml("    busco: 6.1.0\n")


def test_parse_tolerates_a_uniformly_indented_process_key_file():
    # Some modules emit the whole versions.yml inside an indented heredoc;
    # the first line is still a process key, no worse than the column-0 form.
    parsed = parse_versions_yaml(
        '    "ARCHEAFLOW:ADAPTER_INTEGRATION:ADAPTER_DISPATCH":\n'
        '        python: 3.10.18\n')
    assert parsed == {
        "ARCHEAFLOW:ADAPTER_INTEGRATION:ADAPTER_DISPATCH": {"python": "3.10.18"}
    }


def test_parse_rejects_a_process_key_without_a_colon():
    with pytest.raises(ValueError, match="ending in ':'"):
        parse_versions_yaml("ARCHEAFLOW:QC:BUSCO\n")


def test_emit_quotes_keys_containing_colons():
    # Process names are colon-separated, so they MUST be quoted or the file
    # is unreadable by anything expecting YAML.
    text = dump_yaml({"processes": {"A:B:C": {"tool": "1.0"}}})
    assert '"A:B:C":' in text


def test_round_trip_preserves_content():
    original = {"ARCHEAFLOW:QC:BUSCO": {"busco": "6.1.0"}}
    assert parse_versions_yaml(dump_yaml(original)) == original
