"""Resource identity contract tests (Stage 7C.2).

These tests validate the machine-readable contract at
``conf/resource_identity.yml`` and the pinned parent-image lock at
``conf/container_pins.yml``. They are deliberately offline: no registry
lookup, image pull, database download, full-content hash or pipeline run.

The contract is expected to change when the declared inventory changes, so a
few tests intentionally compare it with the live workflow source. That keeps
the contract honest rather than letting it drift into a stale snapshot.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
CONTRACT_PATH = REPO / "conf" / "resource_identity.yml"
LOCK_PATH = REPO / "conf" / "container_pins.yml"

VALID_KINDS = {
    "container_image",
    "directory_database",
    "file_database",
    "model_directory",
    "model_identifier",
    "in_container_model",
}
VALID_ORIGINS = {
    "declared_config",
    "observed_task_execution",
    "historical_run_provenance",
    "inferred",
    "unknown",
}
VALID_ACQUISITION = {
    "user-managed",
    "tool-native",
    "child-auto-download",
    "conditional",
    "in-container",
}
VALID_CONFIDENCE = {"high", "medium", "low"}

EXPECTED_PARENT = {
    "modules/local/barrnap/main.nf": "quay.io/biocontainers/barrnap:0.9--hdfd78af_4",
    "modules/local/busco/main.nf": "quay.io/biocontainers/busco:6.1.0--pyhdfd78af_1",
    "modules/local/cazyme_report/main.nf": "quay.io/biocontainers/python:3.10",
    "modules/local/checkm2/main.nf": "quay.io/biocontainers/checkm2:1.1.0--pyh7e72e81_1",
    "modules/local/dbcan/main.nf": "quay.io/biocontainers/dbcan:5.1.2--pyhdfd78af_0",
    "modules/local/eggnogmapper/main.nf": "quay.io/biocontainers/eggnog-mapper:2.1.12--pyhdfd78af_2",
    "modules/local/extract_16s/main.nf": "quay.io/biocontainers/python:3.10",
    "modules/local/fastani/main.nf": "quay.io/biocontainers/fastani:1.34--hb66fcc3_7",
    "modules/local/gtdbtk/main.nf": "quay.io/biocontainers/gtdbtk:2.7.2--pyhdfd78af_0",
    "modules/local/interproscan/main.nf": "interpro/interproscan:5.78-109.0",
    "modules/local/iqtree/main.nf": "quay.io/biocontainers/iqtree:3.1.3--h8471819_0",
    "modules/local/kraken2/main.nf": "quay.io/biocontainers/kraken2:2.1.3--pl5321h077b44d_4",
    "modules/local/mafft/main.nf": "quay.io/biocontainers/mafft:7.525--h031d066_1",
    "modules/local/mash/dist/main.nf": "quay.io/biocontainers/mash:2.3--hf85e966_11",
    "modules/local/mash/paste/main.nf": "quay.io/biocontainers/mash:2.3--hf85e966_11",
    "modules/local/mash/sketch/main.nf": "quay.io/biocontainers/mash:2.3--hf85e966_11",
    "modules/local/multiqc/main.nf": "quay.io/biocontainers/multiqc:1.35--pyhdfd78af_1",
    "modules/local/prodigal/main.nf": "quay.io/biocontainers/prodigal:2.6.3--h031d066_7",
    "modules/local/quast/main.nf": "quay.io/biocontainers/quast:5.3.0--py313pl5321h5ca1c30_2",
    "modules/local/select_representative_16s/main.nf": "quay.io/biocontainers/python:3.10",
    "modules/local/seqkit/stats/main.nf": "quay.io/biocontainers/seqkit:2.12.0--he881be0_1",
    "modules/local/software_versions/main.nf": "quay.io/biocontainers/pandas:2.2.1",
    "modules/local/trimal/main.nf": "quay.io/biocontainers/trimal:1.5.1--h9948957_0",
    "modules/local/trnascan/main.nf": "quay.io/biocontainers/trnascan-se:2.0.12--pl5321h7b50bb2_2",
}

EXPECTED_CHILDREN = {
    "nf-core/funcscan": ("4.0.0", "aee3dc965eb0c77267435544dda30da858763913", 49),
    "nf-core/mag": ("5.5.0", "56abab5b023ce953c9c43fe21090d156ad0e18af", 94),
    "nf-core/taxprofiler": ("2.0.1", "5dc1891d165fe450fb25c92a3d574bee4192c84a", 61),
}

EXPECTED_DATABASES = {
    "checkm2_db": "directory_database",
    "gtdbtk_db": "directory_database",
    "kraken2_db": "directory_database",
    "dbcan_db": "directory_database",
    "eggnog_db": "directory_database",
    "interproscan_db": "directory_database",
    "busco_lineage": "directory_database",
    "mag_checkm2_db": "file_database",
    "mag_busco_db": "directory_database",
    "funcscan_amp_hmmsearch_models": "model_directory",
    "funcscan_amp_ampcombi_db_id": "model_identifier",
    "funcscan_arg_fargene_hmmmodel": "in_container_model",
    "funcscan_arg_deeparg_db": "directory_database",
    "funcscan_bgc_hmmsearch_models": "model_directory",
    "funcscan_bgc_antismash_db": "directory_database",
    "taxprofiler_kraken2_db": "directory_database",
    "taxprofiler_bracken_db": "directory_database",
}


class UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that refuses duplicate mapping keys."""


