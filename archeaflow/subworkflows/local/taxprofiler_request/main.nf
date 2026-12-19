//
// ArcheaFlow — TaxProfiler request producer (planner-driven, Stage 2I)
//
// Turns INPUT_VALIDATION raw-reads records into the adapter request tuples
// ADAPTER_INTEGRATION already dispatches, gated and shaped by the capability
// planner:
//
//     [ val(meta), val('taxprofiler'), val(request_params), path(input_files) ]
//
// CAPABILITY SELECTION IS THE PLANNER'S, NOT THIS PRODUCER'S
//
// This producer consumes `ch_plan` — [ sample_id, capabilities ] — from
// CAPABILITY_PLANNING and emits nothing for a row whose plan entry is empty
// or null. It never re-derives dispatch from the row: the DECISION
// `taxonomic_profiling` is authoritative.
//
// EXPLICIT PLATFORM, EXPLICIT IDENTITY
//
// nf-core/taxprofiler 2.0.1's native input schema requires `sample`,
// `run_accession` and `instrument_platform`, and this adapter's MVP scope
// is ILLUMINA paired-end short reads. A dispatched row that declares no
// `instrument_platform` fails loud here — the platform is explicit
// per-sample metadata, never inferred from filenames. `run_accession` is
// accepted where the samplesheet supplies it and omitted from the request
// otherwise; the adapter then assigns the deterministic fallback
// (`sample_id`) and RECORDS the assignment source
// (`supplied` vs `parent-assigned`) in its staging manifest and handoff.
//
// THE REQUEST IS RUN-SCOPED, NOT SAMPLE-SCOPED
//
// Like nf-core/funcscan, a taxprofiler invocation is cross-sample: all
// dispatched read pairs are grouped into ONE request, and the adapter
// stages the native multi-record `input.csv` (plus `databases.csv`) that
// the parent's basename-based staging could never produce. Identity for
// every sample travels inside the envelope and handoff.
//
// DATABASES ARE PARENT-OWNED SELECTIONS, CARRIED VERBATIM
//
// The MVP tool set is Kraken2 classification + Bracken re-estimation +
// Taxpasta standardisation. The parent selects one Kraken2/Bracken
// database pair sharing a single `db_name` (the join key Bracken uses to
// re-estimate the matching Kraken2 report); paths and parameters are
// passed verbatim, validated by the adapter (existence/readability, unique
// (tool, db_name), matching db pair). The adapter never downloads,
// extracts into, modifies, or commits a database, and never invents
// versions or checksums.
//

def runIdFor(prefix, detail) {
    // Deterministic run_id derived from the request content (pipeline,
    // version, inputs, parameters), matching MAG05_REQUEST/FUNCSCAN_REQUEST:
    // content-derived ids keep the dispatch task hash stable across
    // identical launches, so -resume works and the manifest identity is
    // reproducible.
    def md = java.security.MessageDigest.getInstance('MD5')
    md.update(detail.toString().getBytes('UTF-8'))
    def hex = md.digest().collect { String.format('%02x', it) }.join('')
    return "${prefix}-${hex[0..11]}"
}

//
// TaxProfiler-specific Nextflow runtime gate. nf-core/taxprofiler 2.0.1
// declares `manifest.nextflowVersion = '!>=25.10.4'`; this gate fails the
// run loudly at orchestration time — BEFORE any stage executes — when the
// launching Nextflow is older. It deliberately does NOT raise ArcheaFlow's
// own minimum version (the MAG05/FUNCScan boundary is unaffected); the
// adapter executor re-checks defensively on the real launch path.
//
def requireTaxProfilerNextflow() {
    // Declared inside the function: a top-level assignment between script
    // declarations is rejected by the Nextflow parser ("Statements cannot be
    // mixed with script declarations").
    def min_nextflow = '25.10.4'
    def found = (nextflow.version.toString() =~ /(\d+)\.(\d+)\.(\d+)/)
    if (!found.find()) {
        error "TAXPROFILER_REQUEST: could not parse a Nextflow version from " +
              "'${nextflow.version}'; nf-core/taxprofiler 2.0.1 requires " +
              "Nextflow >= ${min_nextflow} and this run cannot be " +
              "verified. Refusing to dispatch rather than launching a child " +
              "pipeline that may fail mid-run."
    }
    def foundTriple = [found.group(1).toInteger(), found.group(2).toInteger(), found.group(3).toInteger()]
    def minMatcher = (min_nextflow =~ /(\d+)\.(\d+)\.(\d+)/)
    minMatcher.find()
    def minTriple = [minMatcher.group(1).toInteger(), minMatcher.group(2).toInteger(), minMatcher.group(3).toInteger()]
    // Compare tuple components one by one: Groovy has no ordering for
    // ArrayList vs ArrayList, so `foundTriple < minTriple` throws
    // IllegalArgumentException. Zero-padding each component keeps the
    // lexicographic string comparison equivalent to a numeric one for any
    // real Nextflow version.
    def foundRank = foundTriple.collect { it.toString().padLeft(12, '0') }.join('.')
    def minRank = minTriple.collect { it.toString().padLeft(12, '0') }.join('.')
    if (foundRank < minRank) {
        error "TAXPROFILER_REQUEST: found Nextflow " +
              "${foundTriple.join('.')} but nf-core/taxprofiler 2.0.1 requires " +
              "Nextflow >= ${min_nextflow}. TaxProfiler was NOT " +
              "dispatched. Upgrade Nextflow for this run; ArcheaFlow's own " +
              "minimum is unchanged."
    }
}

