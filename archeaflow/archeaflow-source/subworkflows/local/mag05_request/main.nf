//
// ArcheaFlow — MAG05 request producer (planner-driven, Stage 2D)
//
// Turns INPUT_VALIDATION raw-reads records into the adapter request tuples
// ADAPTER_INTEGRATION already dispatches, gated and shaped by the capability
// planner:
//
//     [ val(meta), val('mag'), val(request_params), path(input_files) ]
//
// MAG05 participation in capability selection: the planner decides per reads
// row whether MAG05 dispatches and which input_mode the request carries —
// `raw_reads` when the row has only a read pair, `raw_reads_plus_assembly`
// when the caller also supplies a precomputed assembly (the assembly is
// reused, never re-assembled). This producer consumes `ch_plan` —
// [ sample_id, input_mode|null ] — and emits nothing for a row whose plan
// entry is null (planner decided no dispatch). It never re-derives the mode
// from the row; the DECISION `input_mode` is authoritative, and the row's
// assembly file existence is cross-checked against it so a plan/row
// disagreement fails loud instead of fabricating a mode.
//
// The parent selects the biological choices it owns (assembler, binning_tools,
// read platform, and — when a supplied assembly is reused — the identity of
// the assembler that produced it, which nf-core/mag 5.5.0 assembly_input
// requires) from validated Config params (mag_assembler / mag_binning_tools /
// mag_read_platform / mag_assembly_assembler); the MAG adapter owns parameter
// interpretation and validation (registry build_parameters <= MagParameters
// contract) — this subworkflow never mirrors MAG05 parameter mapping.
//
// The parent additionally selects which nf-core/mag steps the adapter should
// skip (mag_skip_steps, empty by default so the default step set is
// unchanged). This is a parent-owned opt-in carried verbatim as
// `parameters.skip_steps`: the adapter owns the skip-step vocabulary, maps
// each entry to the matching nf-core/mag --skip_<step> flag, and plans the
// corresponding stage as SKIPPED. It is a step-selection input only — no
// missing result is inferred or fabricated from it (a skipped taxonomy stage
// stays explicitly unavailable in the normalized output).
//
// C.2 adds two parent-owned selections with the same shape: mag_run_checkm2
// (default false) and mag_checkm2_db (default null). run_checkm2 is the
// explicit opt-in that lets the adapter plan binqc as REQUIRED, which is what
// makes a completeness/contamination pair available for a canonical ASSESSED
// row; checkm2_db only locates the database and is carried verbatim, never
// treated as an enable switch. Contamination comes from CheckM2, so no GUNC
// selection is introduced and the GTDB-Tk reference decision stays in
// mag_skip_steps.
//
// The request's inputs carry the File roles explicitly — short_reads_1,
// short_reads_2 and, when the plan chose assembly reuse, assembly. Roles are
// parent-decided and passed verbatim; ADAPTER_DISPATCH stages the files and
// rewrites the request's basenames to the staged copies. Nothing is inferred
// from filenames. Identity travels in `meta`; the registry's MagAdapterInput
// is built from `inputs` (whose sample_id equals meta.sample_id by
// construction).
//

def runIdFor(prefix, detail) {
    // Deterministic run_id derived from the request content (pipeline,
    // version, inputs, parameters) rather than workflow.runName, for the same
    // reason as FUNCSCAN_REQUEST: a random runName made the ADAPTER_DISPATCH
    // task hash change on every launch, defeating -resume and forcing a full
    // child re-run. Content-derived ids keep the manifest identity stable and
    // make the dispatch layer resumable.
    def md = java.security.MessageDigest.getInstance('MD5')
    md.update(detail.toString().getBytes('UTF-8'))
    def hex = md.digest().collect { String.format('%02x', it) }.join('')
    return "${prefix}-${hex[0..11]}"
}

workflow MAG05_REQUEST {

    take:

    ch_reads      // channel: [ val(meta), path(r1), path(r2), val(assembly) ]
    ch_plan       // channel: [ val(sample_id), val(input_mode|null) ] from CAPABILITY_PLANNING

    main:

    ch_requests = ch_reads
        .map { meta, r1, r2, assembly -> [ meta.sample_id, meta, r1, r2, assembly ] }
        .join(ch_plan, by: 0)
        .filter { tuple -> tuple[5] != null }
        .map { sample_id, meta, r1, r2, assembly, input_mode ->
            def mode = input_mode as String
            if (mode == 'raw_reads_plus_assembly' && !assembly) {
                error "MAG05_REQUEST: capability plan chose raw_reads_plus_assembly for ${sample_id} " +
                      "but the reads row carries no assembly file."
            }
            if (mode != 'raw_reads' && mode != 'raw_reads_plus_assembly') {
                error "MAG05_REQUEST: capability plan produced unknown MAG input_mode ${mode} for ${sample_id}."
            }

            def assembly_file = assembly ? file(assembly, checkIfExists: true) : null

            def request_payload = [
                pipeline:         'nf-core/mag',
                pipeline_version: '5.5.0',
                inputs: [
                    sample_id:          meta.sample_id,
                    input_mode:         mode,
                    short_reads_1:      r1.getName(),
                    short_reads_2:      r2.getName(),
                    short_read_platform: params.mag_read_platform
                ] + (assembly_file ? [
                        assembly:          assembly_file.getName(),
                        assembly_assembler: params.mag_assembly_assembler
                    ] : [:]),
                parameters: [
                    assembler:     params.mag_assembler,
                    binning_tools: params.mag_binning_tools,
                    skip_steps:    params.mag_skip_steps,
                    // C.2: bin-quality evidence is opt-in. run_checkm2 is the
                    // only switch that makes the adapter plan binqc REQUIRED
                    // (and therefore makes a MAG eligible for ASSESSED);
                    // checkm2_db merely locates the database and is carried
                    // verbatim. Both are passed as parent-owned selections and
                    // validated by the adapter, which rejects a checkm2_db
                    // supplied without run_checkm2 instead of inferring
                    // enablement from the path.
                    run_checkm2:   params.mag_run_checkm2,
                    checkm2_db:    params.mag_checkm2_db,
                    // BUSCO is on by default in nf-core/mag 5.5.0. Without a
                    // local database it answers "no lineage" by downloading
                    // placement files and lineages, and auto-lineage walks
                    // every domain for every bin. Carry the parent-owned
                    // local BUSCO database and lineage so the child stays
                    // offline and its bin QC is bounded.
                    busco_db:         params.mag_busco_db,
                    busco_db_lineage: params.mag_busco_db_lineage
                ]
            ]

            def request_params = request_payload + [
                run_id: runIdFor("mag-${meta.sample_id}", request_payload)
            ]

            def input_files = assembly_file
                ? [ r1, r2, assembly_file ]
                : [ r1, r2 ]

            tuple(meta, 'mag', request_params, input_files)
        }

    emit:

    requests = ch_requests   // channel: [ val(meta), val('mag'), val(request), path(files) ]
}
