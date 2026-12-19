//
// ArcheaFlow — Master Orchestration Workflow
//
// Purpose:
//   Coordinate the major ArcheaFlow stages while keeping all biological
//   and tool-specific logic inside dedicated subworkflows/modules.
//
// Pipeline:
//
//   INPUT VALIDATION
//          |
//          v
//         QC
//          |
//          v
//   FUNCTIONAL ANNOTATION
//      |       |       |
//    dbCAN  eggNOG  InterProScan
//          |
//          v
//   COMPARATIVE GENOMICS
//          |
//          v
//   CANONICAL DATA
//
// Design principles:
//
//   1. Major stages can be skipped independently.
//   2. Annotation tools can be skipped independently.
//   3. A database is required only when its corresponding tool is enabled.
//   4. Skipped tools produce no fake biological output.
//   5. Canonical tables consume only outputs from tools that actually ran.
//   6. This file orchestrates; tool logic belongs in modules/local/*.
//


nextflow.enable.dsl = 2


// ============================================================================
// SUBWORKFLOW IMPORTS
// ============================================================================

include {
    INPUT_VALIDATION
} from '../subworkflows/local/input_validation'

include {
    QC
} from '../subworkflows/local/qc'

include {
    FUNCTIONAL_ANNOTATION
} from '../subworkflows/local/functional_annotation'

include {
    COMPARATIVE_GENOMICS
} from '../subworkflows/local/comparative_genomics'

include {
    CANONICAL_DATA
} from '../subworkflows/local/canonical_data/main'

include {
    SELECT_REPRESENTATIVE_16S
} from '../modules/local/select_representative_16s/main'

include {
    CAZYME_REPORT
} from '../modules/local/cazyme_report/main'

include {
    ADAPTER_INTEGRATION
} from '../subworkflows/local/adapter_integration/main'

include {
    CAPABILITY_PLANNING
} from '../subworkflows/local/capability_planning/main'

include {
    MAG05_REQUEST
} from '../subworkflows/local/mag05_request/main'

include {
    FUNCSCAN_REQUEST
} from '../subworkflows/local/funcscan_request/main'

include {
    TAXPROFILER_REQUEST
} from '../subworkflows/local/taxprofiler_request/main'

include {
    IDENTITY_REQUEST_DIGEST
} from '../modules/local/identity_request_digest/main'

include {
    IDENTITY_FINALIZE_SUBMISSION
} from '../modules/local/identity_finalize_submission/main'

include {
    IDENTITY_PHASE3_PREFLIGHT
} from '../modules/local/identity_phase3_preflight/main'

include {
    IDENTITY_FINALIZE_PHASE3
} from '../modules/local/identity_finalize_phase3/main'

include {
    REPRODUCIBILITY_PREFLIGHT
} from '../modules/local/reproducibility_preflight/main'

include {
    IDENTITY_PUBLISH_PHASE4
} from '../modules/local/identity_publish_phase4/main'

include {
    FUNCSCAN_REQUEST as FUNCSCAN_REQUEST_MAG
} from '../subworkflows/local/funcscan_request/main'

include {
    MAG_ASSEMBLY_FEEDBACK
} from '../subworkflows/local/mag_assembly_feedback/main'

include {
    MAG_FUNCSCAN_PLAN
} from '../subworkflows/local/mag_funcscan_plan/main'

include {
    ADAPTER_RESULT_CONSUMER
} from '../modules/local/adapter_result_consumer/main'

include {
    ADAPTER_INTEGRATION as ADAPTER_INTEGRATION_MAG
} from '../subworkflows/local/adapter_integration/main'

include {
    ADAPTER_RESULT_CONSUMER as ADAPTER_RESULT_CONSUMER_MAG
} from '../modules/local/adapter_result_consumer/main'

include {
    REPORTING
} from '../subworkflows/local/reporting/main'


// ============================================================================
// MASTER WORKFLOW
// ============================================================================