workflow TAXPROFILER_REQUEST {

    take:

    ch_reads      // channel: [ val(meta), path(r1), path(r2), val(assembly) ]
    ch_plan       // channel: [ val(sample_id), val(capabilities) ] from CAPABILITY_PLANNING

    main:

    ch_dispatched = ch_reads
        .map { meta, r1, r2, assembly -> [ meta.sample_id, meta, r1, r2 ] }
        .join(ch_plan, by: 0)
        .filter { tuple -> tuple[4] != null && !((tuple[4] as List).isEmpty()) }

    // Orchestration-time gate: runs once when this workflow is instantiated
    // with at least one dispatched row. A run whose planner dispatched
    // TaxProfiler on an old Nextflow fails here, before any task runs.
    ch_dispatched.subscribe {
        requireTaxProfilerNextflow()
        // Unsubscribe after the first row: one gate evaluation per run is
        // enough, and the error must not depend on channel completion order.
        // (subscribe on a queue channel fires per element; throwing from the
        // closure fails the run deterministically on the first element.)
    }

    ch_requests = ch_dispatched
        .map { sample_id, meta, r1, r2, capabilities -> [ 'taxprofiler-run', meta, r1, r2, capabilities ] }
        .groupTuple(by: 0)
        .map { runkey, metas, r1s, r2s, capss ->
            def entries = []
            def input_files = []
            (0..<(metas as List).size()).each { i ->
                def meta = (metas as List)[i]
                def platform = meta.instrument_platform?.toString()?.trim()
                if (!platform) {
                    error "TAXPROFILER_REQUEST: capability plan dispatched " +
                          "taxonomic_profiling for ${meta.sample_id} but the " +
                          "samplesheet row declares no instrument_platform. " +
                          "TaxProfiler requires an explicit platform " +
                          "(native schema requirement); it is never inferred " +
                          "from filenames."
                }
                entries << [
                    sample_id:           meta.sample_id,
                    short_reads_1:       (r1s as List)[i].getName(),
                    short_reads_2:       (r2s as List)[i].getName(),
                    instrument_platform: platform
                ] + (meta.run_accession ? [ run_accession: meta.run_accession ] : [:])
                input_files << (r1s as List)[i]
                input_files << (r2s as List)[i]
            }

            if (!params.taxprofiler_kraken2_db) {
                error "TAXPROFILER_REQUEST: taxonomic_profiling was dispatched but " +
                      "--taxprofiler_kraken2_db is not set. The MVP tool set is " +
                      "Kraken2 + Bracken; a profiler run without a database is " +
                      "not a run."
            }
            if (!params.taxprofiler_bracken_db) {
                error "TAXPROFILER_REQUEST: taxonomic_profiling was dispatched but " +
                      "--taxprofiler_bracken_db is not set. The MVP tool set is " +
                      "Kraken2 + Bracken; supply the matching Bracken database " +
                      "(the same directory as the Kraken2 database) or do not " +
                      "request taxonomic_profiling."
            }

            // Native-correct single-database request. nf-core/taxprofiler
            // runs Kraken2 itself for every bracken row ("bracken also implies
            // running kraken2 on the same database"), so one bracken row is
            // how a single database yields both the Kraken2 report and the
            // Bracken re-estimation. Declaring a dedicated kraken2 row with
            // the same db_name makes 2.0.1 run Bracken twice and fail its
            // TAXPASTA_MERGE step on duplicate output names; the adapter
            // rejects that shape too. The MVP therefore requires both
            // parameters to point at the one database directory that carries
            // the Kraken2 index and the Bracken k-mer distributions.
            def kraken2_db_path = params.taxprofiler_kraken2_db.toString()
            def bracken_db_path = params.taxprofiler_bracken_db.toString()
            if (new File(kraken2_db_path).canonicalPath != new File(bracken_db_path).canonicalPath) {
                error "TAXPROFILER_REQUEST: --taxprofiler_kraken2_db and " +
                      "--taxprofiler_bracken_db must reference the same database " +
                      "directory for this MVP (nf-core/taxprofiler runs the " +
                      "Kraken2 step of a Bracken job against the Bracken database " +
                      "directory, which must also carry the Kraken2 index). Got " +
                      "${kraken2_db_path} and ${bracken_db_path}."
            }

            def db_name = params.taxprofiler_db_name
            def kraken2_params = params.taxprofiler_kraken2_db_params ?: ''
            def bracken_params = params.taxprofiler_bracken_db_params ?: ''
            // For a bracken row nf-core splits db_params on ';': Kraken2 args
            // first, Bracken args second. Empty on both sides stays empty.
            def combined_params = (kraken2_params || bracken_params)
                ? "${kraken2_params};${bracken_params}"
                : ''

            def databases = [
                [
                    tool:      'bracken',
                    db_name:   db_name,
                    db_path:   bracken_db_path,
                    db_params: combined_params,
                    db_type:   params.taxprofiler_db_type ?: 'short'
                ]
            ]

            def request_payload = [
                pipeline:         'nf-core/taxprofiler',
                pipeline_version: '2.0.1',
                inputs:           entries,
                parameters: [
                    run_bracken:                true,
                    run_profile_standardisation: true,
                    databases:                  databases
                ]
            ]

            def request_params = request_payload + [
                run_id: runIdFor('taxprofiler', request_payload)
            ]

            tuple([ id: 'taxprofiler', sample_id: 'taxprofiler', genome_id: 'taxprofiler' ],
                  'taxprofiler', request_params, input_files)
        }

    emit:

    requests = ch_requests // channel: [ val(meta), val('taxprofiler'), val(request), path(files) ]
}
