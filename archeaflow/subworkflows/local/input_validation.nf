//
// ArcheaFlow — Input validation subworkflow
//
// Reads the samplesheet and turns it into the validated channel shapes the
// rest of the pipeline consumes. Two record types can be declared per row,
// additively alongside each other:
//
//   FASTA record   sample_id,fasta_path
//                  -> [ val(meta), path(fasta) ]  (the existing contract)
//
//   raw-reads record (MAG05, Stage 2E+)
//                  optional columns short_reads_1, short_reads_2, assembly
//                  -> [ val(meta), path(r1), path(r2), assembly ]  (NEW)
//
//   TaxProfiler metadata (Stage 2I)
//                  optional columns instrument_platform, run_accession,
//                  carried inside meta when supplied; the TaxProfiler
//                  request producer enforces whatever the dispatched
//                  capability requires.
//
// A row is a raw-reads record when it declares a short-read pair; assembly
// (optional) turns that pair into MAG05's raw_reads_plus_assembly mode. A
// row declaring only one mate, or an assembly without reads, is a structural
// error: single-end and long-read modes exist in the MAG05 contract but are
// not yet exposed through this samplesheet, so a partial declaration must
// never silently fall back to FASTA-only processing.
//
// The FASTA record contract is unchanged: sample_id,fasta_path rows behave
// exactly as before this subworkflow gained the reads columns.
//
// What this does NOT do: any biological or QC judgement about the genome
// itself (that's genome_qc's job) — this only checks the samplesheet is
// well-formed and every referenced file exists.
//

workflow INPUT_VALIDATION {

    take:
    samplesheet   // channel: already Channel.fromPath(...)-wrapped by
                  // PIPELINE_INITIALISATION (utils_archeaflow_pipeline.nf),
                  // including its checkIfExists:true — NOT a raw path/string.
                  // Do not re-wrap with Channel.fromPath() here (that was a
                  // real bug: passing an existing channel to Channel.fromPath
                  // fails with "Argument ... cannot be a channel object" —
                  // caught by an actual `nextflow run -stub-run`, not by
                  // reading the code). Call channel operators directly on it.

    main:
    ch_versions = Channel.empty()

    if (!samplesheet) {
        error "INPUT_VALIDATION: no samplesheet provided (--input was null/empty)."
    }

    ch_sheet = samplesheet
        .splitCsv(header: true)

    // Fail fast, with a clear message, on structural problems rather than
    // letting a malformed row surface later as an opaque Nextflow error
    // from deep inside some unrelated process. Each validated row becomes
    // a 5-tuple [ meta, fasta, r1, r2, assembly ] with nulls for the
    // record types the row does not declare; the records are split into
    // their dedicated channels below. Optional TaxProfiler metadata
    // (instrument_platform, run_accession) travels inside meta.
    ch_rows = ch_sheet
        .map { row -> validateSamplesheetRow(row) }

    // Duplicate sample_id check. Channels are lazy/streaming, so this
    // collects ids and checks once the whole sheet has been read rather
    // than gating each row individually.
    ch_sheet
        .map { row -> row.sample_id }
        .toList()
        .subscribe { ids ->
            def dups = ids.findAll { id -> ids.count(id) > 1 }.unique()
            if (dups) {
                error "INPUT_VALIDATION: duplicate sample_id(s) in samplesheet, " +
                      "identity must be unique across the run: ${dups}"
            }
        }

    // Basename-collision guard (v1.3.1). Nextflow stages every `path(...)`
    // input under its basename, and ADAPTER_DISPATCH rewrites request paths
    // by basename (see modules/local/adapter_dispatch/main.nf `_map_input`),
    // so two distinct files named e.g. `assembly.fna` in different
    // directories would resolve to one staged name and one could be silently
    // substituted for the other. This is the earliest check; the
    // ADAPTER_INTEGRATION subworkflow repeats it per request at the staging
    // boundary. Repeated references to the SAME physical file (including
    // symlink aliases and normalised paths) are allowed.
    ch_rows
        .toList()
        .subscribe { rows ->
            def collision = detectInputBasenameCollision(rows)
            if (collision) {
                error collision
            }
        }

    // FASTA records (existing channel, unchanged shape). Raw-reads rows that
    // carry no fasta_path contribute nothing here.
    ch_fasta = ch_rows
        .filter { row -> row[1] != null }
        .map     { row -> tuple(row[0], row[1]) }

    // Raw-reads records (NEW). Only complete pairs reach this channel; the
    // assembly member is a file path when the row declares one, else empty.
    ch_reads = ch_rows
        .filter { row -> row[2] != null }
        .map     { row -> tuple(row[0], row[2], row[3], row[4] ? row[4].toString() : '') }

    emit:
    fasta    = ch_fasta   // channel: [ val(meta), path(fasta) ]
    reads    = ch_reads   // channel: [ val(meta), path(r1), path(r2), val(assembly) ]
    versions = ch_versions
}

