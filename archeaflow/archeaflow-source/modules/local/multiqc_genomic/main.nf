process ATLAS_TABLES {
    label 'process_single'

    conda "${moduleDir}/environment.yml"

    // NO container, deliberately (same reasoning as MULTIQC_RNA_QC): this
    // process runs the repository's own builder, which reads the canonical
    // tables and imports the CAZyme report's shared label helpers. Like
    // CANONICAL_TABLES and MERGE_QC it runs on the host under container
    // profiles, with no PyYAML or MultiQC dependency.
    //
    // This process writes the Genomic Atlas report directly. It used to emit
    // MultiQC custom-content `*_mqc.yml` tables for a second MultiQC process
    // to render, which is what made the atlas staler than its inputs and let
    // raw MAG ids reach the page: the data left the canonical directory
    // before it was rendered. The builder now reads canonical at render time
    // and content-hashes every input it consumed, so the report and its data
    // version cannot drift apart.
    //
    // Staging: `all` is the CANONICAL_TABLES *.tsv glob and arrives as one
    // list value; comparative_summary (*.json) and the validation stamp
    // (*.txt) ride alongside under distinct names, so no basename can
    // collide (the CAZYME_REPORT lesson).

    input:
    path canonical_files, stageAs: 'canonical/*'
    path comparative_summary
    path validation_gate
    path provenance, stageAs: 'canonical/provenance.yml'
    path cazyme_report, stageAs: 'companion/*'

    output:
    path 'atlas_report.html', emit: report
    path 'atlas_source_manifest.json', emit: manifest
    path "versions.yml", emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    """
    mkdir -p canonical
    for f in "${comparative_summary}" "${validation_gate}"; do
        if [ -s "\$f" ]; then cp "\$f" canonical/; fi
    done

    # The CAZyme report is published to ../report relative to the atlas. This
    # task runs before that publish step, so stage the companion file and pass
    # the final relative path explicitly; the builder emits the link only when
    # the staged file exists.
    mkdir -p companion
    cazyme_report_link=""
    if [ -s companion/cazyme_report.html ]; then
        cazyme_report_link="../report/cazyme_report.html"
    fi

    archeaflow_build.py genomic_atlas \\
        --canonical-dir canonical \\
        --outdir . \\
        --run-id "${workflow.runName}" \\
        --cazyme-report-link "\${cazyme_report_link}"

    # Freshness guard: the manifest just written must match the staged
    # canonical data. If it does not, the report is not the current data and
    # the task fails rather than publishing a stale atlas.
    archeaflow_build.py genomic_atlas \\
        --canonical-dir canonical \\
        --outdir . \\
        --check-stale

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        genomic_atlas: "2.0.0"
    END_VERSIONS
    """

    stub:
    """
    printf '<!DOCTYPE html><html><body>stub</body></html>' > atlas_report.html
    printf '{}' > atlas_source_manifest.json

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        genomic_atlas: "2.0.0"
    END_VERSIONS
    """
}
