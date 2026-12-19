//
// ArcheaFlow — MAG assembly feedback (Stage 2H)
//

// Turns VALIDATED MAG handoffs back into functional-analysis inputs.
//
// Takes the adapter consumer's `normalized` tuples for `.mag` handoffs plus
// the planner's `funcscan_from_mag` decisions, and emits ONE
// `[ val(meta), path(fasta) ]` row PER RECOVERED BIN, so each MAG is its own
// genome-resolved functional-analysis unit.
//
// meta carries five fields:
//
//   id               = mag_id   (the bin's identity)
//   sample_id        = mag_id   (the bin is its own "sample" downstream, so
//                                FUNCScan screens each bin independently)
//   genome_id        = mag_id   (canonical annotation identity)
//   source_sample_id = the assembly sample the bin was recovered from
//                      (provenance; the fail-closed gate compares against the
//                      planner's sample-scoped decisions with THIS field)
//   dispatch_scope   = 'mag'    (explicit namespace for the MAG-derived
//                                FUNCScan run ID, disjoint from the initial
//                                funcscan- namespace)
//
// FAIL-CLOSED RULES (all loud, never silent omission):
//
//   1. A handoff whose manifest sample is not planned (or planned empty) is
//      an unplanned synthesis attempt -> the task fails.
//   2. A planned sample with no valid handoff fails the gate below: a
//      missing channel item must never read as "nothing to do".
//   3. A sample with BOTH an original FASTA and a MAG-derived assembly
//      fails the gate: duplicate functional analyses are refused.
//   4. Every declared bin travels as its OWN contigs FASTA. No bin is
//      silently dropped, renamed, or merged into a community assembly.
//
// Identity is read from the handoff's run_manifest.yml (mag_id + fasta) and
// cross-checked against the envelope-derived identity file; nothing is
// inferred from filenames and no path is constructed outside the staged
// handoff dir.
//

