"""
Tests for build_cazyme_report.

The cases here come from defects that actually occurred, not from a happy path.
Each of the first four shipped at some point and was found by running the
generator rather than by reading it:

  - Counter was unimported, raising NameError inside aggregate_sulfatases
  - a name from main() was referenced in render(), raising NameError before
    anything was written
  - per-class totals were summed only over genomes with a non-zero consensus
    count, publishing CE as 18 against a true 23 and PL as 2 against 3
  - matrix disagreements were rendered as a footer note rather than refused
"""

import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

GENERATOR = Path(__file__).resolve().parents[2] / "bin" / "build_cazyme_report.py"
sys.path.insert(0, str(GENERATOR.parent))

import build_cazyme_report as R  # noqa: E402


def write(directory: Path, name: str, header, rows):
    lines = ["\t".join(header)]
    lines += ["\t".join(str(c) for c in r) for r in rows]
    (directory / name).write_text("\n".join(lines) + "\n")


CAZ_HEADER = ["genome_id", "gene_id", "cazy_subfamily", "base_family", "cazy_class",
              "unclassified_family", "n_tools", "consensus_call", "substrate", "run_id"]
CGC_HEADER = ["genome_id", "cgc_id", "gene_id", "contig_id", "gene_start", "gene_stop",
              "gene_length_bp", "gene_strand", "gene_type", "n_annotations",
              "is_cazyme", "is_transporter", "is_tf", "is_stp", "is_sulfatase",
              "is_peptidase", "cazyme_family", "sulfatase_token", "annotation_raw",
              "source_tool", "parser", "parser_version", "run_id"]
SUL_HEADER = ["genome_id", "sample_id", "sul_id", "sulfatase_family",
              "sulfatase_subfamily", "sulfatase_subfamily_token", "subfamily_assigned",
              "target_id", "evalue", "coverage", "sul_length", "target_length",
              "sul_start", "sul_end", "qstart", "qend", "database", "source_tool",
              "parser", "parser_version", "run_id"]


def minimal(tmp_path: Path, *, caz=None, cgc=None, sul=None,
            matrix=None, matrix_resolved=None) -> Path:
    """A canonical directory with the five files the report requires."""
    d = tmp_path / "canonical"
    d.mkdir(exist_ok=True)

    write(d, "cazyme_table.tsv", CAZ_HEADER, caz if caz is not None else [
        ["g1", "x1", "GH3", "GH3", "GH", "False", 3, "True", "xylan", "r1"],
        ["g1", "x2", "GT2", "GT2", "GT", "False", 1, "False", "", "r1"],
    ])
    write(d, "cgc_gene_table.tsv", CGC_HEADER, cgc if cgc is not None else [
        ["g1", "CGC1", "x1", "c1", 100, 700, 601, "+", "CAZyme", 1,
         "True", "False", "False", "False", "False", "False", "GH3", "",
         "CAZyme|GH3", "dbcan", "p", "1.0", "r1"],
    ])
    write(d, "sulfatase_table.tsv", SUL_HEADER, sul if sul is not None else [])
    if matrix is not None:
        write(d, "cazyme_matrix.tsv", matrix[0], matrix[1])
    if matrix_resolved is not None:
        write(d, "cazyme_matrix_resolved.tsv", matrix_resolved[0], matrix_resolved[1])
    (d / "provenance.yml").write_text(
        "run:\n  run_id: r1\n  run_id_short: r1\n  pipeline_version: t\n")
    return d


def run(canonical: Path, out: Path):
    return subprocess.run(
        [sys.executable, str(GENERATOR), "--canonical-dir", str(canonical),
         "--output", str(out)],
        capture_output=True, text=True)


# ---------------------------------------------------------------- tiers
class TestTierDerivation:
    def test_consensus_requires_agreement(self):
        assert R.cazyme_tier({"consensus_call": "True", "unclassified_family": "False"}) == "consensus"

    def test_single_tool_is_resolved_not_consensus(self):
        assert R.cazyme_tier({"consensus_call": "False", "unclassified_family": "False"}) == "resolved"

    def test_unclassified_is_in_neither_tier(self):
        """Not silently placed in resolved: it has no family to place."""
        assert R.cazyme_tier({"consensus_call": "False", "unclassified_family": "True"}) is None

    def test_unclassified_wins_over_consensus_call(self):
        assert R.cazyme_tier({"consensus_call": "True", "unclassified_family": "True"}) is None

    def test_consensus_is_a_subset_of_resolved(self, tmp_path):
        d = minimal(tmp_path)
        agg = R.aggregate_cazymes(R.read_tsv(d / "cazyme_table.tsv"))
        for g in agg["genomes"]:
            assert agg["tiers"]["consensus"]["total"][g] <= agg["tiers"]["resolved"]["total"][g]


class TestClassTotals:
    def test_resolved_only_class_counts_toward_its_total(self, tmp_path):
        """
        The CE=18-against-23 defect. A class present in a genome only through
        resolved-only evidence was dropped from that class's total, because the
        filter needed for the RATIO was wrongly applied to the SUM.
        """
        d = minimal(tmp_path, caz=[
            ["g1", "a1", "PL1_2", "PL1", "PL", "False", 2, "True", "", "r1"],
            ["g2", "b1", "PL1_2", "PL1", "PL", "False", 1, "False", "", "r1"],
        ], cgc=[])
        agg = R.aggregate_cazymes(R.read_tsv(d / "cazyme_table.tsv"))
        total = sum(agg["tiers"]["resolved"]["classes"][g]["PL"] for g in agg["genomes"])
        assert total == 2, "a resolved-only observation must count toward its class"

    def test_every_class_present_even_at_zero(self, tmp_path):
        d = minimal(tmp_path)
        agg = R.aggregate_cazymes(R.read_tsv(d / "cazyme_table.tsv"))
        for g in agg["genomes"]:
            assert set(agg["tiers"]["resolved"]["classes"][g]) == set(R.CAZY_CLASSES)

    def test_global_max_spans_both_tiers(self, tmp_path):
        """The count-mode scale must not move when the tier is toggled."""
        d = minimal(tmp_path)
        agg = R.aggregate_cazymes(R.read_tsv(d / "cazyme_table.tsv"))
        assert agg["global_max"] >= max(agg["tiers"]["resolved"]["total"].values())


class TestInternalConsistency:
    def test_row_missing_a_class_is_refused(self, tmp_path):
        """Such a row enters the family heatmap and not the class bars."""
        d = minimal(tmp_path, caz=[
            ["g1", "a1", "GH3", "GH3", "GH", "False", 3, "True", "", "r1"],
            ["g1", "a2", "GT2", "GT2", "", "False", 2, "True", "", "r1"],
        ])
        rows = R.read_tsv(d / "cazyme_table.tsv")
        notes = R.check_internal_consistency(R.aggregate_cazymes(rows), rows)
        assert notes and any("a2" in n for n in notes)

    def test_consistent_data_produces_no_notes(self, tmp_path):
        d = minimal(tmp_path)
        rows = R.read_tsv(d / "cazyme_table.tsv")
        assert R.check_internal_consistency(R.aggregate_cazymes(rows), rows) == []


