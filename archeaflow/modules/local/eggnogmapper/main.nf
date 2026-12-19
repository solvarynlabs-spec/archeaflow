process EGGNOGMAPPER {
    tag "$meta.id"
    label 'process_high'

    conda "${moduleDir}/environment.yml"
    // TODO: exact build hash not verified against quay.io/biocontainers/eggnog-mapper/tags.
    container "${ (workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer') && !task.ext.singularity_pull_docker_container ?
        'docker://quay.io/biocontainers/eggnog-mapper@sha256:25b8881852cc240f8e455aa16617fd24528dad06fbd01e5d725d02eb8a1b72b7' :
        'quay.io/biocontainers/eggnog-mapper@sha256:25b8881852cc240f8e455aa16617fd24528dad06fbd01e5d725d02eb8a1b72b7' }"

    input:
    tuple val(meta), path(faa)
    path db

    output:
    tuple val(meta), path("*.emapper.annotations")   , emit: annotations
    tuple val(meta), path("*.emapper.seed_orthologs"), emit: seed_orthologs, optional: true
    path "versions.yml"                               , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args   = task.ext.args ?: ''
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    emapper.py \\
        $args \\
        -m diamond \\
        -i $faa \\
        --itype proteins \\
        --data_dir $db \\
        -o $prefix \\
        --output_dir . \\
        --cpu $task.cpus

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        eggnog-mapper: \$( emapper.py --version 2>&1 | grep -oE 'emapper-[0-9]+(\\.[0-9]+)+' | head -n1 | sed 's/^emapper-//' )
    END_VERSIONS
    """

    stub:
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    touch ${prefix}.emapper.annotations
    touch ${prefix}.emapper.seed_orthologs

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        eggnog-mapper: "2.1.12"
    END_VERSIONS
    """
}
