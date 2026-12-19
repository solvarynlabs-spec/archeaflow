//
// ArcheaFlow — FUNCScan request producer (planner-driven, Stage 2D; Phase 2
// cohort-aware dispatch)
//
// Turns INPUT_VALIDATION assembled-FASTA records into the adapter request
// tuples ADAPTER_INTEGRATION already dispatches, for exactly the capabilities
// the capability planner (CAPABILITY_PLANNING) decided to dispatch:
//
//     [ val(meta), val('funcscan'), val(request_params), path(input_files) ]
//
// CAPABILITY SELECTION IS THE PLANNER'S, NOT THIS PRODUCER'S
//
// The old capability skeleton lived here (FUNCScan-owned amp/arg/bgc
// requestable, CAZyme fails loud) and in MAG05_REQUEST's own input_mode. The
// capability planner centralizes that policy in one tested catalog
// (bin/capability_planner.py): it decides per sample which
// capabilities dispatch to FUNCScan and plans parent production with
// REUSE_PARENT. This producer consumes `ch_plan` — [ sample_id, capabilities ]
// — from CAPABILITY_PLANNING and turns the accumulating set of plans into
// run-scoped requests grouped into EXECUTION-COMPATIBLE COHORTS.
//
// PHASE 2 — COHORT-AWARE DISPATCH
//
// A nf-core/funcscan invocation is cross-sample: the AMP gate
// (AMPCOMBI2_COMPLETE, nf-core/funcscan 4.0.0,
// subworkflows/local/amp.nf:131-139) runs only when at least two per-sample
// summary TSVs reach it, counted per samplesheet row. A singleton run does
// NOT error — it logs a warning, skips AMPCOMBI2_COMPLETE and produces no
// Ampcombi_summary.tsv.
//
// ArcheaFlow policy is stricter than the pipeline's row-count gate: AMP
// eligibility requires >= 2 DISTINCT source_sample_id values in a cohort. A
// single biological sample with several MAG bins would satisfy the row-based
// gate but must NOT enable AMP. Bins whose requests are not
// execution-compatible are NEVER merged to reach that minimum.
//
// COHORTS (execution compatibility)
//
// Each dispatched row carries a cohort key derived from everything that can
// differ between child runs:
//
//   scope            'funcscan' vs 'funcscan-mag' (disjoint run_id
//                    namespaces must never share a child run),
//   pipeline         'nf-core/funcscan',
//   pipeline_version '4.0.0',
//   input_mode       'genome' (parent-decided),
//   parameters       the resolved request parameters: the capability
//                    selection flags, annotation_tool and every execution
//                    knob (including the additional_args passthrough).
//
// Within one parent invocation params.* are constant, so in practice the
// capability set and scope are the dimensions that vary; the key still
// covers every knob so any future per-row variation splits cohorts
// correctly. Rows with different keys land in SEPARATE child runs; the old
// behavior of OR-ing mixed capability plans into one run is gone by design:
// a sample planned for amp only and a sample planned for bgc only are
// different requests and are dispatched separately, each with its own
// capability-specific flags.
//
// AMP ELIGIBILITY RECORD
//
// Per cohort, run_amp_screening is set only when the cohort requested AMP
// AND it holds >= 2 distinct source_sample_id values (meta.source_sample_id,
// falling back to meta.sample_id for original-FASTA rows). Otherwise AMP
// stays disabled and the request records the truth at the top level of the
// request payload (so it lands verbatim in the dispatch bundle's
// execution_request.yml, outside `parameters` — unknown keys there are a
// hard FuncScanParameters(**parameters) error, while the registry tolerates
// unknown top-level keys):
//
//     amp_requested          whether any bin in the cohort requested AMP
//     amp_eligible           the policy verdict for this cohort
//     cohort_eligibility     the ADAPTER-CONTRACT record, present only when
//                            requested but ineligible: a mapping keyed by
//                            capability — [ amp: [ eligible: false,
//                            reason: "cohort has fewer than 2 distinct
//                            source samples (distinct source_sample_id
//                            count: N)" ] ]
//     amp_ineligible_reason  the boolean-fallback reason field, same
//                            condition and text (only an explicit false
//                            verdict triggers ineligibility downstream)
//
// Each request input entry additionally carries the bin's
// source_sample_id when its meta provides one, so the adapter's
// staging/provenance can attribute every screened bin to the assembly
// sample it was recovered from (original-FASTA rows are their own source
// and omit the field).
//
// ARG is enabled for every cohort that requested it regardless of cohort
// size, BGC likewise (neither has a cohort-size gate), and CAZyme is never
// dispatched (parent-owned; the wire guard below fails loud).
//
// Requesting a capability the planner does NOT dispatch (a parent-owned
// capability like cazyme plans REUSE_PARENT; a capability missing its
// assembled-FASTA context plans DEFER) produces no row here, so no request
// is emitted — never a duplicate execution path.
//
// BOUNDARY INVARIANTS
//
// - the producer still fails loud if the plan channel ever carries a
//   capability that FUNCScan does not own. The planner is the decision
//   source and never dispatches a non-FUNCScan-owned capability, but the
//   producer is the last hop before the registry and must not forward what
//   the adapter cannot own. This is a thin guard on the wire, not a second
//   capability catalog.
// - duplicate genome identifiers fail loud BEFORE the plan join: a duplicate
//   is always an upstream contract violation (INPUT_VALIDATION rejects
//   duplicate sample_ids; the MAG feedback gate refuses duplicate mag_ids),
//   and nextflow's join collapses fully-identical duplicate left rows, so a
//   post-join check would miss exactly the commonest duplication — and
//   duplicates planned into different cohorts would evade a per-cohort
//   check entirely. The guard groups the raw rows by sample_id first and
//   rejects any group > 1.
// - a genome with no capability plan row fails loud instead of disappearing:
//   the planner emits a row for every sample it sees (an empty capability
//   list is a row, not an omission), so an unmatched row is a planner/input
//   disagreement. The plan join uses remainder: true (an unmatched left row
//   arrives with a null capability slot) and refuses the run rather than
//   silently losing that genome to an inner join.
// - cohort members are canonicalized (sorted by genome id) before the
//   request payload is built: groupTuple emits members in arrival order,
//   which is nondeterministic across launches, and runIdFor hashes the
//   payload — an unsorted payload would break the same-request/same-run_id
//   determinism (and -resume) that runIdFor promises.
// - BIN PRESERVATION: every dispatched row lands in exactly one cohort and
//   becomes exactly one request input. The upstream MAG_FUNCSCAN_PLAN
//   groupTuple -> join -> flatMap chain guarantees one plan row per bin;
//   this producer only regroups rows, and the duplicate and remainder guards
//   above make silent loss or double-screening a hard error.
//
// The request inputs carry the File role explicitly (`fasta`) and only for
// rows that have an assembled FASTA; input_mode is parent-decided (`genome`)
// and passed verbatim. ADAPTER_DISPATCH stages each file and rewrites the
// request's basenames to the staged copies. Nothing is inferred from
// filenames. Identity travels inside the envelope; the registry's
// FuncScanAdapterInput list is built from `inputs` (whose sample_ids are
// explicit by construction).
//