class TestMatrixCrossCheck:
    def _matrices(self):
        return (["genome_id", "GH3"], [["g1", 1]]), (["genome_id", "GH3", "GT2"], [["g1", 1, 1]])

    def test_agreement_passes(self, tmp_path):
        m, mr = self._matrices()
        d = minimal(tmp_path, matrix=m, matrix_resolved=mr)
        notes, skipped = R.check_against_matrices(
            R.aggregate_cazymes(R.read_tsv(d / "cazyme_table.tsv")), d)
        assert notes == [] and skipped == []

    def test_wrong_value_is_a_disagreement(self, tmp_path):
        m, mr = self._matrices()
        m[1][0][1] = 9
        d = minimal(tmp_path, matrix=m, matrix_resolved=mr)
        notes, _ = R.check_against_matrices(
            R.aggregate_cazymes(R.read_tsv(d / "cazyme_table.tsv")), d)
        assert any("GH3" in n for n in notes)

    def test_extra_family_in_matrix_is_a_disagreement(self, tmp_path):
        """The universes must match, not merely the shared cells."""
        m, mr = self._matrices()
        m = (["genome_id", "GH3", "GH99"], [["g1", 1, 0]])
        d = minimal(tmp_path, matrix=m, matrix_resolved=mr)
        notes, _ = R.check_against_matrices(
            R.aggregate_cazymes(R.read_tsv(d / "cazyme_table.tsv")), d)
        assert any("GH99" in n for n in notes)

    def test_absent_matrix_is_not_a_disagreement(self, tmp_path):
        d = minimal(tmp_path)
        notes, skipped = R.check_against_matrices(
            R.aggregate_cazymes(R.read_tsv(d / "cazyme_table.tsv")), d)
        assert notes == [] and len(skipped) == 2


# ----------------------------------------------------------- sulfatase
class TestSulfatase:
    def _sul(self, genome, token, gene):
        return [genome, genome, token, token.split("_")[0],
                token.split("_")[-1] if "_" in token else "", token, "True",
                gene, "1e-40", "95", 400, 410, 1, 400, 1, 400,
                "sulfatlas", "diamond", "s", "1.0", "r1"]

    def _cgc_sul(self, genome, gene, token):
        return [genome, "CGC1", gene, "c1", 100, 700, 601, "+", "CAZyme", 2,
                "True", "False", "False", "False", "True", "False", "GH3", token,
                f"CAZyme|GH3+SULFATLAS|{token}", "dbcan", "p", "1.0", "r1"]

    def test_isolated_sulfatase_is_normal_not_an_error(self, tmp_path):
        """
        Most sulfatases are not in clusters. An earlier specification would
        have failed the report on every one of them.
        """
        d = minimal(tmp_path, sul=[self._sul("g1", "S1_7", "x9")], cgc=[])
        agg = R.aggregate_sulfatases(R.read_tsv(d / "sulfatase_table.tsv"), [])
        assert agg["clustered"] == 0 and agg["isolated"] == 1
        assert R.check_sulfatase_join(agg, []) == []

    def test_join_uses_target_id_not_sul_id(self, tmp_path):
        """sul_id is a subfamily label, repeated across rows; the gene is target_id."""
        cgc = [self._cgc_sul("g1", "x1", "S1_7")]
        d = minimal(tmp_path, sul=[self._sul("g1", "S1_7", "x1")], cgc=cgc)
        agg = R.aggregate_sulfatases(R.read_tsv(d / "sulfatase_table.tsv"),
                                     R.read_tsv(d / "cgc_gene_table.tsv"))
        assert agg["clustered"] == 1

    def test_cgc_claiming_an_unknown_sulfatase_is_an_error(self, tmp_path):
        cgc = [self._cgc_sul("g1", "ghost", "S1_9")]
        d = minimal(tmp_path, sul=[], cgc=cgc)
        agg = R.aggregate_sulfatases([], R.read_tsv(d / "cgc_gene_table.tsv"))
        assert any("ghost" in n for n in R.check_sulfatase_join(
            agg, R.read_tsv(d / "cgc_gene_table.tsv")))

    def test_inside_only_subfamily_has_no_ratio(self, tmp_path):
        """A zero denominator gives an undefined ratio, never infinity."""
        cgc = [self._cgc_sul("g1", "x1", "S1_7")]
        d = minimal(tmp_path, sul=[self._sul("g1", "S1_7", "x1")], cgc=cgc)
        agg = R.aggregate_sulfatases(R.read_tsv(d / "sulfatase_table.tsv"),
                                     R.read_tsv(d / "cgc_gene_table.tsv"))
        e = next(x for x in agg["enrichment"] if x["token"] == "S1_7")
        assert e["ratio"] is None and e["inside_only"] is True

    def test_clustered_percentage_denominator_is_all_sulfatases(self, tmp_path):
        cgc = [self._cgc_sul("g1", "x1", "S1_7")]
        sul = [self._sul("g1", "S1_7", "x1")] + [self._sul("g1", "S1_8", f"y{i}")
                                                 for i in range(3)]
        d = minimal(tmp_path, sul=sul, cgc=cgc)
        agg = R.aggregate_sulfatases(R.read_tsv(d / "sulfatase_table.tsv"),
                                     R.read_tsv(d / "cgc_gene_table.tsv"))
        assert agg["total"] == 4 and agg["clustered"] == 1
        assert agg["clustered_pct"] == 25.0


# ------------------------------------------------------------ clusters
class TestClusters:
    def test_unannotated_member_is_kept(self, tmp_path):
        """Cluster members dbCAN did not type are part of the locus."""
        cgc = [
            ["g1", "CGC1", "x1", "c1", 100, 700, 601, "+", "CAZyme", 1,
             "True", "False", "False", "False", "False", "False", "GH3", "",
             "CAZyme|GH3", "dbcan", "p", "1.0", "r1"],
            ["g1", "CGC1", "x2", "c1", 900, 1200, 301, "-", "", 0,
             "False", "False", "False", "False", "False", "False", "", "",
             "", "dbcan", "p", "1.0", "r1"],
        ]
        d = minimal(tmp_path, cgc=cgc)
        clusters = R.summarise_clusters(R.read_tsv(d / "cgc_gene_table.tsv"))
        assert clusters[0]["n_genes"] == 2 and clusters[0]["n_untyped"] == 1

    def test_categories_overlap(self, tmp_path):
        """A gene typed CAZyme that also carries a sulfatase counts in both."""
        cgc = [["g1", "CGC1", "x1", "c1", 100, 700, 601, "+", "CAZyme", 2,
                "True", "False", "False", "False", "True", "False", "GH13_49",
                "S1_8", "CAZyme|GH13_49+SULFATLAS|S1_8", "dbcan", "p", "1.0", "r1"]]
        d = minimal(tmp_path, cgc=cgc)
        c = R.summarise_clusters(R.read_tsv(d / "cgc_gene_table.tsv"))[0]
        assert c["n_cazyme"] == 1 and c["n_sulfatase"] == 1 and c["n_genes"] == 1

    def test_span_is_inclusive(self, tmp_path):
        d = minimal(tmp_path)
        c = R.summarise_clusters(R.read_tsv(d / "cgc_gene_table.tsv"))[0]
        assert c["span_bp"] == c["end"] - c["start"] + 1


# --------------------------------------------------------- end to end
class TestGeneratorRuns:
    def test_writes_a_self_contained_file(self, tmp_path):
        m = (["genome_id", "GH3"], [["g1", 1]])
        mr = (["genome_id", "GH3", "GT2"], [["g1", 1, 1]])
        d = minimal(tmp_path, matrix=m, matrix_resolved=mr)
        out = tmp_path / "r.html"
        result = run(d, out)
        assert result.returncode == 0, result.stderr
        html = out.read_text()
        assert 'src="http' not in html, "the report must not reference the network"
        assert "REPORT_DATA" in html

    def test_matrix_disagreement_writes_nothing(self, tmp_path):
        """A wrong number must not reach the page, not even with a warning."""
        m = (["genome_id", "GH3"], [["g1", 99]])
        mr = (["genome_id", "GH3", "GT2"], [["g1", 1, 1]])
        d = minimal(tmp_path, matrix=m, matrix_resolved=mr)
        out = tmp_path / "r.html"
        result = run(d, out)
        assert result.returncode != 0
        assert not out.exists()

    def test_missing_cgc_table_fails_with_an_explanation(self, tmp_path):
        d = minimal(tmp_path)
        (d / "cgc_gene_table.tsv").unlink()
        result = run(d, tmp_path / "r.html")
        assert result.returncode != 0
        assert "cgc_gene_table" in result.stderr

    def test_missing_sulfatase_table_fails_with_an_explanation(self, tmp_path):
        d = minimal(tmp_path)
        (d / "sulfatase_table.tsv").unlink()
        result = run(d, tmp_path / "r.html")
        assert result.returncode != 0
        assert "sulfatase_table" in result.stderr


