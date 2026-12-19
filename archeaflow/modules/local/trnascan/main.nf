//
// ArcheaFlow — tRNAscan-SE
//
// Detect archaeal tRNA genes from assembled genome FASTA files.
//
// Input:
//     tuple val(meta), path(fasta)
//
// Output:
//     tuple val(meta), path("*.trnascan.txt"), emit: results
//     path "versions.yml", emit: versions
//
// The default search mode is archaeal (-A).
// Users can override this through task.ext.args.
//

process TRNASCAN {

    tag "$meta.id"
    label 'process_low'

    conda "${moduleDir}/environment.yml"

container "${ (workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer') && !task.ext.singularity_pull_docker_container ?
    'docker://quay.io/biocontainers/trnascan-se@sha256:b1697934598572cca7f512eb31ce969afcc8180ba21c82b058ee536b9b2d05a8' :
    'quay.io/biocontainers/trnascan-se@sha256:b1697934598572cca7f512eb31ce969afcc8180ba21c82b058ee536b9b2d05a8' }"
    input:
    tuple val(meta), path(fasta)

    output:
    tuple val(meta), path("*.trnascan.txt"), emit: results
    path "versions.yml", emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:

    def args   = task.ext.args ?: '-A'
    def prefix = task.ext.prefix ?: "${meta.id}"

    """
    set -euo pipefail

    echo "============================================"
    echo "ArcheaFlow — tRNAscan-SE"
    echo "============================================"
    echo "Genome : ${meta.id}"
    echo "FASTA  : ${fasta}"
    echo "Mode   : ${args}"
    echo "CPUs   : ${task.cpus}"
    echo "============================================"

    test -s "${fasta}" || {
        echo "ERROR: FASTA input is missing or empty: ${fasta}" >&2
        exit 1
    }

    tRNAscan-SE \
        ${args} \
        --thread ${task.cpus} \
        -o ${prefix}.trnascan.txt \
        ${fasta}

    # tRNAscan-SE may legitimately produce an empty result file when
    # no tRNAs are detected. An empty result is therefore valid biology,
    # not a process failure.
    if [ ! -e "${prefix}.trnascan.txt" ]; then
        echo "INFO: tRNAscan-SE produced no output file; creating an empty result."
        : > "${prefix}.trnascan.txt"
    elif [ ! -s "${prefix}.trnascan.txt" ]; then
        echo "INFO: tRNAscan-SE completed successfully but detected zero tRNAs."
    fi

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        trnascan-se: \$( tRNAscan-SE --version 2>&1 | sed -n 's/.*tRNAscan-SE \\([0-9.]*\\).*/\\1/p' )
    END_VERSIONS
    """

    stub:

    def prefix = task.ext.prefix ?: "${meta.id}"

    """
    touch ${prefix}.trnascan.txt

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        trnascan-se: "2.0.12"
    END_VERSIONS
    """
}