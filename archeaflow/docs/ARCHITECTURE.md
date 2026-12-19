# ArcheaFlow — Architecture

**Current as of: 2026-08-23.** Statuses here describe the repository after
the 14–17 August execution passes (real end-to-end run, 16S wiring, dbCAN
correction) and the 22–23 August canonical passes (CAZyme rebuilt from
per-tool files, sulfatase hierarchy, CGC layer recovered).

Dated audits under `docs/RELEASES/` describe what was known on *their* dates
and are deliberately not back-edited — where an audit and this file disagree,
this file is current and the audit is history. One such disagreement is
substantive and worth naming here: several audits record the CGC layer as
unimplemented or blocked. It was neither. It ran on every genome and returned
a false negative; see §4.

This document describes ArcheaFlow **as built**, not as originally
sketched. Where the two differ, that's recorded explicitly (mostly in
§12) rather than silently reconciled either direction — see
`docs/ARCHITECTURE_DECISIONS.md` for the reasoning behind each one and
its status.

Referenced from: `main.nf` (`--help` text), `workflows/archeaflow.nf`
(header), `bin/parsers/gtdbtk.py` (§7), `docs/ARCHITECTURE_DECISIONS.md`.

## 1. Purpose & scope

ArcheaFlow is a Nextflow DSL2 pipeline for comparative and evolutionary
genomics of haloarchaeal CAZyme/sulfatase repertoires. It replaces an
older bash-script-based workflow (the original `config/` directory).
It is not a generalized metagenomics pipeline — samplesheet, QC
thresholds, and lineage defaults (BUSCO archaeal ODB — `archaea_odb12.2`
under the `real` profile, `archaea_odb10` in older examples; GTDB-Tk, Kraken2) all assume single, already-assembled archaeal genomes as
input, one FASTA per sample.

## 2. Design principles

These aren't aspirational — they're the rule this codebase is already
built and audited against (see every `// TODO` and "ARCHITECTURE
NOTE" comment in `workflows/archeaflow.nf`, `modules/local/README.md`,
and `docs/ARCHITECTURE_DECISIONS.md`):

- **Report a violation before fixing it, and prefer the smallest safe
  correction over a rewrite.** A component that deviates from this
  document is a documented open decision, not a silent patch.
- **Never silently drop biological information, discard a genome,
  overwrite one evidence source with another, or fabricate a value**
  a tool didn't actually produce. Missing means missing (`NA`/absent
  column), not zero or a guess.
- **Parsers preserve; builders shape; analyses interpret.** A parser
  returns what the tool wrote. A builder joins/derives/aggregates
  into a canonical dataset. An R/Python analysis draws a scientific
  conclusion from that dataset. Mixing these is the single most
  common architectural mistake this document exists to prevent.
- **Distinguish observed / computed / predicted / inferred**, and keep
  independent evidence sources (GTDB-Tk vs. Kraken2 taxonomy; QUAST vs.
  CheckM2 assembly stats) visibly separate rather than collapsed into
  one number that hides which tool actually produced it.

## 3. The four planes & dependency chain

```
INPUT
  |
main.nf -> workflows/archeaflow.nf -> subworkflows -> modules -> native tool outputs
                                                                        |
                                                                        v
                                          CANONICAL_DATA subworkflow -> CANONICAL_TABLES process
                                          (invokes bin/builders/, which call bin/parsers/)
                                                                        |
                                                                        v
                                              parsers -> builders -> canonical data (DATA plane)
                                                                        |
                                                                        v
                                                    Python / R analyses (ANALYSIS plane)
                                                                        |
                                                                        v
                                          TSV/CSV + figures + HTML (REPORTING plane)
```

