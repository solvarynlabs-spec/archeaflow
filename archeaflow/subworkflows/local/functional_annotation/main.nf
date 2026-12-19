//
// ArcheaFlow — Functional annotation subworkflow
//
// Architecture
// -----------
// Prodigal runs ONCE and provides the authoritative gene/protein identity.
// The enabled annotation tools then consume those Prodigal products:
//
//                 ┌── dbCAN
// Prodigal ───────┼── eggNOG-mapper
//                 └── InterProScan
//
// Each annotation branch is independently optional.
//
// IMPORTANT:
// - skip_annotation disables the entire annotation stage upstream.
// - skip_dbcan disables only dbCAN.
// - skip_eggnog disables only eggNOG-mapper.
// - skip_interproscan disables only InterProScan.
// - Prodigal runs if at least one annotation tool is enabled.
// - A skipped tool produces NO annotation rows.
// - We never turn "skipped" into an empty biological result.
// - Database validation is performed upstream in workflows/archeaflow.nf.
// - Tool-specific execution failures remain real failures; they are not
//   converted into successful empty results.
//
// This subworkflow deliberately does NOT invent a cross-tool evidence model.
// The individual tool outputs remain separate until the canonical layer has
// real multi-tool data to justify a unified representation.
//

include { PRODIGAL            } from '../../../modules/local/prodigal/main'
include { DBCAN_GFF_NORMALIZE } from '../../../modules/local/dbcan_gff_normalize/main'
include { DBCAN               } from '../../../modules/local/dbcan/main'
include { EGGNOGMAPPER        } from '../../../modules/local/eggnogmapper/main'
include { INTERPROSCAN        } from '../../../modules/local/interproscan/main'

