"""
Tests for bin/builders/sequence_identity.py — the B2 sequence + SHA256
contract.

This is the Core's half of an integrity check the downstream structural
layer performs independently, so the properties tested here are contract
guarantees, not implementation details: the same canonical sequence must
always give the same hash, different sequences must give different
hashes, and an invalid translation must be REJECTED rather than quietly
repaired into something hashable.
"""

import hashlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "bin" / "builders"))
from sequence_identity import (  # noqa: E402
    InvalidSequenceError,
    canonicalize_sequence,
    iter_fasta,
    sequence_sha256,
)


# --- determinism -----------------------------------------------------------

def test_same_sequence_gives_same_hash():
    seq = "MSTNKLVNAQIKALVDQGQVDLLAAQ"
    assert sequence_sha256(seq) == sequence_sha256(seq)


def test_different_sequence_gives_different_hash():
    assert sequence_sha256("MSTNKLVNAQ") != sequence_sha256("MSTNKLVNAQI")


def test_hash_is_of_the_sequence_not_the_identifier():
    # Guards the "never hash a filename/header/path" rule: a protein's hash
    # must not depend on what it is called.
    seq = "MSTNKLVNAQ"
    assert sequence_sha256(seq, protein_id="1_1") == sequence_sha256(seq, protein_id="totally_different")
    assert sequence_sha256(seq) != hashlib.sha256(b"1_1").hexdigest()


def test_hash_equals_sha256_of_canonical_form():
    # The downstream layer recomputes exactly this way, so state it as a test.
    seq = "mstn klvnaq\n"
    canonical = canonicalize_sequence(seq)
    assert canonical == "MSTNKLVNAQ"
    assert sequence_sha256(seq) == hashlib.sha256(canonical.encode("ascii")).hexdigest()


# --- canonicalisation rules ------------------------------------------------

@pytest.mark.parametrize(
    "raw",
    [
        "MSTNKLVNAQ",       # already canonical
        "mstnklvnaq",       # lowercase
        "MSTNK\nLVNAQ",     # FASTA line wrapping
        "  MSTNKLVNAQ  ",   # surrounding whitespace
        "MST NKL VNAQ",     # internal spaces
        "MSTNKLVNAQ*",      # Prodigal's terminal stop
    ],
)
def test_formatting_variants_all_canonicalise_identically(raw):
    # Whitespace, case and the terminal stop are formatting, not sequence —
    # they must not change the protein's identity.
    assert canonicalize_sequence(raw) == "MSTNKLVNAQ"
    assert sequence_sha256(raw) == sequence_sha256("MSTNKLVNAQ")


def test_selenocysteine_and_pyrrolysine_are_accepted():
    # Both genuinely occur in archaea; pyrrolysine especially in methanogens.
    # Rejecting them would reject real biology.
    assert canonicalize_sequence("MSTUOK") == "MSTUOK"


def test_unknown_residue_x_is_accepted():
    # Gene callers legitimately emit X for an ambiguous codon.
    assert canonicalize_sequence("MSTXNK") == "MSTXNK"


# --- rejection, not repair -------------------------------------------------

def test_internal_stop_codon_is_rejected_not_stripped():
    # Stripping it would fabricate a protein the genome does not encode.
    with pytest.raises(InvalidSequenceError, match="internal stop"):
        canonicalize_sequence("MSTNK*LVNAQ", protein_id="1_1")


def test_internal_stop_error_names_the_protein_and_position():
    try:
        canonicalize_sequence("MST*NK", protein_id="genomeA_1_7")
    except InvalidSequenceError as e:
        assert "genomeA_1_7" in str(e)
        assert "4" in str(e)          # 1-based residue position
    else:
        raise AssertionError("expected InvalidSequenceError")


@pytest.mark.parametrize("residue", ["B", "Z", "J", "1", "-", "@"])
def test_illegal_residue_is_rejected_not_substituted(residue):
    # Ambiguity codes (B/Z/J) each stand for two possible residues, which
    # would make the hash ambiguous. Nothing is mapped to X.
    with pytest.raises(InvalidSequenceError):
        canonicalize_sequence(f"MSTNK{residue}LVNAQ")


def test_double_terminal_stop_is_rejected():
    # Only ONE trailing stop is structural. A second one means the first is
    # internal, i.e. a broken translation.
    with pytest.raises(InvalidSequenceError, match="internal stop"):
        canonicalize_sequence("MSTNKLVNAQ**")


def test_empty_sequence_is_rejected():
    with pytest.raises(InvalidSequenceError):
        canonicalize_sequence("")
    with pytest.raises(InvalidSequenceError):
        canonicalize_sequence("   \n  ")


def test_stop_only_sequence_is_rejected():
    with pytest.raises(InvalidSequenceError):
        canonicalize_sequence("*")


# --- FASTA reading ---------------------------------------------------------

def test_iter_fasta_takes_id_up_to_first_whitespace(tmp_path):
    # Prodigal writes `>1_1 # 337 # 2799 # 1 # ID=1_1;...`; the record id must
    # be `1_1`, which is what makes protein_id == gene_id true by
    # construction rather than by assumption.
    faa = tmp_path / "x.faa"
    faa.write_text(">1_1 # 337 # 2799 # 1 # ID=1_1;partial=00\nMSTNK\nLVNAQ*\n"
                   ">1_2 # 3000 # 3200 # -1 # ID=1_2\nMKKLL*\n")
    records = list(iter_fasta(str(faa)))
    assert [r[0] for r in records] == ["1_1", "1_2"]
    assert canonicalize_sequence(records[0][1]) == "MSTNKLVNAQ"


def test_iter_fasta_handles_empty_file(tmp_path):
    faa = tmp_path / "empty.faa"
    faa.write_text("")
    assert list(iter_fasta(str(faa))) == []