// ---------------------------------------------------------------------
// Row-level validation. Kept as a plain function (not a process) since
// this is structural/execution-plane validation, not data parsing —
// the parser layer (bin/parsers/) is a separate, deliberately distinct
// concern (section 9) that starts downstream of native tool output,
// not at samplesheet ingestion.
// ---------------------------------------------------------------------
def validateSamplesheetRow(row) {

    def required = ['sample_id']
    def missing  = required.findAll { col -> !row.containsKey(col) }
    if (missing) {
        error "INPUT_VALIDATION: samplesheet is missing required column(s): ${missing}. " +
              "Required: sample_id; optional: fasta_path, short_reads_1, short_reads_2, assembly, " +
              "instrument_platform, run_accession"
    }

    def sample_id = row.sample_id?.trim()
    if (!sample_id) {
        error "INPUT_VALIDATION: empty sample_id in samplesheet row: ${row}"
    }

    def fasta_path = row.fasta_path?.trim() ?: null
    def r1_path    = row.short_reads_1?.trim() ?: null
    def r2_path    = row.short_reads_2?.trim() ?: null
    def assembly   = row.assembly?.trim() ?: null

    // TaxProfiler (Stage 2I) optional per-row metadata. Accepted where
    // supplied and carried in meta verbatim; whether a dispatched
    // TaxProfiler request demands `instrument_platform` is the request
    // producer's decision, never a filename-based inference here.
    def instrument_platform = row.instrument_platform?.trim() ?: null
    def run_accession       = row.run_accession?.trim() ?: null

    // Structural reads pairing — fail before any file resolution so a
    // half-declared reads row becomes a clear message, never a silent
    // single-end FASTA fallback.
    def has_r1 = r1_path != null
    def has_r2 = r2_path != null
    if (has_r1 != has_r2) {
        error "INPUT_VALIDATION: sample '${sample_id}' declares " +
              "short_reads_${has_r1 ? 1 : 2} without its mate. " +
              "short_reads_1 and short_reads_2 must be provided together; " +
              "single-end and long-read modes are not supported by this samplesheet yet."
    }
    if (assembly != null && !has_r1) {
        error "INPUT_VALIDATION: sample '${sample_id}' provides 'assembly' without a " +
              "raw-read pair (short_reads_1 + short_reads_2)."
    }
    if (fasta_path == null && !has_r1) {
        error "INPUT_VALIDATION: sample '${sample_id}' has neither fasta_path nor a " +
              "raw-read pair (short_reads_1 + short_reads_2). " +
              "Every row must declare at least one record type."
    }

    def fasta = fasta_path != null ? file(fasta_path, checkIfExists: true) : null

    def r1 = r1_path != null ? file(r1_path, checkIfExists: true) : null
    def r2 = r2_path != null ? file(r2_path, checkIfExists: true) : null
    def assembly_file = assembly != null ? file(assembly, checkIfExists: true) : null

    // Stable identity model (architecture.md section 4): meta.id is the
    // single key every downstream subworkflow joins on. genome_id is set
    // equal to sample_id for now (1 genome : 1 sample in this pipeline) —
    // kept as a distinct key rather than silently reusing sample_id
    // everywhere, since assets/schemas/ (once written, section 24) will
    // need to document genome_id as its own canonical identifier. Identity
    // is explicit parent metadata, never parsed from filenames.
    def meta = [ id: sample_id, sample_id: sample_id, genome_id: sample_id ]
    if (instrument_platform) meta.instrument_platform = instrument_platform
    if (run_accession)       meta.run_accession       = run_accession

    return tuple(meta, fasta, r1, r2, assembly_file)
}

