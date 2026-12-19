process EXTRACT_16S {
    tag "${meta.id}"
    label 'process_single'

    conda "conda-forge::python=3.10"
    container "${ (workflow.containerEngine == 'singularity' || workflow.containerEngine == 'apptainer') && !task.ext.singularity_pull_docker_container ?
        'docker://quay.io/biocontainers/python@sha256:f6b44640f06e8265ebf5ce85ca12cea53af110c188d6b4acf5f59887c24abb8f' :
        'quay.io/biocontainers/python@sha256:f6b44640f06e8265ebf5ce85ca12cea53af110c188d6b4acf5f59887c24abb8f' }"

    input:
    tuple val(meta), path(fasta), path(gff)

    output:
    tuple val(meta), path("*.16S.fasta"), emit: fasta
    path "versions.yml"                 , emit: versions

    when:
    task.ext.when == null || task.ext.when

    script:
    def args   = task.ext.args   ?: ''
    def prefix = task.ext.prefix ?: "${meta.id}"
    """
    cat <<'PYCODE' > extract_16s.py
    #!/usr/bin/env python3
    "Extract 16S rRNA sequences from a genome FASTA using BARRNAP GFF3 coordinates."

    import argparse
    import sys

    WRAP = 60

    COMPLEMENT = {
        "A": "T", "C": "G", "G": "C", "T": "A", "U": "A",
        "R": "Y", "Y": "R", "S": "S", "W": "W", "K": "M", "M": "K",
        "B": "V", "V": "B", "D": "H", "H": "D", "N": "N",
    }
    for base, comp in list(COMPLEMENT.items()):
        COMPLEMENT[base.lower()] = comp.lower()
    REVCOMP_TABLE = str.maketrans(COMPLEMENT)


    def die(message):
        print("[EXTRACT_16S] ERROR: " + message, file=sys.stderr)
        sys.exit(1)


    def warn(message):
        print("[EXTRACT_16S] WARNING: " + message, file=sys.stderr)


    def read_fasta(path):
        "Return a dict of seqid -> sequence. seqid is the first whitespace token."
        contigs = {}
        seqid = None
        chunks = []
        with open(path) as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                if line.startswith(">"):
                    if seqid is not None:
                        contigs[seqid] = "".join(chunks)
                    fields = line[1:].split()
                    if not fields:
                        die("FASTA record with an empty header in " + path)
                    seqid = fields[0]
                    if seqid in contigs:
                        die("duplicate sequence ID in FASTA: " + seqid)
                    chunks = []
                else:
                    if seqid is None:
                        die("sequence data before the first header in " + path)
                    chunks.append(line)
            if seqid is not None:
                contigs[seqid] = "".join(chunks)
        if not contigs:
            die("no FASTA records found in " + path)
        return contigs


    def parse_attributes(field):
        attributes = {}
        for item in field.split(";"):
            item = item.strip()
            if not item or "=" not in item:
                continue
            key, value = item.split("=", 1)
            attributes[key.strip()] = value.strip()
        return attributes


    def is_16s(attributes):
        name = attributes.get("Name", "").lower()
        gene = attributes.get("gene", "").lower()
        product = attributes.get("product", "").lower()
        if name.startswith("16s"):
            return True
        if gene.startswith("16s"):
            return True
        if "16s ribosomal rna" in product:
            return True
        return False


    def reverse_complement(sequence):
        return sequence.translate(REVCOMP_TABLE)[::-1]


    def main():
        parser = argparse.ArgumentParser(description="Extract 16S rRNA from BARRNAP GFF3")
        parser.add_argument("--fasta", required=True)
        parser.add_argument("--gff", required=True)
        parser.add_argument("--output", required=True)
        parser.add_argument("--sample", required=True)
        parser.add_argument("--min-length", type=int, default=800)
        parser.add_argument("--max-length", type=int, default=2500)
        options = parser.parse_args()

        contigs = read_fasta(options.fasta)

        hits = []
        with open(options.gff) as handle:
            for lineno, line in enumerate(handle, 1):
                line = line.rstrip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith(">"):
                    break
                columns = line.split("\\t")
                if len(columns) < 9:
                    die("malformed GFF3 line " + str(lineno) + " (fewer than 9 tab-separated columns)")
                seqid = columns[0]
                start_raw = columns[3]
                end_raw = columns[4]
                strand = columns[6]
                attributes = parse_attributes(columns[8])
                if not is_16s(attributes):
                    continue
                try:
                    start = int(start_raw)
                    end = int(end_raw)
                except ValueError:
                    die("non-integer coordinates on GFF3 line " + str(lineno))
                if start < 1 or end < start:
                    die("invalid coordinate span on GFF3 line " + str(lineno))
                hits.append((seqid, start, end, strand, lineno))

        if not hits:
            die("no 16S rRNA features found in " + options.gff +
                " - check that BARRNAP was run with the correct kingdom")

        written = 0
        with open(options.output, "w") as out:
            for index, hit in enumerate(hits, 1):
                seqid, start, end, strand, lineno = hit
                if seqid not in contigs:
                    die("GFF3 line " + str(lineno) + " references sequence '" + seqid +
                        "' which is absent from " + options.fasta +
                        ". Available IDs: " + ", ".join(sorted(contigs)))
                contig = contigs[seqid]
                if end > len(contig):
                    die("GFF3 line " + str(lineno) + ": end coordinate " + str(end) +
                        " exceeds the length of " + seqid + " (" + str(len(contig)) + " bp)")

                subsequence = contig[start - 1:end]

                if strand == "-":
                    subsequence = reverse_complement(subsequence)
                elif strand != "+":
                    warn("GFF3 line " + str(lineno) + ": strand '" + strand +
                         "' is not + or -, treating as forward")
                    strand = "+"

                length = len(subsequence)
                if length != (end - start + 1):
                    die("internal slicing error on GFF3 line " + str(lineno))
                if len(set(subsequence.upper())) < 3:
                    die("extracted sequence for " + seqid + " has no nucleotide complexity - "
                        "the FASTA and the GFF3 almost certainly do not belong together")
                if length < options.min_length or length > options.max_length:
                    warn(seqid + ":" + str(start) + "-" + str(end) + " is " + str(length) +
                         " nt, outside the expected 16S range")

                header = (">" + options.sample + "_16S_" + str(index) + " " + seqid + ":" +
                          str(start) + "-" + str(end) + "(" + strand + ") length=" + str(length))
                print(header, file=out)
                for offset in range(0, length, WRAP):
                    print(subsequence[offset:offset + WRAP], file=out)
                written += 1

        print("[EXTRACT_16S] wrote " + str(written) + " 16S sequence(s) to " + options.output,
              file=sys.stderr)


    if __name__ == "__main__":
        main()
    PYCODE

    python3 extract_16s.py \\
        --fasta ${fasta} \\
        --gff ${gff} \\
        --output ${prefix}.16S.fasta \\
        --sample ${prefix} \\
        ${args}

    cat <<-END_VERSIONS > versions.yml
    "${task.process}":
        python: \$(python3 --version | sed 's/Python //')
    END_VERSIONS
    """
}
