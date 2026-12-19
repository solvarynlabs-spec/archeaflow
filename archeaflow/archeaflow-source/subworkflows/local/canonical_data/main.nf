//
// B1 — CANONICAL_DATA subworkflow
//
// Collects the real outputs of the QC, taxonomy and functional-annotation
// stages and drives the existing builder layer over them, producing the
// canonical dataset that the Core hands to TIA.
//
// THE IDENTITY PROBLEM THIS SOLVES
// --------------------------------
// The builders need every genome's files at once, so each input channel
// has to be `collect()`ed — and `collect()` discards `meta`. That is
// precisely how the pre-existing MERGE_QC path lost identity and ended up
// re-deriving `sample_id` from staged filenames (DEF-07), which the
// identity contract forbids.
//
// Instead of dropping meta and recovering it downstream, this subworkflow
// writes it down BEFORE collecting: `collectFile` turns the [meta, file]
// pairs into a two-column `genome_id <TAB> staged_filename` manifest, which
// travels alongside the collected files. The builders read identity from
// that manifest. Filenames become nothing more than a lookup key, and a
// staged file missing from the manifest is a hard error rather than a
// guess.
//
// `sort: true` makes the manifest deterministic: identical input produces
// a byte-identical manifest regardless of the order tasks happened to
// finish in.
//

include { CANONICAL_TABLES } from '../../../modules/local/canonical_tables/main'

