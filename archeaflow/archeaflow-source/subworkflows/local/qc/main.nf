//
// ArcheaFlow — unified QC subworkflow
//
//   QUAST, CheckM2, BUSCO, Barrnap, tRNAscan-SE, Kraken2, GTDB-Tk
//                              |
//                              v
//                          MERGE_QC
//                              |
//                              v
//        qc_summary.tsv / .xlsx / .json, passed/failed_genomes.tsv
//                              |
//                              v
//                           MultiQC
//
// Composes the existing ASSEMBLY_QC (seqkit+quast) and GENOME_QC
// (checkm2+gtdbtk+kraken2) subworkflows rather than re-implementing them,
// adds BUSCO/BARRNAP/TRNASCAN directly, then merges everything.
//

include { ASSEMBLY_QC } from '../assembly_qc/main'
include { GENOME_QC   } from '../genome_qc/main'
include { BUSCO       } from '../../../modules/local/busco/main'
include { BARRNAP     } from '../../../modules/local/barrnap/main'
include { EXTRACT_16S } from '../../../modules/local/extract_16s/main'
include { TRNASCAN    } from '../../../modules/local/trnascan/main'
include { MULTIQC_RNA_QC } from '../../../modules/local/multiqc_rna_qc/main'
include { MERGE_QC    } from '../../../modules/local/merge_qc/main'
include { MULTIQC     } from '../../../modules/local/multiqc/main'

