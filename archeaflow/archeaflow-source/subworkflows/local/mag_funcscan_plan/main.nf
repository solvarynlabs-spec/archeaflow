//
// ArcheaFlow — MAG feedback → FUNCScan plan re-keying (v1.1)
//
// MAG_ASSEMBLY_FEEDBACK emits one [meta, fasta] row PER RECOVERED BIN, and all
// bins recovered from one source sample share the same meta.source_sample_id.
// The capability planner publishes funcscan_from_mag decisions per SAMPLE.
//
// Re-keying those two channels with a plain `join(by: 0)` was wrong: Nextflow's
// join emits at most ONE row per left key, so for a sample that produced N bins
// only the first bin survived into FUNCScan. On the v17 run this silently
// screened 1 of 3 bins while reporting SUCCESS. Grouping the feedback rows by
// source_sample_id first makes the join key unique, and the flatMap restores one
// plan row per bin.
//
// The channel contract is unchanged: [ val(bin_id), val(capabilities) ] where
// bin_id is meta.sample_id (= meta.genome_id), exactly what FUNCSCAN_REQUEST_MAG
// joins on. A feedback sample absent from the plan is still dropped by the join;
// the planner emits a row for every sample it sees, so that case indicates a
// planner/feedback disagreement and is caught by the request-level coverage
// assertions rather than silently fabricating capabilities.
//

workflow MAG_FUNCSCAN_PLAN {

    take:

    ch_feedback   // channel: [ val(meta), path(fasta) ] — one row per MAG bin
    ch_plan       // channel: [ val(sample_id), val(capabilities) ] — one row per sample

    main:

    ch_bin_plan = ch_feedback
        .map { meta, fasta -> [ meta.source_sample_id, meta ] }
        .groupTuple(by: 0)
        .join(ch_plan, by: 0)
        .flatMap { sample_id, metas, capabilities ->
            (metas as List).collect { meta -> [ meta.sample_id, capabilities ] }
        }

    emit:

    plan = ch_bin_plan
}
