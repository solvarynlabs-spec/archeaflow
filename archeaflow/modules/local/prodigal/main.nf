process PRODIGAL {
    tag "$meta.id"
    label 'process_low'

    conda "${moduleDir}/environment.yml"
    container "${ (workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer') && !task.ext.singularity_pull_docker_container ?
        'docker://quay.io/biocontainers/prodigal@sha256:c17c4190d07071889563d1698ed7149d58ebe95f0c06ea986266a1ebeef6bf17' :
        'quay.io/biocontainers/prodigal@sha256:c17c4190d07071889563d1698ed7149d58ebe95f0c06ea986266a1ebeef6bf17' }"

    input:
    tuple val(meta), path(fasta)

    output:
    tuple val(meta), path("*.prodigal.faa"), emit: faa
    tuple val(meta), path("*.prodigal.fna"), emit: cds
    tuple val(meta), path("*.prodigal.gff"), emit: gff
    path "versions.yml"                , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args   = task.ext.args ?: '-p single'   // single-genome mode; not metagenome mode.
                                                 // Override via conf/modules.config withName:'PRODIGAL' { ext.args = '...' }
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    prodigal \\
        $args \\
        -i $fasta \\
        -a ${prefix}.prodigal.faa \\
        -d ${prefix}.prodigal.fna \\
        -f gff \\
        -o ${prefix}.prodigal.gff

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        prodigal: \$( prodigal -v 2>&1 | sed -n 's/.*Prodigal V\\([0-9.]*\\).*/\\1/p' )
    END_VERSIONS
    """

    stub:
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    touch ${prefix}.prodigal.faa
    touch ${prefix}.prodigal.fna
    touch ${prefix}.prodigal.gff

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        prodigal: "2.6.3"
    END_VERSIONS
    """
}
