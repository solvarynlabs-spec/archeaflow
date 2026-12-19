"""
End-to-end integration test: runs every builder against the same
committed 2-sample fixture tree (test_data/) and checks the outputs
are internally consistent with each other, not just individually
well-formed.

This is the closest thing to docs/ARCHITECTURE.md's "end-to-end test"
(Section 22 of the original project brief: "must prove that the layers
actually connect") available without a real Nextflow run — it proves
parser -> builder for all 8 builders, run together, against realistic
(if synthetic) multi-tool output, including two samples with
deliberately different completeness (one tool missing for sample2
throughout) so the "genome missing one tool still gets a row" rule is
exercised, not just asserted.
"""

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "bin" / "builders"))
import build_genome_table
import build_gene_table
import build_protein_table
import build_taxonomy_table
import build_qc_table
import build_cazyme_table
import build_cazyme_matrix
import build_substrate_matrix
import yaml

DATA = Path(__file__).parent / "test_data"
THRESHOLDS = Path(__file__).resolve().parents[3] / "assets" / "qc_thresholds.yml"


def test_all_builders_run_against_the_same_fixture_tree():
    genome = build_genome_table.build(str(DATA / "quast"), str(DATA / "checkm2"))
    gene = build_gene_table.build(str(DATA / "prodigal"))
    protein = build_protein_table.build(str(DATA / "prodigal"))
    taxonomy = build_taxonomy_table.build(str(DATA / "gtdbtk"))

    with open(THRESHOLDS) as fh:
        thresholds = yaml.safe_load(fh)
    qc = build_qc_table.build(
        str(DATA / "checkm2"), str(DATA / "busco"), str(DATA / "kraken2"),
        str(DATA / "barrnap"), str(DATA / "trnascan"), thresholds,
    )
    cazyme = build_cazyme_table.build(str(DATA / "dbcan"))
    cazyme_matrix = build_cazyme_matrix.build(str(DATA / "dbcan"))
    substrate_matrix = build_substrate_matrix.build(str(DATA / "dbcan"))

    # Every table agrees on the same two genome_ids.
    for df, name in [(genome, "genome"), (taxonomy, "taxonomy"), (qc, "qc")]:
        assert set(df["genome_id"]) == {"sample1", "sample2"}, name
    assert set(gene["sample_id"]) == {"sample1", "sample2"}
    assert set(protein["sample_id"]) == {"sample1", "sample2"}

    # genome -> gene -> protein identity chain (docs/ARCHITECTURE.md §6):
    # every gene_id in GENE has a matching row in PROTEIN under the same
    # sample_id, and vice versa — this is the one invariant the whole
    # project brief is most insistent must never break.
    gene_keys = set(zip(gene["sample_id"], gene["gene_id"]))
    protein_keys = set(zip(protein["sample_id"], protein["protein_id"]))
    assert gene_keys == protein_keys, (
        "GENE and PROTEIN must key identically — see docs/ARCHITECTURE.md "
        "§4's identity-chain note"
    )

    # CAZYME rows only reference genes that actually exist in GENE.
    cazyme_gene_keys = set(zip(cazyme["sample_id"], cazyme["gene_id"]))
    assert cazyme_gene_keys.issubset(gene_keys), (
        "every CAZYME row's (sample_id, gene_id) must trace back to a real "
        "predicted gene — see docs/ARCHITECTURE.md §6"
    )

    # sample2 has no BUSCO output in the fixture tree (deliberately, to
    # exercise "missing tool -> NA, not a dropped row") — confirm the row
    # still exists with NA there rather than being silently absent.
    sample2_qc = qc.set_index("genome_id").loc["sample2"]
    assert pd.isna(sample2_qc["busco_complete_percent"])
    sample1_qc = qc.set_index("genome_id").loc["sample1"]
    assert pd.notna(sample1_qc["busco_complete_percent"])

    # Matrices are keyed by the same genome_ids as everything else.
    assert set(cazyme_matrix["genome_id"]) == {"sample1", "sample2"}
    assert set(substrate_matrix["genome_id"]) == {"sample1", "sample2"}

    # No required identity column is ever null (common.py rule E: fail
    # loudly / never silently NA a required field).
    for df, cols in [
        (genome, ["genome_id", "sample_id"]),
        (gene, ["sample_id", "gene_id"]),
        (protein, ["sample_id", "protein_id"]),
        (taxonomy, ["genome_id", "classification"]),
        (qc, ["genome_id", "mimag_quality"]),
    ]:
        for col in cols:
            assert df[col].notna().all(), f"{col} must never be null"


def test_canonical_tables_do_not_embed_the_staging_path(tmp_path):
    """Provenance columns must identify the source FILE, not where it was
    mounted. Under Nextflow every task runs in a fresh hash-named work
    directory, so a path baked into a canonical table makes that table
    byte-different on every run of identical science.
    See docs/FINAL_DEBUG_AUDIT.md §12 (DEF-03).
    """
    import shutil
    import subprocess

    fixtures = Path(__file__).resolve().parent / "test_data"
    builders = Path(__file__).resolve().parents[3] / "bin" / "builders"

    outputs = []
    for staging in ("run_a", "run_b"):
        stage = tmp_path / staging
        stage.mkdir()
        shutil.copytree(fixtures / "prodigal", stage / "prodigal")
        out = tmp_path / f"protein_{staging}.tsv"
        subprocess.run(
            [sys.executable, str(builders / "build_protein_table.py"),
             "--faa-dir", str(stage / "prodigal"), "-o", str(out)],
            check=True,
        )
        outputs.append(out.read_bytes())

    assert outputs[0] == outputs[1], (
        "protein_table.tsv differs between two runs of identical input "
        "staged at different paths — a canonical table is embedding its "
        "staging directory."
    )
    assert tmp_path.name not in outputs[0].decode()