// ---------------------------------------------------------------------
// Basename-collision detection (v1.3.1)
//
// The staging contract is basename-keyed: ADAPTER_DISPATCH receives
// `path(input_files)` and Nextflow stages each file into the task work
// directory under `path.getName()`. Its embedded `_map_input` then rewrites
// every request value whose basename matches a staged copy. Two DISTINCT
// physical files that share a basename therefore collapse to one staged
// path, and the child silently sees the wrong input for at least one
// sample. There is no safe automatic rename: request identity, provenance
// and canonical rows all carry the declared sample/genome ids, not the
// staged filename, so renaming here would make the wire request lie.
//
// We fail instead, but only for a true collision:
//   * group references by basename (the staging key);
//   * within a group, group again by physical identity using
//     Files.isSameFile (follows symlinks, compares the underlying inode),
//     so the same file referenced twice, a symlink alias, or a normalised
//     equivalent path is NOT a collision;
//   * two or more identity groups under one basename is a collision and
//     names every affected sample, role and path.
//
// Missing files are handled earlier by `file(..., checkIfExists: true)`,
// so this function only sees resolvable paths. If identity cannot be
// established (race/removal), the reference is treated as distinct and the
// run fails loud rather than guessing.
// ---------------------------------------------------------------------
def detectInputBasenameCollision(rows) {
    def refsByBasename = [:]
    rows.each { row ->
        def meta = row[0]
        def sampleId = meta?.sample_id ?: meta?.id ?: 'unknown'
        [
            'fasta_path':    row[1],
            'short_reads_1': row[2],
            'short_reads_2': row[3],
            'assembly':      row[4],
        ].each { role, path ->
            if (path != null) {
                def basename = path.getName()
                if (!refsByBasename.containsKey(basename)) {
                    refsByBasename[basename] = []
                }
                refsByBasename[basename] << [sample_id: sampleId, role: role, path: path]
            }
        }
    }

    def collisions = []
    refsByBasename.each { basename, refs ->
        if (refs.size() < 2) return
        def groups = []
        refs.each { ref ->
            def group = groups.find { candidate -> inputValidationSamePhysicalFile(candidate[0].path, ref.path) }
            if (group != null) {
                group << ref
            } else {
                groups << [ref]
            }
        }
        if (groups.size() > 1) {
            collisions << [basename: basename, groups: groups]
        }
    }

    if (collisions) {
        def detail = collisions.collect { collision ->
            def sides = collision.groups.collect { group ->
                group.collect { ref -> "${ref.sample_id} (${ref.role}) ${ref.path}" }.join(' + ')
            }
            "basename '${collision.basename}' resolves to ${collision.groups.size()} " +
                "distinct files: " + sides.join('  vs  ')
        }
        return "INPUT_VALIDATION: input basename collision; distinct files would be " +
               "staged under the same name and one could be silently substituted. " +
               detail.join(' | ')
    }
    return null
}

def inputValidationSamePhysicalFile(a, b) {
    try {
        return java.nio.file.Files.isSameFile(
            java.nio.file.Paths.get(a.toString()),
            java.nio.file.Paths.get(b.toString())
        )
    } catch (Exception _ignored) {
        // A path that cannot be resolved is treated as a distinct file: the
        // collision is reported rather than silently assumed away.
        return false
    }
}
