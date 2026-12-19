//
// ArcheaFlow — Assembly QC subworkflow
//
// Runs SEQKIT_STATS and QUAST over the same input channel and merges
// their version channels for provenance / MultiQC reporting. This is
// the first reusable DSL2 component in the pipeline — later stages
// (CheckM2, GTDB-Tk, Barrnap, tRNAscan-SE) plug into the same
// `ch_fasta` shape and get merged into `qc_reports` the same way.
//

include { SEQKIT_STATS } from '../../../modules/local/seqkit/stats/main'
include { QUAST        } from '../../../modules/local/quast/main'

workflow ASSEMBLY_QC {

    take:
    ch_fasta   // channel: [ val(meta), path(fasta) ]

    main:
    ch_versions = Channel.empty()

    SEQKIT_STATS ( ch_fasta )
    ch_versions = ch_versions.mix(SEQKIT_STATS.out.versions)

    QUAST ( ch_fasta )
    ch_versions = ch_versions.mix(QUAST.out.versions)

    // Paired by meta.id so downstream (MultiQC, the MIMAG qc_thresholds
    // gate) can join seqkit + quast + eventually checkm2/gtdbtk on one key.
    ch_qc_reports = SEQKIT_STATS.out.stats
        .join(QUAST.out.report_tsv)

    emit:
    seqkit_stats     = SEQKIT_STATS.out.stats
    quast_report     = QUAST.out.report_tsv
    quast_transposed = QUAST.out.transposed_report_tsv   // one row per assembly — what
                                                           // bin/parsers/quast.py is written
                                                           // against (see its docstring)
    quast_results    = QUAST.out.results   // whole ${meta.id}-named dir — needed by MERGE_QC
                                             // to recover sample id via stageAs without collisions
    qc_reports       = ch_qc_reports
    versions         = ch_versions
}