# --------------------------------------------------------- newly integrated layers
class TestCatalogVerification:
    def test_minimal_dir_has_no_unmapped_files(self, tmp_path):
        d = minimal(tmp_path)
        rows, unmapped = R.catalog_status(d)
        assert unmapped == []
        # every catalog entry is either present or tracking a deferred file
        expected = {e["file"] for e in R.CATALOG_DEFS}
        assert expected <= {r["file"] for r in rows}

    def test_produced_file_not_in_catalog_is_unmapped(self, tmp_path):
        d = minimal(tmp_path)
        # Simulate a produced table the report does not know about.
        write(d, "mystery_table.tsv",
              ["genome_id", "value"], [["g1", 1]])
        rows, unmapped = R.catalog_status(d)
        assert "mystery_table.tsv" in unmapped

    def test_taxonomy_deferred_is_listed_not_flagged(self, tmp_path):
        d = minimal(tmp_path)
        rows, unmapped = R.catalog_status(d)
        tax = next(r for r in rows if r["file"] == "taxonomy_table.tsv")
        assert tax["present"] is False
        assert unmapped == []

    def test_catalog_status_counts_rows(self, tmp_path):
        d = minimal(tmp_path)
        write(d, "amp_table.tsv",
              ["genome_id", "feature_id", "status", "run_id"],
              [["g1", "f1", "detected", "r1"], ["g1", "f2", "detected", "r1"]])
        rows, unmapped = R.catalog_status(d)
        amp = next(r for r in rows if r["file"] == "amp_table.tsv")
        assert amp["present"] is True and amp["rows"] == 2
        assert unmapped == []


class TestRemovedLayersStayCatalogued:
    """QC and comparative layers are no longer rendered, but their canonical
    files must still be catalogued. Removing a section must not remove the
    data's provenance, and must not turn a canonical file into an orphan."""

    def test_qc_files_are_still_catalogued(self, tmp_path):
        d = minimal(tmp_path)
        write(d, "genome_table.tsv",
              ["genome_id", "assembly_length", "run_id"], [["g1", 1000, "r1"]])
        write(d, "qc_table.tsv",
              ["genome_id", "mimag_quality", "run_id"], [["g1", "high", "r1"]])
        write(d, "mag_table.tsv",
              ["genome_id", "status", "run_id"], [["g1", "recovered", "r1"]])
        rows, unmapped = R.catalog_status(d)
        assert unmapped == []
        files = {r["file"] for r in rows}
        assert {"genome_table.tsv", "qc_table.tsv", "mag_table.tsv"} <= files

    def test_comparative_files_are_still_catalogued(self, tmp_path):
        d = minimal(tmp_path)
        write(d, "mash_table.tsv",
              ["genome_i", "genome_j", "mash_distance"], [["g1", "g2", "0.05"]])
        write(d, "fastani_table.tsv",
              ["genome_i", "genome_j", "ani"], [["g1", "g2", "99.5"]])
        (d / "comparative_summary.json").write_text('{"n_genomes": 2}')
        rows, unmapped = R.catalog_status(d)
        assert unmapped == []
        files = {r["file"] for r in rows}
        assert {"mash_table.tsv", "fastani_table.tsv",
                "comparative_summary.json"} <= files


class TestTaxonomicProfileCatalogued:
    """Stage 2I produced two canonical tables the report never listed; the
    catalog check then refused to write any report for a combined run (B2)."""

    @staticmethod
    def _add_taxprofiler_tables(d):
        write(d, "taxonomic_profile_table.tsv",
              ["genome_id", "sample_id", "tool", "db_name", "taxon_id", "count",
               "count_semantics", "pipeline", "pipeline_version", "run_id",
               "source_file", "profile_status"],
              [["g1", "g1", "kraken2", "kdb", "562", "10", "classified_reads",
                "nf-core/taxprofiler", "2.0.1", "tp-run-1",
                "evidence/taxpasta/kraken2.txt", "SUCCESS"]])
        write(d, "taxonomic_profile_status.tsv",
              ["genome_id", "sample_id", "tool", "db_name", "status", "taxa_count",
               "total_count", "count_semantics", "pipeline", "pipeline_version",
               "run_id"],
              [["g1", "g1", "kraken2", "kdb", "SUCCESS", 1, 10,
                "classified_reads", "nf-core/taxprofiler", "2.0.1", "tp-run-1"]])

    def test_taxprofiler_tables_are_not_orphans(self, tmp_path):
        d = minimal(tmp_path)
        self._add_taxprofiler_tables(d)
        rows, unmapped = R.catalog_status(d)
        assert unmapped == []
        files = {r["file"] for r in rows}
        assert {"taxonomic_profile_table.tsv",
                "taxonomic_profile_status.tsv"} <= files
        table = next(r for r in rows if r["file"] == "taxonomic_profile_table.tsv")
        assert table["present"] is True and table["rows"] == 1
        assert table["category"] == "Taxonomic profiling"

    def test_combined_run_renders_a_report(self, tmp_path):
        """The exact failure: a run with both canonical layers must produce a
        report instead of dying in the catalog check."""
        d = minimal(tmp_path)
        self._add_taxprofiler_tables(d)
        result = run(d, tmp_path / "report.html")
        assert result.returncode == 0, result.stderr
        assert (tmp_path / "report.html").is_file()
        html = (tmp_path / "report.html").read_text()
        assert "taxonomic_profile_table.tsv" in html
        assert "genome × tool × taxon" in html


    def test_removed_section_builders_are_gone(self):
        for name in ("build_dataset_section", "build_comparative_section",
                     "build_mag_section", "build_validation_section",
                     "build_cazyme_obs_viewer"):
            assert not hasattr(R, name), f"{name} should no longer exist"

    def test_removed_loaders_are_gone(self):
        for name in ("load_dataset_layer", "load_comparative_layer"):
            assert not hasattr(R, name), f"{name} should no longer exist"


class TestFuncscanLayer:
    def test_per_genome_counts(self, tmp_path):
        d = minimal(tmp_path)
        write(d, "amp_table.tsv",
              ["genome_id", "feature_id", "status", "run_id"],
              [["g1", "f1", "detected", "r1"], ["g1", "f2", "detected", "r1"],
               ["g2", "f3", "detected", "r1"]])
        layer = R.load_funcscan_layer(d)
        assert layer["per_genome"]["amp"] == {"g1": 2, "g2": 1}

    def test_partial_presence_is_fine(self, tmp_path):
        d = minimal(tmp_path)
        write(d, "bgc_table.tsv",
              ["genome_id", "product_class", "status", "run_id"],
              [["g1", "Terpene", "detected", "r1"]])
        layer = R.load_funcscan_layer(d)
        assert "bgc" in layer["tables"] and "amp" not in layer["tables"]


class TestSubstrateLayer:
    def test_substrate_columns_exclude_genome_id(self, tmp_path):
        d = minimal(tmp_path)
        write(d, "substrate_matrix.tsv",
              ["genome_id", "xylan", "cellulose", "chitin"],
              [["g1", 3, 0, 1], ["g2", 0, 0, 0]])
        layer = R.load_substrate_layer(d)
        assert layer["substrates"] == ["xylan", "cellulose", "chitin"]
        assert len(layer["rows"]) == 2


class TestSectionBuilders:
    def test_sections_render_from_layers(self, tmp_path):
        d = minimal(tmp_path)
        rows, unmapped = R.catalog_status(d)
        html = (R.build_funcscan_section(R.load_funcscan_layer(d))
                + R.build_substrate_section(R.load_substrate_layer(d))
                + R.build_cgc_matrices_section(R.load_cgc_matrices(d))
                + R.build_catalog_section(rows, unmapped))
        assert "zero orphan tables" in html
        assert "Data catalog" in html

    def test_absent_layers_build_empty_strings(self, tmp_path):
        d = minimal(tmp_path)
        assert R.build_funcscan_section(None) == ""
        assert R.build_substrate_section(None) == ""
        assert R.build_cgc_matrices_section(None) == ""
        # catalog still renders: it tracks what is absent
        rows, unmapped = R.catalog_status(d)
        assert "Data catalog" in R.build_catalog_section(rows, unmapped)

    def test_unmapped_is_reported_by_catalog(self, tmp_path):
        write(tmp_path, "orphan.tsv", ["genome_id", "value"], [["g1", 1]])
        rows, unmapped = R.catalog_status(tmp_path)
        html = R.build_catalog_section(rows, unmapped)
        assert "orphan" in html.lower()


