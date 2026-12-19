process CAZYME_REPORT {
    label 'process_single'

    conda "${moduleDir}/environment.yml"
    container "${ (workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer') && !task.ext.singularity_pull_docker_container ?
        'docker://quay.io/biocontainers/python@sha256:f6b44640f06e8265ebf5ce85ca12cea53af110c188d6b4acf5f59887c24abb8f' :
        'quay.io/biocontainers/python@sha256:f6b44640f06e8265ebf5ce85ca12cea53af110c188d6b4acf5f59887c24abb8f' }"

    input:
    // The five gating tables. They are REQUIRED for the same reason they have
    // no `.ifEmpty([])` at the call site: only these five decide whether the
    // report runs at all. The remaining canonical tables are delivered as the
    // `all` output of CANONICAL_TABLES (one value that is the full list of
    // *.tsv files) so the report reads the same directory the run validated.
    path cgc_gene_table
    path cazyme_table
    path cazyme_matrix
    path cazyme_matrix_resolved
    path sulfatase_table
    path provenance
    // The whole canonical table set, one list value. Optional channels may be
    // empty (a stage that was skipped) and are copied only when non-empty.
    // Staged under all_tables/ by basename: `all` is the canonical/*.tsv
    // glob and therefore re-delivers the five gating tables above, which
    // Nextflow rejects as an input file name collision when staged flat.
    path canonical_tables, stageAs: 'all_tables/*'
    path comparative_summary
    path validation

    output:
    path "cazyme_report.html", emit: report
    path "versions.yml"      , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args = task.ext.args ?: ''
    """
    mkdir -p canonical
    for f in ${cgc_gene_table} ${cazyme_table} ${cazyme_matrix} \\
             ${cazyme_matrix_resolved} ${sulfatase_table} ${provenance}; do
        [ -s "\$f" ] && cp "\$f" canonical/ || true
    done
    # `canonical_tables` arrives as one list value holding every *.tsv the
    # canonical layer produced. Copying it whole is what lets the report map
    # each produced table to a section (or fail when one has no mapping).
    for f in ${canonical_tables} ${comparative_summary} ${validation}; do
        [ -s "\$f" ] && cp "\$f" canonical/ || true
    done

    build_cazyme_report.py \\
        $args \\
        --canonical-dir canonical \\
        --output cazyme_report.html

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: \$( python3 --version 2>&1 | sed 's/^Python //' )
    END_VERSIONS
    """

    stub:
    """
    printf '<!DOCTYPE html><html><body>stub</body></html>' > cazyme_report.html

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: "3.11"
    END_VERSIONS
    """
}