workflow QC {

    take:
    ch_fasta          // channel: [ val(meta), path(fasta) ]
    ch_checkm2_db
    ch_gtdbtk_db
    ch_kraken2_db
    ch_busco_lineage  // path: offline BUSCO lineage dataset dir (e.g. archaea_odb10)
    ch_qc_thresholds  // path: assets/qc_thresholds.yml
    ch_multiqc_config // path: assets/multiqc_config.yml

    main:
    ch_versions = Channel.empty()

    ASSEMBLY_QC ( ch_fasta )
    ch_versions = ch_versions.mix(ASSEMBLY_QC.out.versions)

    GENOME_QC ( ch_fasta, ch_checkm2_db, ch_gtdbtk_db, ch_kraken2_db )
    ch_versions = ch_versions.mix(GENOME_QC.out.versions)

    BUSCO ( ch_fasta, ch_busco_lineage )
    ch_versions = ch_versions.mix(BUSCO.out.versions)

    BARRNAP ( ch_fasta )
    ch_versions = ch_versions.mix(BARRNAP.out.versions)

    //
    // 16S rRNA extraction: BARRNAP GFF3 + genome FASTA -> real SSU sequences.
    //
    // BARRNAP.out.gff is read here in [meta, gff] form and separately by
    // MERGE_QC in collected form; forking a channel is safe in DSL2.
    //
    // Genomes with no 16S feature are excluded here, explicitly and with a
    // logged reason. EXTRACT_16S hard-fails on a GFF containing zero 16S
    // hits by design, so the filtering cannot live inside the module.
    //
    ch_16s_input = ch_fasta
        .join(BARRNAP.out.gff, by: 0, failOnMismatch: true, failOnDuplicate: true)
        .branch { meta, fasta, gff ->
            found: gff.text.readLines().any { line ->
                       !line.startsWith('#') &&
                       ( line.contains('Name=16S') || line.contains('product=16S ribosomal RNA') )
                   }
            absent: true
        }

    ch_16s_input.absent.view { meta, fasta, gff ->
        "WARNING [QC]: no 16S rRNA feature for '${meta.id}' - excluded from the 16S marker set"
    }

    EXTRACT_16S ( ch_16s_input.found )
    ch_versions = ch_versions.mix(EXTRACT_16S.out.versions)

    TRNASCAN ( ch_fasta )
    ch_versions = ch_versions.mix(TRNASCAN.out.versions)

    // Strip meta before collecting. MULTIQC_RNA_QC declares three `path`
    // inputs, not tuples: it builds ONE YAML covering every genome, so it
    // takes flat file lists rather than per-genome channels.
    //
    // .collect() on a [meta, file] channel collects the TUPLES, so the meta
    // map arrives where a path is expected and the task fails with
    // "Not a valid path value type: java.util.LinkedHashMap". The same
    // .map { meta, f -> f } form is used for the MultiQC inputs below.
    //
    // Not caught by the isolated process test, which supplied bare paths by
    // hand. An isolated test proves the script runs; it does not prove the
    // wiring (docs/VALIDATION.md).
    MULTIQC_RNA_QC (
        BARRNAP.out.gff.map        { meta, f -> f }.collect(),
        TRNASCAN.out.results.map   { meta, f -> f }.collect(),
        EXTRACT_16S.out.fasta.map  { meta, f -> f }.collect()
    )

    // .ifEmpty([]) on every collected input: .collect() on an EMPTY channel
    // emits nothing, so MERGE_QC would never be submitted and the run would
    // report SUCCESS with no qc_summary.tsv and no passed_genomes.tsv — the
    // QC gate would then have nothing to gate on. Reachable today because
    // GTDB-Tk is optional via --skip_gtdbtk.
    MERGE_QC (
        ASSEMBLY_QC.out.seqkit_stats.map  { meta, f -> f }.collect().ifEmpty([]),
        ASSEMBLY_QC.out.quast_results.map { meta, f -> f }.collect().ifEmpty([]),
        GENOME_QC.out.checkm2_results.map { meta, f -> f }.collect().ifEmpty([]),
        BUSCO.out.results.map             { meta, f -> f }.collect().ifEmpty([]),
        BARRNAP.out.gff.map               { meta, f -> f }.collect().ifEmpty([]),
        TRNASCAN.out.results.map          { meta, f -> f }.collect().ifEmpty([]),
        GENOME_QC.out.kraken2_report.map  { meta, f -> f }.collect().ifEmpty([]),
        GENOME_QC.out.gtdbtk_results.map  { meta, f -> f }.collect().ifEmpty([]),
        ch_qc_thresholds
    )
    ch_versions = ch_versions.mix(MERGE_QC.out.versions)

    // Feed MultiQC everything it can parse directly (QUAST/Kraken2 have
    // built-in MultiQC modules; the rest ride along as generic content or
    // get ignored — harmless either way) plus the merged summary.
    //
    // GATE — only run the QC-stage MultiQC when at least one QC tool report
    // exists. A raw-reads-only sample leaves every FASTA-derived QC channel
    // empty (MAG-derived assemblies join after the QC stage by design — AF-6,
    // archeaflow.nf "MAG ASSEMBLY FEEDBACK"), so the only staged files would
    // be qc_summary.tsv and the stage versions YAML. MultiQC 1.35 recognizes
    // neither: the summary has no custom-content (`*_mqc`) name, and a
    // `*_mqc_versions.yml` alone is read by the Software Versions special
    // case but cannot keep the run alive — no module emits a section before
    // exec_modules' "No analysis results found" check (the section is only
    // appended later, in order_modules_and_sections). MultiQC then exits 0
    // without writing multiqc_report.html and Nextflow fails the task on the
    // missing declared output ("Missing output file(s) multiqc_report.html").
    //
    // Not running is the honest outcome (same rule as CAZYME_REPORT: absent
    // input is a skipped stage, not a failure). qc_summary.tsv is still
    // produced and published, and the collated versions simply do not list
    // MultiQC when it did not run. The summary also cannot rescue the empty
    // case by renaming: MultiQC rejects custom-content tables with zero data
    // rows, and a raw-reads-only sample legitimately has zero genome rows.
    ch_multiqc_gate = Channel.empty()
        .mix(ASSEMBLY_QC.out.quast_results.map { meta, f -> f })
        .mix(GENOME_QC.out.checkm2_report.map  { meta, f -> f })
        .mix(GENOME_QC.out.kraken2_report.map  { meta, f -> f })
        .mix(BUSCO.out.multiqc_summary.map { meta, f -> f })
        .mix(MULTIQC_RNA_QC.out.summary)
        .collect()
        .ifEmpty([])
        .branch { tool_reports ->
            run:  tool_reports.size() > 0
            skip: true
        }

    ch_multiqc_gate.skip.view { tool_reports ->
        "SKIPPING [QC] MultiQC: no QC tool reports found - the QC-stage " +
        "FASTA channels are empty (raw-reads-only input; MAG-derived " +
        "assemblies join after the QC stage). qc_summary.tsv is still " +
        "produced and published."
    }

    // Assemble the final input list on the run branch only: tool reports
    // first, then the merged summary and the stage versions YAML. The joins
    // use a constant key because the operands are independent channels.
    ch_multiqc_files = ch_multiqc_gate.run
        .map { tool_reports -> [ 'multiqc-inputs', tool_reports ] }
        .join(
            MERGE_QC.out.tsv.map { merged_tsv -> [ 'multiqc-inputs', merged_tsv ] },
            by: 0
        )
        .join(
            ch_versions.unique()
                .collectFile(name: 'qc_stage_software_mqc_versions.yml')
                .map { stage_versions -> [ 'multiqc-inputs', stage_versions ] },
            by: 0
        )
        .map { key, tool_reports, merged_tsv, stage_versions ->
            tool_reports + [ merged_tsv, stage_versions ]
        }

    MULTIQC ( ch_multiqc_files, ch_multiqc_config )
    ch_versions = ch_versions.mix(MULTIQC.out.versions)

    emit:
    // Per-tool [meta, file] channels, re-exported with metadata INTACT so
    // the canonical layer can build identity-safe tables from them (B1).
    // MERGE_QC above consumes the .map{meta,f->f}.collect() form and loses
    // meta; these emits deliberately do not, so CANONICAL_DATA never has
    // to recover a genome_id from a filename.
    quast_results   = ASSEMBLY_QC.out.quast_results
    seqkit_stats    = ASSEMBLY_QC.out.seqkit_stats
    checkm2_results = GENOME_QC.out.checkm2_results
    gtdbtk_results  = GENOME_QC.out.gtdbtk_results
    kraken2_report  = GENOME_QC.out.kraken2_report
    busco_results   = BUSCO.out.results   // whole ${meta.id}-named dir
    barrnap_gff     = BARRNAP.out.gff
    marker_16s_rrna = EXTRACT_16S.out.fasta
    marker_16s_absent = ch_16s_input.absent.map { meta, fasta, gff -> meta }
    trnascan_results = TRNASCAN.out.results

    qc_summary_tsv  = MERGE_QC.out.tsv
    qc_summary_xlsx = MERGE_QC.out.xlsx
    qc_summary_json = MERGE_QC.out.json
    passed_genomes  = MERGE_QC.out.passed
    failed_genomes  = MERGE_QC.out.failed
    multiqc_report  = MULTIQC.out.report
    versions        = ch_versions

    /*
     * Stage barrier
     * -------------
     * Emits exactly once after the complete QC workflow has finished.
     * Downstream stages use this value-channel as an explicit dependency.
     */
    done            = ch_versions.collect()
}