workflow ARCHEAFLOW {

    take:

    /*
     * The validated samplesheet channel is supplied by main.nf.
     */
    ch_samplesheet

    /*
     * provenance.yml from PROVENANCE, which runs in main.nf before this
     * workflow. Consumed by CAZYME_REPORT so the report states which run and
     * which databases produced the tables it displays.
     */
    ch_provenance




    main:

    /*
     * ch_provenance is consumed by CANONICAL_DATA (which hands it to
     * CANONICAL_TABLES' contract gate), CAZYME_REPORT and REPORTING.
     *
     * It arrives as a queue channel carrying one file, and a queue channel is
     * not safely readable by a later consumer declared in the workflow body:
     * once the channel has emitted and completed, an operator built after that
     * point sees an empty channel. `CAZYME_REPORT`'s
     * `ch_provenance.ifEmpty([])` then fires immediately with an empty list,
     * and because its five table inputs are also still empty, every one of
     * their `ifEmpty([])` calls fires too. The process is submitted with no
     * inputs at all, `build_cazyme_report.py` aborts on a missing
     * cgc_gene_table, and the whole run is cancelled before the annotation
     * stages it was waiting for ever get to run.
     *
     * Resolving it once to a value channel makes it broadcastable: every
     * consumer receives the same file regardless of declaration order.
     */
    ch_provenance_value = ch_provenance.first()

    // The original samplesheet is needed twice: by the legacy validation
    // subworkflow and by the additive identity boundary. Fan it out here so
    // neither consumer can drain the other's queue channel.
    // Nextflow 26.x replaced queue-channel `into`/`Channel.create()` fan-out
    // with `multiMap`. Both consumers must see the same samplesheet file.
    ch_samplesheet.multiMap { sheet ->
        validation: sheet
        identity:   sheet
    }.set { ch_samplesheet_fanout }
    ch_samplesheet_validation     = ch_samplesheet_fanout.validation
    // IDENTITY_REQUEST_DIGEST runs once per adapter request; the samplesheet
    // must be a value channel so every task receives the same file instead of
    // the first task consuming the only queue item.
    ch_samplesheet_identity_value = ch_samplesheet_fanout.identity.first()



    // =========================================================================
    // 0. PIPELINE PROVENANCE
    // =========================================================================

    /*
     * Every executed subworkflow contributes its versions here.
     *
     * Empty channels are intentional: a skipped stage contributes no
     * biological/tool provenance.
     */
    ch_versions = Channel.empty()


    // =========================================================================
    // 1. INPUT VALIDATION
    // =========================================================================

    /*
     * Convert the samplesheet into validated genome FASTA records.
     *
     * This is the backbone channel used by downstream stages.
     */
    INPUT_VALIDATION(
        ch_samplesheet_validation
    )

    ch_versions = ch_versions.mix(
        INPUT_VALIDATION.out.versions
    )

    ch_fasta = INPUT_VALIDATION.out.fasta

    // Raw-reads records (Stage 2E+). Empty unless the samplesheet declares
    // short-read pairs; consumed by the adapter boundary below.
    ch_raw_reads = INPUT_VALIDATION.out.reads


    // =========================================================================
    // 2. INITIALISE OPTIONAL OUTPUT CHANNELS
    // =========================================================================

    /*
     * These channels remain empty when their corresponding stage/tool
     * does not execute.
     *
     * IMPORTANT:
     *
     * Empty means:
     *     "this analysis was not executed"
     *
     * It does NOT mean:
     *     "the tool executed and found zero results".
     *
     * Canonicalisation must preserve this distinction.
     */

    // ---- QC outputs ---------------------------------------------------------

    ch_quast    = Channel.empty()
    ch_checkm2  = Channel.empty()
    ch_gtdbtk   = Channel.empty()
    ch_kraken2  = Channel.empty()
    ch_busco    = Channel.empty()
    ch_barrnap  = Channel.empty()
    ch_trnascan = Channel.empty()

    // ---- Annotation outputs -------------------------------------------------

    ch_faa      = Channel.empty()
    ch_gff      = Channel.empty()
    ch_dbcan    = Channel.empty()

    /*
     * Future canonical annotation sources can be added here:
     *
     * ch_eggnog   = Channel.empty()
     * ch_interpro = Channel.empty()
     */

    // ---- Adapter boundary (child capability seam) ---------------------------

    /*
     * Request tuples for ADAPTER_INTEGRATION. Empty by default; when the
     * adapter gate is lifted (--skip_adapters=false), CAPABILITY_PLANNING
     * (Stage 2D) plans one capability decision set per run from the validated
     * rows and the enabled parent stages, and the producers build the adapter
     * requests from those decisions: MAG05_REQUEST maps planned raw-reads
     * rows to MAG05 requests (input_mode authoritative from the plan),
     * FUNCSCAN_REQUEST maps planned assembled-FASTA rows to FUNCScan requests
     * for exactly the capabilities the plan dispatches (funcscan_screening).
     * The requests are mixed into one channel that ADAPTER_DISPATCH dispatches
     * by adapter name. ADAPTER_RESULT_CONSUMER (Stage 2G-A) then validates the
     * standardized result envelope each dispatch returns and exposes the
     * validated record plus its artifact facts, so later milestones can
     * consume child outputs without re-wiring this file. Stage 2G-C makes the
     * normalized FUNCScan handoff of a SUCCESS envelope consumable by the
     * canonical layer (out.normalized), and MAG05-C extends the same transport
     * to the normalized MAG05 v1.1 handoff so the canonical layer registers
     * binned-genome records; CAZyme/sulfatase/CGC/substrate output stays
     * unregistered until their own milestones.
     */
    ch_adapter_requests = Channel.empty()
    ch_adapter_result   = Channel.empty()
    ch_adapter_request  = Channel.empty()
    ch_adapter_versions = Channel.empty()
    ch_adapter_result_validated = Channel.empty()
    ch_adapter_artifacts        = Channel.empty()
    // 2G-C: [identity.tsv, handoff_dir] tuples transported from every validated
    // SUCCESS FUNCScan envelope, plus the MAG05-C MAG v1.1 handoffs; consumed
    // by the canonical layer. Stays empty when the adapter seam is skipped or
    // no envelope qualified.
    ch_adapter_handoffs         = Channel.empty()

    // =========================================================================
    // ADAPTER BOUNDARY (child capability seam) — gated, default off
    // =========================================================================

    /*
     * skip_adapters defaults to true, so neither the request producer nor
     * ADAPTER_INTEGRATION is instantiated in the default DAG. When
     * explicitly disabled via --skip_adapters=false the producers map raw
     * reads to MAG05 requests and assembled FASTA to FUNCScan requests
     * (none when the samplesheet has no matching rows) and the seam
     * dispatches them from the mixed channel: no adapter process launches
     * for an empty channel and no existing stage changes.
     *
     * The gate normalizes the flag because Nextflow's strict script parser
     * does not coerce CLI booleans: `--skip_adapters false` arrives as the
     * String "false" (truthy in Groovy) rather than a Boolean false, which
     * would silently keep the seam disabled. Accepting both String and
     * Boolean forms keeps the gate correct under either parser.
     */
    def skip_adapters = params.skip_adapters == null ? true : params.skip_adapters.toString().toBoolean()
    if (!skip_adapters) {

        // Fail fast on a malformed Docker DNS override before any task is
        // submitted (the ADAPTER_DISPATCH task re-validates defensively).
        validateAdapterDockerDns(params.adapter_docker_dns)

        CAPABILITY_PLANNING(
            ch_fasta,
            ch_raw_reads
        )

        MAG05_REQUEST(
            ch_raw_reads,
            CAPABILITY_PLANNING.out.mag
        )

        FUNCSCAN_REQUEST(
            ch_fasta,
            CAPABILITY_PLANNING.out.funcscan
        )

        // Stage 2I: read-level taxonomic profiling (Kraken2/Bracken via
        // nf-core/taxprofiler). Dispatched only for samples the planner
        // authorized (params.taxprofiler_profiling + raw-read pairs with an
        // explicit instrument_platform); an empty plan emits no request.
        TAXPROFILER_REQUEST(
            ch_raw_reads,
            CAPABILITY_PLANNING.out.taxprofiler
        )

        ch_adapter_requests = MAG05_REQUEST.out.requests.mix(
            FUNCSCAN_REQUEST.out.requests,
            TAXPROFILER_REQUEST.out.requests
        )

        // ---------------------------------------------------------------------
        // Additive Phase 2 sample/submission identity. The request tuples stay
        // exactly [meta, adapter, request_params, input_files] when they reach
        // ADAPTER_INTEGRATION; only request_params.identity_envelope is added.
        // The identity helper uses the installed wheel from the exact Python
        // 3.12.4 runtime named by --identity_python, never PYTHONPATH.
        // ---------------------------------------------------------------------
        def identity_python = params.identity_python?.toString() ?: ''
        if (!identity_python) {
            error "ARCHEAFLOW: --identity_python is required when adapters are enabled. " +
                  "It must name an exact Python 3.12.4 runtime with the pinned " +
                  "archeaflow_identity wheel installed."
        }
        def adapter_python = params.adapter_python?.toString() ?: ''
        if (!adapter_python) {
            error "ARCHEAFLOW: --adapter_python is required when adapters are enabled. " +
                  "It must name an exact Python 3.12.4 runtime with the same pinned " +
                  "archeaflow_identity wheel installed."
        }
        def identity_config_path = params.identity_config?.toString()
            ?: "${projectDir}/assets/identity_config.json"
        def identity_provenance = params.identity_provenance?.toString() ?: ''
        def identity_resume_envelope = params.identity_resume_envelope?.toString() ?: ''
        ch_identity_config = Channel.fromPath(identity_config_path, checkIfExists: true).first()

        // Phase 3 v1 refuses to invent a persistence location. The caller must
        // point at an existing identity root via --identity_root or
        // ARCHEAFLOW_IDENTITY_ROOT; preflight proves isolation from the actual
        // Nextflow work directory and resolved output directory, plus locking
        // support, before any identity-dependent child pipeline executes.
        def identity_root = params.identity_root?.toString()
            ?: System.getenv('ARCHEAFLOW_IDENTITY_ROOT')?.toString()
            ?: ''
        if (!identity_root) {
            error "ARCHEAFLOW: --identity_root or ARCHEAFLOW_IDENTITY_ROOT is required " +
                  "when adapters are enabled. The root must already exist, support " +
                  "exclusive file locking, and be physically separate from the " +
                  "Nextflow work directory and resolved pipeline output directory."
        }
        def runtime_base = workflow.launchDir?.toString() ?: projectDir.toString()
        def work_dir = workflow.workDir?.toString()
        def output_dir = params.outdir?.toString()
        if (!work_dir) {
            error "ARCHEAFLOW: cannot resolve the Nextflow work directory for " +
                  "Phase 3 identity-root isolation preflight."
        }
        if (!output_dir) {
            error "ARCHEAFLOW: --outdir is required for Phase 3 identity-root " +
                  "isolation preflight."
        }
        def phase3_additional_args_stages =
            params.phase3_additional_args_stages?.toString() ?: ''

        IDENTITY_PHASE3_PREFLIGHT(
            identity_python,
            identity_provenance,
            identity_root,
            runtime_base,
            work_dir,
            output_dir,
            ch_samplesheet_identity_value,
            ch_identity_config
        )
        // A real channel dependency, not call order, gates every identity
        // consumer on preflight success. If preflight fails, no digest,
        // submission finalize, adapter dispatch, or MAG child task can start.
        // first() makes the single preflight receipt reusable as a value
        // channel for both the digest gate and the Phase 4 mode gate.
        ch_phase3_preflight_value = IDENTITY_PHASE3_PREFLIGHT.out.preflight.first()

        // ---------------------------------------------------------------------
        // Reproducibility preflight (Stage 7C.2-C)
        //
        // One barrier for the whole parent run: every required directory
        // database must verify deeply against an operator-enrolled,
        // externally authenticated manifest, and the container lock must be
        // structurally valid on the platform of the engine Nextflow actually
        // uses. The receipt below is combined into BOTH child dispatch
        // channels, so a missing trust anchor, a changed database, a broken
        // lock, or an unsupported host prevents nf-core/mag,
        // nf-core/taxprofiler and nf-core/funcscan from starting.
        //
        // The requirement list mirrors the stages this run enabled. It never
        // includes a database merely because it exists on disk.
        // ---------------------------------------------------------------------
        def preflight_databases = buildReproducibilityDatabaseRequirements(params)

        def container_engine = workflow.containerEngine?.toString()?.trim()
        if (!container_engine) {
            error "ARCHEAFLOW: the reproducibility preflight cannot determine the " +
                  "container engine Nextflow will use. Enable a docker, " +
                  "singularity or apptainer profile; an unspecified engine " +
                  "would make the host-platform gate guess and fail closed."
        }
        def database_trust_manifest = params.database_trust_manifest?.toString()
            ?: "${projectDir}/conf/database_trust.yml"

        REPRODUCIBILITY_PREFLIGHT(
            file("${projectDir}/bin/reproducibility_preflight.py", checkIfExists: true),
            file("${projectDir}/bin/database_manifest.py", checkIfExists: true),
            file("${projectDir}/bin/pin_container_images.py", checkIfExists: true),
            file("${projectDir}/conf/container_pins.yml", checkIfExists: true),
            file("${projectDir}/conf/resource_identity.yml", checkIfExists: true),
            file(database_trust_manifest, checkIfExists: true),
            container_engine,
            preflight_databases
        )
        // A value channel: every dispatch request is released only after this
        // receipt exists. It is a real channel dependency, not declaration
        // order, and it is intentionally shared by both dispatch seams.
        ch_reproducibility_preflight_value = REPRODUCIBILITY_PREFLIGHT.out.report.first()

        // multiMap emits each request to both branches without consuming a
        // second copy of the source channel; empty input stays empty.
        ch_adapter_requests.multiMap { request ->
            identity: request
            dispatch: request
        }.set { ch_request_fanout }
        // The request is itself a tuple-shaped List; wrap it so combine()
        // does not flatten it into separate process inputs.
        ch_requests_for_identity = ch_request_fanout.identity
            .map { request -> [request] }
            .combine(ch_phase3_preflight_value)
            .map { wrapped_request, preflight -> wrapped_request }
        ch_requests_for_dispatch = ch_request_fanout.dispatch

        IDENTITY_REQUEST_DIGEST(
            ch_requests_for_identity,
            ch_samplesheet_identity_value,
            ch_identity_config,
            identity_python,
            identity_provenance
        )

        IDENTITY_FINALIZE_SUBMISSION(
            IDENTITY_REQUEST_DIGEST.out.identity_digest.collect(),
            ch_samplesheet_identity_value,
            ch_identity_config,
            identity_python,
            identity_provenance,
            identity_resume_envelope
        )

        // The collected Phase 2 envelopes feed both the request injection and
        // the additive Phase 3 finalizer; multiMap avoids consuming the channel.
        IDENTITY_FINALIZE_SUBMISSION.out.envelopes.collect()
            .multiMap { collected ->
                injection: collected
                phase3: collected
                phase4: collected
            }.set { ch_identity_envelopes }

        ch_requests_with_identity = ch_requests_for_dispatch
            .combine(ch_identity_envelopes.injection)
            // combine() flattens the collected envelope list, so a row has
            // 4 request elements followed by one element per envelope file.
            .map { row ->
                def meta = row[0]
                def adapter = row[1]
                def request_params = row[2]
                // input_files is itself a List of paths (one or more). Keep it
                // as a single value: the trailing elements from index 4 on are
                // envelope files, not additional request fields.
                def input_files = row[3]
                def envelope_paths = row.drop(4)
                def slurper = new groovy.json.JsonSlurper()
                def run_id = request_params?.run_id?.toString()
                def matches = envelope_paths.collect { path ->
                    slurper.parse(new File(path.toString()))
                }.findAll { envelope ->
                    envelope.adapter == adapter && envelope.run_id == run_id
                }
                if (matches.size() != 1) {
                    error "ARCHEAFLOW: expected exactly one identity envelope for " +
                          "adapter '${adapter}' run_id '${run_id}', found ${matches.size()}"
                }
                tuple(meta, adapter, request_params + [identity_envelope: matches[0]], input_files)
            }

        // Real barrier for the first dispatch seam: each request is paired
        // with the preflight receipt, so no ADAPTER_DISPATCH task (and thus no
        // nf-core child process) can be scheduled before the receipt exists.
        ch_requests_gated = ch_requests_with_identity
            .map { request -> [request] }
            .combine(ch_reproducibility_preflight_value)
            .map { wrapped_request, preflight -> wrapped_request }

        ADAPTER_INTEGRATION(
            ch_requests_gated
        )

        ch_adapter_result   = ADAPTER_INTEGRATION.out.result
        ch_adapter_request  = ADAPTER_INTEGRATION.out.request
        ch_adapter_versions = ADAPTER_INTEGRATION.out.versions

        // Stage 2G-A: parent-side execution/result boundary. Validates the
        // envelope contract and exposes artifacts for later stages; it never
        // interprets biological contents (outputs stay opaque here).
        ADAPTER_RESULT_CONSUMER(
            ch_adapter_result
        )

        ch_adapter_result_validated = ADAPTER_RESULT_CONSUMER.out.result_validated
        ch_adapter_artifacts        = ADAPTER_RESULT_CONSUMER.out.artifacts
        ch_adapter_handoffs         = ADAPTER_RESULT_CONSUMER.out.normalized

        // Phase 3 finalization is additive and runs once for the whole batch.
        // The module selects only MAG results carrying namespaced evidence and
        // matches them to their Phase 2 envelope by adapter and run_id.
        ch_phase3_handoffs = ch_adapter_handoffs
            .map { identity_tsv, handoff_paths -> handoff_paths }
            .flatten()
            .collect()
            .ifEmpty { [file("${projectDir}/assets/identity_config.json")] }
            .map { handoff_paths -> handoff_paths.collect { it.toString() } }
        // Phase 3 finalization and Phase 4 publication must see the same
        // handoff set without either consumer draining the other.
        ch_phase3_handoffs.multiMap { paths ->
            phase3: paths
            phase4: paths
        }.set { ch_phase3_handoffs_fanout }

        ch_envelope_paths = ch_identity_envelopes.phase3.flatten().collect { it.toString() }
        ch_envelope_paths.multiMap { paths ->
            phase3: paths
            phase4: paths
        }.set { ch_envelope_paths_fanout }

        // Phase 4 eligibility is the explicit submission mode established by
        // preflight, not a proxy over envelope sample_id values. Legacy-only
        // submissions bypass Phase 4; mixed submissions already failed in
        // preflight before any digest, envelope, child task, or Phase 3 write.
        ch_phase4_enabled = ch_phase3_preflight_value
            .map { preflight ->
                def payload = new groovy.json.JsonSlurper().parse(new File(preflight.toString()))
                payload.submission_mode == 'canonical'
            }

        IDENTITY_FINALIZE_PHASE3(
            ch_adapter_result_validated.collect { it.toString() },
            ch_envelope_paths_fanout.phase3,
            IDENTITY_FINALIZE_SUBMISSION.out.summary,
            ch_phase3_handoffs_fanout.phase3,
            identity_python,
            identity_provenance,
            identity_root,
            phase3_additional_args_stages
        )

        ch_phase3_artifacts        = IDENTITY_FINALIZE_PHASE3.out.artifacts
        ch_phase3_summaries        = IDENTITY_FINALIZE_PHASE3.out.summaries
        ch_phase3_identity_metadata = IDENTITY_FINALIZE_PHASE3.out.metadata

        // Stage 5: one submission-level publication after Phase 2 and Phase 3
        // evidence is complete. Consuming the collected channels here makes
        // the ordering a real dependency rather than a declaration-order
        // accident; the publisher's lock and idempotency remain authoritative.
        IDENTITY_PUBLISH_PHASE4(
            IDENTITY_FINALIZE_SUBMISSION.out.artifacts.collect(),
            IDENTITY_FINALIZE_PHASE3.out.artifacts.collect(),
            ch_adapter_request.collect { it.toString() },
            ch_envelope_paths_fanout.phase4,
            ch_adapter_artifacts.collect { it.toString() },
            IDENTITY_FINALIZE_PHASE3.out.summaries,
            IDENTITY_FINALIZE_PHASE3.out.metadata,
            ch_phase3_handoffs_fanout.phase4,
            identity_python,
            identity_provenance,
            identity_root,
            runtime_base,
            work_dir,
            output_dir,
            ch_phase4_enabled
        )

        ch_versions = ch_versions.mix(
            ch_adapter_versions,
            IDENTITY_PHASE3_PREFLIGHT.out.versions,
            REPRODUCIBILITY_PREFLIGHT.out.versions,
            IDENTITY_FINALIZE_PHASE3.out.versions,
            IDENTITY_PUBLISH_PHASE4.out.versions
        )
    }


    // =========================================================================
    // MAG ASSEMBLY FEEDBACK (Stage 2H) — MAG-derived functional inputs
    // =========================================================================

    /*
     * A MAG dispatch that succeeds recovers bins whose contigs no launch-time
     * input row provides. This section feeds EACH RECOVERED BIN back into
     * functional analysis as its own genome-resolved unit:
     *
     *   MAG handoff -> MAG_ASSEMBLY_FEEDBACK -> one [meta, contigs] row per bin
     *     -> FUNCSCAN_REQUEST_MAG (second, run-scoped FUNCScan dispatch)
     *          -> ADAPTER_INTEGRATION_MAG -> ADAPTER_RESULT_CONSUMER_MAG
     *     -> ch_fasta_plus_mag (dbCAN/Prodigal via the annotation barrier)
     *
     * meta for a bin is [ id/sample_id/genome_id = mag_id,
     * source_sample_id = assembly sample ]; the planner's sample-scoped
     * funcscan_from_mag decisions are re-keyed onto the bin identity below so
     * every MAG is screened independently.
     *
     * The initial FUNCScan dispatch (above) is untouched: it screens only
     * original FASTAs. The planner authorizes MAG-derived screening per
     * sample in `funcscan_from_mag`, and it is empty whenever the sample
     * already has an original FASTA — so the two dispatches are disjoint by
     * construction, and the feedback gate below additionally refuses any
     * overlap with a loud error instead of a silent duplicate.
     *
     * QC-gate note: MAG-derived assemblies arrive after QC with MAG05's own
     * CheckM2 evidence (canonical binqc). They bypass the input-FASTA MIMAG
     * gate by design (hard_gate unions their ids below) and no QC rows are
     * fabricated for them — absent QC stays absent per AF-6.
     */
    ch_mag_feedback = Channel.empty()
    if (!skip_adapters) {
        MAG_ASSEMBLY_FEEDBACK(
            ADAPTER_RESULT_CONSUMER.out.normalized,
            CAPABILITY_PLANNING.out.funcscan_from_mag,
            ch_fasta.map { meta, fasta -> meta.sample_id }.collect()
        )

        // ch_mag_feedback carries ONE row per recovered bin, with
        // meta.sample_id = meta.genome_id = mag_id and meta.source_sample_id =
        // the assembly sample. The planner's funcscan_from_mag decisions are
        // sample-scoped, so re-key them onto each bin's identity before the
        // (identity-by-sample_id, join-by-sample_id) FUNCSCAN_REQUEST_MAG
        // seam: every MAG is screened as its own input.
        //
        // Re-keying MUST group the per-bin rows by source_sample_id first. A
        // plain join(by: source_sample_id) keeps only the first bin per sample
        // (Nextflow join emits one row per left key), which silently screened
        // 1 of 3 bins on the v17 run. MAG_FUNCSCAN_PLAN owns that grouping and
        // the flatMap back to one plan row per bin (regression-tested).
        ch_mag_feedback = MAG_ASSEMBLY_FEEDBACK.out.feedback

        MAG_FUNCSCAN_PLAN(
            ch_mag_feedback,
            CAPABILITY_PLANNING.out.funcscan_from_mag
        )

        FUNCSCAN_REQUEST_MAG(
            ch_mag_feedback,
            MAG_FUNCSCAN_PLAN.out.plan
        )

        ch_mag_funcscan_requests = FUNCSCAN_REQUEST_MAG.out.requests

        // The second seam (MAG-derived FUNCScan) is already downstream of
        // the first, but gate it on the same receipt explicitly so neither
        // dispatch path depends on declaration order.
        ch_mag_funcscan_requests_gated = ch_mag_funcscan_requests
            .map { request -> [request] }
            .combine(ch_reproducibility_preflight_value)
            .map { wrapped_request, preflight -> wrapped_request }

        ADAPTER_INTEGRATION_MAG(
            ch_mag_funcscan_requests_gated
        )

        ADAPTER_RESULT_CONSUMER_MAG(
            ADAPTER_INTEGRATION_MAG.out.result
        )

        // Second-dispatch handoffs join the canonical transport; validated
        // records/artifacts are terminal (nothing downstream reads them —
        // see the initial seam above), so only handoffs and versions mix.
        ch_adapter_handoffs = ch_adapter_handoffs.mix(
            ADAPTER_RESULT_CONSUMER_MAG.out.normalized
        )

        ch_versions = ch_versions.mix(
            ADAPTER_INTEGRATION_MAG.out.versions
        )

        // Annotation (Prodigal/dbCAN) sees original FASTAs plus validated
        // MAG-derived assemblies; dispatch-time channels above are unchanged.
        // (The merge itself happens at the QC barrier below so hard_gate
        // filtering of the original FASTAs still applies first.)
    }


    // =========================================================================
    // 3. QUALITY CONTROL
    // =========================================================================

    /*
     * QC is an optional stage.
     *
     * If QC is disabled:
     *
     *     --skip_qc
     *
     * none of the QC databases are required.
     */

    // 16S SSU marker sequences. Empty unless QC ran and produced them,
    // so downstream blocks never reach into QC.out across a guard.
    ch_16s_rrna = Channel.empty()
    ch_16s_selection = Channel.empty()

    if (!params.skip_qc) {

        // ---------------------------------------------------------------------
        // Required QC databases
        // ---------------------------------------------------------------------

        // GTDB-Tk is independently optional.
        // Its database is required only when GTDB-Tk is enabled.
        def required_qc_dbs = [
            'checkm2_db',
            'kraken2_db',
            'busco_lineage'
        ]

        if (!params.skip_gtdbtk) {
            required_qc_dbs << 'gtdbtk_db'
        }

        requireParams(
            required_qc_dbs,
            'skip_qc is false'
        )


        // ---------------------------------------------------------------------
        // Resolve database paths
        // ---------------------------------------------------------------------

        def checkm2_db = file(
            params.checkm2_db,
            checkIfExists: true
        )

        def gtdbtk_db = Channel.empty()

        if (!params.skip_gtdbtk) {
            gtdbtk_db = file(
                params.gtdbtk_db,
                checkIfExists: true
            )
        }

        def kraken2_db = file(
            params.kraken2_db,
            checkIfExists: true
        )

        def busco_lineage = file(
            params.busco_lineage,
            checkIfExists: true
        )


        // ---------------------------------------------------------------------
        // Database preflight validation
        // ---------------------------------------------------------------------

        /*
         * These checks are advisory for most databases because database
         * layouts can differ between releases.
         *
         * The individual modules remain responsible for tool-specific
         * hard validation when execution actually begins.
         */

        validateDatabase(
            'checkm2_db',
            checkm2_db,
            [
                'uniref100.KO.1.dmnd',
                'CheckM2_database'
            ],
            'CheckM2',
            false
        )

        if (!params.skip_gtdbtk) {
            validateDatabase(
                'gtdbtk_db',
                gtdbtk_db,
                [
                    'taxonomy',
                    'markers',
                    'metadata',
                    'msa'
                ],
                'GTDB-Tk',
                false
            )
        }

        validateDatabase(
            'kraken2_db',
            kraken2_db,
            [
                'hash.k2d',
                'opts.k2d',
                'taxo.k2d'
            ],
            'Kraken2',
            true
        )

        validateDatabase(
            'busco_lineage',
            busco_lineage,
            [
                'dataset.cfg',
                'hmms'
            ],
            'BUSCO lineage',
            false
        )


        // ---------------------------------------------------------------------
        // QC thresholds
        // ---------------------------------------------------------------------

        def qc_thresholds = file(
            params.qc_thresholds,
            checkIfExists: true
        )

        def multiqc_config = params.multiqc_config
            ? file(params.multiqc_config, checkIfExists: true)
            : file("${projectDir}/assets/multiqc_config.yml")


        // ---------------------------------------------------------------------
        // Execute QC
        // ---------------------------------------------------------------------

        QC(
            ch_fasta,
            checkm2_db,
            gtdbtk_db,
            kraken2_db,
            busco_lineage,
            qc_thresholds,
            multiqc_config
        )

        ch_versions = ch_versions.mix(
            QC.out.versions
        )


        // ---------------------------------------------------------------------
        // Preserve QC outputs
        // ---------------------------------------------------------------------

        ch_quast    = QC.out.quast_results
        ch_checkm2  = QC.out.checkm2_results
        ch_gtdbtk   = QC.out.gtdbtk_results
        ch_kraken2  = QC.out.kraken2_report
        ch_busco    = QC.out.busco_results
        ch_barrnap  = QC.out.barrnap_gff
        ch_16s_rrna = QC.out.marker_16s_rrna
        ch_trnascan = QC.out.trnascan_results


        // ---------------------------------------------------------------------
        // Optional QC gating
        // ---------------------------------------------------------------------

        /*
         * report_only:
         *
         *     QC results are reported, but every genome continues.
         *
         * hard_gate:
         *
         *     only genomes passing the QC/MIMAG gate continue.
         */

        if (params.qc_gate_mode == 'hard_gate') {

            ch_passed_ids = QC.out.passed_genomes
                .flatMap { passed_file ->

                    def lines = passed_file
                        .readLines()
                        .findAll { it.trim() }

                    /*
                     * Empty/header-only file means that no genome passed.
                     */
                    if (lines.size() <= 1) {
                        return []
                    }

                    def header = lines[0]
                        .split('\t')
                        .collect { it.trim() }

                    def id_index = header.findIndexOf {
                        it == 'sample_id'
                    }

                    if (id_index < 0) {

                        error(
                            "ARCHEAFLOW: hard_gate requested, but " +
                            "passed_genomes.tsv has no 'sample_id' column. " +
                            "Header: ${header}"
                        )
                    }

                    lines[1..-1].collect { line ->
                        line.split('\t')[id_index].trim()
                    }
                }


            /*
             * Join the original FASTA channel against the passed IDs.
             *
             * The FASTA itself is preserved; only genomes that passed QC
             * remain downstream.
             *
             * MAG-derived assemblies bypass this gate by design: they arrive
             * after QC with MAG05's own CheckM2 evidence (canonical binqc),
             * so the input-FASTA MIMAG verdict cannot apply to them. Their
             * ids are unioned into the pass set below — never filtered, and
             * no QC row is fabricated for them.
             */

            ch_passed_ids = ch_passed_ids.mix(
                ch_mag_feedback.map { meta, fasta -> meta.source_sample_id }
            )

            ch_fasta = ch_fasta
                .map { meta, fasta ->
                    [meta.sample_id, meta, fasta]
                }
                .join(
                    ch_passed_ids.map { id -> [id] },
                    by: 0
                )
                .map { sample_id, meta, fasta ->
                    [meta, fasta]
                }

            /*
             * Apply the same hard gate to the QC-derived 16S marker channel.
             * Otherwise a zero-genome QC result can still launch the
             * MAFFT -> TrimAl -> IQ-TREE branch.
             */
            ch_16s_rrna = ch_16s_rrna
                .map { meta, fasta ->
                    [meta.sample_id, meta, fasta]
                }
                .join(
                    ch_passed_ids.map { id -> [id] },
                    by: 0
                )
                .map { sample_id, meta, fasta ->
                    [meta, fasta]
                }
        }
    }


    // =========================================================================
    // =========================================================================
    // QC COMPLETION BARRIER
    // =========================================================================
    //
    // All QC processes remain parallel.
    // QC.out.done is emitted only after the complete QC stage finishes.
    // The channel below gates functional annotation.
    //

    if (!params.skip_qc) {

        // ch_mag_feedback is Channel.empty() when the seam is skipped, so
        // the merge is a no-op there; when MAG-derived assemblies arrived
        // they join annotation here, after the gate above filtered only the
        // original FASTAs.
        ch_fasta_after_qc = ch_fasta.mix(ch_mag_feedback)
            .combine(QC.out.done)
            .map { combined ->
                tuple(combined[0], combined[1])
            }

    } else {

        ch_fasta_after_qc = ch_fasta.mix(ch_mag_feedback)
    }


    // 4. FUNCTIONAL ANNOTATION
    // =========================================================================

    /*
     * Functional annotation has two levels of control:
     *
     *     --skip_annotation
     *
     * disables the entire annotation stage.
     *
     * Individual switches:
     *
     *     --skip_dbcan
     *     --skip_eggnog
     *     --skip_interproscan
     *
     * disable individual annotation tools.
     *
     * DATABASE RULE:
     *
     * A database is required ONLY if its corresponding tool is enabled.
     */

    if (!params.skip_annotation) {

        // ---------------------------------------------------------------------
        // Determine enabled annotation branches
        // ---------------------------------------------------------------------

        def run_dbcan    = !params.skip_dbcan
        def run_eggnog   = !params.skip_eggnog
        def run_interpro = !params.skip_interproscan


        // ---------------------------------------------------------------------
        // Determine which databases are actually required
        // ---------------------------------------------------------------------

        def required_annotation_dbs = []

        if (run_dbcan) {
            required_annotation_dbs << 'dbcan_db'
        }

        if (run_eggnog) {
            required_annotation_dbs << 'eggnog_db'
        }

        if (run_interpro) {
            required_annotation_dbs << 'interproscan_db'
        }


        if (!required_annotation_dbs.isEmpty()) {

            requireParams(
                required_annotation_dbs,
                'enabled annotation tools'
            )
        }


        // ---------------------------------------------------------------------
        // Initialise annotation database values
        // ---------------------------------------------------------------------

        /*
         * A disabled branch receives Channel.empty().
         *
         * FUNCTIONAL_ANNOTATION is responsible for not invoking that branch.
         */

        def ch_dbcan_db        = Channel.empty()
        def ch_eggnog_db       = Channel.empty()
        def ch_interproscan_db = Channel.empty()


        // ---------------------------------------------------------------------
        // dbCAN
        // ---------------------------------------------------------------------

        if (run_dbcan) {

            def dbcan_db = file(
                params.dbcan_db,
                checkIfExists: true
            )

            /*
             * dbCAN 5.x marker set.
             *
             * Advisory at orchestration level because the exact database
             * layout can vary. The dbCAN module should perform the hard
             * execution-time check.
             */

            validateDatabase(
                'dbcan_db',
                dbcan_db,
                [
                    'dbCAN.hmm',
                    'dbCAN-sub.hmm',
                    'CAZy.dmnd'
                ],
                'dbCAN',
                false
            )

            ch_dbcan_db = dbcan_db
        }


        // ---------------------------------------------------------------------
        // eggNOG-mapper
        // ---------------------------------------------------------------------

        if (run_eggnog) {

            def eggnog_db = file(
                params.eggnog_db,
                checkIfExists: true
            )

            validateDatabase(
                'eggnog_db',
                eggnog_db,
                [
                    'eggnog.db',
                    'eggnog_proteins.dmnd'
                ],
                'eggNOG-mapper',
                false
            )

            ch_eggnog_db = eggnog_db
        }


        // ---------------------------------------------------------------------
        // InterProScan
        // ---------------------------------------------------------------------

        if (run_interpro) {

            def interproscan_db = file(
                params.interproscan_db,
                checkIfExists: true
            )

            /*
             * InterProScan database layouts vary considerably between
             * releases, therefore this is intentionally advisory.
             */

            validateDatabase(
                'interproscan_db',
                interproscan_db,
                [
                    'antihunter',
                    'pfam',
                    'panther',
                    'interpro.xml'
                ],
                'InterProScan',
                false
            )

            ch_interproscan_db = interproscan_db
        }


        // ---------------------------------------------------------------------
        // ---------------------------------------------------------------------
        // Execute functional annotation
        // ---------------------------------------------------------------------
        //
        // FUNCTIONAL_ANNOTATION declares exactly four inputs:
        //
        //   1. ch_fasta
        //   2. ch_dbcan_db
        //   3. ch_eggnog_db
        //   4. ch_interproscan_db
        //
        // The individual annotation switches are handled INSIDE
        // FUNCTIONAL_ANNOTATION:
        //
        //   --skip_dbcan
        //   --skip_eggnog
        //   --skip_interproscan
        //
        // Therefore the master workflow must NOT pass run_dbcan,
        // run_eggnog, or run_interpro as arguments.
        //

        FUNCTIONAL_ANNOTATION(
            ch_fasta_after_qc,
            ch_dbcan_db,
            ch_eggnog_db,
            ch_interproscan_db
        )

        // Collect software provenance from the annotation subworkflow.
        ch_versions = ch_versions.mix(
            FUNCTIONAL_ANNOTATION.out.versions
        )

        // ---------------------------------------------------------------------
        // Preserve functional-annotation outputs
        // ---------------------------------------------------------------------

        ch_faa = FUNCTIONAL_ANNOTATION.out.faa
        ch_gff = FUNCTIONAL_ANNOTATION.out.gff

        // dbCAN output is only populated when --skip_dbcan is NOT used.
        if (!params.skip_dbcan) {
            ch_dbcan = FUNCTIONAL_ANNOTATION.out.dbcan_results
        }

    } // end: if (!params.skip_annotation)

    // =========================================================================
    // ANNOTATION COMPLETION BARRIER
    // =========================================================================
    //
    // The annotation stage emits a single completion token only after all
    // enabled annotation branches have completed.
    //
    // This token is used both:
    //
    //   1. to gate Comparative Genomics, and
    //   2. to gate Canonical Data directly when Comparative is skipped.
    //

    ch_annotation_stage_done = Channel.empty()

    if (!params.skip_annotation) {

        ch_annotation_stage_done = FUNCTIONAL_ANNOTATION.out.done
            .map { _done -> true }

        ch_fasta_after_annotation = ch_fasta_after_qc
            .combine(FUNCTIONAL_ANNOTATION.out.done)
            .map { combined ->
                tuple(combined[0], combined[1])
            }

    } else {

        ch_annotation_stage_done = Channel.of(true)

        ch_fasta_after_annotation = ch_fasta_after_qc
    }



    // =========================================================================
    // 5. COMPARATIVE GENOMICS
    // =========================================================================

    /*
     * Comparative genomics is independently skippable:
     *
     *     --skip_comparative
     *
     * Current implemented track:
     *
     *     Mash
     *     FastANI
     *
     * Marker-gene phylogenomics is NOT fabricated here.
     *
     * The marker channel carries the real 16S rRNA sequences extracted by
     * EXTRACT_16S from the BARRNAP annotation (QC subworkflow): one locus,
     * all genomes, concatenated deterministically for MAFFT.
     *
     * Paralogous 16S copies within a genome are retained. Per-genome
     * dereplication is an open builder-layer decision, not plumbing.
     */

    // Explicit Comparative -> Canonical stage barrier.
    //
    // When Comparative Genomics runs, its `done` channel is the
    // completion signal for the complete comparative stage.
    //
    // When Comparative Genomics is skipped, emit an immediate
    // sentinel so Canonical Data can still consume QC/annotation
    // outputs without fabricating comparative results.
    ch_comparative_stage_done = Channel.empty()

    if (!params.skip_comparative) {

        // Reduce each genome to one deterministic representative 16S.
        //
        // Raw EXTRACT_16S outputs remain unchanged.
        //
        // Representative rule:
        //   1. longest sequence
        //   2. tied length -> lexicographically smallest sequence
        //   3. identical sequence -> lexicographically smallest header

        SELECT_REPRESENTATIVE_16S(
            ch_16s_rrna
        )

        ch_versions = ch_versions.mix(
            SELECT_REPRESENTATIVE_16S.out.versions
        )

        // Which copy represented each genome, recorded by the module that
        // decided it rather than re-derived downstream.
        ch_16s_selection = SELECT_REPRESENTATIVE_16S.out.selection

        ch_marker_fastas = SELECT_REPRESENTATIVE_16S.out.representative
            .map { meta, fasta -> fasta }
            .collectFile(name: '16S_rRNA_marker.fasta', sort: true)
            .map { fasta -> [ [ id: '16S_rRNA', locus: '16S_rRNA' ], fasta ] }

        COMPARATIVE_GENOMICS(
            ch_fasta_after_annotation,
            ch_marker_fastas
        )

        ch_versions = ch_versions.mix(
            COMPARATIVE_GENOMICS.out.versions
        )

        // Raw comparative outputs for canonicalisation.
        // The canonical comparative builder consumes these native files
        // together with the shared genome identity manifest.
        ch_mash_distances = COMPARATIVE_GENOMICS.out.mash_distances
        ch_fastani_results = COMPARATIVE_GENOMICS.out.fastani_results

        // Comparative completion barrier.
        ch_comparative_stage_done = COMPARATIVE_GENOMICS.out.done
            .map { _done -> true }
    }
    else {
        // Comparative skipped: keep canonical comparative inputs empty.
        ch_mash_distances = Channel.empty()
        ch_fastani_results = Channel.empty()

        // Comparative skipped: open only the comparative gate.
        ch_comparative_stage_done = Channel.of(true)
    }

    // =========================================================================
    // ANNOTATION + COMPARATIVE -> CANONICAL BARRIER
    // =========================================================================
    //
    // Canonical Data must never begin before Functional Annotation has
    // completed. If Comparative runs, it must also be complete.
    //
    // If Comparative is skipped, the annotation completion token is still
    // required, so Canonical cannot bypass the annotation stage.
    //
    ch_canonical_stage_done = ch_annotation_stage_done
        .combine(ch_comparative_stage_done)
        .map { _combined -> true }


    // =========================================================================
    // 6. NETWORK ANALYSIS
    // =========================================================================

    /*
     * --skip_network is currently a forward-compatible parameter.
     *
     * The Core pipeline does not yet contain a network-analysis subworkflow.
     *
     * IMPORTANT:
     *
     * Do not create fake outputs and do not claim that network analysis ran.
     *
     * When the network subworkflow is implemented, it should be connected
     * here as a real stage.
     */


    // =========================================================================
    // 7. CANONICAL DATASET
    // =========================================================================

    /*
     * Canonicalisation creates the stable ArcheaFlow output layer.
     *
     * It consumes only outputs that actually exist.
     *
     * Channels corresponding to skipped stages remain empty.
     *
     * The canonical layer must therefore distinguish:
     *
     *     "not executed"
     *
     * from:
     *
     *     "executed and no hits"
     */

    def canonical_qc_thresholds = file(
        params.qc_thresholds,
        checkIfExists: true
    )

    CANONICAL_DATA(
        ch_faa,
        ch_gff,
        ch_dbcan,
        ch_gtdbtk,
        ch_quast,
        ch_checkm2,
        ch_busco,
        ch_kraken2,
        ch_barrnap,
        ch_trnascan,
        // All 16S copies as extracted, not the phylogenetic representative:
        // heterogeneity is a property of the copy set.
        ch_16s_rrna,
        // Selection provenance, empty when the comparative stage was skipped.
        // The heterogeneity metric is a QC measure and must not depend on a
        // phylogenetic stage; absent provenance leaves those columns blank
        // rather than removing the table.
        ch_16s_selection,
        ch_fasta_after_annotation,
        ch_mash_distances,
        ch_fastani_results,
        canonical_qc_thresholds,
        ch_adapter_handoffs,
        ch_canonical_stage_done,
        // provenance.yml, so CANONICAL_TABLES' contract gate can check the
        // tables against the run that produced them. PROVENANCE runs in
        // main.nf before this workflow and already owns publishing that file
        // to results/canonical; this only makes it available for validation.
        ch_provenance_value
    )

    if (!params.skip_report) {
        /*
         * No `.ifEmpty([])` on the five gating table inputs, deliberately.
         *
         * `ifEmpty` emits one item when its source is empty, which is meant
         * for optional scalars. On these five table channels it inverts the
         * dependency the report actually has: instead of waiting for
         * CANONICAL_TABLES, the call became runnable as soon as the one
         * always-available input (provenance.yml) arrived, so the process was
         * submitted with every table missing, `build_cazyme_report.py` aborted
         * on the absent cgc_gene_table, and the run was cancelled while
         * annotation was still going to produce the very tables it wanted.
         *
         * Letting the channels speak for themselves means the report is built
         * from real tables or not built at all. A run with no dbCAN output has
         * no CGC Atlas to render, so not running is the honest outcome -- the
         * same "absent input is a skipped stage, not a failure" rule the
         * builders follow (AF-6). `versions` then simply does not include this
         * process, which is true rather than misleading.
         *
         * The remaining inputs are a different case and a different rule.
         * `all` is CANONICAL_TABLES' complete canonical table set (one list
         * value), delivered so the report maps EVERY produced table to a
         * section and fails on any it cannot map. `comparative_summary` and
         * `validation` are optional single files (a comparative stage or QC
         * gate the run can legitimately skip); a raw empty channel would make
         * the report wait forever, so the MERGE_QC idiom -- `.collect().ifEmpty([])`
         * -- is used. It is safe here precisely because the five gating inputs
         * above still gate: an empty optional simply arrives as `[]` while the
         * report still waits for cgc_gene/cazyme/matrix/sulfatase.
         */
        CAZYME_REPORT(
            CANONICAL_DATA.out.cgc_gene,
            CANONICAL_DATA.out.cazyme,
            CANONICAL_DATA.out.cazyme_matrix,
            CANONICAL_DATA.out.cazyme_matrix_resolved,
            CANONICAL_DATA.out.sulfatase,
            ch_provenance_value,
            CANONICAL_DATA.out.all,
            CANONICAL_DATA.out.comparative_summary.collect().ifEmpty([]),
            CANONICAL_DATA.out.validation.collect().ifEmpty([])
        )
        ch_versions = ch_versions.mix(CAZYME_REPORT.out.versions)
    }


    // =========================================================================
    // 7B. GENOMIC ATLAS (end-of-run report over the canonical tables)
    // =========================================================================
    //
    // The QC-stage MULTIQC ran before annotation/comparative/canonical
    // existed and cannot see canonical TSVs. This second report runs after
    // CANONICAL_DATA (adapter handoffs already registered there) and is
    // gated independently of CAZYME_REPORT: either report may be skipped
    // without affecting the other.

    if (!params.skip_atlas) {

        // The atlas stages the CAZyme report only when that report is part of
        // the run. The collect/ifEmpty below turns a skipped report into an
        // empty list, so REPORTING still resolves; when the report does run,
        // the atlas waits for it and links to its final published location.
        ch_cazyme_report_for_atlas = Channel.empty()
        if (!params.skip_report) {
            ch_cazyme_report_for_atlas = CAZYME_REPORT.out.report
        }

        REPORTING(
            CANONICAL_DATA.out.all,
            CANONICAL_DATA.out.comparative_summary,
            CANONICAL_DATA.out.validation,
            ch_provenance_value,
            ch_cazyme_report_for_atlas
        )

        ch_versions = ch_versions.mix(REPORTING.out.versions)
    }


    // =========================================================================
    // 8. MASTER WORKFLOW OUTPUTS
    // =========================================================================

    emit:

    /*
     * Software provenance is intentionally the principal output of the
     * master workflow.
     *
     * main.nf additionally consumes this channel to create the collated
     * versions.yml file.
     */

    versions = ch_versions
}


