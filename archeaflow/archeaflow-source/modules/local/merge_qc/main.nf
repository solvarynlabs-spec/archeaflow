//
// Collects every sample's output from all 7 QC tools and merges them into
// one table. Uses `stageAs: '<tool>/*'` per input so files/dirs that share
// a name across samples (report.tsv, quality_report.tsv, ...) don't
// collide when staged together — each tool's items land under
// <tool>/<item's own name>, and bin/merge_qc.py recovers the sample id
// from that name (see sample_id_from_path() in the script).
//
// The script itself has been smoke-tested against synthetic fixtures
// shaped like each tool's documented output format (see PR/commit notes),
// but not against real tool output — treat qc_summary.tsv's column values
// as provisional until you've checked them against one real run.
//
process MERGE_QC {
    label 'process_single'

    conda "${moduleDir}/environment.yml"

    input:
    path(seqkit_files,   stageAs: 'seqkit/*')
    path(quast_dirs,     stageAs: 'quast/*')
    path(checkm2_dirs,   stageAs: 'checkm2/*')
    path(busco_dirs,     stageAs: 'busco/*')
    path(barrnap_files,  stageAs: 'barrnap/*')
    path(trnascan_files, stageAs: 'trnascan/*')
    path(kraken2_files,  stageAs: 'kraken2/*')
    path(gtdbtk_dirs,    stageAs: 'gtdbtk/*')
    path thresholds

    output:
    path "qc_summary.tsv"    , emit: tsv
    path "qc_summary.xlsx"   , emit: xlsx
    path "qc_summary.json"   , emit: json
    path "passed_genomes.tsv", emit: passed
    path "failed_genomes.tsv", emit: failed
    path "versions.yml"      , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    """
    # RUNTIME PREFLIGHT - this process has no container, by design.
    #
    # environment.yml declares the complete runtime (python 3.11, pandas 2.2,
    # pyyaml 6.0) and a pandas-only biocontainer would not satisfy it:
    # quay.io/biocontainers/pandas:2.2.1 has no PyYAML, and qc_table reads
    # qc_thresholds.yml.
    #
    # But every container profile in nextflow.config sets conda.enabled=false
    # (docker line 138, singularity 146, apptainer 153), so under -profile
    # docker this process has NEITHER a container NOR a conda env: it runs on
    # the launching host's interpreter. That is a real gap, and this check makes
    # it fail in two seconds with an explanation instead of a ModuleNotFoundError
    # traceback after the upstream stages have already run.
    python3 -c "import pandas, yaml" 2>/dev/null || {
        echo "ERROR: pandas and pyyaml are required but not importable." >&2
        echo "" >&2
        echo "  This process declares conda but no container. Every container" >&2
        echo "  profile disables conda, so it runs on the host interpreter:" >&2
        echo "    \$( python3 --version 2>&1 ) at \$( command -v python3 )" >&2
        echo "" >&2
        echo "  Either run with -profile conda, or install the declared runtime" >&2
        echo "  into the launching environment:" >&2
        echo "    conda install -c conda-forge pandas=2.2 pyyaml=6.0" >&2
        exit 1
    }

    merge_qc.py \\
        --seqkit-dir seqkit \\
        --quast-dir quast \\
        --checkm2-dir checkm2 \\
        --busco-dir busco \\
        --barrnap-dir barrnap \\
        --trnascan-dir trnascan \\
        --kraken2-dir kraken2 \\
        --gtdbtk-dir gtdbtk \\
        --thresholds $thresholds \\
        --out-prefix qc_summary

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: \$( python3 --version | sed 's/Python //' )
        pandas: \$( python3 -c "import pandas; print(pandas.__version__)" )
    END_VERSIONS
    """

    stub:
    """
    touch qc_summary.tsv qc_summary.xlsx qc_summary.json passed_genomes.tsv failed_genomes.tsv

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: "3.11"
        pandas: "2.2"
    END_VERSIONS
    """
}