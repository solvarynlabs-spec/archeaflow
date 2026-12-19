import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from archeaflow_identity import (
    VERSION,
    H,
    H_bytes,
    canonical_json,
    fasta_digest,
    input_genome_id,
    mag_genome_id,
    normalize_fasta,
    sample_id,
)


SRC = Path(__file__).resolve().parents[1] / "src"
ENV = dict(os.environ)
ENV["PYTHONPATH"] = str(SRC) + os.pathsep + ENV.get("PYTHONPATH", "")

FASTA_INPUT = b">b desc\nACGT\n>a\nTT\nAA\n"


def run_cli(*args: str, stdin: bytes | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "archeaflow_identity", *args],
        input=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=ENV,
    )


class CLITestCase(unittest.TestCase):
    def assert_ok(self, completed: subprocess.CompletedProcess) -> dict:
        self.assertEqual(completed.returncode, 0, completed.stderr.decode())
        self.assertEqual(completed.stderr, b"")
        payload = json.loads(completed.stdout.decode("utf-8"))
        self.assertEqual(payload["implementation_version"], VERSION)
        return payload


class TestCLI(CLITestCase):
    def test_version(self):
        payload = self.assert_ok(run_cli("version"))
        self.assertEqual(payload["implementation"], "archeaflow_identity")
        self.assertEqual(payload["implementation_version"], "1.1.0")
        self.assertEqual(payload["reference_python_version"], "3.12.4")
        self.assertEqual(payload["af_cjson_version"], "AF-CJSON-1")
        self.assertEqual(payload["af_fasta_version"], "AF-FASTA-1")
        self.assertEqual(payload["af_label_version"], "AF-LABEL-1")

    def test_canonical_json_matches_python_api_for_golden_vectors(self):
        vectors = [
            {"a": 1, "b": 0.0, "c": 1e20, "d": 1e-7, "e": 1.0},
            {"s": 'line\n"quote"\\slash\x01é', "t": "/"},
            {"a": {"b": 3, "y": 2}, "m": None, "ok": True, "z": 1},
            ["tag", 1, 2.0, True, None, "x"],
        ]
        for value in vectors:
            with self.subTest(value=value):
                payload = self.assert_ok(
                    run_cli(
                        "canonical-json",
                        "--value",
                        json.dumps(value, separators=(",", ":")),
                    )
                )
                self.assertEqual(
                    payload["canonical_json"], canonical_json(value).decode("utf-8")
                )
                self.assertEqual(payload["digest"], H(value))

    def test_hash_json_matches_python_api(self):
        value = ["tag", 1, 2.0, True, None, "x"]
        payload = self.assert_ok(
            run_cli(
                "hash-json",
                "--value",
                json.dumps(value, separators=(",", ":")),
            )
        )
        self.assertEqual(payload["digest"], H(value))

    def test_sha256_bytes_from_stdin(self):
        payload = self.assert_ok(run_cli("sha256-bytes", "--file", "-", stdin=b"abc"))
        self.assertEqual(
            payload["digest"], hashlib.sha256(b"abc").hexdigest()
        )
        self.assertEqual(payload["byte_size"], 3)

    def test_sha256_bytes_from_file_preserves_exact_bytes(self):
        raw = b"\n\x00abc\r\n\xfftrailing"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "raw.bin"
            path.write_bytes(raw)
            payload = self.assert_ok(run_cli("sha256-bytes", "--file", str(path)))
        self.assertEqual(payload["digest"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(payload["byte_size"], len(raw))

    def test_sha256_bytes_invalid_file_is_diagnostic_only(self):
        completed = run_cli(
            "sha256-bytes", "--file", "/definitely/not/a/real/identity-input.bin"
        )
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(completed.stdout, b"")
        self.assertIn(b"archeaflow-identity:", completed.stderr)

    def test_fasta_normalize_and_digest_from_stdin(self):
        normalized = normalize_fasta(FASTA_INPUT)
        normalized_payload = self.assert_ok(
            run_cli("fasta-normalize", "--file", "-", stdin=FASTA_INPUT)
        )
        self.assertEqual(normalized_payload["normalized_fasta"], normalized.decode())
        self.assertEqual(normalized_payload["digest"], H_bytes(normalized))
        self.assertEqual(normalized_payload["byte_size"], len(normalized))

        digest_payload = self.assert_ok(
            run_cli("fasta-digest", "--file", "-", stdin=FASTA_INPUT)
        )
        self.assertEqual(digest_payload["digest"], fasta_digest(FASTA_INPUT))

    def test_identity_commands_match_python_api(self):
        sample_payload = self.assert_ok(
            run_cli(
                "sample-id",
                "--namespace",
                "biosample",
                "--scope",
                "biosample",
                "--key",
                "SAMN00000001",
            )
        )
        expected_sample = sample_id("biosample", "biosample", "SAMN00000001")
        self.assertEqual(sample_payload["sample_id"], expected_sample)

        content_digest = hashlib.sha256(b"input-genome-content").hexdigest()
        input_payload = self.assert_ok(
            run_cli(
                "input-genome-id",
                "--sample-id",
                expected_sample,
                "--content-digest",
                content_digest,
            )
        )
        self.assertEqual(
            input_payload["genome_id"],
            input_genome_id(expected_sample, content_digest),
        )

        context_id = hashlib.sha256(b"binning-context-content").hexdigest()
        bin_digest = hashlib.sha256(b"mag-bin-content").hexdigest()
        mag_payload = self.assert_ok(
            run_cli(
                "mag-genome-id",
                "--context-id",
                context_id,
                "--content-digest",
                bin_digest,
            )
        )
        self.assertEqual(
            mag_payload["genome_id"], mag_genome_id(context_id, bin_digest)
        )

    def test_invalid_json_is_diagnostic_only(self):
        completed = run_cli("canonical-json", "--value", '{"a":1,"a":2}')
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(completed.stdout, b"")
        self.assertIn(b"duplicate object key", completed.stderr)

    def test_invalid_fasta_is_diagnostic_only(self):
        completed = run_cli("fasta-digest", "--file", "-", stdin=b">a\n\n")
        self.assertEqual(completed.returncode, 2)
        self.assertEqual(completed.stdout, b"")
        self.assertIn(b"empty sequence", completed.stderr)


if __name__ == "__main__":
    unittest.main()
