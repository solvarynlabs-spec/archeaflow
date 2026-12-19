//
// All-vs-all Mash distance estimation. Takes the combined sketch (MASH_PASTE
// output) as both query and reference to produce the full pairwise distance
// matrix in one call — far cheaper than N^2 individual `mash dist` calls (see
// the Mash paper's own RefSeq benchmark for why this is the standard idiom).
// Output stays in Mash's native 5-column TSV (reference, query, distance,
// p-value, shared-hashes) with no header — standardisation into a square
// matrix or phylogenetic-distance object is parser-layer work, not this
// module's job. Not tagged: whole-collection output, same as MASH_PASTE.
//
// `stageAs` on both inputs: the same sketch file is intentionally passed
// as both `reference` and `query` (self-comparison, see above) — without
// explicit distinct staged names, Nextflow tries to stage the identical
// source file under its own basename for both `path` declarations at
// once and refuses ("multiple input files for ... all_genomes.msh").
// Found by an actual `-stub-run`, not by reading the code — the two
// separate `path reference` / `path query` declarations look completely
// ordinary in isolation; the collision only shows up once you know
// they're called with the same channel.
//
process MASH_DIST {
    label 'process_low'

    conda "${moduleDir}/environment.yml"
    // TODO: exact build hash not verified against quay.io/biocontainers/mash/tags.
    container "${ workflow.containerEngine == 'singularity' && !task.ext.singularity_pull_docker_container ?
        'https://depot.galaxyproject.org/singularity/mash:2.3--hf85e966_11' :
        'quay.io/biocontainers/mash:2.3--hf85e966_11' }"

    input:
    path reference, stageAs: 'reference.msh'
    path query, stageAs: 'query.msh'

    output:
    path "*.tsv"        , emit: dist
    path "versions.yml" , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args   = task.ext.args ?: ''
    def prefix = task.ext.prefix ?: 'mash_distances'
    """
    mash dist \\
        $args \\
        -p $task.cpus \\
        $reference \\
        $query \\
        > ${prefix}.tsv

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        mash: \$( mash --version )
    END_VERSIONS
    """

    stub:
    def prefix = task.ext.prefix ?: 'mash_distances'
    """
    touch ${prefix}.tsv

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        mash: "2.3"
    END_VERSIONS
    """
}
