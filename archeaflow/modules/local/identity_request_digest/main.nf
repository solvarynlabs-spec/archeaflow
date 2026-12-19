//
// IDENTITY_REQUEST_DIGEST — parent-side, additive Phase 2 identity digests.
//
// This process runs the installed archeaflow_identity wheel with the exact
// Python 3.12.4 runtime. It never imports the identity source tree and never
// changes the adapter request shape: the emitted JSON is metadata only and is
// joined back onto the original request before ADAPTER_INTEGRATION dispatches
// it. Raw file bytes (not paths, basenames, timestamps, or session metadata)
// are hashed under the canonical manifest formula.
//
process IDENTITY_REQUEST_DIGEST {
    tag "${adapter}|${request_params?.run_id}"

    label 'process_single'

    input:
    tuple val(meta), val(adapter), val(request_params), path(input_files)
    path samplesheet
    path identity_config
    val identity_python
    val identity_provenance

    output:
    path "request_identity_*.json", emit: identity_digest
    path "versions.yml"           , emit: versions

    script:
    def run_id = request_params?.run_id?.toString() ?: ''
    def safe_id = run_id.replaceAll(/[^A-Za-z0-9_.-]+/, '_').take(80)
    def request = groovy.json.JsonOutput.toJson(request_params)
    """
    cat > request.json <<'JSON'
    ${request}
    JSON

    ARCHEAFLOW_IDENTITY_PROVENANCE="${identity_provenance}" \\
    "${identity_python}" "${projectDir}/bin/identity/identity_parent.py" \\
        digest-request \\
        --samplesheet "${samplesheet}" \\
        --request request.json \\
        --config "${identity_config}" \\
        --work-dir "\$PWD" \\
        --adapter "${adapter}" \\
        --output "request_identity_${adapter}_${safe_id}.json"

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        archeaflow_identity: 1.1.0
        python: \$("${identity_python}" --version 2>&1 | sed 's/^Python //')
    END_VERSIONS
    """
}
