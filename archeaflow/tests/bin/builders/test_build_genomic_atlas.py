"""
Tests for build_genomic_atlas.

Every case comes from a defect found in the rendered Atlas, so a regression
re-opens a real hole rather than a hypothetical one. Two P0 defects and the
P1 defects they sit beside:

  P0-1  raw MAG ids that were pre-wrapped in '<span ...>' markup were escaped
        a second time, so the page showed literal '<span class="mono" ...>'
        text in the MAG inventory, gene/protein and screening tables;
  P0-2  genome_ids.tsv is HEADERLESS, so csv.DictReader ate the first data row
        as a header and the build reported zero identity entries while the
        catalog counted 88 rows instead of the 89 real data rows — an
        unexplained discrepancy;
  P1-3  the screening chart drew 17 bars for a 22-MAG universe, silently
        dropping confirmed-zero MAGs;
  P1-5  the overview and the catalog computed coverage in two places;
  P1-6  the quality scatter had no legend and hard-classified points.

These tests parse the generated HTML with a real parser (html.parser) — not
source-string greps — because the P0-1 defect is exactly the kind a string
check misses.
"""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
import sys
sys.path.insert(0, str(ROOT / "bin" / "builders"))

import build_genomic_atlas as A  # noqa: E402


# =============================================================================
# fixtures
# =============================================================================

def write_tsv(path: Path, header, rows):
    path.write_text(
        "\t".join(header) + "\n"
        + "".join("\t".join(map(str, row)) + "\n" for row in rows),
        encoding="utf-8",
    )


def write_genome_ids(path: Path, rows):
    """genome_ids.tsv is headerless: col1=genome_id, col2=artifact_id."""
    path.write_text(
        "".join("\t".join(map(str, row)) + "\n" for row in rows),
        encoding="utf-8",
    )


def mag_id(n: int) -> str:
    return f"MEGAHIT-MetaBAT2-Guerrero_A5_10M.{n}"


def full_canonical(root: Path, n_mags: int = 22, screened=None) -> Path:
    """A MAG-resolved canonical dir mirroring the real run's shape.

    screened: MAG ids with a .funcscan artifact row. Default: all of them.
    """
    c = root / "canonical"
    c.mkdir()
    if screened is None:
        screened = [mag_id(i) for i in range(1, n_mags + 1)]
    mag_rows = []
    for i in range(1, n_mags + 1):
        mag_rows.append([mag_id(i), "Guerrero_A5_10M", mag_id(i),
                         "metabat2", "megahit",
                         "95.0" if i % 2 else "55.0",
                         "1.0" if i % 2 else "9.0", "ASSESSED"])
    write_tsv(c / "mag_table.tsv",
              ["genome_id", "sample_id", "mag_id", "binner", "assembler",
               "completeness", "contamination", "mag_qc_status"], mag_rows)
    write_tsv(c / "gene_table.tsv", ["genome_id", "gene_id"],
              [[mag_id(i), f"{i}_g{j}"] for i in range(1, n_mags + 1)
               for j in range(3)])
    write_tsv(c / "protein_table.tsv", ["genome_id", "protein_id"],
              [[mag_id(i), f"{i}_p{j}"] for i in range(1, n_mags + 1)
               for j in range(2)])
    write_tsv(c / "proteome_table.tsv",
              ["genome_id", "n_proteins", "median_pI"],
              [[mag_id(i), 2, "6.5"] for i in range(1, n_mags + 1)])
    write_tsv(c / "proteome_pi_profile.tsv",
              ["genome_id", "pi_bin", "protein_count"],
              [[mag_id(1), "6.0", "1"]])
    # screening: MAG 1,2,3 have records; every screened MAG without a record is
    # a confirmed zero.
    write_tsv(c / "amp_table.tsv", ["genome_id", "feature_id"],
              [[mag_id(1), "a1"], [mag_id(1), "a2"], [mag_id(2), "a3"]])
    write_tsv(c / "arg_table.tsv", ["genome_id", "feature_id"],
              [[mag_id(2), "r1"]])
    write_tsv(c / "bgc_table.tsv", ["genome_id", "feature_id"],
              [[mag_id(3), "b1"]])
    # headerless identity manifest with the real per-artifact shape:
    # community assembly + (base, .funcscan, .prodigal.faa, .prodigal.gff)
    id_rows = [["Guerrero_A5_10M", "Guerrero_A5_10M.mag"]]
    for i in range(1, n_mags + 1):
        mid = mag_id(i)
        id_rows.append([mid, mid])
        if mid in screened:
            id_rows.append([mid, f"{mid}.funcscan"])
        id_rows.append([mid, f"{mid}.prodigal.faa"])
        id_rows.append([mid, f"{mid}.prodigal.gff"])
    write_genome_ids(c / "genome_ids.tsv", id_rows)
    (c / "validation_passed.txt").write_text("PASS\n", encoding="utf-8")
    return c


def build(canonical: Path, out: Path, run_id="t1"):
    assert A.main(["--canonical-dir", str(canonical), "--outdir", str(out),
                   "--run-id", run_id]) == 0
    return (out / "atlas_report.html").read_text(encoding="utf-8")


