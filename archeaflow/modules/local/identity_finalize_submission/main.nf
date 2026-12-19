//
// IDENTITY_FINALIZE_SUBMISSION — aggregate per-request identity digests into
// one parent submission, publish the canonical identity TSV sidecars, and
// emit one additive envelope per adapter request.
//
// The UUIDv4 submission_id is generated here (or reused from an explicitly
// supplied resume envelope) and never derived from a run/request digest. A
// changed logical request fails resume validation rather than silently
// reusing a submission.
//
process IDENTITY_FINALIZE_SUBMISSION {
    tag "submission"

    label 'process_single'

    input:
    path digests
    path samplesheet
    path identity_config
    val identity_python
    val identity_provenance
    val identity_resume_envelope

    output:
    path "identity_artifacts/*.tsv"     , emit: artifacts
    path "envelopes/envelope_*.json"    , emit: envelopes
    path "submission_summary.json"      , emit: summary
    path "versions.yml"                 , emit: versions

    script:
    def digest_args = digests.collect { "\"${it}\"" }.join(' ')
    def resume_args = identity_resume_envelope ? "--resume-envelope \"${identity_resume_envelope}\"" : ''
    def provenance_args = identity_provenance ? "--runtime-provenance \"${identity_provenance}\"" : ''
    """
    mkdir -p identity_artifacts envelopes

    ARCHEAFLOW_IDENTITY_PROVENANCE="${identity_provenance}" \\
    "${identity_python}" "${projectDir}/bin/identity/identity_parent.py" \\
        finalize-submission \\
        --samplesheet "${samplesheet}" \\
        --digests ${digest_args} \\
        --config "${identity_config}" \\
        ${resume_args} \\
        ${provenance_args} \\
        --output-dir identity_artifacts \\
        --envelope-dir envelopes \\
        --summary submission_summary.json

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        archeaflow_identity: 1.1.0
        python: \$("${identity_python}" --version 2>&1 | sed 's/^Python //')
    END_VERSIONS
    """
}
