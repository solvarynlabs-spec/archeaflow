//
// REPORTING — end-of-run Genomic Atlas (server-rendered HTML over canonical).
//
// WHY THIS SUBWORKFLOW EXISTS
//
// The QC-stage MULTIQC runs inside QC, before annotation, comparative,
// canonical and adapter stages exist, and MultiQC natively parses tool
// outputs — never our canonical TSVs. This subworkflow runs after
// CANONICAL_DATA and turns the canonical layer (plus adapter handoffs it
// already registered) into a genome-resolution Atlas report. The CAZyme
// report keeps sole ownership of the CAZyme/sulfatase/substrate/CGC story;
// the atlas carries genome-resolution summaries and cross-links to it.
//
// The atlas is rendered by ATLAS_TABLES from the canonical directory in a
// single invocation, and carries a content-hashed source manifest so its
// data version is auditable. Absent input is a labelled status panel, never
// an empty plot.
//
// Scheduling semantics differ by input shape:
//   * ch_tables is already one list value from CANONICAL_TABLES' `*.tsv`
//     glob. `.ifEmpty([])` supplies a schedulable empty list without nesting
//     it in a second collection (which `collect()` would do).
//   * ch_comparative_summary and ch_validation are optional single files.
//     `.ifEmpty([])` lets the process run with no file staged, so the builder
//     renders its explicit unavailable state instead of the process being
//     starved.
//   * ch_provenance stays required: a production run always has one
//     provenance file, and it is the authoritative run identity.
//   * ch_cazyme_report is collected because the process stages it as a list;
//     zero or one report still yields exactly one Atlas task.
//
nextflow.enable.dsl = 2

include { ATLAS_TABLES } from '../../../modules/local/multiqc_genomic/main'

workflow REPORTING {

    take:
    ch_tables              // CANONICAL_TABLES `all` (*.tsv list)
    ch_comparative_summary // comparative_summary.json (maybe empty)
    ch_validation          // validation stamp (maybe empty)
    ch_provenance          // provenance.yml from PROVENANCE
    ch_cazyme_report       // published CAZyme report (maybe empty/skipped)

    main:
    ch_versions = Channel.empty()

    ATLAS_TABLES (
        ch_tables.ifEmpty([]),
        ch_comparative_summary.ifEmpty([]),
        ch_validation.ifEmpty([]),
        ch_provenance,
        ch_cazyme_report.collect().ifEmpty([])
    )
    ch_versions = ch_versions.mix(ATLAS_TABLES.out.versions)

    emit:
    report    = ATLAS_TABLES.out.report
    manifest  = ATLAS_TABLES.out.manifest
    versions  = ch_versions
}
