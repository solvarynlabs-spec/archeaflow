//
// Maximum-likelihood phylogenetic tree from a trimmed alignment. The bioconda
// `iqtree` package now resolves to the IQ-TREE 3 line (3.1.3 at scaffold
// time) — as of that rewrite the installed binary is `iqtree3`, not `iqtree`
// or `iqtree2`. This is an easy thing to get wrong copying old command
// snippets; re-check `conda list iqtree` / `iqtree3 --version` against
// whatever environment.yml resolves to before trusting the binary name below.
// Model selection + support values (-m MFP, bootstrap replicates) are set via
// conf/modules.config's ext.args, not hardcoded, so they're overridable
// per-run.
//
process IQTREE {
    tag "$meta.id"
    label 'process_iqtree'

    conda "${moduleDir}/environment.yml"
    // TODO: exact build hash not verified against quay.io/biocontainers/iqtree/tags
    // — double-check the package is still named `iqtree` (not `iqtree3`) on
    // bioconda/biocontainers before relying on this pin.
    container "${ workflow.containerEngine == 'singularity' && !task.ext.singularity_pull_docker_container ?
        'https://depot.galaxyproject.org/singularity/iqtree:3.1.3--h8471819_0' :
        'quay.io/biocontainers/iqtree:3.1.3--h8471819_0' }"

    input:
    tuple val(meta), path(alignment)

    output:
    tuple val(meta), path("*.treefile"), emit: tree
    tuple val(meta), path("*.iqtree")  , emit: report
    tuple val(meta), path("*.log")     , emit: log
    path "versions.yml"                 , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args   = task.ext.args ?: ''
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    iqtree3 \\
        -s $alignment \\
        $args \\
        -T $task.cpus \\
        --prefix $prefix

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        iqtree: \$( iqtree3 --version 2>&1 | head -n1 | sed 's/^.*version //; s/ .*\$//' )
    END_VERSIONS
    """

    stub:
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    touch ${prefix}.treefile ${prefix}.iqtree ${prefix}.log

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        iqtree: "3.1.3"
    END_VERSIONS
    """
}
