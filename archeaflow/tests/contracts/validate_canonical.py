#!/usr/bin/env python3
"""
validate_canonical.py — check a canonical dataset against the contracts.

This is the L8 layer described in docs/VALIDATION.md: it runs against real
canonical output, not fixtures, and it asserts the C-* invariants in
docs/DATA_CONTRACTS.md rather than the behaviour of any one builder.

It reads only published tables. It does not import the builders, so it cannot
share a bug with them — a builder and its own unit tests can agree with each
other and both be wrong, which is how the gene_id defect survived.

Usage:
    python3 validate_canonical.py results_real_5_final_confirmation
    python3 validate_canonical.py <run_dir> --dbcan-dir <run_dir>/annotation/dbcan

Exit status is 0 when every check passes, 1 otherwise, so it can be wired into
CI or a Makefile.
"""

import argparse
import csv
import hashlib
import sys
from collections import Counter, defaultdict
from pathlib import Path


# ---------------------------------------------------------------------------
# Result collection
# ---------------------------------------------------------------------------

class Report:
    """Collects check outcomes so the summary can be printed in one place."""

    def __init__(self):
        self.rows = []

    def add(self, check, status, detail=""):
        self.rows.append((check, status, detail))

    def ok(self, check, condition, detail=""):
        self.add(check, "PASS" if condition else "FAIL", detail)

    def skip(self, check, reason):
        self.add(check, "SKIP", reason)

    def print_summary(self):
        width = max(len(c) for c, _, _ in self.rows)
        print(f"{'CHECK'.ljust(width)}  STATUS  DETAIL")
        print("-" * (width + 40))
        for check, status, detail in self.rows:
            print(f"{check.ljust(width)}  {status:<6}  {detail}")
        print("-" * (width + 40))

        counts = Counter(status for _, status, _ in self.rows)
        print(f"{counts['PASS']} passed, {counts['FAIL']} failed, {counts['SKIP']} skipped")

        # A run in which nothing could be checked is not a passing run. Reporting
        # success here would be the "green because it did not look" failure that
        # docs/VALIDATION.md exists to prevent.
        if counts["PASS"] == 0:
            print("NO CHECKS RAN — treating as failure. Is this the right directory?")
            return False

        return counts["FAIL"] == 0


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------

def read_table(path):
    """
    Read a TSV into a list of dicts, or return None when it does not exist.

    Lines beginning with "#" are skipped: the CAZyme matrices carry a
    provenance header recording their tier and level, and reading it as data
    would produce a phantom first row.
    """
    if not path.exists():
        return None
    with open(path, newline="") as handle:
        lines = [line for line in handle if not line.startswith("#")]
    return list(csv.DictReader(lines, delimiter="\t"))


def read_header(path):
    """A TSV's column names, or None when the file does not exist.

    Header-only tables are valid data (a validated zero), so a check that needs
    the frozen column contract cannot rely on the first data row existing.
    """
    if not path.exists():
        return None
    with open(path, newline="") as handle:
        for line in handle:
            if not line.startswith("#"):
                return next(csv.reader([line], delimiter="\t"), None)
    return None


def read_matrix_tier(path):
    """Return the tier recorded in a matrix's provenance header, or None."""
    if not path.exists():
        return None
    with open(path) as handle:
        first = handle.readline()
    if not first.startswith("#"):
        return None
    for part in first.lstrip("#").split(";"):
        key, _, value = part.partition("=")
        if key.strip() == "tier":
            return value.strip()
    return None


def load_canonical(canonical_dir):
    """Load every canonical table we know how to check. Missing ones stay None."""
    names = [
        "genome_table", "gene_table", "protein_table", "qc_table",
        "cazyme_table", "cazyme_matrix", "substrate_matrix", "taxonomy_table",
        "cazyme_presence_absence",
        "cazyme_matrix_resolved", "cazyme_presence_absence_resolved",
        "sulfatase_table",
        "sulfatase_matrix", "sulfatase_presence_absence",
        "sulfatase_family_matrix", "sulfatase_family_presence_absence",
        "cgc_annotation_matrix", "cgc_summary_matrix",
        "proteome_table", "proteome_pi_profile", "ssu_heterogeneity_table",
        "cgc_gene_table",
        "amp_table", "arg_table", "bgc_table",
        "mag_table",
        "taxonomic_profile_table", "taxonomic_profile_status",
    ]
    return {name: read_table(canonical_dir / f"{name}.tsv") for name in names}


def load_id_manifest(canonical_dir):
    """The genome_id universe from the manifest the builders were given.

    ``genome_ids.tsv`` is the ``genome_id<TAB>staged_filename`` manifest the
    Nextflow layer writes from channel ``meta`` and hands to every builder as
    ``--id-manifest``; CANONICAL_TABLES republishes it beside the tables so a
    finished run can be checked without the work directory.

    It — not genome_table — is the authoritative identity universe, because it
    covers every sample in the run. genome_table only holds samples that
    produced a QUAST+CheckM2 row, so a raw-reads sample that was binned into
    MAGs is legitimately absent from it while still being a real, identified
    sample. Returns None when the run published no manifest.
    """
    path = Path(canonical_dir) / "genome_ids.tsv"
    if not path.is_file():
        return None
    ids = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            ids.add(line.split("\t", 1)[0].strip())
    return ids or None


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def check_identity(tables, report):
    """C-IDENT: every table covers the same genome universe."""
    genome = tables["genome_table"]
    if genome is None:
        report.skip("C-IDENT genome universe", "genome_table.tsv absent")
        return

    reference = {row["genome_id"] for row in genome}
    for name in ("gene_table", "protein_table", "qc_table",
                 "cazyme_table", "cazyme_matrix", "substrate_matrix"):
        rows = tables[name]
        if rows is None:
            report.skip(f"C-IDENT universe: {name}", "table absent")
            continue
        universe = {row["genome_id"] for row in rows}
        report.ok(f"C-IDENT universe: {name}",
                  universe == reference,
                  f"{len(universe)} genomes"
                  + ("" if universe == reference else f", differs: {sorted(universe ^ reference)}"))


def check_gene_protein_join(tables, report):
    """C-IDENT: the documented (sample_id, gene_id) key must actually resolve."""
    gene, protein = tables["gene_table"], tables["protein_table"]
    if gene is None or protein is None:
        report.skip("gene <-> protein 1:1", "gene_table or protein_table absent")
        return

    gene_keys = {(r["sample_id"], r["gene_id"]) for r in gene}
    protein_keys = {(r["sample_id"], r["gene_id"]) for r in protein}
    shared = gene_keys & protein_keys

    report.ok("gene <-> protein 1:1", gene_keys == protein_keys,
              f"{len(shared)} of {len(protein_keys)} protein keys matched")
    report.ok("gene key unique", len(gene_keys) == len(gene), f"{len(gene)} rows")
    report.ok("protein key unique", len(protein_keys) == len(protein), f"{len(protein)} rows")

    if "gff_id" in (gene[0] if gene else {}):
        report.ok("gene_id is the FASTA form",
                  all("_" in r["gene_id"] and r["gene_id"].startswith(r["seq_id"]) for r in gene),
                  "gene_id begins with seq_id")
    else:
        report.add("gene_id is the FASTA form", "FAIL",
                   "gff_id column absent — build_gene_table.py not updated")


def check_cazyme_foreign_key(tables, report):
    """C-IDENT: every CAZyme row must reach a gene."""
    gene, cazyme = tables["gene_table"], tables["cazyme_table"]
    if gene is None or cazyme is None:
        report.skip("cazyme -> gene FK", "gene_table or cazyme_table absent")
        return

    gene_keys = {(r["sample_id"], r["gene_id"]) for r in gene}
    orphans = {(r["sample_id"], r["gene_id"]) for r in cazyme} - gene_keys
    report.ok("cazyme -> gene FK", not orphans,
              f"{len(orphans)} orphan gene(s)"
              + (f", e.g. {sorted(orphans)[:2]}" if orphans else ""))


