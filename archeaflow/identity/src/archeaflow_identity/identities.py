"""Approved Identity v1 formula helpers (no attempt/allocation logic)."""

from __future__ import annotations

from .digests import H, require_sha256_hex
from .validation import require_nonempty_text

CANONICAL_NAMESPACES = ("biosample", "project", "runscope")
INPUT_GENOME_TAG = "input_genome_v1"
MAG_GENOME_TAG = "mag_genome_v1"
SAMPLE_TAG = "sample_v1"
AF_FASTA_VERSION = "AF-FASTA-1"


def sample_id(namespace: str, scope: str, key: str) -> str:
    """Return H(['sample_v1', namespace, scope, key])."""
    namespace = require_nonempty_text(namespace, "namespace")
    scope = require_nonempty_text(scope, "scope")
    key = require_nonempty_text(key, "key")
    if namespace not in CANONICAL_NAMESPACES:
        raise ValueError(
            f"namespace must be one of {', '.join(CANONICAL_NAMESPACES)}"
        )
    return H([SAMPLE_TAG, namespace, scope, key])


def input_genome_id(sample_id_value: str, content_digest: str) -> str:
    """Return the canonical input-genome identity for one sample and content."""
    sample_id_value = require_sha256_hex(sample_id_value, "sample_id")
    content_digest = require_sha256_hex(content_digest, "content_digest")
    return H(
        [
            INPUT_GENOME_TAG,
            AF_FASTA_VERSION,
            sample_id_value,
            content_digest,
        ]
    )


def mag_genome_id(context_id: str, content_digest: str) -> str:
    """Return the canonical MAG-genome identity for one context and content."""
    context_id = require_sha256_hex(context_id, "context_id")
    content_digest = require_sha256_hex(content_digest, "content_digest")
    return H(
        [
            MAG_GENOME_TAG,
            AF_FASTA_VERSION,
            context_id,
            content_digest,
        ]
    )
