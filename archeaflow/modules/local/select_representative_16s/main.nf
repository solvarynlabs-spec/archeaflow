process SELECT_REPRESENTATIVE_16S {
    tag "$meta.id"
    label 'process_single'

    conda "conda-forge::python=3.10"
    container "${ (workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer') && !task.ext.singularity_pull_docker_container ?
        'docker://quay.io/biocontainers/python@sha256:f6b44640f06e8265ebf5ce85ca12cea53af110c188d6b4acf5f59887c24abb8f' :
        'quay.io/biocontainers/python@sha256:f6b44640f06e8265ebf5ce85ca12cea53af110c188d6b4acf5f59887c24abb8f' }"

    input:
    tuple val(meta), path(fasta)

    output:
    tuple val(meta), path("*.16S.representative.fasta"), emit: representative
    tuple val(meta), path("*.16S.selection.tsv")       , emit: selection
    path "versions.yml", emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def prefix = task.ext.prefix ?: "${meta.id}"

    """
    python3 - <<'PYCODE'
    from pathlib import Path

    input_fasta = Path("${fasta}")
    output_fasta = Path("${prefix}.16S.representative.fasta")

    records = []
    name = None
    seq = []

    with input_fasta.open() as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue

            if line.startswith(">"):
                if name is not None:
                    records.append((name, "".join(seq)))
                name = line[1:]
                seq = []
            else:
                if name is None:
                    raise SystemExit(
                        "Malformed FASTA: sequence encountered before first header"
                    )
                seq.append(line)

    if name is not None:
        records.append((name, "".join(seq)))

    if not records:
        raise SystemExit(f"No FASTA records found in {input_fasta}")

    # Deterministic representative rule:
    #   1. longest sequence
    #   2. tied length -> lexicographically smallest sequence
    #   3. identical sequence -> lexicographically smallest header
    representative = min(
        records,
        key=lambda r: (-len(r[1]), r[1], r[0])
    )

    selected_name, selected_sequence = representative

    if not selected_sequence:
        raise SystemExit(
            f"Selected representative for {input_fasta} is empty"
        )

    with output_fasta.open("w") as out:
        out.write(f">{selected_name}\\n")
        for i in range(0, len(selected_sequence), 60):
            out.write(selected_sequence[i:i+60] + "\\n")

    # Record WHICH copy was selected and what it was chosen from. The
    # heterogeneity builder consumes this rather than re-deriving the rule:
    # two implementations of one rule is one rule too many.
    #
    # The header carries the source coordinates written by EXTRACT_16S, e.g.
    # "sample4_16S_3 NC_013923.1:373054-374524(-)", so the contig is recovered
    # from the header rather than inferred.
    selection_tsv = Path("${prefix}.16S.selection.tsv")
    header_parts = selected_name.split()
    locus = header_parts[1] if len(header_parts) > 1 else ""
    contig = locus.split(":")[0] if ":" in locus else ""

    with selection_tsv.open("w") as out:
        out.write("\\t".join([
            "sample_id", "representative_id", "representative_contig",
            "representative_locus", "representative_length",
            "copies_considered", "selection_rule",
        ]) + "\\n")
        out.write("\\t".join([
            "${prefix}", header_parts[0], contig, locus,
            str(len(selected_sequence)), str(len(records)),
            "longest;then_lexicographic_sequence;then_lexicographic_header",
        ]) + "\\n")

    print(
        f"[SELECT_REPRESENTATIVE_16S] {input_fasta.name}: "
        f"{len(records)} copies -> 1 representative; "
        f"selected={selected_name}; "
        f"length={len(selected_sequence)}",
    )
    PYCODE

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: \$(python3 --version | sed 's/Python //')
    END_VERSIONS
    """

    stub:
    """
    printf '>stub_16S_representative\\nACGT\\n' > ${meta.id}.16S.representative.fasta
    printf 'sample_id\\trepresentative_id\\trepresentative_contig\\trepresentative_locus\\trepresentative_length\\tcopies_considered\\tselection_rule\\n' > ${meta.id}.16S.selection.tsv

    printf '"%s":\n    python: "3.10"\n' "${task.process}" > versions.yml
    """
}
