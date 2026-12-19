# modules/local/

| Module           | Status  | Notes |
|-------------------|---------|-------|
| seqkit/stats       | done    | assembly-level sequence stats |
| quast              | done    | assembly QC (N50, contigs, largest contig, ...) |
| checkm2             | done    | completeness/contamination — feeds the `mimag` gate in `qc_thresholds.yml` |
| gtdbtk              | done    | taxonomic classification (drafted by Benaissa, wired into GENOME_QC) |
| kraken2             | done    | contamination screening |
| prodigal            | done    | gene calling — added as a prerequisite for dbcan/eggnogmapper/interproscan, which all need protein FASTA |
| dbcan               | done    | CAZyme + CGC annotation. CLI verified against docs at scaffold time but pinned conservatively — see the comment atop `dbcan/main.nf` before trusting real output |
| eggnogmapper        | done    | orthology-based functional annotation |
| interproscan        | done    | domain/pathway annotation. Heaviest data footprint of the lot — see comment atop `interproscan/main.nf` |
| busco               | done    | marker-gene completeness. `-l archaea_odb10` is the right default lineage here |
| barrnap             | done    | rRNA gene detection, `--kingdom arc` by default |
| trnascan            | done    | tRNA gene detection, `-A` (archaeal models) by default |
| merge_qc            | done    | combines all 8 QC tools into qc_summary.tsv/xlsx/json + passed/failed_genomes.tsv, applies the MIMAG gate. Script tested against synthetic fixtures, not real tool output — see the caveat at the top of `bin/merge_qc.py` |
| multiqc             | done    | aggregate HTML report |
| mash/sketch, mash/paste, mash/dist | done | genome-genome MinHash distance — sketch is per-genome, paste+dist are aggregate (whole-collection) calls, see comments in each main.nf |
| fastani              | done    | all-vs-all whole-genome ANI, aggregate call via --ql/--rl list files |
| mafft                | done    | multiple sequence alignment — generic, expects a marker/ortholog fasta channel this architecture doesn't produce yet (see comparative_genomics subworkflow) |
| trimal               | done    | alignment trimming, chained after MAFFT |
| iqtree               | done    | ML tree + model selection, chained after TrimAl. **Uses the `iqtree3` binary** — bioconda's `iqtree` package now tracks IQ-TREE 3, see the comment atop `iqtree/main.nf` |
| signalp6             | blocked | annotation workflow lists Prodigal -> dbCAN -> **SignalP** -> eggNOG-mapper, but SignalP 6.0 is DTU-licensed (no bioconda/biocontainer distribution) — needs a decision on how to source it before this module can be written the same way as the others; see conversation notes |
| cdhit                | todo    | CAZyme/sulfatase family clustering |

Each new entry becomes `modules/local/<tool>/main.nf` (+
`environment.yml` + `meta.yml`), following the pattern in
`seqkit/stats/` and `quast/`. Before hand-rolling one, check whether
nf-core already maintains it:

```
nf-core modules list remote | grep <tool>
nf-core modules install <tool>
```

An installed nf-core module goes in `modules/nf-core/` (untouched,
version-pinned) rather than `modules/local/` — only tools with no
maintained nf-core module, or that need ArcheaFlow-specific behaviour,
belong here.

## Container tags

