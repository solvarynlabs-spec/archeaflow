#!/usr/bin/env python3
"""
builder_common.py — Shared utilities for ArcheaFlow builders.

Named `builder_common.py`, not `common.py`, deliberately: bin/parsers/
already has its own `common.py`, and a builder needs to import from
*both* directories in the same process (a builder calls the relevant
bin/parsers/*.py `parse()` functions directly — see below). Two
modules both named `common` collide in `sys.modules` (whichever gets
imported first "wins" the name, and the second import silently gets
the wrong module) — this bit during testing of the first builder
written against this file, before any other builder existed to
inherit the bug. Named distinctly here instead of renaming
bin/parsers/common.py, since 13 already-reviewed parsers import that
one by its established name.

Mirrors bin/parsers/common.py's own rule otherwise: this is the ONLY
shared module in bin/builders/, deliberately not split further. Add
one more well-named function here before reaching for a second file.

What a "builder" is, concretely (docs/ARCHITECTURE.md §2, §10):
a script that calls one or more bin/parsers/*.py `parse()` functions
directly (never reimplements native-format parsing itself — that's
the mistake bin/merge_qc.py makes, see docs/DATA_CONTRACTS.md's "QC"
section), joins/derives/aggregates the resulting canonical rows, and
writes one stable, deterministic *_table.tsv or matrix. A builder never
performs statistical inference (rule I, inherited from the parser
contract) — a p-value, an ordination, a network module assignment is
analysis-layer (R/) work, not builder work.

Every builder in this directory:
  A. imports the parsers it needs from bin/parsers/ via `import_parser()`
     below rather than re-implementing native-format reading.
  B. discovers per-sample files with `iter_sample_files()` (same
     directory-or-flat-file convention bin/merge_qc.py already
     established — see its own `sample_id_from_path()`, which this is
     a direct extraction of, not a reinvention) rather than hand-rolling
     its own glob per builder.
  C. stamps every output row with the provenance columns from
     `provenance_columns()` — never leaves a canonical table without
     a way to trace which tool/parser/parser-version produced it.
  D. writes output with `write_canonical()`, which sorts rows/columns
     deterministically before writing (docs/DATA_CONTRACTS.md: "every
     dataset must have ... deterministic ordering").
  E. fails loudly (raises) when a REQUIRED field from
     docs/DATA_CONTRACTS.md can't be populated for a sample, rather
     than silently writing NA into a required column. Optional fields
     use pd.NA freely.
  F. never fabricates a value a parser didn't actually produce —
     "not currently populated" is a documented gap
     (docs/DATA_CONTRACTS.md "Known gaps"), never a guessed default.
"""

import glob
import importlib
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd

_PARSERS_DIR = Path(__file__).resolve().parents[1] / "parsers"


def import_parser(name: str):
    """
    Import a bin/parsers/<name>.py module by name and return it, so a
    builder can call its `.parse()` directly. Adds bin/parsers/ to
    sys.path once (idempotent) rather than requiring every builder to
    duplicate that boilerplate.

    Example
    -------
    >>> quast = import_parser("quast")
    >>> result = quast.parse("sample1/transposed_report.tsv", sample_id="sample1")
    """
    parsers_dir = str(_PARSERS_DIR)
    if parsers_dir not in sys.path:
        sys.path.insert(0, parsers_dir)
    return importlib.import_module(name)


def sample_id_from_path(path: str, strip_suffixes: Optional[List[str]] = None) -> str:
    """
    Recover a sample id from a staged file path: either from the
    filename (flat outputs, e.g. `sample1.kraken2.report.txt` with
    `strip_suffixes=[".kraken2.report.txt"]`) or from the parent
    directory name (nested outputs, e.g. `sample1/quality_report.tsv`).

    Direct extraction of bin/merge_qc.py's own `sample_id_from_path()`
    — same convention, so builders and MERGE_QC agree on how sample
    identity is recovered from Nextflow's `stageAs: '<tool>/*'` layout
    (see modules/local/README.md "The unified QC subworkflow").
    """
    base = os.path.basename(path.rstrip("/"))
    for suffix in (strip_suffixes or []):
        if base.endswith(suffix):
            return base[: -len(suffix)]
    return os.path.basename(os.path.dirname(path.rstrip("/")))


