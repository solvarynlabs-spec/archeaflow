//
// IDENTITY_PHASE3_PREFLIGHT — parent-side, additive Phase 3 gate.
//
// This process proves that the persistent identity root is physically separate
// from the Nextflow work directory and resolved pipeline output directory,
// exists, is writable, and supports exclusive file locking before any adapter
// is executed. It runs
// the installed archeaflow_identity wheel through the exact parent Python
// 3.12.4 runtime; it never imports the identity source tree and never creates
// a fallback root for the caller.
//
process IDENTITY_PHASE3_PREFLIGHT {
    tag "phase3-preflight"

    label 'process_single'

    input:
    val identity_python
    val identity_provenance
    val identity_root
    val runtime_base
    val work_dir
    val outdir
    path samplesheet
    path identity_config

    output:
    path "phase3_preflight.json" , emit: preflight
    path "versions.yml"          , emit: versions

    script:
    """
    ARCHEAFLOW_IDENTITY_PROVENANCE="${identity_provenance}" \\
    "${identity_python}" "${projectDir}/bin/identity/identity_parent.py" \\
        phase3-preflight \\
        --root "${identity_root}" \\
        --base-dir "${runtime_base}" \\
        --work-dir "${work_dir}" \\
        --outdir "${outdir}" \\
        --output phase3_preflight.json \\
        --samplesheet "${samplesheet}" \\
        --config "${identity_config}"

cat <<-END_VERSIONS > versions.yml
"${task.process}":
    archeaflow_identity: 1.1.0
    python: \$("${identity_python}" --version 2>&1 | sed 's/^Python //')
END_VERSIONS
    """
}
