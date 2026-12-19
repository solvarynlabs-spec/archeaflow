//
// Per-genome MinHash sketch. Mirrors nf-core/modules' mash/sketch signature
// (tagged, single input -> single .msh) so it stays a drop-in replacement if
// this pipeline ever switches to the upstream nf-core module. Comparative
// genomics needs an all-vs-all matrix, not one-sketch-per-sample in
// isolation — that combination step is MASH_PASTE, kept as its own module
// (mash paste is a distinct command) rather than folded in here.
//
process MASH_SKETCH {
    tag "$meta.id"
    label 'process_single'

    conda "${moduleDir}/environment.yml"
    // TODO: exact build hash not verified against quay.io/biocontainers/mash/tags.
    container "${ (workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer') && !task.ext.singularity_pull_docker_container ?
        'docker://quay.io/biocontainers/mash@sha256:5ec679a567729361c247addb9725a7b2de4aa3697d2c7220a58b01921fe5e953' :
        'quay.io/biocontainers/mash@sha256:5ec679a567729361c247addb9725a7b2de4aa3697d2c7220a58b01921fe5e953' }"

    input:
    tuple val(meta), path(fasta)

    output:
    tuple val(meta), path("*.msh"), emit: sketch
    path "versions.yml"           , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args   = task.ext.args ?: ''
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    mash sketch \\
        $args \\
        -p $task.cpus \\
        -o $prefix \\
        $fasta

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        mash: \$( mash --version )
    END_VERSIONS
    """

    stub:
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    touch ${prefix}.msh

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        mash: "2.3"
    END_VERSIONS
    """
}