// ============================================================================
// HELPER: REPRODUCIBILITY DATABASE REQUIREMENTS
// ============================================================================

/*
 * Build the database list the Stage 7C.2-C preflight must verify.
 *
 * The list mirrors the stages this run enabled. A database is included only
 * when the stage that consumes it is enabled AND a path was supplied; it is
 * never included merely because a directory exists on disk. Child-pipeline-
 * internal databases remain owned by those children and are not added here.
 */
def buildReproducibilityDatabaseRequirements(params) {

    def requirements = []

    if (!params.skip_qc) {
        if (params.checkm2_db) {
            requirements << [
                resource_id: 'archeaflow.database.core.checkm2',
                path: params.checkm2_db.toString()
            ]
        }
        if (params.kraken2_db) {
            requirements << [
                resource_id: 'archeaflow.database.core.kraken2',
                path: params.kraken2_db.toString()
            ]
        }
        if (params.busco_lineage) {
            requirements << [
                resource_id: 'archeaflow.database.core.busco_lineage',
                path: params.busco_lineage.toString()
            ]
        }
        if (!params.skip_gtdbtk && params.gtdbtk_db) {
            requirements << [
                resource_id: 'archeaflow.database.core.gtdbtk',
                path: params.gtdbtk_db.toString()
            ]
        }
    }

    if (!params.skip_annotation) {
        if (!params.skip_dbcan && params.dbcan_db) {
            requirements << [
                resource_id: 'archeaflow.database.core.dbcan',
                path: params.dbcan_db.toString()
            ]
        }
        if (!params.skip_eggnog && params.eggnog_db) {
            requirements << [
                resource_id: 'archeaflow.database.core.eggnog',
                path: params.eggnog_db.toString()
            ]
        }
        if (!params.skip_interproscan && params.interproscan_db) {
            requirements << [
                resource_id: 'archeaflow.database.core.interproscan',
                path: params.interproscan_db.toString()
            ]
        }
    }

    return requirements
}


