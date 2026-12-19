process QUAST {
    tag "$meta.id"
    label 'process_medium'

    conda "${moduleDir}/environment.yml"
    container "${ (workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer') && !task.ext.singularity_pull_docker_container ?
        // Same BUILD as the Docker branch, not merely the same version. These
        // previously differed — py39 build 1 for Singularity, py313 build 2 for
        // Docker — so the two engines ran different builds of QUAST 5.3.0. Both
        // images exist, so nothing failed; the profiles simply stopped providing
        // the reproducibility they exist for. py313 build 2 is the one this
        // pipeline has actually been validated against.
        'docker://quay.io/biocontainers/quast@sha256:a8d5771c90e4fb6daf32885c56ccece7523344c4e7cd02aa1601a75dff885c22' :
        'quay.io/biocontainers/quast@sha256:a8d5771c90e4fb6daf32885c56ccece7523344c4e7cd02aa1601a75dff885c22' }"

    input:
    tuple val(meta), path(fasta)

    output:
    tuple val(meta), path("${meta.id}/report.tsv")            , emit: report_tsv
    // Added: QUAST writes this alongside report.tsv by default (same metrics,
    // transposed to one row per assembly). Not previously declared as an output,
    // so bin/parsers/quast.py — which is written against transposed_report.tsv,
    // not report.tsv (see that file's docstring) — had no real channel to read
    // from in this pipeline. Purely additive: report_tsv/report_html/results are
    // unchanged, no script-block change needed since QUAST already produces it.
    tuple val(meta), path("${meta.id}/transposed_report.tsv"), emit: transposed_report_tsv
    tuple val(meta), path("${meta.id}/report.html")           , emit: report_html, optional: true
    tuple val(meta), path("${meta.id}")                       , emit: results
    path "versions.yml"                                        , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args = task.ext.args ?: ''
    """
    quast.py \\
        $args \\
        --threads $task.cpus \\
        -o ${meta.id} \\
        $fasta

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        quast: "5.3.0"
    END_VERSIONS
    """

    stub:
    """
    mkdir ${meta.id}
    touch ${meta.id}/report.tsv
    touch ${meta.id}/transposed_report.tsv
    touch ${meta.id}/report.html

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        quast: "5.3.0"
    END_VERSIONS
    """
}
