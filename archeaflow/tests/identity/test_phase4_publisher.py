"""Parent-owned Stage 2 immutable Phase 4 publication boundary tests.

These tests use synthetic Phase 2/Phase 3 evidence and FASTA byte strings. They
do not launch Nextflow, Docker, a database, or a biological workflow.
"""
from __future__ import annotations

import fcntl
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "bin" / "identity"))

import archeaflow_identity as af  # noqa: E402
import phase3_identity as p3  # noqa: E402
import phase4_identity as p4  # noqa: E402
import phase4_publisher as pub  # noqa: E402


SUBMISSION_ID = "bdaff49d-0e5e-49f7-b71d-c58a58ba76ab"
SAMPLE_A = af.H(["phase4-publisher-sample-a"])
SAMPLE_B = af.H(["phase4-publisher-sample-b"])
CONTEXT_A = af.H(["phase4-publisher-context-a"])
CONTEXT_B = af.H(["phase4-publisher-context-b"])
ATTEMPT_A = af.H(["phase4-publisher-attempt-a"])
ATTEMPT_A_2 = af.H(["phase4-publisher-attempt-a-2"])
ATTEMPT_B = af.H(["phase4-publisher-attempt-b"])
ASSEMBLY_A = af.H(["phase4-publisher-assembly-a"])
ASSEMBLY_B = af.H(["phase4-publisher-assembly-b"])
REQUEST_FINGERPRINT = af.H(["phase4-publisher-request-fingerprint"])
REQUEST_DIGEST = af.H(["phase4-publisher-request-digest"])
PARAMS_DIGEST = af.H(["phase4-publisher-params-digest"])

SUBMITTED_AT = "2026-11-26T01:02:03+00:00"
COMPLETED_AT = "2026-11-26T02:03:04+00:00"
CREATED_AT = "2026-11-26T00:00:00+00:00"

FASTA_A = b">contigB\nACGT\n>contigA\nTTTTGGGG\n"
FASTA_B = b">contigC\nAAAACCCC\n>contigD\nGGGGTTTT\n"

_CONTENT_A = p4.derive_mag_genome_identity(FASTA_A, CONTEXT_A)[0]
MAG_ID_A = af.mag_genome_id(CONTEXT_A, _CONTENT_A)

_MISSING = object()