process MAG_FEEDBACK {

    tag "${handoff_dir}"
    label 'process_single'

    input:
    tuple path(identity_file), path(handoff_dir)
    val(planned_json)
    val(existing_json)

    output:
    tuple path("feedback_identity.tsv"), path("contigs/*.contigs.fa"), emit: feedback, optional: true

    when:
    task.ext.when == null || task.ext.when

    script:
    """
    python3 - <<'PY'
import json, os, re, shutil, sys, yaml

def fail(message):
    sys.stderr.write(f"MAG_ASSEMBLY_FEEDBACK: {message}\\n")
    sys.exit(1)

try:
    planned = json.loads('${planned_json}')
except ValueError as exc:
    fail(f"planned MAG-derived map is not valid JSON: {exc}")
if not isinstance(planned, dict):
    fail("planned MAG-derived map is not a mapping")
try:
    existing = json.loads('${existing_json}')
except ValueError as exc:
    fail(f"existing-FASTA id list is not valid JSON: {exc}")
if not isinstance(existing, list):
    fail("existing-FASTA id list is not a list")

handoff = "${handoff_dir}"
manifest_path = os.path.join(handoff, "run_manifest.yml")
try:
    with open(manifest_path, encoding="utf-8") as fh:
        manifest = yaml.safe_load(fh)
except (OSError, yaml.YAMLError) as exc:
    fail(f"cannot parse {manifest_path}: {exc}")
if not isinstance(manifest, dict):
    fail(f"{manifest_path} is not a mapping")
if manifest.get("pipeline") != "nf-core/mag":
    fail(f"handoff is not an nf-core/mag handoff: {manifest_path}")
if manifest.get("manifest_version") != "1.1":
    fail(f"handoff manifest is not v1.1: {manifest_path}")
samples = manifest.get("samples")
if not isinstance(samples, list) or len(samples) != 1:
    fail(f"handoff must declare exactly one sample: {manifest_path}")
sample_id = samples[0].get("sample_id") if isinstance(samples[0], dict) else None
if not isinstance(sample_id, str) or not sample_id.strip():
    fail(f"handoff declares no sample_id: {manifest_path}")
sample_id = sample_id.strip()

# Identity cross-check against the envelope-derived identity file.
try:
    with open("${identity_file}", encoding="utf-8") as fh:
        claimed = [line.split("\\t")[0].strip() for line in fh if line.strip()]
except OSError as exc:
    fail(f"cannot read ${identity_file}: {exc}")
if sample_id not in claimed:
    fail(f"manifest sample {sample_id!r} contradicts identity file ${identity_file} {claimed!r}")

caps = planned.get(sample_id)
if not isinstance(caps, list) or not caps:
    if sample_id in existing:
        # Covered sample: the original FASTA stays the single
        # authoritative functional-analysis input and the bins still
        # register in mag_table. Skipping is LOUD (stderr WARNING),
        # never a silent duplicate or a silent omission.
        sys.stderr.write(
            f"MAG_ASSEMBLY_FEEDBACK: WARNING: skipping MAG-derived "
            f"feedback for {sample_id!r}: original FASTA is "
            f"authoritative; bins still register in mag_table.\\n")
        sys.exit(0)
    fail(f"no MAG-derived functional analysis planned for {sample_id!r}; "
         f"refusing unplanned synthesis (planned map keys: {sorted(planned)!r})")

# Each declared bin becomes its OWN functional-analysis unit. A handoff with
# no bins is a loud failure: the planner expected MAG-derived analysis for
# this sample, so an empty bin set must never read as "nothing to do".
mags = manifest.get("mags")
if not isinstance(mags, list) or not mags:
    fail(f"validated handoff declares no MAG bins: {manifest_path}")

root = os.path.realpath(handoff)
mag_re = re.compile(r"[A-Za-z0-9_.-]+\\Z")
rows = []
seen = set()
for entry in mags:
    if not isinstance(entry, dict):
        fail(f"handoff mags entry is not a mapping: {entry!r}")
    mag_id = entry.get("mag_id")
    if not isinstance(mag_id, str) or not mag_id.strip():
        fail(f"handoff mags entry declares no mag_id: {entry!r}")
    mag_id = mag_id.strip()
    if mag_re.match(mag_id) is None:
        fail(f"handoff mag_id {mag_id!r} carries characters outside [A-Za-z0-9_.-]; "
             f"refusing to use it as a filename component or identity")
    if mag_id in seen:
        fail(f"handoff declares duplicate mag_id {mag_id!r}; refusing ambiguous identity")
    seen.add(mag_id)
    entry_sample = entry.get("sample_id")
    if entry_sample != sample_id:
        fail(f"handoff mag {mag_id!r} declares sample {entry_sample!r}, "
             f"expected {sample_id!r}")
    rel = entry.get("fasta")
    if not isinstance(rel, str) or not rel.strip():
        fail(f"handoff mag {mag_id!r} declares no fasta path")
    bin_path = os.path.realpath(os.path.join(handoff, rel))
    if bin_path != root and not bin_path.startswith(root + os.sep):
        fail(f"handoff mag {mag_id!r} fasta {rel!r} resolves outside the handoff directory")
    if not os.path.isfile(bin_path):
        fail(f"handoff mag {mag_id!r} fasta does not exist: {rel!r}")
    if os.path.getsize(bin_path) == 0:
        fail(f"handoff mag {mag_id!r} fasta is empty: {rel!r}")
    out_name = f"{mag_id}.contigs.fa"
    os.makedirs("contigs", exist_ok=True)
    shutil.copyfile(bin_path, os.path.join("contigs", out_name))
    rows.append((mag_id, sample_id, out_name))

with open("feedback_identity.tsv", "w", encoding="utf-8") as fh:
    fh.write("mag_id\\tsample_id\\tcontigs\\n")
    for mag_id, samp, out_name in rows:
        fh.write(f"{mag_id}\\t{samp}\\t{out_name}\\n")
PY
    """
}