def check_protein_sequences(tables, report):
    """PROTEIN: hashes, lengths and canonicalisation rules."""
    protein = tables["protein_table"]
    if protein is None:
        report.skip("PROTEIN sequence integrity", "protein_table absent")
        return

    bad_hash = bad_length = internal_stop = 0
    for row in protein:
        sequence = row["sequence"]
        if hashlib.sha256(sequence.encode()).hexdigest() != row["sequence_sha256"]:
            bad_hash += 1
        if len(sequence) != int(row["sequence_length"]):
            bad_length += 1
        if "*" in sequence:
            internal_stop += 1

    report.ok("PROTEIN sha256 recomputed", bad_hash == 0, f"{len(protein)} verified")
    report.ok("PROTEIN length matches", bad_length == 0)
    report.ok("PROTEIN no internal stops", internal_stop == 0)


def check_coordinates_vs_protein_length(tables, report):
    """
    Independent cross-check between the GFF coordinate table and the FASTA
    translation. For a complete CDS:

        gene_length (nt) == (sequence_length + 1) * 3

    The +1 is the stop codon, which canonicalisation strips from the protein.
    Genes flagged partial sit at a contig edge and legitimately break this, so
    they are excluded rather than counted as failures.

    This check only became possible once the gene <-> protein key resolved.
    """
    gene, protein = tables["gene_table"], tables["protein_table"]
    if gene is None or protein is None:
        report.skip("CDS coords <-> protein length", "gene_table or protein_table absent")
        return

    lengths = {(r["sample_id"], r["gene_id"]): int(r["sequence_length"]) for r in protein}

    complete = disagreeing = partial = 0
    for row in gene:
        key = (row["sample_id"], row["gene_id"])
        if key not in lengths:
            continue
        if (row.get("partial") or "00") != "00":
            partial += 1
            continue
        complete += 1
        if int(row["gene_length"]) != (lengths[key] + 1) * 3:
            disagreeing += 1

    if complete == 0:
        # Nothing was comparable — almost always because the gene <-> protein
        # key did not resolve. Reporting PASS on zero comparisons would hide
        # exactly the defect this check exists to catch.
        report.add("CDS coords <-> protein length", "FAIL",
                   "0 genes comparable — the gene <-> protein join produced no matches")
        return

    report.ok("CDS coords <-> protein length", disagreeing == 0,
              f"{complete - disagreeing}/{complete} complete genes agree, "
              f"{partial} partial excluded")


def rows_in_tier(cazyme, tier):
    """
    Select the cazyme_table rows belonging to one evidence tier.

    Mirrors build_cazyme_matrix.select_tier, but is written independently here:
    a validator that imported the builder could share a bug with it, and this
    check exists precisely to catch that.
    """
    def is_true(row, column):
        return str(row.get(column, "")).strip().lower() == "true"

    if tier == "all":
        return cazyme
    resolved = [r for r in cazyme if not is_true(r, "unclassified_family")]
    if tier == "resolved":
        return resolved
    return [r for r in resolved if is_true(r, "consensus_call")]


def check_count_matrix(tables, report, canonical_dir):
    """
    C-COUNT: each matrix must equal counts derived from its OWN tier's rows.

    Since schema 0.5.0 a matrix counts a subset of cazyme_table, so comparing
    it against the whole table is wrong by construction. The tier comes from
    the matrix's own provenance header, not from an assumption here.
    """
    cazyme = tables["cazyme_table"]
    if cazyme is None:
        report.skip("C-COUNT matrix <-> table", "cazyme_table absent")
        return

    pairs = [
        ("cazyme_matrix", "cazyme_matrix.tsv"),
        ("cazyme_matrix_resolved", "cazyme_matrix_resolved.tsv"),
    ]

    for name, filename in pairs:
        matrix = tables.get(name)
        if matrix is None:
            report.skip(f"C-COUNT: {name}", "matrix absent")
            continue

        tier = read_matrix_tier(canonical_dir / filename)
        if tier is None:
            report.add(f"C-COUNT: {name}", "FAIL",
                       "no tier in the provenance header — cannot verify against "
                       "the right rows")
            continue

        # The level is in the header too, but deriving it from the data is
        # stronger: find which column of cazyme_table reproduces this matrix's
        # feature set exactly.
        features = [c for c in matrix[0] if c != "genome_id"]
        rows = rows_in_tier(cazyme, tier)

        # Ordered finest-first: cazy_subfamily is the canonical storage level
        # since schema 0.6.0, with base_family and cazy_class derived from it.
        candidates = ["cazy_subfamily", "base_family", "cazyme_family", "cazy_class"]
        level = None
        for candidate in candidates:
            if candidate not in (cazyme[0] if cazyme else {}):
                continue
            if {r[candidate] for r in rows if r[candidate]} == set(features):
                level = candidate
                break

        if level is None:
            report.add(f"C-COUNT: {name}", "FAIL",
                       f"matrix features match no level of cazyme_table "
                       f"(tier={tier}, {len(features)} features)")
            continue

        derived = defaultdict(Counter)
        for row in rows:
            derived[row["genome_id"]][row[level]] += 1

        disagreeing = 0
        for row in matrix:
            for feature in features:
                declared = int(float(row[feature])) if row[feature] not in ("", "NA") else 0
                if declared != derived[row["genome_id"]][feature]:
                    disagreeing += 1

        report.ok(f"C-COUNT: {name}", disagreeing == 0,
                  f"tier={tier} level={level}, {len(matrix) * len(features)} cells")


def check_presence_absence(tables, report):
    """C-PA: each P/A matrix must equal (count > 0) of its own count matrix."""
    for count_name, pa_name in [
        ("cazyme_matrix", "cazyme_presence_absence"),
        ("cazyme_matrix_resolved", "cazyme_presence_absence_resolved"),
    ]:
        count, pa = tables.get(count_name), tables.get(pa_name)
        if count is None or pa is None:
            report.skip(f"C-PA: {pa_name}", "count or P/A matrix absent")
            continue

        if list(count[0].keys()) != list(pa[0].keys()):
            report.add(f"C-PA: {pa_name}", "FAIL", "feature universes differ")
            continue
        if [r["genome_id"] for r in count] != [r["genome_id"] for r in pa]:
            report.add(f"C-PA: {pa_name}", "FAIL", "genome universes differ")
            continue

        features = [c for c in count[0] if c != "genome_id"]
        bad = 0
        for count_row, pa_row in zip(count, pa):
            for feature in features:
                expected = 1 if float(count_row[feature]) > 0 else 0
                if int(float(pa_row[feature])) != expected:
                    bad += 1
        report.ok(f"C-PA: {pa_name}", bad == 0,
                  f"{len(count) * len(features)} cells")


def check_tier_universes(tables, report):
    """Both tiers must cover the same genomes, even where features differ."""
    a, b = tables.get("cazyme_matrix"), tables.get("cazyme_matrix_resolved")
    if a is None or b is None:
        report.skip("tiers share a genome universe", "a matrix is absent")
        return
    ga = [r["genome_id"] for r in a]
    gb = [r["genome_id"] for r in b]
    report.ok("tiers share a genome universe", ga == gb,
              f"{len(ga)} genomes")


def check_substrate(tables, report):
    """The substrate join, and the columns that make its universe legible."""
    cazyme = tables["cazyme_table"]
    if cazyme is None:
        report.skip("CAZYME substrate", "cazyme_table absent")
        return

    columns = cazyme[0].keys()
    if "substrate_evidence" not in columns:
        report.add("CAZYME substrate_evidence present", "FAIL",
                   "column absent — build_cazyme_table.py not updated")
        return

    report.ok("CAZYME substrate_evidence present", True)

    populated = sum(1 for r in cazyme if (r["substrate"] or "").strip() not in ("", "NA"))
    report.ok("CAZYME substrate populated", populated > 0,
              f"{populated} of {len(cazyme)} rows")

    breakdown = Counter(r["substrate_evidence"] for r in cazyme)
    report.add("CAZYME substrate_evidence breakdown", "INFO",
               ", ".join(f"{k}={v}" for k, v in sorted(breakdown.items())))

    # Every row carrying a substrate must say the evidence supports one.
    inconsistent = sum(
        1 for r in cazyme
        if (r["substrate"] or "").strip() not in ("", "NA")
        and r["substrate_evidence"] not in ("dbcan_sub", "dbcan_sub_unpaired")
    )
    report.ok("substrate agrees with its evidence", inconsistent == 0,
              f"{inconsistent} inconsistent row(s)")

    if "domain_start" in columns:
        with_coords = sum(1 for r in cazyme if (r["domain_start"] or "").strip() not in ("", "NA"))
        report.ok("CAZYME domain coordinates present", with_coords > 0,
                  f"{with_coords} of {len(cazyme)} rows")
    else:
        report.add("CAZYME domain coordinates present", "FAIL", "domain_start column absent")