def _construct_unique_mapping(loader, node, deep=False):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise ValueError(f"duplicate key {key!r} at line {key_node.start_mark.line + 1}")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping
)


def load_contract():
    return yaml.load(CONTRACT_PATH.read_text(encoding="utf-8"), Loader=UniqueKeyLoader)


@pytest.fixture(scope="module")
def contract():
    return load_contract()


def parent_container_directives():
    """Return {(relative file, line): directive text} for parent modules."""
    found = {}
    for path in sorted((REPO / "modules" / "local").rglob("main.nf")):
        lines = path.read_text(encoding="utf-8").splitlines()
        for index, line in enumerate(lines):
            if not re.match(r"^\s*container\b", line):
                continue
            block = [line]
            while index + len(block) - 1 < len(lines) - 1 and not re.search(
                r"[\"']\s*$", "\n".join(block)
            ):
                block.append(lines[index + len(block)])
                if len(block) > 15:
                    break
            key = (path.relative_to(REPO).as_posix(), index + 1)
            found[key] = "\n".join(block)
            break
    return found


# ---------------------------------------------------------------------------
# Contract shape and determinism
# ---------------------------------------------------------------------------

def test_contract_parses_deterministically(contract):
    assert load_contract() == contract
    assert CONTRACT_PATH.read_text(encoding="utf-8").endswith("\n")
    assert contract["schema"]["id"] == "archeaflow-resource-identity"
    assert contract["schema"]["version"] == 2
    assert contract["schema"]["stage"] == "7C.2"
    assert contract["schema"]["runtime_behavior_changed"] is True
    assert contract["schema"]["live_resolution_performed"] is True
    assert contract["schema"]["live_resolution_scope"] == "PARENT_CONTAINER_IMAGES_ONLY"
    for guard in (
        "images_pulled",
        "databases_downloaded",
        "full_content_hashing_performed",
        "production_execution_performed",
    ):
        assert contract["schema"][guard] is False, guard


def test_contract_lists_are_sorted_for_stable_diffs(contract):
    parent_files = [item["declaration"]["file"] for item in contract["parent"]["containers"]]
    assert parent_files == sorted(parent_files)
    pipelines = [item["pipeline"] for item in contract["child_workflows"]]
    assert pipelines == sorted(pipelines)
    database_ids = [item["resource_id"] for item in contract["databases"]]
    assert database_ids == sorted(database_ids)


