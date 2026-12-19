//
// ArcheaFlow — FastANI
//
// Whole-genome Average Nucleotide Identity (ANI)
// ------------------------------------------------
//
// Runs FastANI in all-vs-all mode using the complete genome collection.
//
// Input:
//   fastas = staged genome FASTA files
//
// Output:
//   *.tsv       = native FastANI all-vs-all result
//   versions.yml
//
// FastANI output is intentionally left untouched here.
// Parsing and canonicalisation belong to downstream layers.
//

process FASTANI {

    label 'process_low'

    /*
     * Conda environment
     *
     * Kept for environments where Conda is preferred.
     */
    conda "${moduleDir}/environment.yml"

    /*
     * Container
     *
     * IMPORTANT:
     * The previous image
     *
     *   biocontainers/fastani:1.34--hb66fcc3_7
     *
     * is not available from the Docker registry.
     *
     * Use the BioContainers image corresponding to the valid
     * FastANI 1.34 build instead.
     */
    container "${ (workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer') && !task.ext.singularity_pull_docker_container ?
    'docker://quay.io/biocontainers/fastani@sha256:0723121d8154f7e4917304142824d12bff93494d2b2ed4ab072d51eccf6c8494' :
    'quay.io/biocontainers/fastani@sha256:0723121d8154f7e4917304142824d12bff93494d2b2ed4ab072d51eccf6c8494' }"


    /*
     * -------------------------------------------------------------------------
     * INPUT
     * -------------------------------------------------------------------------
     */

    input:

    /*
     * A collection of genome FASTA files.
     *
     * Nextflow stages these files into the task directory.
     */
    path fastas


    /*
     * -------------------------------------------------------------------------
     * OUTPUT
     * -------------------------------------------------------------------------
     */

    output:

    /*
     * Native FastANI result.
     *
     * The filename is controlled by task.ext.prefix.
     */
    path "*.tsv",        emit: ani

    /*
     * Software provenance.
     */
    path "versions.yml", emit: versions


    /*
     * -------------------------------------------------------------------------
     * CONDITIONAL EXECUTION
     * -------------------------------------------------------------------------
     */

    when:

    task.ext.when == null || task.ext.when


    /*
     * -------------------------------------------------------------------------
     * MAIN EXECUTION
     * -------------------------------------------------------------------------
     */

script:
def args   = task.ext.args ?: ''
def prefix = task.ext.prefix ?: 'fastani_all_vs_all'
"""
# Build FastANI query/reference lists.
printf '%s\\n' $fastas > genome_list.txt

# FastANI all-vs-all comparison.
fastANI \\
    $args \\
    --ql genome_list.txt \\
    --rl genome_list.txt \\
    -t $task.cpus \\
    -o ${prefix}.tsv

# Record software version.
cat <<-END_VERSIONS > versions.yml
"${task.process}":
    fastani: \$( fastANI --version 2>&1 | sed 's/version //' )
END_VERSIONS
"""


    /*
     * -------------------------------------------------------------------------
     * STUB MODE
     * -------------------------------------------------------------------------
     *
     * Stub mode validates workflow wiring without requiring FastANI.
     */

    stub:

    def prefix = task.ext.prefix ?: 'fastani_all_vs_all'

    """
    touch ${prefix}.tsv

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        fastani: "1.34"
    END_VERSIONS
    """
}