def check_cazyme_aggregation(tables, report):
    """
    C-AGG for the CAZyme hierarchy: cazy_subfamily aggregates to base_family.

    Re-derived from the table rather than trusting the builder's own assertion —
    a builder and its internal check can share a bug, and this validator exists
    to catch that. Mirrors the sulfatase check.
    """
    cazyme = tables.get("cazyme_table")
    if cazyme is None:
        report.skip("C-AGG: cazyme hierarchy", "cazyme_table absent")
        return

    columns = cazyme[0].keys()
    if "cazy_subfamily" not in columns:
        report.add("CAZYME cazy_subfamily present", "FAIL",
                   "column absent — build_cazyme_table.py not updated to 0.6.0")
        return
    report.ok("CAZYME cazy_subfamily present", True, f"{len(cazyme)} rows")

    # Every subfamily token must begin with its own base family: GH13_49 under
    # GH13. A token that does not is the split having gone wrong.
    mismatched = sum(
        1 for r in cazyme
        if r["base_family"] and r["cazy_subfamily"]
        and not r["cazy_subfamily"].startswith(r["base_family"])
    )
    report.ok("CAZYME subfamily matches its family", mismatched == 0,
              f"{mismatched} mismatched row(s)")

    # Aggregation, derived independently from the table.
    for tier_name, matrix_name in [("consensus", "cazyme_matrix"),
                                   ("resolved", "cazyme_matrix_resolved")]:
        matrix = tables.get(matrix_name)
        if matrix is None:
            report.skip(f"C-AGG: {matrix_name}", "matrix absent")
            continue

        rows = rows_in_tier(cazyme, tier_name)
        features = [c for c in matrix[0] if c != "genome_id"]

        # Only meaningful when the matrix is at subfamily level.
        if not {r["cazy_subfamily"] for r in rows if r["cazy_subfamily"]} == set(features):
            report.skip(f"C-AGG: {matrix_name}",
                        "matrix is not at cazy_subfamily level")
            continue

        derived = defaultdict(Counter)
        for row in rows:
            derived[row["genome_id"]][row["base_family"]] += 1

        bad = 0
        for row in matrix:
            genome = row["genome_id"]
            for base in derived[genome]:
                parts = {r["cazy_subfamily"] for r in rows
                         if r["genome_id"] == genome and r["base_family"] == base}
                summed = sum(int(float(row[p])) for p in parts if p in row)
                if summed != derived[genome][base]:
                    bad += 1
        report.ok(f"C-AGG: {matrix_name}", bad == 0,
                  f"tier={tier_name}, {len(features)} features")


def check_sulfatase(tables, report):
    """
    SULFATASE: identity, the subfamily-token rule, and C-AGG across matrices.

    C-AGG is re-derived here from the table rather than trusting the builder's
    own assertion — a builder and its internal check can share a bug, and this
    validator exists to catch that.
    """
    table = tables.get("sulfatase_table")
    if table is None:
        report.skip("SULFATASE table", "sulfatase_table absent")
        return

    columns = table[0].keys()
    if "sulfatase_subfamily_token" not in columns:
        report.add("SULFATASE subfamily token present", "FAIL",
                   "column absent — build_sulfatase_table.py not updated")
        return
    report.ok("SULFATASE subfamily token present", True, f"{len(table)} rows")

    # Every token must begin with its own family: S1_8 under S1, S3 under S3.
    # A token that does not is the family/subfamily split having gone wrong.
    mismatched = sum(
        1 for r in table
        if r["sulfatase_family"] and r["sulfatase_subfamily_token"]
        and not r["sulfatase_subfamily_token"].startswith(r["sulfatase_family"])
    )
    report.ok("SULFATASE token matches its family", mismatched == 0,
              f"{mismatched} mismatched row(s)")

    subfamily = tables.get("sulfatase_matrix")
    family = tables.get("sulfatase_family_matrix")
    if subfamily is None or family is None:
        report.skip("C-AGG: sulfatase", "a sulfatase matrix is absent")
        return

    # Family membership from the table, never from string prefixes: a token
    # such as S1_4.1.1 is not safely matched by prefix logic.
    members = defaultdict(set)
    for r in table:
        if r["sulfatase_family"] and r["sulfatase_subfamily_token"]:
            members[r["sulfatase_family"]].add(r["sulfatase_subfamily_token"])

    subfamily_by_genome = {r["genome_id"]: r for r in subfamily}
    violations = 0
    for family_row in family:
        genome = family_row["genome_id"]
        sub_row = subfamily_by_genome.get(genome)
        if sub_row is None:
            violations += 1
            continue
        for family_name in (c for c in family_row if c != "genome_id"):
            declared = int(float(family_row[family_name]))
            summed = sum(
                int(float(sub_row[token]))
                for token in members.get(family_name, ())
                if token in sub_row
            )
            if declared != summed:
                violations += 1

    report.ok("C-AGG: family == sum of subfamilies", violations == 0,
              f"{len(family)} genomes x {len(family[0]) - 1} families")

    # Both levels must cover the same genomes.
    report.ok("sulfatase levels share a genome universe",
              [r["genome_id"] for r in subfamily] == [r["genome_id"] for r in family],
              f"{len(subfamily)} genomes")

    for count_name, pa_name in [
        ("sulfatase_matrix", "sulfatase_presence_absence"),
        ("sulfatase_family_matrix", "sulfatase_family_presence_absence"),
    ]:
        count, pa = tables.get(count_name), tables.get(pa_name)
        if count is None or pa is None:
            report.skip(f"C-PA: {pa_name}", "count or P/A matrix absent")
            continue
        if list(count[0].keys()) != list(pa[0].keys()):
            report.add(f"C-PA: {pa_name}", "FAIL", "feature universes differ")
            continue
        features = [c for c in count[0] if c != "genome_id"]
        bad = sum(
            1
            for count_row, pa_row in zip(count, pa)
            for feature in features
            if int(float(pa_row[feature])) != (1 if float(count_row[feature]) > 0 else 0)
        )
        report.ok(f"C-PA: {pa_name}", bad == 0, f"{len(count) * len(features)} cells")


def check_cgc(tables, report):
    """
    CGC: namespaced columns, C-AGGST consistency, and absence semantics.

    The layer reported zero clusters for every genome until 2026-08-23 because
    Prodigal's GFF and .faa used different identifier forms, so no CAZyme was
    ever typed in cgc.gff. The output was a wrong biological answer that looked
    like a legitimate negative. These checks exist so that a silent return to
    zero is visible rather than plausible.
    """
    summary = tables.get("cgc_summary_matrix")
    annotation = tables.get("cgc_annotation_matrix")

    if annotation is not None:
        features = [c for c in annotation[0] if c != "genome_id"]
        # Every column must be namespaced. A bare "GH13" is ambiguous the
        # moment a second vocabulary contains the same token.
        unnamespaced = [f for f in features if ":" not in f]
        report.ok("CGC annotation columns are namespaced", not unnamespaced,
                  f"{len(features)} features"
                  + (f", offending: {unnamespaced[:3]}" if unnamespaced else ""))

        # CGC identifiers are per-genome instances and must never be features.
        instance_columns = [f for f in features if f.upper().startswith("CGC")]
        report.ok("CGC ids are not used as features (C-INST)", not instance_columns,
                  f"{len(instance_columns)} instance column(s)")
    else:
        report.skip("CGC annotation matrix", "table absent")

    if summary is None:
        report.skip("CGC summary matrix", "table absent")
        return

    # C-AGGST: mean_genes_per_cgc == total_genes / n_cgcs, where defined.
    inconsistent = 0
    absent_handled = 0
    for row in summary:
        n_cgcs = int(float(row["n_cgcs"])) if row["n_cgcs"] not in ("", "NA") else 0
        mean_value = (row["mean_genes_per_cgc"] or "").strip()

        if n_cgcs == 0:
            # Averages over an empty set must be ABSENT, not zero.
            if mean_value not in ("", "NA"):
                inconsistent += 1
            else:
                absent_handled += 1
            continue

        total_genes = int(float(row["total_genes"]))
        if mean_value in ("", "NA"):
            inconsistent += 1
            continue
        if abs(float(mean_value) - total_genes / n_cgcs) > 0.001:
            inconsistent += 1

    report.ok("C-AGGST: mean_genes_per_cgc consistent", inconsistent == 0,
              f"{len(summary)} genomes"
              + (f", {absent_handled} zero-CGC handled as NA" if absent_handled else ""))

    # A genome with clusters must not report a zero-length average: that would
    # be the pre-fix failure mode reappearing in a different column.
    zero_lengths = sum(
        1 for row in summary
        if row["n_cgcs"] not in ("", "NA") and int(float(row["n_cgcs"])) > 0
        and (row["mean_cgc_length_bp"] or "").strip() in ("", "NA", "0", "0.0")
    )
    report.ok("CGC length statistics present where clusters exist",
              zero_lengths == 0, f"{zero_lengths} genome(s) with clusters but no length")

    total_cgcs = sum(int(float(r["n_cgcs"])) for r in summary
                     if r["n_cgcs"] not in ("", "NA"))
    report.add("CGC totals", "INFO",
               f"{total_cgcs} clusters across {len(summary)} genomes")