# ---------------------------------------------------------------------------
# Parent container coverage
# ---------------------------------------------------------------------------

def test_all_24_parent_container_images_are_represented(contract):
    containers = contract["parent"]["containers"]
    assert contract["parent"]["declaration_count"] == 24
    assert len(containers) == 24
    assert len({item["resource_id"] for item in containers}) == 24

    represented = {
        item["declaration"]["file"]: item["original_tag_reference"]["docker"]
        for item in containers
    }
    assert represented == EXPECTED_PARENT
    assert contract["parent"]["unique_image_count"] == len(set(EXPECTED_PARENT.values())) == 20
    assert contract["parent"]["resolved_digests_verified"] == 20
    assert all(item["resource_kind"] == "container_image" for item in containers)


def test_parent_contract_matches_live_pinned_container_directives(contract):
    directives = parent_container_directives()
    contract_keys = {
        (item["declaration"]["file"], item["declaration"]["line"])
        for item in contract["parent"]["containers"]
    }
    assert len(directives) == 24
    assert contract_keys == set(directives)

    for item in contract["parent"]["containers"]:
        source = (REPO / item["declaration"]["file"]).read_text(encoding="utf-8")
        assert item["declared_reference"]["docker"] in source
        assert item["declared_reference"]["singularity"] in source
        assert item["declared_reference"]["docker"].endswith(item["resolved_digest"])
        assert item["declared_reference"]["singularity"] == (
            "docker://" + item["declared_reference"]["docker"]
        )
        # The mutable tag is retained only as provenance, not as the directive.
        assert item["original_tag_reference"]["docker"] not in source
        assert item["tool_version"]
        assert item["evidence_origin"] == "registry_resolution"


def test_parent_images_are_pinned_to_verified_digests(contract):
    lock = yaml.safe_load(LOCK_PATH.read_text(encoding="utf-8"))
    pins = {pin["declared_reference"]: pin for pin in lock["pins"]}
    assert len(pins) == 20

    for item in contract["parent"]["containers"]:
        assert item["reference_type"] == "content_digest"
        assert re.fullmatch(r"sha256:[0-9a-f]{64}", item["resolved_digest"])
        assert item["resolved_digest_kind"] in {"manifest", "manifest_list"}
        assert item["resolved_media_type"]
        assert item["resolved_image_id"] == "UNKNOWN"
        assert item["validation_status"] == "DIGEST_VERIFIED"
        assert item["resolution_verification"] == (
            "sha256(raw_manifest_bytes) == registry_digest"
        )
        assert item["engine_compatibility"] == {
            "docker": "PINNED",
            "singularity": "PINNED",
            "apptainer": "PINNED",
        }
        pin = pins[item["original_tag_reference"]["docker"]]
        assert pin["resolved_digest"] == item["resolved_digest"]
        assert pin["pinned_docker"] == item["declared_reference"]["docker"]
        assert pin["pinned_singularity"] == item["declared_reference"]["singularity"]
        assert pin["verified"] is True
        assert pin["layers_pulled"] is False


def test_parent_apptainer_mismatch_is_fixed_and_recorded(contract):
    gaps = {gap["id"]: gap for gap in contract["known_gaps"]}
    assert gaps["GAP-PARENT-APPTAINER-CONDITIONAL"]["status"] == "RESOLVED_IN_7C2"

    directives = parent_container_directives()
    for item in contract["parent"]["containers"]:
        assert item["engine_compatibility"]["apptainer"] == "PINNED"
        assert item["apptainer_note"] == "APPTAINER_USES_SINGULARITY_BRANCH"
        block = directives[(item["declaration"]["file"], item["declaration"]["line"])]
        assert (
            "(workflow.containerEngine == 'singularity' || "
            "workflow.containerEngine == 'apptainer')"
        ) in block
        assert "workflow.containerEngine == 'singularity' &&" not in block