| Plane | Lives in | Status |
|---|---|---|
| Execution | `main.nf`, `workflows/`, `subworkflows/local/`, `modules/local/`, `conf/`, `nextflow.config` | Run end-to-end for real (`-profile real,docker`, 5 genomes, 65 tasks, SUCCESS): QC + gate + annotation + both tracks of comparative genomics + the canonical data stage. The 16S phylogenetic track now executes (§11); a multi-locus protein supermatrix remains unwritten |
| Data | `bin/parsers/` (15 parsers incl. `common.py`), `bin/builders/` (11 builders incl. `builder_common.py` + `sequence_identity.py`), `docs/DATA_CONTRACTS.md` | **Connected to the DAG** via `subworkflows/local/canonical_data/` and `modules/local/canonical_tables/`. A pipeline run now produces the canonical dataset; previously the builders existed but no process invoked them |
| Analysis | `R/`, Python feature-engineering scripts | Not started in-pipeline. Standalone R (`CAZyme_Pipeline_v16_FINAL.R`, `CGC_matrix_PERMANOVA_varpart_dbRDA.R`) and Python (`build_cgc_matrices.py`) already exist *outside* ArcheaFlow from prior ad hoc analysis of this same CAZyme/sulfatase data — porting them onto the builder-layer datasets is the natural next phase, not a from-scratch design |
| Reporting | MultiQC (aggregation only — see §5), eventual HTML | MultiQC wired; `modules/local/software_versions/` emits `pipeline_info/software_versions.yml` from the processes that actually ran; nothing beyond that |