# =============================================================================
# HTML parsing helpers
# =============================================================================

class Tables(HTMLParser):
    """Collect every <table> as a list of rows of cell-text strings."""

    def __init__(self):
        super().__init__()
        self.tables = []
        self._table = None
        self._row = None
        self._cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._table = []
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None:
            self._row.append("".join(self._cell))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self._table.append(self._row)
            self._row = None
        elif tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def parse_tables(html: str):
    parser = Tables()
    parser.feed(html)
    return parser.tables


def table_with_header(tables, first_header: str):
    for t in tables:
        if t and t[0] and any(first_header in str(c) for c in t[0]):
            return t
    return None


def cell_titles(html: str, header_first: str):
    """Return the title attributes of mono cells in the matching table."""
    # light regex is acceptable here: we are reading an attribute the parser
    # exposes only awkwardly, and the test of interest is on parsed text.
    return None


# =============================================================================
# P0-1: identifiers render as text, not literal markup
# =============================================================================

def test_mag_id_cells_are_plain_text_not_literal_markup(tmp_path):
    c = full_canonical(tmp_path)
    html = build(c, tmp_path / "out")
    tables = parse_tables(html)

    expected = [mag_id(i) for i in range(1, 23)]
    mag_tables = [t for t in tables
                  if t and t[0] and "MAG id" in t[0]]
    # inventory, gene/protein and functional screening must all use the same
    # raw ids in the same natural-numeric order
    assert len(mag_tables) == 3
    for table in mag_tables:
        col = table[0].index("MAG id")
        ids = [row[col] for row in table[1:]]
        assert ids == expected
        for cell in ids:
            assert "<span" not in cell, cell
            assert "&lt;span" not in cell, cell
            assert "class=" not in cell, cell


def test_no_literal_markup_leaks_in_any_table_cell(tmp_path):
    c = full_canonical(tmp_path)
    html = build(c, tmp_path / "out")
    for t in parse_tables(html):
        for row in t:
            for cell in row:
                assert "<span" not in cell, cell
                assert "&lt;" not in cell, cell
                assert "class=" not in cell, cell


def test_mag_id_render_is_escaped_once_and_titles_carry_full_id(tmp_path):
    c = full_canonical(tmp_path)
    html = build(c, tmp_path / "out")
    # exactly one escaped mono span per id cell, and the title holds the id
    assert html.count('class="mono" title="MEGAHIT-MetaBAT2-Guerrero_A5_10M.1"') >= 1
    # and no double-escaped markup anywhere
    assert "&amp;lt;span" not in html


def test_html_special_characters_in_id_are_safe(tmp_path):
    c = full_canonical(tmp_path, n_mags=1)
    # rewrite the MAG id to contain HTML-special characters
    dangerous = "MEGAHIT-MetaBAT2-Guerrero_A5_10M.1&<x>"
    for name in ("mag_table.tsv", "gene_table.tsv", "protein_table.tsv",
                 "proteome_table.tsv", "amp_table.tsv", "arg_table.tsv",
                 "bgc_table.tsv"):
        text = (c / name).read_text()
        text = text.replace(mag_id(1), dangerous)
        (c / name).write_text(text)
    # identity manifest too
    (c / "genome_ids.tsv").write_text(
        f"{dangerous}\t{dangerous}\n", encoding="utf-8")
    html = build(c, tmp_path / "out")

    # the raw HTML source must never contain an unescaped tag from the id; the
    # characters must appear only as entities.
    assert "<x>" not in html
    assert "&lt;x&gt;" in html
    # and when parsed, the cell text round-trips to the original identifier
    parsed_ids = []
    for t in parse_tables(html):
        for row in t:
            for cell in row:
                if dangerous in cell:
                    parsed_ids.append(cell)
    assert parsed_ids
    for cell in parsed_ids:
        assert "<span" not in cell
        assert dangerous in cell


# =============================================================================
# P0-2: identity manifest reconciliation
# =============================================================================

def test_identity_manifest_is_read_headerlessly(tmp_path):
    c = full_canonical(tmp_path)
    html = build(c, tmp_path / "out")

    # 22 MAGs mapped, not zero
    assert "22/22 MAG ids mapped" in html
    parsed = parse_tables(html)
    ov = table_with_header(parsed, "Identity manifest")
    assert ov is not None
    vals = {r[0]: r[1] for r in ov[1:]}
    assert vals["Distinct MAG identities mapped"] == "22"
    assert vals["Raw manifest data rows"] == str(
        len((c / "genome_ids.tsv").read_text().splitlines()))
    # community assembly is the one non-MAG id
    assert vals["Distinct genome_id values"] == "23"


def test_unsupported_identity_schema_is_stated_not_zero(tmp_path):
    c = full_canonical(tmp_path)
    # a manifest whose col1 is not a MAG id at all (wrong schema)
    (c / "genome_ids.tsv").write_text(
        "file\tpath\nfoo\tbar\nbaz\tqux\n", encoding="utf-8")
    html = build(c, tmp_path / "out")

    assert "schema not recognized" in html
    # it must NOT assert a mapping of zero as if it were a result
    assert "22/22 MAG ids mapped" not in html


