"""Static wiring contract for the Stage 7C.2-C child barrier.

The runtime behaviour is covered by the component tests; this file proves the
parent workflow cannot accidentally release a child dispatch without the
preflight receipt. It is deliberately a source contract, not a timing test:
declaration order is not a dependency, and the assertion is that the only
adapter inputs are channels combined with ``REPRODUCIBILITY_PREFLIGHT``.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / "workflows" / "archeaflow.nf"
MODULE = REPO / "modules" / "local" / "reproducibility_preflight" / "main.nf"
COMPONENT = REPO / "bin" / "reproducibility_preflight.py"
TRUST = REPO / "conf" / "database_trust.yml"
CONFIG = REPO / "nextflow.config"


def workflow_text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def test_preflight_module_is_imported_and_instantiated():
    text = workflow_text()
    assert "REPRODUCIBILITY_PREFLIGHT" in text
    assert re.search(r"include\s*\{\s*REPRODUCIBILITY_PREFLIGHT\s*\}", text)
    assert re.search(r"REPRODUCIBILITY_PREFLIGHT\(\s*\n", text)
    assert "ch_reproducibility_preflight_value = REPRODUCIBILITY_PREFLIGHT.out.report.first()" in text


def test_both_child_seams_consume_the_preflight_receipt():
    text = workflow_text()

    first = re.search(
        r"ch_requests_gated\s*=\s*ch_requests_with_identity.*?"
        r"combine\(ch_reproducibility_preflight_value\).*?"
        r"\.map\s*\{[^}]*\}",
        text,
        re.DOTALL,
    )
    assert first, "first dispatch channel is not gated on the preflight receipt"

    second = re.search(
        r"ch_mag_funcscan_requests_gated\s*=\s*ch_mag_funcscan_requests.*?"
        r"combine\(ch_reproducibility_preflight_value\).*?"
        r"\.map\s*\{[^}]*\}",
        text,
        re.DOTALL,
    )
    assert second, "MAG dispatch channel is not gated on the preflight receipt"

    assert re.search(r"ADAPTER_INTEGRATION\(\s*ch_requests_gated\s*\)", text)
    assert re.search(
        r"ADAPTER_INTEGRATION_MAG\(\s*ch_mag_funcscan_requests_gated\s*\)",
        text,
    )


def test_no_ungated_dispatch_call_remains():
    text = workflow_text()
    assert not re.search(r"ADAPTER_INTEGRATION\(\s*ch_requests_with_identity\s*\)", text)
    assert not re.search(
        r"ADAPTER_INTEGRATION_MAG\(\s*ch_mag_funcscan_requests\s*\)", text
    )


def test_requirement_builder_mirrors_enabled_stages():
    text = workflow_text()
    builder = text.split("def buildReproducibilityDatabaseRequirements", 1)[1]
    for resource_id in (
        "archeaflow.database.core.checkm2",
        "archeaflow.database.core.kraken2",
        "archeaflow.database.core.busco_lineage",
        "archeaflow.database.core.gtdbtk",
        "archeaflow.database.core.dbcan",
        "archeaflow.database.core.eggnog",
        "archeaflow.database.core.interproscan",
    ):
        assert resource_id in builder
    assert "skip_qc" in builder
    assert "skip_annotation" in builder
    assert "skip_dbcan" in builder
    assert "skip_eggnog" in builder
    assert "skip_interproscan" in builder


def test_engine_is_taken_from_nextflow_not_guessed():
    text = workflow_text()
    assert "workflow.containerEngine" in text
    assert "container_engine" in text


def test_preflight_component_never_records_or_updates_trust():
    text = COMPONENT.read_text(encoding="utf-8")
    # Loading the validator is allowed; writing a baseline or refreshing a
    # digest is not. A future edit that starts trusting its own output fails.
    assert "record_manifest(" not in text
    assert "write_manifest(" not in text
    assert "cache_updated" not in text


def test_stub_report_does_not_claim_verification():
    text = MODULE.read_text(encoding="utf-8")
    assert '"status": "STUB"' in text
    assert '"verification": "NOT_PERFORMED"' in text
    assert '"status": "PASS"' not in text


def test_default_trust_file_is_empty_and_outside_any_database_tree():
    document = yaml.safe_load(TRUST.read_text(encoding="utf-8"))
    assert document["schema"]["id"] == "archeaflow-database-trust"
    assert document["trust_anchors"] == {}
    assert "record --deep" in TRUST.read_text(encoding="utf-8")

    config = CONFIG.read_text(encoding="utf-8")
    assert 'database_trust_manifest      = "${projectDir}/conf/database_trust.yml"' in config
