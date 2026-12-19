import json
import unittest

from archeaflow_identity import (
    H_bytes,
    InputFile,
    normalize_label,
    params_digest,
    resolve_sample_identity,
    sample_request_digest,
    submission_request_fingerprint,
)
from archeaflow_identity.resolution import BioSampleValidationPolicy

from .test_cli import run_cli


POLICY = BioSampleValidationPolicy(pattern=r"^SAMN[0-9]+$", name="local-syntax-only")


class TestPhase2CLI(unittest.TestCase):
    def assert_ok(self, completed) -> dict:
        self.assertEqual(completed.returncode, 0, completed.stderr.decode())
        self.assertEqual(completed.stderr, b"")
        return json.loads(completed.stdout.decode("utf-8"))

    def _run_json(self, command, payload):
        return self.assert_ok(run_cli(command, "--value", json.dumps(payload)))

    def test_normalize_label_matches_python_api(self):
        payload = self._run_json("normalize-label", "  Cafe\u0301  bio\n sample  ")
        self.assertEqual(payload["normalized_label"], normalize_label("  Cafe\u0301  bio\n sample  "))
        self.assertEqual(payload["af_label_version"], "AF-LABEL-1")

    def test_resolve_sample_matches_python_api(self):
        row = {"biosample_accession": "SAMN00000001"}
        config = {"row": row, "biosample_policy": {"pattern": r"^SAMN[0-9]+$"}}
        payload = self._run_json("resolve-sample", config)
        expected = resolve_sample_identity(row, POLICY)
        self.assertEqual(payload["resolved"]["sample_id"], expected.sample_id)

    def test_params_digest_matches_python_api(self):
        payload = self._run_json("params-digest", {"resolved_parameters": {"x": 1}})
        self.assertEqual(payload["digest"], params_digest({"x": 1}))

    def test_sample_request_digest_matches_python_api(self):
        digest = H_bytes(b"read1")
        config = {
            "adapter": "taxprofiler",
            "pipeline": "taxprofiler",
            "pipeline_version": "1.0",
            "sample_id": "sampleA",
            "inputs": [
                {
                    "sample_id": "sampleA",
                    "role": "R1",
                    "content_digest": digest,
                    "media_type": "text/plain",
                }
            ],
            "params": {"threads": 4},
        }
        payload = self._run_json("sample-request-digest", config)
        expected = sample_request_digest(
            "taxprofiler",
            "taxprofiler",
            "1.0",
            "sampleA",
            [
                InputFile(
                    sample_id="sampleA",
                    role="R1",
                    content_digest=digest,
                    media_type="text/plain",
                )
            ],
            {"threads": 4},
        )
        self.assertEqual(payload["digest"], expected)

    def test_new_submission_id_is_uuidv4(self):
        first = self.assert_ok(run_cli("new-submission-id"))
        second = self.assert_ok(run_cli("new-submission-id"))
        from archeaflow_identity import is_submission_id

        self.assertTrue(is_submission_id(first["submission_id"]))
        self.assertTrue(is_submission_id(second["submission_id"]))
        self.assertNotEqual(first["submission_id"], second["submission_id"])

    def test_submission_fingerprint_matches_python_api(self):
        requests = [
            {"sample_key": "sampleA", "request_digest": H_bytes(b"request")}
        ]
        payload = self._run_json(
            "submission-fingerprint", {"sample_requests": requests}
        )
        self.assertEqual(payload["digest"], submission_request_fingerprint(requests))


if __name__ == "__main__":
    unittest.main()