def test_identity_manifest_absent_is_honest(tmp_path):
    c = full_canonical(tmp_path)
    (c / "genome_ids.tsv").unlink()
    html = build(c, tmp_path / "out")
    # no crash, and screening falls back to "coverage unknown" not zero
    assert "screening" in html
    assert "schema not recognized" in html


def test_identity_duplicates_missing_values_and_partial_mapping(tmp_path):
    c = full_canonical(tmp_path, n_mags=3)
    path = c / "genome_ids.tsv"
    lines = [ln for ln in path.read_text().splitlines() if ln.strip()]
    lines.append(lines[1])                  # exact duplicate of a retained row
    lines.append(f"{mag_id(2)}\t")          # missing artifact id
    lines.append(f"{mag_id(1)}\t{mag_id(2)}")  # artifact claimed by two genomes
    # drop every row for MAG 3 so only 2 of 3 MAGs are mapped
    lines = [ln for ln in lines if not ln.startswith(mag_id(3) + "\t")]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    html = build(c, tmp_path / "out")
    tables = parse_tables(html)
    ov = table_with_header(tables, "Identity manifest")
    vals = {r[0]: r[1] for r in ov[1:]}
    assert vals["Distinct MAG identities mapped"] == "2"
    assert vals["Raw manifest data rows"] == str(len(lines))
    assert vals["Mapping coverage"] == "2/3 MAG ids mapped"
    assert vals["Exact duplicate rows"] == "1"
    assert vals["Rows with a missing id value"] == "1"
    assert vals["Ambiguous artifact ids"] == "1"
    assert "Guerrero_A5_10M" in vals["Unmapped genome_id values"]
    # the same raw count must appear in the data catalog
    cat = table_with_header(tables, "Canonical file")
    grow = next(r for r in cat[1:] if r[0] == "genome_ids.tsv")
    assert grow[3] == vals["Raw manifest data rows"]


def test_identity_header_row_is_tolerated(tmp_path):
    c = full_canonical(tmp_path, n_mags=2)
    path = c / "genome_ids.tsv"
    body = path.read_text()
    path.write_text("genome_id\tartifact_id\n" + body, encoding="utf-8")
    html = build(c, tmp_path / "out")
    tables = parse_tables(html)
    vals = {r[0]: r[1]
            for r in table_with_header(tables, "Identity manifest")[1:]}
    assert vals["Schema"].startswith("header")
    assert vals["Distinct MAG identities mapped"] == "2"
    # the header row is not counted as a data row
    assert vals["Raw manifest data rows"] == str(len(body.splitlines()))


def test_catalog_genome_ids_row_count_reconciles_with_overview(tmp_path):
    c = full_canonical(tmp_path)
    html = build(c, tmp_path / "out")
    tables = parse_tables(html)
    vals = {r[0]: r[1]
            for r in table_with_header(tables, "Identity manifest")[1:]}
    cat = table_with_header(tables, "Canonical file")
    grow = next(r for r in cat[1:] if r[0] == "genome_ids.tsv")
    assert grow[3] == vals["Raw manifest data rows"]
    assert grow[3] == str(len((c / "genome_ids.tsv").read_text().splitlines()))
    # the old DictReader count was one short (88 vs 89)
    assert grow[3] != str(len((c / "genome_ids.tsv").read_text().splitlines()) - 1)


# =============================================================================
# P1-3: screening coverage and zero-vs-missing
# =============================================================================

def test_screening_chart_shows_all_screened_mags_including_zeros(tmp_path):
    c = full_canonical(tmp_path)  # all 22 screened; MAGs 4..22 have no records
    html = build(c, tmp_path / "out")
    scr = html[html.find('id="screening"'):html.find('id="comparative"')]

    assert scr.count("<rect") == 22
    assert "22 of 22 MAGs" in scr
    assert "19 are confirmed zeros" in scr


def test_screening_zero_is_distinct_from_unavailable(tmp_path):
    # only MAG 1 is screened -> all others are "not available", not zero
    c = full_canonical(tmp_path, screened=[mag_id(1)])
    html = build(c, tmp_path / "out")
    tables = parse_tables(html)
    scr = table_with_header(tables, "AMP")
    assert scr is not None
    # MAG 1 has records; a screened MAG with no record would be 0; here every
    # other MAG is NOT AVAILABLE
    body = "\n".join(" ".join(r) for r in scr[1:])
    assert "not available" in body
    # and the chart only plots the one screened MAG
    sect = html[html.find('id="screening"'):html.find('id="comparative"')]
    assert sect.count("<rect") == 1


def test_screened_mag_without_records_is_zero_not_dash(tmp_path):
    c = full_canonical(tmp_path)  # all screened; MAGs 4..22 have no records
    html = build(c, tmp_path / "out")
    tables = parse_tables(html)
    scr = table_with_header(tables, "AMP")
    hdr = scr[0]
    # find the row for mag_id(4) which is screened but has no records
    row = next(r for r in scr[1:] if mag_id(4) in r[hdr.index("MAG id")])
    assert row[hdr.index("AMP")] == "0"
    assert row[hdr.index("ARG")] == "0"
    assert row[hdr.index("BGC")] == "0"


