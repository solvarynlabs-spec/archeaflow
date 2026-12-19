from pathlib import Path


def test_busco_multiqc_uses_dedicated_summary():
    text = Path("subworkflows/local/qc/main.nf").read_text()

    marker = "ch_multiqc_gate = Channel.empty()"
    start = text.index(marker)
    end = text.index(".branch { tool_reports ->", start)
    multiqc_block = text[start:end]

    assert ".mix(BUSCO.out.multiqc_summary.map { meta, f -> f })" in multiqc_block
    assert ".mix(BUSCO.out.short_summary.map { meta, f -> f })" not in multiqc_block
    assert ".mix(BUSCO.out.results.map { meta, f -> f })" not in multiqc_block


def test_busco_multiqc_summary_output_exists():
    text = Path("modules/local/busco/main.nf").read_text()

    assert 'emit: multiqc_summary' in text
    assert 'path("short_summary_${meta.id}.txt")' in text
    assert 'short_summary_${meta.id}.txt' in text