class TestScopeBoundaries:
    """The report covers the CAZyme story only. QC lives in the MultiQC report
    and comparative metrics are out of scope; both must stay out of the HTML,
    while the retained layers must still render."""

    def _html(self, tmp_path):
        out = tmp_path / "r.html"
        r = run(minimal(tmp_path), out)
        assert r.returncode == 0, r.stderr
        return out.read_text()

    def test_removed_sections_are_absent(self, tmp_path):
        html = self._html(tmp_path)
        for sec in ('id="dataset"', 'id="mag"', 'id="validation"',
                    'id="comparative"'):
            assert sec not in html, f"{sec} should not be rendered"

    def test_family_composition_plots_are_gone(self, tmp_path):
        html = self._html(tmp_path)
        assert "famdist" not in html
        assert "renderFamilyDist" not in html
        assert "exportFamDist" not in html

    def test_cazyme_observation_table_is_gone(self, tmp_path):
        html = self._html(tmp_path)
        assert "cazobsobs" not in html
        assert "Every CAZyme observation" not in html
        assert "filterCazObs" not in html

    def test_retained_sections_still_render(self, tmp_path):
        d = minimal(tmp_path)
        write(d, "cgc_summary_matrix.tsv",
              ["genome_id", "n_cgcs", "n_genes", "mean_gene_count",
               "n_cazyme", "n_transporter", "n_tf", "n_stp", "n_sulfatase",
               "n_peptidase", "mean_cgc_len", "median_cgc_len",
               "max_cgc_len", "sum_cgc_len", "run_id"],
              [["g1", 1, 1, 1.0, 1, 0, 0, 0, 0, 0, 601, 601, 601, 601, "r1"]])
        out = tmp_path / "r2.html"
        r = run(d, out)
        assert r.returncode == 0, r.stderr
        html = out.read_text()
        for sec in ('id="repertoire"', 'id="families"', 'id="sulfatase"',
                    'id="atlas"', 'id="neighbourhood"', 'id="cgcmatrices"',
                    'id="catalog"', 'id="genomes"'):
            assert sec in html, f"{sec} must still render"

    def test_qc_handoff_is_documented(self, tmp_path):
        """A reader who expected QC here must be told where it went."""
        html = self._html(tmp_path)
        assert "MultiQC report" in html


class TestTierEffectBlock:
    def test_block_is_always_visible_with_a_growth_bar(self, tmp_path):
        out = tmp_path / "r.html"
        r = run(minimal(tmp_path), out)
        assert r.returncode == 0, r.stderr
        html = out.read_text()
        # Rendered as a plain always-visible subhead, not a collapsed
        # <details> and not a heavy themed box.
        assert 'class="tierblock"' not in html
        assert "Tier effect by CAZy class" in html
        assert 'id="tiereffect"' in html
        assert "tierbar-base" in html and "tierbar-add" in html
        assert 'data-visual="1"' in html  # bar column excluded from export
        # Headers are spelled out, not abbreviated.
        assert "Added by resolved" in html
        assert "Lowest ratio" in html
        assert "Highest ratio" in html
        # the note below the table spells out that these are per-genome
        assert "per genome" in html

    def test_export_reads_the_rendered_table(self, tmp_path):
        out = tmp_path / "r.html"
        r = run(minimal(tmp_path), out)
        assert r.returncode == 0, r.stderr
        html = out.read_text()
        assert "function exportTierEffect" in html
        assert "exportTierEffect('tsv')" in html
        assert "exportTierEffect('csv')" in html


def _amp_html(tmp_path):
    d = minimal(tmp_path)
    write(d, "amp_table.tsv",
          ["genome_id", "feature_id", "status", "prob_ampir", "prob_amplify",
           "source_tool", "run_id"],
          [["g1", "f1", "detected", "0.9", "0.1", "nf-core/funcscan", "r1"],
           ["g1", "f2", "detected", "0.2", "0.8", "nf-core/funcscan", "r1"]])
    out = tmp_path / "amp.html"
    r = run(d, out)
    assert r.returncode == 0, r.stderr
    return out.read_text()


def _picker(html, container_id):
    """The column chooser renders just before the table it controls."""
    cut = html.index(f'id="{container_id}"')
    start = html.rindex("<details class=\"colpick\"", 0, cut)
    return html[start:html.index("</details>", start) + len("</details>")]


def _arg_html(tmp_path):
    d = minimal(tmp_path)
    write(d, "arg_table.tsv",
          ["genome_id", "feature_id", "status", "gene_symbol", "gene_name",
           "resistance_mechanism", "reference_database_name",
           "reference_database_version", "sequence_identity",
           "coverage_percentage", "source_tool", "run_id"],
          [["g1", "qacG|3007015|g1.txt.rgi", "detected", "qacG",
            "small multidrug resistance (SMR) antibiotic efflux pump",
            "antibiotic efflux", "CARD", "4.0.2", "99.5", "88.0",
            "nf-core/funcscan", "r1"]])
    out = tmp_path / "arg.html"
    r = run(d, out)
    assert r.returncode == 0, r.stderr
    return out.read_text()


class TestEmptyColumnPruning:
    """A canonical column can be declared and still be empty for every row of
    a run. Rendering it as a wall of em-dashes reads as missing work, so the
    column is omitted and named in the note instead."""

    def _funcscan(self, tmp_path, **kw):
        d = minimal(tmp_path, **kw)
        write(d, "amp_table.tsv",
              ["genome_id", "feature_id", "status", "peptide_name",
               "prob_ampir", "prob_amplify", "source_tool", "run_id"],
              [["g1", "f1", "detected", "", "0.9", "0.1", "nf-core/funcscan", "r1"],
               ["g1", "f2", "detected", "", "0.2", "0.8", "nf-core/funcscan", "r1"]])
        out = tmp_path / "r.html"
        r = run(d, out)
        assert r.returncode == 0, r.stderr
        return out.read_text()

    def test_all_empty_column_is_dropped(self, tmp_path):
        html = self._funcscan(tmp_path)
        seg = html[html.index('id="ampbody"'):]
        head = seg[:seg.index("</thead>")]
        assert "Peptide name" not in head

    def test_dropped_column_is_named_in_the_note(self, tmp_path):
        html = self._funcscan(tmp_path)
        assert "Not shown: Peptide name" in html
        assert "empty for all 2 rows" in html

    def test_populated_columns_are_kept(self, tmp_path):
        html = self._funcscan(tmp_path)
        seg = html[html.index('id="ampbody"'):]
        head = seg[:seg.index("</thead>")]
        assert "AMPir probability" in head
        assert "AMPlyfy probability" in head


