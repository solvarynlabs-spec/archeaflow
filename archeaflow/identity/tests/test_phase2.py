import tempfile
import unittest
from pathlib import Path

from archeaflow_identity import (
    AF_LABEL_VERSION,
    H_bytes,
    AliasCollisionError,
    BioSampleValidationPolicy,
    H,
    IdentityError,
    InputFile,
    InputManifestError,
    MixedSubmissionError,
    RuntimePreflightError,
    SubmissionResumeError,
    build_canonical_sample_identity_rows,
    build_sample_aliases,
    build_sample_run_accessions,
    build_submission_envelope,
    build_submission_row,
    build_submission_sample_rows,
    canonical_json,
    parse_json_strict,
    check_identity_runtime,
    input_entry_sort_key,
    is_submission_id,
    new_submission_id,
    normalize_label,
    params_digest,
    resolve_sample_identity,
    resolve_submission_samples,
    runscope_sample_id,
    sample_input_manifest,
    sample_request_digest,
    submission_request_fingerprint,
    validate_resume_envelope,
    write_tsv_atomic,
)
from archeaflow_identity.preflight import (
    PREFLIGHT_SENTINEL,
    PREFLIGHT_SENTINEL_DIGEST,
)
from archeaflow_identity.tsv import (
    CANONICAL_SAMPLE_IDENTITY_SCHEMA,
    SAMPLE_ALIAS_SCHEMA,
    SUBMISSION_SAMPLE_SCHEMA,
    validate_tsv_rows,
)

POLICY = BioSampleValidationPolicy(pattern=r"^SAMN[0-9]+$", name="local-syntax-only")
BIO_SAMPLE = "SAMN00000001"
BIO_SAMPLE_ID = "f037fb793d8608d3c709862e6c2a7dd9853ca00437ed09f541b60236350e1396"


def fastq_input(sample_id, role, content, token=None):
    row = {
        "sample_id": sample_id,
        "role": role,
        "content": content,
        "media_type": "application/gzip" if content.startswith(b"\x1f\x8b") else "text/plain",
    }
    if token is not None:
        row["slot_token"] = token
    return row


