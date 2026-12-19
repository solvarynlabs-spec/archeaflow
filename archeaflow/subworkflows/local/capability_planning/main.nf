//
// ArcheaFlow — capability planning subworkflow (Stage 2D)
//
// Builds ONE capability plan per workflow invocation and decodes it into the
// per-producer decision channels. This is the single place where "which
// adapter runs which capability for which sample" is decided; the request
// producers (MAG05_REQUEST, FUNCSCAN_REQUEST) consume the decision channels
// and never re-derive ownership themselves.
//
// INPUTS
//
//     ch_fasta   validated assembled-FASTA records  [ val(meta), path(fasta) ]
//     ch_reads   validated raw-read records         [ val(meta), path(r1), path(r2), val(assembly) ]
//
// The validated rows are folded into per-sample context maps (which artifacts
// each sample actually provides), collected into ONE list, sorted by
// sample_id, and combined with the run-level request:
//
//     requested_capabilities  from params.funcscan_screening (the caller's
//                             whole-capability request).
//     run_context             the parent stages enabled this run
//                             (qc / gtdbtk / annotation / dbcan), so the
//                             planner can distinguish parent-declared
//                             production from genuinely absent capability.
//
// The plan-request is deliberately built from COLLECTED contexts, not from
// live channel order: the planner emits one deterministic plan, and the
// per-sample decision channels decoded from it are joined back to the
// producers by sample_id, so dispatch does not depend on channel completion
// order. No paths travel across the boundary — only identities and booleans;
// the request is a plan-request, not a file transport.
//
// OUTPUTS
//
//     plan       the audit artifact (capability_plan.json) the module emitted.
//     funcscan   [ val(sample_id), val(capabilities) ] — the capabilities the
//                plan dispatches to FUNCScan for that sample (amp/arg/bgc only).
//     mag        [ val(sample_id), val(input_mode|null) ] — the MAG input mode
//                the plan chose, or null when the sample dispatches no MAG05
//                request.
//     funcscan_from_mag
//                [ val(sample_id), val(capabilities) ] — FUNCScan capabilities
//                authorized for a reads-only sample whose MAG assembly is
//                expected to become its functional-analysis input. Non-empty
//                only when the sample has raw reads, has NO original FASTA,
//                dispatches MAG05 and requested the capability. Consumed by
//                the MAG assembly feedback path together with the validated
//                MAG handoff — never synthesized without both.
//     taxprofiler [ val(sample_id), val(capabilities) ] — TaxProfiler
//                capabilities (taxonomic_profiling) dispatched for raw-read
//                samples that requested them (params.taxprofiler_profiling).
//

include { CAPABILITY_PLANNER } from '../../../modules/local/capability_planner/main'

workflow CAPABILITY_PLANNING {

    take:

    ch_fasta      // channel: [ val(meta), path(fasta) ]
    ch_reads      // channel: [ val(meta), path(r1), path(r2), val(assembly) ]

    main:

    ch_contexts = ch_fasta.map { meta, fasta ->
        [ meta.sample_id, 'has_fasta' ]
    }.mix(
        ch_reads.flatMap { meta, r1, r2, assembly ->
            def contexts = []
            if (assembly)  contexts << [ meta.sample_id, 'has_assembly_input' ]
            if (r1 && r2)  contexts << [ meta.sample_id, 'has_raw_reads' ]
            contexts
        }
    ).groupTuple(by: 0).map { sample_id, flags ->
        def flags_list = (flags as List).flatten()
        [
            sample_id:            sample_id,
            has_fasta:            'has_fasta'            in flags_list,
            has_raw_reads:        'has_raw_reads'        in flags_list,
            has_assembly_input:   'has_assembly_input'   in flags_list
        ]
    }.collect().map { samples ->
        def ordered = samples.sort { a, b -> a.sample_id <=> b.sample_id }
        def requested = ((params.funcscan_screening ?: []) as List) +
                        ((params.taxprofiler_profiling ?: []) as List)
        def request = [
            version: 1,
            requested_capabilities: requested,
            run_context: [
                parent_stages: [
                    qc:         !params.skip_qc,
                    gtdbtk:     !params.skip_gtdbtk,
                    annotation: !params.skip_annotation,
                    dbcan:      !params.skip_dbcan
                ]
            ],
            samples: ordered
        ]
        groovy.json.JsonOutput.toJson(request)
    }

    CAPABILITY_PLANNER(ch_contexts)

    ch_plan_file = CAPABILITY_PLANNER.out.plan

    ch_plan = ch_plan_file.map { plan_file ->
        new groovy.json.JsonSlurperClassic().parseText(plan_file.text)
    }

    // Per-sample decisions for the request producers. The plan carries every
    // validated sample, so an empty per-sample capability list is a channel
    // element (meaning: plan that sample to dispatch nothing), never an
    // absent join key.
    ch_funcscan_plans = ch_plan
        .map { plan -> plan.samples.collect { sample -> [ sample.sample_id, sample.funcscan as List ] } }
        .flatMap { entries -> entries }

    ch_mag_plans = ch_plan
        .map { plan -> plan.samples.collect { sample ->
            def mag = sample.mag
            [ sample.sample_id, mag ? mag.input_mode : null ]
        } }
        .flatMap { entries -> entries }

    ch_mag_funcscan_plans = ch_plan
        .map { plan -> plan.samples.collect { sample ->
            [ sample.sample_id, (sample.funcscan_from_mag ?: []) as List ]
        } }
        .flatMap { entries -> entries }

    ch_taxprofiler_plans = ch_plan
        .map { plan -> plan.samples.collect { sample ->
            [ sample.sample_id, (sample.taxprofiler ?: []) as List ]
        } }
        .flatMap { entries -> entries }

    emit:

    plan     = ch_plan_file            // path: capability_plan.json (audit artifact)
    funcscan = ch_funcscan_plans       // channel: [ val(sample_id), val(capabilities) ]
    mag      = ch_mag_plans            // channel: [ val(sample_id), val(input_mode|null) ]
    funcscan_from_mag = ch_mag_funcscan_plans
        // channel: [ val(sample_id), val(capabilities) ] authorized from MAG assembly
    taxprofiler = ch_taxprofiler_plans
        // channel: [ val(sample_id), val(capabilities) ] dispatched to TaxProfiler
}