def parse_simple_yaml(text):
    """
    Read the flat two-level structure provenance.yml uses.

    Deliberately not PyYAML: validate_canonical.py has no third-party imports
    so it can run wherever the canonical data is, including a machine that only
    received the archived directory.
    """
    document = {}
    section = None
    subsection = None

    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue

        indent = len(raw) - len(raw.lstrip())
        line = raw.strip()

        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key, value = key.strip(), value.strip().strip('"')

        if indent == 0:
            section = key
            subsection = None
            document[section] = {} if not value else value
        elif indent == 2 and section:
            if value:
                if isinstance(document.get(section), dict):
                    document[section][key] = value
                subsection = None
            else:
                # An empty value is ambiguous in a flat two-level parser: it is
                # either a scalar with no content or the header of a nested
                # block. Record it as the empty string — the honest reading of
                # `key: ""` — and promote it to a dict only when a deeper line
                # actually arrives (the branch below).
                #
                # Recording {} unconditionally was wrong: `run_id_short: ""`
                # parsed as a dict, and check_provenance's set comparison then
                # raised "unhashable type: dict". That was harmless while this
                # script was only ever run by hand, and became a crash on every
                # run once CANONICAL_TABLES wired it in as a gate.
                subsection = key
                if isinstance(document.get(section), dict):
                    document[section][key] = ""
        elif indent >= 4 and section and subsection:
            if isinstance(document.get(section), dict) and document[section].get(subsection) == "":
                document[section][subsection] = {}
            document[section][subsection][key] = value

    return document


def _as_text(value):
    """Coerce a parsed provenance value to a string, never raising.

    `parse_simple_yaml` is a deliberately flat parser, so a value can come back
    as something other than a string — a nested block, a list, None. This
    validator is a workflow gate, and a gate that crashes on a malformed record
    replaces an actionable contract violation with a traceback. Anything that is
    not a usable scalar becomes the empty string, which every check here already
    treats as "missing" and therefore reports.
    """
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (dict, list, tuple, set)):
        return ""
    return str(value)


def check_provenance(tables, report, canonical_dir):
    """
    The canonical directory must be able to say what produced it.

    Checks, in order of what would actually mislead a reader:
      1. the file exists at all
      2. it names a run
      3. at least one database is FINGERPRINTED — not merely listed
      4. no database is silently missing its path
      5. the run_id in the tables matches the run_id here (when B is applied)
    """
    path = Path(canonical_dir) / "provenance.yml"

    if not path.is_file():
        report.add("provenance record present", "FAIL",
                   "canonical/provenance.yml absent — this dataset cannot say "
                   "which pipeline version or database produced it")
        return

    document = parse_simple_yaml(path.read_text())
    run = document.get("run", {})
    databases = document.get("databases", {})

    run_id = _as_text(run.get("run_id", ""))
    report.ok("provenance names a run", bool(run_id) and run_id != "stub",
              f"run_id={run_id[:8] or 'MISSING'}"
              + (" (STUB — not a real run)" if run_id == "stub" else ""))

    report.ok("provenance names a pipeline version",
              bool(_as_text(run.get("pipeline_version"))),
              _as_text(run.get("pipeline_version")) or "MISSING")

    # The check that would have caught the escaped-$ defect: a record listing
    # databases it could not find is worse than one listing none, because it
    # reads as "no database was used" rather than "we failed to look".
    if not databases:
        report.add("databases fingerprinted", "FAIL",
                   "no databases recorded at all")
    else:
        statuses = {name: entry.get("status", "?") for name, entry in databases.items()}
        fingerprinted = [n for n, s in statuses.items() if s == "FINGERPRINTED"]
        report.ok("databases fingerprinted", bool(fingerprinted),
                  f"{len(fingerprinted)} of {len(databases)}: "
                  + ", ".join(f"{n}={s}" for n, s in sorted(statuses.items())))

        # A path that still contains ${...} means Groovy interpolation failed
        # and the record is describing a string, not a directory.
        uninterpolated = [n for n, e in databases.items()
                          if "${" in str(e.get("path", ""))]
        report.ok("database paths are resolved", not uninterpolated,
                  f"{uninterpolated} carry an uninterpolated ${{...}}"
                  if uninterpolated else "no unresolved paths")

    # Cross-check against the tables, once they carry run_id (part B).
    # mag_table is excluded on purpose (MAG05-C): its run_id column carries the
    # MAG05 sub-run id the handoff declared, NOT this session's ARCHEAFLOW
    # stamp, so a cross-check against this run_id_short would always "mismatch".
    # The TaxProfiler tables (Stage 2I) are excluded for the same reason: their
    # run_id column carries the TaxProfiler sub-run id the handoff declared.
    #
    # _as_text matters here: this function gates a run, so a provenance record
    # with an unexpected shape must produce a reported violation, never a
    # traceback that hides the violation behind a crash.
    run_id_short = _as_text(run.get("run_id_short", ""))
    tables_with_run_id = [
        name for name, rows in tables.items()
        if name != "mag_table"
        and name not in ("taxonomic_profile_table", "taxonomic_profile_status")
        and rows and "run_id" in rows[0]
    ]

    if not tables_with_run_id:
        report.skip("tables match the provenance run",
                    "no table carries a run_id column yet")
        return

    # An absent run_id_short means the record declares no run to compare
    # against, so there is nothing to check — that is missing information, not a
    # contradiction, and it is reported as such rather than as a mismatch. The
    # "provenance names a run" check above still requires the record to identify
    # a run, so this cannot be used to pass off a record that names nothing.
    #
    # This is also what lets the CANONICAL_TABLES module test supply a fixed
    # provenance fixture: nf-test runs inside a real workflow, so the tables
    # carry that session's id and no static fixture could name it.
    if not run_id_short:
        report.skip("tables match the provenance run",
                    "provenance declares no run_id_short to compare against")
        return

    mismatched = []
    for name in tables_with_run_id:
        values = {_as_text(r.get("run_id")) for r in tables[name]}
        if values != {run_id_short}:
            mismatched.append(f"{name}={sorted(values)[:2]}")

    report.ok("tables match the provenance run", not mismatched,
              f"{len(tables_with_run_id)} table(s) checked against "
              f"run_id_short={run_id_short}"
              + (f"; mismatched: {mismatched}" if mismatched else ""))


