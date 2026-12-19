"""Phase 4 parent-owned canonical genome identity boundary tests.

These use the installed shared identity package unchanged and synthetic
FASTA/metadata fixtures; no pipeline, database, container, or network access
is involved.
"""
from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "bin" / "identity"))

import archeaflow_identity as af  # noqa: E402
import phase4_identity as p4  # noqa: E402


CREATED_AT = "2026-11-26T00:00:00+00:00"
SUBMISSION_ID = "bdaff49d-0e5e-49f7-b71d-c58a58ba76ab"
OTHER_SUBMISSION_ID = "bdaff49d-0e5e-49f7-b71d-c58a58ba76ac"

SAMPLE_A = af.H(["phase4-test-sample-a"])
SAMPLE_B = af.H(["phase4-test-sample-b"])
CONTEXT_A = af.H(["phase4-test-context-a"])
CONTEXT_B = af.H(["phase4-test-context-b"])
CONTEXT_A_2 = af.H(["phase4-test-context-a-2"])
ATTEMPT_A = af.H(["phase4-test-attempt-a"])
ATTEMPT_A_2 = af.H(["phase4-test-attempt-a-2"])
ATTEMPT_B = af.H(["phase4-test-attempt-b"])

REQUEST_DIGEST = af.H(["phase4-test-request"])
PARAMS_DIGEST = af.H(["phase4-test-params"])

FASTA_A = b">contigB\nACGT\n>contigA\nTTTTGGGG\n"
FASTA_B = b">contigC\nAAAACCCC\n>contigD\nGGGGTTTT\n"

# Golden vectors: computed once from the accepted immutable formulas.
RAW_A = "598fb381c8ab14b62a21633a24c45414549efdd2fd3ae46060b98b27c473aa8e"
CONTENT_A = "8424a47f112051edf2502a1fdc1be1ffbd9c2021e373b88a1f5c91648536dc34"
MAG_ID_A = "5c5bc7149ef646bb598c74c7e6f37e6b2248580ddbb873ebdfacbe1e34476fdc"
INPUT_ID_A = "51f52f700f3cd88d09919229a748dd428fe3fe32ac9a4f5648e644f3acfac243"

RAW_B = "5e95ce454bdae278fca76459a5e9306b544fbf168243de6bb3e456ba80498d17"
CONTENT_B = "5e95ce454bdae278fca76459a5e9306b544fbf168243de6bb3e456ba80498d17"

HEX64 = re.compile(r"^[0-9a-f]{64}$")


class TestPhase4Schemas(unittest.TestCase):
    def test_exact_headers_and_no_removed_columns(self):
        self.assertEqual(
            p4.GENOME_REGISTRY_SCHEMA.header,
            (
                "genome_id",
                "genome_kind",
                "identity_tag",
                "normalization_version",
                "content_digest",
                "identity_scope_id",
                "sample_id",
                "binning_context_id",
                "identity_impl_version",
                "created_at",
            ),
        )
        self.assertNotIn("first_submission_id", p4.GENOME_REGISTRY_SCHEMA.header)

        self.assertEqual(
            p4.INPUT_GENOME_SOURCE_SCHEMA.header,
            (
                "submission_id",
                "sample_id",
                "slot_token",
                "role",
                "source_field",
                "genome_id",
                "envelope_content_digest",
                "media_type",
                "request_digest",
                "params_digest",
                "identity_impl_version",
                "created_at",
            ),
        )
        self.assertEqual(
            p4.INPUT_GENOME_SOURCE_SCHEMA.unique_keys,
            (("submission_id", "sample_id", "slot_token"),),
        )

        self.assertEqual(
            p4.BINNING_ATTEMPT_OUTPUT_SCHEMA.header,
            (
                "binning_attempt_id",
                "submission_id",
                "mag_id",
                "native_bin_id",
                "binner",
                "genome_id",
                "normalization_version",
                "content_digest",
                "raw_sha256",
                "identity_impl_version",
                "created_at",
            ),
        )
        for forbidden in (
            "output_status",
            "validation_status",
            "qc_status",
            "taxonomy_status",
        ):
            self.assertNotIn(forbidden, p4.BINNING_ATTEMPT_OUTPUT_SCHEMA.header)

        self.assertEqual(len(p4.PHASE4_FAILURES_SCHEMA.header), 13)
        self.assertEqual(
            p4.PHASE4_FAILURES_SCHEMA.header,
            (
                "subject_kind",
                "submission_id",
                "sample_id",
                "slot_token",
                "binning_attempt_id",
                "mag_id",
                "native_bin_id",
                "binner",
                "failure_code",
                "failure_message",
                "expected_value",
                "observed_value",
                "created_at",
            ),
        )


