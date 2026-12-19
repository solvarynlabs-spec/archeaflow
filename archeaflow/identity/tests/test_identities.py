import re
import unittest

from archeaflow_identity import (
    H,
    input_genome_id,
    mag_genome_id,
    sample_id,
    sha256_hex,
)


SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")

CONTENT_DIGEST = "40b986a42dd2ad0d839615b28a00a8c0923984a9d659c66aa1610a9bfa51c7ed"
BIN_CONTENT_DIGEST = "0886ad4948f75663b1a6b7ed5b8a1eaff67b7af92e12b1c15c097ddfd16c7e77"
BINNING_CONTEXT_ID = "4758a244469a4c7d9ec8eeedcb6d899ee1968f0f39aef120606817ac9b2756f8"


class TestIdentityGoldenVectors(unittest.TestCase):
    def test_sample_id_vectors(self):
        cases = [
            (
                ("biosample", "biosample", "SAMN00000001"),
                "f037fb793d8608d3c709862e6c2a7dd9853ca00437ed09f541b60236350e1396",
            ),
            (
                ("project", "project:P1", "sampleA"),
                "c00fc65636013fe8a9e4e6103483f8090162bd35293910263925d772dbb0f297",
            ),
            (
                ("runscope", "runscope:scopeA", "sampleA"),
                "062e7cd61e8db012d69012dbec63edf9cadde0cd70dbe6fd6bb6e30d23887a0f",
            ),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                self.assertEqual(sample_id(*args), expected)

    def test_input_genome_id_vector(self):
        sample = sample_id("biosample", "biosample", "SAMN00000001")
        self.assertEqual(
            input_genome_id(sample, CONTENT_DIGEST),
            "0e8705065426f7368db40828062a49f70c66d5ef6b8ea470e0fd96ca9ad97bcd",
        )

    def test_mag_genome_id_vector(self):
        self.assertEqual(
            mag_genome_id(BINNING_CONTEXT_ID, BIN_CONTENT_DIGEST),
            "61680653a68273b078213e642c34e542608ec2785b86fb5041091f205579d63e",
        )

    def test_formulas_match_explicit_H_calls(self):
        sample = sample_id("biosample", "biosample", "SAMN00000001")
        self.assertEqual(
            sample,
            H(["sample_v1", "biosample", "biosample", "SAMN00000001"]),
        )
        self.assertEqual(
            input_genome_id(sample, CONTENT_DIGEST),
            H(["input_genome_v1", "AF-FASTA-1", sample, CONTENT_DIGEST]),
        )
        self.assertEqual(
            mag_genome_id(BINNING_CONTEXT_ID, BIN_CONTENT_DIGEST),
            H(
                [
                    "mag_genome_v1",
                    "AF-FASTA-1",
                    BINNING_CONTEXT_ID,
                    BIN_CONTENT_DIGEST,
                ]
            ),
        )

    def test_sha256_helper(self):
        self.assertEqual(
            sha256_hex(b"input-genome-content"),
            CONTENT_DIGEST,
        )


class TestIdentityValidation(unittest.TestCase):
    def test_all_outputs_are_lowercase_64_hex(self):
        sample = sample_id("biosample", "biosample", "SAMN00000001")
        for value in (
            sample,
            input_genome_id(sample, CONTENT_DIGEST),
            mag_genome_id(BINNING_CONTEXT_ID, BIN_CONTENT_DIGEST),
        ):
            with self.subTest(value=value):
                self.assertRegex(value, SHA256_HEX)

    def test_missing_and_invalid_sample_inputs_rejected(self):
        for args in (
            ("", "biosample", "key"),
            ("biosample", "", "key"),
            ("biosample", "biosample", ""),
            (None, "biosample", "key"),
            ("legacy", "legacy", "key"),
        ):
            with self.subTest(args=args):
                with self.assertRaises((TypeError, ValueError)):
                    sample_id(*args)

    def test_malformed_digests_rejected(self):
        bad_digests = [
            "",
            None,
            "abc",
            CONTENT_DIGEST.upper(),
            CONTENT_DIGEST[:-1] + "g",
            CONTENT_DIGEST + "0",
        ]
        for bad in bad_digests:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    input_genome_id(CONTENT_DIGEST, bad)
                with self.assertRaises(ValueError):
                    mag_genome_id(bad, BIN_CONTENT_DIGEST)

    def test_determinism(self):
        sample = sample_id("runscope", "runscope:scopeA", "sampleA")
        self.assertEqual(
            sample, sample_id("runscope", "runscope:scopeA", "sampleA")
        )
        self.assertEqual(
            input_genome_id(sample, CONTENT_DIGEST),
            input_genome_id(sample, CONTENT_DIGEST),
        )
        self.assertEqual(
            mag_genome_id(BINNING_CONTEXT_ID, BIN_CONTENT_DIGEST),
            mag_genome_id(BINNING_CONTEXT_ID, BIN_CONTENT_DIGEST),
        )


if __name__ == "__main__":
    unittest.main()