def asFlag(value) {
    // Boolean-normalization helper for execution knobs. See the parameters
    // block in FUNCSCAN_REQUEST for why CLI booleans must be coerced before
    // dispatch: Nextflow does not coerce CLI booleans, and the FUNCScan
    // adapter strict-check type-checks its frozen dataclass.
    return value == null ? null : (value.toString().toBoolean() ?: null)
}

def runIdFor(prefix, detail) {
    // Deterministic run_id derived from the request content (pipeline,
    // version, inputs, parameters) rather than workflow.runName, so that two
    // launches of an identical request produce the SAME run_id. The
    // ADAPTER_DISPATCH task hash includes this value; a random runName forced
    // a cache miss (and a full child re-run) on every launch, defeating
    // -resume entirely. Content-derived ids keep the manifest identity stable
    // and make the dispatch layer resumable.
    def md = java.security.MessageDigest.getInstance('MD5')
    md.update(detail.toString().getBytes('UTF-8'))
    def hex = md.digest().collect { String.format('%02x', it) }.join('')
    return "${prefix}-${hex[0..11]}"
}

def funcscanParameters(caps) {
    // Resolved request parameters for one dispatched row: selection-driven
    // flags plus the parent execution knobs. run_cazyme_screening stays false
    // so FUNCScan never recomputes the ArcheaFlow-owned track. The returned
    // map IS the cohort's compatibility payload: two rows are
    // execution-compatible iff this map (plus scope/pipeline/version/mode,
    // see cohortKey) is identical.
    return [
        run_amp_screening:    'amp' in caps,
        run_arg_screening:    'arg' in caps,
        run_bgc_screening:    'bgc' in caps,
        run_cazyme_screening: false
    ] + [
        annotation_tool: params.funcscan_annotation_tool
    ] + [
// Execution knobs, passed only when the parent set them.
        // An unset knob is omitted rather than sent as null: the
        // adapter builds its parameter object with
        // FuncScanParameters(**parameters), so a key it does not
        // know is a hard error and a null is not the same as
        // "use the pipeline default" for every field. Omitting
        // keeps an unset parent request byte-identical to the
        // five-flag request this seam has always produced.
        //
        // Boolean knobs are normalized with asFlag. Nextflow does not
        // coerce CLI booleans (`--funcscan_amp_skip_macrel true`
        // arrives as the String "true", truthy in Groovy), and the
        // FUNCScan adapter type-checks its frozen dataclass strictly
        // (TypeError: amp_run_hmmsearch must be bool) — unlike the
        // MAG adapter, which happens to tolerate strings. Sending the
        // bare param for a Boolean field is therefore a run-time
        // adapter error under CLI invocation, so each Boolean knob is
        // coerced to a real Bool here and a coerced `false` (equally
        // the pipeline default, which is also false) is omitted.
        amp_skip_macrel:      asFlag(params.funcscan_amp_skip_macrel),
        amp_run_hmmsearch:    asFlag(params.funcscan_amp_run_hmmsearch),
        amp_hmmsearch_models: params.funcscan_amp_hmmsearch_models ?: null,
        amp_ampcombi_db_id:   params.funcscan_amp_ampcombi_db_id ?: null,
        arg_fargene_hmmmodel: params.funcscan_arg_fargene_hmmmodel ?: null,
        bgc_run_hmmsearch:    asFlag(params.funcscan_bgc_run_hmmsearch),
        bgc_hmmsearch_models: params.funcscan_bgc_hmmsearch_models ?: null,
        bgc_antismash_db:     params.funcscan_bgc_antismash_db ?: null,
        // The DeepARG database is not a modeled FUNCScan field; it
        // rides the adapter's additional_args passthrough (the only
        // unmodeled-key seam — a top-level key would be a hard
        // FuncScanParameters(**parameters) error). Skipping the
        // ~6GB DEEPARG_DOWNLOADDATA fetch on every run is a C.4
        // robustness finding, not a new capability. The offline
        // sub-tool skips below ride the same passthrough: each
        // nf-core/funcscan track runs every sub-tool unless skipped,
        // and the unskipped ones fetch reference data over the
        // network inside the child container (AMRFINDERPLUS_UPDATE
        // from NCBI FTP, CARD staging for RGI, DEEPBGC_DOWNLOAD
        // model+Pfam fetches). A coerced `false` is the pipeline
        // default and is omitted; only `true` is forwarded.
        additional_args: ([ '--arg_deeparg_db'        : params.funcscan_arg_deeparg_db ?: null,
                            '--amp_skip_amplify'      : asFlag(params.funcscan_amp_skip_amplify),
                            '--amp_skip_ampir'        : asFlag(params.funcscan_amp_skip_ampir),
                            '--arg_skip_amrfinderplus': asFlag(params.funcscan_arg_skip_amrfinderplus),
                            '--arg_skip_rgi'          : asFlag(params.funcscan_arg_skip_rgi),
                            '--arg_skip_abricate'     : asFlag(params.funcscan_arg_skip_abricate),
                            '--bgc_skip_deepbgc'      : asFlag(params.funcscan_bgc_skip_deepbgc),
                            '--bgc_skip_gecco'        : asFlag(params.funcscan_bgc_skip_gecco)
                          ].findAll { key, value -> value != null }
                          ?: null)
    ].findAll { key, value -> value != null }
}

