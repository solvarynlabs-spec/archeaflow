//
// Multiple sequence alignment. Generic by design (tagged by meta.id, not
// "sample") so it stays reusable outside ArcheaFlow — whatever upstream
// wants aligned (single-copy marker proteins, a concatenated supermatrix,
// rRNA genes, ...) hands this one multi-FASTA and gets one aligned
// multi-FASTA back. Which sequences to feed it (single-copy ortholog
// extraction, marker selection) is a builder-layer decision not yet part of
// this architecture's tool list — see subworkflows/local/comparative_genomics
// for how the take: channel is documented until that builder exists.
//
process MAFFT {
    tag "$meta.id"
    label 'process_mafft'

    conda "${moduleDir}/environment.yml"
    // TODO: exact build hash not verified against quay.io/biocontainers/mafft/tags.
    container "${ workflow.containerEngine == 'singularity' && !task.ext.singularity_pull_docker_container ?
        'https://depot.galaxyproject.org/singularity/mafft:7.525--h031d066_1' :
        'quay.io/biocontainers/mafft:7.525--h031d066_1' }"

    input:
    tuple val(meta), path(fasta)

    output:
    tuple val(meta), path("*.aln.fasta"), emit: alignment
    path "versions.yml"                 , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args   = task.ext.args ?: '--auto'
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    mafft \\
        $args \\
        --thread $task.cpus \\
        $fasta \\
        > ${prefix}.aln.fasta

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        mafft: \$( mafft --version 2>&1 | sed 's/^v//; s/ .*\$//' )
    END_VERSIONS
    """

    stub:
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    touch ${prefix}.aln.fasta

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        mafft: "7.525"
    END_VERSIONS
    """
}