// ============================================================================
// HELPER: REQUIRE PARAMETERS
// ============================================================================

/*
 * Fail fast when a stage requires parameters that were not supplied.
 *
 * Example:
 *
 *     requireParams(
 *         ['eggnog_db'],
 *         'eggNOG-mapper is enabled'
 *     )
 *
 * produces:
 *
 *     ARCHEAFLOW: missing required --eggnog_db
 *     (required because eggNOG-mapper is enabled).
 */

def requireParams(
    List<String> names,
    String because
) {

    def missing = names.findAll { name ->
        !params[name]
    }

    if (!missing.isEmpty()) {

        error(
            "ARCHEAFLOW: missing required " +
            "--${missing.join(', --')} " +
            "(required because ${because})."
        )
    }
}


// ============================================================================
// HELPER: ADAPTER DOCKER DNS VALIDATION
// ============================================================================

/*
 * Validate params.adapter_docker_dns before any task runs.
 *
 * Accepted: null/blank (no override), a comma/space-separated string, or a
 * List of IPv4 addresses. Returns the normalized comma-joined string the
 * ADAPTER_DISPATCH task re-validates and applies as
 * docker.runOptions --dns <server> in the generated child_cap.config.
 *
 * Any malformed entry (empty token, non-IPv4 token, octet > 255) fails the
 * run here — at orchestration time, before a single task is submitted —
 * with a message naming the offending value. The dispatch task re-checks
 * with Python's ipaddress as the authoritative gate immediately before the
 * child pipeline would launch.
 *
 * Example:
 *
 *     validateAdapterDockerDns(params.adapter_docker_dns)
 *
 * with --adapter_docker_dns '1.1.1.1,1.0.0.1' returns '1.1.1.1,1.0.0.1'.
 */