The `checkm2`, `kraken2`, `dbcan`, `eggnogmapper`, and `interproscan`
modules have container lines that are **not** hash-verified — each is
marked with a `// TODO` comment in its `main.nf`. `conda` (via each
module's `environment.yml`) is the reliable path for now; fill in
exact `biocontainers`/`depot.galaxyproject.org` tags once you've
checked them (or run `nf-core modules create` for the tool, which
resolves this automatically) before switching to `-profile docker` or
`-profile singularity`. `seqkit`, `quast`, and `gtdbtk` (drafted by
Benaissa) already have verified tags.

## Genome vs. functional annotation split

`GENOME_QC` (checkm2 + gtdbtk + kraken2) and `FUNCTIONAL_ANNOTATION`
(prodigal -> dbcan + eggnogmapper + interproscan) are separate
subworkflows because they need different inputs: the QC tools run
directly on the assembly FASTA, while the annotation tools all need
Prodigal's called proteins first. `FUNCTIONAL_ANNOTATION` calls
Prodigal once and fans its `.faa` (and `.gff`, for dbCAN's CGC-Finder)
out to all three annotators — see `subworkflows/local/functional_annotation/main.nf`.

## The unified QC subworkflow

`subworkflows/local/qc/main.nf` composes `ASSEMBLY_QC` + `GENOME_QC`
(reused as-is) with `BUSCO`/`BARRNAP`/`TRNASCAN` (called directly),
then feeds all 7 tools' output into `MERGE_QC` and the result into
`MULTIQC`:

```
seqkit, QUAST, CheckM2, BUSCO, Barrnap, tRNAscan-SE, Kraken2, GTDB-Tk
                              |
                              v
                          MERGE_QC
                              |
                              v
   qc_summary.tsv / .xlsx / .json, passed/failed_genomes.tsv
                              |
                              v
                           MultiQC
```

`MERGE_QC` collects each tool's per-sample output under its own
subdirectory (`path(x, stageAs: '<tool>/*')`) specifically to avoid
filename collisions — several tools (QUAST, CheckM2, GTDB-Tk) name
their output `report.tsv` / `quality_report.tsv` / `gtdbtk.*.summary.tsv`
identically across samples, so the sample-id-named parent directory is
what `bin/merge_qc.py` uses to tell samples apart. If you add a new QC
tool to this subworkflow, make sure its collected output is either a
flat file with the sample id baked into the filename (like
seqkit/barrnap/trnascan/kraken2) or a whole `${meta.id}`-named result
directory (like quast/checkm2/busco/gtdbtk) — not a generically-named
file sitting directly in a channel, or `merge_qc.py` won't be able to
tell which sample it belongs to.

## Comparative genomics subworkflow

`subworkflows/local/comparative_genomics/main.nf` composes two
independent tracks, not one linear chain:

```
ch_fasta ----> MASH_SKETCH ----> MASH_PASTE ----> MASH_DIST -----> mash_distances.tsv
          \\--> FASTANI -----------------------------------------> fastani_all_vs_all.tsv

ch_marker_fastas --> MAFFT --> TRIMAL --> IQTREE --> trees / iqtree reports
```

Mash and FastANI both need genome-genome distances across the *whole*
collection at once, so — like `MERGE_QC`/`MULTIQC` in the QC
subworkflow — `MASH_PASTE`, `MASH_DIST`, and `FASTANI` are aggregate,
untagged processes: `MASH_SKETCH` stays per-genome (tagged, mirrors
nf-core's own `mash/sketch`), then its N sketches are combined with
`mash paste` and diffed against themselves in one `mash dist` call —
the standard way to build an all-vs-all Mash matrix without an O(n²)
process explosion (this is literally what the original Mash paper did
for its RefSeq benchmark). FastANI does the equivalent with its own
`--ql`/`--rl` list-file mode.

`ch_marker_fastas` (unaligned per-locus sequences for MAFFT) is
**not** produced by anything upstream in this pipeline yet — the
architecture's tool list has no single-copy-ortholog/marker-gene
extraction step. That would be a builder (Layer 3, e.g.
`build_supermatrix.py`) once that layer exists. Until then, whoever
calls `COMPARATIVE_GENOMICS` is responsible for supplying that channel
themselves; the subworkflow only orchestrates align → trim → tree once
it has sequences.

**`iqtree`'s bioconda package now resolves to IQ-TREE 3** (3.1.3 at
scaffold time), and the installed binary is `iqtree3` — not `iqtree`
or `iqtree2`. Easy to get wrong copying an old command; see the
comment atop `iqtree/main.nf`.

**SignalP is not wired up.** The annotation workflow architecture
lists Prodigal → dbCAN → SignalP → eggNOG-mapper, but SignalP 6.0 is
DTU Health Tech-licensed software with no bioconda or biocontainers
distribution — it has to be downloaded individually per academic user
and `pip install`-ed from the resulting tarball. That breaks the
`conda "${moduleDir}/environment.yml"` + biocontainers-container
pattern every other module in this pipeline relies on, so it needs an
explicit decision (bring-your-own container? assume a pre-installed
binary on PATH? swap in an unencumbered alternative?) rather than a
silent workaround. Not built yet — see conversation notes.
