//
// Combines N per-genome .msh sketches (from MASH_SKETCH) into one multi-sketch
// .msh file. This is the standard Mash idiom for all-vs-all distance matrices:
// paste every sketch together once, then run `mash dist` on the combined file
// against itself, rather than invoking `mash dist` once per genome pair (see
// the original Mash paper's RefSeq benchmark, and any practical writeup of
// "mash all-vs-all" — they all combine with `mash paste` first). Not tagged:
// this operates on the whole genome collection, same pattern as MULTIQC/MERGE_QC.
//
process MASH_PASTE {
    label 'process_single'

    conda "${moduleDir}/environment.yml"
    // TODO: exact build hash not verified against quay.io/biocontainers/mash/tags.
    container "${ (workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer') && !task.ext.singularity_pull_docker_container ?
        'docker://quay.io/biocontainers/mash@sha256:5ec679a567729361c247addb9725a7b2de4aa3697d2c7220a58b01921fe5e953' :
        'quay.io/biocontainers/mash@sha256:5ec679a567729361c247addb9725a7b2de4aa3697d2c7220a58b01921fe5e953' }"

    input:
    path sketches

    output:
    path "*.msh"        , emit: sketch
    path "versions.yml" , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args   = task.ext.args ?: ''
    def prefix = task.ext.prefix ?: 'all_genomes'
    """
    mash paste \\
        $args \\
        $prefix \\
        $sketches

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        mash: \$( mash --version )
    END_VERSIONS
    """

    stub:
    def prefix = task.ext.prefix ?: 'all_genomes'
    """
    touch ${prefix}.msh

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        mash: "2.3"
    END_VERSIONS
    """
}