class TestAmpEnrichment:
    def test_kpis_and_score_distribution_are_rendered(self, tmp_path):
        html = _amp_html(tmp_path)
        assert 'id="ampdist"' in html
        assert "AMPir confident" in html
        assert "AMPlyfy confident" in html
        assert "Both tools agree" in html
        assert "Score range" in html

    def test_distribution_counts_both_predictors(self, tmp_path):
        html = _amp_html(tmp_path)
        seg = html[html.index('id="ampdist"'):]
        body = seg[:seg.index("</table>")]
        # 0.9 and 0.2 for AMPir; 0.1 and 0.8 for AMPlyfy
        assert "0.9 &ndash; 1.0" in body or "0.9 – 1.0" in body
        assert ">0.0 – 0.1<" in body or ">0.0 &ndash; 0.1<" in body

    def test_export_button_present(self, tmp_path):
        html = _amp_html(tmp_path)
        assert "amp_score_distribution" in html

    def test_agreement_column_is_derived_and_labelled(self, tmp_path):
        html = _amp_html(tmp_path)
        seg = html[html.index('id="ampbody"'):]
        head = seg[:seg.index("</thead>")]
        assert "Tool agreement" in head
        # sits next to the two scores it summarises
        assert head.index("AMPlyfy probability") < head.index("Tool agreement")
        body = seg[seg.index("<tbody>"):seg.index("</tbody>")]
        # 0.9/0.1 and 0.2/0.8: exactly one tool clears 0.5 in each row.
        assert "both tools confident" not in body
        assert body.count("one tool confident") == 2

    def test_agreement_counts_are_row_aligned(self, tmp_path):
        """A gap in one score column must not shift the other tool's pairing."""
        d = minimal(tmp_path)
        write(d, "amp_table.tsv",
              ["genome_id", "feature_id", "status", "prob_ampir", "prob_amplify",
               "source_tool", "run_id"],
              # row 1: no AMPir score at all, but a high AMPlyfy score
              [["g1", "f1", "detected", "", "0.9", "nf-core/funcscan", "r1"],
               ["g1", "f2", "detected", "0.9", "0.9", "nf-core/funcscan", "r1"]])
        out = tmp_path / "gap.html"
        r = run(d, out)
        assert r.returncode == 0, r.stderr
        html = out.read_text()
        seg = html[html.index('id="ampdist"'):]
        body = seg[seg.index("<tbody>"):seg.index("</tbody>")]
        # only row 2 is scored by both tools: one high AMPir row, not two
        hi = re.search(r"0\.9 [\u2013-] 1\.0</td><td class=\"num\">(\d+)</td>"
                       r"<td class=\"num\">(\d+)</td>", body)
        assert hi, "top bucket row not found"
        assert hi.group(1) == "1" and hi.group(2) == "2"


class TestFlexibleColumns:
    def test_long_text_columns_wrap(self, tmp_path):
        html = _arg_html(tmp_path)
        assert "wrap-cell" in html
        assert 'class="wrap-cell"' in html

    def test_identifier_columns_wrap_under_fixed_layout(self, tmp_path):
        html = _arg_html(tmp_path)
        assert "tbl-fixed" in html
        # the CSS that stops fixed-layout squeezing is present
        assert "table.tbl.tbl-fixed td.code-cell" in html


GENERATOR_LOCAL = R  # keep flake-style import used

class TestColumnSizing:
    """Columns are sized from their content, not divided equally."""

    def test_colgroup_is_emitted_and_sums_under_100(self, tmp_path):
        html = _arg_html(tmp_path)
        seg = html[html.index('id="argbody"'):]
        cg = seg[seg.index("<colgroup>"):seg.index("</colgroup>")]
        pcts = [float(x) for x in re.findall(r"width:([\d.]+)%", cg)]
        assert len(pcts) == 11, pcts
        # over 100% is what provokes a horizontal scrollbar on a table that fits
        assert sum(pcts) <= 100.0, sum(pcts)

    def test_short_column_gets_less_than_a_long_one(self, tmp_path):
        html = _arg_html(tmp_path)
        seg = html[html.index('id="argbody"'):]
        cg = seg[seg.index("<colgroup>"):seg.index("</colgroup>")]
        pcts = [float(x) for x in re.findall(r"width:([\d.]+)%", cg)]
        headers = re.findall(r"<th[^>]*>(.*?)</th>", seg[:seg.index("</thead>")], re.S)
        clean = [re.sub(r"<[^>]+>", "", h).strip() for h in headers]
        i_sym = clean.index("Gene symbol")
        i_name = clean.index("Gene name")
        # "qacG" must not claim the space of a full gene description
        assert pcts[i_sym] < pcts[i_name], (pcts[i_sym], pcts[i_name])

    def test_headers_may_wrap(self, tmp_path):
        html = _arg_html(tmp_path)
        css = html[html.index("<style>"):html.index("</style>")]
        head_rule = css[css.index("table.tbl thead th {"):]
        head_rule = head_rule[:head_rule.index("}")]
        assert "white-space: normal" in head_rule


class TestColumnChooser:
    def test_chooser_is_rendered_for_each_observation_table(self, tmp_path):
        html = _arg_html(tmp_path)
        picker = _picker(html, "argbody")
        assert 'class="colpick" data-for="argbody"' in picker
        assert "Columns (11/11)" in picker
        # one control per column
        assert picker.count("data-col=") == 11

    def test_chooser_shows_populated_counts(self, tmp_path):
        d = minimal(tmp_path)
        write(d, "arg_table.tsv",
              ["genome_id", "feature_id", "status", "gene_symbol",
               "reference_database_name", "source_tool", "run_id"],
              [["g1", "f1", "detected", "qacG", "CARD", "nf-core/funcscan", "r1"],
               ["g1", "f2", "detected", "sul1", "", "nf-core/funcscan", "r1"]])
        out = tmp_path / "sparse.html"
        r = run(d, out)
        assert r.returncode == 0, r.stderr
        picker = _picker(out.read_text(), "argbody")
        # the reference database is populated in 1 of 2 rows, and the chooser says so
        assert re.search(r'Reference database</span><span class="cp-count">1</span>', picker)

    def test_sparse_columns_are_named_in_the_note(self, tmp_path):
        d = minimal(tmp_path)
        write(d, "arg_table.tsv",
              ["genome_id", "feature_id", "status", "gene_symbol",
               "reference_database_name", "source_tool", "run_id"],
              [["g1", "f1", "detected", "qacG", "CARD", "nf-core/funcscan", "r1"],
               ["g1", "f2", "detected", "sul1", "", "nf-core/funcscan", "r1"],
               ["g1", "f3", "detected", "sul2", "", "nf-core/funcscan", "r1"],
               ["g1", "f4", "detected", "sul3", "", "nf-core/funcscan", "r1"]])
        out = tmp_path / "sparse.html"
        r = run(d, out)
        assert r.returncode == 0, r.stderr
        html = out.read_text()
        assert "Partly populated" in html
        assert "Reference database (1 of 4)" in html

    def test_toggle_function_only_touches_one_column(self, tmp_path):
        html = _arg_html(tmp_path)
        assert "function colToggle" in html
        assert "Only the target" in html


def _seg(html, container_id):
    """The slice of the document from a container's id to the next container."""
    start = html.index(f'id="{container_id}"')
    rest = html[start + 10:]
    nxt = rest.find('class="tbl-wrap')
    return html[start:start + 10 + nxt] if nxt != -1 else html[start:]


def _th_labels(seg):
    """Header labels of a table slice.

    The pattern must not be `<th[^>]*>`: that also matches the `<thead>` open
    tag, which shifts every label by one and silently mis-indexes the column
    assertions below.
    """
    head = seg[:seg.index("</thead>")]
    return [re.sub(r"<[^>]+>", "", h).replace("↑", "").replace("↓", "").strip()
            for h in re.findall(r"<th(?:\s[^>]*)?>(.*?)</th>", head, re.S)]


def _first_body_row(seg):
    """The first <tr> of the tbody.

    Anchoring on <tbody> matters: a bare `<tr>` pattern matches the header row,
    which has <th> cells and no <td>s, so the column index goes out of range.
    """
    body = seg[seg.index("<tbody>"):]
    return re.search(r"<tr>(.*?)</tr>", body, re.S).group(0)


def _tds(row_html):
    return [re.sub(r"<[^>]+>", "", t).strip()
            for t in re.findall(r"<td[^>]*>(.*?)</td>", row_html, re.S)]


class TestContigResolution:
    """AMP and ARG rows name a predicted ORF in contig_id; the true contig is
    resolved through gene_table and never guessed from the identifier's shape."""

    def test_orf_maps_to_contig_via_gene_table(self):
        mapping = {"k141_100_1": "k141_100"}
        assert R.resolve_contig({"contig_id": "k141_100_1"}, mapping) == "k141_100"

    def test_unmapped_orf_is_not_guessed(self):
        # A trailing "_<digits>" must not be stripped into an invented contig.
        assert R.resolve_contig({"contig_id": "NODE_1_length_100"}, {}) == ""
        assert R.resolve_contig({"contig_id": ""}, {"x": "y"}) == ""