def check_proteome(tables, report):
    """
    PROTEOME: the halophilic adaptation signature.

    The strongest check here is the cross-file one — the pI profile must
    account for exactly the proteins the summary counted. That is the same
    shape as C-COUNT for the matrices: a summary and its distribution derived
    from one source must agree, and if they drift, one of them is wrong in a
    way no single-file check would reveal.
    """
    proteome = tables.get("proteome_table")
    if proteome is None:
        report.skip("PROTEOME present", "proteome_table.tsv absent")
        return

    report.ok("PROTEOME present", True, f"{len(proteome)} genomes")

    # Every row must state which pKa set produced it. Over 600 have been
    # published and absolute pI is not comparable across sets, so a row without
    # this is a number nobody can situate.
    unstamped = sum(1 for r in proteome if not (r.get("pi_method") or "").strip())
    report.ok("PROTEOME pi_method stamped", unstamped == 0,
              f"{unstamped} row(s) without a pKa set")

    # Fractions are proportions of a residue count; outside [0,1] means the
    # denominator is wrong.
    fraction_columns = ["acidic_fraction", "basic_fraction", "lysine_fraction",
                        "asn_gln_fraction", "pi_below_5_fraction"]
    out_of_range = []
    for row in proteome:
        for column in fraction_columns:
            value = (row.get(column) or "").strip()
            if not value:
                continue
            if not 0.0 <= float(value) <= 1.0:
                out_of_range.append(f"{row['genome_id']}/{column}={value}")
    report.ok("PROTEOME fractions in [0,1]", not out_of_range,
              f"{len(out_of_range)} out of range" +
              (f": {out_of_range[:3]}" if out_of_range else ""))

    # Lysine is a subset of the basic residues it is reported apart from.
    # If it exceeds them the two are being counted over different denominators.
    inconsistent = sum(
        1 for r in proteome
        if (r.get("lysine_fraction") or "").strip() and (r.get("basic_fraction") or "").strip()
        and float(r["lysine_fraction"]) > float(r["basic_fraction"]) + 1e-9
    )
    report.ok("PROTEOME lysine <= basic", inconsistent == 0,
              f"{inconsistent} row(s) where K exceeds K+R")

    # n_proteins must match what PROTEIN actually holds for that genome.
    protein = tables.get("protein_table")
    if protein is None:
        report.skip("PROTEOME n_proteins matches PROTEIN", "protein_table absent")
    else:
        counted = Counter(r["genome_id"] for r in protein)
        mismatched = [
            f"{r['genome_id']}: {r['n_proteins']} vs {counted[r['genome_id']]}"
            for r in proteome
            if int(r["n_proteins"]) != counted[r["genome_id"]]
        ]
        report.ok("PROTEOME n_proteins matches PROTEIN", not mismatched,
                  f"{len(proteome)} genomes" +
                  (f"; mismatched: {mismatched[:2]}" if mismatched else ""))

    # The cross-file invariant: the profile is a partition of the proteome.
    profile = tables.get("proteome_pi_profile")
    if profile is None:
        report.skip("PROTEOME profile accounts for every protein",
                    "proteome_pi_profile.tsv absent")
        return

    binned = defaultdict(int)
    for row in profile:
        binned[row["genome_id"]] += int(row["protein_count"])

    mismatched = [
        f"{r['genome_id']}: summary {r['n_proteins']}, profile {binned[r['genome_id']]}"
        for r in proteome
        if binned[r["genome_id"]] != int(r["n_proteins"])
    ]
    report.ok("PROTEOME profile accounts for every protein", not mismatched,
              f"{sum(binned.values())} proteins binned across {len(binned)} genomes" +
              (f"; {mismatched[:2]}" if mismatched else ""))

    # Both files must describe the same genomes (C-IDENT across the pair).
    report.ok("PROTEOME profile shares the genome universe",
              set(binned) == {r["genome_id"] for r in proteome},
              f"{len(binned)} genomes")


def check_ssu_heterogeneity(tables, report):
    """
    SSU: intragenomic 16S heterogeneity.

    Checks the arithmetic that ties the row together, and the absence semantics
    the contract requires: counts over an empty set are zero, maxima over an
    empty set are absent. A single-copy genome reporting 0% divergence would be
    a claim rather than a measurement.
    """
    ssu = tables.get("ssu_heterogeneity_table")
    if ssu is None:
        report.skip("SSU heterogeneity present", "ssu_heterogeneity_table.tsv absent")
        return

    report.ok("SSU heterogeneity present", True, f"{len(ssu)} genomes")

    # comparisons must be exactly C(n,2) — no pair skipped, none double-counted.
    wrong = []
    for row in ssu:
        copies = int(row["ssu_copy_count"])
        expected = copies * (copies - 1) // 2
        if int(row["ssu_comparisons"]) != expected:
            wrong.append(f"{row['genome_id']}: {row['ssu_comparisons']} vs {expected}")
    report.ok("SSU comparisons = C(copies,2)", not wrong,
              f"{len(ssu)} genomes" + (f"; {wrong[:2]}" if wrong else ""))

    # A subset cannot exceed its superset, and a mean cannot exceed its max.
    bad_pairs = sum(
        1 for r in ssu
        if (r.get("ssu_identical_pairs") or "").strip()
        and int(r["ssu_identical_pairs"]) > int(r["ssu_comparisons"])
    )
    report.ok("SSU identical_pairs <= comparisons", bad_pairs == 0,
              f"{bad_pairs} row(s) inconsistent")

    bad_mean = sum(
        1 for r in ssu
        if (r.get("ssu_max_divergence_pct") or "").strip()
        and float(r["ssu_mean_divergence_pct"]) > float(r["ssu_max_divergence_pct"]) + 1e-9
    )
    report.ok("SSU mean <= max divergence", bad_mean == 0,
              f"{bad_mean} row(s) inconsistent")

    # The absence rule. This is the check that would catch a regression to
    # "0.0% divergence" for a genome that has only one copy — a number that
    # looks like a measurement and is not one.
    violations = []
    single_copy = 0
    for row in ssu:
        if int(row["ssu_copy_count"]) >= 2:
            continue
        single_copy += 1
        if (row.get("ssu_max_divergence_pct") or "").strip():
            violations.append(f"{row['genome_id']}: max divergence reported")
        if (row.get("ssu_max_gap_run_bp") or "").strip():
            violations.append(f"{row['genome_id']}: max gap run reported")
        if (row.get("ssu_identical_pairs") or "").strip() != "0":
            violations.append(f"{row['genome_id']}: identical_pairs not 0")
    report.ok("SSU single-copy: counts 0, maxima absent", not violations,
              f"{single_copy} single-copy genome(s)" +
              (f"; {violations[:2]}" if violations else ""))

    # Lengths, and the alignment contract carried in the row itself.
    bad_lengths = sum(
        1 for r in ssu
        if (r.get("ssu_length_min") or "").strip()
        and int(r["ssu_length_min"]) > int(r["ssu_length_max"])
    )
    report.ok("SSU length_min <= length_max", bad_lengths == 0,
              f"{bad_lengths} row(s) inconsistent")

    # A file separated from its documentation must still state its method.
    required = ["ssu_alignment_method", "ssu_distance_method",
                "ssu_gap_open", "ssu_gap_extend"]
    unstamped = sum(
        1 for r in ssu
        if any(not str(r.get(c, "")).strip() for c in required)
    )
    report.ok("SSU alignment contract stamped", unstamped == 0,
              f"{unstamped} row(s) missing method columns")

    divergences = [float(r["ssu_max_divergence_pct"]) for r in ssu
                   if (r.get("ssu_max_divergence_pct") or "").strip()]
    if divergences:
        report.add("SSU divergence range", "INFO",
                   f"{min(divergences)}-{max(divergences)}% across "
                   f"{len(divergences)} multi-copy genome(s)")