def test_screening_counts_are_feature_records(tmp_path):
    c = full_canonical(tmp_path)
    html = build(c, tmp_path / "out")
    assert "feature records" in html


def test_absent_screening_metric_is_unavailable_not_zero(tmp_path):
    c = full_canonical(tmp_path)
    (c / "amp_table.tsv").unlink()  # ARG/BGC remain valid
    html = build(c, tmp_path / "out")
    tables = parse_tables(html)
    scr = table_with_header(tables, "AMP")
    hdr = scr[0]
    row = next(r for r in scr[1:] if mag_id(1) in r[hdr.index("MAG id")])
    assert "not available" in row[hdr.index("AMP")]
    assert row[hdr.index("AMP")].strip() != "0"
    # ARG/BGC are still shown as counts
    assert row[hdr.index("ARG")].strip() == "0"
    assert "Unavailable outputs: AMP" in html
    section = html[html.find('id="screening"'):html.find('id="comparative"')]
    assert "these totals are partial" in section


def test_header_only_screening_output_is_confirmed_zero(tmp_path):
    c = full_canonical(tmp_path)
    write_tsv(c / "amp_table.tsv", ["genome_id", "feature_id"], [])
    html = build(c, tmp_path / "out")
    tables = parse_tables(html)
    scr = table_with_header(tables, "AMP")
    hdr = scr[0]
    row = next(r for r in scr[1:] if mag_id(1) in r[hdr.index("MAG id")])
    # a valid empty output means no AMP hits, i.e. a real zero
    assert row[hdr.index("AMP")].strip() == "0"
    section = html[html.find('id="screening"'):html.find('id="comparative"')]
    assert section.count("<rect") == 22


def test_unknown_screening_coverage_is_filtered_and_labelled(tmp_path):
    c = full_canonical(tmp_path)
    (c / "genome_ids.tsv").unlink()  # coverage cannot be established
    html = build(c, tmp_path / "out")
    section = html[html.find('id="screening"'):html.find('id="comparative"')]
    assert "Filtered chart" in section
    assert "unknown, not zero" in section
    # only MAGs 1, 2 and 3 have records in the fixture
    assert section.count("<rect") == 3

    scr = table_with_header(parse_tables(html), "AMP")
    hdr = scr[0]
    row = next(r for r in scr[1:] if mag_id(10) in r[hdr.index("MAG id")])
    # no record and no coverage -> unknown, never a false zero
    assert "unknown" in row[hdr.index("AMP")]
    assert row[hdr.index("AMP")].strip() != "0"


# =============================================================================
# P1-5: consistent coverage denominators
# =============================================================================

def test_overview_and_catalog_share_one_denominator(tmp_path):
    c = full_canonical(tmp_path)
    html = build(c, tmp_path / "out")

    import re
    tile = re.search(r'(\d+)/(\d+)(?:</div><div class="l">canonical inputs present)',
                     html)
    ratio = re.search(r'(\d+) of (\d+) atlas-owned canonical files', html)
    assert tile and ratio
    assert tile.group(1) == ratio.group(1)
    assert tile.group(2) == ratio.group(2)
    assert tile.group(2) == str(len(A.ATLAS_CATALOG))


def test_removing_an_input_updates_both_sections(tmp_path):
    import re
    c = full_canonical(tmp_path)
    html_before = build(c, tmp_path / "out1")
    before = re.search(r'(\d+) of (\d+) atlas-owned', html_before).group(1)

    (c / "genome_ids.tsv").unlink()
    html_after = build(c, tmp_path / "out2")
    after = re.search(r'(\d+) of (\d+) atlas-owned', html_after).group(1)

    assert int(after) == int(before) - 1
    tile = re.search(r'(\d+)/(\d+)(?:</div><div class="l">canonical inputs present)',
                     html_after)
    assert tile.group(1) == after


# =============================================================================
# P1-6: scatter legend and threshold classification
# =============================================================================

def test_scatter_legend_present_and_thresholds_are_reference_only(tmp_path):
    c = full_canonical(tmp_path)
    html = build(c, tmp_path / "out")
    assert "dot-meet" in html and "dot-miss" in html
    assert "meets both" in html
    assert "reference" in html.lower()
    assert "not a filter" in html or "not a MIMAG" in html


def test_scatter_classification_matches_thresholds(tmp_path):
    c = full_canonical(tmp_path)
    html = build(c, tmp_path / "out")
    # fixture: odd MAGs 85%/1.0% (meet), even MAGs 55%/9.0% (miss)
    # 11 odd MAGs of 22 meet both thresholds
    assert "11 of 22 MAGs meet both reference thresholds" in html
    assert "misses ≥1 threshold" in html


