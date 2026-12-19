from pathlib import Path


def test_checkm2_report_is_fed_to_multiqc():
    text = Path("subworkflows/local/qc/main.nf").read_text()

    assert "GENOME_QC.out.checkm2_report" in text

    # Normalize whitespace so formatting/indentation does not matter.
    normalized = " ".join(text.split())

    expected = (
        ".mix(GENOME_QC.out.checkm2_report.map { meta, f -> f })"
    )

    assert expected in normalized, (
        "CheckM2 quality_report is not wired into ch_multiqc_files"
    )