process MAG_FEEDBACK_GATE {

    // Planned-vs-observed validation as a real task (not an operator
    // chain): each take is ONE list value, paired positionally by the
    // process invocation — no combine() tuple-merging involved. The lists
    // are written as JSON files and validated by bin/mag_feedback_gate.py;
    // no sample_id is interpolated into a shell string here.
    //
    //   missing planned sample  -> error (never a silent omission)
    //   MAG row duplicating an original FASTA row -> error (never a
    //     silent duplicate analysis)
    //   duplicate mag_id across source samples -> error (never an
    //     ambiguous downstream identity)
    //
    // Observed is the SOURCE SAMPLE of every emitted MAG row (not the
    // per-bin identity): the planner's decisions are sample-scoped. Bin IDs
    // are the downstream meta.id values and must be globally unique.

    input:
    val(planned)
    val(observed)
    val(existing)
    val(bin_ids)

    output:
    path "gate.txt", emit: gate

    when:
    task.ext.when == null || task.ext.when

    script:
    def planned_json = groovy.json.JsonOutput.toJson((planned as List).collect { it as String })
    def observed_json = groovy.json.JsonOutput.toJson((observed as List).collect { it as String })
    def existing_json = groovy.json.JsonOutput.toJson((existing as List).collect { it as String })
    def bin_ids_json = groovy.json.JsonOutput.toJson((bin_ids as List).collect { it as String })
    """
    cat > planned.json <<'JSON'
    ${planned_json}
JSON
    cat > observed.json <<'JSON'
    ${observed_json}
JSON
    cat > existing.json <<'JSON'
    ${existing_json}
JSON
    cat > bin_ids.json <<'JSON'
    ${bin_ids_json}
JSON
    python3 "${projectDir}/bin/mag_feedback_gate.py" \\
        --planned planned.json \\
        --observed observed.json \\
        --existing existing.json \\
        --bin-ids bin_ids.json \\
        --gate gate.txt
    """
}

