#!/usr/bin/env nextflow
//
// ArcheaFlow — public entry point
//
//   nextflow run . --input samplesheet.csv --outdir results -profile <docker|singularity|conda>
//
// Kept thin by design (section 3.1): this file only wires the three
// pipeline-level stages together. Tool logic lives in modules/local/*,
// biological/logical grouping lives in subworkflows/local/*, and the
// actual DAG lives in workflows/archeaflow.nf.
//

nextflow.enable.dsl = 2

include { ARCHEAFLOW        } from './workflows/archeaflow'
include { SOFTWARE_VERSIONS } from './modules/local/software_versions/main'
include { PROVENANCE        } from './modules/local/provenance/main'
include { PIPELINE_INITIALISATION
          PIPELINE_COMPLETION } from './subworkflows/local/utils_archeaflow_pipeline'

workflow {

    main:
    PIPELINE_INITIALISATION (
        params.input,
        params.outdir,
        params.help,
        params.version
    )

    //
     // Record what produced this run, before anything produces it.
     //
     // Assembled at launch rather than from ARCHEAFLOW.out.versions: that
     // channel feeds SOFTWARE_VERSIONS, which aggregates CANONICAL_TABLES
     // among others, so consuming it here would be a dependency cycle.
     //
     // Reference databases are staged manually and ship no version file, so
     // the record carries a content fingerprint read from each database's
     // .archeaflow_fingerprint.json stamp. That does not name an upstream
     // release; it answers whether two runs used the same database, which is
     // the question that decides comparability.
     //
     def database_specs = [
         params.dbcan_db        ? "dbcan=${params.dbcan_db}"               : null,
         params.checkm2_db      ? "checkm2=${params.checkm2_db}"           : null,
         params.kraken2_db      ? "kraken2=${params.kraken2_db}"           : null,
         params.gtdbtk_db       ? "gtdbtk=${params.gtdbtk_db}"             : null,
         params.busco_lineage   ? "busco=${params.busco_lineage}"          : null,
         params.eggnog_db       ? "eggnog=${params.eggnog_db}"             : null,
         params.interproscan_db ? "interproscan=${params.interproscan_db}" : null,
     ].findAll { it != null }

     PROVENANCE (
         workflow.sessionId.toString(),
         workflow.manifest.version ?: 'unknown',
         nextflow.version.toString(),
         workflow.containerEngine ?: 'none',
         workflow.commandLine,
         params.input.toString(),
         workflow.start.toString(),
         database_specs
     )

     ARCHEAFLOW (
         PIPELINE_INITIALISATION.out.samplesheet,
         PROVENANCE.out.provenance
     )

    //
    // B3: emit software provenance.
    //
    // ARCHEAFLOW.out.versions was previously emitted and consumed by
    // nothing, so no run produced any record of which tool versions were
    // actually used (docs/FINAL_DEBUG_AUDIT.md DEF-06). Every entry comes
    // from a versions.yml written by a task that ran; a skipped process
    // contributes nothing, so the record cannot overstate what executed.
    //
    SOFTWARE_VERSIONS (
        ARCHEAFLOW.out.versions.unique().collectFile(name: 'collated_versions.yml')
    )

    PIPELINE_COMPLETION (
        params.outdir
    )
}
