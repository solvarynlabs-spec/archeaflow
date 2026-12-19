#!/usr/bin/env python3
"""Parent-side Phase 4 workflow wrapper tests.

These tests exercise the narrow CLI that converts declared file paths into the
exact byte payloads required by the accepted Phase 4 publisher. They use only
synthetic fixtures and never launch Nextflow or an adapter.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
STATIC_FIXTURES = ROOT / "tests" / "identity" / "test_data" / "phase4"
WRAPPER = ROOT / "bin" / "identity" / "phase4_parent.py"

sys.path.insert(0, str(ROOT / "bin" / "identity"))
import archeaflow_identity as af  # noqa: E402
import phase4_identity as p4  # noqa: E402


class TestPhase4Parent(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.fixtures = self.base / "fixtures"
        shutil.copytree(STATIC_FIXTURES, self.fixtures)
        self.root = self.base / "root"
        self.work = self.base / "work"
        self.output = self.base / "out"
        self.task = self.base / "task"
        for directory in (self.root, self.work, self.output, self.task):
            directory.mkdir(parents=True)

    def tearDown(self) -> None:
        self.temp.cleanup()

    # ------------------------------------------------------------------
    # Fixture helpers
    # ------------------------------------------------------------------
    def _write_request(self, name: str, adapter: str, run_id: str, fields: dict[str, Path]) -> Path:
        path = self.base / "requests" / f"{name}.yml"
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            f"adapter: {adapter}",
            f"run_id: {run_id}",
            "inputs:",
            "  sample_id: sampleA",
            "  source_sample_id: sampleA",
        ]
        for key, value in fields.items():
            lines.append(f"  {key}: {value}")
        lines.append("parameters: {}")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def _write_artifacts(self, name: str, run_id: str, *, mag: bool) -> Path:
        path = self.base / "artifacts" / f"{name}.yml"
        path.parent.mkdir(parents=True, exist_ok=True)
        if mag:
            provenance = self.fixtures / "handoffs/phase4-nf-mag.mag/provenance/mag_provenance.yml"
            document = {
                "adapter": "mag",
                "pipeline": "nf-core/mag",
                "pipeline_version": "5.5.0",
                "run_id": run_id,
                "validated_status": "SUCCESS",
                "provenance": {
                    "status": "PUBLISHED",
                    "declared_status": "SUCCESS",
                    "declared_path": str(provenance),
                    "published_path": "provenance/mag_provenance.yml",
                    "filename": "mag_provenance.yml",
                    "size_bytes": provenance.stat().st_size,
                    "sha256": hashlib.sha256(provenance.read_bytes()).hexdigest(),
                    "adapter_run_id": run_id,
                    "pipeline": "nf-core/mag",
                    "identity": "copied_verbatim",
                    "reason": "",
                },
            }
        else:
            document = {
                "adapter": "funcscan",
                "pipeline": "nf-core/test",
                "pipeline_version": "1.0.0",
                "run_id": run_id,
                "validated_status": "SUCCESS",
                "provenance": {"status": "NOT_APPLICABLE", "published_path": ""},
            }
        path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
        return path

    def _envelope(self, name: str) -> Path:
        return self.fixtures / "envelopes" / name

    def _tsv_files(self, directory: Path) -> list[str]:
        return sorted(str(path) for path in directory.glob("*.tsv"))

    def _manifest(
        self,
        *,
        scenario: str,
        root: Path | None = None,
    ) -> dict[str, Any]:
        manifest: dict[str, Any] = {
            "phase2_files": self._tsv_files(self.fixtures / "phase2"),
            "phase3_files": self._tsv_files(
                self.fixtures / ("phase3_mag" if scenario == "full" else "phase3_empty")
            ),
            "requests": [],
            "envelopes": [],
            "artifacts": [],
            "phase3_summaries": [],
            "phase3_metadata": [],
            "handoffs": [],
        }
        fasta = self.fixtures / "fasta"
        if scenario in {"input", "full"}:
            manifest["requests"].append(
                str(self._write_request(
                    "fasta", "funcscan", "phase4-nf-fasta", {"fasta": fasta / "input.fa"}))
            )
            manifest["envelopes"].append(str(self._envelope("funcscan_fasta.json")))
            manifest["artifacts"].append(
                str(self._write_artifacts("fasta", "phase4-nf-fasta", mag=False))
            )
        if scenario in {"assembly", "full"}:
            manifest["requests"].append(
                str(self._write_request(
                    "assembly", "funcscan", "phase4-nf-assembly",
                    {"assembly": fasta / "assembly.fa"}))
            )
            manifest["envelopes"].append(str(self._envelope("funcscan_assembly.json")))
        if scenario in {"reads", "full"}:
            manifest["requests"].append(
                str(self._write_request(
                    "mag", "mag", "phase4-nf-mag", {
                        "short_reads_1": fasta / "r1.fq",
                        "short_reads_2": fasta / "r2.fq",
                    }))
            )
            manifest["envelopes"].append(str(self._envelope("mag_reads.json")))
        if scenario == "full":
            manifest["artifacts"].append(
                str(self._write_artifacts("mag", "phase4-nf-mag", mag=True))
            )
            manifest["phase3_summaries"] = [
                str(self.fixtures / "summaries/phase4-nf-mag.json")
            ]
            manifest["phase3_metadata"] = [
                str(self.fixtures / "metadata/phase4-nf-mag.json"),
                str(self.fixtures / "metadata/no_phase3.json"),
                str(self.fixtures / "metadata/phase3_run_summary.json"),
            ]
            manifest["handoffs"] = [
                str(self.fixtures / "handoffs/phase4-nf-mag.mag")
            ]
        else:
            manifest["artifacts"].append(
                str(self._write_artifacts("reads", "phase4-nf-mag", mag=False))
            )
        if root is not None:
            manifest["_root"] = str(root)
        return manifest

    def _run(self, manifest: dict[str, Any], *, output_name: str = "result.json",
             root: Path | None = None,
             failure_name: str | None = None
             ) -> tuple[subprocess.CompletedProcess[str], Path]:
        root = root or self.root
        manifest = dict(manifest)
        manifest.pop("_root", None)
        manifest_path = self.base / f"inputs_{output_name}.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        output_path = self.base / output_name
        command = [
            sys.executable,
            str(WRAPPER),
            "publish-generation",
            "--inputs", str(manifest_path),
            "--root", str(root),
            "--base-dir", str(self.base),
            "--work-dir", str(self.work),
            "--output-dir", str(self.output),
            "--output", str(output_path),
            "--candidates-output", str(self.base / f"audit_{output_name}"),
        ]
        if failure_name:
            command += ["--failure-output", str(self.base / failure_name)]
        env = os.environ.copy()
        identity_src = str(ROOT / "identity" / "src")
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = os.pathsep.join(
            part for part in (identity_src, existing) if part
        )
        completed = subprocess.run(
            command,
            cwd=self.task,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        return completed, output_path

    def _audit(self, output_name: str) -> dict[str, Any]:
        return json.loads((self.base / f"audit_{output_name}").read_text(encoding="utf-8"))

    @staticmethod
    def _snapshot(directory: Path) -> dict[str, str]:
        if not directory.exists():
            return {}
        return {
            str(path.relative_to(directory)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(directory.rglob("*")) if path.is_file()
        }

    # ------------------------------------------------------------------
    # Tests
    # ------------------------------------------------------------------
    def test_stable_input_mapping(self) -> None:
        completed, result = self._run(self._manifest(scenario="full"), output_name="stable.json")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        publication = json.loads(result.read_text(encoding="utf-8"))
        self.assertEqual(publication["row_counts"]["input_genome_source.tsv"], 2)
        audit = self._audit("stable.json")
        by_role = {item["role"]: item for item in audit["input_genomes"]
                   if item["role"] in {"FASTA", "ASSEMBLY"}}
        self.assertEqual(by_role["FASTA"]["source_field"], "fasta")
        self.assertEqual(by_role["FASTA"]["slot_token"], "default")
        self.assertEqual(by_role["ASSEMBLY"]["source_field"], "assembly")
        self.assertEqual(by_role["ASSEMBLY"]["slot_token"], "assembly")
        for item in by_role.values():
            raw = Path(item["declared_path"]).read_bytes()
            self.assertEqual(item["raw_sha256"], af.H_bytes(raw))
            self.assertEqual(item["content_digest"], p4.normalize_fasta_content(raw)[1])
            self.assertTrue(
                (self.root / "v1/objects/AF-FASTA-1" / f"{item['content_digest']}.fasta").is_file()
            )

    def test_dispatched_request_key_and_relative_path(self) -> None:
        manifest = self._manifest(scenario="input")
        request_path = Path(manifest["requests"][0])
        request = yaml.safe_load(request_path.read_text(encoding="utf-8"))
        declared = request["inputs"]["fasta"]
        request.pop("adapter")
        request.pop("run_id")
        request["identity_envelope"] = {"adapter": "funcscan", "run_id": "phase4-nf-fasta"}
        request["inputs"]["fasta"] = os.path.relpath(declared, request_path.parent)
        request_path.write_text(yaml.safe_dump(request, sort_keys=False), encoding="utf-8")

        completed, result = self._run(manifest, output_name="dispatched.json")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        publication = json.loads(result.read_text(encoding="utf-8"))
        self.assertEqual(publication["row_counts"]["input_genome_source.tsv"], 1)
        audit = self._audit("dispatched.json")
        self.assertEqual(audit["input_genomes"][0]["declared_path"], str(Path(declared).resolve()))

    def test_phase3_aggregate_metadata_is_not_evidence(self) -> None:
        manifest = self._manifest(scenario="full")
        extra = self.fixtures / "metadata" / "phase4-nf-mag.envelope.json"
        extra.write_text('{"not": "a phase 3 evidence record"}', encoding="utf-8")
        manifest["phase3_metadata"].append(str(extra))
        completed, result = self._run(manifest, output_name="aggregate.json")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        publication = json.loads(result.read_text(encoding="utf-8"))
        self.assertEqual(publication["row_counts"]["binning_attempt_output.tsv"], 1)

    def test_reads_are_never_genome_records_and_empty_candidates_are_noop(self) -> None:
        completed, result = self._run(self._manifest(scenario="reads"), output_name="reads.json")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        publication = json.loads(result.read_text(encoding="utf-8"))
        self.assertEqual(publication["status"], "noop")
        self.assertEqual(publication["reason"], "no_phase4_candidates")
        self.assertEqual(
            publication["candidate_counts"],
            {"input_genomes": 0, "mag_outputs": 0, "failures": 0},
        )
        self.assertFalse((self.root / "v1/phase4").exists())
        audit = self._audit("reads.json")
        self.assertEqual(len(audit["input_genomes"]), 2)
        self.assertTrue(all(item["role"] in {"R1", "R2"} for item in audit["input_genomes"]))
        self.assertTrue(all(item["skipped_reason"] == "ineligible role"
                            for item in audit["input_genomes"]))
        self.assertTrue(all(item["content_digest"] == "" for item in audit["input_genomes"]))

    def test_empty_candidates_do_not_create_current_or_objects(self) -> None:
        completed, result = self._run(self._manifest(scenario="reads"), output_name="empty.json")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        receipt = json.loads(result.read_text(encoding="utf-8"))
        self.assertEqual(receipt["status"], "noop")
        self.assertEqual(receipt["current_pointer"], "unchanged")
        self.assertFalse((self.root / "v1" / "phase4" / "CURRENT").exists())
        self.assertFalse((self.root / "v1" / "objects").exists())
        self.assertEqual(self._snapshot(self.root), {})

    def test_empty_candidates_preserve_existing_current_byte_for_byte(self) -> None:
        seeded, seed_result = self._run(
            self._manifest(scenario="input"), output_name="seed-input.json"
        )
        self.assertEqual(seeded.returncode, 0, seeded.stderr)
        seed = json.loads(seed_result.read_text(encoding="utf-8"))
        pointer = self.root / "v1/phase4/CURRENT"
        generations = self.root / "v1/phase4/generations"
        objects = self.root / "v1/objects"
        pointer_before = pointer.read_bytes()
        generations_before = self._snapshot(generations)
        objects_before = self._snapshot(objects)

        completed, result = self._run(
            self._manifest(scenario="reads"), output_name="empty-existing.json"
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        receipt = json.loads(result.read_text(encoding="utf-8"))
        self.assertEqual(receipt["status"], "noop")
        self.assertEqual(pointer.read_bytes(), pointer_before)
        self.assertEqual(self._snapshot(generations), generations_before)
        self.assertEqual(self._snapshot(objects), objects_before)
        self.assertEqual(len(list(generations.iterdir())), 1)
        self.assertEqual(seed["generation_id"], json.loads(pointer.read_text())["generation_id"])

    def test_validation_failure_leaves_current_and_phase3_objects_unchanged(self) -> None:
        seeded, seed_result = self._run(
            self._manifest(scenario="full"), output_name="seed-full.json"
        )
        self.assertEqual(seeded.returncode, 0, seeded.stderr)
        seed = json.loads(seed_result.read_text(encoding="utf-8"))
        pointer = self.root / "v1/phase4/CURRENT"
        pointer_before = pointer.read_bytes()
        generations = self.root / "v1/phase4/generations"
        generations_before = self._snapshot(generations)
        objects = self.root / "v1/objects"
        objects_before = self._snapshot(objects)
        sequence_tsv = self.fixtures / "phase3_mag/sequence_object.tsv"
        sequence_before = sequence_tsv.read_bytes()

        manifest = self._manifest(scenario="full")
        context_path = self.fixtures / "phase3_mag/binning_context.tsv"
        lines = context_path.read_text(encoding="utf-8").splitlines()
        header, *rows = lines
        cells = rows[0].split("\t")
        cells[2] = "0" * 64
        context_path.write_text("\n".join([header, "\t".join(cells)]) + "\n", encoding="utf-8")

        completed, _ = self._run(
            manifest,
            output_name="invalid-context.json",
            failure_name="failure-invalid-context.json",
        )
        self.assertNotEqual(completed.returncode, 0)
        failure = json.loads(
            (self.base / "failure-invalid-context.json").read_text(encoding="utf-8")
        )
        self.assertEqual(failure["status"], "failed")
        self.assertEqual(failure["phase3_rollback"], "not_performed")
        self.assertFalse(failure["phase4_partial_publication"])
        self.assertIn("not rolled back", completed.stderr)
        self.assertIn("not partially published", completed.stderr)
        self.assertEqual(pointer.read_bytes(), pointer_before)
        self.assertEqual(self._snapshot(generations), generations_before)
        self.assertEqual(self._snapshot(objects), objects_before)
        self.assertEqual(sequence_tsv.read_bytes(), sequence_before)
        self.assertEqual(seed["generation_id"], json.loads(pointer.read_text())["generation_id"])

    def test_indexed_slot_fails_closed(self) -> None:
        manifest = self._manifest(scenario="input")
        envelope_path = self.base / "envelopes" / "indexed.json"
        envelope_path.parent.mkdir(parents=True, exist_ok=True)
        envelope = json.loads(Path(manifest["envelopes"][0]).read_text(encoding="utf-8"))
        envelope["samples"][0]["inputs"][0]["slot_token"] = "genome-1"
        envelope_path.write_text(json.dumps(envelope), encoding="utf-8")
        manifest["envelopes"] = [str(envelope_path)]
        completed, _ = self._run(manifest, output_name="indexed.json")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("cannot validate indexed slot", completed.stderr)

    def test_mag_raw_sha_provenance_is_authoritative(self) -> None:
        manifest = self._manifest(scenario="full")
        fasta = self.fixtures / "handoffs/phase4-nf-mag.mag/bins/sampleA/MAG-A.fa"
        fasta.write_bytes(fasta.read_bytes() + b">tamper\nACGT\n")
        completed, _ = self._run(manifest, output_name="tampered.json")
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("raw SHA provenance conflicts", completed.stderr)

    def test_mag_canonical_identity_never_uses_adapter_ids(self) -> None:
        completed, result = self._run(self._manifest(scenario="full"), output_name="mag.json")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        publication = json.loads(result.read_text(encoding="utf-8"))
        self.assertEqual(publication["row_counts"]["binning_attempt_output.tsv"], 1)
        audit = self._audit("mag.json")
        mag = audit["mag_outputs"][0]
        self.assertEqual(mag["mag_id"], "MAG-A")
        self.assertEqual(mag["native_bin_id"], "native-1")
        self.assertNotIn("genome_id", mag)
        generation = (
            self.root / "v1/phase4/generations" / publication["generation_id"]
        )
        self.assertNotIn("MAG-A", (generation / "genome_registry.tsv").read_text(encoding="utf-8"))
        self.assertIn("MAG-A", (generation / "binning_attempt_output.tsv").read_text(encoding="utf-8"))

    def test_resume_reuses_one_immutable_generation(self) -> None:
        manifest = self._manifest(scenario="full")
        first, first_result = self._run(manifest, output_name="first.json")
        self.assertEqual(first.returncode, 0, first.stderr)
        second, second_result = self._run(manifest, output_name="second.json")
        self.assertEqual(second.returncode, 0, second.stderr)
        first_publication = json.loads(first_result.read_text(encoding="utf-8"))
        second_publication = json.loads(second_result.read_text(encoding="utf-8"))
        self.assertFalse(first_publication["reused"])
        self.assertTrue(second_publication["reused"])
        self.assertEqual(second_publication["generation_id"], first_publication["generation_id"])
        self.assertEqual(second_publication["previous_generation_id"],
                         first_publication["generation_id"])
        self.assertEqual(
            len(list((self.root / "v1/phase4/generations").iterdir())), 1
        )

    def test_root_isolation_is_preserved(self) -> None:
        manifest = self._manifest(scenario="input")
        nested_root = self.work / "nested-root"
        nested_root.mkdir(parents=True)
        completed, _ = self._run(manifest, output_name="nested.json", root=nested_root)
        self.assertNotEqual(completed.returncode, 0)
        self.assertIn("is inside", completed.stderr)


if __name__ == "__main__":
    unittest.main()