workflow MAG_ASSEMBLY_FEEDBACK {

    take:

    ch_mag_handoffs  // channel: [ path(identity), path(handoff_dir) ] from ADAPTER_RESULT_CONSUMER.out.normalized
    ch_mag_plan      // channel: [ val(sample_id), val(capabilities) ] planner funcscan_from_mag
    ch_existing_ids  // value channel: collected sample_ids already covered by original FASTAs

    main:

    ch_mag_only = ch_mag_handoffs
        .flatMap { identity_file, handoff_dirs ->
            def dirs = (handoff_dirs instanceof List) ? handoff_dirs : [handoff_dirs]
            dirs.findAll { it.name.endsWith('.mag') }
                .collect { handoff_dir -> tuple(identity_file, handoff_dir) }
        }

    // NOTE: built with reduce(), not collect(): collect() on a channel of
    // tuples yields the tuple contents on this Nextflow version, while
    // reduce() receives each tuple intact. Verified empirically (Oct-09).
    ch_planned_json = ch_mag_plan
        .filter { sample_id, caps -> !((caps as List).isEmpty()) }
        .map { sample_id, caps ->
            // The plan map travels as interpolated JSON inside the task
            // script: sample_ids outside this charset would break that
            // quoting. Fail here with a name, not a traceback there.
            if (!(sample_id ==~ /^[A-Za-z0-9_.\-]+$/)) {
                error "MAG_ASSEMBLY_FEEDBACK: planned sample_id '${sample_id}' carries characters " +
                      "outside [A-Za-z0-9_.-]; refusing to interpolate it into the feedback task."
            }
            [ sample_id, (caps as List) ]
        }
        .reduce([:]) { acc, pair -> acc + [(pair[0]): pair[1]] }
        .map { planned -> groovy.json.JsonOutput.toJson(planned) }

    MAG_FEEDBACK(
        ch_mag_only,
        ch_planned_json,
        // ifEmpty: an empty collect emits nothing on this Nextflow
        // version, which would starve the task; the guard below still
        // vets every id that does arrive.
        ch_existing_ids.ifEmpty([])
            .map { ids ->
                // Same interpolation guard as the plan map: the list
                // travels as JSON inside the task script.
                (ids as List).each { s ->
                    if (!((s as String) ==~ /^[A-Za-z0-9_.\-]+$/)) {
                        error "MAG_ASSEMBLY_FEEDBACK: existing sample_id '${s}' carries characters " +
                              "outside [A-Za-z0-9_.-]; refusing to interpolate it into the feedback task."
                    }
                }
                groovy.json.JsonOutput.toJson((ids as List).collect { it as String })
            }
    )

    // MAG_FEEDBACK emits the whole bin set as ONE element whose second slot
    // is a LIST of contigs FASTAs (tuple+glob semantics: no fan-out). The
    // identity TSV is the authoritative mag_id -> (source sample, contigs
    // file) map, so fan out ONE row per bin by reading it — never by
    // inferring identity from the FASTA filename.
    ch_feedback_rows = MAG_FEEDBACK.out.feedback
        .flatMap { identity_file, contigs_list ->
            def contigs = (contigs_list instanceof List) ? contigs_list : [contigs_list]
            def by_name = contigs.collectEntries { f -> [ (f.name): f ] }
            def rows = []
            identity_file.splitCsv(header: true, sep: '\t').each { rec ->
                def mag_id    = rec.mag_id?.trim()
                def sample_id = rec.sample_id?.trim()
                def fname     = rec.contigs?.trim()
                if (!mag_id || !sample_id || !fname) {
                    error "MAG_ASSEMBLY_FEEDBACK: incomplete feedback identity row in ${identity_file.name}: ${rec}"
                }
                if (!(mag_id ==~ /^[A-Za-z0-9_.\-]+$/)) {
                    error "MAG_ASSEMBLY_FEEDBACK: emitted mag_id '${mag_id}' carries characters " +
                          "outside [A-Za-z0-9_.-]; refusing to use it as an identity."
                }
                def fasta = by_name[fname]
                if (fasta == null) {
                    error "MAG_ASSEMBLY_FEEDBACK: identity row names '${fname}' but no such contigs FASTA " +
                          "was emitted alongside ${identity_file.name}"
                }
                // The bin is its own unit downstream (id = sample_id =
                // genome_id = mag_id); the source sample rides alongside
                // for the sample-scoped gate, and dispatch_scope namespaces
                // the MAG-derived FUNCScan run ID.
                rows << tuple([ id: mag_id, sample_id: mag_id, genome_id: mag_id,
                                source_sample_id: sample_id, dispatch_scope: 'mag' ], fasta)
            }
            if (rows.isEmpty()) {
                error "MAG_ASSEMBLY_FEEDBACK: feedback identity file ${identity_file.name} declared no MAG rows"
            }
            rows
        }

    // Fail-closed gate as a real task (MAG_FEEDBACK_GATE): each take is ONE
    // list value paired positionally — no combine() tuple-merging. NOTE the
    // trailing .ifEmpty([]): collect() on an EMPTY channel emits nothing on
    // this Nextflow version, which would starve the gate into a silent
    // success — the exact failure this gate exists to prevent. The gated
    // feedback below combines rows with the single gate file (the standard
    // tuple-plus-singleton pattern), forcing evaluation before anything
    // downstream can consume a row.
    MAG_FEEDBACK_GATE(
        ch_mag_plan
            .filter { sample_id, caps -> !((caps as List).isEmpty()) }
            .map { sample_id, caps -> sample_id }
            .collect().ifEmpty([]),
        ch_feedback_rows
            .map { meta, fasta -> meta.source_sample_id }
            .unique()
            .collect().ifEmpty([]),
        ch_existing_ids.ifEmpty([]),
        ch_feedback_rows
            .map { meta, fasta -> meta.id }
            .collect().ifEmpty([])
    )

    ch_feedback_gated = ch_feedback_rows
        .combine(MAG_FEEDBACK_GATE.out.gate)
        .map { meta, fasta, gate -> tuple(meta, fasta) }

    emit:

    feedback = ch_feedback_gated  // channel: [ val(meta), path(fasta) ] one row per MAG bin
}
