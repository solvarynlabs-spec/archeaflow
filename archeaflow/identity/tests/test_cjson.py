import sys
import unittest
from decimal import Decimal
from pathlib import Path

from archeaflow_identity import H, canonical_json, parse_json_strict
from archeaflow_identity.errors import IdentityError, UnsupportedValueError


GOLDEN_VECTORS = [
    (
        "numeric",
        {"a": 1, "b": 0.0, "c": 1e20, "d": 1e-7, "e": 1.0},
        b'{"a":1,"b":0.0,"c":1e+20,"d":1e-7,"e":1.0}',
        "8f8b831238cf089c451c68839503c48bc6bdae0f22dcc36704571b8958d75c5c",
    ),
    (
        "string",
        {"s": 'line\n"quote"\\slash\x01é', "t": "/"},
        r'{"s":"line\n\"quote\"\\slash\u0001é","t":"/"}'.encode("utf-8"),
        "17c4011670bb3c9ad833490e8700bd46fd1970d4223e42eef02b830ea585902f",
    ),
    (
        "object",
        {"a": {"b": 3, "y": 2}, "m": None, "ok": True, "z": 1},
        b'{"a":{"b":3,"y":2},"m":null,"ok":true,"z":1}',
        "adbda1149f59d81e15a169fa2c2993e1b33d166a93f192e2f08703278c0dcaaf",
    ),
    (
        "array",
        ["tag", 1, 2.0, True, None, "x"],
        b'["tag",1,2.0,true,null,"x"]',
        "2d24884ad12fa9a11b11afc9dfe1bd97821b72786f4a76c0515e4d8b62000b78",
    ),
]


class CustomObject:
    pass


class IntSubclass(int):
    pass


class TestCJSONGoldenVectors(unittest.TestCase):
    def test_golden_vectors(self):
        for name, value, expected_bytes, expected_digest in GOLDEN_VECTORS:
            with self.subTest(vector=name):
                self.assertEqual(canonical_json(value), expected_bytes)
                self.assertEqual(H(value), expected_digest)


class TestCJSONSerialization(unittest.TestCase):
    def test_object_keys_sorted_by_utf8_bytes(self):
        self.assertEqual(canonical_json({"b": 1, "a": 2}), b'{"a":2,"b":1}')

    def test_array_order_is_significant(self):
        self.assertNotEqual(canonical_json([1, 2]), canonical_json([2, 1]))

    def test_unicode_is_emitted_as_raw_utf8(self):
        self.assertEqual(canonical_json("é"), '"é"'.encode("utf-8"))
        self.assertEqual(canonical_json({"é": "é"}), '{"é":"é"}'.encode("utf-8"))

    def test_control_characters_use_minimal_escapes(self):
        value = "\x00\x08\x09\x0a\x0b\x0c\x0d\x1f"
        expected = b'"\\u0000\\b\\t\\n\\u000b\\f\\r\\u001f"'
        self.assertEqual(canonical_json(value), expected)

    def test_solidus_is_not_escaped(self):
        self.assertEqual(canonical_json("/"), b'"/"')

    def test_canonical_integers_and_booleans(self):
        self.assertEqual(canonical_json(0), b"0")
        self.assertEqual(canonical_json(-12), b"-12")
        self.assertEqual(canonical_json(True), b"true")
        self.assertEqual(canonical_json(False), b"false")
        self.assertNotEqual(H(True), H(1))

    def test_float_boundaries_and_exponent_form(self):
        cases = {
            -0.0: b"0.0",
            1.0: b"1.0",
            1e20: b"1e+20",
            1e-7: b"1e-7",
            sys.float_info.max: b"1.7976931348623157e+308",
            sys.float_info.min: b"2.2250738585072014e-308",
            5e-324: b"5e-324",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(canonical_json(value), expected)

    def test_non_finite_floats_rejected(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                with self.assertRaises(IdentityError):
                    canonical_json(value)

    def test_unsupported_types_rejected(self):
        values = [
            (1, 2),
            {1, 2},
            b"bytes",
            Decimal("1.0"),
            Path("x"),
            CustomObject(),
            IntSubclass(1),
        ]
        for value in values:
            with self.subTest(value=type(value).__name__):
                with self.assertRaises((TypeError, UnsupportedValueError)):
                    canonical_json(value)

    def test_lone_surrogate_rejected(self):
        with self.assertRaises(IdentityError):
            canonical_json("\ud800")

    def test_non_string_object_key_rejected(self):
        with self.assertRaises(UnsupportedValueError):
            canonical_json({1: "one"})


class TestCJSONStrictParsing(unittest.TestCase):
    def test_duplicate_object_keys_rejected(self):
        with self.assertRaises(IdentityError):
            parse_json_strict(b'{"a":1,"a":2}')

    def test_bom_rejected(self):
        with self.assertRaises(IdentityError):
            parse_json_strict(b"\xef\xbb\xbf{}")

    def test_invalid_utf8_rejected(self):
        with self.assertRaises(IdentityError):
            parse_json_strict(b"\xff")

    def test_non_finite_constants_rejected(self):
        for raw in (b"NaN", b"Infinity", b"-Infinity"):
            with self.subTest(raw=raw):
                with self.assertRaises(IdentityError):
                    parse_json_strict(raw)

    def test_parsed_lone_surrogate_rejected_at_serialization(self):
        value = parse_json_strict('"\\ud800"')
        with self.assertRaises(IdentityError):
            canonical_json(value)


if __name__ == "__main__":
    unittest.main()
