#!/usr/bin/env python3
"""Per-sample splitting of a multi-sample TaxProfiler normalized handoff.

A run-scoped nf-core/taxprofiler request groups every sample in one child
run, so the child writes ONE normalized handoff whose ``run_manifest.yml``
declares every sample and whose ``profiles/*.records.tsv`` files carry rows
for every sample. The canonical builder registers exactly one sample per
handoff directory; a copy that still contains other samples' rows is a
cross-sample leak and is refused by the builder.

``ADAPTER_RESULT_CONSUMER`` therefore splits the handoff per sample: it
copies the normalized root and rewrites every records file to the rows of
the single declared sample. This module is that split, kept out of the
Nextflow heredoc so it can be unit-tested directly and so the same exact
code path is exercised by the canonical builder integration tests.

The split never invents identity: rows are selected by their own
``sample_id`` column, the file's header (column order) is preserved, and a
header-only result is a valid zero (the sample had no hits), not a missing
file. Errors are loud: an absolute/traversing records path, a file without
a header or without a ``sample_id`` column, or a short/overlong row stops
the transport rather than registering a partial handoff.
"""

from __future__ import annotations

import copy
import csv
import os
from typing import Any, List, Mapping, Sequence

PROFILES_DIR = "profiles"

SAMPLE_COLUMN = "sample_id"


class HandoffError(ValueError):
    """A handoff cannot be split per sample; the transport must stop."""


def _contained_records_path(handoff_dir: str, rel: Any) -> str:
    if not isinstance(rel, str) or not rel.strip():
        raise HandoffError("profiles entry declares no records path")
    if os.path.isabs(rel):
        raise HandoffError(
            f"records path must be handoff-relative, got an absolute path {rel!r}"
        )
    root = os.path.realpath(handoff_dir)
    target = os.path.realpath(os.path.join(root, rel))
    if os.path.commonpath([root, target]) != root:
        raise HandoffError(f"records path {rel!r} resolves outside the handoff")
    if not os.path.isfile(target):
        raise HandoffError(f"declared records file does not exist: {target}")
    return target


def _split_records_file(path: str, sample_id: str) -> int:
    """Rewrite ``path`` with only the rows of ``sample_id``; return row count."""
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            rows = list(csv.reader(fh, delimiter="\t"))
    except (OSError, csv.Error) as exc:
        raise HandoffError(f"cannot read records file {path}: {exc}") from exc

    if not rows:
        raise HandoffError(f"{path} is empty (no header) — malformed records file")
    header = rows[0]
    if not header:
        raise HandoffError(f"{path} has an empty header — malformed records file")
    if SAMPLE_COLUMN not in header:
        raise HandoffError(
            f"{path} has no {SAMPLE_COLUMN!r} column; a handoff cannot be "
            "split per sample without one"
        )
    if header.count(SAMPLE_COLUMN) > 1:
        raise HandoffError(f"{path} declares {SAMPLE_COLUMN!r} more than once")

    sample_index = header.index(SAMPLE_COLUMN)
    kept: List[Sequence[str]] = []
    for number, row in enumerate(rows[1:], start=2):
        if len(row) != len(header):
            raise HandoffError(
                f"{path} row {number} carries {len(row)} cells for a "
                f"{len(header)}-column header"
            )
        if row[sample_index] == sample_id:
            kept.append(row)

    tmp = f"{path}.tmp"
    try:
        with open(tmp, "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
            writer.writerow(header)
            writer.writerows(kept)
        os.replace(tmp, path)
    except OSError as exc:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise HandoffError(f"cannot rewrite records file {path}: {exc}") from exc
    return len(kept)


def filter_handoff_records(
    handoff_dir: str,
    sample_id: str,
    profiles: Any,
) -> List[Mapping[str, Any]]:
    """Filter every profile's records file to one sample, in place.

    ``profiles`` is the run manifest's profile list. A deep copy is returned
    (the caller's manifest object is never mutated) with each entry's
    ``count`` updated to the number of rows that remain for ``sample_id``.
    A profile whose records file has no rows for the sample becomes
    header-only, which the canonical builder registers as a validated zero.
    """
    if not isinstance(sample_id, str) or not sample_id.strip():
        raise HandoffError("cannot split a handoff without a declared sample_id")
    if not isinstance(profiles, list):
        raise HandoffError("run_manifest profiles must be a list")

    filtered = copy.deepcopy(profiles)
    for profile in filtered:
        if not isinstance(profile, dict):
            raise HandoffError("run_manifest profiles entry is not a mapping")
        records = _contained_records_path(handoff_dir, profile.get("records"))
        profile["count"] = _split_records_file(records, sample_id)
    return filtered
