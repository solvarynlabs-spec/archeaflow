//
// ArcheaFlow — BARRNAP
//
// Detects ribosomal RNA genes in assembled genomes.
// Default kingdom: archaea.
//
// Container strategy:
// - Singularity/Apptainer: Galaxy Project image
// - Docker: Quay.io Biocontainers image
//

process BARRNAP {

    tag "$meta.id"
    label 'process_low'

    conda "${moduleDir}/environment.yml"

container "${ (workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer') && !task.ext.singularity_pull_docker_container ?
    'docker://quay.io/biocontainers/barrnap@sha256:e018f6307a956736cb0d3b7ce2ca0bc53fb5929d52c9d843dbf369cffa1c1e99' :
    'quay.io/biocontainers/barrnap@sha256:e018f6307a956736cb0d3b7ce2ca0bc53fb5929d52c9d843dbf369cffa1c1e99' }"

    input:
    tuple val(meta), path(fasta)

    output:
    tuple val(meta), path("*.barrnap.gff"), emit: gff
    path "versions.yml", emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args   = task.ext.args ?: '--kingdom arc'
    def prefix = task.ext.prefix ?: "${meta.id}"

    """
    barrnap \\
        $args \\
        --threads $task.cpus \\
        $fasta \\
        > ${prefix}.barrnap.gff

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        barrnap: \$( barrnap --version 2>&1 | sed 's/^barrnap //' )
    END_VERSIONS
    """

    stub:
    def prefix = task.ext.prefix ?: "${meta.id}"

    """
    # Structural stub only: provide one valid 16S rRNA feature so the
    # downstream marker-selection branch is exercised during -stub-run.
    #
    # IMPORTANT: use a real contig ID from the staged FASTA. meta.id is the
    # biological genome identity, not necessarily a FASTA sequence ID.
    contig_id=\$(awk '/^>/{sub(/^>/,""); print \$1; exit}' ${fasta})

    if [ -z "\$contig_id" ]; then
        echo "BARRNAP stub: no FASTA contig ID found in ${fasta}" >&2
        exit 1
    fi

    cat <<-EOF_GFF > ${prefix}.barrnap.gff
##gff-version 3
\$contig_id\tbarrnap\trRNA\t1\t1500\t.\t+\t.\tName=16S_rRNA;product=16S ribosomal RNA
EOF_GFF

    printf '"%s":\n    barrnap: "0.9"\n' "${task.process}" > versions.yml
    """
}