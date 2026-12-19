from pathlib import Path
import sys

import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "bin" / "parsers"))
sys.path.insert(0, str(ROOT / "bin" / "builders"))

from build_multiqc_rna_qc import (
    barrnap_counts,
    trnascan_stats,
    fasta_count,
    build_summary,
    build_multiqc_document,
)


DATA = ROOT / "tests" / "bin" / "builders" / "test_data"


def test_barrnap_counts():
    path = DATA / "barrnap" / "sample1.barrnap.gff"

    result = barrnap_counts(str(path), "sample1")

    assert result == {
        "barrnap_5s_count": 1,
        "barrnap_16s_count": 1,
        "barrnap_23s_count": 1,
    }


def test_trnascan_stats_counts_nonpseudo_records():
    path = DATA / "trnascan" / "sample1.trnascan.txt"

    result = trnascan_stats(str(path), "sample1")

    assert result["trna_count"] == 3
    assert result["trna_pseudogene_count"] == 0
    assert result["trna_intron_count"] == 0

def test_trnascan_stats_handles_pseudogenes_and_introns():
    path = DATA / "trnascan_edgecases" / "rna_stats_edgecases.trnascan.txt"

    result = trnascan_stats(str(path), "edgecases")

    assert result["trna_count"] == 2
    assert result["trna_pseudogene_count"] == 2
    assert result["trna_intron_count"] == 1
def test_fasta_count_uses_existing_iterator():
    path = (
        ROOT
        / "tests"
        / "workflow"
        / "test_data"
        / "sample1.16S.expected.tsv"
    )

    # This fixture is TSV, not FASTA, so don't use it here.
    # The test below uses a temporary FASTA instead.
    fasta = path.parent / "tmp_test_rna_qc.fasta"

    fasta.write_text(
        ">sample1_16S_1\nACGT\n"
        ">sample1_16S_2\nACGT\n"
    )

    try:
        assert fasta_count(str(fasta)) == 2
    finally:
        fasta.unlink()


def test_build_multiqc_document_has_all_headers():
    data = {
        "sample1": {
            "barrnap_5s_count": 1,
            "barrnap_16s_count": 1,
            "barrnap_23s_count": 1,
            "trna_count": 40,
            "trna_pseudogene_count": 1,
            "trna_intron_count": 2,
            "extracted_16s_count": 2,
        }
    }

    document = build_multiqc_document(data)

    assert document["id"] == "archeaflow_rna_qc"
    assert document["plot_type"] == "table"
    assert document["pconfig"]["id"] == "archeaflow_rna_qc_table"
    assert document["pconfig"]["title"] == "ArcheaFlow RNA QC"
    assert document["pconfig"]["col1_header"] == "Sample"
    assert isinstance(document["headers"], dict)
    assert list(document["headers"]) == [
        "barrnap_5s_count",
        "barrnap_16s_count",
        "barrnap_23s_count",
        "trna_count",
        "trna_pseudogene_count",
        "trna_intron_count",
        "extracted_16s_count",
    ]
    assert document["data"]["sample1"]["extracted_16s_count"] == 2


def test_real_five_genome_summary():
    root = DATA / "qc_five_genome"

    summary = build_summary(
        str(root / "barrnap"),
        str(root / "trnascan"),
        str(root / "extract_16s"),
    )

    assert sorted(summary) == [
        "sample1",
        "sample2",
        "sample3",
        "sample4",
        "sample5",
    ]

    assert summary["sample1"]["extracted_16s_count"] == 2
    assert summary["sample2"]["extracted_16s_count"] == 2
    assert summary["sample3"]["extracted_16s_count"] == 1
    assert summary["sample4"]["extracted_16s_count"] == 3
    assert summary["sample5"]["extracted_16s_count"] == 2


def test_yaml_round_trip(tmp_path):
    data = {
        "sample1": {
            "barrnap_5s_count": 1,
            "barrnap_16s_count": 2,
            "barrnap_23s_count": 1,
            "trna_count": 45,
            "trna_pseudogene_count": 1,
            "trna_intron_count": 3,
            "extracted_16s_count": 2,
        }
    }

    document = build_multiqc_document(data)

    output = tmp_path / "rna_qc_mqc.yml"

    with output.open("w") as handle:
        yaml.safe_dump(document, handle, sort_keys=False)

    loaded = yaml.safe_load(output.read_text())

    assert loaded["plot_type"] == "table"
    assert loaded["pconfig"]["id"] == "archeaflow_rna_qc_table"
    assert loaded["pconfig"]["title"] == "ArcheaFlow RNA QC"
    assert loaded["pconfig"]["col1_header"] == "Sample"
    assert isinstance(loaded["headers"], dict)
    assert loaded["data"]["sample1"]["trna_count"] == 45