def check_cgc_gene_table(tables, report):
    """
    CGC GENE TABLE: per-gene cluster membership.

    The checks that matter here are the ones protecting the evidence-semantics
    contract. is_sulfatase is derived from the full annotation cell, not from
    gene_type, and a regression to reading gene_type alone would undercount
    silently — the dual-annotation gene would simply stop being a sulfatase.
    """
    genes = tables.get("cgc_gene_table")
    if genes is None:
        report.skip("CGC gene table present", "cgc_gene_table.tsv absent")
        return

    report.ok("CGC gene table present", True, f"{len(genes)} clustered genes")

    # Coordinates must be ordered and the length must follow from them.
    bad_span = sum(
        1 for r in genes
        if r["gene_start"] and r["gene_stop"] and r["gene_length_bp"]
        and int(r["gene_length_bp"]) != abs(int(r["gene_stop"]) - int(r["gene_start"])) + 1
    )
    report.ok("CGC gene length matches coordinates", bad_span == 0,
              f"{bad_span} row(s) inconsistent")

    # A gene with no annotation must carry no flags, and a gene with flags must
    # have had annotations to derive them from.
    flags = ["is_cazyme", "is_transporter", "is_tf",
             "is_stp", "is_sulfatase", "is_peptidase"]
    inconsistent = 0
    unannotated = 0
    for row in genes:
        any_flag = any(str(row.get(f, "")).strip() == "True" for f in flags)
        count = int(row["n_annotations"] or 0)
        if count == 0:
            unannotated += 1
            if any_flag:
                inconsistent += 1
        elif not any_flag:
            # An annotation in a namespace this table does not flag is fine;
            # only the reverse is a contradiction.
            pass
    report.ok("CGC flags follow the annotations", inconsistent == 0,
              f"{unannotated} unannotated member(s), {inconsistent} contradictory")

    # THE evidence-semantics check. is_sulfatase must be derivable from the raw
    # annotation cell, not from gene_type: a gene typed CAZyme can also carry a
    # sulfatase, and counting from gene_type would lose it.
    missed = []
    for row in genes:
        raw = (row.get("annotation_raw") or "").upper()
        has_sulfatase = "SULFATLAS|" in raw or "SULFATASE|" in raw
        flagged = str(row.get("is_sulfatase", "")).strip() == "True"
        if has_sulfatase != flagged:
            missed.append(row["gene_id"])
    report.ok("CGC is_sulfatase derived from the full annotation", not missed,
              f"{len(missed)} row(s) disagree with annotation_raw"
              + (f": {missed[:2]}" if missed else ""))

    # Genes typed one way that also carry another annotation — the case the
    # contract exists for. Reported so a regression to gene_type-only counting
    # is visible as this number going to zero.
    dual = sum(1 for r in genes if int(r["n_annotations"] or 0) > 1)
    report.add("CGC multi-annotation genes", "INFO",
               f"{dual} gene(s) carry more than one annotation")

    # gene_id must join to the gene table.
    gene_table = tables.get("gene_table")
    if gene_table is None:
        report.skip("CGC gene -> gene_table FK", "gene_table absent")
    else:
        known = {(r["genome_id"], r["gene_id"]) for r in gene_table}
        orphans = [r["gene_id"] for r in genes
                   if (r["genome_id"], r["gene_id"]) not in known]
        report.ok("CGC gene -> gene_table FK", not orphans,
                  f"{len(orphans)} orphan(s)" + (f": {orphans[:2]}" if orphans else ""))

    # Cross-check against the genome-level summary: two code paths, one answer.
    summary = tables.get("cgc_summary_matrix")
    if summary is None:
        report.skip("CGC gene counts match the summary", "cgc_summary_matrix absent")
        return

    counted = defaultdict(lambda: [0, 0, set()])
    for row in genes:
        entry = counted[row["genome_id"]]
        entry[0] += 1
        if str(row.get("is_sulfatase", "")).strip() == "True":
            entry[1] += 1
        entry[2].add(row["cgc_id"])

    mismatched = []
    for row in summary:
        genome = row["genome_id"]
        observed_genes, observed_sulf, clusters = counted.get(genome, (0, 0, set()))
        if int(row["total_genes"] or 0) != observed_genes:
            mismatched.append(f"{genome}/genes")
        if int(row["n_cgcs"] or 0) != len(clusters):
            mismatched.append(f"{genome}/clusters")
        if int(row["total_sulfatase"] or 0) != observed_sulf:
            mismatched.append(f"{genome}/sulfatases")

    report.ok("CGC gene counts match the summary", not mismatched,
              f"{len(summary)} genomes"
              + (f"; mismatched: {mismatched[:3]}" if mismatched else ""))


def check_funcscan_tables(tables, report, canonical_dir):
    """
    FUNCSCAN: subset identity, status discipline, category-per-column,
    provenance required.

    Deliberately NOT a reference-universe equality check: the FUNCSCAN tables
    cover only the genomes with a transported normalized handoff (stage 2G-C),
    so a run that skipped an adapter stage would fail strict equality. The
    subset relationship is the contract; see docs/DATA_CONTRACTS.md C-IDENT.
    """
    by_name = {
        "amp_table": "amp",
        "arg_table": "arg",
        "bgc_table": "bgc",
    }
    present = any(tables.get(name) is not None for name in by_name)
    if not present:
        report.skip("FUNCSCAN tables", "none present (no adapter handoff registered)")
        return

    # Same reference choice as check_mag_tables, for the same reason: these
    # tables are keyed by the parent sample identity the builders resolved from
    # the id-manifest, and a raw-reads sample reaches them without ever
    # producing a genome_table row. See load_id_manifest.
    reference = load_id_manifest(canonical_dir)

    for name, capability in by_name.items():
        rows = tables.get(name)
        if rows is None:
            report.skip(f"FUNCSCAN: {name}", "table absent")
            continue
        if not rows:
            # A header-only table is a validated zero (C-ABS): the child ran
            # the category and found nothing, which is not a skipped stage.
            # There is no row to check, so record the zero and move on.
            report.ok(f"FUNCSCAN: {name} identity columns", True,
                      "0 rows (header-only validated zero)")
            continue

        identity = {"genome_id", "sample_id", "feature_id", "category", "status"}
        missing = identity - set(rows[0].keys())
        if missing:
            report.add(f"FUNCSCAN: {name} identity columns", "FAIL",
                       f"missing: {sorted(missing)}")
            continue
        report.ok(f"FUNCSCAN: {name} identity columns",
                  all(r["genome_id"] and r["sample_id"] and r["feature_id"]
                      for r in rows),
                  f"{len(rows)} rows")

        # A capability table carries only its own category; a row claiming a
        # different capability is a builder transcription gone wrong.
        report.ok(f"FUNCSCAN: {name} category discipline",
                  all(r["category"] == capability for r in rows),
                  f"{capability} on {sum(1 for r in rows if r['category'] == capability)}/{len(rows)}")

        # The normalized records only emit "detected"; any other status is a
        # child change the parent refused to register silently.
        report.ok(f"FUNCSCAN: {name} status discipline",
                  all(r["status"] == "detected" for r in rows),
                  f"{len({r['status'] for r in rows})} status value(s)")

        if reference is None:
            report.skip(f"FUNCSCAN: {name} subset identity",
                        "canonical/genome_ids.tsv absent (no id-manifest published)")
        else:
            outside = sorted({r["genome_id"] for r in rows} - reference)
            report.ok(f"FUNCSCAN: {name} subset identity", not outside,
                      f"{len({r['genome_id'] for r in rows})} genomes"
                      + (f"; outside reference: {outside}" if outside else ""))