workflow CANONICAL_DATA {

    take:
    ch_faa          // channel: [ val(meta), path(faa) ]              (Prodigal)
    ch_gff          // channel: [ val(meta), path(gff) ]              (Prodigal)
    ch_dbcan        // channel: [ val(meta), path(dbcan_dir) ]
    ch_gtdbtk       // channel: [ val(meta), path(gtdbtk_dir) ]
    ch_quast        // channel: [ val(meta), path(quast_dir) ]
    ch_checkm2      // channel: [ val(meta), path(checkm2_dir) ]
    ch_busco        // channel: [ val(meta), path(busco_dir) ]
    ch_kraken2      // channel: [ val(meta), path(report) ]
    ch_barrnap        // channel: [ val(meta), path(gff) ]
    ch_trnascan       // channel: [ val(meta), path(txt) ]
    ch_16s_rrna       // channel: [ val(meta), path(fasta) ]  all copies
    ch_16s_selection  // channel: [ val(meta), path(tsv) ]    may be empty
    ch_comparative_fasta // channel: [ val(meta), path(fasta) ]
    ch_mash_distances // channel: path(native MASH all-vs-all TSV)
    ch_fastani_results // channel: path(native FastANI all-vs-all TSV)
    ch_thresholds     // channel: path(qc_thresholds.yml)

    // [ path(normalized_identity.tsv), path(handoff_dir) ] tuples emitted by
    // ADAPTER_RESULT_CONSUMER.out.normalized for every validated, SUCCESS
    // envelope whose handoff is registerable — FUNCScan (2G-C) and MAG05
    // (MAG05-C). Empty when the adapter seam is skipped or no envelope
    // qualified: an empty input means the adapter stage did not run, so no
    // adapter-derived table is written (AF-6).
    ch_adapter_records

    // Explicit workflow-stage barrier.
    // Canonicalisation cannot begin until Comparative Genomics
    // has completed, unless Comparative Genomics was skipped.
    ch_stage_gate
    // The run's provenance.yml from PROVENANCE, passed to CANONICAL_TABLES so
    // its contract gate can check the tables against the run that produced
    // them (identity, quality discipline, and the run_id cross-check). It is
    // not republished here — PROVENANCE owns publishing that file.
    ch_provenance     // channel: path(provenance.yml)

    main:

    // A run-scoped funcscan request yields several handoffs (one per sample)
    // under a single identity file, so ch_adapter_records is flattened here
    // into one [ identity_file, handoff_dir ] tuple per handoff.
    ch_adapter_records = ch_adapter_records.flatMap { identity_file, handoff ->
        def dirs = (handoff instanceof List)
            ? handoff
            : (handoff instanceof Collection ? handoff as List : [handoff])
        dirs.collect { dir -> [ identity_file, dir ] }
    }

    ch_versions = Channel.empty()

    // Every [meta, file] pair from every stage contributes one manifest
    // line. mix() before collectFile() so a genome appearing in several
    // stages under several staged names is fully covered.
    //
    // genome_id comes from meta.genome_id — set once by INPUT_VALIDATION
    // and never recomputed — falling back to meta.id only if a channel
    // predates that field. It is never derived from the file.
    ch_id_manifest = ch_faa
        .mix(ch_gff, ch_dbcan, ch_gtdbtk, ch_quast, ch_checkm2,
             ch_busco, ch_kraken2, ch_barrnap, ch_trnascan)
        .map { meta, f ->
            def gid = meta.genome_id ?: meta.id
            if (!gid) {
                error "CANONICAL_DATA: a channel entry has no genome_id/id in its " +
                      "meta map, so its biological identity cannot be established: ${meta}"
            }
            "${gid}\t${f.name}"
        }
        .unique()
        // Adapter handoffs join the same identity manifest. The genome_id of
        // the manifest line was resolved by ADAPTER_RESULT_CONSUMER from the
        // validated handoff (and cross-checked against the envelope); the
        // identity file travels with the handoff so this layer never reads a
        // filename for identity.
        .mix(ch_adapter_records.map { identity_file, _dir ->
            def line = identity_file.text.trim()
            if (!line) {
                error "CANONICAL_DATA: empty normalized identity file ${identity_file.name}"
            }
            line
        })
        .collectFile(name: 'genome_ids.tsv', newLine: true, sort: true)

    // Comparative genomics has a stricter identity contract than the
    // general canonical builders: exactly one FASTA per genome.
    // Build this manifest directly from the validated FASTA channel
    // before any metadata-dropping collect() boundary.
    ch_comparative_manifest = ch_comparative_fasta
        .map { meta, f ->
            def gid = meta.genome_id ?: meta.id
            if (!gid) {
                error "CANONICAL_DATA: comparative FASTA entry has no genome_id/id: ${meta}"
            }
            "${gid}\t${f.name}"
        }
        .collectFile(name: 'comparative_genome_ids.tsv', newLine: true, sort: true)

    // Gate the final Canonical Tables process on the completion
    // of the preceding Comparative stage.
    //
    // ch_thresholds is a value channel containing the QC threshold
    // file. Combining it with the stage gate creates a new channel
    // that cannot emit until the gate has opened, while preserving
    // the original threshold path.
    ch_thresholds_after_stage = ch_stage_gate
        .combine(Channel.value(ch_thresholds))
        .map { _gate, thresholds -> thresholds }

    // Split the transported handoffs by their staged suffix so each builder
    // sees only its own pipeline's records: the consumer names every handoff
    // dir `<sample_id>.funcscan` / `<sample_id>.mag` / `<sample_id>.taxprofiler`,
    // so the suffix is the transport-contract discriminator (a name the
    // consumer itself assigned, not a biological guess).
    ch_funcscan_handoffs = ch_adapter_records
        .filter { _identity_file, handoff_dir -> handoff_dir.name.endsWith('.funcscan') }
    ch_mag_handoffs = ch_adapter_records
        .filter { _identity_file, handoff_dir -> handoff_dir.name.endsWith('.mag') }
    ch_taxprofiler_handoffs = ch_adapter_records
        .filter { _identity_file, handoff_dir -> handoff_dir.name.endsWith('.taxprofiler') }

    // The canonical contract validator, resolved once here and passed as a
    // staged input.
    //
    // CANONICAL_TABLES used to publish the canonical dataset without ever
    // checking it, so a run could exit 0 having violated its own frozen
    // contracts. The validator is the check that closes that gap.
    //
    // It is passed as a `path` input rather than invoked off PATH for two
    // reasons: it lives in tests/contracts/, which Nextflow does not add to a
    // task's PATH, and as a declared input its content is part of the task
    // fingerprint, so editing a contract check re-runs the process instead of
    // silently reusing a task that was validated under older rules.
    //
    // checkIfExists makes a missing or renamed validator a load-time error
    // naming the expected path, rather than a task that fails at the last
    // command of a run that already spent hours of compute.
    canonical_validator = file(
        "${projectDir}/tests/contracts/validate_canonical.py",
        checkIfExists: true
    )

    CANONICAL_TABLES(
        ch_faa.map      { _meta, f -> f }.toList(),
        ch_gff.map      { _meta, f -> f }.toList(),
        ch_dbcan.map    { _meta, f -> f }.toList(),
        ch_gtdbtk.map   { _meta, f -> f }.toList(),
        ch_quast.map    { _meta, f -> f }.toList(),
        ch_checkm2.map  { _meta, f -> f }.toList(),
        ch_busco.map    { _meta, f -> f }.toList(),
        ch_kraken2.map  { _meta, f -> f }.toList(),
        ch_barrnap.map          { _meta, f -> f }.toList(),
        ch_trnascan.map         { _meta, f -> f }.toList(),
        ch_16s_rrna.map         { _meta, f -> f }.toList(),
        ch_16s_selection.map    { _meta, f -> f }.toList(),
        ch_mash_distances.toList(),
        ch_fastani_results.toList(),
        ch_funcscan_handoffs.map { _identity_file, handoff_dir -> handoff_dir }.toList(),
        ch_comparative_manifest,
        ch_id_manifest,
        ch_thresholds_after_stage,
        canonical_validator,
        ch_mag_handoffs.map { _identity_file, handoff_dir -> handoff_dir }.toList(),
        ch_provenance,
        ch_taxprofiler_handoffs.map { _identity_file, handoff_dir -> handoff_dir }.toList()
    )

    ch_versions = ch_versions.mix(CANONICAL_TABLES.out.versions)

    emit:
    protein          = CANONICAL_TABLES.out.protein
    gene             = CANONICAL_TABLES.out.gene
    cazyme           = CANONICAL_TABLES.out.cazyme
    arg                = CANONICAL_TABLES.out.arg
    amp                = CANONICAL_TABLES.out.amp
    bgc                = CANONICAL_TABLES.out.bgc
    mag                = CANONICAL_TABLES.out.mag
    taxonomic_profile          = CANONICAL_TABLES.out.taxonomic_profile
    taxonomic_profile_status   = CANONICAL_TABLES.out.taxonomic_profile_status
    cazyme_matrix    = CANONICAL_TABLES.out.cazyme_matrix
    cazyme_presence_absence = CANONICAL_TABLES.out.cazyme_presence_absence
    sulfatase = CANONICAL_TABLES.out.sulfatase
    sulfatase_matrix = CANONICAL_TABLES.out.sulfatase_matrix
    sulfatase_presence_absence = CANONICAL_TABLES.out.sulfatase_presence_absence
    sulfatase_family_matrix = CANONICAL_TABLES.out.sulfatase_family_matrix
    sulfatase_family_presence_absence = CANONICAL_TABLES.out.sulfatase_family_presence_absence
    cgc_gene         = CANONICAL_TABLES.out.cgc_gene
    proteome         = CANONICAL_TABLES.out.proteome
    proteome_profile = CANONICAL_TABLES.out.proteome_profile
    ssu_heterogeneity = CANONICAL_TABLES.out.ssu_heterogeneity
    cazyme_matrix_resolved = CANONICAL_TABLES.out.cazyme_matrix_resolved
    cazyme_presence_absence_resolved = CANONICAL_TABLES.out.cazyme_presence_absence_resolved
    cgc_annotation_matrix = CANONICAL_TABLES.out.cgc_annotation_matrix
    cgc_summary_matrix = CANONICAL_TABLES.out.cgc_summary_matrix
    substrate_matrix = CANONICAL_TABLES.out.substrate_matrix
    taxonomy         = CANONICAL_TABLES.out.taxonomy
    genome           = CANONICAL_TABLES.out.genome
    qc                   = CANONICAL_TABLES.out.qc
    mash_table           = CANONICAL_TABLES.out.mash_table
    fastani_table        = CANONICAL_TABLES.out.fastani_table
    comparative_summary  = CANONICAL_TABLES.out.comparative_summary
    all                  = CANONICAL_TABLES.out.all
    genome_ids       = CANONICAL_TABLES.out.genome_ids
    validation       = CANONICAL_TABLES.out.validation
    id_manifest      = ch_id_manifest
    versions         = ch_versions
}