class TestPhase4Helpers(unittest.TestCase):
    def _sequence_objects(self, *digests: str):
        rows = {}
        for digest in digests:
            p4.require_sha256(digest, "content_digest")
            key = (p4.AF_FASTA_VERSION, digest)
            rows[key] = {
                "normalization_version": p4.AF_FASTA_VERSION,
                "content_digest": digest,
                "object_path": f"objects/AF-FASTA-1/{digest}.fa",
                "byte_size": "32",
                "identity_impl_version": p4.IDENTITY_IMPL_VERSION,
                "created_at": CREATED_AT,
            }
        return rows

    def _canonical_samples(self):
        return [SAMPLE_A, SAMPLE_B]

    def _contexts(self):
        return {
            CONTEXT_A: {
                "binning_context_id": CONTEXT_A,
                "sample_id": SAMPLE_A,
            },
            CONTEXT_B: {
                "binning_context_id": CONTEXT_B,
                "sample_id": SAMPLE_B,
            },
        }

    def _submission_samples(self):
        return {
            SUBMISSION_ID: [SAMPLE_A, SAMPLE_B],
            OTHER_SUBMISSION_ID: [SAMPLE_B],
        }

    def _attempts(self, *attempt_ids: str, recovered_counts=None, statuses=None):
        templates = {
            ATTEMPT_A: {
                "binning_attempt_id": ATTEMPT_A,
                "submission_id": SUBMISSION_ID,
                "sample_id": SAMPLE_A,
                "binning_context_id": CONTEXT_A,
                "binning_status": "SUCCESS",
                "recovered_bin_count": 1,
            },
            ATTEMPT_A_2: {
                "binning_attempt_id": ATTEMPT_A_2,
                "submission_id": SUBMISSION_ID,
                "sample_id": SAMPLE_A,
                "binning_context_id": CONTEXT_A,
                "binning_status": "SUCCESS",
                "recovered_bin_count": 1,
            },
            ATTEMPT_B: {
                "binning_attempt_id": ATTEMPT_B,
                "submission_id": SUBMISSION_ID,
                "sample_id": SAMPLE_B,
                "binning_context_id": CONTEXT_B,
                "binning_status": "SUCCESS",
                "recovered_bin_count": 1,
            },
        }
        if not attempt_ids:
            attempt_ids = tuple(templates)
        recovered_counts = recovered_counts or {}
        statuses = statuses or {}
        result = {}
        for attempt_id in attempt_ids:
            row = dict(templates[attempt_id])
            row["recovered_bin_count"] = recovered_counts.get(
                attempt_id, row["recovered_bin_count"]
            )
            row["binning_status"] = statuses.get(attempt_id, row["binning_status"])
            result[attempt_id] = row
        return result

    def _input_registry(self, *, sample_id=SAMPLE_A, fasta_bytes=FASTA_A):
        content_digest, genome_id = p4.derive_input_genome_identity(
            fasta_bytes, sample_id
        )
        registry = p4.build_genome_registry_row(
            genome_kind=p4.GENOME_KIND_INPUT,
            content_digest=content_digest,
            sample_id=sample_id,
            created_at=CREATED_AT,
            canonical_samples=self._canonical_samples(),
            sequence_objects=self._sequence_objects(content_digest),
        )
        self.assertEqual(registry["genome_id"], genome_id)
        return registry

    def _input_observation(
        self,
        registry,
        *,
        role="FASTA",
        submission_id=SUBMISSION_ID,
        slot_token=None,
        entry_index=1,
        entry_count=1,
    ):
        return p4.build_input_genome_source_row(
            submission_id=submission_id,
            sample_id=registry["sample_id"],
            role=role,
            genome_id=registry["genome_id"],
            envelope_content_digest=(
                RAW_A if registry["content_digest"] == CONTENT_A else RAW_B
            ),
            media_type="application/fasta",
            request_digest=REQUEST_DIGEST,
            params_digest=PARAMS_DIGEST,
            created_at=CREATED_AT,
            submission_samples=self._submission_samples(),
            genome_registry_rows=[registry],
            slot_token=slot_token,
            entry_index=entry_index,
            entry_count=entry_count,
        )

    def _mag_pair(
        self,
        *,
        fasta_bytes=FASTA_A,
        attempt_id=ATTEMPT_A,
        mag_id="mag-1",
        native_bin_id="bin-1",
        binner="metabat2",
        attempts=None,
    ):
        attempts = attempts or self._attempts(attempt_id)
        context_id = attempts[attempt_id]["binning_context_id"]
        content_digest, genome_id = p4.derive_mag_genome_identity(
            fasta_bytes, context_id
        )
        registry, output = p4.build_binning_attempt_output_rows(
            binning_attempt_id=attempt_id,
            submission_id=attempts[attempt_id]["submission_id"],
            mag_id=mag_id,
            native_bin_id=native_bin_id,
            binner=binner,
            fasta_bytes=fasta_bytes,
            created_at=CREATED_AT,
            binning_attempts=attempts,
            binning_contexts=self._contexts(),
            sequence_objects=self._sequence_objects(content_digest),
            canonical_samples=self._canonical_samples(),
            submission_samples=self._submission_samples(),
        )
        self.assertEqual(output["genome_id"], genome_id)
        return registry, output

    def _validate_registry(self, rows, *, sequence_objects=None):
        return p4.validate_genome_registry_rows(
            rows,
            canonical_samples=self._canonical_samples(),
            binning_contexts=self._contexts(),
            sequence_objects=(
                sequence_objects
                if sequence_objects is not None
                else self._sequence_objects(*(row["content_digest"] for row in rows))
            ),
        )

    def _validate_outputs(self, rows, *, attempts=None, check_counts=False):
        return p4.validate_binning_attempt_output_rows(
            rows,
            genome_registry_rows=[
                {
                    "genome_id": row["genome_id"],
                    "genome_kind": p4.GENOME_KIND_MAG,
                    "content_digest": row["content_digest"],
                    "binning_context_id": attempts[row["binning_attempt_id"]][
                        "binning_context_id"
                    ],
                }
                for row in rows
            ],
            binning_attempts=attempts or self._attempts(*(row["binning_attempt_id"] for row in rows)),
            binning_contexts=self._contexts(),
            sequence_objects=self._sequence_objects(
                *(row["content_digest"] for row in rows)
            ),
            canonical_samples=self._canonical_samples(),
            check_counts=check_counts,
        )

    def _failure(
        self,
        *,
        subject_kind="BINNING_ATTEMPT_OUTPUT",
        submission_id=SUBMISSION_ID,
        sample_id="",
        slot_token="",
        binning_attempt_id="",
        mag_id="",
        native_bin_id="",
        binner="",
        failure_code="COUNT_MISMATCH",
        failure_message="test failure",
        expected_value="",
        observed_value="",
    ):
        return {
            "subject_kind": subject_kind,
            "submission_id": submission_id,
            "sample_id": sample_id,
            "slot_token": slot_token,
            "binning_attempt_id": binning_attempt_id,
            "mag_id": mag_id,
            "native_bin_id": native_bin_id,
            "binner": binner,
            "failure_code": failure_code,
            "failure_message": failure_message,
            "expected_value": expected_value,
            "observed_value": observed_value,
            "created_at": CREATED_AT,
        }

    def test_golden_mag_formula_and_lowercase_hex(self):
        content_digest, genome_id = p4.derive_mag_genome_identity(FASTA_A, CONTEXT_A)
        self.assertEqual(content_digest, CONTENT_A)
        self.assertEqual(genome_id, MAG_ID_A)
        self.assertEqual(
            genome_id,
            af.H(["mag_genome_v1", "AF-FASTA-1", CONTEXT_A, CONTENT_A]),
        )
        self.assertRegex(genome_id, HEX64)
        self.assertRegex(content_digest, HEX64)

    def test_golden_input_formula_and_lowercase_hex(self):
        content_digest, genome_id = p4.derive_input_genome_identity(FASTA_A, SAMPLE_A)
        self.assertEqual(content_digest, CONTENT_A)
        self.assertEqual(genome_id, INPUT_ID_A)
        self.assertEqual(
            genome_id,
            af.H(["input_genome_v1", "AF-FASTA-1", SAMPLE_A, CONTENT_A]),
        )
        self.assertRegex(genome_id, HEX64)
        self.assertRegex(content_digest, HEX64)

    def test_invalid_or_uppercase_digest_rejection(self):
        bad_values = (
            "",
            None,
            "abc",
            CONTENT_A.upper(),
            CONTENT_A[:-1] + "g",
            CONTENT_A + "0",
        )
        for bad in bad_values:
            with self.subTest(bad=bad), self.assertRaises(p4.Phase4IdentityError):
                p4.require_sha256(bad, "content_digest")
        with self.assertRaises(p4.Phase4IdentityError):
            p4.derive_input_genome_identity(FASTA_A, SAMPLE_A.upper())
        with self.assertRaises(p4.Phase4IdentityError):
            p4.derive_mag_genome_identity(FASTA_A, CONTEXT_A.upper())

    def test_wrong_identity_tag_rejected(self):
        row = dict(self._input_registry(), identity_tag="mag_genome_v1")
        with self.assertRaises(p4.Phase4IdentityError):
            self._validate_registry([row])

    def test_wrong_genome_kind_scope_combinations_rejected(self):
        input_row = dict(self._input_registry(), identity_scope_id=CONTEXT_A)
        with self.assertRaises(p4.Phase4IdentityError):
            self._validate_registry([input_row])

        mag_row, _ = self._mag_pair()
        mag_row = dict(mag_row, identity_scope_id=SAMPLE_A)
        with self.assertRaises(p4.Phase4IdentityError):
            self._validate_registry([mag_row])

    def test_mag_context_sample_mismatch_rejected(self):
        mag_row, _ = self._mag_pair()
        mismatched = dict(mag_row, sample_id=SAMPLE_B)
        with self.assertRaises(p4.Phase4IdentityError):
            self._validate_registry([mismatched])

    def test_input_genome_with_nonempty_context_rejected(self):
        row = dict(self._input_registry(), binning_context_id=CONTEXT_A)
        with self.assertRaises(p4.Phase4IdentityError):
            self._validate_registry([row])

    def test_missing_sequence_object_rejected(self):
        registry = self._input_registry()
        with self.assertRaises(p4.Phase4IdentityError):
            self._validate_registry([registry], sequence_objects={})
        with self.assertRaises(p4.Phase4IdentityError):
            p4.build_genome_registry_row(
                genome_kind=p4.GENOME_KIND_INPUT,
                content_digest=CONTENT_A,
                sample_id=SAMPLE_A,
                created_at=CREATED_AT,
                canonical_samples=self._canonical_samples(),
                sequence_objects={},
            )

    def test_sequence_object_index_reads_temporary_tsv(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sequence_object.tsv"
            row = self._sequence_objects(CONTENT_A)[
                (p4.AF_FASTA_VERSION, CONTENT_A)
            ]
            path.write_text(
                "\t".join(p4.PHASE3_SEQUENCE_OBJECT_HEADER) + "\n"
                + "\t".join(row[column] for column in p4.PHASE3_SEQUENCE_OBJECT_HEADER)
                + "\n",
                encoding="utf-8",
            )
            index = p4.load_sequence_object_index(path)
            self.assertIn((p4.AF_FASTA_VERSION, CONTENT_A), index)
            p4.require_sequence_object(path, CONTENT_A)

    def test_duplicate_registry_primary_key_rejected(self):
        registry = self._input_registry()
        with self.assertRaises(af.IdentityError):
            self._validate_registry([registry, dict(registry)])

    def test_duplicate_scoped_identity_key_rejected(self):
        registry = self._input_registry()
        first = dict(registry, genome_id=af.H(["phase4-decoy-1"]))
        second = dict(registry, genome_id=af.H(["phase4-decoy-2"]))
        with self.assertRaises(af.IdentityError):
            self._validate_registry([first, second])

    def test_duplicate_binning_attempt_mag_id_rejected(self):
        registry_a, output_a = self._mag_pair(mag_id="mag-1")
        registry_b, output_b = self._mag_pair(
            fasta_bytes=FASTA_B,
            mag_id="mag-1",
            native_bin_id="bin-2",
        )
        with self.assertRaises(af.IdentityError):
            p4.validate_binning_attempt_output_rows(
                [output_a, output_b],
                genome_registry_rows=[registry_a, registry_b],
                binning_attempts=self._attempts(ATTEMPT_A),
                binning_contexts=self._contexts(),
                sequence_objects=self._sequence_objects(CONTENT_A, CONTENT_B),
                canonical_samples=self._canonical_samples(),
                check_counts=False,
            )

    def test_duplicate_native_id_same_binner_rejected(self):
        registry_a, output_a = self._mag_pair(mag_id="mag-1", native_bin_id="bin-1")
        registry_b, output_b = self._mag_pair(
            fasta_bytes=FASTA_B,
            mag_id="mag-2",
            native_bin_id="bin-1",
            binner="metabat2",
        )
        with self.assertRaises(p4.Phase4IdentityError):
            p4.validate_binning_attempt_output_rows(
                [output_a, output_b],
                genome_registry_rows=[registry_a, registry_b],
                binning_attempts=self._attempts(ATTEMPT_A),
                binning_contexts=self._contexts(),
                sequence_objects=self._sequence_objects(CONTENT_A, CONTENT_B),
                canonical_samples=self._canonical_samples(),
                check_counts=False,
            )

    def test_equal_native_id_different_binners_accepted(self):
        registry_a, output_a = self._mag_pair(
            mag_id="mag-1", native_bin_id="bin-1", binner="metabat2"
        )
        registry_b, output_b = self._mag_pair(
            fasta_bytes=FASTA_B,
            mag_id="mag-2",
            native_bin_id="bin-1",
            binner="semibin2",
        )
        rows = p4.validate_binning_attempt_output_rows(
            [output_a, output_b],
            genome_registry_rows=[registry_a, registry_b],
            binning_attempts=self._attempts(ATTEMPT_A),
            binning_contexts=self._contexts(),
            sequence_objects=self._sequence_objects(CONTENT_A, CONTENT_B),
            canonical_samples=self._canonical_samples(),
            check_counts=False,
        )
        self.assertEqual(len(rows), 2)

    def test_same_genome_id_across_distinct_attempts_accepted(self):
        attempts = self._attempts(ATTEMPT_A, ATTEMPT_A_2)
        registry_a, output_a = self._mag_pair(attempt_id=ATTEMPT_A, attempts=attempts)
        _, output_a_2 = self._mag_pair(
            attempt_id=ATTEMPT_A_2,
            mag_id="mag-1",
            attempts=attempts,
        )
        rows = p4.validate_binning_attempt_output_rows(
            [output_a, output_a_2],
            genome_registry_rows=[registry_a],
            binning_attempts=attempts,
            binning_contexts=self._contexts(),
            sequence_objects=self._sequence_objects(CONTENT_A),
            canonical_samples=self._canonical_samples(),
            check_counts=True,
        )
        self.assertEqual({row["genome_id"] for row in rows}, {registry_a["genome_id"]})

    def test_same_content_different_contexts_distinct_mag_ids(self):
        _, id_a = p4.derive_mag_genome_identity(FASTA_A, CONTEXT_A)
        _, id_b = p4.derive_mag_genome_identity(FASTA_A, CONTEXT_B)
        self.assertNotEqual(id_a, id_b)

    def test_same_sample_content_same_input_id_and_different_scope_diff(self):
        _, id_a = p4.derive_input_genome_identity(FASTA_A, SAMPLE_A)
        _, id_a_repeat = p4.derive_input_genome_identity(FASTA_A, SAMPLE_A)
        _, different_sample = p4.derive_input_genome_identity(FASTA_A, SAMPLE_B)
        _, different_content = p4.derive_input_genome_identity(FASTA_B, SAMPLE_A)
        self.assertEqual(id_a, id_a_repeat)
        self.assertNotEqual(id_a, different_sample)
        self.assertNotEqual(id_a, different_content)

    def test_raw_envelope_digest_remains_separate_from_normalized_digest(self):
        registry = self._input_registry()
        observation = self._input_observation(registry)
        self.assertEqual(observation["envelope_content_digest"], RAW_A)
        self.assertNotEqual(observation["envelope_content_digest"], RAW_A.upper())
        self.assertEqual(registry["content_digest"], CONTENT_A)
        self.assertNotEqual(observation["envelope_content_digest"], registry["content_digest"])

    def test_r1_r2_roles_cannot_create_input_records(self):
        registry = self._input_registry()
        for role, field in (("R1", "short_reads_1"), ("R2", "short_reads_2")):
            with self.subTest(role=role), self.assertRaises(p4.Phase4IdentityError):
                p4.build_input_genome_source_row(
                    submission_id=SUBMISSION_ID,
                    sample_id=SAMPLE_A,
                    role=role,
                    genome_id=registry["genome_id"],
                    envelope_content_digest=RAW_A,
                    media_type="application/fastq",
                    request_digest=REQUEST_DIGEST,
                    params_digest=PARAMS_DIGEST,
                    created_at=CREATED_AT,
                    submission_samples=self._submission_samples(),
                    genome_registry_rows=[registry],
                    source_field=field,
                )

    def test_fasta_and_assembly_eligible_roles_create_records(self):
        registry_fasta = self._input_registry(fasta_bytes=FASTA_A)
        registry_assembly = self._input_registry(fasta_bytes=FASTA_B)
        observation_fasta = self._input_observation(
            registry_fasta, role="FASTA"
        )
        observation_assembly = self._input_observation(
            registry_assembly,
            role="ASSEMBLY",
        )
        self.assertEqual(observation_fasta["slot_token"], "default")
        self.assertEqual(observation_assembly["slot_token"], "assembly")
        rows = p4.validate_input_genome_source_rows(
            [observation_fasta, observation_assembly],
            submission_samples=self._submission_samples(),
            genome_registry_rows=[registry_fasta, registry_assembly],
        )
        self.assertEqual(len(rows), 2)

    def test_invalid_fasta_cannot_create_registry_row(self):
        with self.assertRaises(p4.Phase4IdentityError):
            p4.derive_input_genome_identity(b"not-a-fasta\n", SAMPLE_A)
        with self.assertRaises(p4.Phase4IdentityError):
            p4.normalize_fasta_content(b"")

    def test_multiple_input_slots_from_one_sample_remain_separate(self):
        registry_a = self._input_registry(fasta_bytes=FASTA_A)
        registry_b = self._input_registry(fasta_bytes=FASTA_B)
        observation_a = self._input_observation(
            registry_a,
            role="FASTA",
            slot_token="genome-2",
            entry_index=2,
            entry_count=2,
        )
        observation_b = self._input_observation(
            registry_b,
            role="ASSEMBLY",
            slot_token="assembly-2",
            entry_index=2,
            entry_count=2,
        )
        rows = p4.validate_input_genome_source_rows(
            [observation_a, observation_b],
            submission_samples=self._submission_samples(),
            genome_registry_rows=[registry_a, registry_b],
        )
        self.assertEqual(
            [(row["sample_id"], row["slot_token"]) for row in rows],
            [(SAMPLE_A, "assembly-2"), (SAMPLE_A, "genome-2")],
        )

    def test_success_count_validation_requires_exact_accepted_rows(self):
        attempts = self._attempts(
            ATTEMPT_A, recovered_counts={ATTEMPT_A: 2}
        )
        registry_a, output_a = self._mag_pair(
            attempt_id=ATTEMPT_A, mag_id="mag-1", attempts=attempts
        )
        registry_b, output_b = self._mag_pair(
            fasta_bytes=FASTA_B,
            attempt_id=ATTEMPT_A,
            mag_id="mag-2",
            native_bin_id="bin-2",
            attempts=attempts,
        )
        with self.assertRaises(p4.Phase4IdentityError):
            p4.validate_binning_attempt_output_rows(
                [output_a],
                genome_registry_rows=[registry_a],
                binning_attempts=attempts,
                binning_contexts=self._contexts(),
                sequence_objects=self._sequence_objects(CONTENT_A),
                canonical_samples=self._canonical_samples(),
                check_counts=True,
            )
        rows = p4.validate_binning_attempt_output_rows(
            [output_a, output_b],
            genome_registry_rows=[registry_a, registry_b],
            binning_attempts=attempts,
            binning_contexts=self._contexts(),
            sequence_objects=self._sequence_objects(CONTENT_A, CONTENT_B),
            canonical_samples=self._canonical_samples(),
            check_counts=True,
        )
        self.assertEqual(len(rows), 2)

    def test_non_success_attempts_must_have_zero_accepted_rows(self):
        registry, output = self._mag_pair()
        for status in ("ZERO_BINS", "FAILED", "SKIPPED"):
            with self.subTest(status=status), self.assertRaises(p4.Phase4IdentityError):
                p4.validate_binning_attempt_output_rows(
                    [output],
                    genome_registry_rows=[registry],
                    binning_attempts=self._attempts(
                        ATTEMPT_A, statuses={ATTEMPT_A: status}
                    ),
                    binning_contexts=self._contexts(),
                    sequence_objects=self._sequence_objects(CONTENT_A),
                    canonical_samples=self._canonical_samples(),
                    check_counts=True,
                )

    def test_failure_rows_validate_and_do_not_become_accepted_output(self):
        input_failure = self._failure(
            subject_kind="INPUT_GENOME_SOURCE",
            sample_id=SAMPLE_A,
            slot_token="default",
            failure_code="INELIGIBLE_ROLE",
        )
        count_failure = self._failure(
            binning_attempt_id=ATTEMPT_A,
            failure_code="COUNT_MISMATCH",
        )
        failures = p4.validate_phase4_failure_rows(
            [input_failure, count_failure],
            binning_attempts=self._attempts(ATTEMPT_A),
        )
        self.assertEqual(len(failures), 2)
        self.assertTrue(all(row["failure_code"] in p4.FAILURE_CODES for row in failures))

        registry, output = self._mag_pair()
        with self.assertRaises(p4.Phase4IdentityError):
            p4.validate_phase4_tables(
                genome_registry=[registry],
                binning_attempt_output=[output],
                phase4_failures=[
                    self._failure(
                        binning_attempt_id=ATTEMPT_A,
                        mag_id=output["mag_id"],
                        failure_code="PROVENANCE_CONFLICT",
                    )
                ],
                canonical_samples=self._canonical_samples(),
                submission_samples=self._submission_samples(),
                binning_contexts=self._contexts(),
                binning_attempts=self._attempts(ATTEMPT_A),
                sequence_objects=self._sequence_objects(CONTENT_A),
                check_counts=True,
            )
        with self.assertRaises(p4.Phase4IdentityError):
            p4.validate_phase4_tables(
                genome_registry=[registry],
                binning_attempt_output=[output],
                phase4_failures=[count_failure],
                canonical_samples=self._canonical_samples(),
                submission_samples=self._submission_samples(),
                binning_contexts=self._contexts(),
                binning_attempts=self._attempts(ATTEMPT_A),
                sequence_objects=self._sequence_objects(CONTENT_A),
                check_counts=True,
            )


if __name__ == "__main__":
    unittest.main()