def check_mag_tables(tables, report, canonical_dir):
    """
    MAG05-C: the frozen mag_table contract (core/canonical/schemas/mag.schema.yml).

    The table covers only the genomes with a transported normalized MAG05 v1.1
    handoff (stage 2G-C), exactly like FUNCSCAN, so identity is a subset of
    the genome universe, never a full-universe equality. Checks:

      1. the frozen 23-column header is intact
      2. identity is the (genome_id, mag_id) key — unique across the table
      3. the pipeline is nf-core/mag and its v1.1 run provenance survived
      4. stage statuses are disciplined: QC/taxonomy either ran (blank) or
         left no evidence (SKIPPED) — MIMAG-pass semantics are not invented.
      5. the 1.2 per-MAG quality verdict is one of ASSESSED/UNASSESSED and is
         consistent with the evidence: an UNASSESSED row carries no
         completeness/contamination, an ASSESSED one carries both, and the
         verdict never contradicts binqc_status. A MAG with no measurement can
         never be read as a MAG that passed.
      6. identity is a subset of the run's id-manifest universe
         (canonical/genome_ids.tsv) — NOT of genome_table, because a raw-reads
         sample yields MAGs without ever producing a genome_table row.
    """
    rows = tables.get("mag_table")
    if rows is None:
        report.skip("MAG table", "mag_table.tsv absent (no MAG handoff registered)")
        return
    if not rows:
        report.add("MAG table", "FAIL", "mag_table.tsv is empty — a validated "
                   "zero registers a header-only table (C-ABS), never no table")
        return

    expect = [
        "genome_id", "sample_id", "mag_id", "bin_fasta", "source_assembly",
        "pipeline", "pipeline_version", "binner", "assembler", "run_id",
        "native_bin_id", "completeness", "contamination", "binqc_status",
        "mag_qc_status", "classification", "taxonomy_status", "taxonomy_framework",
        "taxonomy_tool", "taxonomy_database", "taxonomy_database_release",
        "taxonomy_marker_set", "taxonomy_tool_version",
    ]
    actual = list(rows[0].keys())
    header_ok = actual == expect
    report.ok("MAG table frozen 23-column header", header_ok,
              f"{len(actual)} columns"
              + ("" if header_ok else f" expected {expect}"))
    if not header_ok:
        # Every check below reads columns by name, so a wrong header would
        # otherwise raise KeyError and report a traceback instead of the
        # violation. This is now a workflow gate, so a malformed table must
        # produce one clear contract failure — the same way
        # check_funcscan_tables returns on missing identity columns.
        missing = [c for c in expect if c not in actual]
        extra = [c for c in actual if c not in expect]
        report.add("MAG table columns usable", "FAIL",
                   f"cannot evaluate the remaining MAG contracts"
                   + (f"; missing: {missing}" if missing else "")
                   + (f"; unexpected: {extra}" if extra else ""))
        return

    report.ok("MAG table pipeline identity",
              all(r["pipeline"] == "nf-core/mag" and r["run_id"] and r["pipeline_version"]
                  for r in rows),
              f"{len(rows)} row(s) under nf-core/mag")

    keys = [(r["genome_id"], r["mag_id"]) for r in rows]
    dupes = sorted({k for k in keys if keys.count(k) > 1})
    report.ok("MAG table (genome_id, mag_id) key unique", not dupes,
              f"{len(rows)} unique keys"
              + (f"; duplicated: {dupes}" if dupes else ""))

    report.ok("MAG table identity columns populated",
              all(r["genome_id"] and r["sample_id"] and r["mag_id"] and r["bin_fasta"]
                  for r in rows),
              f"{len(rows)} rows")
    for col in ("binqc_status", "taxonomy_status"):
        bad = sorted({r[col] for r in rows} - {"", "SKIPPED"})
        report.ok(f"MAG table {col} discipline", not bad,
                  f"{'SKIPPED' if any(r[col] == 'SKIPPED' for r in rows) else 'ran for all rows'}"
                  + (f"; unexpected: {bad}" if bad else ""))

    # 1.2: the per-MAG quality verdict must be present and one of exactly two
    # tokens. An absent or free-text verdict is how an unmeasured MAG would come
    # to be read as a measured one, so the token set is closed.
    bad_verdict = sorted({r.get("mag_qc_status", "") for r in rows}
                         - {"ASSESSED", "UNASSESSED"})
    report.ok("MAG table mag_qc_status discipline", not bad_verdict,
              f"{sorted({r.get('mag_qc_status', '') for r in rows})}"
              + (f"; unexpected: {bad_verdict}" if bad_verdict else ""))

    # The verdict and the evidence must agree in both directions. UNASSESSED
    # with a number in completeness/contamination would be a fabricated
    # measurement; ASSESSED with empty values would claim evidence that is not
    # there. Either way the row is internally contradictory, so both are refused
    # rather than reported as a warning.
    unassessed_with_values = sorted(
        r["mag_id"] for r in rows
        if r.get("mag_qc_status") == "UNASSESSED"
        and (r.get("completeness", "").strip() or r.get("contamination", "").strip())
    )
    report.ok("MAG table UNASSESSED rows carry no QC values", not unassessed_with_values,
              f"{sum(1 for r in rows if r.get('mag_qc_status') == 'UNASSESSED')} unassessed row(s)"
              + (f"; fabricated values: {unassessed_with_values}"
                 if unassessed_with_values else ""))

    assessed_without_values = sorted(
        r["mag_id"] for r in rows
        if r.get("mag_qc_status") == "ASSESSED"
        and not (r.get("completeness", "").strip() and r.get("contamination", "").strip())
    )
    report.ok("MAG table ASSESSED rows carry both QC values", not assessed_without_values,
              f"{sum(1 for r in rows if r.get('mag_qc_status') == 'ASSESSED')} assessed row(s)"
              + (f"; missing values: {assessed_without_values}"
                 if assessed_without_values else ""))

    # An UNASSESSED MAG is unmeasured, never passing. binqc_status SKIPPED is
    # the stage-level token that says the same thing; the two must not disagree.
    contradictory = sorted(
        r["mag_id"] for r in rows
        if (r.get("mag_qc_status") == "UNASSESSED") != (r.get("binqc_status") == "SKIPPED")
    )
    report.ok("MAG table quality verdict agrees with binqc_status", not contradictory,
              f"{len(rows)} row(s)"
              + (f"; contradictory: {contradictory}" if contradictory else ""))

    # Wired seam: the assembler is the parent MAG05 choice (params.mag_assembler),
    # surfaced only through the module flag — never inferred from the handoff.
    report.ok("MAG table assembler column intact",
              "assembler" in rows[0] and all("assembler" in r for r in rows),
              f"{len({r.get('assembler', '') for r in rows})} value(s)")

    # IDENTITY (C-IDENT for MAG). The reference is the run's id-manifest, not
    # genome_table: MAG05 bins a raw-reads sample, and such a sample produces
    # MAGs without ever producing a genome_table row, so comparing against
    # genome_table would fail a correct run and force the fix to be made by
    # weakening identity. The manifest is the same genome_id<TAB>staged_filename
    # file build_mag_table.py resolved genome_id from, so this is a genuine
    # cross-check that the table carries parent identity verbatim.
    manifest = load_id_manifest(canonical_dir)
    if manifest is None:
        report.add("MAG table subset identity", "FAIL",
                   "canonical/genome_ids.tsv is absent, so MAG genome_id cannot be "
                   "checked against the run's identity manifest. CANONICAL_TABLES "
                   "publishes it beside the tables; without it a MAG row's "
                   "genome_id is unverifiable.")
    else:
        outside = sorted({r["genome_id"] for r in rows} - manifest)
        report.ok("MAG table subset identity", not outside,
                  f"{len({r['genome_id'] for r in rows})} genome(s) against "
                  f"{len(manifest)} in the id-manifest"
                  + (f"; outside reference: {outside}" if outside else ""))