workflow FUNCTIONAL_ANNOTATION {

    /*
     * -------------------------------------------------------------------------
     * INPUTS
     * -------------------------------------------------------------------------
     *
     * ch_fasta:
     *     [ val(meta), path(fasta) ]
     *
     * ch_dbcan_db:
     *     path to prepared dbCAN database
     *
     * ch_eggnog_db:
     *     path to prepared eggNOG-mapper database
     *
     * ch_ipr_db:
     *     path to prepared InterProScan database
     *
     * The database channels may exist even when their corresponding tool is
     * skipped. They are simply not consumed by that branch.
     */

    take:

    ch_fasta
    ch_dbcan_db
    ch_eggnog_db
    ch_ipr_db


    main:

    /*
     * -------------------------------------------------------------------------
     * DETERMINE WHICH ANNOTATION TOOLS ARE ENABLED
     * -------------------------------------------------------------------------
     *
     * params.skip_* are booleans defined in nextflow.config / schema.
     *
     * A tool is enabled when its skip flag is false.
     */

    def run_dbcan       = !params.skip_dbcan
    def run_eggnog      = !params.skip_eggnog
    def run_interpro    = !params.skip_interproscan

    def run_any_annotation =
        run_dbcan || run_eggnog || run_interpro


    /*
     * -------------------------------------------------------------------------
     * SOFTWARE VERSION CHANNEL
     * -------------------------------------------------------------------------
     *
     * Start empty and add versions only from processes that actually execute.
     * This prevents provenance from claiming that a skipped tool ran.
     */

    ch_versions = Channel.empty()


    /*
     * -------------------------------------------------------------------------
     * PRODIGAL
     * -------------------------------------------------------------------------
     *
     * Prodigal is the common upstream gene-calling step.
     *
     * It is needed whenever at least one annotation tool is enabled.
     *
     * If every annotation branch is skipped, Prodigal is not run.
     */

    if (run_any_annotation) {

        PRODIGAL ( ch_fasta )

        ch_versions = ch_versions.mix(
            PRODIGAL.out.versions
        )
    }


    /*
     * -------------------------------------------------------------------------
     * INITIALISE OUTPUT CHANNELS
     * -------------------------------------------------------------------------
     *
     * These are empty ONLY as workflow plumbing for disabled branches.
     *
     * They do NOT represent biological "zero annotations".
     *
     * A skipped branch will therefore contribute no records to downstream
     * consumers.
     */

    ch_faa             = Channel.empty()
    ch_gff             = Channel.empty()

    ch_dbcan_overview  = Channel.empty()
    ch_dbcan_results   = Channel.empty()
    ch_dbcan_cgc       = Channel.empty()

    ch_eggnog_annot    = Channel.empty()
    ch_eggnog_seed     = Channel.empty()

    ch_interpro_tsv    = Channel.empty()
    ch_interpro_gff3   = Channel.empty()


    /*
     * -------------------------------------------------------------------------
     * RE-EXPORT PRODIGAL OUTPUTS
     * -------------------------------------------------------------------------
     *
     * These are the authoritative protein and gene products used by every
     * enabled annotation branch.
     */

    if (run_any_annotation) {

        ch_faa = PRODIGAL.out.faa
        ch_gff = PRODIGAL.out.gff
    }


    /*
     * -------------------------------------------------------------------------
     * dbCAN
     * -------------------------------------------------------------------------
     *
     * dbCAN receives:
     *
     *     Prodigal FAA + Prodigal GFF + dbCAN database
     *
     * The GFF is important because dbCAN's CGC/substrate workflow must retain
     * the gene identities established by Prodigal.
     *
     * This preserves:
     *
     *     genome_id -> gene_id -> protein_id
     *
     * rather than allowing dbCAN to invent a second gene identity system.
     */

    if (run_dbcan) {

    /*
     * ---------------------------------------------------------------
     * DBCAN GFF NORMALIZATION
     * ---------------------------------------------------------------
     *
     * Prodigal's native GFF identifiers are not in the minimal GFF
     * representation that dbCAN 5.1.2's Prodigal processor handles
     * correctly for CGC annotation.
     *
     * The normalizer establishes one canonical protein identity:
     *
     *     Prodigal FAA ID
     *          =
     *     normalized GFF ID
     *          =
     *     normalized GFF protein_id
     *
     * It also performs a hard FAA/GFF identity check before dbCAN runs.
     */

    ch_faa_gff_raw = PRODIGAL.out.faa
        .map { meta, faa ->
            [meta.id, meta, faa]
        }
        .join(
            PRODIGAL.out.gff
                .map { meta, gff ->
                    [meta.id, gff]
                },
            by: 0,
            failOnDuplicate: true,
            failOnMismatch: true
        )
        .map { id, meta, faa, gff ->
            tuple(meta, faa, gff)
        }

    DBCAN_GFF_NORMALIZE(ch_faa_gff_raw)

    /*
     * Recombine the normalized GFF with the authoritative Prodigal FAA.
     * The raw FAA remains the protein sequence source; only the GFF
     * handed to dbCAN is normalized.
     */

    ch_faa_gff = DBCAN_GFF_NORMALIZE.out.gff
        .map { meta, gff ->
            [meta.id, gff]
        }
        .join(
            PRODIGAL.out.faa
                .map { meta, faa ->
                    [meta.id, meta, faa]
                },
            by: 0,
            failOnDuplicate: true,
            failOnMismatch: true
        )
        .map { id, gff, meta, faa ->
            tuple(meta, faa, gff)
        }

    DBCAN(
        ch_faa_gff,
        ch_dbcan_db
    )

    ch_versions = ch_versions.mix(
        DBCAN_GFF_NORMALIZE.out.versions,
        DBCAN.out.versions
    )

    ch_dbcan_overview = DBCAN.out.overview
    ch_dbcan_results  = DBCAN.out.results
    ch_dbcan_cgc      = DBCAN.out.cgc
    }

    /*
     * -------------------------------------------------------------------------
     * eggNOG-mapper
     * -------------------------------------------------------------------------
     *
     * eggNOG consumes the SAME Prodigal protein FASTA.
     *
     * It does not perform independent gene calling.
     */

    if (run_eggnog) {

        EGGNOGMAPPER (
            PRODIGAL.out.faa,
            ch_eggnog_db
        )

        ch_versions = ch_versions.mix(
            EGGNOGMAPPER.out.versions
        )

        ch_eggnog_annot = EGGNOGMAPPER.out.annotations
        ch_eggnog_seed  = EGGNOGMAPPER.out.seed_orthologs
    }


    /*
     * -------------------------------------------------------------------------
     * InterProScan
     * -------------------------------------------------------------------------
     *
     * InterProScan also consumes the SAME Prodigal protein FASTA.
     *
     * Its database is passed independently to the module, where the module
     * enforces the required container/database mount relationship.
     */

    if (run_interpro) {

        INTERPROSCAN (
            PRODIGAL.out.faa,
            ch_ipr_db
        )

        ch_versions = ch_versions.mix(
            INTERPROSCAN.out.versions
        )

        ch_interpro_tsv  = INTERPROSCAN.out.tsv
        ch_interpro_gff3 = INTERPROSCAN.out.gff3
    }


    /*
     * -------------------------------------------------------------------------
     * OUTPUTS
     * -------------------------------------------------------------------------
     *
     * Metadata is deliberately preserved.
     *
     * Every annotation output therefore remains associated with the original
     * meta object rather than forcing downstream code to reconstruct genome_id
     * from filenames.
     */

    emit:

    // Authoritative Prodigal products
    faa = ch_faa
    gff = ch_gff

    // dbCAN
    dbcan_overview = ch_dbcan_overview
    dbcan_results  = ch_dbcan_results
    dbcan_cgc      = ch_dbcan_cgc

    // eggNOG-mapper
    eggnog_annot   = ch_eggnog_annot
    eggnog_seed    = ch_eggnog_seed

    // InterProScan
    interpro_tsv   = ch_interpro_tsv
    interpro_gff3  = ch_interpro_gff3

    // Provenance

    versions        = ch_versions
    done            = ch_versions.collect()
}
