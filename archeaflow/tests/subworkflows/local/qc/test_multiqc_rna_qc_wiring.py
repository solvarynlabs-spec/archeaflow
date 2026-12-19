from pathlib import Path


def test_rna_qc_builder_is_wired_into_qc():
    text = Path("subworkflows/local/qc/main.nf").read_text()

    assert "MULTIQC_RNA_QC" in text
    assert "BARRNAP.out.gff.map        { meta, f -> f }.collect()" in text
    assert "TRNASCAN.out.results.map   { meta, f -> f }.collect()" in text
    assert "EXTRACT_16S.out.fasta.map  { meta, f -> f }.collect()" in text
    assert ".mix(MULTIQC_RNA_QC.out.summary)" in text

def test_rna_qc_builder_process_exists():
    text = Path(
        "modules/local/multiqc_rna_qc/main.nf"
    ).read_text()

    assert "process MULTIQC_RNA_QC" in text
    assert "archeaflow_build.py multiqc_rna_qc" in text
    assert "--barrnap-dir barrnap" in text
    assert "--trnascan-dir trnascan" in text
    assert "--16s-dir extract_16s" in text
    assert "archeaflow_rna_qc_mqc.yml" in text
    assert "emit: summary" in text