def validateAdapterDockerDns(value) {

    if (value == null) {
        return ''
    }

    def raw = (value instanceof List)
        ? value.collect { it?.toString() }.findAll { it }.join(',')
        : value.toString()

    raw = raw.trim()
    if (!raw) {
        return ''
    }

    def tokens = raw.split('[,\\s]+').findAll { it }
    if (!tokens) {
        error(
            "ARCHEAFLOW: --adapter_docker_dns '${raw}' is empty after " +
            "splitting on commas/whitespace. Expected IPv4 addresses, " +
            "e.g. '1.1.1.1,1.0.0.1'."
        )
    }

    def ipv4Pattern = ~/^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/
    def seen = [] as LinkedHashSet

    tokens.each { token ->
        def matcher = ipv4Pattern.matcher(token)
        if (!matcher.matches()) {
            error(
                "ARCHEAFLOW: --adapter_docker_dns entry '${token}' is not " +
                "a valid IPv4 address. Expected comma-separated IPv4 " +
                "addresses, e.g. '1.1.1.1,1.0.0.1'."
            )
        }
        def octets = (1..4).collect { matcher.group(it) as int }
        if (octets.any { it > 255 }) {
            error(
                "ARCHEAFLOW: --adapter_docker_dns entry '${token}' has an " +
                "octet greater than 255. Expected IPv4 addresses, e.g. " +
                "'1.1.1.1,1.0.0.1'."
            )
        }
        seen << token
    }

    return seen.join(',')
}