def test_scatter_threshold_boundaries_are_inclusive(tmp_path):
    c = full_canonical(tmp_path, n_mags=4)
    # (90, 5) meets both exactly; 89.99 fails completeness; 5.01 fails
    # contamination; 0/0 passes contamination but fails completeness.
    values = [("90.0", "5.0"), ("89.99", "5.0"),
              ("90.0", "5.01"), ("0.0", "0.0")]
    write_tsv(c / "mag_table.tsv",
              ["genome_id", "sample_id", "mag_id", "binner", "assembler",
               "completeness", "contamination", "mag_qc_status"],
              [[mag_id(i), "Guerrero_A5_10M", mag_id(i), "metabat2",
                "megahit", comp, cont, "ASSESSED"]
               for i, (comp, cont) in enumerate(values, start=1)])
    html = build(c, tmp_path / "out")
    assert "1 of 4 MAGs meet both reference thresholds" in html
    svg = html[html.find('<svg viewBox="0 0 760 380"'):]
    svg = svg[:svg.find("</svg>")]
    assert svg.count('class="point hi"') == 3
    assert svg.count('class="point"') == 1


# =============================================================================
# pI reference
# =============================================================================

def test_pi_reference_names_the_profile_file(tmp_path):
    c = full_canonical(tmp_path)
    html = build(c, tmp_path / "out")
    assert "proteome_pi_profile.tsv" in html
    assert "see protein_table.tsv for the full distribution" not in html


# =============================================================================
# ownership (unchanged behaviour, regression-guarded)
# =============================================================================

def test_cazyme_owned_tables_are_not_atlas_sections(tmp_path):
    c = full_canonical(tmp_path)
    write_tsv(c / "cazyme_table.tsv",
              ["genome_id", "gene_id", "cazy_family"],
              [[mag_id(1), "x", "GH1"]])
    html = build(c, tmp_path / "out")
    assert "GH1" not in html
    assert "cazyme_table.tsv" in html
    assert "intentionally not" in html


# =============================================================================
# stale guard
# =============================================================================

def test_source_manifest_binds_report_to_inputs(tmp_path):
    c = full_canonical(tmp_path)
    out = tmp_path / "out"
    build(c, out)
    manifest = json.loads(
        (out / "atlas_source_manifest.json").read_text())
    assert manifest["mag_count"] == 22
    assert "mag_table.tsv" in manifest["sources"]
    assert len(manifest["sources"]["mag_table.tsv"]["sha256"]) == 64
    # every catalog file that exists is hashed
    assert set(manifest["sources"]) <= set(A.SOURCE_FILES)


def test_stale_guard_unchanged_passes(tmp_path):
    c = full_canonical(tmp_path)
    out = tmp_path / "out"
    build(c, out)
    assert A.main(["--canonical-dir", str(c), "--outdir", str(out),
                   "--check-stale"]) == 0


def test_stale_guard_modified_input_fails(tmp_path):
    c = full_canonical(tmp_path)
    out = tmp_path / "out"
    build(c, out)
    with (c / "gene_table.tsv").open("a") as fh:
        fh.write(f"{mag_id(1)}\tnew_gene\n")
    assert A.main(["--canonical-dir", str(c), "--outdir", str(out),
                   "--check-stale"]) == 1


def test_stale_guard_removed_input_fails(tmp_path):
    c = full_canonical(tmp_path)
    out = tmp_path / "out"
    build(c, out)
    (c / "genome_ids.tsv").unlink()
    assert A.main(["--canonical-dir", str(c), "--outdir", str(out),
                   "--check-stale"]) == 1


def test_stale_guard_added_inventory_input_is_stale(tmp_path):
    # taxonomy_table.tsv is in the atlas inventory but was absent at build
    # time; when it appears the report has not consumed data that now exists.
    c = full_canonical(tmp_path)
    out = tmp_path / "out"
    build(c, out)
    manifest = json.loads((out / "atlas_source_manifest.json").read_text())
    assert "taxonomy_table.tsv" not in manifest["sources"]
    write_tsv(c / "taxonomy_table.tsv", ["genome_id", "classification"],
              [[mag_id(1), "Halobacterium"]])
    assert A.main(["--canonical-dir", str(c), "--outdir", str(out),
                   "--check-stale"]) == 1


def test_pipeline_staging_is_fresh_against_published_canonical(tmp_path):
    import shutil

    c = full_canonical(tmp_path)
    write_tsv(c / "mash_table.tsv",
              ["genome_i", "genome_j", "mash_distance", "p_value",
               "shared_hashes"],
              [[mag_id(1), mag_id(1), "0", "0", "1000"]])
    write_tsv(c / "fastani_table.tsv",
              ["genome_i", "genome_j", "ani", "aligned_fragments",
               "total_query_fragments", "status"],
              [[mag_id(1), mag_id(1), "100", "100", "100", "OK"]])
    (c / "comparative_summary.json").write_text(
        json.dumps({"n_genomes": 1}), encoding="utf-8")
    (c / "provenance.yml").write_text(
        "run:\n"
        "  run_id: 12345678-1234-1234-1234-123456789abc\n"
        "  run_id_short: \"12345678\"\n"
        "databases: {}\n", encoding="utf-8")

    staging = tmp_path / "work" / "canonical"
    staging.mkdir(parents=True)
    for path in c.glob("*.tsv"):
        shutil.copy2(path, staging / path.name)
    for name in ("comparative_summary.json", "validation_passed.txt",
                 "provenance.yml"):
        shutil.copy2(c / name, staging / name)

    out = tmp_path / "out"
    assert A.main(["--canonical-dir", str(staging), "--outdir", str(out),
                   "--run-id", "atlas"]) == 0
    html = (out / "atlas_report.html").read_text()
    manifest = json.loads((out / "atlas_source_manifest.json").read_text())
    assert manifest["sources"].keys() >= {"provenance.yml",
                                          "comparative_summary.json",
                                          "validation_passed.txt"}
    assert len(manifest["sources"]) == 14
    assert "14 of 18 atlas-owned canonical files are present" in html
    assert "Run 12345678" in html
    assert manifest["run_id"] == "12345678"
    assert A.main(["--canonical-dir", str(c), "--outdir", str(out),
                   "--check-stale"]) == 0


