//
// ArcheaFlow — pipeline initialisation / completion utilities
//
// nf-core template ships WorkflowMain.groovy + utils_nfcore_pipeline.nf
// for this role; ArcheaFlow doesn't depend on the nf-core subworkflow
// library (section 0 — no unnecessary frameworks), so this is a small
// local equivalent covering just what main.nf needs: parameter sanity
// checks before anything runs, and a clear pass/fail summary after.
//
// Deliberately NOT doing here: full JSON-schema param validation,
// email/Slack notifications, nf-core citation auto-printing. All are
// reasonable future additions but none are required for "does the
// pipeline run end-to-end" (section 26 current priority) — add them
// when there's a concrete need rather than speculatively.
//

workflow PIPELINE_INITIALISATION {

    take:
    input      // path/string: params.input, samplesheet CSV
    outdir     // path/string: params.outdir
    help       // boolean: params.help
    version    // boolean: params.version

    main:
    if (version) {
        log.info "archeaflow ${workflow.manifest.version}"
        System.exit(0)
    }

    if (help) {
        log.info """
        ArcheaFlow ${workflow.manifest.version}
        ${workflow.manifest.description}

        Usage:
            nextflow run . --input samplesheet.csv --outdir results -profile <docker|singularity|conda>

        Required params:
            --input     CSV with header 'sample_id,fasta_path'
            --outdir    Output directory

        See README.md and docs/ARCHITECTURE.md for the full parameter list
        (database paths, skip_* toggles, qc_thresholds override, ...).
        """.stripIndent()
        System.exit(0)
    }

    // Fail fast on the two params nothing downstream can proceed without,
    // instead of letting Nextflow raise an opaque NPE three subworkflows
    // deep the first time `input` or `outdir` gets dereferenced.
    def problems = []
    if (!input)  { problems << "--input is required (path to samplesheet.csv)"  }
    if (!outdir) { problems << "--outdir is required (path to write results to)" }
    if (problems) {
        error "PIPELINE_INITIALISATION: invalid parameters:\n  - " + problems.join('\n  - ')
    }

    log.info """\
        A R C H E A F L O W  v${workflow.manifest.version}
        ============================================
        input        : ${input}
        outdir       : ${outdir}
        skip_qc      : ${params.skip_qc}
        skip_annotation : ${params.skip_annotation}
        skip_comparative: ${params.skip_comparative}
        workDir      : ${workflow.workDir}
        """.stripIndent()

    ch_samplesheet = Channel.fromPath(input, checkIfExists: true)

    emit:
    samplesheet = ch_samplesheet
}

workflow PIPELINE_COMPLETION {

    take:
    outdir

    main:
    // Capture into a local var before registering the closures below —
    // referencing the implicit `workflow` binding a SECOND time from
    // inside a workflow.onComplete/onError closure body throws a
    // NullPointerException ("Cannot get property 'success'/'errorMessage'
    // on null object") when that closure is defined inside an included
    // subworkflow file like this one, rather than the top-level main.nf.
    // Confirmed as a general Nextflow/Groovy closure-scoping issue with
    // a minimal 2-file reproduction (not something specific to this
    // pipeline's own logic) before applying this fix — caught by an
    // actual `-stub-run`, not visible from reading the code, since both
    // `workflow.onComplete { ... }` and each property access inside it
    // look completely ordinary in isolation.
    def wf = workflow

    wf.onComplete {
        def status = wf.success ? 'SUCCESS' : 'FAILED'
        log.info """\
            ArcheaFlow finished.
            --------------------
            Status      : ${status}
            Duration    : ${wf.duration}
            Exit status : ${wf.exitStatus}
            Results     : ${outdir}
            Report      : ${outdir}/pipeline_info/execution_report_*.html
            """.stripIndent()

        if (!wf.success) {
            log.warn "ArcheaFlow did not complete successfully — check " +
                      "${outdir}/pipeline_info/execution_trace_*.txt and the " +
                      "per-process .command.err files under the work directory " +
                      "(work.dir printed above at start) for the failing task."
        }
    }

    wf.onError {
        log.error "ArcheaFlow stopped with an error: ${wf.errorMessage}"
    }
}