def check_taxprofiler_tables(tables, report, canonical_dir):
    """
    Stage 2I: the frozen taxonomic profile contracts
    (core/canonical/schemas/taxonomic_profile.schema.yml).

    The tables cover only the genomes with a transported normalized
    TaxProfiler v1.1 handoff, exactly like FUNCSCAN and MAG, so identity is a
    subset of the genome universe, never a full-universe equality. Checks:

      1. the frozen column headers are intact (profile + status)
      2. the profile table's (genome_id, tool, db_name, taxon_id) key and the
         status table's (genome_id, tool, db_name) key are unique
      3. the pipeline is nf-core/taxprofiler with non-empty run provenance
      4. counts are non-negative integers and count_semantics is the closed
         vocabulary (classified_reads / estimated_reads) — a relative
         abundance can never masquerade as an integer count
      5. status discipline: the closed SUCCESS / NO_HITS / SKIPPED vocabulary
         (FAILED is never written — a failed child never passes the dispatch
         gate), consistent with the counts (SUCCESS rows carry a non-zero
         count, NO_HITS rows do not)
      6. identity is a subset of the run's id-manifest universe
         (canonical/genome_ids.tsv) — absent manifest is a FAIL, not a SKIP
    """
    profile = tables.get("taxonomic_profile_table")
    status = tables.get("taxonomic_profile_status")
    if profile is None and status is None:
        report.skip("TAXPROFILER tables",
                    "no taxonomic profile table registered (no TaxProfiler handoff)")
        return
    # A header-only table is a validated zero, not an absent table: the
    # adapter seam ran and standardised nothing for this sample. The status
    # table is what distinguishes that from never having run, so it may never
    # be header-only. A profile table without its status table is equally
    # unreadable: there is no recorded outcome to interpret the zero against.
    if profile is None and status is not None:
        report.add("TAXPROFILER tables", "FAIL",
                   "taxonomic_profile_status.tsv exists without "
                   "taxonomic_profile_table.tsv — the registration pair is "
                   "incomplete")
        return
    if status is None:
        report.add("TAXPROFILER tables", "FAIL",
                   "taxonomic_profile_table.tsv exists without "
                   "taxonomic_profile_status.tsv — a validated zero is only "
                   "readable beside its recorded outcome")
        return
    if not status:
        report.add("TAXPROFILER status table", "FAIL",
                   "taxonomic_profile_status.tsv is empty — every registered "
                   "profile has a status row, including NO_HITS")
        return
    if not profile:
        zero_ok = all(row["status"] != "SUCCESS" for row in status)
        report.ok("TAXPROFILER header-only profile is a validated zero", zero_ok,
                  f"{len(status)} status row(s), header-only profile table"
                  + ("" if zero_ok else "; a SUCCESS status needs profile rows"))

    expect_profile = [
        "genome_id", "sample_id", "tool", "db_name", "taxon_id", "count",
        "count_semantics", "pipeline", "pipeline_version", "run_id",
        "source_file", "profile_status",
    ]
    expect_status = [
        "genome_id", "sample_id", "tool", "db_name", "status", "taxa_count",
        "total_count", "count_semantics", "pipeline", "pipeline_version",
        "run_id",
    ]
    if profile is not None:
        header = read_header(canonical_dir / "taxonomic_profile_table.tsv")
        header_ok = header == expect_profile
        report.ok("TAXPROFILER profile table frozen header", header_ok,
                  f"{len(header) if header else 0} columns"
                  + ("" if header_ok else f" expected {expect_profile}"))
    if status is not None:
        header = read_header(canonical_dir / "taxonomic_profile_status.tsv")
        header_ok = header == expect_status
        report.ok("TAXPROFILER status table frozen header", header_ok,
                  f"{len(header) if header else 0} columns"
                  + ("" if header_ok else f" expected {expect_status}"))

    if profile:
        keys = [(r["genome_id"], r["tool"], r["db_name"], r["taxon_id"]) for r in profile]
        dupes = sorted({k for k in keys if keys.count(k) > 1})
        report.ok("TAXPROFILER profile key unique", not dupes,
                  f"{len(keys)} rows"
                  + (f"; duplicated: {dupes}" if dupes else ""))

        report.ok("TAXPROFILER pipeline identity",
                  all(r["pipeline"] == "nf-core/taxprofiler" and r["run_id"]
                      and r["pipeline_version"] for r in profile),
                  f"{len(profile)} row(s) under nf-core/taxprofiler")

        bad_semantics = sorted({r["count_semantics"] for r in profile}
                               - {"classified_reads", "estimated_reads"})
        report.ok("TAXPROFILER count_semantics vocabulary", not bad_semantics,
                  f"{sorted({r['count_semantics'] for r in profile})}"
                  + (f"; unexpected: {bad_semantics}" if bad_semantics else ""))

        negative = [r for r in profile if not r["count"].isdigit() or int(r["count"]) < 0]
        report.ok("TAXPROFILER counts are non-negative integers", not negative,
                  f"{len(profile)} count(s) verified"
                  + (f"; offenders: {len(negative)}" if negative else ""))

        bad_status = sorted({r.get("profile_status", "") for r in profile}
                            - {"SUCCESS", "NO_HITS", "SKIPPED"})
        report.ok("TAXPROFILER profile_status vocabulary", not bad_status,
                  f"{sorted({r.get('profile_status', '') for r in profile})}"
                  + (f"; unexpected: {bad_status}" if bad_status else ""))

    if status is not None:
        keys = [(r["genome_id"], r["tool"], r["db_name"]) for r in status]
        dupes = sorted({k for k in keys if keys.count(k) > 1})
        report.ok("TAXPROFILER status key unique", not dupes,
                  f"{len(keys)} rows"
                  + (f"; duplicated: {dupes}" if dupes else ""))

        bad_status = sorted({r["status"] for r in status}
                            - {"SUCCESS", "NO_HITS", "SKIPPED"})
        report.ok("TAXPROFILER status vocabulary", not bad_status,
                  f"{sorted({r['status'] for r in status})}"
                  + (f"; unexpected: {bad_status}" if bad_status else ""))

        # Status must agree with the evidence in both directions: a SUCCESS
        # row with zero total count (or a NO_HITS row with any) is a
        # fabricated outcome, never tolerated to reach green.
        wrong_success = [r for r in status
                         if r["status"] == "SUCCESS" and not r["total_count"].isdigit()]
        wrong_success += [r for r in status
                          if r["status"] == "SUCCESS" and int(r["total_count"] or 0) <= 0]
        wrong_nohits = [r for r in status
                        if r["status"] == "NO_HITS" and r["total_count"].isdigit()
                        and int(r["total_count"]) > 0]
        report.ok("TAXPROFILER status agrees with counts",
                  not wrong_success and not wrong_nohits,
                  f"{len(status)} row(s)"
                  + (f"; fabricated: {len(wrong_success) + len(wrong_nohits)}"
                     if wrong_success or wrong_nohits else ""))

    # IDENTITY (C-IDENT for TAXPROFILER), same reference as MAG: the run's
    # id-manifest, not genome_table (a raw-reads sample profiles without ever
    # producing a genome_table row).
    rows = list(profile or []) + list(status or [])
    manifest = load_id_manifest(canonical_dir)
    if manifest is None:
        report.add("TAXPROFILER subset identity", "FAIL",
                   "canonical/genome_ids.tsv is absent, so taxonomic profile "
                   "genome_id cannot be checked against the run's identity "
                   "manifest. CANONICAL_TABLES publishes it beside the tables; "
                   "without it a profile row's genome_id is unverifiable.")
    else:
        outside = sorted({r["genome_id"] for r in rows} - manifest)
        report.ok("TAXPROFILER subset identity", not outside,
                  f"{len({r['genome_id'] for r in rows})} genome(s) against "
                  f"{len(manifest)} in the id-manifest"
                  + (f"; outside reference: {outside}" if outside else ""))


def check_row_counts(tables, report, expected):
    """Row counts must be unchanged by the substrate join, which adds columns only."""
    for name, count in expected.items():
        rows = tables.get(name)
        if rows is None:
            report.skip(f"row count: {name}", "table absent")
            continue
        report.ok(f"row count: {name}", len(rows) == count,
                  f"{len(rows)} rows (expected {count})")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Validate a canonical dataset against the contracts.")
    parser.add_argument("run_dir", help="Pipeline output directory (containing canonical/)")
    parser.add_argument("--expect-genes", type=int, default=None,
                        help="Expected gene_table row count, to confirm a rebuild changed no rows.")
    parser.add_argument("--expect-cazymes", type=int, default=None,
                        help="Expected cazyme_table row count.")
    args = parser.parse_args()

    canonical_dir = Path(args.run_dir) / "canonical"
    if not canonical_dir.is_dir():
        print(f"No canonical/ directory under {args.run_dir}", file=sys.stderr)
        return 2

    tables = load_canonical(canonical_dir)
    report = Report()

    check_identity(tables, report)
    check_gene_protein_join(tables, report)
    check_cazyme_foreign_key(tables, report)
    check_protein_sequences(tables, report)
    check_coordinates_vs_protein_length(tables, report)
    check_count_matrix(tables, report, canonical_dir)
    check_presence_absence(tables, report)
    check_tier_universes(tables, report)
    check_substrate(tables, report)
    check_cazyme_aggregation(tables, report)
    check_sulfatase(tables, report)
    check_cgc(tables, report)
    check_cgc_gene_table(tables, report)
    check_funcscan_tables(tables, report, canonical_dir)
    check_mag_tables(tables, report, canonical_dir)
    check_taxprofiler_tables(tables, report, canonical_dir)
    check_proteome(tables, report)
    check_ssu_heterogeneity(tables, report)
    check_provenance(tables, report, canonical_dir)

    expected = {}
    if args.expect_genes is not None:
        expected["gene_table"] = args.expect_genes
    if args.expect_cazymes is not None:
        expected["cazyme_table"] = args.expect_cazymes
    if expected:
        check_row_counts(tables, report, expected)

    print()
    passed = report.print_summary()
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())