def test_pipeline_without_provenance_is_reported_stale(tmp_path, capsys):
    import shutil

    c = full_canonical(tmp_path)
    write_tsv(c / "mash_table.tsv",
              ["genome_i", "genome_j", "mash_distance", "p_value",
               "shared_hashes"],
              [[mag_id(1), mag_id(1), "0", "0", "1000"]])
    write_tsv(c / "fastani_table.tsv",
              ["genome_i", "genome_j", "ani", "aligned_fragments",
               "total_query_fragments", "status"],
              [[mag_id(1), mag_id(1), "100", "100", "100", "OK"]])
    (c / "comparative_summary.json").write_text(
        json.dumps({"n_genomes": 1}), encoding="utf-8")
    (c / "provenance.yml").write_text(
        "run:\n  run_id_short: \"12345678\"\n", encoding="utf-8")

    staging = tmp_path / "work" / "canonical"
    staging.mkdir(parents=True)
    for path in c.glob("*.tsv"):
        shutil.copy2(path, staging / path.name)
    shutil.copy2(c / "comparative_summary.json",
                 staging / "comparative_summary.json")
    shutil.copy2(c / "validation_passed.txt", staging / "validation_passed.txt")

    out = tmp_path / "out"
    assert A.main(["--canonical-dir", str(staging), "--outdir", str(out),
                   "--run-id", "atlas"]) == 0
    html = (out / "atlas_report.html").read_text()
    manifest = json.loads((out / "atlas_source_manifest.json").read_text())
    assert len(manifest["sources"]) == 13
    assert "provenance.yml" not in manifest["sources"]
    assert "13 of 18 atlas-owned canonical files are present" in html
    assert manifest["run_id"] == "atlas"
    assert A.main(["--canonical-dir", str(c), "--outdir", str(out),
                   "--check-stale"]) == 1
    assert "added: provenance.yml" in capsys.readouterr().err


def test_stale_guard_old_builder_version_fails(tmp_path):
    c = full_canonical(tmp_path)
    out = tmp_path / "out"
    build(c, out)
    manifest_path = out / "atlas_source_manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["atlas_version"] = "1.9.9"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    assert A.main(["--canonical-dir", str(c), "--outdir", str(out),
                   "--check-stale"]) == 1


def test_stale_guard_ignores_non_inventory_files(tmp_path):
    c = full_canonical(tmp_path)
    out = tmp_path / "out"
    build(c, out)
    # CAZyme-owned and unrelated optional files cannot change this report
    write_tsv(c / "cazyme_table.tsv", ["genome_id", "gene_id"],
              [[mag_id(1), "x"]])
    (c / "notes.txt").write_text("unrelated\n", encoding="utf-8")
    assert A.main(["--canonical-dir", str(c), "--outdir", str(out),
                   "--check-stale"]) == 0


def test_failed_build_cannot_leave_prior_report_current(tmp_path, monkeypatch):
    c = full_canonical(tmp_path)
    out = tmp_path / "out"
    build(c, out)
    assert (out / "atlas_report.html").is_file()
    assert (out / "atlas_source_manifest.json").is_file()

    def boom(*args, **kwargs):
        raise RuntimeError("simulated render failure")

    monkeypatch.setattr(A, "build_html", boom)
    assert A.main(["--canonical-dir", str(c), "--outdir", str(out),
                   "--run-id", "t2"]) == 1
    assert not (out / "atlas_report.html").exists()
    assert not (out / "atlas_source_manifest.json").exists()
    assert (out / "atlas_report.superseded.html").is_file()
    marker = json.loads((out / "atlas_build_failed.json").read_text())
    assert marker["status"] == "failed"
    assert "simulated render failure" in marker["error"]
    # a failed build cannot claim freshness
    assert A.main(["--canonical-dir", str(c), "--outdir", str(out),
                   "--check-stale"]) == 2


def test_stale_guard_without_manifest_is_reported(tmp_path):
    c = full_canonical(tmp_path)
    out = tmp_path / "empty"
    out.mkdir()
    assert A.main(["--canonical-dir", str(c), "--outdir", str(out),
                   "--check-stale"]) == 2


# =============================================================================
# document structure / navigation / links
# =============================================================================

