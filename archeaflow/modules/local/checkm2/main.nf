process CHECKM2 {
    tag "$meta.id"
    label 'process_checkm2'

    conda "${moduleDir}/environment.yml"
    // TODO: exact build hash not verified against quay.io/biocontainers/checkm2/tags at
    // scaffold time — confirm before relying on the container profile (conda is fine as-is).
    container "${ (workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer') && !task.ext.singularity_pull_docker_container ?
        'docker://quay.io/biocontainers/checkm2@sha256:8d97fe5346b028b49fb874f7bca1ce042607a41cd22ab3631477fe230a702113' :
        'quay.io/biocontainers/checkm2@sha256:8d97fe5346b028b49fb874f7bca1ce042607a41cd22ab3631477fe230a702113' }"

    input:
    tuple val(meta), path(fasta)
    path db

    output:
    tuple val(meta), path("${meta.id}/quality_report.tsv"), emit: quality_report
    tuple val(meta), path("${meta.id}")                    , emit: results
    path "versions.yml"                                     , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args = task.ext.args ?: ''
    """
    checkm2 predict \\
        $args \\
        --threads $task.cpus \\
        --input $fasta \\
        --output-directory ${meta.id} \\
        --database_path ${db}/uniref100.KO.1.dmnd

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        checkm2: \$( checkm2 --version 2>&1 | sed 's/^.*version //I; s/[^0-9.].*\$//' )
    END_VERSIONS
    """

    stub:
    """
    mkdir -p ${meta.id}
    touch ${meta.id}/quality_report.tsv

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        checkm2: "1.1.0"
    END_VERSIONS
    """
}