#: dbCAN overview wants either filename by version. The names themselves are
#: parser-owned knowledge (AF-3: the version-split belongs in the parser, not
#: in a builder); this builder-side constant only adds the per-genome `*/`
#: staging glob. Both are accepted so a builder can read output from either
#: dbCAN major version, and so the repository's existing 4.x-era fixtures keep
#: working.
DBCAN_OVERVIEW_PATTERNS = tuple(
    f"*/{name}" for name in import_parser("dbcan_overview").NATIVE_FILENAMES
)


def find_dbcan_overviews(dbcan_dir: str,
                         id_manifest: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Locate each genome's dbCAN overview file, whichever name it carries.

    dbCAN 5.x renamed `overview.txt` to `overview.tsv`. Globbing only the
    old name made every CAZyme builder silently find nothing once the
    pipeline was corrected to run 5.x -- which would have read downstream as
    "these genomes have no CAZymes" rather than "the file was never found".

    A genome contributing BOTH names is an error rather than a
    first-one-wins: two overview files for one genome means two dbCAN runs
    of different versions left output in the same directory, and picking
    one silently would make the result depend on glob order.
    """
    found: Dict[str, str] = {}
    for pattern in DBCAN_OVERVIEW_PATTERNS:
        for sample_id, path in iter_sample_files(
                dbcan_dir, pattern, id_manifest=id_manifest).items():
            if sample_id in found:
                raise ValueError(
                    f"{sample_id}: found both {os.path.basename(found[sample_id])} "
                    f"and {os.path.basename(path)} under {dbcan_dir!r}. Two dbCAN "
                    f"overview files for one genome means output from two "
                    f"different dbCAN versions is mixed in one directory; "
                    f"refusing to pick one by glob order."
                )
            found[sample_id] = path
    return found


# ---------------------------------------------------------------------------
# Sulfatase row-level derivation
# ---------------------------------------------------------------------------
# Two canonicalization builders need the row-level SULFATASE table: the table
# builder emits it as its artifact, and the matrix builder re-derives it from
# --dbcan-dir so that table and matrices come from the same run over the same
# genome universe (docs/DATA_CONTRACTS.md "SULFATASE MATRICES": the universe is
# the genomes whose output was READ, including genomes with zero hits). The
# derivation therefore lives here, below both builders, so neither imports the
# other (AF-4). The native filenames come from the parser that owns the format
# (AF-3).

#: The parsers whose output feeds the sulfatase derivation.
dbcan_sulfatase = import_parser("dbcan_sulfatase")

SULFATASE_TABLE_COLUMNS = [
    "genome_id",
    "sample_id",
    "sul_id",
    "sulfatase_family",
    "sulfatase_subfamily",
    "sulfatase_subfamily_token",
    "subfamily_assigned",
    "target_id",
    "evalue",
    "coverage",
    "sul_length",
    "target_length",
    "sul_start",
    "sul_end",
    "qstart",
    "qend",
    "database",
    "source_tool",
    "parser",
    "parser_version",
]

# A SulfAtlas identifier: family "S" + digits, with an optional subfamily
# suffix. The suffix is not always a plain integer — SulfAtlas uses forms such
# as "4.1.1" — so it is matched permissively and preserved verbatim.
SULFATLAS_TOKEN_RE = re.compile(r"^(?P<family>S\d+)(?:_(?P<subfamily>.+))?$")


def split_sul_id(token: str):
    """
    Split a SulfAtlas identifier into its parts.

        "S1_8"          -> ("S1", "8",     "S1_8", True)
        "S1_4.1.1|sulf" -> ("S1", "4.1.1", "S1_4.1.1", True)
        "S3"            -> ("S3", <NA>,    "S3",   False)

    Returns (family, subfamily, subfamily_token, subfamily_assigned).

    The trailing "|..." annotation some records carry is stripped before
    matching; `sul_id` itself is never modified.

    An unrecognised token returns NA for every derived field rather than a
    partial guess — the raw value stays in `sul_id` so nothing is lost.
    """
    if not isinstance(token, str) or not token.strip():
        return pd.NA, pd.NA, pd.NA, False

    cleaned = token.split("|", 1)[0].strip()

    match = SULFATLAS_TOKEN_RE.fullmatch(cleaned)
    if not match:
        return pd.NA, pd.NA, pd.NA, False

    family = match.group("family")
    subfamily = match.group("subfamily")

    if subfamily:
        return family, subfamily, f"{family}_{subfamily}", True

    # A bare family hit is a real hit at family resolution. Its subfamily-level
    # token is the family itself, so it survives into the subfamily matrix and
    # C-AGG holds exactly.
    return family, pd.NA, family, False


def find_sulfatase_files(dbcan_dir: str,
                         id_manifest: Optional[Dict[str, str]]) -> Dict[str, Path]:
    """Locate one sulfatase output file per genome, refusing ambiguity."""
    patterns = tuple(f"*/{name}" for name in dbcan_sulfatase.NATIVE_FILENAMES)
    files: Dict[str, Path] = {}

    for pattern in patterns:
        found = iter_sample_files(dbcan_dir, pattern, id_manifest=id_manifest)
        for genome_id, path in found.items():
            if genome_id in files:
                raise ValueError(
                    f"{genome_id}: multiple sulfatase output files found "
                    f"({files[genome_id]!r}, {path!r}); refusing ambiguous input."
                )
            files[genome_id] = path

    if not files:
        names = " or ".join(dbcan_sulfatase.NATIVE_FILENAMES)
        raise ValueError(
            f"No sulfatase output file ({names}) found under {dbcan_dir!r}"
        )

    return files


def derive_sulfatase_table(dbcan_dir: str,
                           id_manifest: Optional[Dict[str, str]] = None) -> pd.DataFrame:
    """
    Build the canonical SULFATASE evidence table from a per-genome dbCAN dir.

    The returned frame carries a `genomes_seen` attribute listing every genome
    whose sulfatase output was read, including those with zero hits, so a
    consumer (the matrix builder or the table builder's own write path) can
    emit zero-filled rows rather than dropping the genome (AF-6 / the
    SULFATASE MATRICES contract).
    """
    files = find_sulfatase_files(dbcan_dir, id_manifest)

    frames = []
    genomes_seen = []

    for genome_id, path in sorted(files.items()):
        result = dbcan_sulfatase.parse(str(path), sample_id=genome_id)
        genomes_seen.append(genome_id)

        for warning in result.warnings:
            print(f"# WARNING: {genome_id}: {warning}", file=sys.stderr)

        df = result.data.copy()
        if df.empty:
            # A genome with no sulfatase hits is a real result. It contributes
            # no rows but stays in genomes_seen so the matrix keeps its row.
            print(f"# NOTE: {genome_id}: zero sulfatase hits.", file=sys.stderr)
            continue

        df["genome_id"] = genome_id

        split = df["sul_id"].apply(split_sul_id)
        df["sulfatase_family"] = split.apply(lambda parts: parts[0])
        df["sulfatase_subfamily"] = split.apply(lambda parts: parts[1])
        df["sulfatase_subfamily_token"] = split.apply(lambda parts: parts[2])
        df["subfamily_assigned"] = split.apply(lambda parts: parts[3])

        unresolved = df["sulfatase_family"].isna().sum()
        if unresolved:
            print(f"# WARNING: {genome_id}: {unresolved} sul_id value(s) did not "
                  f"match the SulfAtlas token shape; family/subfamily left NA "
                  f"(rows retained).", file=sys.stderr)

        df["source_tool"] = "dbCAN"
        df["parser"] = result.parser
        df["parser_version"] = result.parser_version

        frames.append(df)

    if not frames:
        # Every genome was read and every one had zero hits. That is a result,
        # not a failure: return the empty canonical schema so downstream code
        # sees the correct shape.
        print("# NOTE: all genomes parsed to zero sulfatase hits.", file=sys.stderr)
        empty = pd.DataFrame(columns=SULFATASE_TABLE_COLUMNS)
        empty.attrs["genomes_seen"] = genomes_seen
        return empty

    combined = pd.concat(frames, ignore_index=True)

    for column in SULFATASE_TABLE_COLUMNS:
        if column not in combined.columns:
            combined[column] = pd.NA

    combined = combined[SULFATASE_TABLE_COLUMNS]
    combined.attrs["genomes_seen"] = genomes_seen
    return combined


def load_id_manifest(path: str) -> Dict[str, str]:
    """
    Load a genome-id manifest: a two-column TSV of
    `genome_id <TAB> staged_filename`, written by the Nextflow layer
    directly from each channel's `meta` map.

    This is what makes `meta` — not the filesystem — authoritative for
    biological identity when a builder runs inside the pipeline. The
    staged filename is only a lookup key; the genome_id comes from the
    workflow's metadata. Without it, a builder run under Nextflow would
    have to infer identity from whatever name a file happened to be
    staged under, which is exactly what the identity contract forbids.
    """
    mapping: Dict[str, str] = {}
    with open(path) as fh:
        for line_no, line in enumerate(fh, start=1):
            line = line.rstrip("\n")
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) != 2:
                raise ValueError(
                    f"{path}:{line_no}: expected 2 tab-separated columns "
                    f"(genome_id, staged_filename), got {len(parts)}: {line!r}"
                )
            genome_id, filename = (p.strip() for p in parts)
            if not genome_id or not filename:
                raise ValueError(f"{path}:{line_no}: empty genome_id or filename")
            if filename in mapping and mapping[filename] != genome_id:
                raise ValueError(
                    f"{path}:{line_no}: staged filename {filename!r} maps to both "
                    f"{mapping[filename]!r} and {genome_id!r} — identity is ambiguous."
                )
            mapping[filename] = genome_id
    if not mapping:
        raise ValueError(f"{path}: manifest is empty — no genome identities to apply.")
    return mapping


def iter_sample_files(directory: str, glob_pattern: str,
                       strip_suffixes: Optional[List[str]] = None,
                       id_manifest: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """
    Glob *directory* for *glob_pattern* and return {sample_id: filepath}.

    When *id_manifest* is supplied (see `load_id_manifest()`), identity
    comes from the workflow's `meta` map and a staged file NOT listed in
    the manifest is a hard error — never silently attributed to a
    filename-derived id. This is the path used when running inside
    Nextflow.

    When it is absent (standalone/CLI/test use), identity falls back to
    `sample_id_from_path()`, the long-established convention shared with
    bin/merge_qc.py. Skips nothing silently — if two matches resolve to
    the same sample_id, the second overwrites the first.
    """
    matches = sorted(glob.glob(os.path.join(directory, glob_pattern)))

    if id_manifest is None:
        return {sample_id_from_path(m, strip_suffixes): m for m in matches}

    resolved: Dict[str, str] = {}
    for m in matches:
        key = os.path.basename(m.rstrip("/"))
        genome_id = id_manifest.get(key)
        if genome_id is None:
            # Nested per-sample output (e.g. `<staged_dir>/quality_report.tsv`):
            # the manifest names the staged directory, not the leaf file.
            genome_id = id_manifest.get(os.path.basename(os.path.dirname(m.rstrip("/"))))
        if genome_id is None:
            raise ValueError(
                f"Staged file {m!r} is not listed in the genome-id manifest. "
                f"Refusing to guess its genome_id from its filename — identity "
                f"must come from the workflow's meta map. Known staged names: "
                f"{sorted(id_manifest)}"
            )
        resolved[genome_id] = m
    return resolved


def source_file_label(path: str, id_manifest: Optional[Dict[str, str]] = None) -> str:
    """
    Reduce a staged input path to the stable, machine-independent label
    recorded in canonical tables' `*_source_file` columns.

    REPRODUCIBILITY DEFECT (fixed): these columns previously stored the
    caller's path verbatim. Under Nextflow every task runs in a fresh,
    hash-named work directory, so the same genome processed twice wrote
    a byte-different canonical table each run — demonstrated by running
    an identical fixture tree from two different staging directories and
    diffing the output (docs/FINAL_DEBUG_AUDIT.md §12). Provenance needs
    to identify WHICH FILE a value came from, not where that file
    happened to be mounted, so the basename (plus its immediate parent
    for nested per-sample outputs) is the correct granularity.

    SECOND ORDER (id_manifest given): when identity comes from a
    genome-id manifest, the STAGED COMPONENT of the path is itself
    ephemeral — the workflow may stage the same genome as `g1.faa` on one
    run and `zz9.faa` on the next, and both are equally meaningless.
    Recording it would reintroduce exactly the run-to-run instability the
    fix above removed, one level up. In that mode the staged component is
    dropped and the rest of the label kept, so:

        prodigal_faa/g1.faa               -> prodigal_faa
        quast/g2/transposed_report.tsv    -> quast/transposed_report.tsv

    `genome_id` already answers "which genome", which is the question the
    staged name was standing in for; what remains identifies which TOOL
    OUTPUT the value was read from, which is the part that carries
    provenance. A staged name is never invented or back-filled.

    Which component is the staged one is read FROM THE MANIFEST rather than
    guessed from path depth — an earlier version inferred it positionally
    and mislabelled `<workdir>/prodigal_faa/abc123.faa` as
    `<workdir>/abc123.faa`, silently keeping the ephemeral name it was
    supposed to drop.
    """
    q = str(path).rstrip("/")
    base = os.path.basename(q)
    parent = os.path.basename(os.path.dirname(q))

    if id_manifest:
        if base in id_manifest:
            # Flat layout (`<tool>/<staged>.ext`): the basename is the
            # staged component, so the tool stage dir is the stable label.
            return parent or base
        if parent in id_manifest:
            # Nested layout (`<tool>/<staged>/<file>`): drop the staged
            # directory, keep tool dir + the real output filename.
            grandparent = os.path.basename(os.path.dirname(os.path.dirname(q)))
            return f"{grandparent}/{base}" if grandparent else base
        # Not manifest-governed after all (e.g. a fixture path in a test);
        # fall through to the file-level label rather than mislabelling.

    return f"{parent}/{base}" if parent else base


def provenance_columns(source_tool: str, parser_result) -> Dict[str, str]:
    """
    Build the standard provenance dict (docs/DATA_CONTRACTS.md
    "Provenance") from a tool name and the ParserResult that produced
    a row. `tool_version` is deliberately not included — it's captured
    once per pipeline run in each Nextflow module's versions.yml, not
    duplicated per row (see docs/DATA_CONTRACTS.md's provenance note).
    """
    return {
        "source_tool": source_tool,
        "parser": parser_result.parser,
        "parser_version": parser_result.parser_version,
    }


def require_nonempty(df: pd.DataFrame, context: str) -> None:
    """Raise a clear error if *df* has no rows — used where an empty
    builder output would otherwise fail silently downstream."""
    if df.empty:
        raise ValueError(f"{context}: no rows produced — check input paths/globs.")


# Set by CANONICAL_TABLES from Nextflow's session id. Read here rather than
# passed as a flag so that adding a builder cannot forget it: every canonical
# table routes through write_canonical(), so stamping there covers all of them
# and cannot drift out of sync across sixteen argument parsers.
RUN_ID_ENV = "ARCHEAFLOW_RUN_ID"


def current_run_id() -> str:
    """
    The short run identifier for this build, or an empty string outside a run.

    Nextflow's session UUID is 36 characters; only the first 8 are stamped. An
    18,009-row protein table repeating the full UUID costs ~650 KB of identical
    text, and 8 characters is unambiguous at any realistic number of runs. The
    full value is in canonical/provenance.yml, one lookup away.
    """
    return os.environ.get(RUN_ID_ENV, "")[:8]


def write_canonical(df: pd.DataFrame, path: str, sort_by: List[str],
                    stamp_run_id: bool = True) -> None:
    """
    Write *df* to *path* as TSV with deterministic row order (sorted by
    *sort_by*, stable) and deterministic column order (as given in
    df.columns — callers are expected to have already ordered columns
    sensibly; this function does not reorder them, only rows).

    Row-level tables are stamped with `run_id` so that a single table separated
    from its canonical directory can still be traced to the run that produced
    it. The column is written even when the value is unknown — empty rather
    than absent — so the schema stays constant and a table built outside a
    pipeline run says so, instead of quietly lacking a column that other
    copies have.

    Matrices pass stamp_run_id=False. A genome x feature matrix has one
    non-numeric column by design, and a `run_id` column would be read as a
    feature, breaking the count/presence-absence contracts.
    """
    missing_sort_cols = [c for c in sort_by if c not in df.columns]
    if missing_sort_cols:
        raise ValueError(
            f"write_canonical: sort column(s) not in DataFrame: {missing_sort_cols}"
        )
    ordered = df.sort_values(by=sort_by, kind="stable").reset_index(drop=True)

    if stamp_run_id and "run_id" not in ordered.columns:
        ordered["run_id"] = current_run_id()

    ordered.to_csv(path, sep="\t", index=False)
