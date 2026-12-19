//
// PROVENANCE — record what produced this run's canonical data.
//
// WHY THIS IS BUILT AT LAUNCH RATHER THAN FROM software_versions.yml
//
// SOFTWARE_VERSIONS aggregates versions.yml from every process that ran,
// including CANONICAL_TABLES. Feeding its output back into CANONICAL_TABLES
// would be a dependency cycle and the DAG would deadlock. Everything recorded
// here is known before any process starts — Nextflow supplies the session ID,
// manifest version and command line at initialisation, and the database
// fingerprints are read from stamps written when the databases were staged.
//
// Tool versions are deliberately NOT duplicated here. They land in
// pipeline_info/software_versions.yml keyed by the same session id that appears
// as run_id, so one join reaches them and there is no second copy that could
// disagree with the first.
//
// WHAT THIS CLOSES
//
// Until now a canonical table could not answer "which dbCAN database produced
// this row?" — the databases are staged manually and ship no version file. The
// fingerprint does not invent a release number; it records the content, which
// is what makes two result sets comparable or not.
//
process PROVENANCE {
    label 'process_single'

    conda "${moduleDir}/environment.yml"

    input:
    val  run_id
    val  pipeline_version
    val  nextflow_version
    val  container_engine
    val  command_line
    val  input_samplesheet
    val  started_at
    val  database_specs      // list of "name=path", already filtered by the caller

    output:
    path "provenance.yml", emit: provenance
    path "versions.yml"  , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def databases = database_specs.collect { "--database '${it}'" }.join(' \\\n        ')
    """
    build_provenance.py \\
        --run-id '${run_id}' \\
        --pipeline-version '${pipeline_version}' \\
        --nextflow-version '${nextflow_version}' \\
        --container-engine '${container_engine}' \\
        --command-line '${command_line}' \\
        --input '${input_samplesheet}' \\
        --started-at '${started_at}' \\
        ${databases} \\
        --output provenance.yml

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: \$( python3 --version 2>&1 | sed 's/^Python //' )
    END_VERSIONS
    """

    stub:
    """
    printf '# ArcheaFlow run provenance\\nrun:\\n  run_id: stub\\n' > provenance.yml

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: "3.12"
    END_VERSIONS
    """
}
