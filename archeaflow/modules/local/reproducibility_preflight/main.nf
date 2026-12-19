//
// REPRODUCIBILITY_PREFLIGHT — single parent-workflow barrier before any child.
//
// This process runs once, after the parent has decided which databases its
// enabled stages require, and before either adapter dispatch seam can receive
// a request. It performs only local checks:
//
//   * every required directory database is read deeply and must report
//     CONTENT_VERIFIED against a manifest authenticated by an external
//     digest (the caller never supplies a fingerprint as a trust anchor);
//   * the container lock is structurally valid and the platform of the
//     engine Nextflow will actually use is supported by every pin.
//
// It never contacts a registry, never records a manifest, never updates an
// expected digest, and never writes into a database tree. On any failure it
// writes no success receipt, so the channel dependency added in
// workflows/archeaflow.nf cannot release a child dispatch.
//
process REPRODUCIBILITY_PREFLIGHT {
    tag "reproducibility-preflight"

    label 'process_single'

    conda "${moduleDir}/environment.yml"

    input:
    path preflight_tool
    path database_manifest_tool
    path pin_container_tool
    path container_lock
    path container_contract
    path database_trust
    val  container_engine
    val  database_requirements   // list of [resource_id, path] maps

    output:
    path "reproducibility_preflight.json", emit: report
    path "versions.yml"                , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def requirements_json = groovy.json.JsonOutput.toJson(database_requirements)
    """
    cat > database_requirements.json <<'REQUIREMENTS_JSON'
    ${requirements_json}
    REQUIREMENTS_JSON

    python3 "${preflight_tool}" \\
        --report reproducibility_preflight.json \\
        --container-lock "${container_lock}" \\
        --container-contract "${container_contract}" \\
        --engine "${container_engine}" \\
        --database-trust "${database_trust}" \\
        --database-requirements database_requirements.json

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: \$( python3 --version 2>&1 | sed 's/^Python //' )
        pyyaml: \$( python3 -c 'import yaml; print(yaml.__version__)' )
    END_VERSIONS
    """

    stub:
    def requirements_json = groovy.json.JsonOutput.toJson(database_requirements)
    """
    cat > database_requirements.json <<'REQUIREMENTS_JSON'
    ${requirements_json}
    REQUIREMENTS_JSON

    cat > reproducibility_preflight.json <<'STUB_REPORT'
    {
      "schema": {
        "id": "archeaflow-reproducibility-preflight",
        "version": 1,
        "stage": "7C.2-C"
      },
      "status": "STUB",
      "stub_run": true,
      "note": "stub-run: no database content or container platform was checked",
      "container_lock": {
        "structural_validation": "NOT_PERFORMED",
        "host_compatibility": "NOT_PERFORMED",
        "registry_access": "NONE"
      },
      "database_integrity": {
        "verification": "NOT_PERFORMED",
        "databases": []
      }
    }
    STUB_REPORT

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: "3.11"
        pyyaml: "6.0"
    END_VERSIONS
    """
}
