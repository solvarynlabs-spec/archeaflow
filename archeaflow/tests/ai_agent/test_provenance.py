"""Tests for provenance reading and the frozen conflict model.

The provenance fixture below is taken from a real published run directory so
the parser is exercised against the shape ArcheaFlow actually writes, not a
shape invented for the tests.
"""

from __future__ import annotations

import pytest

from ai_agent.errors import ParseError
from ai_agent.provenance import (
    CANONICAL_PROVENANCE,
    ROOT_PROVENANCE,
    ProvenanceDivergence,
    ProvenanceStanding,
    inspect_provenance,
    parse_simple_yaml,
    read_provenance,
)

# Observed shape: run block with a full command line, then a databases block
# with fingerprint/status/path metadata.
PROVENANCE_TEXT = """# ArcheaFlow run provenance
run:
  run_id: a629da09-4577-452a-83ef-564ef3f1795f
  run_id_short: a629da09
  started_at: 2026-09-29T15:34:12.940903+01:00
  pipeline_version: 0.1.0-dev
  nextflow_version: 26.04.6
  container_engine: docker
  command_line: nextflow run . -profile real,docker -ansi-log false
databases:
  dbcan:
    path: /Users/example/db/archeaflow/dbcan
    status: FINGERPRINTED
    fingerprint: 5966cc0b03815c8c68e0824af6a3ea6904b770c03cd25289812d2642fed38374
    file_count: 14
    total_bytes: 5244393797
    stamped_at: 2026-08-24T19:39:15+00:00
  checkm2:
    path: /Users/example/db/archeaflow/checkm2/CheckM2_database
    status: FINGERPRINTED
    fingerprint: ecd0f7c0df14e385c1bf403f1567250513b420e979255530db8a7fe5eae2d5e2
    file_count: 1
    total_bytes: 3082500605
    stamped_at: 2026-08-25T06:04:57+00:00
  kraken2:
    path: /Users/example/db/archeaflow/kraken2_standard8
    status: LISTED
    file_count: 19
    total_bytes: 14585478293
"""


def write(run_dir, name, text=PROVENANCE_TEXT):
    path = run_dir / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


# Parser --------------------------------------------------------------------


def test_parses_observed_shape():
    doc = parse_simple_yaml(PROVENANCE_TEXT, path="provenance.yml")
    assert doc["run"]["run_id"] == "a629da09-4577-452a-83ef-564ef3f1795f"
    assert doc["run"]["pipeline_version"] == "0.1.0-dev"
    assert doc["run"]["container_engine"] == "docker"


def test_parses_nested_database_block():
    doc = parse_simple_yaml(PROVENANCE_TEXT, path="provenance.yml")
    assert doc["databases"]["dbcan"]["status"] == "FINGERPRINTED"
    assert doc["databases"]["checkm2"]["file_count"] == "1"


def test_comment_lines_are_skipped():
    doc = parse_simple_yaml("# leading comment\nrun:\n  run_id: x\n", path="p.yml")
    assert doc["run"]["run_id"] == "x"


def test_comment_is_not_always_stripped():
    """Only whole-line comments are dropped; an inline '#' may be real data."""
    doc = parse_simple_yaml("run:\n  run_id: a#b\n", path="p.yml")
    assert doc["run"]["run_id"] == "a#b"


def test_quoted_values_lose_quotes():
    doc = parse_simple_yaml("run:\n  run_id: 'abc'\n", path="p.yml")
    assert doc["run"]["run_id"] == "abc"


def test_nothing_is_coerced_to_none():
    """A literal 'null' is data the pipeline wrote, not Python None."""
    doc = parse_simple_yaml("run:\n  run_id: null\n", path="p.yml")
    assert doc["run"]["run_id"] == "null"


def test_unsupported_list_syntax_fails_closed():
    with pytest.raises(ParseError):
        parse_simple_yaml("run:\n  - a\n  - b\n", path="p.yml")


def test_excessive_nesting_fails_closed():
    with pytest.raises(ParseError):
        parse_simple_yaml(
            "databases:\n  dbcan:\n    meta:\n      deep: value\n", path="p.yml"
        )


def test_malformed_line_fails_closed():
    with pytest.raises(ParseError):
        parse_simple_yaml("run:\n  not_a_pair\n", path="p.yml")


# Record --------------------------------------------------------------------


def test_missing_file_is_absent_not_an_error(tmp_path):
    record = read_provenance(tmp_path / ROOT_PROVENANCE, standing=ProvenanceStanding.AUTHORITATIVE)
    assert record.present is False
    assert record.document is None
    assert record.run == {}
    assert record.fingerprinted_databases() == []


def test_present_file_is_read(tmp_path):
    write(tmp_path, ROOT_PROVENANCE)
    record = read_provenance(tmp_path / ROOT_PROVENANCE, standing=ProvenanceStanding.AUTHORITATIVE)
    assert record.present is True
    assert record.run_id() == "a629da09-4577-452a-83ef-564ef3f1795f"


