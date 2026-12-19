//
// B3 — SOFTWARE_VERSIONS
//
// Collates the `versions.yml` emitted by every process that ACTUALLY RAN
// into a single provenance artifact.
//
// Before this, `ARCHEAFLOW.out.versions` was emitted and then consumed by
// nothing — main.nf never read it, so no run produced any software
// provenance record at all (docs/FINAL_DEBUG_AUDIT.md DEF-06).
//
// The record is built from what executed, never from documentation: each
// input file was written by a real task's `script:` block, usually by
// asking the tool itself for its version. A process that was skipped
// contributes no file, and therefore no entry — so this artifact cannot
// claim a tool ran when it did not.
//
// A `-stub-run` is marked as such. Stub blocks emit the version strings
// without executing the tool, so recording them unqualified would assert
// an execution that never happened.
//
process SOFTWARE_VERSIONS {
    label 'process_single'

    conda "${moduleDir}/environment.yml"
    // Same image as MERGE_QC and CANONICAL_TABLES rather than a
    // pyyaml-specific one: this process needs only python3 + PyYAML, and
    // reusing an image the run already pulls avoids both an extra pull and
    // the risk of naming a tag that does not exist. Like MERGE_QC's, this
    // image name has NOT been verified against a registry from this
    // environment -- confirm it before the first -profile docker run.
    container "${ (workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer') && !task.ext.singularity_pull_docker_container ?
        'docker://quay.io/biocontainers/pandas@sha256:509adc4983db6c608fa516bea822c29bf34d5b3f039d331fc705fc27492a0987' :
        'quay.io/biocontainers/pandas@sha256:509adc4983db6c608fa516bea822c29bf34d5b3f039d331fc705fc27492a0987' }"

    input:
    path versions

    output:
    path "software_versions.yml"      , emit: yml
    path "software_versions_mqc.yml"  , emit: mqc

    when:
    task.ext.when == null || task.ext.when

    script:
    def stub_note = workflow.stubRun ? 'true' : 'false'
    """
    collate_versions.py \\
        --inputs ${versions} \\
        --pipeline-name '${workflow.manifest.name ?: "archeaflow"}' \\
        --pipeline-version '${workflow.manifest.version ?: "unknown"}' \\
        --nextflow-version '${workflow.nextflow.version}' \\
        --container-engine '${workflow.containerEngine ?: "none"}' \\
        --run-id '${workflow.sessionId}' \\
        --stub-run ${stub_note} \\
        --out software_versions.yml \\
        --out-mqc software_versions_mqc.yml
    """

    stub:
    """
    collate_versions.py \\
        --inputs ${versions} \\
        --pipeline-name '${workflow.manifest.name ?: "archeaflow"}' \\
        --pipeline-version '${workflow.manifest.version ?: "unknown"}' \\
        --nextflow-version '${workflow.nextflow.version}' \\
        --container-engine '${workflow.containerEngine ?: "none"}' \\
        --run-id '${workflow.sessionId}' \\
        --stub-run true \\
        --out software_versions.yml \\
        --out-mqc software_versions_mqc.yml
    """
}