class TestAFLabel1(unittest.TestCase):
    def test_version_constant(self):
        self.assertEqual(AF_LABEL_VERSION, "AF-LABEL-1")

    def test_golden_vectors(self):
        cases = [
            ("  Cafe\u0301  bio\n sample  ", "Café bio sample"),
            ("A\tB  C", "A B C"),
            ("MiXeD Case", "MiXeD Case"),
            ("  é  ", "é"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(normalize_label(raw), expected)

    def test_rejects_empty_and_control_characters(self):
        for raw in ("", "   ", "\t\n", "a\x00b"):
            with self.subTest(raw=raw):
                with self.assertRaises(IdentityError):
                    normalize_label(raw)


class TestSampleResolution(unittest.TestCase):
    def test_biosample_identity_is_provider_independent(self):
        first = resolve_sample_identity(
            {"biosample_accession": "samn00000001", "provider": "ncbi"}, POLICY
        )
        second = resolve_sample_identity(
            {"biosample_accession": "samn00000001", "provider": "ena"}, POLICY
        )
        self.assertEqual(first.sample_id, BIO_SAMPLE_ID)
        self.assertEqual(first.sample_id, second.sample_id)

    def test_biosample_without_policy_fails_closed(self):
        with self.assertRaises(IdentityError):
            resolve_sample_identity({"biosample_accession": BIO_SAMPLE}, None)
        self.assertEqual(
            resolve_sample_identity(
                {"project_id": "P1", "project_sample_key": "sampleA"}, None
            ).mode,
            "canonical",
        )

    def test_project_identity_is_stable(self):
        resolved = resolve_sample_identity(
            {"project_id": "P1", "project_sample_key": "sampleA"}, POLICY
        )
        self.assertEqual(
            resolved.sample_id,
            "c00fc65636013fe8a9e4e6103483f8090162bd35293910263925d772dbb0f297",
        )

    def test_runscope_token_stability_and_difference(self):
        same = resolve_sample_identity(
            {
                "sample_scope_token": "scopeA",
                "submitted_label": "sampleA",
            },
            POLICY,
        )
        same_again = resolve_sample_identity(
            {
                "sample_scope_token": "scopeA",
                "submitted_label": "sampleA",
            },
            POLICY,
        )
        different = resolve_sample_identity(
            {
                "sample_scope_token": "scopeB",
                "submitted_label": "sampleA",
            },
            POLICY,
        )
        self.assertEqual(same.sample_id, same_again.sample_id)
        self.assertNotEqual(same.sample_id, different.sample_id)
        self.assertEqual(
            same.sample_id,
            runscope_sample_id("scopeA", "sampleA"),
        )

    def test_runscope_missing_token_and_partial_fields_fail(self):
        for row in (
            {"submitted_label": "sampleA"},
            {"sample_scope_token": "scopeA"},
            {"project_id": "P1"},
            {"project_sample_key": "sampleA"},
        ):
            with self.subTest(row=row):
                with self.assertRaises(IdentityError):
                    resolve_sample_identity(row, POLICY)

    def test_conflicting_sources_fail(self):
        with self.assertRaises(IdentityError):
            resolve_sample_identity(
                {
                    "biosample_accession": BIO_SAMPLE,
                    "project_id": "P1",
                    "project_sample_key": "sampleA",
                },
                POLICY,
            )

    def test_legacy_only_is_preserved_without_canonical_rows(self):
        resolved = resolve_submission_samples(
            [{"legacy_sample_id": "legacySample", "run_accession": "SRR1"}], POLICY
        )
        self.assertEqual(resolved[0].mode, "legacy")
        self.assertIsNone(resolved[0].sample_id)
        self.assertEqual(resolved[0].legacy_sample_id, "legacySample")
        self.assertEqual(
            build_canonical_sample_identity_rows(resolved, "submission"), []
        )

    def test_mixed_submission_rejected(self):
        with self.assertRaises(MixedSubmissionError):
            resolve_submission_samples(
                [
                    {"biosample_accession": BIO_SAMPLE},
                    {"legacy_sample_id": "legacySample"},
                ],
                POLICY,
            )

    def test_one_biosample_multiple_aliases(self):
        resolved = resolve_submission_samples(
            [
                {
                    "biosample_accession": BIO_SAMPLE,
                    "submitted_label": "Label One",
                    "alias_scope": "submitted",
                },
                {
                    "biosample_accession": BIO_SAMPLE,
                    "submitted_label": "Label Two",
                    "alias_scope": "submitted",
                },
            ],
            POLICY,
        )
        sample_rows = build_canonical_sample_identity_rows(resolved, "submission")
        alias_rows = build_sample_aliases(resolved, "submission")
        self.assertEqual(len(sample_rows), 1)
        self.assertEqual(sample_rows[0]["sample_id"], BIO_SAMPLE_ID)
        self.assertEqual(len(alias_rows), 2)

    def test_alias_collision_fails(self):
        resolved = resolve_submission_samples(
            [
                {
                    "biosample_accession": BIO_SAMPLE,
                    "submitted_label": "same label",
                    "alias_scope": "submitted",
                },
                {
                    "project_id": "P1",
                    "project_sample_key": "sampleA",
                    "submitted_label": "same label",
                    "alias_scope": "submitted",
                },
            ],
            POLICY,
        )
        with self.assertRaises(AliasCollisionError):
            build_sample_aliases(resolved, "submission")

    def test_multiple_run_accessions_remain_one_sample(self):
        resolved = resolve_submission_samples(
            [
                {
                    "biosample_accession": BIO_SAMPLE,
                    "run_accessions": ["SRR1", "ERR2", "DRR3"],
                }
            ],
            POLICY,
        )
        rows = build_sample_run_accessions(resolved, "submission")
        self.assertEqual(len(rows), 3)
        self.assertEqual({row["sample_id"] for row in rows}, {BIO_SAMPLE_ID})


class TestInputManifests(unittest.TestCase):
    def test_params_digest_formula(self):
        self.assertEqual(
            params_digest({"x": 1}),
            __import__("archeaflow_identity").H(["params_execution_v1", {"x": 1}]),
        )

    def test_r1_r2_pairing_survives_reordering(self):
        inputs = [
            fastq_input("sampleA", "R2", b"read2"),
            fastq_input("sampleA", "R1", b"read1"),
        ]
        kwargs = dict(
            adapter="taxprofiler",
            pipeline="taxprofiler",
            pipeline_version="1.0",
            sample_id_value="sampleA",
            params={"threads": 4},
        )
        first = sample_request_digest(**kwargs, inputs=inputs)
        second = sample_request_digest(**kwargs, inputs=list(reversed(inputs)))
        self.assertEqual(first, second)
        manifest = sample_input_manifest(inputs)
        self.assertEqual(manifest[0], "input_manifest_v1")
        self.assertEqual({entry[3] for entry in manifest[1]}, {"default"})

    def test_multiple_lanes_use_distinct_tokens(self):
        inputs = [
            fastq_input("sampleA", "R1", b"l1r1", "lane1"),
            fastq_input("sampleA", "R2", b"l1r2", "lane1"),
            fastq_input("sampleA", "R1", b"l2r1", "lane2"),
            fastq_input("sampleA", "R2", b"l2r2", "lane2"),
        ]
        manifest = sample_input_manifest(list(reversed(inputs)))
        self.assertEqual({entry[3] for entry in manifest[1]}, {"lane1", "lane2"})
        self.assertEqual(len(manifest[1]), 4)

    def test_same_role_multiple_inputs_without_tokens_fail(self):
        with self.assertRaises(InputManifestError):
            sample_input_manifest(
                [
                    fastq_input("sampleA", "R1", b"a"),
                    fastq_input("sampleA", "R1", b"b"),
                ]
            )

    def test_exact_file_bytes_determine_digest(self):
        raw = b"\x00raw\r\n\xff"
        digest = H_bytes(raw)
        entry = sample_input_manifest([fastq_input("sampleA", "R1", raw)])[1][0]
        self.assertEqual(entry[4], digest)

    def test_canonical_sort_comparator_is_cjson_utf8_byte_order(self):
        entries = sample_input_manifest(
            [
                fastq_input("sampleA", "R2", b"read2", "lane2"),
                fastq_input("sampleA", "R1", b"read1", "lane1"),
            ]
        )[1]
        self.assertEqual(
            [input_entry_sort_key(entry) for entry in entries],
            sorted(canonical_json(entry) for entry in entries),
        )

    def test_input_reorder_does_not_change_manifest_or_request_digest(self):
        inputs = [
            fastq_input("sampleA", "R1", b"r1", "lane1"),
            fastq_input("sampleA", "R2", b"r2", "lane1"),
            fastq_input("sampleA", "R1", b"r3", "lane2"),
            fastq_input("sampleA", "R2", b"r4", "lane2"),
        ]
        kwargs = dict(
            adapter="taxprofiler",
            pipeline="taxprofiler",
            pipeline_version="1.0",
            sample_id_value="sampleA",
            params={"threads": 4},
        )
        self.assertEqual(
            sample_input_manifest(inputs), sample_input_manifest(list(reversed(inputs)))
        )
        self.assertEqual(
            sample_request_digest(**kwargs, inputs=inputs),
            sample_request_digest(**kwargs, inputs=list(reversed(inputs))),
        )

    def test_r1_r2_from_one_lane_share_slot_token(self):
        manifest = sample_input_manifest(
            [
                fastq_input("sampleA", "R2", b"r2", "lane7"),
                fastq_input("sampleA", "R1", b"r1", "lane7"),
            ]
        )
        self.assertEqual(
            sorted((entry[2], entry[3]) for entry in manifest[1]),
            [("R1", "lane7"), ("R2", "lane7")],
        )

    def test_different_lanes_remain_separate_slots(self):
        manifest = sample_input_manifest(
            [
                fastq_input("sampleA", "R1", b"r1", "laneA"),
                fastq_input("sampleA", "R1", b"r2", "laneB"),
            ]
        )
        self.assertEqual(
            sorted(entry[3] for entry in manifest[1]), ["laneA", "laneB"]
        )

    def test_duplicate_slot_assignment_fails(self):
        with self.assertRaises(InputManifestError):
            sample_input_manifest(
                [
                    fastq_input("sampleA", "R1", b"r1", "laneA"),
                    fastq_input("sampleA", "R1", b"r2", "laneA"),
                ]
            )

    def test_missing_slot_assignment_fails(self):
        with self.assertRaises(InputManifestError):
            sample_input_manifest(
                [
                    fastq_input("sampleA", "R1", b"r1", "laneA"),
                    fastq_input("sampleA", "R1", b"r2"),
                ]
            )

    def test_identical_file_bytes_with_distinct_slots_are_unambiguous(self):
        same_bytes = b"identical content\n"
        inputs = [
            fastq_input("sampleA", "R1", same_bytes, "copy1"),
            fastq_input("sampleA", "R1", same_bytes, "copy2"),
        ]
        manifest = sample_input_manifest(inputs)
        self.assertEqual(sorted(entry[3] for entry in manifest[1]), ["copy1", "copy2"])
        self.assertEqual(
            manifest, sample_input_manifest(list(reversed(inputs)))
        )
        with self.assertRaises(InputManifestError):
            sample_input_manifest(
                [
                    fastq_input("sampleA", "R1", same_bytes),
                    fastq_input("sampleA", "R1", same_bytes),
                ]
            )

    def test_paths_and_basenames_never_influence_request_digest(self):
        raw = b"@read\nACGT\n+\n!!!!\n"
        digest = H_bytes(raw)
        kwargs = dict(
            adapter="taxprofiler",
            pipeline="taxprofiler",
            pipeline_version="1.0",
            sample_id_value="sampleA",
            params={"threads": 4},
        )
        first = sample_request_digest(
            **kwargs,
            inputs=[
                InputFile(
                    sample_id="sampleA",
                    role="R1",
                    content_digest=digest,
                    media_type="text/plain",
                    slot_token="default",
                )
            ],
        )
        second = sample_request_digest(
            **kwargs,
            inputs=[
                {
                    "sample_id": "sampleA",
                    "role": "R1",
                    "content_digest": digest,
                    "media_type": "text/plain",
                    "slot_token": "default",
                    "path": "/session/42/totally_different.fastq.gz",
                    "basename": "session-metadata.fq",
                    "timestamp": "2026-11-23T00:00:00Z",
                }
            ],
        )
        self.assertEqual(first, second)

    def test_adding_another_sample_does_not_change_digest(self):
        kwargs = dict(
            adapter="taxprofiler",
            pipeline="taxprofiler",
            pipeline_version="1.0",
            params={"threads": 4},
        )
        inputs_a = [fastq_input("sampleA", "R1", b"a")]
        digest_before = sample_request_digest(
            sample_id_value="sampleA", inputs=inputs_a, **kwargs
        )
        inputs_b = [fastq_input("sampleB", "R2", b"b")]
        sample_request_digest(sample_id_value="sampleB", inputs=inputs_b, **kwargs)
        digest_after = sample_request_digest(
            sample_id_value="sampleA", inputs=inputs_a, **kwargs
        )
        self.assertEqual(digest_before, digest_after)


class TestSubmissionIdentity(unittest.TestCase):
    def test_independent_submissions_get_distinct_uuids(self):
        first = new_submission_id()
        second = new_submission_id()
        self.assertTrue(is_submission_id(first))
        self.assertTrue(is_submission_id(second))
        self.assertNotEqual(first, second)

    def test_resume_reuses_uuid_and_rejects_changed_request(self):
        requests = [
            {
                "sample_key": "sampleA",
                "request_digest": H_bytes(b"request-a"),
                "params_digest": H_bytes(b"params"),
                "sample_role": "sample",
            }
        ]
        submission_id = new_submission_id()
        envelope = build_submission_envelope(submission_id, requests)
        self.assertEqual(validate_resume_envelope(envelope, requests), submission_id)
        changed = [
            dict(requests[0], request_digest=H_bytes(b"request-b"))
        ]
        with self.assertRaises(SubmissionResumeError):
            validate_resume_envelope(envelope, changed)
        self.assertNotEqual(
            submission_request_fingerprint(requests),
            submission_request_fingerprint(changed),
        )

    def test_submission_rows_have_expected_keys(self):
        submission_id = new_submission_id()
        requests = [
            {
                "sample_key": "sampleA",
                "request_digest": H_bytes(b"request-a"),
                "params_digest": H_bytes(b"params"),
            }
        ]
        row = build_submission_row(
            submission_id, submission_request_fingerprint(requests)
        )
        self.assertEqual(
            set(row),
            {
                "submission_id",
                "creation_metadata",
                "submission_schema_version",
                "identity_implementation_version",
            },
        )
        self.assertEqual(len(build_submission_sample_rows(submission_id, requests)), 1)

    def test_submission_sample_primary_key_is_submission_and_sample(self):
        self.assertEqual(
            SUBMISSION_SAMPLE_SCHEMA.unique_keys, (("submission_id", "sample_id"),)
        )
        submission_id = new_submission_id()
        request = {
            "sample_key": "sampleA",
            "sample_role": "mag",
            "params_digest": H_bytes(b"params"),
            "request_digest": H_bytes(b"request"),
        }
        rows = build_submission_sample_rows(submission_id, [request, dict(request)])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["sample_id"], "sampleA")

    def test_changed_request_digest_for_same_sample_is_rejected_explicitly(self):
        submission_id = new_submission_id()
        requests = [
            {
                "sample_key": "sampleA",
                "params_digest": H_bytes(b"params"),
                "request_digest": H_bytes(b"request-a"),
            },
            {
                "sample_key": "sampleA",
                "params_digest": H_bytes(b"params"),
                "request_digest": H_bytes(b"request-b"),
            },
        ]
        with self.assertRaises(IdentityError) as caught:
            build_submission_sample_rows(submission_id, requests)
        self.assertIn("PRIMARY KEY (submission_id, sample_id)", str(caught.exception))
        self.assertIn("new submission", str(caught.exception))

    def test_changed_sample_role_for_same_sample_is_rejected_too(self):
        submission_id = new_submission_id()
        requests = [
            {
                "sample_key": "sampleA",
                "sample_role": "mag",
                "params_digest": H_bytes(b"params"),
                "request_digest": H_bytes(b"request"),
            },
            {
                "sample_key": "sampleA",
                "sample_role": "taxprofiler",
                "params_digest": H_bytes(b"params"),
                "request_digest": H_bytes(b"request"),
            },
        ]
        with self.assertRaises(IdentityError):
            build_submission_sample_rows(submission_id, requests)

    def test_batch_fingerprint_uses_only_sorted_sample_identity_and_digest(self):
        requests = [
            {
                "sample_key": "sampleB",
                "request_digest": H_bytes(b"b"),
                "params_digest": H_bytes(b"params"),
                "sample_role": "mag",
                "inputs": [{"role": "R1"}],
            },
            {
                "sample_key": "sampleA",
                "request_digest": H_bytes(b"a"),
                "params_digest": H_bytes(b"params"),
                "sample_role": "funcscan",
                "inputs": [{"role": "FASTA"}],
            },
        ]
        stripped = [
            {"sample_key": item["sample_key"], "request_digest": item["request_digest"]}
            for item in requests
        ]
        expected = H(
            [
                "submission_request_set_v1",
                [
                    ["sampleA", H_bytes(b"a")],
                    ["sampleB", H_bytes(b"b")],
                ],
            ]
        )
        self.assertEqual(submission_request_fingerprint(requests), expected)
        self.assertEqual(submission_request_fingerprint(requests), submission_request_fingerprint(stripped))
        self.assertEqual(
            submission_request_fingerprint(requests),
            submission_request_fingerprint(list(reversed(requests))),
        )

    def test_submission_envelope_names_global_fingerprint_explicitly(self):
        requests = [
            {
                "sample_key": "sampleA",
                "request_digest": H_bytes(b"request"),
                "params_digest": H_bytes(b"params"),
            }
        ]
        envelope = build_submission_envelope(new_submission_id(), requests)
        self.assertEqual(
            envelope["submission_request_fingerprint"],
            submission_request_fingerprint(requests),
        )
        self.assertNotIn("request_fingerprint", envelope)


class TestCanonicalArtifacts(unittest.TestCase):
    def test_atomic_writer_and_key_validation(self):
        resolved = resolve_submission_samples(
            [{"biosample_accession": BIO_SAMPLE, "submitted_label": "Label One"}],
            POLICY,
        )
        rows = build_canonical_sample_identity_rows(resolved, "submission")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / CANONICAL_SAMPLE_IDENTITY_SCHEMA.filename
            written = write_tsv_atomic(path, CANONICAL_SAMPLE_IDENTITY_SCHEMA, rows)
            content = written.read_text(encoding="utf-8")
            self.assertTrue(
                content.startswith("\t".join(CANONICAL_SAMPLE_IDENTITY_SCHEMA.header))
            )
            with self.assertRaises(IdentityError):
                validate_tsv_rows(SAMPLE_ALIAS_SCHEMA, [{"bad": "row"}])

    def test_creation_metadata_is_canonical_json(self):
        resolved = resolve_submission_samples(
            [{"biosample_accession": BIO_SAMPLE}], POLICY
        )
        row = build_canonical_sample_identity_rows(resolved, "submission")[0]
        metadata = parse_json_strict(row["creation_metadata"])
        self.assertEqual(metadata["submission_id"], "submission")


class TestPreflight(unittest.TestCase):
    def test_sentinel_digest_constant_matches_formula(self):
        from archeaflow_identity import H

        self.assertEqual(H(PREFLIGHT_SENTINEL), PREFLIGHT_SENTINEL_DIGEST)

    def test_wrong_expected_version_fails_clearly(self):
        with self.assertRaises(RuntimePreflightError) as context:
            check_identity_runtime(check_cli=False, expected_version="0.0.0")
        self.assertIn("preflight failed", str(context.exception))


if __name__ == "__main__":
    unittest.main()