def test_only_fingerprinted_databases_count(tmp_path):
    """Mirrors the validator: LISTED is not FINGERPRINTED."""
    write(tmp_path, ROOT_PROVENANCE)
    record = read_provenance(tmp_path / ROOT_PROVENANCE, standing=ProvenanceStanding.AUTHORITATIVE)
    assert record.fingerprinted_databases() == ["checkm2", "dbcan"]


def test_standing_distinguishes_authority(tmp_path):
    write(tmp_path, ROOT_PROVENANCE)
    record = read_provenance(tmp_path / ROOT_PROVENANCE, standing=ProvenanceStanding.AUTHORITATIVE)
    assert record.standing is ProvenanceStanding.AUTHORITATIVE
    assert record.standing is not ProvenanceStanding.SECONDARY


# Divergence ----------------------------------------------------------------


def test_both_present_and_agreeing(tmp_path):
    write(tmp_path, ROOT_PROVENANCE)
    write(tmp_path, CANONICAL_PROVENANCE)
    conflict = inspect_provenance(tmp_path)
    assert conflict.divergence is ProvenanceDivergence.NONE
    assert conflict.authoritative_available is True
    assert conflict.is_unresolved is False
    assert conflict.requires_provenance_note is False


def test_both_present_and_disagreeing(tmp_path):
    write(tmp_path, ROOT_PROVENANCE)
    write(tmp_path, CANONICAL_PROVENANCE, PROVENANCE_TEXT.replace("0.1.0-dev", "0.2.0-dev"))
    conflict = inspect_provenance(tmp_path)
    assert conflict.divergence is ProvenanceDivergence.CONFLICTING
    assert "pipeline_version" in conflict.fields_differing
    assert conflict.is_unresolved is True


def test_root_absent_canonical_only_is_the_observed_real_layout(tmp_path):
    """The inspected run has canonical/provenance.yml but no root record."""
    write(tmp_path, CANONICAL_PROVENANCE)
    conflict = inspect_provenance(tmp_path)
    assert conflict.divergence is ProvenanceDivergence.ROOT_ABSENT_CANONICAL_ONLY
    assert conflict.authoritative_available is False
    assert conflict.canonical.present is True
    assert conflict.requires_provenance_note is True


def test_root_absent_is_not_a_conflict(tmp_path):
    """Frozen decision: ROOT_ABSENT_CANONICAL_ONLY is UNVERIFIED, not conflicting."""
    write(tmp_path, CANONICAL_PROVENANCE)
    assert inspect_provenance(tmp_path).divergence is not ProvenanceDivergence.CONFLICTING


def test_root_absent_note_names_the_asymmetry(tmp_path):
    write(tmp_path, CANONICAL_PROVENANCE)
    note = inspect_provenance(tmp_path).note()
    assert "authoritative" in note
    assert "canonical/provenance.yml" in note


def test_canonical_absent_root_only(tmp_path):
    write(tmp_path, ROOT_PROVENANCE)
    conflict = inspect_provenance(tmp_path)
    assert conflict.divergence is ProvenanceDivergence.CANONICAL_ABSENT_ROOT_ONLY
    assert conflict.authoritative_available is True


def test_neither_present(tmp_path):
    conflict = inspect_provenance(tmp_path)
    assert conflict.divergence is ProvenanceDivergence.ROOT_ABSENT_CANONICAL_ONLY
    assert conflict.authoritative_available is False
    assert conflict.is_unresolved is True


def test_missing_field_in_one_record_counts_as_difference(tmp_path):
    write(tmp_path, ROOT_PROVENANCE)
    write(tmp_path, CANONICAL_PROVENANCE, PROVENANCE_TEXT.replace("  nextflow_version: 26.04.6\n", ""))
    conflict = inspect_provenance(tmp_path)
    assert conflict.divergence is ProvenanceDivergence.CONFLICTING
    assert "nextflow_version" in conflict.fields_differing


def test_secondary_never_overrides_root(tmp_path):
    """Even identical-content aside, authority is a property of position."""
    write(tmp_path, ROOT_PROVENANCE)
    write(tmp_path, CANONICAL_PROVENANCE)
    conflict = inspect_provenance(tmp_path)
    assert conflict.root.standing is ProvenanceStanding.AUTHORITATIVE
    assert conflict.canonical.standing is ProvenanceStanding.SECONDARY


def test_conflicting_note_lists_the_fields(tmp_path):
    write(tmp_path, ROOT_PROVENANCE)
    write(tmp_path, CANONICAL_PROVENANCE, PROVENANCE_TEXT.replace("docker", "singularity"))
    note = inspect_provenance(tmp_path).note()
    assert "container_engine" in note
    assert "not reconciled" in note