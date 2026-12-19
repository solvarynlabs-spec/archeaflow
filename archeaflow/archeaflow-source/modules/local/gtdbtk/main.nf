//
// ArcheaFlow — GTDB-Tk genome taxonomy classification
//
// Purpose
// -------
// Assign taxonomy to archaeal genome assemblies using GTDB-Tk.
//
// Input
// -----
// tuple val(meta), path(fasta)
// path db
//
// The GTDB-Tk database is supplied explicitly as a Nextflow path and
// exposed through GTDBTK_DATA_PATH.
//
// Output
// ------
// Per-genome GTDB-Tk classification summary, optional tree/alignments,
// complete result directory, and software version information.
//

process GTDBTK {

    tag "$meta.id"
    label 'process_db_heavy'

    conda "${moduleDir}/environment.yml"

    container "${ workflow.containerEngine == 'singularity' && !task.ext.singularity_pull_docker_container ?
        'https://depot.galaxyproject.org/singularity/gtdbtk:2.7.2--pyhdfd78af_0' :
        'quay.io/biocontainers/gtdbtk:2.7.2--pyhdfd78af_0' }"

    input:
    tuple val(meta), path(fasta)
    path db

    output:
    tuple val(meta), path("${meta.id}/classify/gtdbtk.*.summary.tsv"), emit: summary
    tuple val(meta), path("${meta.id}/classify/gtdbtk.*.classify.tree*"), emit: tree, optional: true
    tuple val(meta), path("${meta.id}/align/gtdbtk.*.msa.fasta.gz"), emit: msa, optional: true
    tuple val(meta), path("${meta.id}"), emit: results
    path "versions.yml", emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args = task.ext.args ?: ''
    def extension = fasta.name.tokenize('.').last()

    """
    export GTDBTK_DATA_PATH=${db}

    gtdbtk classify_wf \\
        $args \\
        --genome_dir . \\
        --extension ${extension} \\
        --out_dir ${meta.id} \\
        --cpus ${task.cpus} \\
        --pplacer_cpus ${task.cpus}

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        gtdbtk: \$( gtdbtk --version 2>&1 | sed -n 's/.*version //p' )
    END_VERSIONS
    """

    stub:
    """
    mkdir -p ${meta.id}/classify
    mkdir -p ${meta.id}/align

    touch ${meta.id}/classify/gtdbtk.ar53.summary.tsv
    touch ${meta.id}/classify/gtdbtk.ar53.classify.tree
    touch ${meta.id}/align/gtdbtk.ar53.msa.fasta.gz

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        gtdbtk: "2.7.2"
    END_VERSIONS
    """
}