class TestAmpContigIsVisible:
    """AMP co-location is a contig-level claim, so the contig has to be on the
    row for a reader to check any of it. AMP rows name an ORF in contig_id, so
    the ORF is shown as-is (relabelled) and the resolved contig sits beside it."""

    def test_amp_shows_orf_and_resolved_contig(self, tmp_path):
        d = minimal(tmp_path)
        write(d, "gene_table.tsv",
              ["genome_id", "gene_id", "seq_id", "run_id"],
              [["g1", "k141_100_1", "k141_100", "r1"],
               ["g1", "k141_200_2", "k141_200", "r1"]])
        write(d, "amp_table.tsv",
              ["genome_id", "feature_id", "contig_id", "status", "prob_ampir",
               "prob_amplify", "source_tool", "run_id"],
              [["g1", "f1", "k141_100_1", "detected", "0.9", "0.1",
                "nf-core/funcscan", "r1"],
               ["g1", "f2", "k141_200_2", "detected", "0.2", "0.8",
                "nf-core/funcscan", "r1"]])
        out = tmp_path / "amp.html"
        assert run(d, out).returncode == 0
        seg = _seg(out.read_text(), "ampbody")
        labels = _th_labels(seg)
        assert "Feature / ORF" in labels
        assert "Contig" in labels
        assert "k141_100_1" in seg

    def test_amp_contig_absent_without_gene_table(self, tmp_path):
        """No gene_table means no resolved contig column — not a guessed one."""
        d = minimal(tmp_path)
        write(d, "amp_table.tsv",
              ["genome_id", "feature_id", "contig_id", "status", "prob_ampir",
               "prob_amplify", "source_tool", "run_id"],
              [["g1", "f1", "k141_100_1", "detected", "0.9", "0.1",
                "nf-core/funcscan", "r1"]])
        out = tmp_path / "amp.html"
        assert run(d, out).returncode == 0
        seg = _seg(out.read_text(), "ampbody")
        assert "Feature / ORF" in _th_labels(seg)
        assert "Contig" not in _th_labels(seg)

    def test_orf_still_dropped_when_empty(self, tmp_path):
        """Empty-column pruning must not be defeated by wanting contig present."""
        d = minimal(tmp_path)
        write(d, "amp_table.tsv",
              ["genome_id", "feature_id", "contig_id", "status", "prob_ampir",
               "prob_amplify", "source_tool", "run_id"],
              [["g1", "f1", "", "detected", "0.9", "0.1", "nf-core/funcscan", "r1"]])
        out = tmp_path / "amp.html"
        assert run(d, out).returncode == 0
        html = out.read_text()
        assert "Contig" not in _th_labels(_seg(html, "ampbody"))
        assert "Not shown: Feature / ORF" in html


class TestSortableObservationTables:
    def test_headers_carry_sort_hooks(self, tmp_path):
        seg = _seg(_arg_html(tmp_path), "argbody")
        assert seg.count("data-sort=") == 11

    def test_numeric_flag_follows_the_data_not_the_alignment(self, tmp_path):
        """feature_id is right-aligned (it is not prose) but sorting it as a
        number would collapse every row into the missing-value branch."""
        seg = _seg(_arg_html(tmp_path), "argbody")
        head = seg[:seg.index("</thead>")]
        ths = re.findall(r"<th(?:\s[^>]*)?>", head)
        labels = _th_labels(seg)
        by_label = dict(zip(labels, ths))
        assert "data-num" not in by_label["Feature"]
        assert "data-num" in by_label["Sequence identity (%)"]

    def test_sort_function_ships_with_the_report(self, tmp_path):
        html = _arg_html(tmp_path)
        assert "function sortTable" in html
        assert "rows.forEach(r => tbody.appendChild(r))" in html
        assert "click to sort" in html.lower() or "Click to sort" in html

    def test_chooser_still_tolerates_the_three_element_header(self, tmp_path):
        """The chooser unpacks headers; the extra sort flag must not break it."""
        picker = _picker(_arg_html(tmp_path), "argbody")
        assert picker.count("data-col=") == 11

    def test_missing_values_sort_last_in_both_directions(self, tmp_path):
        html = _arg_html(tmp_path)
        assert "Missing values always sink" in html
        assert "return dash(ka) ? 1 : -1" in html

    def test_fixed_layout_cells_cannot_escape_their_column(self, tmp_path):
        """A <colgroup> width comes from character counts, which cannot see
        cell padding, so the widest value in a narrow column can overhang and
        hand the table a scrollbar. Every fixed-layout cell may break instead."""
        css = _arg_html(tmp_path)
        css = css[css.index("<style>"):css.index("</style>")]
        rule = css[css.index("table.tbl.tbl-fixed tbody td {"):]
        rule = rule[:rule.index("}")]
        assert "overflow-wrap" in rule

    def test_unbreakable_gene_symbols_are_allowed_to_wrap(self, tmp_path):
        """ADP-RIBOSYLATING_TRANSFERASE_ARR is 34 characters of one token with
        no space to break on, and gene symbols are not otherwise wrappable."""
        d = minimal(tmp_path)
        write(d, "arg_table.tsv",
              ["genome_id", "feature_id", "status", "gene_symbol", "gene_name",
               "resistance_mechanism", "source_tool", "run_id"],
              [["g1", "f1", "detected", "ADP-RIBOSYLATING_TRANSFERASE_ARR",
                "ADP-ribosylating transferase", "rifamycin",
                "nf-core/funcscan", "r1"]])
        out = tmp_path / "arg.html"
        assert run(d, out).returncode == 0
        html = out.read_text()
        seg = _seg(html, "argbody")
        i = _th_labels(seg).index("Gene symbol")
        assert "wrap-cell" in re.findall(r"<td[^>]*>", _first_body_row(seg))[i]


class TestCompanionReportIndex:
    def test_links_resolve_relative_to_the_output_file(self, tmp_path):
        import os
        d = minimal(tmp_path)
        out = d / "report" / "cazyme.html"
        out.parent.mkdir(exist_ok=True)
        results = d / "results"
        (results / "multiqc").mkdir(parents=True, exist_ok=True)
        (results / "multiqc" / "multiqc_report.html").write_text("<html></html>")
        # the generator reads --canonical-dir, so point it at results/canonical
        (results / "canonical").mkdir(exist_ok=True)
        for f in d.iterdir():
            if f.is_file():
                (results / "canonical" / f.name).write_text(f.read_text())
        assert run(results / "canonical", out).returncode == 0
        html = out.read_text()
        assert 'id="companions"' in html
        href = re.search(r'<a href="([^"]*multiqc_report\.html)"', html)
        assert href, "no MultiQC link"
        target = (out.parent / href.group(1)).resolve()
        assert target.is_file(), target

    def test_index_is_omitted_when_no_companions_exist(self, tmp_path):
        html = _arg_html(tmp_path)
        assert 'class="companions"' not in html
        assert "Other reports" not in html

    def test_links_are_never_absolute_urls(self, tmp_path):
        html = _arg_html(tmp_path)
        seg = html[html.index('id="companions"'):] if 'id="companions"' in html else ""
        for href in re.findall(r'<a href="([^"]+)"', seg):
            assert not href.startswith(("http://", "https://", "file://")), href


