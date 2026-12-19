process KRAKEN2 {
    tag "$meta.id"
    label 'process_kraken2'

    conda "${moduleDir}/environment.yml"
    // TODO: exact build hash not verified against quay.io/biocontainers/kraken2/tags at
    // scaffold time — confirm before relying on the container profile (conda is fine as-is).
    container "${ workflow.containerEngine == 'singularity' && !task.ext.singularity_pull_docker_container ?
        'https://depot.galaxyproject.org/singularity/kraken2:2.1.3--pl5321h077b44d_4' :
        'quay.io/biocontainers/kraken2:2.1.3--pl5321h077b44d_4' }"

    input:
    tuple val(meta), path(fasta)
    path db

    output:
    tuple val(meta), path("*.kraken2.report.txt"), emit: report
    tuple val(meta), path("*.kraken2.out.txt")    , emit: classifications
    path "versions.yml"                            , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args   = task.ext.args ?: ''
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    kraken2 \\
        $args \\
        --db $db \\
        --threads $task.cpus \\
        --report ${prefix}.kraken2.report.txt \\
        --output ${prefix}.kraken2.out.txt \\
        $fasta

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        kraken2: \$( kraken2 --version 2>&1 | head -n1 | sed 's/^Kraken version //; s/ .*\$//' )
    END_VERSIONS
    """

    stub:
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    touch ${prefix}.kraken2.report.txt
    touch ${prefix}.kraken2.out.txt

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        kraken2: "2.1.3"
    END_VERSIONS
    """
}