def test_parent_override_inventory_is_explicit(contract):
    inventory = contract["parent"]["override_inventory"]
    assert inventory["result"] == "NO_PARENT_CONTAINER_OVERRIDE_FOUND"
    assert inventory["found"] == []
    assert inventory["searched"]
    for item in contract["parent"]["containers"]:
        assert item["override_mechanism"] == "NONE_DECLARED"
        assert item["override_sources"] == []


# ---------------------------------------------------------------------------
# Child workflow coverage
# ---------------------------------------------------------------------------

def test_each_child_workflow_has_release_and_inventory_status(contract):
    workflows = {item["pipeline"]: item for item in contract["child_workflows"]}
    assert set(workflows) == set(EXPECTED_CHILDREN)

    for pipeline, (release, commit, declarations) in EXPECTED_CHILDREN.items():
        item = workflows[pipeline]
        assert item["release_tag"] == release
        assert item["declared_release_vs_observed_commit"]["observed_commit"] == commit
        assert item["declared_release_vs_observed_commit"]["tag_resolves_to_observed_commit"] is True
        assert item["container_inventory_status"] in {
            "COMPLETE_AT_OBSERVED_COMMIT",
            "UNAVAILABLE_LOCAL_CHECKOUT_ABSENT",
        }
        assert item["container_inventory_source"]
        if item["local_checkout"]["available"]:
            assert item["container_inventory_status"] == "COMPLETE_AT_OBSERVED_COMMIT"
            assert item["declaration_count"] == declarations
            assert len(item["declarations"]) == declarations
        else:
            assert item["container_inventory_status"] == "UNAVAILABLE_LOCAL_CHECKOUT_ABSENT"


def test_child_release_tags_are_not_called_immutable(contract):
    gaps = {gap["id"] for gap in contract["known_gaps"]}
    assert "GAP-CHILD-RELEASE-TAG-NOT-IMMUTABLE" in gaps
    for item in contract["child_workflows"]:
        assert item["release_is_immutable"] is False
        assert item["release_identity_type"] == "NAMED_GIT_TAG"
        assert item["declared_release_vs_observed_commit"]["is_image_content_digest"] is False
        assert item["release_tag"] != item["declared_release_vs_observed_commit"]["observed_commit"]


def test_child_declarations_are_complete_and_classified(contract):
    allowed_types = set(contract["enumerations"]["reference_types"])
    for workflow in contract["child_workflows"]:
        ids = [item["resource_id"] for item in workflow["declarations"]]
        assert len(ids) == len(set(ids))
        references = set()
        for item in workflow["declarations"]:
            assert item["module"]
            assert item["process"]
            assert item["engines"]
            assert set(item["engines"]) <= {"all", "singularity", "apptainer", "docker"}
            if item["engines"] == ["all"]:
                assert item["all_engines"]
                assert item["reference_type"] in allowed_types
                references.add(item["all_engines"])
            else:
                assert "singularity" in item["engines"]
                assert "docker" in item["engines"]
                assert item["singularity"]
                assert item["docker"]
                assert item["singularity_reference_type"] in allowed_types
                assert item["docker_reference_type"] in allowed_types
                references.add(item["singularity"])
                references.add(item["docker"])
        assert len(references) == workflow["unique_image_reference_count"]


def test_child_images_are_unpinned_and_blobs_are_not_verified(contract):
    gaps = {gap["id"] for gap in contract["known_gaps"]}
    assert "GAP-NO-IMAGE-DIGESTS" in gaps
    for workflow in contract["child_workflows"]:
        image_contract = workflow["image_contract"]
        assert image_contract["resolved_digest"] == "UNPINNED"
        assert image_contract["digest_verified"] is False
        assert image_contract["validation_status"] == "UNPINNED"
        assert workflow["sha256_blob_urls_verified"] is False
        if workflow["sha256_blob_url_count"]:
            assert workflow["sha256_blob_url_count"] > 0
        blob_refs = 0
        for item in workflow["declarations"]:
            for key in ("singularity", "docker", "all_engines"):
                reference = item.get(key)
                if reference and reference.startswith("https://community-cr-prod.seqera.io/"):
                    blob_refs += 1
                if reference and "@sha256:" in reference:
                    raise AssertionError(f"unexpected docker digest reference: {reference}")
        assert blob_refs == workflow["sha256_blob_url_count"]


