#!/usr/bin/env python3
"""
sequence_identity.py — canonical protein sequence representation and hashing.

This is the Core's half of the identity contract the downstream
structural layer verifies against: AMI recomputes SHA-256 independently
from the actual FASTA it receives and compares it to the hash recorded
here. A mismatch is an integrity failure, not a warning — so this
canonicalisation must be exact, stable, and never quietly "repair" a
sequence.

CANONICALISATION RULES (frozen — changing any of these invalidates every
previously published hash and must be treated as a contract break):

  1. All whitespace removed (FASTA line wrapping is formatting, not
     sequence).
  2. Residues uppercased.
  3. A single terminal stop codon (`*`) is removed. Prodigal writes one
     on every complete CDS translation; it marks the end of the
     sequence rather than being part of it. This matches the downstream
     canonicalisation, which strips the trailing `*` before hashing.
  4. An INTERNAL stop codon is REJECTED, not stripped. It means the
     translation is wrong (frameshift, mis-called frame, wrong genetic
     code) — silently removing it would manufacture a plausible protein
     that the organism does not encode.
  5. Any residue outside the accepted alphabet is REJECTED, not
     replaced. No mapping of unknowns to `X`, no dropping.

The hash is SHA-256 of the canonical sequence, ASCII-encoded. It is a
hash OF THE SEQUENCE — never of a filename, a FASTA header, or a path.

Accepted alphabet: the 20 standard amino acids, plus `U` (selenocysteine)
and `O` (pyrrolysine) — both genuinely occur in archaea, and pyrrolysine
in particular is characteristic of methanogenic archaea, so excluding
them would reject real biology. `X` (unknown residue) is accepted
because gene callers legitimately emit it for an ambiguous codon; `B`,
`Z` and `J` (ambiguity codes standing for two possible residues) are
NOT, because they make the sequence — and therefore its hash —
ambiguous.
"""

import hashlib
import re
from typing import Iterator, List, Tuple

__version__ = "1.0.0"

#: Frozen canonicalisation contract version. Bump ONLY on a rule change,
#: which invalidates every previously published sequence_sha256.
CANONICALISATION_VERSION = "1.0"

VALID_RESIDUES = frozenset("ACDEFGHIKLMNPQRSTVWYUOX")

_WHITESPACE = re.compile(r"\s+")


class InvalidSequenceError(ValueError):
    """A sequence cannot be canonicalised without altering its biology."""


def canonicalize_sequence(sequence: str, protein_id: str = "<unknown>") -> str:
    """
    Return the canonical form of *protein_id*'s amino-acid sequence.

    Raises InvalidSequenceError — never returns a repaired sequence —
    when the input contains an internal stop or an unacceptable residue.
    """
    if sequence is None:
        raise InvalidSequenceError(f"{protein_id}: sequence is None")

    cleaned = _WHITESPACE.sub("", str(sequence)).upper()

    if not cleaned:
        raise InvalidSequenceError(f"{protein_id}: sequence is empty")

    # Rule 3/4: exactly one trailing stop is structural; anything else is
    # a translation error the Core must surface rather than absorb.
    if cleaned.endswith("*"):
        cleaned = cleaned[:-1]
    if "*" in cleaned:
        position = cleaned.index("*") + 1
        raise InvalidSequenceError(
            f"{protein_id}: internal stop codon '*' at residue {position} of "
            f"{len(cleaned)}. The translation is wrong (frameshift, wrong "
            f"frame, or wrong genetic code) — refusing to strip it, because "
            f"that would fabricate a protein the genome does not encode."
        )

    if not cleaned:
        raise InvalidSequenceError(
            f"{protein_id}: sequence is only a stop codon, no residues"
        )

    # Rule 5: reject, never substitute.
    illegal = sorted(set(cleaned) - VALID_RESIDUES)
    if illegal:
        first = next(
            (i + 1 for i, c in enumerate(cleaned) if c in set(illegal)), None
        )
        raise InvalidSequenceError(
            f"{protein_id}: illegal residue(s) {illegal} (first at position "
            f"{first}). Accepted: the 20 standard amino acids plus U, O, X. "
            f"Ambiguity codes (B/Z/J) are rejected because they make the "
            f"sequence — and its hash — ambiguous. Not substituting."
        )

    return cleaned


def sequence_sha256(sequence: str, protein_id: str = "<unknown>") -> str:
    """SHA-256 of the canonical sequence. Hashes the SEQUENCE only."""
    canonical = canonicalize_sequence(sequence, protein_id=protein_id)
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


def iter_fasta(path: str) -> Iterator[Tuple[str, str]]:
    """
    Yield (record_id, raw_sequence) from a FASTA file.

    `record_id` is the header up to the first whitespace — for a Prodigal
    `.faa` that is the same `ID=` value its GFF carries, which is what
    makes protein_id == gene_id true by construction rather than by
    assumption (see bin/parsers/prodigal.py's identity note).
    """
    record_id = None
    chunks: List[str] = []
    with open(path) as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line:
                continue
            if line.startswith(">"):
                if record_id is not None:
                    yield record_id, "".join(chunks)
                record_id = line[1:].split(None, 1)[0]
                chunks = []
            else:
                chunks.append(line.strip())
    if record_id is not None:
        yield record_id, "".join(chunks)
