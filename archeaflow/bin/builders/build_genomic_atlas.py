#!/usr/bin/env python3
"""
Build the ArcheaFlow Genomic Atlas — a self-contained HTML report over the
canonical tables.

WHY THIS IS A SERVER-RENDERED HTML DOCUMENT (and not MultiQC custom content):

The first atlas emitted MultiQC `*_mqc.yml` tables. Three defects were
structural to that design and are fixed here, not worked around:

  1. Stale data. The MultiQC inputs were generated in one invocation and the
     report rendered in another, so a report could silently present an older
     data version. This builder reads the canonical directory directly at
     render time and records a content hash of every input it consumed
     (atlas_source_manifest.json), so a report is bound to the exact data it
     was rendered from.

  2. Identity. MultiQC keyed rows by the raw MAG id
     ('MEGAHIT-MetaBAT2-Guerrero_A5_10M.1') and sorted lexicographically, so
     'Bin 2' followed 'Bin 10' never appeared at all. This builder uses the
     CAZyme report's shared label helpers (bin_label/build_mag_labels) so every
     section, chart, filter and tooltip shows one 'Bin n' label in
     natural-numeric order, while the raw id stays in the underlying data and
     in downloadable output.

  3. Missing-is-not-zero. An absent table skipped a section in some places and
     was counted as 0 in others (overview.genomes). Here an absent input is
     always an explicit, labelled status panel and is never rendered as a
     measurement of zero.

Inputs:  a canonical directory (the CANONICAL_TABLES `canonical/` tree).
Output:  atlas_report.html + atlas_source_manifest.json in the output dir.

This module performs no biological interpretation beyond counting and carrying
values verbatim. Ownership is respected: the CAZyme, sulfatase, substrate and
CGC analyses belong to the CAZyme report; the atlas cross-links to it.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

# --- shared helpers ---------------------------------------------------------
#
# The label helpers and the provenance/TSV readers live with the CAZyme report,
# which owns the run's single authoritative MAG-label mapping. Importing them
# rather than copying keeps one definition: a 'Bin n' here is the same 'Bin n'
# the CAZyme report shows, and both read provenance the same way.
_BIN_DIR = Path(__file__).resolve().parents[1]
if str(_BIN_DIR) not in sys.path:
    sys.path.insert(0, str(_BIN_DIR))

from build_cazyme_report import (  # noqa: E402
    read_tsv,
    read_provenance,
    bin_label,
    build_mag_labels,
    mag_label,
    mag_display_id,
    _validated_taxonomy,
)

VERSION = "2.0.0"

# Inputs this builder consumes, in the order they are hashed for the manifest.
# The tuple order is fixed so the manifest is deterministic.
#
# Staleness rules (also documented in docs/GENOMIC_ATLAS.md):
#   * every file that existed at build time is hashed; if it changes or is
#     removed later, --check-stale fails;
#   * a file in this inventory that was ABSENT at build time but is present
#     later is also stale: the report did not consume data that now exists;
#   * files outside this inventory (optional extras, CAZyme-owned tables,
#     unrelated artifacts) do not affect this report and are ignored.
SOURCE_FILES = (
    "mag_table.tsv",
    "gene_table.tsv",
    "protein_table.tsv",
    "proteome_table.tsv",
    "proteome_pi_profile.tsv",
    "amp_table.tsv",
    "arg_table.tsv",
    "bgc_table.tsv",
    "mash_table.tsv",
    "fastani_table.tsv",
    "comparative_summary.json",
    "genome_ids.tsv",
    "taxonomy_table.tsv",
    "genome_table.tsv",
    "qc_table.tsv",
    "ssu_heterogeneity_table.tsv",
    "validation_passed.txt",
    "provenance.yml",
)

# Atlas-owned canonical files, with the section each backs. The content is
# generated, not hardcoded counts: row counts are read at build time.
ATLAS_CATALOG = (
    ("mag_table.tsv", "MAG inventory and quality", "MAG05 handoff"),
    ("gene_table.tsv", "Gene and protein inventory", "Prodigal"),
    ("protein_table.tsv", "Gene and protein inventory", "Prodigal"),
    ("proteome_table.tsv", "Gene and protein inventory", "Prodigal + EMBOSS"),
    ("proteome_pi_profile.tsv", "Gene and protein inventory", "EMBOSS"),
    ("amp_table.tsv", "Functional screening", "FUNCScan handoff"),
    ("arg_table.tsv", "Functional screening", "FUNCScan handoff"),
    ("bgc_table.tsv", "Functional screening", "FUNCScan handoff"),
    ("mash_table.tsv", "Comparative genomics", "Mash"),
    ("fastani_table.tsv", "Comparative genomics", "FastANI"),
    ("comparative_summary.json", "Comparative genomics", "comparative stage"),
    ("genome_ids.tsv", "Run overview", "identity manifest"),
    ("taxonomy_table.tsv", "Taxonomy", "GTDB-Tk"),
    ("genome_table.tsv", "Genome QC", "QUAST"),
    ("qc_table.tsv", "Genome QC", "CheckM2/BUSCO/Kraken2"),
    ("ssu_heterogeneity_table.tsv", "16S heterogeneity", "barrnap/16S extraction"),
    ("validation_passed.txt", "Run overview", "canonical contract gate"),
    ("provenance.yml", "Run overview", "pipeline"),
)

# Canonical files owned by the CAZyme report. Listed so the atlas can state
# honestly that it does not re-publish them (the audit's ownership defect).
CAZYME_OWNED = (
    "cazyme_table.tsv", "cazyme_matrix.tsv", "cazyme_matrix_resolved.tsv",
    "cazyme_presence_absence.tsv", "cazyme_presence_absence_resolved.tsv",
    "sulfatase_table.tsv", "sulfatase_matrix.tsv",
    "sulfatase_presence_absence.tsv", "sulfatase_family_matrix.tsv",
    "sulfatase_family_presence_absence.tsv", "cgc_gene_table.tsv",
    "cgc_annotation_matrix.tsv", "cgc_summary_matrix.tsv",
    "substrate_matrix.tsv",
)

# MIMAG-style thresholds used ONLY to label the quality plot. No filtering is
# applied anywhere in this report; the thresholds annotate, they do not gate.
COMPLETENESS_THRESHOLD = 90.0
CONTAMINATION_THRESHOLD = 5.0


# =============================================================================
# small utilities
# =============================================================================

def natural_key(value: str):
    """Natural-numeric sort key: 'Bin 2' < 'Bin 10', raw ids likewise."""
    return [int(t) if t.isdigit() else t.lower()
            for t in re.split(r"(\d+)", str(value))]


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def to_number(value):
    """int/float when the cell parses as a number, else the trimmed string."""
    text = str(value or "").strip()
    if not text or text.upper() in ("NA", "N/A"):
        return None
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


def fmt(value, decimals: int = 2) -> str:
    """Display formatting: thousands separators, fixed decimals for floats."""
    if value is None or value == "":
        return "—"
    if isinstance(value, float):
        return f"{value:,.{decimals}f}"
    if isinstance(value, int):
        return f"{value:,}"
    # Plain text: the table renderer escapes every data-derived cell exactly
    # once. Escaping here as well would double-encode values containing &, <, >.
    return str(value)


def pct(numerator, denominator, decimals: int = 1) -> str:
    if not denominator:
        return "—"
    return f"{100.0 * numerator / denominator:.{decimals}f}%"


# =============================================================================
# styling (self-contained; no external assets, deterministic bytes)
# =============================================================================

CSS = """
:root{
  --bg:#f6f7f9; --panel:#ffffff; --ink:#1f2933; --muted:#5b6b7b;
  --rule:#d9e0e6; --accent:#334e68; --accent2:#2c7fb8;
  --ok:#2f6b4f; --warn:#9a6700; --absent:#8a94a0;
  --chip:#eef2f6;
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
  font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
header.masthead{background:linear-gradient(135deg,#243b53,#334e68 60%,#2c7fb8);
  color:#fff;padding:2.4rem 2rem 2rem}
header.masthead h1{margin:0 0 .35rem;font-size:1.9rem;letter-spacing:.2px}
header.masthead p{margin:0;color:#dbe4ec;max-width:70ch}
header.masthead .runline{margin-top:.9rem;font-size:.85rem;color:#c3d0dc}
nav.toc{position:sticky;top:0;z-index:10;background:#fff;border-bottom:1px solid var(--rule);
  padding:.5rem 2rem;display:flex;flex-wrap:wrap;gap:.35rem}
nav.toc a{color:var(--accent);text-decoration:none;font-size:.86rem;padding:.25rem .6rem;
  border-radius:6px;background:var(--chip)}
nav.toc a:hover{background:#e2e9ef}
main{max-width:1180px;margin:0 auto;padding:1.6rem 1.4rem 4rem}
section{background:var(--panel);border:1px solid var(--rule);border-radius:10px;
  padding:1.4rem 1.5rem;margin:1.3rem 0;scroll-margin-top:3.4rem}
section h2{margin:.1rem 0 .2rem;font-size:1.25rem;color:var(--accent)}
section .kicker{margin:0;text-transform:uppercase;letter-spacing:.09em;font-size:.72rem;
  color:var(--accent2);font-weight:700}
.rule{height:3px;background:var(--accent);width:44px;border-radius:2px;margin:.5rem 0 1rem}
.qcard{background:#f0f6fb;border:1px solid #d5e3ef;border-radius:9px;
  padding:.85rem 1rem;margin:0 0 1.1rem;text-align:center}
.qcard .qlabel{font-size:.7rem;font-weight:700;letter-spacing:.1em;text-transform:uppercase;
  color:var(--accent2)}
.qcard .qtext{margin:.35rem auto 0;max-width:78ch}
.qcard .qevidence{margin-top:.35rem;font-size:.8rem;color:var(--muted)}
.status{border-left:4px solid var(--absent);background:#f7f8fa;border-radius:6px;
  padding:.7rem .95rem;color:var(--muted);margin:.6rem 0}
.status.warn{border-left-color:var(--warn)}
table{border-collapse:collapse;width:100%;font-size:.87rem;margin:.4rem 0}
caption{caption-side:top;text-align:left;color:var(--muted);font-size:.82rem;padding:.2rem 0 .5rem}
th,td{padding:.4rem .6rem;border-bottom:1px solid var(--rule);text-align:left;vertical-align:top}
th{background:var(--chip);position:sticky;top:0;font-size:.78rem;letter-spacing:.02em;
  white-space:nowrap}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
.wrap{overflow-x:auto;border:1px solid var(--rule);border-radius:8px}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:.8rem;
  max-width:22ch;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tag{display:inline-block;padding:.05rem .45rem;border-radius:999px;font-size:.72rem;
  background:var(--chip);color:var(--muted);border:1px solid var(--rule)}
.tag.ok{color:var(--ok);border-color:#bfe0cf;background:#eef7f1}
.tag.warn{color:var(--warn);border-color:#ecd9a6;background:#fbf5e5}
.tag.absent{color:var(--absent)}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:.7rem;
  margin:.5rem 0 1rem}
.tile{background:#fbfcfd;border:1px solid var(--rule);border-radius:9px;padding:.7rem .8rem}
.tile .v{font-size:1.5rem;font-weight:700;color:var(--accent)}
.tile .l{font-size:.78rem;color:var(--muted)}
.figure{margin:1rem 0 .3rem;border:1px solid var(--rule);border-radius:9px;
  padding:.6rem;background:#fbfcfd;overflow-x:auto}
.figure figcaption{color:var(--muted);font-size:.8rem;margin-top:.4rem;text-align:center}
.legend{list-style:none;padding:0;margin:.5rem 0 0;display:flex;flex-wrap:wrap;
  gap:.4rem 1.1rem;justify-content:center;font-size:.8rem;color:var(--muted)}
.legend .dot{display:inline-block;width:11px;height:11px;border-radius:50%;
  margin-right:.35rem;vertical-align:middle}
.dot-meet{background:#2c7fb8}
.dot-miss{background:#9a6700}
.legend .dot-line{background:transparent;border-top:2px dashed #c51b7d;height:0;
  width:16px;border-radius:0}
.bar{fill:var(--accent2)}
.axis{stroke:#aab4bf;stroke-width:1}
.grid{stroke:#e6ebef;stroke-width:1}
.axislabel{fill:#5b6b7b;font-size:11px}
.point{fill:#2c7fb8;stroke:#fff;stroke-width:1}
.point.hi{fill:#9a6700}
.thresh{stroke:#c51b7d;stroke-dasharray:4 3;stroke-width:1}
.legend{font-size:11px;fill:#5b6b7b}
a{color:var(--accent2)}
footer{max-width:1180px;margin:0 auto;padding:1rem 1.4rem 3rem;color:var(--muted);font-size:.8rem}
.srclist{list-style:none;padding:0;margin:.3rem 0 0}
.srclist li{padding:.15rem 0;font-size:.84rem}
.srclist .mono{display:inline-block;max-width:34ch;vertical-align:bottom}
"""


# =============================================================================
# data model
# =============================================================================

class Manifest:
    """The authoritative MAG manifest, resolved once and shared by every
    section so identity can never drift between them."""

    def __init__(self, mag_rows, genome_ids_rows):
        self.rows = []
        for row in mag_rows:
            mid = str(row.get("mag_id") or "").strip()
            if not mid:
                continue
            self.rows.append(row)
        # natural-numeric order by the ordinal in the mag_id, then by id
        self.rows.sort(key=lambda r: (natural_key(
            bin_label(str(r.get("mag_id")))), str(r.get("mag_id"))))
        self.labels = build_mag_labels(self.rows)
        self.ids = [str(r.get("mag_id")) for r in self.rows]
        self.id_set = set(self.ids)
        self.by_id = {str(r.get("mag_id")): r for r in self.rows}
        self.identity = parse_identity_manifest(genome_ids_rows, self.id_set)

    def label(self, mag_id: str) -> str:
        return mag_label(self.labels, mag_id)

    def is_mag(self, identifier: str) -> bool:
        return str(identifier) in self.id_set

    @property
    def count(self) -> int:
        return len(self.rows)

    @property
    def screened_mags(self) -> set:
        """MAGs for which FUNCScan was registered, from the identity manifest.

        A `.funcscan` artifact row for a MAG id means the screening stage was
        requested for that MAG, so its absence of records is a confirmed zero
        rather than an unrun analysis. Empty when the manifest is unusable.
        """
        return self.identity.get("funcscan_mags", set())

    @property
    def identity_stats(self) -> dict:
        return self.identity


def read_tsv_headerless(path: Path) -> list[dict]:
    """Read a TSV that has NO header row, returning dicts keyed by position.

    genome_ids.tsv is headerless (col1 = genome_id, col2 = artifact_id). The
    shared read_tsv uses csv.DictReader, which would consume the first data
    row as the header and key every later row by data VALUES — which is why
    the previous build counted zero identity entries and why the catalog
    under-counted the file by one (88 vs 89). Reading positionally fixes both
    without changing the shared reader used elsewhere.
    """
    rows = []
    with path.open(newline="", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.rstrip("\n").split("\t")
            rows.append({"col1": parts[0] if len(parts) > 0 else "",
                         "col2": parts[1] if len(parts) > 1 else "",
                         "n_columns": len(parts)})
    return rows


_ID_HEADER_NAMES = {"genome_id", "mag_id", "bin_id", "genome"}
_ARTIFACT_HEADER_NAMES = {"artifact_id", "artifact", "sequence_id",
                          "genome_file", "file", "path"}


def parse_identity_manifest(genome_ids_rows, mag_id_set) -> dict:
    """Reconcile genome_ids.tsv against the MAG inventory.

    The observed file is HEADERLESS with one row per (genome_id, artifact_id),
    including the community assembly and four artifact rows per MAG. This
    parser reports the shape it actually sees rather than assuming a count:

      raw_rows              data rows (header excluded if one is detected)
      duplicate_rows        exact duplicate data rows
      missing_rows          rows with an empty genome_id or artifact_id
      distinct_genomes      distinct col1 values
      distinct_artifacts    distinct col2 values
      mapped_mags           distinct col1 values that are inventory MAG ids
      unmapped_genomes      distinct col1 values that are not MAG ids
      ambiguous_artifacts   artifact ids claimed by more than one genome id
      funcscan_mags         MAG ids with a '.funcscan' artifact row

    Anything not matching the supported schema is returned as `usable=False`
    with an explicit "schema not recognized" status; a zero is never invented.
    """
    raw = genome_ids_rows or []
    header_detected = False
    if raw:
        first_col1 = str(raw[0].get("col1") or "").strip().lower()
        first_col2 = str(raw[0].get("col2") or "").strip().lower()
        header_detected = (first_col1 in _ID_HEADER_NAMES
                           and first_col2 in _ARTIFACT_HEADER_NAMES)
    data = raw[1:] if header_detected else raw

    pairs = [(str(r.get("col1") or "").strip(),
              str(r.get("col2") or "").strip()) for r in data]
    missing_rows = sum(1 for g, a in pairs if not g or not a)
    valid = [(g, a) for g, a in pairs if g and a]
    col1 = [g for g, _ in valid]
    col2 = [a for _, a in valid]
    distinct_genomes = set(col1)
    distinct_artifacts = set(col2)
    duplicate_rows = len(pairs) - len(set(pairs))

    artifact_owners = {}
    for genome, artifact in valid:
        artifact_owners.setdefault(artifact, set()).add(genome)
    ambiguous_artifacts = sorted(
        artifact for artifact, owners in artifact_owners.items()
        if len(owners) > 1)

    # Supported schema: a two-column genome/artifact mapping with at least one
    # col1 value that is a known MAG id. Headerless is the observed shape; a
    # detected header is tolerated and excluded from the data count.
    usable = bool(valid) and any(g in mag_id_set for g in col1)

    if not usable:
        return {
            "usable": False,
            "raw_rows": len(data),
            "header_detected": header_detected,
            "duplicate_rows": duplicate_rows,
            "missing_rows": missing_rows,
            "distinct_genomes": len(distinct_genomes),
            "distinct_artifacts": len(distinct_artifacts),
            "funcscan_mags": set(),
            "mapped_mags": 0,
            "unmapped_genomes": sorted(distinct_genomes),
            "ambiguous_artifacts": ambiguous_artifacts,
            "schema": "not recognized",
            "coverage": "—",
            "tile_value": "n/a",
            "tile_label": "identity manifest (schema not recognized)",
            "summary": "genome_ids.tsv is present but its schema was not "
                       "recognized; identity counts are not reported.",
            "caption": "genome_ids.tsv present, schema not recognized — no "
                       "identity statistics are asserted.",
        }

    mapped = distinct_genomes & mag_id_set
    unmapped = sorted(distinct_genomes - mag_id_set)
    funcscan = {g for g, a in valid if a.endswith(".funcscan")}
    funcscan &= mag_id_set
    coverage = f"{len(mapped)}/{len(mag_id_set)} MAG ids mapped" if mag_id_set \
        else "—"
    schema = "headerless; col1=genome_id, col2=artifact_id"
    if header_detected:
        schema = "header; col1=genome_id, col2=artifact_id"
    summary = (f"{len(data)} manifest data rows resolve to "
               f"{len(distinct_genomes)} distinct genome ids and "
               f"{len(distinct_artifacts)} distinct artifact ids; "
               f"{len(mapped)} of {len(mag_id_set)} inventory MAGs are mapped")
    if unmapped:
        summary += (f" ({len(unmapped)} non-MAG id(s), e.g. the community "
                    f"assembly)")
    summary += "."
    if duplicate_rows:
        summary += f" {duplicate_rows} exact duplicate row(s) present."
    if missing_rows:
        summary += f" {missing_rows} row(s) have a missing id value."
    if ambiguous_artifacts:
        summary += (f" {len(ambiguous_artifacts)} artifact id(s) are claimed "
                    f"by more than one genome id.")
    return {
        "usable": True,
        "raw_rows": len(data),
        "header_detected": header_detected,
        "duplicate_rows": duplicate_rows,
        "missing_rows": missing_rows,
        "distinct_genomes": len(distinct_genomes),
        "distinct_artifacts": len(distinct_artifacts),
        "funcscan_mags": funcscan,
        "mapped_mags": len(mapped),
        "unmapped_genomes": unmapped,
        "ambiguous_artifacts": ambiguous_artifacts,
        "schema": schema,
        "coverage": coverage,
        "tile_value": len(mapped),
        "tile_label": "MAGs mapped in identity manifest",
        "summary": summary,
        "caption": ("genome_ids.tsv: one row per (genome_id, artifact_id). "
                    "Raw data rows, distinct genome/artifact ids and inventory "
                    "coverage are reported separately; the catalog uses the "
                    "same raw data-row count."),
    }


def atlas_coverage(canonical: Path) -> dict:
    """The single, authoritative atlas-owned input inventory and its counts.

    Both the run overview and the data catalog call this, so their numerator
    and denominator can never drift apart.
    """
    names = [name for name, _section, _source in ATLAS_CATALOG]
    present_names = [n for n in names if (canonical / n).is_file()]
    return {
        "total": len(names),
        "present": len(present_names),
        "present_names": set(present_names),
        "absent_files": [n for n in names if n not in set(present_names)],
    }


def load_rows(canonical: Path, name: str):
    path = canonical / name
    if not path.is_file():
        return None
    return read_tsv(path)


def load_id_table(canonical: Path, name: str, id_columns):
    """Load a table only when it is present, readable and keyed by an id.

    Returns (rows, status), where status is one of:
      available    - file exists with a recognized id header; rows may be empty
      absent       - file is not present
      unrecognized - file exists but no id column could be recognized
      unreadable   - file exists but cannot be decoded/read

    The distinction matters: a header-only file is a real zero, while an
    absent or malformed file is not evidence of zero.
    """
    path = canonical / name
    if not path.is_file():
        return None, "absent"
    try:
        with path.open(encoding="utf-8") as handle:
            header_line = next(
                (line for line in handle
                 if line.strip() and not line.startswith("#")), "")
        header = header_line.rstrip("\n").split("\t") if header_line else []
        if not any(col in header for col in id_columns):
            return None, "unrecognized"
        return read_tsv(path), "available"
    except (OSError, UnicodeDecodeError):
        return None, "unreadable"


def table_row_count(name: str, path: Path):
    """Data-row count for the catalog, using the reader that matches the file.

    genome_ids.tsv is headerless and must not be counted with DictReader (it
    would eat the first data row). The count must match what parse_identity_manifest
    reports as raw data rows (header excluded if detected), so the catalog and
    the overview reconcile by construction.
    """
    try:
        if name == "genome_ids.tsv":
            rows = read_tsv_headerless(path)
            if not rows:
                return 0
            first_col1 = str(rows[0].get("col1") or "").strip().lower()
            first_col2 = str(rows[0].get("col2") or "").strip().lower()
            if (first_col1 in _ID_HEADER_NAMES
                    and first_col2 in _ARTIFACT_HEADER_NAMES):
                return len(rows) - 1
            return len(rows)
        if name.endswith(".tsv"):
            return len(read_tsv(path))
    except (OSError, UnicodeDecodeError):
        return None
    return None


def count_by_mag(rows, manifest: Manifest, id_columns):
    """Count rows per MAG, keyed by the resolved MAG id.

    Rows keyed by the community assembly (a genome_id that is not a MAG id)
    are NOT attributed to a bin: in a MAG-resolved section those rows have no
    MAG to belong to, and silently folding them into a bin would present a
    community total as a per-genome measurement.
    """
    counts = {}
    unmatched = 0
    for row in rows or []:
        key = ""
        for col in id_columns:
            if row.get(col):
                key = str(row[col])
                break
        if key in manifest.id_set:
            counts[key] = counts.get(key, 0) + 1
        else:
            unmatched += 1
    return counts, unmatched


# =============================================================================
# sections
# =============================================================================

def section_head(sec_id, kicker, title):
    return (f'<section id="{sec_id}"><p class="kicker">{html.escape(kicker)}</p>'
            f'<h2>{html.escape(title)}</h2><div class="rule"></div>')


def qcard(kicker, text, evidence):
    """One centred 'Key interpretation' panel per section."""
    return (f'<div class="qcard"><div class="qlabel">{html.escape(kicker)}</div>'
            f'<div class="qtext">{html.escape(text)}</div>'
            f'<div class="qevidence">{html.escape(evidence)}</div></div>')


def status_panel(title, detail, warn=True, sources=()):
    cls = "status warn" if warn else "status"
    src = ""
    if sources:
        src = ("<div class=\"srclist\">" + "".join(
            f'<div><span class="mono">{html.escape(s)}</span></div>'
            for s in sources) + "</div>")
    return (f'<div class="{cls}"><strong>{html.escape(title)}</strong><br>'
            f'{html.escape(detail)}{src}</div>')


class MonoID:
    """A raw identifier rendered as a compact, copyable monospace cell.

    The value is plain data, never markup: render_table escapes it exactly
    once into both the visible text and the title attribute. Callers must not
    embed HTML in the value — that was the defect that showed a literal
    '<span ...>' on the page.
    """

    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value


class Html:
    """Intentional, builder-authored markup (status tags, scoped spans).

    This is the ONLY path by which raw markup reaches the document; data-derived
    text always goes through str/MonoID and is escaped. Kept deliberately
    explicit so a reviewer can see every place markup is trusted.
    """

    __slots__ = ("markup",)

    def __init__(self, markup):
        self.markup = markup


def render_table(headers, rows, caption="", col_classes=None):
    """Render a table from typed cells.

    headers: list of 'Label' or ('Label', 'num').
    rows: list of lists; each cell is one of
      - str  : data-derived text, HTML-escaped exactly once;
      - MonoID(value) : a raw identifier, escaped once into text + title;
      - Html(markup)   : builder-authored markup, inserted verbatim.
    col_classes: per-column ['num', ...] to right-align numeric cells.
    """
    col_classes = col_classes or []
    head_parts = []
    for i, h in enumerate(headers):
        if isinstance(h, tuple):
            label, cls = h
        else:
            label, cls = h, ("num" if i < len(col_classes)
                             and col_classes[i] == "num" else "")
        head_parts.append(f'<th class="{cls or ""}">{html.escape(label)}</th>')
    body = []
    for row in rows:
        cells = []
        for i, cell in enumerate(row):
            cls = "num" if i < len(col_classes) and col_classes[i] == "num" else ""
            if isinstance(cell, MonoID):
                text = html.escape(str(cell.value))
                cells.append(f'<td class="mono" title="{text}">{text}</td>')
            elif isinstance(cell, Html):
                cells.append(f'<td class="{cls}">{cell.markup}</td>')
            else:
                cells.append(f'<td class="{cls}">{html.escape(str(cell))}</td>')
        body.append("<tr>" + "".join(cells) + "</tr>")
    cap = f"<caption>{html.escape(caption)}</caption>" if caption else ""
    return (f'<div class="wrap"><table>{cap}<thead><tr>'
            + "".join(head_parts) + "</tr></thead><tbody>"
            + "".join(body) + "</tbody></table></div>")


def svg_scatter(points, x_label, y_label, width=760, height=380,
                x_thresh=None, y_thresh=None):
    """completeness (x) versus contamination (y) scatter, inlined SVG."""
    if not points:
        return ""
    pad_l, pad_r, pad_t, pad_b = 62, 18, 18, 46
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    # The audit's quality plot must not collapse when contamination is 0 for
    # every bin, so the y-floor is a small non-zero span and the ceiling
    # always clears the threshold line.
    x_min, x_max = 0.0, 100.0
    y_max = max(max(ys) if ys else 0.0, (y_thresh or 0.0), 1.0)
    y_max = y_max * 1.15

    def sx(v):
        return pad_l + (v - x_min) / (x_max - x_min) * plot_w

    def sy(v):
        return pad_t + plot_h - (v / y_max) * plot_h

    parts = [f'<svg viewBox="0 0 {width} {height}" width="100%" '
             f'role="img" preserveAspectRatio="xMidYMid meet">']
    # axes
    parts.append(f'<line class="axis" x1="{pad_l}" y1="{pad_t+plot_h}" '
                 f'x2="{pad_l+plot_w}" y2="{pad_t+plot_h}"/>')
    parts.append(f'<line class="axis" x1="{pad_l}" y1="{pad_t}" '
                 f'x2="{pad_l}" y2="{pad_t+plot_h}"/>')
    # x gridlines/ticks
    for t in range(0, 101, 20):
        x = sx(t)
        parts.append(f'<line class="grid" x1="{x:.1f}" y1="{pad_t}" '
                     f'x2="{x:.1f}" y2="{pad_t+plot_h}"/>')
        parts.append(f'<text class="axislabel" x="{x:.1f}" '
                     f'y="{pad_t+plot_h+16}" text-anchor="middle">{t}</text>')
    # y ticks
    for i in range(0, 5):
        v = y_max * i / 4
        y = sy(v)
        parts.append(f'<line class="grid" x1="{pad_l}" y1="{y:.1f}" '
                     f'x2="{pad_l+plot_w}" y2="{y:.1f}"/>')
        parts.append(f'<text class="axislabel" x="{pad_l-8}" y="{y+4:.1f}" '
                     f'text-anchor="end">{v:.1f}</text>')
    # thresholds (annotation only — no filtering is applied)
    if x_thresh is not None:
        x = sx(x_thresh)
        parts.append(f'<line class="thresh" x1="{x:.1f}" y1="{pad_t}" '
                     f'x2="{x:.1f}" y2="{pad_t+plot_h}"/>')
    if y_thresh is not None:
        y = sy(y_thresh)
        parts.append(f'<line class="thresh" x1="{pad_l}" y1="{y:.1f}" '
                     f'x2="{pad_l+plot_w}" y2="{y:.1f}"/>')
    # points
    for xv, yv, label, hi in points:
        cls = "point hi" if hi else "point"
        parts.append(f'<circle class="{cls}" cx="{sx(xv):.1f}" '
                     f'cy="{sy(yv):.1f}" r="4"><title>{html.escape(label)}: '
                     f'completeness {xv:.2f}%, contamination {yv:.2f}%</title>'
                     f'</circle>')
    parts.append(f'<text class="axislabel" x="{pad_l+plot_w/2:.1f}" '
                 f'y="{height-6}" text-anchor="middle">{html.escape(x_label)}</text>')
    parts.append(f'<text class="axislabel" transform="translate(14,{pad_t+plot_h/2:.1f}) '
                 f'rotate(-90)" text-anchor="middle">{html.escape(y_label)}</text>')
    parts.append('</svg>')
    return "".join(parts)


def svg_bars(items, width=760, bar_h=22, label_w=140, value_pad=54):
    """Horizontal bar chart. items: list of (label, value)."""
    if not items:
        return ""
    n = len(items)
    height = n * bar_h + 12
    plot_w = width - label_w - value_pad
    vmax = max((v for _, v in items), default=1) or 1
    parts = [f'<svg viewBox="0 0 {width} {height}" width="100%" role="img">']
    for i, (label, value) in enumerate(items):
        y = i * bar_h + 6
        w = (value / vmax) * plot_w if vmax else 0
        parts.append(f'<text class="axislabel" x="{label_w-8}" y="{y+bar_h*0.62:.1f}" '
                     f'text-anchor="end">{html.escape(str(label))}</text>')
        parts.append(f'<rect class="bar" x="{label_w}" y="{y}" '
                     f'width="{w:.1f}" height="{bar_h-6}" rx="3"/>')
        parts.append(f'<text class="axislabel" x="{label_w+w+6:.1f}" '
                     f'y="{y+bar_h*0.62:.1f}">{value:,}</text>')
    parts.append('</svg>')
    return "".join(parts)


# --- section builders -------------------------------------------------------

def resolve_run_id(provenance, fallback):
    """One run identity for the report, the manifest and the CLI fallback.

    provenance.yml is authoritative: the pipeline writes the same run id into
    every canonical table. The CLI value is only a fallback for direct builds
    with no provenance. Resolving here prevents the header and the source
    manifest from reporting different identities for the same artifact.
    """
    run = (provenance or {}).get("run", {})
    return str(run.get("run_id_short") or run.get("run_id")
               or fallback or "unknown")


def sec_overview(manifest, provenance, coverage, validation, run_id):
    """1. Run overview and provenance.

    Coverage comes from the one shared inventory (see atlas_coverage), so the
    overview and the data catalog cannot disagree on the denominator.
    """
    run = (provenance or {}).get("run", {})
    dbs = (provenance or {}).get("databases", {})
    universe = manifest.count
    idstats = manifest.identity_stats
    out = [section_head("overview", "Section 1", "Run overview and provenance")]
    out.append(qcard(
        "Key interpretation",
        f"This run resolves {universe} MAG{'s' if universe != 1 else ''} into "
        f"the analysis universe; every per-genome figure below is measured "
        f"against that set.",
        f"Analysis universe = distinct MAGs in mag_table.tsv ({universe}). "
        f"Identity manifest: {idstats['summary']} "
        f"Canonical contract gate: {'PASS' if validation else 'not recorded'}."))
    tiles = [
        (universe, "MAGs (analysis universe)"),
        (idstats["tile_value"], idstats["tile_label"]),
        (f"{coverage['present']}/{coverage['total']}", "canonical inputs present"),
        (validation and "PASS" or "—", "contract gate"),
    ]
    out.append('<div class="tiles">' + "".join(
        f'<div class="tile"><div class="v">{html.escape(str(v))}</div>'
        f'<div class="l">{html.escape(l)}</div></div>' for v, l in tiles)
        + "</div>")
    rows = [
        ["Run id", str(run_id)],
        ["Pipeline version", str(run.get("pipeline_version", "—"))],
        ["Nextflow version", str(run.get("nextflow_version", "—"))],
        ["Container engine", str(run.get("container_engine", "—"))],
        ["Started at", str(run.get("started_at", "—"))],
        ["Contract gate", ("PASS" if validation else "not recorded")],
    ]
    out.append(render_table(["Field", "Value"], rows,
                            caption="Run metadata (provenance.yml)"))
    # Identity manifest reconciliation — the counts the audit found ambiguous.
    id_rows = [
        ["Distinct MAG identities mapped", str(idstats["mapped_mags"])],
        ["Raw manifest data rows", idstats["raw_rows"]],
        ["Distinct genome_id values", idstats["distinct_genomes"]],
        ["Distinct artifact identities", idstats["distinct_artifacts"]],
        ["Exact duplicate rows", str(idstats.get("duplicate_rows", 0))],
        ["Rows with a missing id value", str(idstats.get("missing_rows", 0))],
        ["Ambiguous artifact ids", str(len(idstats.get(
            "ambiguous_artifacts", [])))],
        ["Unmapped genome_id values", ", ".join(
            idstats.get("unmapped_genomes", [])) or "none"],
        ["Schema", idstats["schema"]],
        ["Mapping coverage", idstats["coverage"]],
    ]
    out.append(render_table(
        ["Identity manifest (genome_ids.tsv)", "Value"],
        [[a, b] for a, b in id_rows],
        caption=idstats["caption"]))
    if dbs:
        db_rows = [[name,
                    str(info.get("status", "—")),
                    (str(info.get("fingerprint", ""))[:16] + "…")
                    if info.get("fingerprint") else "—"]
                   for name, info in sorted(dbs.items())]
        out.append(render_table(["Database", "Status", "Fingerprint"],
                                db_rows,
                                caption="Reference databases (fingerprinted "
                                        "when present)"))
    out.append("</section>")
    return "".join(out)


def sec_mag_inventory(manifest):
    """2. MAG inventory and quality, keyed by Bin n."""
    out = [section_head("mag", "Section 2", "MAG inventory and quality")]
    if manifest.count == 0:
        out.append(status_panel(
            "No MAGs in this run",
            "mag_table.tsv is absent or empty, so there is no bin inventory "
            "to show. This is not a count of zero genomes.",
            sources=["mag_table.tsv (absent/empty)"]))
        out.append("</section>")
        return "".join(out)
    qc_pass = sum(1 for r in manifest.rows
                  if str(r.get("mag_qc_status", "")).upper() in
                  ("PASS", "PASSED", "OK"))
    comp_vals = [to_number(r.get("completeness")) for r in manifest.rows]
    comp_vals = [v for v in comp_vals if isinstance(v, (int, float))]
    mean_comp = sum(comp_vals) / len(comp_vals) if comp_vals else None
    out.append(qcard(
        "Key interpretation",
        f"{manifest.count} MAGs were recovered; "
        f"{(f'mean completeness {mean_comp:.1f}%' if mean_comp is not None else 'completeness not reported')}"
        + (f", {qc_pass} pass the bin QC gate." if qc_pass else "."),
        "Completeness/contamination are MAG-level CheckM2 values carried from "
        "mag_table.tsv; no filtering is applied by this report."))
    rows = []
    for r in manifest.rows:
        mid = str(r.get("mag_id"))
        tax = _validated_taxonomy(r)
        label = manifest.label(mid)
        status = str(r.get("mag_qc_status") or r.get("binqc_status") or "—")
        st_cls = ("ok" if status.upper() in ("PASS", "PASSED", "OK")
                  else "warn" if status not in ("", "—") else "absent")
        rows.append([
            label,
            MonoID(mid),
            str(r.get("binner") or "—"),
            str(r.get("assembler") or "—"),
            fmt(to_number(r.get("completeness"))),
            fmt(to_number(r.get("contamination"))),
            Html(f'<span class="tag {st_cls}">{html.escape(status)}</span>'),
            tax if tax else Html('<span class="tag absent">not produced</span>'),
        ])
    out.append(render_table(
        [("Bin", None), ("MAG id", None), ("Binner", None), ("Assembler", None),
         ("Completeness %", "num"), ("Contamination %", "num"),
         ("QC status", None), ("Taxonomy", None)],
        rows,
        caption=f"All {manifest.count} recovered MAGs, natural-numeric order. "
                "The raw MAG id is retained beside the Bin label for traceability.",
        col_classes=["", "", "", "", "num", "num", "", ""]))
    out.append("</section>")
    return "".join(out)


def sec_genome_quality(manifest):
    """3. Genome-quality visualization (completeness vs contamination).

    Point classes are derived from the stated thresholds (meets both ->
    neutral; misses either -> highlighted), never from a hard-coded Bin list.
    The thresholds annotate; they filter nothing, and this is explicitly NOT a
    MIMAG quality designation — only two metrics are in scope here.
    """
    out = [section_head("genome_quality", "Section 3",
                        "Genome-quality visualization")]
    pts = []
    meeting = 0
    for r in manifest.rows:
        comp = to_number(r.get("completeness"))
        cont = to_number(r.get("contamination"))
        if isinstance(comp, (int, float)) and isinstance(cont, (int, float)):
            mid = str(r.get("mag_id"))
            meets = (comp >= COMPLETENESS_THRESHOLD
                     and cont <= CONTAMINATION_THRESHOLD)
            if meets:
                meeting += 1
            # hi (highlighted) == misses at least one threshold
            pts.append((float(comp), float(cont), manifest.label(mid), not meets))
    if not pts:
        out.append(status_panel(
            "Quality metrics unavailable",
            "mag_table.tsv has no numeric completeness/contamination columns, "
            "so no quality figure can be drawn honestly.",
            sources=["mag_table.tsv.completeness / contamination"]))
        out.append("</section>")
        return "".join(out)
    out.append(qcard(
        "Key interpretation",
        f"{meeting} of {len(pts)} MAGs meet both reference thresholds "
        f"(≥{COMPLETENESS_THRESHOLD:.0f}% completeness and "
        f"≤{CONTAMINATION_THRESHOLD:.0f}% contamination).",
        "Axes are CheckM2 completeness and contamination from mag_table.tsv, "
        "shown for all MAGs. The dashed lines are reference thresholds, not "
        "filters, and this plot is not a MIMAG quality designation (only these "
        "two metrics are in scope)."))
    svg = svg_scatter(pts, "Completeness (%)", "Contamination (%)",
                      x_thresh=COMPLETENESS_THRESHOLD,
                      y_thresh=CONTAMINATION_THRESHOLD)
    legend = (
        '<ul class="legend">'
        f'<li><span class="dot dot-meet"></span> meets both thresholds '
        f'(≥{COMPLETENESS_THRESHOLD:.0f}% completeness, '
        f'≤{CONTAMINATION_THRESHOLD:.0f}% contamination) — {meeting}</li>'
        f'<li><span class="dot dot-miss"></span> misses ≥1 threshold — '
        f'{len(pts) - meeting}</li>'
        f'<li><span class="dot dot-line"></span> dashed line: reference '
        f'threshold (not a filter)</li>'
        '</ul>')
    out.append(f'<figure class="figure">{svg}'
               f'<figcaption>Completeness vs contamination for all '
               f'{len(pts)} MAGs. Dashed lines mark '
               f'{COMPLETENESS_THRESHOLD:.0f}% completeness and '
               f'{CONTAMINATION_THRESHOLD:.0f}% contamination (reference only, '
               f'not a filter).</figcaption>{legend}</figure>')
    out.append("</section>")
    return "".join(out)


def sec_gene_protein(manifest, gene_rows, protein_rows, proteome_rows, pi_rows,
                     gene_status="available", protein_status="available"):
    """4. Gene and protein inventory, per MAG.

    Gene and protein availability are independent. A table that is absent,
    malformed or unreadable is never converted to 0; only a readable table
    with a recognized id header can establish a real zero.
    """
    out = [section_head("gene_protein", "Section 4",
                        "Gene and protein inventory")]
    gene_available = gene_status == "available"
    protein_available = protein_status == "available"
    gene_counts, gene_unmatched = count_by_mag(
        gene_rows, manifest, ("genome_id", "sample_id"))
    protein_counts, prot_unmatched = count_by_mag(
        protein_rows, manifest, ("genome_id", "sample_id"))
    proteome = {}
    for r in proteome_rows or []:
        key = str(r.get("genome_id") or r.get("mag_id") or "")
        if key in manifest.id_set:
            proteome[key] = r
    if not gene_available and not protein_available:
        out.append(status_panel(
            "Gene/protein tables unavailable",
            "Neither gene_table.tsv nor protein_table.tsv is available with a "
            "recognized id header, so per-MAG gene and protein counts cannot "
            "be shown and are not reported as zero.",
            sources=[f"gene_table.tsv ({gene_status})",
                     f"protein_table.tsv ({protein_status})"]))
        out.append("</section>")
        return "".join(out)
    total_genes = sum(gene_counts.values()) if gene_available else None
    total_prot = sum(protein_counts.values()) if protein_available else None

    def count_phrase(n, singular, plural):
        return f"{n:,} {singular if n == 1 else plural}"

    phrases = []
    if gene_available:
        phrases.append(count_phrase(total_genes, "predicted gene",
                                    "predicted genes"))
    if protein_available:
        phrases.append(count_phrase(total_prot, "protein", "proteins"))
    unavailable = []
    if not gene_available:
        unavailable.append(f"gene_table.tsv ({gene_status})")
    if not protein_available:
        unavailable.append(f"protein_table.tsv ({protein_status})")
    interpretation = (f"{' and '.join(phrases)} are attributed to the "
                      f"{manifest.count} MAGs.")
    if unavailable:
        interpretation += (f" {' and '.join(unavailable)} is not available "
                           f"and is not reported as zero.")
    unmatched_bits = []
    if gene_available and gene_unmatched:
        unmatched_bits.append(f"{gene_unmatched} gene row(s)")
    if protein_available and prot_unmatched:
        unmatched_bits.append(f"{prot_unmatched} protein row(s)")
    if unmatched_bits:
        evidence = (f"{' and '.join(unmatched_bits)} map to no MAG id and are "
                    f"therefore excluded from this MAG-resolved view (they "
                    f"belong to the community assembly).")
    elif gene_available and protein_available:
        evidence = "Every gene and protein row maps to a MAG id."
    else:
        evidence = ("Available tables are counted independently; an "
                    "unavailable table is excluded rather than counted as "
                    "zero.")
    out.append(qcard("Key interpretation", interpretation, evidence))

    def count_cell(count, available):
        if not available:
            return Html('<span class="tag absent">not available</span>')
        # A readable table with no row for a MAG establishes a real zero.
        return fmt(0 if count is None else count)

    rows = []
    bars = []
    for mid in manifest.ids:
        g = gene_counts.get(mid)
        p = protein_counts.get(mid)
        pm = proteome.get(mid, {})
        rows.append([
            manifest.label(mid),
            MonoID(mid),
            count_cell(g, gene_available), count_cell(p, protein_available),
            fmt(to_number(pm.get("median_pI"))),
            fmt(to_number(pm.get("n_residues"))),
        ])
        if gene_available and isinstance(g, int):
            bars.append((manifest.label(mid), g))
    out.append(render_table(
        [("Bin", None), ("MAG id", None), ("Genes", "num"), ("Proteins", "num"),
         ("Median pI", "num"), ("Residues", "num")],
        rows,
        caption="Per-MAG gene, protein and proteome summary from the current "
                "canonical tables.",
        col_classes=["", "", "num", "num", "num", "num"]))
    if bars:
        bars.sort(key=lambda t: natural_key(t[0]))
        svg = svg_bars(bars)
        out.append(f'<figure class="figure">{svg}'
                   f'<figcaption>Predicted protein count per MAG '
                   f'(natural-numeric Bin order).</figcaption></figure>')
    if pi_rows is not None:
        out.append('<p class="tag">Binned proteome pI profile available '
                   f'({len(pi_rows)} genome × pI-bin rows, source '
                   '<span class="mono">proteome_pi_profile.tsv</span>). The '
                   'per-protein isoelectric points are in '
                   '<span class="mono">protein_table.tsv</span>; the per-genome '
                   'summary is in <span class="mono">proteome_table.tsv</span>. '
                   'These canonical tables are published with the run, not '
                   'embedded in this HTML.</p>')
    out.append("</section>")
    return "".join(out)


def sec_taxonomy(manifest, tax_rows):
    """5. Taxonomy — only when a valid source exists."""
    out = [section_head("taxonomy", "Section 5", "Taxonomy")]
    validated = []
    if tax_rows is not None:
        for r in tax_rows:
            gid = str(r.get("genome_id") or r.get("mag_id") or "")
            if gid in manifest.id_set:
                cls = str(r.get("classification") or "").strip()
                status = str(r.get("taxonomy_status") or "").upper()
                if cls and status not in ("SKIPPED", "FAILED", "UNEXECUTED"):
                    validated.append((gid, cls))
    if not validated:
        out.append(status_panel(
            "Taxonomy not produced in this run",
            "No validated classification was available: taxonomy_table.tsv is "
            "absent (the GTDB-Tk stage did not run). MAGs are identified by "
            "their Bin label only; no taxon is implied.",
            sources=["taxonomy_table.tsv (absent)"]))
        out.append(qcard(
            "Key interpretation",
            "Taxonomic assignment is unavailable for this run.",
            "Reported honestly rather than filled with an inferred lineage."))
        out.append("</section>")
        return "".join(out)
    out.append(qcard(
        "Key interpretation",
        f"{len(validated)} of {manifest.count} MAGs carry a validated "
        f"classification.",
        "Classifications are carried verbatim from taxonomy_table.tsv."))
    rows = [[manifest.label(g), cls]
            for g, cls in sorted(validated, key=lambda t: natural_key(t[0]))]
    out.append(render_table([("Bin", None), ("Classification", None)], rows,
                            caption="Validated taxonomy per MAG.",
                            col_classes=["", ""]))
    out.append("</section>")
    return "".join(out)


SCREENING_FILES = (("AMP", "amp_table.tsv"),
                   ("ARG", "arg_table.tsv"),
                   ("BGC", "bgc_table.tsv"))


def read_screening_output(canonical: Path, name: str) -> dict:
    """Classify one screening output as available / absent / unrecognized.

    A present file with a recognizable genome/mag id header is AVAILABLE even
    when it has zero data rows: a valid empty output means confirmed zero
    detections. A missing file, an empty file, or a file whose header has no
    identity column is NOT AVAILABLE — never zero.
    """
    path = canonical / name
    if not path.is_file():
        return {"status": "absent", "rows": None, "path": path}
    try:
        with path.open(newline="", encoding="utf-8") as handle:
            first = handle.readline().strip()
    except (OSError, UnicodeDecodeError):
        return {"status": "unreadable", "rows": None, "path": path}
    if not first:
        return {"status": "unrecognized", "rows": None, "path": path}
    header = [field.strip() for field in first.split("\t")]
    if not any(field in ("genome_id", "mag_id") for field in header):
        return {"status": "unrecognized", "rows": None, "path": path}
    try:
        rows = read_tsv(path)
    except (OSError, UnicodeDecodeError):
        return {"status": "unreadable", "rows": None, "path": path}
    return {"status": "available", "rows": rows, "path": path}


def _unavailable_cell(metric: str, status: str) -> Html:
    detail = ("output file absent" if status == "absent"
              else "output schema not recognized" if status == "unrecognized"
              else "output unreadable")
    return Html(f'<span class="tag absent" title="{html.escape(metric)} '
                f'{html.escape(detail)}">not available</span>')


def sec_screening(manifest, screening_outputs, screened_mags):
    """6. Functional screening — per-Bin AMP/ARG/BGC counts for every MAG.

    Absence semantics are explicit and independently evaluated per metric:

      * A metric is AVAILABLE only when its file exists with a recognizable
        identity header. An available file with no row for a screened MAG is a
        CONFIRMED ZERO detection and is shown/plotted as 0.
      * An ABSENT or unrecognized metric output is NOT AVAILABLE, not zero.
      * `screened_mags` (MAGs with a `.funcscan` artifact in genome_ids.tsv)
        establish per-MAG coverage. A MAG outside that set is NOT AVAILABLE.
      * If coverage cannot be established at all, no absence is interpreted as
        zero: the chart is explicitly filtered to MAGs with records, and the
        omitted count and reason are stated.

    Bars are FEATURE RECORDS (table rows), the same unit as the table; when a
    metric is unavailable its records are excluded and the caption says so.
    """
    out = [section_head("screening", "Section 6", "Functional screening")]
    metrics = [label for label, _ in SCREENING_FILES]
    counts = {}
    unmatched = {}
    available = {}
    status_by_metric = {}
    for label, filename in SCREENING_FILES:
        output = screening_outputs.get(label, {"status": "absent", "rows": None})
        status_by_metric[label] = output.get("status", "absent")
        is_available = output.get("status") == "available"
        available[label] = is_available
        if is_available:
            c, u = count_by_mag(output.get("rows") or [], manifest,
                                ("genome_id", "mag_id"))
        else:
            c, u = {}, 0
        counts[label] = c
        unmatched[label] = u
    available_labels = [m for m in metrics if available[m]]
    unavailable_labels = [m for m in metrics if not available[m]]
    source_names = [filename for _, filename in SCREENING_FILES]

    if not available_labels:
        out.append(status_panel(
            "Functional screening output unavailable",
            "None of amp_table.tsv, arg_table.tsv or bgc_table.tsv is present "
            "with a recognized schema, so screening results cannot be "
            "reported. This is not a zero-detection result.",
            sources=source_names))
        out.append("</section>")
        return "".join(out)

    coverage_known = bool(screened_mags)
    if coverage_known:
        covered = [m for m in manifest.ids if m in screened_mags]
        uncovered = [m for m in manifest.ids if m not in screened_mags]
    else:
        covered = list(manifest.ids)
        uncovered = []

    totals = {m: sum(counts[m].values()) for m in available_labels}
    unmatched_total = sum(unmatched.values())
    if coverage_known:
        detected = sum(1 for m in covered
                       if any(counts[k].get(m) for k in available_labels))
        zero = len(covered) - detected
    else:
        detected = len([m for m in manifest.ids
                        if any(counts[k].get(m) for k in available_labels)])
        zero = None

    total_text = ", ".join(f"{totals[m]:,} {m}" for m in available_labels)
    if coverage_known:
        text = (f"{total_text} feature records across {len(covered)} screened "
                f"MAGs")
        if unavailable_labels:
            text += (f"; {zero} showed no hits in the available "
                     f"output(s), but {', '.join(unavailable_labels)} output "
                     f"is unavailable so a confirmed zero is not asserted for "
                     f"those metrics")
        else:
            text += (f"; {zero} screened MAG(s) returned no hits (a confirmed "
                     f"zero, shown as 0)")
    else:
        text = (f"{total_text} feature records across {detected} MAG(s) with "
                f"records; screening coverage could not be established from "
                f"genome_ids.tsv, so absent records are UNKNOWN, not zero")
    out.append(qcard(
        "Key interpretation",
        text + ".",
        ("Bars count FEATURE RECORDS (table rows) per Bin. "
         "Detailed CAZyme/sulfatase/CGC context belongs to the CAZyme report.")
        + (f" Unavailable outputs: {', '.join(unavailable_labels)}."
           if unavailable_labels else "")
        + (f" {unmatched_total} record(s) map to no MAG id and are excluded."
           if unmatched_total else "")))

    rows = []
    bars = []
    for mid in manifest.ids:
        cells = [manifest.label(mid), MonoID(mid)]
        values = {}
        for metric in metrics:
            if not available[metric]:
                cells.append(_unavailable_cell(metric,
                                               status_by_metric[metric]))
                continue
            if coverage_known and mid not in screened_mags:
                cells.append(Html('<span class="tag absent" '
                                  'title="screening did not cover this MAG">'
                                  'not available</span>'))
                continue
            if not coverage_known and mid not in counts[metric]:
                cells.append(Html('<span class="tag absent" '
                                  'title="screening coverage unknown">'
                                  'unknown</span>'))
                continue
            value = counts[metric].get(mid, 0)
            values[metric] = value
            cells.append(fmt(value))
        rows.append(cells)
        if coverage_known and mid in screened_mags:
            bars.append((manifest.label(mid), sum(values.values())))
        elif not coverage_known and sum(values.values()) > 0:
            bars.append((manifest.label(mid), sum(values.values())))

    if coverage_known:
        table_caption = ("Per-MAG functional screening feature counts. A "
                         "screened MAG with no record is a confirmed zero "
                         "(FUNCScan state NO_HITS); 'not available' means "
                         "screening did not cover that MAG or the metric "
                         "output was unavailable.")
    else:
        table_caption = ("Per-MAG functional screening feature counts. "
                         "Coverage could not be established from "
                         "genome_ids.tsv: 'unknown' means the MAG has no "
                         "record and absence cannot be interpreted as zero.")
    out.append(render_table(
        [("Bin", None), ("MAG id", None), ("AMP", "num"), ("ARG", "num"),
         ("BGC", "num")],
        rows,
        caption=table_caption,
        col_classes=["", "", "num", "num", "num"]))
    if bars:
        bars.sort(key=lambda t: natural_key(t[0]))
        svg = svg_bars(bars)
        if coverage_known:
            caption = (f"Total {'+'.join(available_labels)} feature records per "
                       f"screened MAG ({len(bars)} of {manifest.count} MAGs; "
                       f"{zero} are confirmed zeros).")
            if unavailable_labels:
                caption += (f" {', '.join(unavailable_labels)} output is "
                            f"unavailable and is excluded from the bars, so "
                            f"these totals are partial.")
            if uncovered:
                caption += (f" {len(uncovered)} MAG(s) not covered by screening "
                            f"are omitted from the chart and marked 'not "
                            f"available' in the table.")
        else:
            omitted = manifest.count - len(bars)
            caption = (f"Filtered chart: {len(bars)} of {manifest.count} MAGs "
                       f"have at least one feature record; {omitted} MAG(s) "
                       f"are omitted because screening coverage could not be "
                       f"established (no .funcscan entries in genome_ids.tsv), "
                       f"so their absence is unknown, not zero.")
        out.append(f'<figure class="figure">{svg}'
                   f'<figcaption>{html.escape(caption)}</figcaption></figure>')
    out.append("</section>")
    return "".join(out)


def _comparative_pair(row):
    """Canonical pair keys first, then the legacy aliases.

    The canonical comparative contract is (genome_i, genome_j); older/other
    fixtures may use genome_id/query and mag_id/reference/subject. Read both
    without assuming one shape.
    """
    a = (row.get("genome_i") or row.get("genome_id")
         or row.get("query") or "")
    b = (row.get("genome_j") or row.get("mag_id")
         or row.get("reference") or row.get("subject") or "")
    return str(a).strip(), str(b).strip()


def sec_comparative(manifest, mash_rows, fastani_rows, summary):
    """7. Comparative genomics — only when real multi-genome pairs exist."""
    out = [section_head("comparative", "Section 7", "Comparative genomics")]
    pairs = []
    seen = set()
    for tool, rows in (("Mash", mash_rows), ("FastANI", fastani_rows)):
        for r in rows or []:
            a, b = _comparative_pair(r)
            if not a or not b or a == b:
                continue
            if a not in manifest.id_set or b not in manifest.id_set:
                continue
            # The canonical tables contain ordered pairs, so a complete
            # multi-genome run carries both A->B and B->A. Report each
            # unordered pair once per tool, keeping the first row's
            # orientation and values rather than reversing or duplicating it.
            key = (tool, frozenset((a, b)))
            if key in seen:
                continue
            seen.add(key)
            pairs.append((tool, a, b, r))
    n_genomes = 0
    if isinstance(summary, dict):
        try:
            n_genomes = int(summary.get("n_genomes") or 0)
        except (TypeError, ValueError):
            n_genomes = 0
    distinct = {a for _, a, _, _ in pairs} | {b for _, _, b, _ in pairs}
    if len(distinct) < 2:
        out.append(status_panel(
            "Genome-level comparison not available from this run",
            "Fewer than two distinct MAGs have pairwise results, so no "
            "genome-level comparison table or figure is shown. (A single "
            "self-comparison is not a comparative-genomics result.)",
            sources=["mash_table.tsv", "fastani_table.tsv",
                     "comparative_summary.json"]))
        out.append(qcard(
            "Key interpretation",
            "Comparative genomics could not be reported: the comparison stage "
            "covered fewer than two distinct genomes here.",
            f"Distinct MAGs with pairwise data: {len(distinct)}"
            + (f"; summary n_genomes={n_genomes}" if n_genomes else "") + "."))
        out.append("</section>")
        return "".join(out)
    out.append(qcard(
        "Key interpretation",
        f"{len(pairs)} pairwise comparison(s) across {len(distinct)} MAGs.",
        "Distances are carried verbatim from Mash/FastANI."))
    rows = []
    for tool, a, b, r in pairs:
        dist = to_number(r.get("distance") or r.get("mash_distance")
                         or r.get("ani") or r.get("fastani"))
        rows.append([tool, manifest.label(a), manifest.label(b), fmt(dist)])
    out.append(render_table(
        [("Tool", None), ("Genome A", None), ("Genome B", None), ("Value", "num")],
        rows, caption="Pairwise genome comparison.", col_classes=["", "", "", "num"]))
    out.append("</section>")
    return "".join(out)


def sec_catalog(manifest, canonical, coverage, cazyme_link):
    """8. Data coverage and companion reports.

    Uses the SAME coverage object as the overview, so the two sections cannot
    report different numerators or denominators for the atlas-owned set.
    """
    out = [section_head("catalog", "Section 8",
                        "Data coverage and companion reports")]
    total = coverage["total"]
    present = coverage["present"]
    absent = coverage["absent_files"]
    out.append(qcard(
        "Key interpretation",
        f"{present} of {total} atlas-owned canonical files are present in this "
        f"run; {len(absent)} are absent and are stated as such rather than "
        f"counted as zero.",
        "The same coverage figure (present/total over the atlas-owned set) is "
        "reported here and in the run overview."))
    rows = []
    for name, section, source in ATLAS_CATALOG:
        path = canonical / name
        is_present = name in coverage["present_names"]
        count = "—"
        if is_present and path.is_file() and name.endswith(".tsv"):
            n_rows = table_row_count(name, path)
            if n_rows is not None:
                count = fmt(n_rows)
        status = Html('<span class="tag ok">present</span>') if is_present \
            else Html('<span class="tag absent">absent</span>')
        rows.append([MonoID(name), section, source, count, status])
    out.append(render_table(
        ["Canonical file", "Atlas section", "Source", "Rows", "Status"],
        rows,
        caption=f"The atlas-owned canonical set ({total} files): "
                f"{present} present / {len(absent)} absent. Row counts are read "
                "from the files at build time.",
        col_classes=["", "", "", "num", ""]))
    out.append('<p class="tag">The CAZyme, sulfatase, substrate and CGC tables '
               'are owned by the CAZyme report and are intentionally not '
               're-published here:</p>')
    out.append('<div class="wrap"><ul class="srclist">' + "".join(
        f'<li><span class="mono">{html.escape(n)}</span></li>'
        for n in CAZYME_OWNED) + "</ul></div>")
    # companion links — only when the target file actually exists
    out.append('<h3>Companion reports</h3>')
    links = []
    if cazyme_link:
        links.append(f'<li><a href="{html.escape(cazyme_link)}">CAZyme &amp; '
                     f'carbohydrate report</a> — CAZyme/sulfatase/substrate/CGC '
                     f'analyses.</li>')
    else:
        links.append('<li><span class="tag absent">CAZyme report not found '
                     'beside this atlas — link omitted.</span></li>')
    out.append('<ul class="srclist">' + "".join(links) + "</ul>")
    out.append("</section>")
    return "".join(out)


# =============================================================================
# document
# =============================================================================

def validate_companion_link(link):
    """Accept only a relative, machine-independent companion-report link."""
    if not link:
        return None
    text = str(link).strip()
    if not text:
        return None
    path = Path(text)
    if path.is_absolute() or "://" in text:
        raise ValueError(
            f"companion report link must be relative, got: {text!r}")
    return str(path)


def find_cazyme_link(outdir: Path, explicit_link=None):
    """Relative link to the CAZyme report IF it exists beside the atlas.

    Direct builds can discover a sibling report in the output directory. The
    Nextflow process cannot: it renders in a task work directory before the
    report is published, so it stages the companion file and passes the final
    relative publish path explicitly. An explicit link still requires the
    staged file to exist; otherwise no link is emitted.
    """
    if explicit_link:
        link = validate_companion_link(explicit_link)
        if (outdir / "companion" / "cazyme_report.html").is_file():
            return link
        return None
    candidates = [
        Path("../report/cazyme_report.html"),
        Path("cazyme_report.html"),
        Path("../cazyme_report/cazyme_report.html"),
    ]
    for rel in candidates:
        if (outdir / rel).resolve().is_file():
            return str(rel)
    return None


def build_html(canonical: Path, outdir: Path, run_id: str,
               cazyme_report_link=None) -> tuple[str, dict]:
    provenance = read_provenance(canonical / "provenance.yml")
    resolved_run_id = resolve_run_id(provenance, run_id)
    mag_rows = load_rows(canonical, "mag_table.tsv") or []
    # genome_ids.tsv is HEADERLESS (col1=genome_id, col2=artifact_id); read it
    # positionally so the first data row is not eaten as a header.
    genome_ids_path = canonical / "genome_ids.tsv"
    genome_ids_rows = read_tsv_headerless(genome_ids_path) \
        if genome_ids_path.is_file() else []
    manifest = Manifest(mag_rows, genome_ids_rows)

    coverage = atlas_coverage(canonical)

    gene_rows, gene_status = load_id_table(
        canonical, "gene_table.tsv", ("genome_id", "sample_id"))
    protein_rows, protein_status = load_id_table(
        canonical, "protein_table.tsv", ("genome_id", "sample_id"))
    proteome_rows = load_rows(canonical, "proteome_table.tsv")
    pi_rows = load_rows(canonical, "proteome_pi_profile.tsv")
    tax_rows = load_rows(canonical, "taxonomy_table.tsv")
    screening_outputs = {
        label: read_screening_output(canonical, filename)
        for label, filename in SCREENING_FILES
    }
    mash_rows = load_rows(canonical, "mash_table.tsv")
    fastani_rows = load_rows(canonical, "fastani_table.tsv")
    summary = None
    summary_path = canonical / "comparative_summary.json"
    if summary_path.is_file():
        try:
            summary = json.loads(summary_path.read_text())
        except (ValueError, OSError):
            summary = None
    validation = (canonical / "validation_passed.txt").is_file()

    cazyme_link = find_cazyme_link(outdir, cazyme_report_link)

    body = [
        sec_overview(manifest, provenance, coverage, validation,
                     resolved_run_id),
        sec_mag_inventory(manifest),
        sec_genome_quality(manifest),
        sec_gene_protein(manifest, gene_rows, protein_rows, proteome_rows,
                         pi_rows, gene_status, protein_status),
        sec_taxonomy(manifest, tax_rows),
        sec_screening(manifest, screening_outputs, manifest.screened_mags),
        sec_comparative(manifest, mash_rows, fastani_rows, summary),
        sec_catalog(manifest, canonical, coverage, cazyme_link),
    ]

    # source manifest (hashes) — the stale-data guard, embedded + sidecar
    sources = {}
    for name in SOURCE_FILES:
        path = canonical / name
        if path.is_file():
            sources[name] = {"sha256": sha256_of(path),
                             "bytes": path.stat().st_size}
    source_manifest = {
        "atlas_version": VERSION,
        "run_id": resolved_run_id,
        "rendered_at_utc": datetime.now(timezone.utc).isoformat(
            timespec="seconds"),
        "mag_count": manifest.count,
        "sources": sources,
    }

    toc = [
        ("overview", "1 · Overview &amp; provenance"),
        ("mag", "2 · MAG inventory"),
        ("genome_quality", "3 · Genome quality"),
        ("gene_protein", "4 · Genes &amp; proteins"),
        ("taxonomy", "5 · Taxonomy"),
        ("screening", "6 · Functional screening"),
        ("comparative", "7 · Comparative"),
        ("catalog", "8 · Data coverage"),
    ]
    nav = "".join(f'<a href="#{i}">{t}</a>' for i, t in toc)

    header = (
        '<header class="masthead">'
        '<h1>ArcheaFlow Genomic Atlas</h1>'
        '<p>Genome, MAG, quality and functional-screening evidence over the '
        'canonical tables. CAZyme/sulfatase/substrate/CGC analyses are reported '
        'separately by the CAZyme report.</p>'
        f'<p class="runline">Run {html.escape(resolved_run_id)} · '
        f'{manifest.count} MAGs · atlas v{VERSION} · '
        f'rendered {source_manifest["rendered_at_utc"]}</p>'
        '</header>')

    footer = (
        '<footer>Generated by ArcheaFlow build_genomic_atlas '
        f'v{VERSION} from {len(sources)} canonical input(s). '
        'Every input is content-hashed in '
        '<a href="atlas_source_manifest.json">atlas_source_manifest.json</a> '
        'so a report can be matched to the exact data it was rendered '
        'from.</footer>')

    document = (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>ArcheaFlow Genomic Atlas</title>'
        f'<style>{CSS}</style></head><body>'
        f'{header}<nav class="toc">{nav}</nav><main>'
        + "".join(body) +
        f'</main>{footer}</body></html>')
    return document, source_manifest


# =============================================================================
# stale-input guard
# =============================================================================

def check_stale(canonical: Path, outdir: Path) -> int:
    """Compare an existing atlas_source_manifest.json to current inputs.

    Returns 0 when the report matches the data, 1 when the data has changed
    (the report is stale), 2 when there is nothing to check.

    Rules (see SOURCE_FILES and docs/GENOMIC_ATLAS.md):
      * a recorded source that changed or was removed -> stale;
      * a member of the atlas source inventory that was absent at build time
        but exists now -> stale (the report did not consume new data);
      * a manifest written by a different builder version -> stale, because
        renderer semantics can change even when the input bytes do not;
      * files outside the inventory (optional extras, CAZyme-owned tables,
        unrelated files) -> ignored, because they cannot change this report.
    """
    manifest_path = outdir / "atlas_source_manifest.json"
    if not manifest_path.is_file():
        print(f"NO MANIFEST: {manifest_path} — cannot verify freshness",
              file=sys.stderr)
        return 2
    try:
        payload = json.loads(manifest_path.read_text())
    except (OSError, ValueError) as exc:
        print(f"INVALID MANIFEST: {manifest_path} — {exc}", file=sys.stderr)
        return 2
    recorded = payload.get("sources")
    if not isinstance(recorded, dict) or not recorded:
        print(f"NO RECORDED SOURCES: {manifest_path}", file=sys.stderr)
        return 2

    changed = []
    recorded_version = payload.get("atlas_version")
    if recorded_version != VERSION:
        changed.append(
            f"builder version: manifest {recorded_version!r}, current {VERSION!r}")
    for name, info in sorted(recorded.items()):
        path = canonical / name
        expected = (info or {}).get("sha256")
        if not expected:
            changed.append(f"invalid manifest entry: {name}")
        elif not path.is_file():
            changed.append(f"removed: {name}")
        elif sha256_of(path) != expected:
            changed.append(f"changed: {name}")
    for name in SOURCE_FILES:
        if name not in recorded and (canonical / name).is_file():
            changed.append(f"added: {name}")

    if changed:
        print("STALE: atlas does not match current canonical data:",
              file=sys.stderr)
        for line in changed:
            print(f"  {line}", file=sys.stderr)
        return 1
    print("FRESH: atlas matches current canonical data")
    return 0


def _atomic_write_text(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _mark_build_failed(outdir: Path, exc: Exception) -> None:
    """Fail closed: never leave a prior successful report looking current.

    The old HTML is renamed, the freshness manifest is removed (so
    --check-stale cannot claim it is fresh), and an explicit failure marker is
    written. A subsequent successful build writes a fresh report and manifest
    and clears the marker.
    """
    report = outdir / "atlas_report.html"
    manifest = outdir / "atlas_source_manifest.json"
    if report.is_file():
        try:
            os.replace(report, outdir / "atlas_report.superseded.html")
        except OSError:
            pass
    if manifest.is_file():
        try:
            manifest.unlink()
        except OSError:
            pass
    marker = {
        "status": "failed",
        "failed_at_utc": datetime.now(timezone.utc).isoformat(
            timespec="seconds"),
        "error": f"{type(exc).__name__}: {exc}",
        "note": "No atlas_report.html is current for this output directory.",
    }
    try:
        (outdir / "atlas_build_failed.json").write_text(
            json.dumps(marker, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
    except OSError:
        pass


# =============================================================================
# entry point
# =============================================================================

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the ArcheaFlow Genomic Atlas HTML report.")
    parser.add_argument("--canonical-dir", required=True)
    parser.add_argument("--outdir", required=True)
    parser.add_argument("--run-id", default="report")
    parser.add_argument("--cazyme-report-link", default="",
                        help="relative link to the published CAZyme report; "
                             "emitted only when the staged companion exists")
    parser.add_argument("--check-stale", action="store_true",
                        help="verify an existing atlas matches current data "
                             "and exit without writing")
    args = parser.parse_args(argv)

    canonical = Path(args.canonical_dir)
    outdir = Path(args.outdir)
    if not canonical.is_dir():
        print(f"ERROR: canonical dir not found: {canonical}", file=sys.stderr)
        return 2

    if args.check_stale:
        return check_stale(canonical, outdir)

    outdir.mkdir(parents=True, exist_ok=True)
    report_path = outdir / "atlas_report.html"
    manifest_path = outdir / "atlas_source_manifest.json"
    try:
        document, source_manifest = build_html(
            canonical, outdir, args.run_id,
            cazyme_report_link=args.cazyme_report_link)
        # Write both artifacts before either replaces the published pair, so a
        # failure cannot leave a new HTML bound to an old/absent manifest.
        _atomic_write_text(report_path, document)
        _atomic_write_text(
            manifest_path,
            json.dumps(source_manifest, indent=2, sort_keys=True) + "\n")
    except Exception as exc:  # fail closed, with an explicit marker
        _mark_build_failed(outdir, exc)
        print(f"ERROR: atlas build failed: {exc}", file=sys.stderr)
        return 1

    failure_marker = outdir / "atlas_build_failed.json"
    if failure_marker.is_file():
        try:
            failure_marker.unlink()
        except OSError:
            pass

    print(report_path.name)
    print(manifest_path.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