# ---------------------------------------------------------------------------
# Database/model coverage
# ---------------------------------------------------------------------------

def test_all_17_database_and_model_references_are_represented(contract):
    databases = contract["databases"]
    assert contract["database_summary"]["resource_count"] == 17
    assert len(databases) == 17
    assert len({item["resource_id"] for item in databases}) == 17

    represented = {item["config_param"]: item["resource_kind"] for item in databases}
    assert represented == EXPECTED_DATABASES
    assert set(represented.values()) <= VALID_KINDS
    assert contract["database_summary"]["resource_kinds_present"] == sorted(
        set(EXPECTED_DATABASES.values())
    )


def test_database_entries_have_required_identity_fields(contract):
    for item in contract["databases"]:
        assert item["resource_id"]
        assert item["resource_kind"] in VALID_KINDS
        assert item["config_param"]
        assert item["consumer"]
        assert item["owner"]
        assert item["acquisition_mode"] in VALID_ACQUISITION
        assert item["required_markers"] is not None
        assert item["marker_source"] or not item["required_markers"]
        assert item["configured_location"]["status"]
        assert item["source"]["url"]


def test_database_evidence_uses_file_and_line_or_locator(contract):
    for item in contract["databases"]:
        assert item["evidence"], item["config_param"]
        for evidence in item["evidence"]:
            assert evidence["file"]
            assert evidence.get("line") or evidence.get("locator")
            assert evidence["origin"] in VALID_ORIGINS
            assert evidence["confidence"] in VALID_CONFIDENCE
            if not evidence["file"].startswith("/"):
                assert (REPO / evidence["file"]).exists(), evidence["file"]


def test_absent_database_evidence_uses_explicit_sentinels(contract):
    for item in contract["databases"]:
        release = item["release"]
        if release["value"] == "RELEASE_UNKNOWN":
            assert release["basis"] in {"NOT_RECORDED", "HUMAN_DB_LABEL_ONLY"}
        else:
            assert release["basis"] in {"CONFIGURED_PATH", "LINEAGE_ATTRIBUTE_NOT_DATABASE_RELEASE"}
        assert release["is_tool_version"] is False

        if item["source"]["url"] == "SOURCE_UNVERIFIED":
            assert item["source"]["established"] is False

        checksum = item["provider_checksum"]
        assert checksum["status"] in {"CHECKSUM_UNAVAILABLE", "UNVERIFIED"}
        assert checksum["value"] is None


def test_no_database_verification_is_overclaimed(contract):
    for item in contract["databases"]:
        verification = item["verification"]
        assert verification["status"] == "UNVERIFIED"
        assert verification["structural_markers_revalidated_in_7c1"] is False
        assert verification["fingerprint_recomputed_in_7c1"] is False
        assert verification["provider_checksum_verified"] is False
        assert verification["release_verified"] is False
        assert verification["image_digest_verified"] is False

        fingerprint = item["fingerprint"]
        assert fingerprint["recomputed_in_7c1"] is False
        assert fingerprint["full_content_checksum"] is False
        if fingerprint["value"]:
            assert re.fullmatch(r"[0-9a-f]{64}", fingerprint["value"])
            assert fingerprint["algorithm"] == "archeaflow-manifest-size-sha256"
            assert "not a full-content" in fingerprint["scope"]

    summary = contract["database_summary"]
    assert summary["provider_checksums_verified"] == 0
    assert summary["releases_verified"] == 0
    assert summary["full_content_checksums_recorded"] == 0


