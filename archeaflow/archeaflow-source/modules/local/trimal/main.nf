//
// Automated trimming of poorly aligned regions/spurious sequences from a
// MAFFT alignment before tree building. Default heuristic (-automated1) lives
// in conf/modules.config, not hardcoded here — same pattern as barrnap's
// --kingdom or dbcan's --cgc_substrate — so it's overridable per-run without
// editing the module.
//
process TRIMAL {
    tag "$meta.id"
    label 'process_low'

    conda "${moduleDir}/environment.yml"
    // TODO: exact build hash not verified against quay.io/biocontainers/trimal/tags.
    container "${ workflow.containerEngine == 'singularity' && !task.ext.singularity_pull_docker_container ?
        'https://depot.galaxyproject.org/singularity/trimal:1.5.1--h9948957_0' :
        'quay.io/biocontainers/trimal:1.5.1--h9948957_0' }"

    input:
    tuple val(meta), path(alignment)

    output:
    tuple val(meta), path("*.trimal.fasta"), emit: alignment
    tuple val(meta), path("*.html")        , emit: html, optional: true
    path "versions.yml"                     , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args   = task.ext.args ?: ''
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    trimal \\
        $args \\
        -in $alignment \\
        -out ${prefix}.trimal.fasta

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        trimal: "1.5.1"
    END_VERSIONS
    """

    stub:
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    touch ${prefix}.trimal.fasta

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        trimal: "1.5.1"
    END_VERSIONS
    """
}