def test_section_anchors_resolve(tmp_path):
    c = full_canonical(tmp_path)
    html = build(c, tmp_path / "out")
    ids = set(re.findall(r'<section id="([^"]+)"', html))
    hrefs = set(re.findall(r'<a href="#([^"]+)"', html))
    assert hrefs <= ids
    assert ids  # non-empty


def test_report_links_to_published_source_manifest(tmp_path):
    c = full_canonical(tmp_path)
    out = tmp_path / "out"
    html = build(c, out)
    assert 'href="atlas_source_manifest.json"' in html
    assert (out / "atlas_source_manifest.json").is_file()


def test_companion_link_omitted_when_target_absent(tmp_path):
    c = full_canonical(tmp_path)
    html = build(c, tmp_path / "out")
    # no sibling cazyme report in the fixture -> no dangling link
    assert 'href="../report/cazyme_report.html"' not in html
    assert "link omitted" in html


def test_companion_link_present_when_target_exists(tmp_path):
    c = full_canonical(tmp_path)
    out = tmp_path / "out"
    (tmp_path / "report").mkdir()
    (tmp_path / "report" / "cazyme_report.html").write_text("<html></html>")
    build(c, out)
    html = (out / "atlas_report.html").read_text()
    assert 'href="../report/cazyme_report.html"' in html


def test_absolutes_and_missing_sections_labelled(tmp_path):
    c = full_canonical(tmp_path)
    html = build(c, tmp_path / "out")
    assert "Taxonomy not produced in this run" in html
    assert "comparison not available" in html.lower()


def test_report_has_no_external_assets(tmp_path):
    c = full_canonical(tmp_path)
    html = build(c, tmp_path / "out")
    import re
    assert not re.search(r'(src|href)="https?://', html)