def _write_tsv(path: Path, header: tuple[str, ...], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["\t".join(header)]
    for row in rows:
        cells = [str(row.get(column, "")) for column in header]
        for cell in cells:
            if "\t" in cell or "\r" in cell or "\n" in cell:
                raise AssertionError(f"TSV cell contains forbidden character: {cell!r}")
        lines.append("\t".join(cells))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class TestPhase4Publisher(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "identity-root"
        self.work = Path(self.temp.name) / "work"
        self.output = Path(self.temp.name) / "output"
        self.phase2 = Path(self.temp.name) / "phase2"
        self.phase3 = Path(self.temp.name) / "phase3"
        for directory in (self.root, self.work, self.output, self.phase2, self.phase3):
            directory.mkdir(parents=True)

        self.object_bytes: dict[str, bytes] = {}
        self.sequence_rows: list[dict[str, str]] = []
        self._register_object(FASTA_A)
        self._register_object(FASTA_B)

        self.attempt_rows: list[dict[str, str]] = []
        self.context_rows: list[dict[str, str]] = []
        self.assembly_rows: list[dict[str, str]] = []

        self._write_phase2()
        self._write_phase3()

    def tearDown(self) -> None:
        self.temp.cleanup()

    # ------------------------------------------------------------------
    # Fixture helpers
    # ------------------------------------------------------------------
    def _register_object(self, fasta_bytes: bytes) -> str:
        normalized, digest = p4.normalize_fasta_content(fasta_bytes)
        object_path = self.root / "v1" / "objects" / af.AF_FASTA_VERSION / f"{digest}.fasta"
        object_path.parent.mkdir(parents=True, exist_ok=True)
        object_path.write_bytes(normalized)
        self.object_bytes[digest] = normalized
        self.sequence_rows = [row for row in self.sequence_rows if row["content_digest"] != digest]
        self.sequence_rows.append(
            {
                "normalization_version": af.AF_FASTA_VERSION,
                "content_digest": digest,
                "object_path": f"v1/objects/{af.AF_FASTA_VERSION}/{digest}.fasta",
                "byte_size": str(len(normalized)),
                "identity_impl_version": af.IDENTITY_IMPL_VERSION,
                "created_at": CREATED_AT,
            }
        )
        self.sequence_rows.sort(key=lambda row: row["content_digest"])
        return digest

    def _creation_metadata(self, *, submitted_at: str | None) -> str:
        metadata: dict[str, Any] = {"created_by": "archeaflow", "request_fingerprint": REQUEST_FINGERPRINT}
        if submitted_at is not None:
            metadata["submitted_at"] = submitted_at
        return af.canonical_json(metadata).decode("utf-8")

    def _write_phase2(self, *, submitted_at: str | None = SUBMITTED_AT) -> None:
        submission = af.build_submission_row(SUBMISSION_ID, REQUEST_FINGERPRINT)
        submission["creation_metadata"] = self._creation_metadata(submitted_at=submitted_at)
        _write_tsv(
            self.phase2 / "submission.tsv",
            af.SUBMISSION_SCHEMA.header,
            [submission],
        )

        records = [
            {
                "sample_key": sample_id,
                "sample_role": "sample",
                "request_digest": REQUEST_DIGEST,
                "params_digest": PARAMS_DIGEST,
            }
            for sample_id in (SAMPLE_A, SAMPLE_B)
        ]
        _write_tsv(
            self.phase2 / "submission_sample.tsv",
            af.SUBMISSION_SAMPLE_SCHEMA.header,
            af.build_submission_sample_rows(SUBMISSION_ID, records),
        )

        canonical_rows = []
        for sample_id in (SAMPLE_A, SAMPLE_B):
            canonical_rows.append(
                {
                    "sample_id": sample_id,
                    "namespace": "test",
                    "scope": "phase4-publisher",
                    "key": sample_id,
                    "identity_implementation_version": af.IDENTITY_IMPL_VERSION,
                    "creation_metadata": af.canonical_json({"sample_id": sample_id}).decode("utf-8"),
                }
            )
        _write_tsv(
            self.phase2 / "canonical_sample_identity.tsv",
            af.CANONICAL_SAMPLE_IDENTITY_SCHEMA.header,
            canonical_rows,
        )

    def _write_phase3(self) -> None:
        _write_tsv(
            self.phase3 / "sequence_object.tsv",
            p4.PHASE3_SEQUENCE_OBJECT_HEADER,
            self.sequence_rows,
        )
        _write_tsv(
            self.phase3 / "assembly_attempt.tsv",
            p3.ASSEMBLY_ATTEMPT_SCHEMA.header,
            self.assembly_rows,
        )
        _write_tsv(
            self.phase3 / "binning_context.tsv",
            p3.BINNING_CONTEXT_SCHEMA.header,
            self.context_rows,
        )
        _write_tsv(
            self.phase3 / "binning_attempt.tsv",
            p3.BINNING_ATTEMPT_SCHEMA.header,
            self.attempt_rows,
        )

    def _add_attempt(
        self,
        attempt_id: str,
        *,
        context_id: str = CONTEXT_A,
        sample_id: str = SAMPLE_A,
        status: str = "SUCCESS",
        recovered_bin_count: int = 1,
        completed_at: str = COMPLETED_AT,
    ) -> None:
        assembly_id = ASSEMBLY_A if sample_id == SAMPLE_A else ASSEMBLY_B
        if not any(row["binning_context_id"] == context_id for row in self.context_rows):
            self.context_rows.append(
                {
                    "binning_context_id": context_id,
                    "assembly_id": assembly_id,
                    "sample_id": sample_id,
                    "binning_config_digest": af.H(["phase4-publisher-binning-config"]),
                    "pipeline": "nf-core/test",
                    "pipeline_version": "1.0.0",
                    "binning_params_digest": af.H(["phase4-publisher-binning-params"]),
                    "binner_versions": "metabat2=2.15",
                    "normalization_version": af.AF_FASTA_VERSION,
                    "identity_impl_version": af.IDENTITY_IMPL_VERSION,
                    "created_at": CREATED_AT,
                }
            )
        if not any(row["assembly_attempt_id"] == attempt_id for row in self.assembly_rows):
            self.assembly_rows.append(
                {
                    "assembly_attempt_id": af.H(["assembly-attempt", attempt_id]),
                    "submission_id": SUBMISSION_ID,
                    "sample_id": sample_id,
                    "request_digest": REQUEST_DIGEST,
                    "attempt_index": "1",
                    "assembly_config_digest": af.H(["assembly-config"]),
                    "assembly_allocation_key": af.H(["assembly-allocation", attempt_id]),
                    "status": "SUCCESS",
                    "assembly_generated": "true",
                    "assembly_id": assembly_id,
                    "params_digest": PARAMS_DIGEST,
                    "assembly_params_digest": af.H(["assembly-params"]),
                    "failure_code": "",
                    "failure_message": "",
                    "skip_reason": "",
                    "identity_impl_version": af.IDENTITY_IMPL_VERSION,
                    "created_at": CREATED_AT,
                    "completed_at": completed_at,
                }
            )
        self.attempt_rows = [row for row in self.attempt_rows if row["binning_attempt_id"] != attempt_id]
        self.attempt_rows.append(
            {
                "binning_attempt_id": attempt_id,
                "submission_id": SUBMISSION_ID,
                "sample_id": sample_id,
                "request_digest": REQUEST_DIGEST,
                "attempt_index": "1",
                "binning_allocation_key": af.H(["binning-allocation", attempt_id]),
                "binning_context_id": context_id,
                "assembly_attempt_id": af.H(["assembly-attempt", attempt_id]),
                "binning_status": status,
                "recovered_bin_count": str(recovered_bin_count),
                "failure_code": "",
                "failure_message": "",
                "skip_reason": "",
                "identity_impl_version": af.IDENTITY_IMPL_VERSION,
                "created_at": CREATED_AT,
                "completed_at": completed_at,
            }
        )
        self.attempt_rows.sort(key=lambda row: row["binning_attempt_id"])
        self._write_phase3()

    def _input_candidate(
        self,
        *,
        sample_id: str = SAMPLE_A,
        fasta_bytes: bytes = FASTA_A,
        role: str = "FASTA",
        media_type: str = "application/fasta",
        **extra: Any,
    ) -> dict[str, Any]:
        candidate: dict[str, Any] = {
            "submission_id": SUBMISSION_ID,
            "sample_id": sample_id,
            "role": role,
            "fasta_bytes": fasta_bytes,
            "envelope_content_digest": af.H_bytes(fasta_bytes),
            "media_type": media_type,
            "request_digest": REQUEST_DIGEST,
            "params_digest": PARAMS_DIGEST,
        }
        candidate.update(extra)
        return candidate

    def _binner_evidence(
        self,
        *,
        attempt_id: str = ATTEMPT_A,
        context_id: str = CONTEXT_A,
        binner: str = "metabat2",
        native_bin_id: str = "native-1",
    ) -> dict[str, str]:
        return {
            "binning_attempt_id": attempt_id,
            "binning_context_id": context_id,
            "binner": binner,
            "native_bin_id": native_bin_id,
        }

    def _mag_candidate(
        self,
        *,
        attempt_id: str = ATTEMPT_A,
        mag_id: str = "mag-1",
        native_bin_id: str = "native-1",
        binner: str = "metabat2",
        fasta_bytes: bytes = FASTA_A,
        evidence: Any = _MISSING,
        **extra: Any,
    ) -> dict[str, Any]:
        candidate: dict[str, Any] = {
            "submission_id": SUBMISSION_ID,
            "binning_attempt_id": attempt_id,
            "mag_id": mag_id,
            "native_bin_id": native_bin_id,
            "binner": binner,
            "fasta_bytes": fasta_bytes,
            "binner_evidence": (
                self._binner_evidence(
                    attempt_id=attempt_id,
                    binner=binner,
                    native_bin_id=native_bin_id,
                )
                if evidence is _MISSING
                else evidence
            ),
        }
        candidate.update(extra)
        return candidate

    def _publish(
        self,
        candidates: dict[str, Any],
        *,
        hooks: dict[str, Any] | None = None,
        trace: list[str] | None = None,
    ) -> dict[str, Any]:
        return pub.publish_generation(
            root=self.root,
            phase2_dir=self.phase2,
            phase3_dir=self.phase3,
            work_dir=self.work,
            output_dir=self.output,
            candidates=candidates,
            hooks=hooks,
            trace=trace,
        )

    def _evidence(self) -> dict[str, Any]:
        return pub.load_evidence(
            root=self.root, phase2_dir=self.phase2, phase3_dir=self.phase3
        )

    def _current_rows(self) -> dict[str, list[dict[str, str]]]:
        return pub.read_current_generation(self.root)["rows"]

    def _generation_dirs(self) -> list[Path]:
        base = self.root / "v1" / "phase4" / "generations"
        return sorted(path for path in base.iterdir() if path.is_dir()) if base.exists() else []

    # ------------------------------------------------------------------
    # Deterministic generation and pointer contract
    # ------------------------------------------------------------------
    def test_manifest_and_pointer_contract_is_deterministic(self):
        first = self._publish({"input_genomes": [self._input_candidate()]})
        generation_id = first["generation_id"]
        self.assertEqual(first["result"], generation_id)
        self.assertTrue(af.is_sha256_hex(generation_id))

        phase4_dir = self.root / "v1" / "phase4"
        pointer_path = phase4_dir / "CURRENT"
        self.assertTrue(pointer_path.is_file())
        self.assertFalse(pointer_path.is_symlink())
        pointer_data = pointer_path.read_bytes()
        pointer = json.loads(pointer_data.decode("utf-8"))
        self.assertEqual(
            set(pointer), {"pointer_version", "contract_version", "generation_id", "manifest_sha256"}
        )
        self.assertEqual(pointer["pointer_version"], 1)
        self.assertEqual(pointer["contract_version"], "phase4_publication_v1")
        self.assertEqual(pointer["generation_id"], generation_id)
        self.assertEqual(pointer_data, af.canonical_json(pointer) + b"\n")

        generation_dir = phase4_dir / "generations" / generation_id
        manifest_data = (generation_dir / "manifest.json").read_bytes()
        manifest = json.loads(manifest_data.decode("utf-8"))
        self.assertEqual(manifest_data, af.canonical_json(manifest) + b"\n")
        self.assertEqual(pointer["manifest_sha256"], af.H_bytes(manifest_data))
        self.assertEqual(
            set(manifest),
            {
                "complete",
                "contract_version",
                "identity_impl_version",
                "af_cjson_version",
                "af_label_version",
                "normalization_version",
                "files",
                "generation_id",
            },
        )
        self.assertIs(manifest["complete"], True)
        self.assertEqual(manifest["contract_version"], "phase4_publication_v1")
        self.assertEqual(manifest["identity_impl_version"], af.IDENTITY_IMPL_VERSION)
        self.assertEqual(manifest["af_cjson_version"], af.AF_CJSON_VERSION)
        self.assertEqual(manifest["af_label_version"], af.AF_LABEL_VERSION)
        self.assertEqual(manifest["normalization_version"], af.AF_FASTA_VERSION)

        payload = {key: value for key, value in manifest.items() if key != "generation_id"}
        self.assertEqual(manifest["generation_id"], pub.generation_id_for(payload))
        self.assertEqual(manifest["generation_id"], af.H([pub.GENERATION_TAG, payload]))
        for forbidden in (
            "submitted_at",
            "published_at",
            "previous_generation",
            "staging_uuid",
            "absolute_path",
            "export_path",
            "manifest_sha256",
        ):
            self.assertNotIn(forbidden, payload)

        entries = manifest["files"]
        self.assertEqual([entry["path"] for entry in entries], list(pub.TABLE_FILES))
        for entry in entries:
            data = (generation_dir / entry["path"]).read_bytes()
            self.assertEqual(set(entry), {"path", "sha256", "byte_size", "rows"})
            self.assertEqual(entry["sha256"], af.H_bytes(data))
            self.assertEqual(entry["byte_size"], len(data))
            self.assertTrue(data.endswith(b"\n"))
            self.assertFalse(data.endswith(b"\n\n"))
            self.assertNotIn(b"\r", data)
            self.assertFalse(data.startswith(b"\xef\xbb\xbf"))

            header = p4.SCHEMAS[entry["path"]].header
            self.assertEqual(data.split(b"\n", 1)[0], "\t".join(header).encode("utf-8"))
            self.assertEqual(len(data.decode("utf-8").splitlines()) - 1, entry["rows"])

        self.assertFalse(list((self.work / "v1" / "phase4").rglob("*")))
        self.assertFalse(list((self.output / "v1" / "phase4").rglob("*")))

    def test_identical_retry_reuses_generation(self):
        first = self._publish({"input_genomes": [self._input_candidate()]})
        pointer_after_first = (self.root / "v1" / "phase4" / "CURRENT").read_bytes()
        second = self._publish({"input_genomes": [self._input_candidate()]})
        self.assertTrue(second["reused"])
        self.assertEqual(second["generation_id"], first["generation_id"])
        self.assertEqual(second["previous_generation_id"], first["generation_id"])
        self.assertEqual((self.root / "v1" / "phase4" / "CURRENT").read_bytes(), pointer_after_first)
        self.assertEqual(len(self._generation_dirs()), 1)
        self.assertEqual(list((self.root / "v1" / "phase4" / "staging").iterdir()), [])

    def test_new_observation_merges_without_rewriting_created_at(self):
        first = self._publish({"input_genomes": [self._input_candidate()]})
        self._add_attempt(ATTEMPT_A)
        second = self._publish({"mag_outputs": [self._mag_candidate(mag_id="bin-a")]})

        rows = self._current_rows()
        input_row = rows["input_genome_source.tsv"][0]
        output_row = rows["binning_attempt_output.tsv"][0]
        self.assertEqual(input_row["created_at"], SUBMITTED_AT)
        self.assertEqual(output_row["created_at"], COMPLETED_AT)
        self.assertEqual(output_row["genome_id"], MAG_ID_A)
        self.assertEqual(len(rows["genome_registry.tsv"]), 2)
        self.assertEqual(second["previous_generation_id"], first["generation_id"])
        self.assertEqual(len(self._generation_dirs()), 2)

    def test_reobserved_existing_genome_preserves_created_at(self):
        first = self._publish({"input_genomes": [self._input_candidate()]})
        self._add_attempt(ATTEMPT_A)
        second = self._publish({"mag_outputs": [self._mag_candidate(mag_id="bin-a")]})
        third = self._publish({"mag_outputs": [self._mag_candidate(mag_id="bin-a")]})

        self.assertEqual(third["generation_id"], second["generation_id"])
        self.assertTrue(third["reused"])
        self.assertEqual(len(self._generation_dirs()), 2)
        rows = self._current_rows()
        self.assertEqual(rows["input_genome_source.tsv"][0]["created_at"], SUBMITTED_AT)
        self.assertEqual(rows["binning_attempt_output.tsv"][0]["created_at"], COMPLETED_AT)

    # ------------------------------------------------------------------
    # submitted_at fail-closed behavior
    # ------------------------------------------------------------------
    def test_missing_submitted_at_aborts_without_fabricating_failure(self):
        first = self._publish({"input_genomes": [self._input_candidate()]})
        pointer_before = (self.root / "v1" / "phase4" / "CURRENT").read_bytes()
        current_bytes_before = {
            path.name: path.read_bytes() for path in self._generation_dirs()[0].iterdir()
        }

        self._write_phase2(submitted_at=None)
        with self.assertRaises(pub.Phase4PublisherError) as caught:
            self._publish({"input_genomes": [self._input_candidate()]})
        self.assertIn("submitted_at", str(caught.exception))

        self.assertEqual((self.root / "v1" / "phase4" / "CURRENT").read_bytes(), pointer_before)
        self.assertEqual(len(self._generation_dirs()), 1)
        self.assertEqual(
            {path.name: path.read_bytes() for path in self._generation_dirs()[0].iterdir()},
            current_bytes_before,
        )

    def test_invalid_submitted_at_aborts_before_merge(self):
        self._write_phase2(submitted_at="2026-11-26 01:02:03 UTC")
        with self.assertRaises(pub.Phase4PublisherError):
            self._publish({"input_genomes": [self._input_candidate()]})
        self.assertFalse((self.root / "v1" / "phase4" / "CURRENT").exists())

    def test_invalid_fasta_failure_uses_persisted_submitted_at(self):
        candidate = self._input_candidate(fasta_bytes=b"not-a-fasta")
        self._publish({"input_genomes": [candidate]})
        rows = self._current_rows()
        self.assertEqual(rows["genome_registry.tsv"], [])
        self.assertEqual(rows["input_genome_source.tsv"], [])
        self.assertEqual(len(rows["phase4_failures.tsv"]), 1)
        failure = rows["phase4_failures.tsv"][0]
        self.assertEqual(failure["failure_code"], "INVALID_FASTA")
        self.assertEqual(failure["created_at"], SUBMITTED_AT)
        self.assertEqual(failure["sample_id"], SAMPLE_A)

    # ------------------------------------------------------------------
    # Immutable merge and failure semantics
    # ------------------------------------------------------------------
    def test_immutable_conflict_aborts_and_keeps_current(self):
        self._publish({"input_genomes": [self._input_candidate()]})
        pointer_before = (self.root / "v1" / "phase4" / "CURRENT").read_bytes()
        conflicting = self._input_candidate(media_type="text/plain")
        with self.assertRaises(pub.Phase4PublisherError) as caught:
            self._publish({"input_genomes": [conflicting]})
        self.assertIn("immutable row conflict", str(caught.exception))
        self.assertEqual((self.root / "v1" / "phase4" / "CURRENT").read_bytes(), pointer_before)
        self.assertEqual(len(self._generation_dirs()), 1)

    def test_count_mismatch_blocks_accepted_output(self):
        self._add_attempt(ATTEMPT_A, recovered_bin_count=2)
        self._publish({"mag_outputs": [self._mag_candidate()]})
        rows = self._current_rows()
        self.assertEqual(rows["binning_attempt_output.tsv"], [])
        self.assertEqual(rows["genome_registry.tsv"], [])
        failures = rows["phase4_failures.tsv"]
        self.assertEqual([row["failure_code"] for row in failures], ["COUNT_MISMATCH"])
        self.assertEqual(failures[0]["created_at"], COMPLETED_AT)
        self.assertEqual(failures[0]["expected_value"], "2")
        self.assertEqual(failures[0]["observed_value"], "1")

    def test_duplicate_mag_id_is_rejected(self):
        self._add_attempt(ATTEMPT_A, recovered_bin_count=2)
        self._publish(
            {
                "mag_outputs": [
                    self._mag_candidate(
                        mag_id="duplicate", native_bin_id="native-1", fasta_bytes=FASTA_A
                    ),
                    self._mag_candidate(
                        mag_id="duplicate", native_bin_id="native-2", fasta_bytes=FASTA_B
                    ),
                ]
            }
        )
        rows = self._current_rows()
        self.assertEqual(rows["binning_attempt_output.tsv"], [])
        self.assertEqual(
            [row["failure_code"] for row in rows["phase4_failures.tsv"]], ["DUPLICATE_MAG_ID"]
        )

    def test_duplicate_native_id_in_same_binner_is_rejected(self):
        self._add_attempt(ATTEMPT_A, recovered_bin_count=2)
        self._publish(
            {
                "mag_outputs": [
                    self._mag_candidate(mag_id="mag-a", native_bin_id="shared", fasta_bytes=FASTA_A),
                    self._mag_candidate(mag_id="mag-b", native_bin_id="shared", fasta_bytes=FASTA_B),
                ]
            }
        )
        rows = self._current_rows()
        self.assertEqual(rows["binning_attempt_output.tsv"], [])
        self.assertEqual(
            [row["failure_code"] for row in rows["phase4_failures.tsv"]],
            ["DUPLICATE_NATIVE_BIN_ID"],
        )

    def test_same_native_id_in_different_binners_is_accepted(self):
        self._add_attempt(ATTEMPT_A, recovered_bin_count=2)
        self._publish(
            {
                "mag_outputs": [
                    self._mag_candidate(
                        mag_id="mag-a", native_bin_id="shared", binner="metabat2", fasta_bytes=FASTA_A
                    ),
                    self._mag_candidate(
                        mag_id="mag-b", native_bin_id="shared", binner="concoct", fasta_bytes=FASTA_B
                    ),
                ]
            }
        )
        rows = self._current_rows()
        self.assertEqual(len(rows["binning_attempt_output.tsv"]), 2)
        self.assertEqual(rows["phase4_failures.tsv"], [])

    def test_missing_and_mismatched_binner_evidence_fail_closed(self):
        self._add_attempt(ATTEMPT_A, recovered_bin_count=2)
        self._publish(
            {
                "mag_outputs": [
                    self._mag_candidate(
                        mag_id="mag-missing", native_bin_id="native-missing", evidence=None
                    ),
                    self._mag_candidate(
                        mag_id="mag-mismatch",
                        native_bin_id="native-mismatch",
                        binner="concoct",
                        fasta_bytes=FASTA_B,
                        evidence=self._binner_evidence(
                            context_id=CONTEXT_B, binner="concoct", native_bin_id="native-mismatch"
                        ),
                    ),
                ]
            }
        )
        rows = self._current_rows()
        self.assertEqual(rows["binning_attempt_output.tsv"], [])
        codes = {row["failure_code"] for row in rows["phase4_failures.tsv"]}
        self.assertIn("BINNER_EVIDENCE_MISSING", codes)
        self.assertIn("BINNER_EVIDENCE_MISMATCH", codes)

    # ------------------------------------------------------------------
    # Crash points, corruption, and concurrency
    # ------------------------------------------------------------------
    def test_crash_after_stage_leaves_no_current_or_staging(self):
        phase4_dir = self.root / "v1" / "phase4"

        def crash(context: dict[str, Any]) -> None:
            self.assertTrue(context["staging_dir"].is_dir())
            raise RuntimeError("simulated staging crash")

        with self.assertRaises(RuntimeError):
            self._publish(
                {"input_genomes": [self._input_candidate()]},
                hooks={"after_stage": crash},
            )

        self.assertFalse((phase4_dir / "CURRENT").exists())
        self.assertEqual(list((phase4_dir / "staging").iterdir()), [])
        self.assertEqual(self._generation_dirs(), [])

    def test_crash_after_generation_publish_leaves_current_unchanged(self):
        first = self._publish({"input_genomes": [self._input_candidate()]})
        pointer_before = (self.root / "v1" / "phase4" / "CURRENT").read_bytes()
        self._add_attempt(ATTEMPT_A)

        def crash(context: dict[str, Any]) -> None:
            self.assertTrue(context["generation_dir"].is_dir())
            raise RuntimeError("simulated generation publish crash")

        with self.assertRaises(RuntimeError):
            self._publish(
                {"mag_outputs": [self._mag_candidate()]},
                hooks={"after_generation_publish": crash},
            )

        self.assertEqual((self.root / "v1" / "phase4" / "CURRENT").read_bytes(), pointer_before)
        self.assertEqual(
            pub.read_current_generation(self.root)["generation_id"], first["generation_id"]
        )
        retry = self._publish({"mag_outputs": [self._mag_candidate()]})
        self.assertTrue(retry["reused"])
        self.assertEqual(
            (self.root / "v1" / "phase4" / "CURRENT").read_bytes(),
            self._pointer_bytes_for(retry["generation_id"]),
        )

    def test_crash_before_pointer_replace_leaves_current_unchanged(self):
        first = self._publish({"input_genomes": [self._input_candidate()]})
        pointer_before = (self.root / "v1" / "phase4" / "CURRENT").read_bytes()
        self._add_attempt(ATTEMPT_A)

        phase4_dir = self.root / "v1" / "phase4"

        def crash(context: dict[str, Any]) -> None:
            self.assertEqual((phase4_dir / "CURRENT").read_bytes(), pointer_before)
            raise RuntimeError("simulated pre-commit crash")

        with self.assertRaises(RuntimeError):
            self._publish(
                {"mag_outputs": [self._mag_candidate()]},
                hooks={"after_pointer_temp": crash},
            )

        self.assertEqual((self.root / "v1" / "phase4" / "CURRENT").read_bytes(), pointer_before)
        self.assertEqual(pub.read_current_generation(self.root)["generation_id"], first["generation_id"])
        self.assertEqual(list(phase4_dir.glob(".CURRENT.tmp-*")), [])
        self.assertEqual(len(self._generation_dirs()), 2)

    def test_post_commit_hook_failure_does_not_roll_back(self):
        self._publish({"input_genomes": [self._input_candidate()]})
        self._add_attempt(ATTEMPT_A)
        seen: dict[str, Any] = {}

        def crash(context: dict[str, Any]) -> None:
            seen["generation_id"] = context["generation_id"]
            raise RuntimeError("simulated post-commit crash")

        with self.assertRaises(RuntimeError):
            self._publish(
                {"mag_outputs": [self._mag_candidate()]},
                hooks={"after_pointer_replace": crash},
            )

        current = pub.read_current_generation(self.root)
        self.assertEqual(current["generation_id"], seen["generation_id"])
        self.assertEqual(len(self._current_rows()["binning_attempt_output.tsv"]), 1)

    def test_post_commit_verification_failure_is_integrity_error(self):
        self._publish({"input_genomes": [self._input_candidate()]})
        self._add_attempt(ATTEMPT_A)

        def corrupt_manifest(context: dict[str, Any]) -> None:
            manifest_path = context["generation_dir"] / "manifest.json"
            manifest_path.write_bytes(manifest_path.read_bytes() + b"x")

        with self.assertRaises(pub.Phase4IntegrityError) as caught:
            self._publish(
                {"mag_outputs": [self._mag_candidate()]},
                hooks={"after_pointer_replace": corrupt_manifest},
            )
        self.assertIn("post-commit", str(caught.exception))
        with self.assertRaises(pub.Phase4PublisherError):
            pub.read_current_generation(self.root)

    def test_corrupt_pointer_hard_fails(self):
        published = self._publish({"input_genomes": [self._input_candidate()]})
        pointer_path = self.root / "v1" / "phase4" / "CURRENT"
        pointer_path.write_bytes(b"{}\n")
        with self.assertRaises(pub.Phase4PublisherError):
            pub.read_current_generation(self.root)
        with self.assertRaises(pub.Phase4PublisherError):
            self._publish({"input_genomes": [self._input_candidate()]})
        self.assertEqual(
            pointer_path.read_bytes(), b"{}\n"
        )
        self.assertEqual(pub.read_current_generation.__name__, "read_current_generation")
        self.assertEqual(len(self._generation_dirs()), 1)
        self.assertTrue((self.root / "v1" / "phase4" / "generations" / published["generation_id"]).is_dir())

    def test_symlinked_pointer_is_rejected(self):
        self._publish({"input_genomes": [self._input_candidate()]})
        phase4_dir = self.root / "v1" / "phase4"
        pointer_path = phase4_dir / "CURRENT"
        original = pointer_path.read_bytes()
        alias = phase4_dir / "CURRENT.alias"
        alias.write_bytes(original)
        pointer_path.unlink()
        pointer_path.symlink_to(alias.name)
        with self.assertRaises(pub.Phase4PublisherError) as caught:
            pub.read_current_generation(self.root)
        self.assertIn("symlink", str(caught.exception))

    def test_corrupt_generation_hard_fails(self):
        published = self._publish({"input_genomes": [self._input_candidate()]})
        generation_dir = self.root / "v1" / "phase4" / "generations" / published["generation_id"]
        tsv_path = generation_dir / "genome_registry.tsv"
        tsv_path.write_bytes(tsv_path.read_bytes() + b"tamper\n")
        with self.assertRaises(pub.Phase4PublisherError):
            pub.read_current_generation(self.root)
        with self.assertRaises(pub.Phase4PublisherError):
            self._publish({"input_genomes": [self._input_candidate()]})
        self.assertEqual(
            (self.root / "v1" / "phase4" / "CURRENT").read_bytes(),
            self._pointer_bytes_for(published["generation_id"]),
        )

    def _pointer_bytes_for(self, generation_id: str) -> bytes:
        manifest_path = (
            self.root / "v1" / "phase4" / "generations" / generation_id / "manifest.json"
        )
        return af.canonical_json(
            {
                "pointer_version": 1,
                "contract_version": "phase4_publication_v1",
                "generation_id": generation_id,
                "manifest_sha256": af.H_bytes(manifest_path.read_bytes()),
            }
        ) + b"\n"

    def test_publication_holds_exactly_one_exclusive_lock(self):
        events: list[str] = []
        locked_flags: list[int] = []
        opened_paths: dict[int, str] = {}
        original_flock = pub.fcntl.flock
        original_open = pub.os.open

        def recording_open(*args: Any, **kwargs: Any) -> int:
            descriptor = original_open(*args, **kwargs)
            opened_paths[descriptor] = os.fspath(args[0])
            return descriptor

        def recording_flock(descriptor: int, operation: int) -> None:
            lock_file = opened_paths.get(descriptor, "")
            if lock_file.endswith(".phase4-publish.lock") and operation == fcntl.LOCK_EX:
                locked_flags.append(operation)
            original_flock(descriptor, operation)

        pub.os.open = recording_open
        pub.fcntl.flock = recording_flock
        self.addCleanup(setattr, pub.fcntl, "flock", original_flock)
        self.addCleanup(setattr, pub.os, "open", original_open)
        self._publish({"input_genomes": [self._input_candidate()]}, trace=events)
        self.assertEqual(events.count("lock_acquired"), 1)
        self.assertEqual(locked_flags.count(fcntl.LOCK_EX), 1)

    def test_concurrent_publishers_serialize_and_merge(self):
        barrier = threading.Barrier(2)
        results: list[dict[str, Any]] = []
        errors: list[BaseException] = []

        def publish(candidate: dict[str, Any]) -> None:
            try:
                barrier.wait(timeout=15)
                results.append(self._publish({"input_genomes": [candidate]}))
            except BaseException as exc:  # pragma: no cover - surfaced by assertions
                errors.append(exc)

        threads = [
            threading.Thread(target=publish, args=(self._input_candidate(sample_id=SAMPLE_A),)),
            threading.Thread(
                target=publish,
                args=(self._input_candidate(sample_id=SAMPLE_B, fasta_bytes=FASTA_B),),
            ),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        self.assertEqual(len({result["generation_id"] for result in results}), 2)
        rows = self._current_rows()
        self.assertEqual(len(rows["input_genome_source.tsv"]), 2)
        self.assertEqual(
            sorted(row["sample_id"] for row in rows["input_genome_source.tsv"]),
            sorted([SAMPLE_A, SAMPLE_B]),
        )
        self.assertEqual(len(self._generation_dirs()), 2)


if __name__ == "__main__":
    unittest.main()