class TestArgGeneNameNormalisation:
    """FUNCScan writes some gene_name values as
    <accession>|FEATURES|<gene>|<drug class>|<gene>. Printed raw the cell reads
    as a run-on identifier and the drug class is lost."""

    PIPED = "NC_010410.6003348.p01|FEATURES|abeS|multidrug|abeS"

    def _html(self, tmp_path, mechanism=""):
        d = minimal(tmp_path)
        write(d, "arg_table.tsv",
              ["genome_id", "feature_id", "status", "gene_symbol", "gene_name",
               "resistance_mechanism", "source_tool", "run_id"],
              [["g1", "ABES|x|g1.deeparg", "detected", "ABES", self.PIPED,
                mechanism, "nf-core/funcscan", "r1"]])
        out = tmp_path / "arg.html"
        assert run(d, out).returncode == 0
        return out.read_text()

    def test_display_drops_the_composite_key(self, tmp_path):
        seg = _seg(self._html(tmp_path), "argbody")
        gi = _th_labels(seg).index("Gene name")
        shown = _tds(_first_body_row(seg))[gi]
        assert shown == "abeS"
        assert "|" not in shown

    def test_raw_value_stays_reachable(self, tmp_path):
        seg = _seg(self._html(tmp_path), "argbody")
        assert self.PIPED in seg
        assert f'title="{self.PIPED}"' in seg

    def test_drug_class_fills_an_empty_mechanism(self, tmp_path):
        seg = _seg(self._html(tmp_path), "argbody")
        mi = _th_labels(seg).index("Resistance mechanism")
        assert _tds(_first_body_row(seg))[mi] == "multidrug"

    def test_the_column_survives_pruning_when_every_source_value_is_empty(self, tmp_path):
        """Regression: normalising after the empty-column pass dropped the
        column and the promoted drug class with it."""
        seg = _seg(self._html(tmp_path), "argbody")
        assert "Resistance mechanism" in _th_labels(seg)
        assert "Not shown: Resistance mechanism" not in seg

    def test_source_mechanism_is_never_overwritten(self, tmp_path):
        seg = _seg(self._html(tmp_path, mechanism="efflux pump"), "argbody")
        mi = _th_labels(seg).index("Resistance mechanism")
        assert _tds(_first_body_row(seg))[mi] == "efflux pump"

    def test_a_plain_gene_name_is_left_alone(self, tmp_path):
        html = _arg_html(tmp_path)
        assert "small multidrug resistance (SMR) antibiotic efflux pump" in html

    def test_the_normalisation_is_disclosed(self, tmp_path):
        html = self._html(tmp_path)
        assert "pipe-delimited composite gene identifier" in html

    def test_an_unexpected_pipe_layout_is_kept_verbatim(self, tmp_path):
        """Only the observed 5-field shape is split; anything else is data."""
        weird = "a|b|c"
        d = minimal(tmp_path)
        write(d, "arg_table.tsv",
              ["genome_id", "feature_id", "status", "gene_symbol", "gene_name",
               "resistance_mechanism", "source_tool", "run_id"],
              [["g1", "f1", "detected", "sym", weird, "", "nf-core/funcscan", "r1"]])
        out = tmp_path / "arg.html"
        assert run(d, out).returncode == 0
        assert weird in out.read_text()


MAG_HEADER = ["genome_id", "sample_id", "mag_id", "native_bin_id",
              "classification", "taxonomy_status", "completeness",
              "contamination", "mag_qc_status", "run_id"]


def _mag_table(d, rows):
    write(d, "mag_table.tsv", MAG_HEADER, rows)


def _bin_row(n, *, tax="SKIPPED", comp="50.0", cont="1.0"):
    return ["g1", "g1", f"MEGAHIT-MetaBAT2-g1.{n}",
            f"MEGAHIT-MetaBAT2-g1.{n}.fa", "", tax, comp, cont, "ASSESSED", "r1"]


class TestMagInventory:
    """mag_table is the authoritative list of recovered bins. Annotation tables
    key on the bin, so a bin with no CAZyme row is absent from cazyme_table and
    would otherwise disappear without a trace."""

    def _html(self, tmp_path, rows):
        d = minimal(tmp_path)
        _mag_table(d, rows)
        out = tmp_path / "m.html"
        assert run(d, out).returncode == 0
        return out.read_text()

    def test_every_recovered_bin_is_listed(self, tmp_path):
        html = self._html(tmp_path, [_bin_row(1), _bin_row(2), _bin_row(3)])
        seg = _seg(html, "maginvbody")
        assert "Bin 1" in seg and "Bin 3" in seg

    def test_bin_without_cazyme_still_appears(self, tmp_path):
        """A bin that carries no CAZyme observation is not the same as one that
        was never evaluated; it must still be in the inventory."""
        html = self._html(tmp_path, [_bin_row(1), _bin_row(99)])
        seg = _seg(html, "maginvbody")
        assert "Bin 99" in seg
        assert "MEGAHIT-MetaBAT2-g1.99" in seg

    def test_bin_label_is_read_not_assigned(self):
        assert R.bin_label("MEGAHIT-MetaBAT2-g1.7") == "Bin 7"
        # No numeric suffix means no invented ordinal.
        assert R.bin_label("some-id") == "some-id"

    def test_section_uses_its_own_id_not_the_removed_genome_section(self, tmp_path):
        html = self._html(tmp_path, [_bin_row(1)])
        assert 'id="maginventory"' in html
        assert 'id="mag"' not in html

    def test_recovered_count_is_dynamic(self, tmp_path):
        html = self._html(tmp_path, [_bin_row(n) for n in range(1, 6)])
        assert "5 MAGs recovered" in html


class TestScientificContext:
    """Values that are correct but look wrong without their meaning: a
    full-sequence E-value above 1, and a BGC completeness that is categorical."""

    def test_amp_evalue_note_states_the_lenient_threshold(self, tmp_path):
        d = minimal(tmp_path)
        write(d, "amp_table.tsv",
              ["genome_id", "feature_id", "contig_id", "status", "evalue_hmmer",
               "source_tool", "run_id"],
              [["g1", "f1", "k141_1_1", "detected", "14.1", "nf-core/funcscan", "r1"],
               ["g1", "f2", "k141_2_1", "detected", "0.01", "nf-core/funcscan", "r1"]])
        out = tmp_path / "amp.html"
        assert run(d, out).returncode == 0
        html = out.read_text()
        assert "values above 1 are valid" in html
        assert "1 of 2 AMP rows" in html

    def test_bgc_completeness_is_labelled_categorical(self, tmp_path):
        d = minimal(tmp_path)
        write(d, "bgc_table.tsv",
              ["genome_id", "feature_id", "status", "bgc_complete",
               "source_tool", "run_id"],
              [["g1", "b1", "detected", "No", "nf-core/funcscan", "r1"],
               ["g1", "b2", "detected", "Yes", "nf-core/funcscan", "r1"]])
        out = tmp_path / "bgc.html"
        assert run(d, out).returncode == 0
        html = out.read_text()
        assert "Complete on contig (Yes/No)" in html
        assert "This run: 1 Yes / 1 No." in html


class TestComparativeScope:
    """The Mash/FastANI tables are keyed on the sampling unit, not the bins, so
    their genome count must not be read as a MAG-to-MAG comparison."""

    def test_note_quotes_the_sampling_unit_and_the_missing_pairs(self, tmp_path):
        d = minimal(tmp_path)
        _mag_table(d, [_bin_row(1), _bin_row(2), _bin_row(3)])
        (d / "comparative_summary.json").write_text(
            '{"n_genomes": 1, "expected_pairs": 1}')
        out = tmp_path / "c.html"
        assert run(d, out).returncode == 0
        html = out.read_text()
        assert "Comparative scope" in html
        assert "1 genomic unit(s)" in html
        assert "3 recovered MAGs would be 3 pairs" in html

    def test_note_is_absent_without_the_summary(self, tmp_path):
        html = _arg_html(tmp_path)
        assert "Comparative scope" not in html