Strict separation between planes is maintained by construction: a
Nextflow `process` never does statistics, a parser never builds a
matrix (`bin/parsers/common.py` rule H), a builder never performs
inference (rule I, mirrored in every builder's own docstring).

## 4. Input contract & identity model

Samplesheet: two required columns, `sample_id,fasta_path`
(`subworkflows/local/input_validation.nf`). One genome per sample —
no co-assembly, no multi-FASTA-per-sample case.

Every subworkflow in this pipeline takes and passes along the same
tuple shape: `[ val(meta), path(fasta) ]`, where
`meta = [ id: sample_id, sample_id: sample_id, genome_id: sample_id ]`.
`genome_id` is kept as a distinct key from `sample_id` even though
they're equal today (1 genome : 1 sample) — canonical schemas
(`docs/DATA_CONTRACTS.md`) document `genome_id` as its own identifier
rather than assuming the two will always coincide.

**The Prodigal dual-ID hazard — three failures, one cause.**

Prodigal emits two identifiers for the same gene, and conflating them has
broken three separate layers of this pipeline. Every failure was silent:

| Where | Effect | Presented as |
|---|---|---|
| `gene_table` ↔ `protein_table` | documented FK joined 0 of 18,009 rows | nothing — no consumer had joined them yet |
| `cazyme` → `gene` | all 219 gene keys orphaned | nothing — same |
| Prodigal → dbCAN | no CAZyme typed in `cgc.gff`; zero CGCs, all five genomes | a genuine biological negative |

The third is why this warning is at the top of the section. dbCAN exited 0,
wrote every other output file including a 107 KB `total_cgc_info.tsv`, and
produced a header-only `cgc_standard_out.tsv`. Downstream read that as *"these
genomes have no CAZyme gene clusters"* — a plausible, publishable claim about
haloarchaeal genome organisation. The true figure is **85 clusters**.

Any new component joining Prodigal's GFF to its proteins must reconcile the two
forms explicitly and **assert** the reconciliation rather than assume it.
`bin/normalize_dbcan_gff.py` is the reference implementation: it builds the
mapping from the `.faa` headers and refuses to write unless FAA and GFF
describe the same protein set in both directions.

**Gene/protein identity — read this before joining Prodigal output
with anything downstream of it.** Prodigal's own `ID=` attribute
(`bin/parsers/prodigal.py`, e.g. `"1_1"`) is unique only *within one
genome* — it restarts at 1 for every Prodigal run. dbCAN, eggNOG-mapper,
and InterProScan all consume Prodigal's `.faa` directly, so their own
output uses this exact same local ID as *their* gene/protein
identifier too. The compound key **(`sample_id`, `gene_id`)** is what's
globally unique across a multi-genome run — not `gene_id` alone. Every
builder that joins gene-level tables (`build_gene_table.py`,
`build_protein_table.py`, `build_cazyme_table.py`) joins on that
compound key for exactly this reason.

## 5. QC architecture

Five separate concerns, five separate tools, deliberately not merged
into one script's judgment call:

| Concern | Tool | Subworkflow |
|---|---|---|
| Structural QC (contiguity, size, GC) | SeqKit, QUAST | `assembly_qc` |
| Completeness / contamination | CheckM2 | `genome_qc` |
| Marker-gene completeness (2nd, independent method) | BUSCO | `qc` |
| Taxonomic screening (contamination signal) | Kraken2 | `genome_qc` |
| rRNA / tRNA gene completeness (MIMAG) | Barrnap, tRNAscan-SE | `qc` |
| Aggregation / reporting only | MultiQC | `qc` |

MultiQC is never the place biological interpretation happens (rule
from the project brief, honored here): it aggregates what other tools
already decided.

**QC gating status: implemented, mode-selectable.** `MERGE_QC` computes
`qc_summary.tsv` and `passed_genomes.tsv` / `failed_genomes.tsv`
against the MIMAG thresholds in `assets/qc_thresholds.yml`, and
`workflows/archeaflow.nf` acts on that verdict: it parses
`passed_genomes.tsv` into `ch_passed_ids` (erroring if the file lacks a
`sample_id` column) and joins it against `ch_fasta`, so under
`--qc_gate_mode hard_gate` only passing genomes reach
`FUNCTIONAL_ANNOTATION` and `COMPARATIVE_GENOMICS`.

Which genomes reach downstream biological interpretation remains a
scientific-methodology decision rather than a plumbing one, which is
why it is a parameter and not a hard-coded default:
`--qc_gate_mode report_only` (the default) records the verdict and
analyses everything; `hard_gate` enforces it. The bands that count as
passing are `gate.pass_bands` in `assets/qc_thresholds.yml`. This
resolves open decision #1 in `docs/ARCHITECTURE_DECISIONS.md`.

Verified on five real genomes (2026-08-17): five entries in
`passed_genomes.tsv`, `failed_genomes.tsv` header-only.

## 6. Annotation architecture

```
genome -> Prodigal -> genes + proteins (.faa/.fna/.gff)
                          |
                          +--> Barrnap / tRNAscan-SE   (QC plane — rRNA/tRNA completeness)
                          |
                          +--> dbCAN                    (CAZyme + CGC + sulfatase)
                          +--> eggNOG-mapper             (orthology)
                          +--> InterProScan               (domains/pathways)
```

Prodigal runs once (`functional_annotation` subworkflow); its `.faa`
(+ `.gff`, for dbCAN's CGC-Finder) fans out to all three annotators in
parallel. `genome -> gene -> protein` identity is preserved end to end
because every downstream tool's output carries Prodigal's own gene ID
verbatim (§4) — no parser or builder is allowed to break that chain
(project rule; enforced by convention, not by code, so it's worth
re-checking whenever a new annotator is added).

## 7. Taxonomy

Two genuinely different tools, two genuinely different questions —
kept as two separate evidence sources, never merged into one
"taxonomy" value:

- **GTDB-Tk** answers "what is this genome" — ANI/marker-gene
  placement against the GTDB reference tree. This is the
  authoritative source for the `TAXONOMY` canonical entity
  (`docs/DATA_CONTRACTS.md`).
- **Kraken2** answers "does this assembly look contaminated" — k-mer
  read/contig classification. This is a QC signal (§5), not a
  taxonomy assignment, and never overwrites GTDB-Tk's call.

`bin/parsers/gtdbtk.py` preserves GTDB-Tk's native `classification`
string unmodified *and* provides a normalized, syntactic (not
reinterpreted) split into `domain`/`phylum`/`class`/`order`/`family`/
`genus`/`species` columns, splitting purely on GTDB-Tk's own `rank__`
prefixes. A rank GTDB-Tk didn't resolve (e.g. a bare `s__`) becomes
`NA`, never a guessed value.

## 8. Parser contract

Full contract, status table, and design notes: `bin/parsers/README.md`
and the docstring of `bin/parsers/common.py` — not duplicated here.
Short version: every parser exposes `parse(input_path, sample_id=None)
-> ParserResult`, resolves column-name variation through explicit
aliases (never positional guessing on named-header formats), preserves
the full native record set, and never builds matrices or statistics.

## 9. Canonical data contracts

Full entity definitions (required/optional fields, types, identifiers,
missing-value convention, provenance): `docs/DATA_CONTRACTS.md`. Seven
entities: `Genome`, `Gene`, `Protein`, `Taxonomy`, `QC`, `CAZyme`,
`Substrate`.

## 10. Builders

Full list, I/O contract, and status: `bin/builders/README.md`. Builders
consume canonical parser output (not native tool output directly) and
produce the stable, deterministic `*_table.tsv` / matrix datasets that
the analysis plane reads.

## 11. Comparative genomics

Two independent tracks under one subworkflow (`comparative_genomics`),
not one linear chain:

```
ch_fasta ----------> MASH_SKETCH -> MASH_PASTE -> MASH_DIST -> mash_distances.tsv
         \-> FASTANI ------------------------------------------> fastani_all_vs_all.tsv

ch_marker_fastas --> MAFFT -> TRIMAL -> IQTREE -> trees / reports
```

Mash and FastANI both need all-vs-all genome-genome distances, so
(like `MERGE_QC`/`MULTIQC`) they run as aggregate, untagged processes
over the whole collection rather than per-genome.

**`ch_marker_fastas` now has an upstream source: 16S rRNA.** The chain is
`BARRNAP -> EXTRACT_16S` inside the `qc` subworkflow, joined on
`BARRNAP.out.gff` with `failOnMismatch`, branched so genomes with no 16S
feature are excluded (and emitted separately as `ssu_16s_absent`) rather
than contributing an empty record. `workflows/archeaflow.nf` collects
`QC.out.ssu_16s` via `collectFile` into a single per-locus marker file.

Identity survives that path intact, and it is asserted rather than
assumed: the two `sample1` 16S digests recorded in
`tests/workflow/test_data/sample1.16S.expected.tsv` have held across
every fixture change, the rewiring, and the full end-to-end run. MAFFT
was separately verified non-destructive — every gap-stripped digest in
the alignment matches the pre-alignment marker set.

**One wiring subtlety worth preserving.** `ch_marker_fastas` must be
sourced from a channel assigned inside the `!skip_qc` guard
(`ch_ssu_16s`), never from `QC.out` directly, because the comparative
block sits under a different guard — reaching across broke the run
under `--skip_qc`. Both gates now pass: the default run shows
`ARCHEAFLOW:QC:EXTRACT_16S` in the DAG, and `--skip_qc` completes with
Mash/FastANI running and MAFFT idle.

A protein-marker supermatrix (`build_supermatrix.py`) remains unwritten.
16S gives one locus, which is enough for a species tree at this scale
but not for phylogenomics proper; a multi-locus marker set would be a
builder over the canonical `GENE`/`PROTEIN` tables once there is a
concrete marker set to extract against — not attempted speculatively.

## 12. CAZyme / functional-annotation grouping — as-built, not idealized

**Resolves open decision #2 in `docs/ARCHITECTURE_DECISIONS.md`.**
An earlier sketch of this pipeline described a single `taxonomy.nf`
(GTDB-Tk + FastANI + Mash + Kraken2) and a separate `cazyme_analysis.nf`.
The pipeline as built instead groups:

- GTDB-Tk + Kraken2 → inside `genome_qc` (§5 — they gate/inform genome
  *quality*, not comparative genomics)
- Mash + FastANI → inside `comparative_genomics` (§11 — they're
  distance metrics for phylogenomics, unrelated to per-genome QC)
- dbCAN → inside `functional_annotation` (§6 — it's one of three
  parallel annotators fed by Prodigal's output, not a standalone
  analysis stage)

This document now records that split as the authoritative
architecture — the working, tested code is correct; the earlier
`taxonomy.nf`/`cazyme_analysis.nf` sketch was the part that was
provisional. Renaming/splitting the working subworkflows to match
file names no scientific requirement actually depends on would be
exactly the kind of change §2 says not to make.

## 13. Testing strategy

- **Nextflow** (modules, subworkflows, full workflow): `nf-test`, plus
  stub and real runs. The pipeline has been parsed, stub-run and run
  end-to-end for real (`-profile real,docker`, 5 genomes, 65 tasks,
  SUCCESS); `nf-test` coverage itself remains 4 of 5 subworkflows, with
  module-level and whole-workflow tests still thin. See
  `tests/README.md`.
- **Python** (`bin/parsers/`, `bin/builders/`): `pytest`. See
  `tests/bin/`. Coverage is currently limited to code written in this
  pass (`prodigal.py` parser, all builders) — the pre-existing
  parsers are marked reviewed/tested in `bin/parsers/README.md` but
  have no committed automated suite yet.
- **Architecture** (`tests/architecture/`): structural invariants —
  layer boundaries, dispatcher/disk agreement, contract coverage. These
  check the shape of the repository, not its behaviour. See §15.
- **R** (once `R/` exists): not yet applicable.

**A green isolated test can be misleading, and this has bitten twice.**

1. *Fixtures cleaner than reality.* Three defects reached "tested"
   status against fixtures that did not resemble real tool output: CAZy
   tokens assumed to be `GH5`/`GH5_4` when dbCAN-sub emits `GT81_e16`;
   an assumed `Substrate` column that dbCAN 5.1.2 does not write; and an
   assumed `cgc_standard_out_summary.tsv` that does not exist. A fixture
   is trustworthy only after the same code has run against real tool
   output at least once and the two agree.
2. *Tests launched outside the repo root do not load `conf/`.* Nextflow
   resolves `nextflow.config` from the launch directory and the script's
   own directory, so a standalone module or subworkflow test run from
   `/tmp` executes every process with **empty `task.ext.args`**. This
   produced a TrimAl "no-op" that looked like a defect and was a missing
   config load — with `conf/modules.config` present, `-automated1`
   trims and `-B 1000` produces UFBoot support as intended. A green
   isolated test says nothing about configured behaviour.

## 14. Known deviations & open decisions

Tracked in `docs/ARCHITECTURE_DECISIONS.md`, not duplicated here. That
file is the living log; this file is the current-state snapshot it
should stay consistent with.

---

### 15. Architectural laws

§2 states the principles in prose. This section restates them as
numbered, citable rules, because `tests/architecture/` enforces a
subset of them mechanically and a failing check needs something to point
at. A defect report, commit message or audit finding should cite the ID.

| ID | Law |
|---|---|
| **AF-1** | **Identity is assigned, never inferred.** `genome_id` originates in the samplesheet and travels through the id manifest. Never from a filename, a staged path, a work directory, a task ID or FASTA ordering. |
| **AF-2** | **Evidence flows one way.** native output → parser → canonical evidence → builder → canonical artifact → analysis. Never analysis → guess → reparse. |
| **AF-3** | **Native-format knowledge is contained in parsers.** Column aliases, filename drift, annotation grammar and version quirks live in `bin/parsers/` and nowhere else. A builder containing `if tool_version == …` is a defect. |
| **AF-4** | **Builders are pure canonicalization.** No tool invocation, no network, no direct native-file read, no undocumented filter. |
| **AF-5** | **Orchestration is semantics-free.** Nextflow decides what runs with which resources; it never knows what `GT81_e16` or `CGC3` means, and it calls `archeaflow_build.py`, not a builder by path. |
| **AF-6** | **Absence is not zero.** Stage skipped → artifact absent. Stage ran and found nothing → artifact present, zero-valued. These are different scientific statements. |
| **AF-7** | **QC is orthogonal to annotation.** QC informs interpretation and drives the explicit gate (§5). It never mutates an annotation table. |
| **AF-8** | **The canonical schema changes only by contract revision.** Upstream may change freely; `docs/DATA_CONTRACTS.md` changes deliberately, with a version bump. |
| **AF-9** | **Provenance travels with the artifact.** Every canonical table carries `source_tool`, `parser`, `parser_version`; tool versions are joined from that run's `versions.yml`. |
| **AF-10** | **Determinism.** Same inputs and versions → byte-identical canonical outputs, independently of execution backend. |
| **AF-11** | **No fabrication, no silent fallback.** A missing value is `NA` and a documented gap, never a plausible substitute. No artificial sequence in any module, in any mode. |
| **AF-12** | **Symmetry of file structure is not forced where biology differs.** `GH13` is comparable across genomes; `CGC1` is a per-genome instance. Representations follow semantics, not file-naming aesthetics. |

Three of these are worth their evidence:

- **AF-10** is demonstrated, not asserted: `sample1`'s dbCAN
  `overview.tsv` is byte-identical between Docker and conda execution,
  the QC summary is byte-identical between native and containerised
  runs, and the canonical CAZyme class totals sum exactly from the
  per-genome isolated runs to the full end-to-end run
  (63+55+29+32+57 = 236).
- **AF-11** has a scar. A stub emitting a 100-nucleotide poly-A "16S"
  record was removed from `modules/local/extract_16s/`, and the
  fabricated artifact still existed at two paths on disk afterwards —
  one inside a git-ignored directory, invisible to `git status` and
  perfectly visible to any script globbing for FASTA.
- **AF-12** is why no generic CGC presence/absence matrix exists, and
  the absence is deliberate. See `docs/DATA_CONTRACTS.md`.

  ### 16. Join validation boundary

Canonical contract validation is the authoritative layer for cross-table
referential integrity and aggregate consistency. Builders should not duplicate
these checks across every module.

When a new join is introduced, the boundary that creates the join MUST validate
the join's key/identity assumptions locally before emitting the joined result.
This is required for new or non-contractual join relationships; existing
contract-level relationships are validated centrally by
`tests/contracts/validate_canonical.py`.

The goal is to catch a newly introduced silent join failure at its source
without scattering redundant assertions throughout the canonical builders.
### 17. The canonical contract gate

`tests/contracts/validate_canonical.py` is not a developer convenience. It is
the run's own gate, invoked by `CANONICAL_TABLES` as its last action, and a
non-zero exit fails the process, which fails `CANONICAL_DATA`, which fails the
run.

This was not previously true, and the gap was invisible. The validator existed,
was correct, and had exactly one real failure to show for it — and nothing in
the DAG ever called it. A run could publish a canonical dataset that violated
its own frozen contracts and still exit 0, which is the same
"green because nothing looked" failure `docs/VALIDATION.md` exists to prevent.

Three properties make the gate trustworthy rather than decorative:

- **It runs on the delivered dataset, not a proxy.** It is staged into the task
  as a `path` input, so the check is part of the task fingerprint: editing a
  contract check re-runs the process rather than silently reusing a task
  validated under older rules. It runs last, over `canonical/` as published,
  together with the run's `provenance.yml` — assembled in a temp directory so
  `PROVENANCE` remains the single publisher of that file.
- **It is not made permissive to reach green.** Every check that caught a real
  defect during the C.1 remediation stayed strict, and the ones that had to
  distinguish "no information" from "contradiction" say which they are: an
  absent `genome_ids.tsv` is a `FAIL` (a MAG identity that cannot be checked
  has not been verified), while a provenance record that declares no
  `run_id_short` is a `SKIP` (there is nothing to compare against).
- **Its success is recorded.** A passing gate writes
  `canonical/validation_passed.txt` and emits it, so a dataset carrying that
  file was checked and a dataset without it was not.

A malformed input must produce a reported violation, never a traceback: a gate
that crashes on bad data hides the violation instead of surfacing it. That is
why the MAG header check stops before the checks that read columns by name, and
why provenance values are coerced to text rather than compared as whatever
shape the flat YAML reader happened to return.
