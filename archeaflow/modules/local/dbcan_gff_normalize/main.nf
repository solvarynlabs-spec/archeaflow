//
// DBCAN_GFF_NORMALIZE — reconcile Prodigal's two gene identifiers before dbCAN.
//
// WHY THIS MODULE EXISTS (do not remove it as redundant).
//
// Prodigal emits two different identifiers for the same gene:
//
//     .faa header    <seqid>_<n>              >NC_013922.1_1
//     .gff ID=       <contig_ordinal>_<n>     ID=1_1
//
// dbCAN's CGC-Finder attaches CAZyme annotations — which it computes from the
// .faa — onto features in the GFF, matching by protein ID. When the two forms
// disagree that join yields nothing, and the failure is entirely silent:
// dbCAN exits 0, every other output file is populated, and cgc_standard_out.tsv
// comes back header-only, which downstream reads as "this genome has no gene
// clusters" rather than "the identifiers did not match".
//
// Measured on the 2026-08-18 run, which predates this module:
//     cgc.gff              4317 CDS features, 0 typed CAZyme
//     total_cgc_info.tsv   1297 signature genes — 508 STP, 456 TC,
//                          201 Peptidase, 90 TF, 42 Sulfatase, 0 CAZyme
//     cgc_standard_out.tsv header only, all five genomes
//
// The other signature types are unaffected because DIAMOND and HMMER key on
// the .faa protein ID directly. Only the GFF-mediated CAZyme path needs the
// join, which is why the symptom is "everything works except CGCs".
//
// Confirmed by controlled experiment in the dbCAN 5.1.2 container, one
// variable changed:
//     raw Prodigal GFF   ->  0 CAZyme features in cgc.gff,  0 CGCs
//     ID-corrected GFF   -> 32 CAZyme features in cgc.gff, 13 CGCs
//
// The normalizer does not merely substitute strings: it builds the mapping
// from the .faa headers themselves and asserts that FAA and GFF describe the
// same protein set in both directions, refusing to write on any mismatch. That
// assertion is the point — a partially translated GFF would reproduce the same
// silent failure on a subset of genes, which is harder to notice than the
// whole-file version.
//
// TWO CORRECTIONS APPLIED AFTER ITS FIRST REAL EXECUTION:
//
// 1. `python` -> `python3`. The module declares conda but no container, so
//    under `-profile real,docker` it runs on the HOST, where `python` may not
//    exist even though `python3` does. First run failed with exit 127,
//    "python: command not found".
//
//    No container is declared, deliberately. The script uses only the standard
//    library, so a container would add a pull and an image to maintain for no
//    isolation benefit. `python3` is the portable spelling and is what every
//    supported environment provides.
//
// 2. `${projectDir}/bin/normalizers/...` -> bare script name on PATH.
//    Nextflow adds `bin/` to a task's PATH but NOT its subdirectories, so a
//    script under `bin/normalizers/` is staged yet not callable by name; and
//    `${projectDir}` is not mounted inside a container or reachable on a
//    remote executor. The script therefore lives at `bin/` top level. This is
//    the same constraint that `bin/archeaflow_build.py` exists to satisfy for
//    the builders.
//
process DBCAN_GFF_NORMALIZE {

    tag "$meta.id"
    label 'process_low'

    conda "${moduleDir}/environment.yml"

    input:
    tuple val(meta), path(faa), path(gff)

    output:
    tuple val(meta), path("${meta.id}.dbcan.gff"), emit: gff
    path "versions.yml", emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def prefix = task.ext.prefix ?: "${meta.id}"

    """
    normalize_dbcan_gff.py \\
        ${faa} \\
        ${gff} \\
        ${prefix}.dbcan.gff

    # The normalizer prints "IDENTITY CONTRACT : PASS" with the FAA and GFF
    # counts it reconciled. Confirm the file it claimed to write exists and is
    # non-empty: an empty normalized GFF would send dbCAN an annotation-free
    # file and reproduce exactly the silent CGC failure this module prevents.
    if [ ! -s "${prefix}.dbcan.gff" ]; then
        echo "ERROR: ${prefix}.dbcan.gff is missing or empty after normalization." >&2
        echo "  dbCAN would receive an annotation-free GFF and silently emit" >&2
        echo "  a header-only cgc_standard_out.tsv, which downstream reads as" >&2
        echo "  'this genome has no gene clusters'." >&2
        exit 1
    fi

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: \$(python3 --version 2>&1 | sed 's/^Python //')
    END_VERSIONS
    """

    stub:
    def prefix = task.ext.prefix ?: "${meta.id}"

    """
    touch ${prefix}.dbcan.gff

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: "3.12"
    END_VERSIONS
    """
}
