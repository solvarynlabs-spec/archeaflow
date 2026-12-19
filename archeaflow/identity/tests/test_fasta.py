import gzip
import io
import unittest

from archeaflow_identity import H_bytes, fasta_digest, normalize_fasta
from archeaflow_identity.errors import FASTAError


PLAIN = b">b desc\nACGT\n>a\nTT\nAA\n"
EXPECTED = b">a\nTTAA\n>b\nACGT\n"


def gzip_bytes(data: bytes, *, mtime: int = 0, filename: str | None = None) -> bytes:
    if filename is None:
        return gzip.compress(data, mtime=mtime)
    buffer = io.BytesIO()
    with gzip.GzipFile(
        filename=filename, mode="wb", fileobj=buffer, mtime=mtime
    ) as stream:
        stream.write(data)
    return buffer.getvalue()


class TestFASTANormalization(unittest.TestCase):
    def test_plain_fasta(self):
        self.assertEqual(normalize_fasta(PLAIN), EXPECTED)

    def test_gzip_fasta(self):
        self.assertEqual(normalize_fasta(gzip_bytes(PLAIN)), EXPECTED)

    def test_concatenated_gzip_members(self):
        data = (
            gzip_bytes(b">b\nACGT\n", mtime=0)
            + gzip_bytes(b">a\nTTAA\n", mtime=123)
        )
        self.assertEqual(normalize_fasta(data), EXPECTED)

    def test_different_gzip_metadata(self):
        self.assertEqual(
            normalize_fasta(gzip_bytes(PLAIN, mtime=987654321, filename="x.fa")),
            EXPECTED,
        )

    def test_crlf_cr_and_lf(self):
        data = b">b\r\nAC\r\nGT\r>a\rTTAA\r"
        self.assertEqual(normalize_fasta(data), EXPECTED)

    def test_line_wrapping_and_blank_lines(self):
        data = b">b desc\nAC\n\nGT\n>a\nTT\n\nAA\n"
        self.assertEqual(normalize_fasta(data), EXPECTED)

    def test_record_order_invariance(self):
        data = b">a desc\nTTAA\n>b\nACGT\n"
        self.assertEqual(normalize_fasta(data), EXPECTED)

    def test_duplicate_record_ids_rejected(self):
        with self.assertRaises(FASTAError):
            normalize_fasta(b">a\nAC\n>a\nGT\n")

    def test_missing_record_ids_rejected(self):
        for header in (b">\n", b">   \n"):
            with self.subTest(header=header):
                with self.assertRaises(FASTAError):
                    normalize_fasta(header + b"AC\n")

    def test_empty_input_and_empty_sequence_rejected(self):
        for data in (b"", gzip_bytes(b""), b">a\n\n", b">a\n   \n\t\n"):
            with self.subTest(data=data):
                with self.assertRaises(FASTAError):
                    normalize_fasta(data)

    def test_invalid_utf8_rejected(self):
        with self.assertRaises(FASTAError):
            normalize_fasta(b">a\nAC\xffGT\n")

    def test_invalid_gzip_rejected(self):
        with self.assertRaises(FASTAError):
            normalize_fasta(b"\x1f\x8bnotgzip")

    def test_sequence_whitespace_removed(self):
        self.assertEqual(normalize_fasta(b">a\nA C\tG T\n"), b">a\nACGT\n")

    def test_case_preserved(self):
        self.assertEqual(normalize_fasta(b">a\nacgtN\n"), b">a\nacgtN\n")

    def test_terminal_stops_preserved(self):
        self.assertEqual(normalize_fasta(b">a\nACGT*.\n"), b">a\nACGT*.\n")

    def test_ambiguity_and_gap_symbols_preserved(self):
        self.assertEqual(normalize_fasta(b">a\nACNX-\n"), b">a\nACNX-\n")

    def test_invalid_sequence_control_character_rejected(self):
        with self.assertRaises(FASTAError):
            normalize_fasta(b">a\nAC\x01GT\n")

    def test_sequence_before_first_header_rejected(self):
        with self.assertRaises(FASTAError):
            normalize_fasta(b"ACGT\n>a\nTT\n")

    def test_idempotence(self):
        normalized = normalize_fasta(PLAIN)
        self.assertEqual(normalize_fasta(normalized), normalized)

    def test_fasta_digest_uses_normalized_bytes(self):
        self.assertEqual(fasta_digest(PLAIN), H_bytes(EXPECTED))

    def test_bytes_type_required(self):
        with self.assertRaises(TypeError):
            normalize_fasta(">a\nAC\n")


if __name__ == "__main__":
    unittest.main()
