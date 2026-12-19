//
// dbCAN — CAZyme annotation, CGC identification and substrate prediction.
//
// CLI CORRECTED FOR 5.1.2 (G1). Read this before changing the command.
//
// The previous invocation used dbCAN 4.x's positional interface:
//
//     run_dbcan <faa> protein -c <gff> --cgc_substrate \
//         --out_dir <dir> --db_dir <db> --dbcan_thread N --hmm_cpu N ...
//
// dbCAN 5.x replaced this with a click SUBCOMMAND interface. Every one of
// those flags is gone: there is no `--cgc_substrate`, no `--out_dir`, no
// `--dbcan_thread` / `--hmm_cpu` / `--dia_cpu` / `--tf_cpu` / `--stp_cpu`,
// and the input is no longer positional. The old command could not have
// run under the pinned version.
//
// HOW THE INTERFACE BELOW WAS ESTABLISHED (not guessed):
// the dbCAN source tree was obtained and its own CLI was executed to print
// its own help -- `run_dbcan --help` and `run_dbcan easy_substrate --help`
// -- rather than the options being read off the source by eye. See
// docs/RELEASES/ARCHAEAFLOW4_CORE_DATABASE_VALIDATION.md for the captured
// output.
//
// `easy_substrate` is the subcommand matching this module's intent
// (CAZyme annotation -> GFF processing -> CGC identification -> substrate
// prediction, in one step). Its four required flags are `--mode`,
// `--input_raw_data`, `--output_dir` and `--db_dir`.
//
// IDENTITY (the question that mattered most):
// `--mode protein` with `--input_gff` makes dbCAN consume ArcheaFlow's
// EXISTING Prodigal proteins and GFF rather than calling genes itself.
// Its help states `--input_gff` is *required* when `--mode=protein`. This
// preserves the genome -> gene -> protein chain: dbCAN annotates the
// proteins Prodigal already named, so `protein_id` in the CAZyme output is
// Prodigal's, not one dbCAN invented. If dbCAN did its own gene calling,
// the CAZyme table could not be joined back to the gene table.
//
// `--gff_type prodigal` names the GFF dialect. dbCAN's help gives
// `prodigal` and `NCBI_prok` as examples and defaults to `prodigal` only
// when `--mode != protein`, so in protein mode it is passed explicitly.
//
// OUTPUT FILENAMES ALSO CHANGED: 5.x writes `overview.tsv`, not
// `overview.txt` (dbcan/constants/base_constants.py: OVERVIEW_FILE).
// The output declaration and the parsers were both keyed to the 4.x
// name and would have found nothing even had the command run.
//
process DBCAN {
    tag "$meta.id"
    label 'process_dbcan'

    conda "${moduleDir}/environment.yml"
    container "${ (workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer') && !task.ext.singularity_pull_docker_container ?
        'docker://quay.io/biocontainers/dbcan@sha256:7fc07c0070d36904bee7aac9ac7c25d8b77ae366623a97bcfc0ae0eb4c6f1cf4' :
        'quay.io/biocontainers/dbcan@sha256:7fc07c0070d36904bee7aac9ac7c25d8b77ae366623a97bcfc0ae0eb4c6f1cf4' }"

    input:
    tuple val(meta), path(faa), path(gff)
    path db

    output:
    tuple val(meta), path("${meta.id}/overview.tsv")             , emit: overview
    tuple val(meta), path("${meta.id}/cgc_standard_out.tsv")     , emit: cgc, optional: true
    tuple val(meta), path("${meta.id}/substrate_prediction.tsv") , emit: substrate, optional: true
    // OBSERVED filename, and it differs from the source tree's constant.
    // dbCAN master declares SULFATLAS_DIAMOND_OUTPUT = "diamond.out.sulfatase";
    // the RELEASED 5.1.2 actually writes "diamond.out.sulfatlas" (confirmed in
    // a real run). Both are matched, because the released behaviour is what
    // matters here and the name evidently changed between the two.
    tuple val(meta), path("${meta.id}/diamond.out.sulfat*")      , emit: sulfatase, optional: true
    tuple val(meta), path("${meta.id}/total_cgc_info.tsv")       , emit: cgc_signatures, optional: true
    tuple val(meta), path("${meta.id}")                          , emit: results
    path "versions.yml"                                           , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args = task.ext.args ?: ''
    """
    # DATABASE PREFLIGHT — two tiers, both established by OBSERVED dbCAN
    # behaviour rather than assumption.
    #
    # TIER 1 (step 1: CAZyme annotation). Missing these does NOT crash dbCAN.
    # dbcan/core.py::run_dbCAN_CAZyme_annotation wraps each search in
    # try/except, logs an ERROR, writes an EMPTY result file and CONTINUES:
    #
    #     ERROR - DIAMOND CAZy failed: Database file not found: .../CAZy.dmnd
    #     WARNING - No annotation results found. Creating empty overview.
    #     Empty overview saved to: .../overview.tsv
    #
    # So an absent step-1 database produces a perfectly well-formed EMPTY
    # overview.tsv. Downstream that is indistinguishable from "this genome
    # genuinely has no CAZymes" -- a wrong biological result reported as a
    # success. This check is the only thing standing between a
    # misconfigured database and a silently empty CAZyme table.
    #
    # TIER 2 (step 2: CGC preprocessing). Missing these DO crash dbCAN, with
    # a FileNotFoundError from dbcan/annotation/diamond.py -- observed for
    # TCDB.dmnd. Checked here so the failure names the missing file up front
    # instead of after step 1 has already run.
    missing=""
    for component in dbCAN.hmm dbCAN-sub.hmm CAZy.dmnd TCDB.dmnd STP.hmm sulfatlas_db.dmnd peptidase_db.dmnd; do
        if [ ! -s "${db}/\$component" ]; then
            missing="\$missing \$component"
        fi
    done
    if [ -n "\$missing" ]; then
        echo "ERROR: dbCAN database is incomplete in ${db}" >&2
        echo "  missing or empty:\$missing" >&2
        echo "" >&2
        echo "  This check exists because dbCAN does NOT fail loudly on a" >&2
        echo "  missing step-1 database: it logs an error, writes an EMPTY" >&2
        echo "  overview.tsv and continues, which downstream reads as 'this" >&2
        echo "  genome has no CAZymes' rather than 'the database was absent'." >&2
        echo "" >&2
        echo "  Prepare the database with: run_dbcan database --db_dir ${db}" >&2
        exit 1
    fi

    # TIER 3 (step 4: substrate prediction) — WARN only. These are needed for
    # substrate calls; without them the CAZyme annotation itself is still
    # valid, so this does not block the run.
    for component in PUL.dmnd dbCAN-PUL.xlsx fam-substrate-mapping.tsv; do
        if [ ! -s "${db}/\$component" ]; then
            echo "WARNING: \$component absent from ${db}; substrate prediction" >&2
            echo "  (easy_substrate step 4) will not produce results." >&2
        fi
    done

    run_dbcan easy_substrate \\
        $args \\
        --mode protein \\
        --input_raw_data $faa \\
        --input_gff $gff \\
        --gff_type prodigal \\
        --output_dir ${meta.id} \\
        --db_dir $db \\
        --threads $task.cpus

    # Distinguish "dbCAN failed" from "this genome genuinely has no CAZymes".
    # These are different results and must not share an outcome:
    #   - overview.tsv ABSENT  -> dbCAN did not complete. Hard failure.
    #   - overview.tsv present but with no data rows -> a real biological
    #     answer for a small or CAZyme-poor genome. Reported, not failed.
    # An earlier version of this check used `[ ! -s ]`, which would have
    # failed the task for a legitimate zero-hit genome. It does not now.
    if [ ! -f "${meta.id}/overview.tsv" ]; then
        echo "ERROR: dbCAN did not produce ${meta.id}/overview.tsv." >&2
        echo "  This is a tool failure, not a 'no CAZymes' result: dbCAN writes" >&2
        echo "  this file whenever it completes. Check the task log for the" >&2
        echo "  dbCAN-sub / pyHMMER stage in particular." >&2
        exit 1
    fi

    if [ "\$( wc -l < "${meta.id}/overview.tsv" )" -le 1 ]; then
        echo "NOTE: ${meta.id}/overview.tsv contains no annotation rows." >&2
        echo "  This is a valid biological result (no CAZyme passed the" >&2
        echo "  thresholds), not an error. Downstream builders record zero" >&2
        echo "  CAZymes for this genome rather than treating it as missing." >&2
    fi

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        dbcan: \$( run_dbcan version 2>&1 | sed -n 's/.*dbCAN version: *//p' | head -n1 )
    END_VERSIONS
    """

    stub:
    """
    mkdir -p ${meta.id}
    touch ${meta.id}/overview.tsv
    touch ${meta.id}/cgc_standard_out.tsv
    touch ${meta.id}/substrate_prediction.tsv

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        dbcan: 5.1.2
    END_VERSIONS
    """
}