// ============================================================================
// HELPER: DATABASE PREFLIGHT VALIDATION
// ============================================================================

/*
 * Validate a database directory before passing it to a subworkflow.
 *
 * This function deliberately performs only generic filesystem checks.
 * Tool-specific validation remains inside the relevant module.
 *
 * hardFail = true:
 *
 *     missing expected marker -> stop pipeline
 *
 * hardFail = false:
 *
 *     missing marker -> warning only
 *
 * Empty directories always fail because they cannot represent a usable
 * database.
 */

def validateDatabase(
    String paramName,
    def dbPath,
    List<String> markers,
    String toolName,
    boolean hardFail
) {

    // -------------------------------------------------------------------------
    // 1. The supplied path must be a directory
    // -------------------------------------------------------------------------

    if (!dbPath.isDirectory()) {

        error(
            "ARCHEAFLOW: --${paramName} (${dbPath}) is not a directory. " +
            "${toolName} expects a database directory, not a single file."
        )
    }


    // -------------------------------------------------------------------------
    // 2. Empty directories are always invalid
    // -------------------------------------------------------------------------

    if (!dbPath.list()) {

        error(
            "ARCHEAFLOW: --${paramName} (${dbPath}) is an empty directory. " +
            "${toolName}'s database is not present there. " +
            "Check whether the database was fully extracted or whether " +
            "the parameter points to the wrong directory."
        )
    }


    // -------------------------------------------------------------------------
    // 3. Look for expected database markers
    // -------------------------------------------------------------------------

    if (
        markers &&
        !markers.any { marker ->
            dbPath.resolve(marker).exists()
        }
    ) {

        def message =
            "--${paramName} (${dbPath}) doesn't look like a " +
            "${toolName} database — none of the expected files/directories " +
            "(${markers.join(', ')}) were found inside it. " +
            "Confirm that this is the correct prepared database path."


        if (hardFail) {

            error(
                "ARCHEAFLOW: ${message}"
            )

        } else {

            log.warn(
                "ARCHEAFLOW: ${message} " +
                "(continuing because this preflight check is advisory " +
                "for ${toolName})."
            )
        }
    }
}
