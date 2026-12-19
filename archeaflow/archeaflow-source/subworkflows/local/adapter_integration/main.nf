//
// ArcheaFlow — Adapter integration subworkflow
//
// Dispatches child capability adapters (MAG05, FUNCScan) through the shared
// registry seam. This subworkflow owns the adapter_requests channel shape:
//
//     [ val(meta), val(adapter), val(request_params), path(input_file) ]
//
//   meta            the ArcheaFlow identity map (id, genome_id, sample_id...).
//   adapter         registered adapter name the registry dispatches.
//   request_params  biological request content: pipeline, pipeline_version,
//                   inputs (keyed by the adapter contract, values are the
//                   basenames of the staged input_file), parameters.
//   input_file      the adapter's primary input, staged by Nextflow.
//
// Stage 1 wiring only: the planner that maps ArcheaFlow's own outputs onto
// these requests (and resolves capability overlap, e.g. the FUNCScan CAZyme
// stream vs ArcheaFlow dbCAN) is added in a later stage on top of this same
// channel. Overlap suppression never happens inside the adapters.
//

include { ADAPTER_DISPATCH } from '../../../modules/local/adapter_dispatch/main'

workflow ADAPTER_INTEGRATION {

    take:

    ch_requests

    main:

    ch_requests_checked = ch_requests
        .map { meta, adapter, request_params, input_files ->
            def run_id = request_params?.run_id
            if (run_id == null || run_id.toString().trim().isEmpty()) {
                error "ADAPTER_INTEGRATION: ${adapter} request for ${meta?.id ?: 'unknown'} has no run_id; refusing an identity-less dispatch."
            }
            // Staging-boundary guard (v1.3.1): ADAPTER_DISPATCH stages every
            // `path(input_files)` entry under its basename and then rewrites
            // request paths by basename. Two distinct files sharing a
            // basename inside ONE dispatch request would collapse to one
            // staged path, so refuse before the process is even scheduled.
            // INPUT_VALIDATION performs the same check on the samplesheet;
            // this second pass also covers channel-derived inputs (MAG bins,
            // cohort members) and is the hard "before dispatch" guarantee.
            def collision = detectDispatchInputBasenameCollision(meta, adapter, run_id, input_files)
            if (collision) {
                error collision
            }
            tuple("${adapter}\t${run_id}", meta, adapter, request_params, input_files)
        }
        .groupTuple(by: 0)
        .map { key, metas, adapters, requests, files ->
            if (metas.size() != 1) {
                def parts = key.toString().split(/\t/, 2)
                error "ADAPTER_INTEGRATION: duplicate dispatch identity for adapter '${parts[0]}' run_id '${parts[1]}' (${metas.size()} requests); refusing to overwrite one adapter output with another."
            }
            tuple(metas[0], adapters[0], requests[0], files[0])
        }

    ADAPTER_DISPATCH(ch_requests_checked)

    ch_request = ADAPTER_DISPATCH.out.request
    ch_result  = ADAPTER_DISPATCH.out.result
    ch_versions = ADAPTER_DISPATCH.out.versions

    emit:

    request  = ch_request
    result   = ch_result
    versions = ch_versions
    done     = ch_versions.collect()
}

// ---------------------------------------------------------------------
// Per-request basename-collision guard (v1.3.1)
//
// ADAPTER_DISPATCH declares `path(input_files)`; Nextflow stages each entry
// into the task work directory under `path.getName()`. The process then
// rewrites every request input whose basename matches a staged copy, so two
// distinct files with one basename inside the same request cannot both be
// addressed. Repeated references to the SAME physical file (a shared read
// pair, a symlink alias, a normalised path) are legitimate and are not a
// collision. This runs in the pre-dispatch `map`, so a collision fails the
// run before ADAPTER_DISPATCH is scheduled and before any child adapter
// process can start.
// ---------------------------------------------------------------------
def detectDispatchInputBasenameCollision(meta, adapter, runId, inputFiles) {
    def files = []
    if (inputFiles instanceof List) {
        files = inputFiles.findAll { file -> file != null }
    } else if (inputFiles != null) {
        files = [inputFiles]
    }

    def refsByBasename = [:]
    files.each { file ->
        def basename = file.getName()
        if (!refsByBasename.containsKey(basename)) {
            refsByBasename[basename] = []
        }
        refsByBasename[basename] << file
    }

    def collisions = []
    refsByBasename.each { basename, refs ->
        if (refs.size() < 2) return
        def groups = []
        refs.each { file ->
            def group = groups.find { candidate -> dispatchSamePhysicalFile(candidate[0], file) }
            if (group != null) {
                group << file
            } else {
                groups << [file]
            }
        }
        if (groups.size() > 1) {
            collisions << [basename: basename, groups: groups]
        }
    }

    if (collisions) {
        def detail = collisions.collect { collision ->
            def sides = collision.groups.collect { group ->
                group.collect { file -> file.toString() }.join(' + ')
            }
            "basename '${collision.basename}' resolves to ${collision.groups.size()} " +
                "distinct files: " + sides.join('  vs  ')
        }
        return "ADAPTER_INTEGRATION: ${adapter} request for ${meta?.id ?: 'unknown'} " +
               "(run_id '${runId}') has colliding input basenames; distinct files " +
               "would be staged under the same name and one could be silently " +
               "substituted. The adapter was NOT dispatched. " + detail.join(' | ')
    }
    return null
}

def dispatchSamePhysicalFile(a, b) {
    try {
        return java.nio.file.Files.isSameFile(
            java.nio.file.Paths.get(a.toString()),
            java.nio.file.Paths.get(b.toString())
        )
    } catch (Exception _ignored) {
        // A path that cannot be resolved is treated as a distinct file: the
        // collision is reported rather than silently assumed away.
        return false
    }
}