//
// ArcheaFlow — Genome QC subworkflow
//
// Genome-level QC:
//   CheckM2  -> completeness / contamination
//   GTDB-Tk  -> taxonomy (optional)
//   Kraken2  -> contamination / taxonomic screen
//
// GTDB-Tk is independently optional through:
//     --skip_gtdbtk
//
// When GTDB-Tk is skipped:
//   - no GTDB-Tk task is submitted
//   - no GTDB-Tk database is consumed
//   - gtdbtk output channels remain empty
//   - the remaining QC tools continue normally
//

include { CHECKM2 } from '../../../modules/local/checkm2/main'
include { GTDBTK  } from '../../../modules/local/gtdbtk/main'
include { KRAKEN2 } from '../../../modules/local/kraken2/main'


workflow GENOME_QC {

    take:

    ch_fasta
    ch_checkm2_db
    ch_gtdbtk_db
    ch_kraken2_db


    main:

    ch_versions = Channel.empty()


    /*
     * -------------------------------------------------------------------------
     * CheckM2
     * -------------------------------------------------------------------------
     */

    CHECKM2 (
        ch_fasta,
        ch_checkm2_db
    )

    ch_versions = ch_versions.mix(
        CHECKM2.out.versions
    )


    /*
     * -------------------------------------------------------------------------
     * GTDB-Tk — independently optional
     * -------------------------------------------------------------------------
     */

    ch_gtdbtk_summary = Channel.empty()
    ch_gtdbtk_results = Channel.empty()

    if (!params.skip_gtdbtk) {

        GTDBTK (
            ch_fasta,
            ch_gtdbtk_db
        )

        ch_versions = ch_versions.mix(
            GTDBTK.out.versions
        )

        ch_gtdbtk_summary = GTDBTK.out.summary
        ch_gtdbtk_results = GTDBTK.out.results
    }


    /*
     * -------------------------------------------------------------------------
     * Kraken2
     * -------------------------------------------------------------------------
     */

    KRAKEN2 (
        ch_fasta,
        ch_kraken2_db
    )

    ch_versions = ch_versions.mix(
        KRAKEN2.out.versions
    )


    /*
     * -------------------------------------------------------------------------
     * Combined genome-QC channel
     * -------------------------------------------------------------------------
     *
     * GTDB-Tk is included only when enabled.
     */

    ch_genome_qc = CHECKM2.out.quality_report

    if (!params.skip_gtdbtk) {
        ch_genome_qc = ch_genome_qc.join(
            ch_gtdbtk_summary,
            remainder: true
        )
    }

    ch_genome_qc = ch_genome_qc.join(
        KRAKEN2.out.report,
        remainder: true
    )


    emit:

    checkm2_report = CHECKM2.out.quality_report
    checkm2_results = CHECKM2.out.results

    gtdbtk_summary = ch_gtdbtk_summary
    gtdbtk_results = ch_gtdbtk_results

    kraken2_report = KRAKEN2.out.report

    genome_qc = ch_genome_qc

    versions = ch_versions
}
