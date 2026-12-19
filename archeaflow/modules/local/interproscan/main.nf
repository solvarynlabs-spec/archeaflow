//
// InterProScan 5.x — protein domain/family annotation.
//
// DATABASE WIRING (was a confirmed bug; now fixed — read this before
// changing the container or the `db` handling).
//
// The defect: `db` was declared as a required input and Nextflow staged
// it, but the `script:` block never referenced it. InterProScan ran
// against whatever data directory it found on its own, so the pipeline
// silently produced annotations from an unknown database while reporting
// success. That is worse than failing — the output looks valid.
//
// Why there is no `--data-dir` flag to add. InterProScan 5.x resolves its
// data directory from a fixed location relative to the installation, not
// from a CLI argument. (`--datadir` belongs to InterProScan 6, which is a
// separate Nextflow-native pipeline, `nextflow run ebi-pf-team/interproscan6`;
// most InterProScan CLI documentation currently online describes v6 and
// does NOT apply to the v5.x `interproscan.sh` this module calls.) So the
// database cannot be passed as an argument the way GTDB-Tk's, Kraken2's,
// dbCAN's and eggNOG-mapper's are in this pipeline's other modules.
//
// The fix: bind-mount the staged database over the container's data
// directory (`containerOptions`, set in conf/modules.config). The
// directory InterProScan reads then IS the directory this pipeline
// configured, by construction rather than by hope — which is the property
// the audit required ("the tool must actually consume the database").
//
// Consequence, deliberate: this module now REQUIRES a container engine.
// Under `-profile conda` there is no mount, so the data directory would
// again be whatever the conda package shipped — the exact silent-wrong-
// database condition being fixed. The script detects that and fails with
// an explanatory error instead of producing unverifiable annotations.
// This is a real restriction on the conda profile, documented in
// docs/usage.md and docs/DATABASE_SETUP.md.
//
// The pinned version is unchanged (5.78_109.0). The database release MUST
// match the binary release — InterProScan's data is version-locked.
//
process INTERPROSCAN {
    tag "$meta.id"
    label 'process_high'

    // NO conda directive, and that is not an oversight: line 28 above records
    // that this module REQUIRES a container engine, because the staged database
    // is bind-mounted over the container's own data directory. A conda
    // environment cannot provide that.
    //
    // The declaration also broke `-profile conda` outright. Nextflow resolves
    // every declared environment eagerly, before any process runs and
    // regardless of --skip_interproscan, so one unsatisfiable spec failed the
    // whole run. And it is unsatisfiable here: bioconda publishes no osx-64
    // build of interproscan at all (verified 2026-08-29), so this environment
    // could never have been created on macOS.
    container "${ (workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer') && !task.ext.singularity_pull_docker_container ?
        // Singularity pulls the same OFFICIAL image, not a biocontainer: the
        // depot tag interproscan:5.78-109.0--hdfd78af_0 does not exist (404,
        // verified 2026-08-29). The newest InterProScan biocontainer is
        // 5.59_91.0 — about twenty releases behind — and its tag uses an
        // underscore where this one uses a hyphen. The Singularity path would
        // therefore have failed on a cluster after everything else was staged.
        'docker://interpro/interproscan@sha256:dc58b7c147fbbf00c2dd4f5ced42121fc1e8841fcbc7cc2c484380248ff76d11' :
        'interpro/interproscan@sha256:dc58b7c147fbbf00c2dd4f5ced42121fc1e8841fcbc7cc2c484380248ff76d11' }"

    input:
    tuple val(meta), path(faa)
    path db

    output:
    tuple val(meta), path("*.interproscan.tsv") , emit: tsv
    tuple val(meta), path("*.interproscan.gff3"), emit: gff3, optional: true
    path "versions.yml"                          , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args     = task.ext.args ?: '--goterms --pathways'
    def prefix   = task.ext.prefix ?: "${meta.id}"
    def data_dir = task.ext.interproscan_data_dir ?: '/opt/interproscan/data'
    def engine   = workflow.containerEngine ?: 'none'
    """
    # --- database preflight -------------------------------------------------
    # Fail before annotating rather than after, and say exactly what is wrong.

    if [ "${engine}" = "none" ]; then
        echo "ERROR: INTERPROSCAN requires a container engine (-profile docker, singularity or apptainer)." >&2
        echo "  InterProScan 5.x has no CLI flag for its data directory; this pipeline" >&2
        echo "  supplies the configured database by bind-mounting it over ${data_dir}." >&2
        echo "  Without a container that mount cannot happen, and InterProScan would" >&2
        echo "  silently annotate against whatever data directory the conda package" >&2
        echo "  shipped -- the defect this check exists to prevent." >&2
        echo "  Use -profile docker / singularity / apptainer, or set --skip_annotation true." >&2
        exit 1
    fi

    if [ ! -d "${data_dir}" ] || [ -z "\$(ls -A '${data_dir}' 2>/dev/null)" ]; then
        echo "ERROR: InterProScan data directory ${data_dir} is missing or empty inside" >&2
        echo "  the container -- the bind-mount of --interproscan_db did not take effect." >&2
        echo "  Check containerOptions for INTERPROSCAN in conf/modules.config, and that" >&2
        echo "  --interproscan_db points at an unpacked interproscan-<version>-data tree." >&2
        exit 1
    fi

    # The staged copy and the mounted copy must be the same database. Comparing
    # entry listings catches the common misconfiguration where the mount did not
    # apply and the container's own bundled data is being read instead.
    staged_entries=\$( ls -A '${db}' | sort | md5sum | cut -d' ' -f1 )
    mounted_entries=\$( ls -A '${data_dir}' | sort | md5sum | cut -d' ' -f1 )
    if [ "\$staged_entries" != "\$mounted_entries" ]; then
        echo "ERROR: the InterProScan data directory in use (${data_dir}) does not match" >&2
        echo "  the database supplied via --interproscan_db (${db})." >&2
        echo "  InterProScan would annotate against a different database than this run" >&2
        echo "  declared. Refusing to continue." >&2
        echo "  supplied: \$( ls -A '${db}' | head -10 | tr '\\n' ' ' )" >&2
        echo "  in use  : \$( ls -A '${data_dir}' | head -10 | tr '\\n' ' ' )" >&2
        exit 1
    fi

    echo "InterProScan data directory verified: ${data_dir} matches ${db}" >&2

    # --- annotation ---------------------------------------------------------
    mkdir -p tmp_${prefix}

    interproscan.sh \\
        $args \\
        --input $faa \\
        --output-dir . \\
        --formats tsv,gff3 \\
        --cpu $task.cpus \\
        --tempdir tmp_${prefix}

    # No `|| true`: a failed rename means the expected output was not produced,
    # which is a real failure rather than something to swallow.
    mv \$(basename ${faa}).tsv  ${prefix}.interproscan.tsv
    mv \$(basename ${faa}).gff3 ${prefix}.interproscan.gff3

    rm -rf tmp_${prefix}

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        interproscan: \$( interproscan.sh --version 2>&1 | sed -n 's/.*InterProScan version \\([0-9.-]*\\).*/\\1/p' )
        interproscan_data: "\$( basename ${db} )"
    END_VERSIONS
    """

    stub:
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    touch ${prefix}.interproscan.tsv
    touch ${prefix}.interproscan.gff3

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        interproscan: "5.78-109.0"
    END_VERSIONS
    """
}