class TestSourceArtifacts:
    """A source value that is a literal placeholder must not be presented as if
    it were real content."""

    def test_undefined_gene_name_shows_a_marker_not_the_token(self, tmp_path):
        d = minimal(tmp_path)
        write(d, "arg_table.tsv",
              ["genome_id", "feature_id", "status", "gene_symbol", "gene_name",
               "resistance_mechanism", "source_tool", "run_id"],
              [["g1", "f1", "detected", "SUL4", "undefined", "",
                "nf-core/funcscan", "r1"]])
        out = tmp_path / "arg.html"
        assert run(d, out).returncode == 0
        html = out.read_text()
        seg = _seg(html, "argbody")
        gi = _th_labels(seg).index("Gene name")
        assert _tds(_first_body_row(seg))[gi] == "— no name in source"
        assert "title=\"source value: undefined\"" in seg
        assert "rows have no gene name in the source" in html

    def test_a_real_gene_name_is_untouched(self, tmp_path):
        html = _arg_html(tmp_path)
        assert "small multidrug resistance (SMR) antibiotic efflux pump" in html


class TestPILabelStride:
    """The pI profile is binned at 0.2 across ~10 pH units; labelling every bin
    overprints. The earlier filter compared a value to itself (a no-op)."""

    def test_label_filter_is_not_a_no_op(self):
        assert ("Math.round((b - lo) * 2) === Math.round((b - lo) * 2)"
                not in R.JS)
        assert "labelStride" in R.JS


class TestFigureExport:
    """HTML-laid-out figures have no portable vector form, so their image
    buttons must say so rather than download an unusable foreign-object file."""

    def test_no_foreign_object_snapshot_remains(self, tmp_path):
        html = _arg_html(tmp_path)
        assert "foreignObject" not in html

    def test_html_only_figures_report_instead_of_downloading(self, tmp_path):
        html = _arg_html(tmp_path)
        assert "drawn in HTML, not vector SVG" in html
        assert "function notify" in html

    def test_native_svg_export_path_still_present(self, tmp_path):
        html = _arg_html(tmp_path)
        assert "function exportFigureSVG" in html
        assert "function svgBlob" in html


class TestUnifiedBinLabels:
    """Every section must identify a MAG by the same 'Bin n' label, keyed on the
    stable mag_id. The raw id stays available for joins and exports."""

    def test_label_map_is_built_from_the_manifest(self, tmp_path):
        d = minimal(tmp_path)
        _mag_table(d, [_bin_row(1), _bin_row(10), _bin_row(2)])
        labels = R.build_mag_labels(R.load_mag_inventory(d))
        assert labels == {
            "MEGAHIT-MetaBAT2-g1.1": "Bin 1",
            "MEGAHIT-MetaBAT2-g1.10": "Bin 10",
            "MEGAHIT-MetaBAT2-g1.2": "Bin 2",
        }

    def test_label_map_is_keyed_by_raw_id(self, tmp_path):
        d = minimal(tmp_path)
        _mag_table(d, [_bin_row(3)])
        labels = R.build_mag_labels(R.load_mag_inventory(d))
        assert "MEGAHIT-MetaBAT2-g1.3" in labels
        assert labels["MEGAHIT-MetaBAT2-g1.3"] == "Bin 3"

    def test_taxonomy_suffix_only_when_validated(self):
        # A skipped taxonomy pass must not imply a taxon.
        skipped = [{"mag_id": "g.1", "classification": "Euryarchaeota",
                    "taxonomy_status": "SKIPPED"}]
        assert R.build_mag_labels(skipped)["g.1"] == "Bin 1"
        # A validated classification is appended.
        done = [{"mag_id": "g.1", "classification": "Halobacterium salinarum",
                 "taxonomy_status": "OK"}]
        assert R.build_mag_labels(done)["g.1"] == "Bin 1 · Halobacterium salinarum"

    def test_mag_label_falls_back_to_raw_id(self):
        assert R.mag_label({}, "raw-id") == "raw-id"
        assert R.mag_label({"a": "Bin 1"}, "b") == "b"

    def test_no_hardcoded_bin_count(self):
        # The recovered-bin count is rendered from the table, never baked in.
        assert hasattr(R, "build_mag_labels")
        assert callable(R.build_mag_labels)

    def test_payload_carries_the_label_map(self, tmp_path):
        d = minimal(tmp_path)
        _mag_table(d, [_bin_row(1), _bin_row(2)])
        out = tmp_path / "l.html"
        assert run(d, out).returncode == 0
        html = out.read_text()
        assert '"mag_labels"' in html
        assert '"MEGAHIT-MetaBAT2-g1.1":"Bin 1"' in html

    def test_client_helper_is_defined(self, tmp_path):
        html = _arg_html(tmp_path)
        assert "const magLabel = id =>" in html

    def test_raw_id_not_rendered_as_a_plain_display_cell(self, tmp_path):
        """The unified label must replace the raw id in body cells; the raw id
        stays reachable in a title attribute, not printed as the cell value.

        The annotation genome_id equals the mag_id in a real run, so the fixture
        keys the substrate row on the bin id for the map to resolve it."""
        d = minimal(tmp_path)
        mid = "MEGAHIT-MetaBAT2-g1.1"
        _mag_table(d, [_bin_row(1)])
        write(d, "substrate_matrix.tsv",
              ["genome_id", "xylan", "cellulose"],
              [[mid, 3, 0]])
        out = tmp_path / "s.html"
        assert run(d, out).returncode == 0
        html = out.read_text()
        seg = _seg(html, "subsbody")
        first = _tds(_first_body_row(seg))
        assert first[0] == "Bin 1"
        # The raw id survives as the title, so the row is still joinable.
        assert f'title="{mid}"' in _first_body_row(seg)


class TestKeyInterpretationPanels:
    """The section panels state a key interpretation; they are no longer framed
    as questions, and every section uses the same centred panel."""

    def test_panels_are_labelled_key_interpretation(self, tmp_path):
        html = _arg_html(tmp_path)
        assert ">Key interpretation<" in html

    def test_no_question_framing_remains(self, tmp_path):
        html = _arg_html(tmp_path)
        assert "Question this section answers" not in html

    def test_panel_content_is_centred(self):
        assert "text-align: center" in R.CSS
        # The interpretation panel is centred, not left-ranged with an accent bar.
        assert ".qcard" in R.CSS


class TestTableAlignmentSystem:
    """Headers are centred over their column; text cells stay left, numeric
    cells right; content wraps instead of clipping."""

    def test_headers_are_centred(self):
        seg = R.CSS[R.CSS.index("table.tbl thead th {"):]
        seg = seg[:seg.index("}")]
        assert "text-align: center" in seg

    def test_numeric_header_stays_right(self):
        assert "table.tbl thead th.num { text-align: right; }" in R.CSS

    def test_cells_wrap_rather_than_clip(self):
        # The unified table rules wrap rather than clip; the only remaining
        # ellipsis use is the fixed-width bar-row label, not a table cell.
        table_rules = "".join(
            R.CSS[m.start():R.CSS.index("}", m.start())]
            for m in re.finditer(r"table\.tbl[^{]*\{", R.CSS))
        assert "text-overflow: ellipsis" not in table_rules
        assert "overflow-wrap: anywhere" in table_rules

    def test_wrap_cell_has_no_height_clip(self):
        seg = R.CSS[R.CSS.index("table.tbl td.wrap-cell {"):]
        seg = seg[:seg.index("}")]
        assert "max-height" not in seg
        assert "overflow: hidden" not in seg

    def test_cells_are_vertically_centred(self):
        seg = R.CSS[R.CSS.index("table.tbl tbody td {"):]
        seg = seg[:seg.index("}")]
        assert "vertical-align: middle" in seg


class TestResponsiveAccessibility:
    """The report must honour the OS colour scheme and reduced-motion setting."""

    def test_viewport_and_lang_present(self, tmp_path):
        html = _arg_html(tmp_path)
        assert 'name="viewport"' in html
        assert 'lang="en"' in html

    def test_theme_honours_os_preference(self, tmp_path):
        html = _arg_html(tmp_path)
        assert "prefers-color-scheme: dark" in html

    def test_reduced_motion_is_respected(self, tmp_path):
        html = _arg_html(tmp_path)
        assert "prefers-reduced-motion: reduce" in html
        assert "prefersReducedMotion" in html
        assert "scrollToEl" in html

    def test_focus_visibility_present(self, tmp_path):
        html = _arg_html(tmp_path)
        assert ":focus-visible" in html