def test_fingerprint_is_not_treated_as_a_checksum(contract):
    gaps = {gap["id"] for gap in contract["known_gaps"]}
    assert "GAP-FINGERPRINT-NOT-FULL-CHECKSUM" in gaps
    for item in contract["databases"]:
        fingerprint = item["fingerprint"]
        assert fingerprint["full_content_checksum"] is False
        if fingerprint["value"]:
            assert fingerprint["evidence_origin"] == "historical_run_provenance"
            assert fingerprint["status"] == "RECORDED_NOT_RECOMPUTED"


def test_funcscan_identifiers_are_not_local_directory_databases(contract):
    by_param = {item["config_param"]: item for item in contract["databases"]}

    ampcombi = by_param["funcscan_amp_ampcombi_db_id"]
    assert ampcombi["resource_kind"] == "model_identifier"
    assert ampcombi["acquisition_mode"] == "in-container"
    assert ampcombi["configured_location"]["value"] == "DRAMP"

    fargene = by_param["funcscan_arg_fargene_hmmmodel"]
    assert fargene["resource_kind"] == "in_container_model"
    assert fargene["acquisition_mode"] == "in-container"
    assert "," in fargene["configured_location"]["value"]

    deeparg = by_param["funcscan_arg_deeparg_db"]
    assert deeparg["resource_kind"] == "directory_database"
    assert deeparg["acquisition_mode"] == "conditional"
    assert deeparg["observed_in_run"] is True


def test_deeparg_acquisition_is_conditional_with_r18_observation(contract):
    assert "conditional" in contract["enumerations"]["acquisition_modes"]

    by_param = {item["config_param"]: item for item in contract["databases"]}
    deeparg = by_param["funcscan_arg_deeparg_db"]

    assert deeparg["acquisition_mode"] == "conditional"
    assert deeparg["acquisition_modes"] == ["user-managed", "child-auto-download"]
    assert deeparg["observed_acquisition_mode"] == "child-auto-download"
    assert deeparg["observed_acquisition_mode_origin"] == "historical_run_provenance"

    condition = deeparg["acquisition_condition"]
    assert condition["parameter"] == "funcscan_arg_deeparg_db"
    assert condition["when_supplied"]["mode"] == "user-managed"
    assert condition["when_supplied"]["path_must_exist"] is True
    assert condition["when_unset"]["mode"] == "child-auto-download"
    assert condition["when_unset"]["command"] == "DEEPARG_DOWNLOADDATA"

    configured = deeparg["configured_location"]
    assert configured["status"] == "NOT_CONFIGURED_CHILD_DEFAULT"
    assert configured["value"] is None


def test_taxprofiler_kraken2_bracken_relationship_is_accurate(contract):
    by_param = {item["config_param"]: item for item in contract["databases"]}
    kraken2 = by_param["taxprofiler_kraken2_db"]
    bracken = by_param["taxprofiler_bracken_db"]

    assert kraken2["config_param"] != bracken["config_param"]
    assert kraken2["configured_location"]["value"] == bracken["configured_location"]["value"]
    assert kraken2["configured_location"]["db_name"] == bracken["configured_location"]["db_name"]
    assert "not an independent database" in bracken["notes"]
    assert "share one database directory" in kraken2["notes"]
    assert kraken2["release"]["human_label"] == "standard8_20260626"
    assert kraken2["release"]["value"] == "RELEASE_UNKNOWN"

    gaps = {gap["id"] for gap in contract["known_gaps"]}
    assert "GAP-TAXPROFILER-DB-LABEL-NOT-RELEASE" in gaps


# ---------------------------------------------------------------------------
# Evidence-origin separation
# ---------------------------------------------------------------------------