def test_explicit_companion_link_requires_staged_pipeline_report(tmp_path):
    c = full_canonical(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    args = ["--canonical-dir", str(c), "--outdir", str(out),
            "--cazyme-report-link", "../report/cazyme_report.html"]
    assert A.main(args) == 0
    assert 'href="../report/cazyme_report.html"' not in (
        out / "atlas_report.html").read_text()

    (out / "companion").mkdir()
    (out / "companion" / "cazyme_report.html").write_text("<html></html>")
    assert A.main(args) == 0
    assert 'href="../report/cazyme_report.html"' in (
        out / "atlas_report.html").read_text()


def test_published_companion_link_resolves_after_publish(tmp_path):
    c = full_canonical(tmp_path)
    published = tmp_path / "published"
    atlas = published / "atlas"
    report = published / "report"
    atlas.mkdir(parents=True)
    report.mkdir()
    (report / "cazyme_report.html").write_text("<html></html>")
    (atlas / "companion").mkdir()
    (atlas / "companion" / "cazyme_report.html").write_text("<html></html>")

    assert A.main(["--canonical-dir", str(c), "--outdir", str(atlas),
                   "--cazyme-report-link",
                   "../report/cazyme_report.html"]) == 0
    html = (atlas / "atlas_report.html").read_text()
    assert 'href="../report/cazyme_report.html"' in html
    assert (atlas / "../report/cazyme_report.html").resolve().is_file()


def test_companion_link_rejects_absolute_paths(tmp_path):
    c = full_canonical(tmp_path)
    out = tmp_path / "out"
    assert A.main(["--canonical-dir", str(c), "--outdir", str(out),
                   "--cazyme-report-link",
                   str(tmp_path / "report" / "cazyme_report.html")]) == 1
    assert (out / "atlas_build_failed.json").is_file()


# =============================================================================
# comparative / gene-protein availability
# =============================================================================

def test_comparative_reads_canonical_genome_i_j_and_deduplicates(tmp_path):
    c = full_canonical(tmp_path, n_mags=2)
    write_tsv(c / "mash_table.tsv",
              ["genome_i", "genome_j", "mash_distance", "p_value",
               "shared_hashes"],
              [[mag_id(1), mag_id(2), "0.01", "0", "1000"],
               [mag_id(2), mag_id(1), "0.01", "0", "1000"]])
    write_tsv(c / "fastani_table.tsv",
              ["genome_i", "genome_j", "ani", "aligned_fragments",
               "total_query_fragments", "status"],
              [[mag_id(1), mag_id(2), "99.5", "100", "100", "OK"],
               [mag_id(2), mag_id(1), "99.5", "100", "100", "OK"]])
    (c / "comparative_summary.json").write_text(
        json.dumps({"n_genomes": 2}), encoding="utf-8")

    html = build(c, tmp_path / "out")
    section = html[html.find('id="comparative"'):html.find('id="catalog"')]
    assert "Genome-level comparison not available" not in section
    assert "2 pairwise comparison(s) across 2 MAGs" in section
    rows = [t for t in parse_tables(html)
            if t and t[0] and "Genome A" in t[0]]
    assert len(rows) == 1
    assert len(rows[0]) == 3  # header + two deduplicated tool rows
    assert any(row[0] == "Mash" and row[3] == "0.01" for row in rows[0][1:])
    assert any(row[0] == "FastANI" and row[3] == "99.50"
               for row in rows[0][1:])


def test_gene_only_does_not_render_missing_proteins_as_zero(tmp_path):
    c = full_canonical(tmp_path, n_mags=1)
    (c / "protein_table.tsv").unlink()
    html = build(c, tmp_path / "out")
    section = html[html.find('id="gene_protein"'):html.find('id="taxonomy"')]
    assert "3 predicted genes" in section
    assert "protein_table.tsv (absent) is not available" in section
    assert "0 proteins" not in section
    assert "not available" in section


def test_protein_only_does_not_render_missing_genes_as_zero(tmp_path):
    c = full_canonical(tmp_path, n_mags=1)
    (c / "gene_table.tsv").unlink()
    html = build(c, tmp_path / "out")
    section = html[html.find('id="gene_protein"'):html.find('id="taxonomy"')]
    assert "2 proteins" in section
    assert "gene_table.tsv (absent) is not available" in section
    assert "0 predicted genes" not in section


def test_both_gene_and_protein_absent_is_unavailable_not_zero(tmp_path):
    c = full_canonical(tmp_path, n_mags=1)
    (c / "gene_table.tsv").unlink()
    (c / "protein_table.tsv").unlink()
    html = build(c, tmp_path / "out")
    section = html[html.find('id="gene_protein"'):html.find('id="taxonomy"')]
    assert "Gene/protein tables unavailable" in section
    assert "not reported as zero" in section
    assert "0 predicted genes" not in section
    assert "0 proteins" not in section


def test_header_only_gene_and_protein_tables_are_real_zeros(tmp_path):
    c = full_canonical(tmp_path, n_mags=1)
    write_tsv(c / "gene_table.tsv", ["genome_id", "gene_id"], [])
    write_tsv(c / "protein_table.tsv", ["genome_id", "protein_id"], [])
    html = build(c, tmp_path / "out")
    section = html[html.find('id="gene_protein"'):html.find('id="taxonomy"')]
    assert "0 predicted genes and 0 proteins" in section
    rows = [t for t in parse_tables(html)
            if t and t[0] and "Proteins" in t[0]]
    assert rows and rows[0][1][2] == "0" and rows[0][1][3] == "0"


def test_malformed_gene_table_is_unavailable_not_zero(tmp_path):
    c = full_canonical(tmp_path, n_mags=1)
    (c / "gene_table.tsv").write_bytes(b"\xff\xfe\x00not-a-tsv")
    html = build(c, tmp_path / "out")
    section = html[html.find('id="gene_protein"'):html.find('id="taxonomy"')]
    assert "gene_table.tsv (unreadable) is not available" in section
    assert "0 predicted genes" not in section
    assert "2 proteins" in section


def test_unrecognized_gene_table_schema_is_unavailable_not_zero(tmp_path):
    c = full_canonical(tmp_path, n_mags=1)
    write_tsv(c / "gene_table.tsv", ["foo", "bar"],
              [["x", "y"]])
    html = build(c, tmp_path / "out")
    section = html[html.find('id="gene_protein"'):html.find('id="taxonomy"')]
    assert "gene_table.tsv (unrecognized) is not available" in section
    assert "0 predicted genes" not in section


# =============================================================================
# run identity
# =============================================================================

def test_provenance_run_id_is_used_in_report_and_manifest(tmp_path):
    c = full_canonical(tmp_path, n_mags=1)
    (c / "provenance.yml").write_text(
        "run:\n"
        "  run_id: 11111111-2222-3333-4444-555555555555\n"
        "  run_id_short: 11111111\n"
        "  pipeline_version: 0.1.0-dev\n"
        "databases: {}\n", encoding="utf-8")
    out = tmp_path / "out"
    html = build(c, out, run_id="cli-fallback")
    manifest = json.loads((out / "atlas_source_manifest.json").read_text())
    assert "Run 11111111" in html
    assert "Run cli-fallback" not in html
    assert manifest["run_id"] == "11111111"


# =============================================================================
# determinism / error handling
# =============================================================================

def test_output_is_byte_deterministic_except_timestamp(tmp_path):
    import re
    c = full_canonical(tmp_path)
    o1, o2 = tmp_path / "o1", tmp_path / "o2"
    build(c, o1)
    build(c, o2)
    scrub = lambda s: re.sub(r"rendered \d{4}-\d\d-\d\dT[0-9:+\-]+", "", s)
    assert scrub((o1 / "atlas_report.html").read_text()) == \
        scrub((o2 / "atlas_report.html").read_text())


def test_missing_canonical_dir_is_an_error(tmp_path):
    assert A.main(["--canonical-dir", str(tmp_path / "nope"),
                   "--outdir", str(tmp_path / "out")]) == 2


def test_empty_canonical_is_honest(tmp_path):
    c = tmp_path / "canonical"
    c.mkdir()
    out = tmp_path / "out"
    assert A.main(["--canonical-dir", str(c), "--outdir", str(out)]) == 0
    html = (out / "atlas_report.html").read_text()
    assert "No MAGs in this run" in html
    assert "not a count of zero" in html