def cohortKey(scope, parameters) {
    // Execution-compatibility key over everything that can differ between
    // two child runs: namespace scope, pipeline, version, input mode and the
    // fully resolved parameter map (selection flags + knobs + passthrough).
    // Rows sharing this key may share one child run; rows differing in any
    // component must not.
    return groovy.json.JsonOutput.toJson([
        scope:            scope,
        pipeline:         'nf-core/funcscan',
        pipeline_version: '4.0.0',
        input_mode:       'genome',
        parameters:       parameters
    ])
}

workflow FUNCSCAN_REQUEST {

    take:

    ch_fasta      // channel: [ val(meta), path(fasta) ]
    ch_plan       // channel: [ val(sample_id), val(capabilities) ] from CAPABILITY_PLANNING

    main:

    // Duplicate genome identifiers are an upstream contract violation
    // (INPUT_VALIDATION rejects duplicate sample_ids; the MAG feedback gate
    // refuses duplicate mag_ids). The guard groups the raw rows by
    // sample_id BEFORE the plan join: nextflow's join collapses
    // fully-identical duplicate left rows, so a post-join check would miss
    // exactly the commonest duplication, and duplicates planned into
    // different cohorts would evade a per-cohort check entirely.
    ch_rows = ch_fasta
        .map { meta, fasta -> [ meta.sample_id, meta, fasta ] }
        .groupTuple(by: 0)
        .map { sample_id, metas, fastas ->
            if ((metas as List).size() > 1) {
                error "FUNCSCAN_REQUEST: duplicate genome identifier ${sample_id}; " +
                      "INPUT_VALIDATION and the MAG feedback gate must guarantee unique genome identities."
            }
            tuple(sample_id, (metas as List)[0], (fastas as List)[0])
        }

    ch_cohorts = ch_rows
        // remainder: true keeps a left row with no plan match (its
        // capability slot arrives as null) instead of letting an inner join
        // silently drop the genome; the guard below refuses the run.
        .join(ch_plan, by: 0, remainder: true)
        // With remainder:true, an unmatched RIGHT row — a plan entry for a
        // sample that has no assembled FASTA (e.g. a reads-only sample) — is
        // emitted as [sample_id, null, capabilities] (3 elements). Those are
        // expected and must be dropped here. A matched row and an unmatched
        // LEFT row are both 4 elements, with the capability list/null at [3].
        .filter { row -> row.size() > 3 }
        .map { row ->
            def capabilities = row[3]
            if (!(capabilities instanceof List)) {
                error "FUNCSCAN_REQUEST: genome ${row[0]} has no capability plan row; " +
                      "CAPABILITY_PLANNING must emit a plan row (an empty capability list is a row, not an omission) for every genome."
            }
            row
        }
        .filter { row -> !((row[3] as List).isEmpty()) }
        .map { sample_id, meta, fasta, capabilities ->
            def caps = (capabilities as List).collect { it as String }
            def foreign = caps.findAll { it !in ['amp', 'arg', 'bgc'] }
            if (foreign) {
                error "FUNCSCAN_REQUEST: capability plan named ${foreign}, " +
                      "which FUNCScan does not own; the planner may only dispatch amp/arg/bgc here."
            }

            // MAG-derived FUNCScan runs are explicitly namespaced so they
            // cannot collide with the initial funcscan- dispatch even if the
            // two request payloads were identical. The scope is carried by
            // MAG_ASSEMBLY_FEEDBACK on the bin meta, not inferred from paths.
            def scope = meta.dispatch_scope == 'mag' ? 'funcscan-mag' : 'funcscan'
            def parameters = funcscanParameters(caps)

            tuple(cohortKey(scope, parameters), scope, parameters, meta, fasta)
        }
        .groupTuple(by: 0)

    ch_requests = ch_cohorts
        .map { key, scopes, parameterss, metas, fastas ->
            // groupTuple realigns the rows into column lists, so every
            // metas[i]/fastas[i] pair is the same cohort member, and every
            // scopes[i]/parameterss[i] is identical by construction of the
            // cohort key. An empty upstream emits nothing here. Members
            // arrive in nondeterministic channel order, so they are
            // canonicalized by genome id before the payload is built —
            // runIdFor hashes this payload, and the same request must hash
            // identically on every launch to keep -resume stable.
            def rows = ([metas as List, fastas as List].transpose())
                .sort { a, b -> a[0].sample_id <=> b[0].sample_id }
            def metas_list  = rows.collect { it[0] }
            def fastas_list = rows.collect { it[1] }
            def scope       = (scopes as List)[0]
            def requested   = (parameterss as List)[0]

            // Defense in depth: within one cohort a duplicate is still an
            // upstream contract violation. Fail loud rather than dispatch an
            // ambiguous request (the pre-join guard catches the common case
            // first, including duplicates split across cohorts).
            def seen_ids = []
            metas_list.each { bin_meta ->
                if (bin_meta.sample_id in seen_ids) {
                    error "FUNCSCAN_REQUEST: duplicate genome identifier ${bin_meta.sample_id} in one cohort; " +
                          "INPUT_VALIDATION and the MAG feedback gate must guarantee unique genome identities."
                }
                seen_ids << bin_meta.sample_id
            }

            // AMP cohort eligibility (Phase 2 policy): >= 2 DISTINCT
            // source_sample_id values. A single biological sample with
            // several MAG bins satisfies the pipeline's row-count gate but
            // must NOT enable AMP. Original-FASTA rows carry no
            // source_sample_id and fall back to their own sample_id.
            def source_ids = (metas_list.collect { it.source_sample_id ?: it.sample_id }) as Set
            def amp_requested = requested.run_amp_screening == true
            def amp_eligible  = !amp_requested || source_ids.size() >= 2
            def parameters = (amp_requested && !amp_eligible)
                ? requested + [ run_amp_screening: false ]
                : requested

            def entries = (0..<metas_list.size()).collect { i ->
                def bin_meta = metas_list[i]
                [
                    sample_id:  bin_meta.sample_id,
                    input_mode: 'genome',
                    fasta:      fastas_list[i].getName()
                ] + (bin_meta.source_sample_id
                    ? [ source_sample_id: bin_meta.source_sample_id ]
                    : [:])
            }

            def request_payload = [
                pipeline:         'nf-core/funcscan',
                pipeline_version: '4.0.0',
                inputs:           entries,
                parameters:       parameters,
                // Truthful AMP eligibility record, consumed as-is into the
                // dispatch bundle's execution_request.yml. Deliberately
                // OUTSIDE `parameters` (a FuncScanParameters(**parameters)
                // hard error); the verdict fields are always present, the
                // reason-bearing fields only when requested but ineligible.
                amp_requested:    amp_requested,
                amp_eligible:     amp_eligible
            ]
            if (amp_requested && !amp_eligible) {
                def reason = "cohort has fewer than 2 distinct source samples " +
                             "(distinct source_sample_id count: ${source_ids.size()})"
                // ADAPTER CONTRACT, primary field: the per-capability
                // eligibility mapping the adapter provenance consumes
                // verbatim. The value may also be a bare boolean false;
                // the reason-bearing map is the truthful form.
                request_payload.cohort_eligibility = [
                    amp: [ eligible: false, reason: reason ]
                ]
                // ADAPTER CONTRACT, fallback fields: only an explicit false
                // triggers ineligibility downstream.
                request_payload.amp_ineligible_reason = reason
            }

            def request_params = request_payload + [
                run_id: runIdFor(scope, request_payload)
            ]

            def input_files = fastas_list

            tuple([ id: 'funcscan', sample_id: 'funcscan', genome_id: 'funcscan' ],
                  'funcscan', request_params, input_files)
        }

    emit:

    requests = ch_requests // channel: [ val(meta), val('funcscan'), val(request), path(files) ]
}