def test_historical_and_observed_evidence_are_not_conflated(contract):
    sources = contract["evidence_sources"]
    assert sources["taxprofiler_v3_standalone_run"]["parent_r18_linked"] is False
    assert sources["r18_parent_run"]["session_id"] == "da3c1664-b097-46b2-8f05-6f70ff7c96de"

    observed = contract["observed_child_execution"]
    assert observed["taxprofiler"]["parent_r18_linked"] is False
    assert observed["taxprofiler"]["evidence_origin"] == "observed_task_execution"
    assert observed["mag"]["images_observed"] == "NONE_RECORDED"
    assert observed["funcscan"]["images_observed"] == "NONE_RECORDED"
    assert observed["mag"]["parent_r18_linked"] is True
    assert observed["funcscan"]["parent_r18_linked"] is True

    for image in observed["taxprofiler"]["images"]:
        assert image["resolved_digest"] == "UNPINNED"


def test_v3_fingerprint_is_not_attributed_to_v3(contract):
    by_param = {item["config_param"]: item for item in contract["databases"]}
    for param in ("taxprofiler_kraken2_db", "taxprofiler_bracken_db"):
        item = by_param[param]
        fingerprint = item["fingerprint"]
        assert fingerprint["value"] is None
        assert fingerprint["status"] in {
            "NOT_RECORDED",
            "NOT_APPLICABLE_SHARED_DIRECTORY",
        }
        assert "R18" in fingerprint.get("note", "") or "linkage" in fingerprint.get("note", "")


def test_parent_fingerprint_evidence_stays_historical(contract):
    expected = {
        "checkm2_db",
        "dbcan_db",
        "eggnog_db",
        "kraken2_db",
        "busco_lineage",
    }
    by_param = {item["config_param"]: item for item in contract["databases"]}
    for param in expected:
        item = by_param[param]
        assert item["fingerprint"]["value"]
        assert item["fingerprint"]["evidence_origin"] == "historical_run_provenance"
        assert (
            item["fingerprint"]["value_semantics"]
            == "OBSERVED_R18_CONTENT_NOT_EXPECTED"
        )
        origins = {evidence["origin"] for evidence in item["evidence"]}
        assert "historical_run_provenance" in origins
        assert "observed_task_execution" not in origins


def test_taxprofiler_tool_version_is_not_used_as_image_identity(contract):
    observed = contract["observed_child_execution"]["taxprofiler"]
    comparison = observed["tool_version_vs_image_version"]
    assert comparison["bracken_tool_report"] == "3.0.1"
    assert comparison["bracken_image_tag"] == "3.1"
    assert comparison["bracken_tool_report"] != comparison["bracken_image_tag"]


def test_discovered_child_override_is_identified(contract):
    inventory = contract["override_inventory"]
    assert inventory["result"] == "ALL_DISCOVERED_OVERRIDES_IDENTIFIED"
    overrides = inventory["child"]
    assert len(overrides) == 1
    override = overrides[0]
    assert override["pipeline"] == "nf-core/taxprofiler"
    assert override["source"].endswith("taxprofiler_local_resources.config")
    assert override["mechanism"].startswith("run-local")
    assert override["processes"] == ["BRACKEN_BRACKEN", "BRACKEN_COMBINEBRACKENOUTPUTS"]

    observed_images = {
        image["image"]
        for image in contract["observed_child_execution"]["taxprofiler"]["images"]
        if image.get("override")
    }
    assert observed_images == {override["image"]}


def test_source_identity_gap_is_explicit(contract):
    source = contract["source_identity"]
    assert source["git_head"] == "4141dc708008e5ced3fc7f5aab1732eecdc0cb0b"
    assert source["working_tree_dirty_at_capture"] is True
    assert source["git_head_is_execution_snapshot"] is False
    assert source["execution_source_snapshot_hash"] == "NOT_IMPLEMENTED"

    gaps = {gap["id"] for gap in contract["known_gaps"]}
    assert "GAP-SOURCE-SNAPSHOT-DIRTY" in gaps
    assert "GAP-EFFECTIVE-CONFIG-NOT-RECORDED" in gaps
    assert "GAP-RUN-LINKAGE-V3-VS-R18" in gaps
