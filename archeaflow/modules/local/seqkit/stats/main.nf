process SEQKIT_STATS {
    tag "$meta.id"
    label 'process_single'

    conda "${moduleDir}/environment.yml"
    container "${ (workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer') && !task.ext.singularity_pull_docker_container ?
        'docker://quay.io/biocontainers/seqkit@sha256:a53a35ed59ec6ece33cc0730018dc2fa7864561d3ec18956247734543157e1c6' :
        'quay.io/biocontainers/seqkit@sha256:a53a35ed59ec6ece33cc0730018dc2fa7864561d3ec18956247734543157e1c6' }"

    input:
    tuple val(meta), path(fasta)

    output:
    tuple val(meta), path("*.seqkit_stats.tsv"), emit: stats
    path "versions.yml"                        , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args   = task.ext.args ?: ''
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    seqkit stats \\
        $args \\
        --all \\
        --tabular \\
        $fasta \\
        > ${prefix}.seqkit_stats.tsv

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        seqkit: \$( seqkit version | sed 's/seqkit v//' )
    END_VERSIONS
    """

    stub:
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    touch ${prefix}.seqkit_stats.tsv

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        seqkit: "2.12.0"
    END_VERSIONS
    """
}
