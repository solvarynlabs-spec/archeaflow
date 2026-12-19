//
// IDENTITY_PUBLISH_PHASE4 — one submission-level call to the accepted Phase 4
// publisher transaction.
//
// This process is deliberately a single task: every Phase 2 envelope, executed
// request, Phase 3 artifact, and normalized MAG v1.1 handoff is assembled into
// one candidate document so the publisher is invoked exactly once per
// submission. The wrapper reads only declared paths and adapter-declared
// identities; it never derives IDs or roles from staged filenames.
//
process IDENTITY_PUBLISH_PHASE4 {
    tag "phase4-publish"

    label 'process_single'

    input:
    path phase2_files
    path phase3_files
    val requests
    val envelopes
    val artifacts
    val summaries
    val metadata
    val handoffs
    val identity_python
    val identity_provenance
    val identity_root
    val runtime_base
    val work_dir
    val output_dir
    val phase4_enabled

    output:
    path "phase4_publication.json"          , emit: publication
    path "phase4_candidates.json"           , emit: candidates
    path "phase4_failure.json"              , emit: failure, optional: true
    path "versions.yml"                     , emit: versions

    when:
    phase4_enabled

    script:
    // Glob outputs can arrive as one nested list; other inputs are single
    // values. Normalize both to a flat list of exact path strings here.
    def inputs = groovy.json.JsonOutput.toJson([
        phase2_files: (phase2_files instanceof List ? phase2_files : [phase2_files]).flatten().collect { it.toString() },
        phase3_files: (phase3_files instanceof List ? phase3_files : [phase3_files]).flatten().collect { it.toString() },
        requests: (requests instanceof List ? requests : [requests]).flatten().collect { it.toString() },
        envelopes: (envelopes instanceof List ? envelopes : [envelopes]).flatten().collect { it.toString() },
        artifacts: (artifacts instanceof List ? artifacts : [artifacts]).flatten().collect { it.toString() },
        phase3_summaries: (summaries instanceof List ? summaries : [summaries]).flatten().collect { it.toString() },
        phase3_metadata: (metadata instanceof List ? metadata : [metadata]).flatten().collect { it.toString() },
        handoffs: (handoffs instanceof List ? handoffs : [handoffs]).flatten().collect { it.toString() }
    ])
    """
    cat > phase4_inputs.json <<'JSON'
    ${inputs}
    JSON

    ARCHEAFLOW_IDENTITY_PROVENANCE="${identity_provenance}" \\
    "${identity_python}" "${projectDir}/bin/identity/phase4_parent.py" \\
        publish-generation \\
        --inputs phase4_inputs.json \\
        --root "${identity_root}" \\
        --base-dir "${runtime_base}" \\
        --work-dir "${work_dir}" \\
        --output-dir "${output_dir}" \\
        --phase2-dir phase2_input \\
        --phase3-dir phase3_input \\
        --output phase4_publication.json \\
        --candidates-output phase4_candidates.json \\
        --failure-output phase4_failure.json

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        archeaflow_identity: 1.1.0
        python: \$("${identity_python}" --version 2>&1 | sed 's/^Python //')
    END_VERSIONS
    """
}
