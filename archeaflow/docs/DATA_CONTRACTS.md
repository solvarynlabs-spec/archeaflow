# ArcheaFlow — Canonical Data Contracts

**Canonical schema version: 0.11.0** · current as of 2026-09-22

| Version | Change | Consequence for existing data |
|---|---|---|
| **0.11.0** | Adds COMPARATIVE (`mash_table`, `fastani_table`, `comparative_summary.json`) and CANDIDATE MANIFEST (`candidate_manifest.json`) — canonical/handoff artifacts that were already produced without a registered contract; closes the AF-8 registration gap. `multiqc_rna_qc` is documented as a non-canonical reporting adapter and is exempted from contract registration | Documentation barrier only. Formats are unchanged; artifacts keep the exact shapes they were already emitted in |
| **0.10.0** | Adds MAG (`mag_table`) — one row per binned genome from a validated normalized nf-core/mag v1.1 handoff (stage 2G-C, MAG05-C) | Additive. Existing tables unchanged; a 0.9.0 directory simply lacks this file. Like FUNCSCAN, the table covers a *subset* of the genome universe and is kept out of the strict C-IDENT equality check |
| **0.9.0** | Adds FUNCSCAN (`amp_table`, `arg_table`, `bgc_table`) — the first adapter-sourced canonical entities, registering validated normalized FUNCScan records (stage 2G-C) | Additive. Existing tables unchanged; a 0.8.0 directory simply lacks these three files. The new tables cover a *subset* of the genome universe (see the FUNCSCAN section — deliberately kept out of the strict C-IDENT equality check) |
| **0.8.0** | Adds CGC GENE TABLE (`cgc_gene_table`) — per-gene cluster membership with coordinates, strand and derived annotation flags | Additive. Makes CGC loci and sulfatase-in-cluster association queryable; a 0.7.0 directory simply lacks this file |
| **0.7.0** | Adds PROTEOME (`proteome_table`, `proteome_pi_profile`) and SSU_HETEROGENEITY (`ssu_heterogeneity_table`) — halophile-specific measurements derived from PROTEIN and from EXTRACT_16S output | Additive. Existing tables unchanged; a 0.6.0 canonical directory simply lacks these three files |
| **0.6.0** | `cazy_subfamily` becomes the CAZYME canonical storage level; the CAZyme hierarchy becomes checkable (C-AGG) | `cazyme_matrix` columns move from `base_family` to `cazy_subfamily`. Row counts unchanged. A 0.5.0 matrix is not column-comparable with a 0.6.0 one — rebuild the matrices |
| 0.5.0 | CAZYME built from dbCAN's three per-tool files instead of `overview.tsv`; single-tool observations retained and labelled rather than discarded | Row universe changed — counts roughly double. Tables across this boundary must not be compared; `cazyme_matrix` baselines regenerated |
| 0.4.0 | eCAMI subfamily notation, evidence-tier columns, domain coordinates, substrate join | CAZYME gained columns |

Older tables remain readable but are not comparable across a version boundary.
Where a comparison matters, re-derive rather than reconcile.


This is the layer `docs/ARCHITECTURE_DECISIONS.md` flagged as the main
architectural gap: canonical entity schemas were undocumented and no
builder turned parser output into a stable dataset. This document
defines the entities; `bin/builders/` implements them; `bin/builders/README.md`
documents the builders themselves.

**Every field below is grounded in a parser this repo actually runs**
(`bin/parsers/*.py`, verified against each module's real output
filenames as of this pass — see `docs/AUDIT_REPORT.md`), not an
idealized schema written ahead of the data. Where a field has no
current data source, that's stated explicitly under "Known gaps"
rather than silently omitted or fabricated.

## How to read this document

For each entity:
- **Identifier** — the column(s) that uniquely key a row. Several
  entities key on a *compound* identifier, not a single ID column —
  read this before writing a join.
- **Required fields** — always present; a builder that can't populate
  one of these should fail loudly, not silently write `NA`.
- **Optional fields** — present when the source tool/parser produced
  them, `NA`/absent when not. Never fabricated to fill the column.
- **Provenance** — every table carries `source_tool`, `parser`,
  `parser_version` columns (constant per builder run). `tool_version`
  is *not* duplicated into every row — it's already captured once per
  pipeline run in each Nextflow module's `versions.yml` (§1 of
  `docs/ARCHITECTURE.md`); cross-referencing a specific run's exact
  tool version means joining against that run's `versions.yml`, not
  this table.
- **Category** — one of `observed` / `computed` / `predicted` /
  `inferred`, per the provenance contract in the original project
  brief ("never label a prediction as an experimental observation").
  See the table at the end of this document for the reasoning behind
  each entity's category.

**Missing-value convention** (all entities): absent/unusable data is
`NA` (pandas `NaN` in `.tsv`, empty cell). Never `0`, never a
placeholder string, never silently dropped from the row — a genome
missing a CheckM2 result still gets a row in `qc_table.tsv`, with
`NA` in the CheckM2 columns, not an omitted row.

## Identity model recap

See `docs/ARCHITECTURE.md` §4 for the full explanation.
`genome_id == sample_id` today (1 genome : 1 sample). Gene- and
protein-level identifiers are **only unique within one genome**
(Prodigal restarts its own numbering per run) — every gene/protein/
CAZyme/substrate table below keys on the compound
**(`sample_id`, `gene_id`)**, not `gene_id` alone.

---

## GENOME

One row per input genome.

| Field | Req? | Type | Notes |
|---|---|---|---|
| `genome_id` | required | str | = `sample_id` today (§ identity model) |
| `sample_id` | required | str | |
| `assembly_length` | required | int | QUAST `total_length` |
| `contig_count` | required | int | QUAST `n_contigs` |
| `gc_percent` | required | float | QUAST `gc_percent` |
| `completeness` | required | float | CheckM2 `completeness` (0-100) |
| `contamination` | required | float | CheckM2 `contamination` (0-100) |
| `n50` / `n75` / `l50` / `l75` | optional | int | QUAST |
| `largest_contig` | optional | int | QUAST |
| `completeness_model_used` | optional | str | CheckM2 — *categorical* ("Neural Network (Specific Model)" / "(General Model)"), never treated as numeric |

**Identifier:** `genome_id`.

**Provenance:** `source_tool` = `QUAST` for the assembly-structure
fields, `CheckM2` for `completeness`/`contamination` — a single
`GENOME` row is stitched from two tools, so `build_genome_table.py`
carries **two** provenance columns (`quast_source_file`,
`checkm2_source_file`) rather than one, so it stays clear which tool
backs which field.

**Deliberate design decision — read before adding a field here:**
CheckM2 *also* reports `genome_size`, `gc_content`, and
`total_contigs` — the same concepts QUAST reports under different
names, sometimes with slightly different values (different algorithms,
different contig-length filters). This table does **not** silently
pick one tool's number over the other's for the same concept. QUAST is
the assembly-structure authority here (`assembly_length`/`gc_percent`/
`contig_count`); CheckM2's versions of those same concepts are kept in
`qc_table.tsv` under `checkm2_`-prefixed names instead, specifically so
the two can be compared, not merged. If they disagree by more than a
rounding error, that's a real data-quality question, not something a
builder should resolve silently.

**Category:** computed (QUAST — deterministic calculation from the
FASTA) + predicted (CheckM2 — its own ML-model estimate; see
`completeness_model_used`).

---

## GENE

One row per predicted CDS.

| Field | Req? | Type | Notes |
|---|---|---|---|
| `genome_id` / `sample_id` | required | str | |
| `gene_id` | required | str | **builder-derived** canonical identifier, `<seq_id>_<n>` (e.g. `"NZ_CP054707.1_1079"`) — matches Prodigal's `.faa` header, and therefore `PROTEIN` and `CAZYME`. **Only unique within this genome** |
| `gff_id` | required | str | Prodigal's own GFF `ID=` attribute, `<contig_ordinal>_<n>` (e.g. `"1_1079"`), preserved verbatim. Retained because dbCAN's `cgc.gff` is derived from the Prodigal GFF and references genes by this form |
| `seq_id` | required | str | contig/sequence the gene is on — also the prefix of `gene_id` |
| `start` / `end` | required | int | 1-based, inclusive (Prodigal/GFF convention) |
| `strand` | required | str | `+` / `-` |
| `gene_length` | required | int | **builder-computed** = `end - start + 1`; not in the parser's output (parsers don't derive, §2 of `docs/ARCHITECTURE.md`) |
| `partial` | optional | str | Prodigal's edge-of-contig flag (`"00"`/`"01"`/`"10"`/`"11"`) |
| `start_type` | optional | str | `ATG`/`GTG`/`TTG`/`Edge` |
| `rbs_motif`, `rbs_spacer`, `gc_cont`, `conscore` | optional | — | Prodigal per-gene scoring internals |

**Identifier:** compound (`sample_id`, `gene_id`).

**Prodigal emits two identifiers, and this table uses the FASTA one.**

```
.gff  ID= attribute   <contig_ordinal>_<n>   "1_1079"
.faa  FASTA header    <seq_id>_<n>           "NZ_CP054707.1_1079"
```

The contig ordinal is positional: it restarts at 1 for every Prodigal run and
means nothing outside that one file. The FASTA form is what every downstream
consumer sees, because dbCAN, eggNOG-mapper and InterProScan all read the
`.faa`, and `build_protein_table.py` reads it too.

**This table previously used the GFF form, which severed the foreign key.**
Measured on the five-genome run: **0 of 18,009** gene rows joined to
`PROTEIN`, and **all 219** distinct `CAZYME` gene keys were orphans against
this table. Nothing had caught it because nothing downstream joins `GENE` yet
— the R layer and TIA both consume `PROTEIN` and `CAZYME`, which agree with
each other.

The correction is deterministic and is a prefix substitution, not a lookup:
the `<n>` suffix is identical in both forms, and `seq_id` is already present
on the same GFF row. `build_gene_table.py` performs it in
`to_canonical_gene_id()`; the parser is unchanged and still preserves the
native `ID=` (§2, *parsers preserve; builders shape*). After the correction,
18,009 of 18,009 join and 0 CAZyme rows are orphaned.

A malformed ID raises rather than passing through unchanged — an untranslated
ID would join to nothing and read as a genuinely missing gene.

**Row order** is `(sample_id, seq_id, start)` — contig, then coordinate.
Lexical ordering on `gene_id` would place `..._100` before `..._11`, which is
deterministic but not genome order.

**Provenance:** `source_tool` = `Prodigal`, `parser` =
`bin/parsers/prodigal.py`.

**Category:** predicted (ab initio gene calling) for the gene call itself;
`gene_id` and `gene_length` are computed.

---

## PROTEIN

One row per predicted protein (1:1 with `GENE` — Prodigal has no
alternative splicing/isoforms, so `protein_id == gene_id`).

| Field | Req? | Type | Notes |
|---|---|---|---|
| `genome_id` / `sample_id` | required | str | |
| `protein_id` | required | str | = `gene_id` (see above) |
| `gene_id` | required | str | explicit FK back to `GENE.gene_id`, even though currently identical to `protein_id` — kept distinct because the schema shouldn't assume 1:1 forever. Both sides use the `.faa` form; see the GENE section for why that had to be corrected there |
| `sequence` | required | str | canonical amino-acid sequence — whitespace removed, uppercased, single terminal `*` stripped (see below) |
| `sequence_sha256` | required | str | SHA-256 (hex) of `sequence`. Hash of the SEQUENCE only — never of a filename, FASTA header, or path |
| `canonicalisation_version` | required | str | version of the canonicalisation rules used to produce `sequence`/`sequence_sha256`; currently `1.0` |
| `sequence_length` | required | int | amino acids, `len(sequence)` |
| `molecular_weight`, `theoretical_pi`, `gravy`, `amino_acid_composition` | **not yet populated** | — | see "Known gaps" — these are Priority-16 (Python analysis layer) fields, deliberately not computed by a builder |

**Sequence canonicalisation** (`bin/builders/sequence_identity.py`, tested in
`tests/bin/builders/test_sequence_identity.py`). These rules are frozen —
changing any of them invalidates every previously published hash and is a
contract break, which is why `canonicalisation_version` is recorded per row:

1. All whitespace removed (FASTA wrapping is formatting, not sequence).
2. Residues uppercased.
3. A single terminal `*` is removed — Prodigal writes one on every complete
   CDS translation; it marks the end rather than being part of the sequence.
4. An **internal** `*` is REJECTED, not stripped: it means the translation is
   wrong (frameshift, wrong frame, wrong genetic code), and stripping it would
   fabricate a protein the genome does not encode.
5. A residue outside `ACDEFGHIKLMNPQRSTVWY` + `U` (selenocysteine) + `O`
   (pyrrolysine) + `X` (unknown) is REJECTED, not substituted. `U` and `O`
   are accepted because both genuinely occur in archaea. Ambiguity codes
   `B`/`Z`/`J` are rejected because they make the sequence — and therefore its
   hash — ambiguous.

A rejection fails the build, naming the genome, protein and residue position.
It is never downgraded to a warning: a protein with an invalid translation
must not acquire a canonical identity and propagate downstream as if verified.

**Identifier:** compound (`sample_id`, `protein_id`).

**Provenance:** `source_tool` = `Prodigal`, `source_file` = the `.faa`.
When a builder runs inside Nextflow (identity supplied by a genome-id
manifest), `source_file` records the tool stage rather than the staged
filename — the staged name is a run-specific artifact, and recording it would
make otherwise-identical canonical tables differ between runs. `genome_id`
already identifies the genome.

**Category:** predicted (inherits Prodigal's gene call) for identity;
`sequence_length` itself is computed (trivial, deterministic).

---

## PROTEOME — halophilic adaptation signature

Two tables, derived from PROTEIN rather than from any tool output:

| File | One row per |
|---|---|
| `proteome_table.tsv` | genome — summary statistics |
| `proteome_pi_profile.tsv` | genome × pI bin — the distribution |

**Contracts:** C-IDENT, C-ABS. No external database, no threshold, no inference:
every value is deterministic biochemistry over sequences this pipeline already
verified by SHA-256.

### Why this exists

Extremely halophilic archaea accumulate molar KCl intracellularly rather than
excluding salt. Every cytoplasmic protein must therefore fold and function at
~4 M K+, and the adaptation is a systematic excess of aspartate and glutamate
on protein surfaces — acidic residues retain a hydration shell where a neutral
surface would aggregate. Proteome acidification is the molecular hallmark of
extreme halophily, and it is the one measurement that makes this pipeline
specific to its organisms rather than generically archaeal.

### Columns

| Column | Meaning |
|---|---|
| `genome_id` | C-IDENT identity |
| `n_proteins`, `n_residues` | denominators |
| `median_pI`, `mean_pI` | median is the statistic the literature reports |
| `pi_below_5_fraction` | proportion in the acidic peak |
| `acidic_fraction` | (D+E) / residues |
| `basic_fraction` | (K+R) / residues |
| `lysine_fraction` | **K alone** — see below |
| `de_ik_ratio` | (D+E)/(I+K) |
| `r_k_ratio` | R/K |
| `asn_gln_fraction` | (N+Q) — a control, not a signal |
| `pi_method` | the pKa set, stamped in every row |
| `run_id` | provenance |

### Biochemistry backup

**Lysine is reported apart from basic residues.** Halophilic proteins show a low
frequency of lysine, and salt's effect on stability is largely independent of
total protein charge (Tadeo et al. 2009) — thus, lysine is not interchangeable
with arginine and a generic acidic/basic ratio hides the signal. `de_ik_ratio`
and `r_k_ratio` follow the same reasoning.

**`asn_gln_fraction` is a confound control.** Acid hydrolysis of bulk protein
deaminates Gln to Glu and Asn to Asp, thus, a measured "acidic proteome" can be an
artifact of sample preparation — the Halanaerobiales are the documented case
(Oren 2013). Computing from predicted sequence avoids it entirely; reporting
N+Q lets a reader see that this pipeline is not reproducing it.

**`pi_method` is a column, not a footnote.** Over 600 pKa values have been
published and methods use different sets (Kozlowski 2017), so absolute pI is
not comparable across sets. A file separated from its documentation still
states how its numbers were produced.

### Why the profile exists as well as the median

`proteome_pi_profile.tsv` gives the distribution at 0.2 pH intervals, the
interval the halophile literature reports profiles at. The shape carries
information the median cannot: a salt-in organism shows a single acidic peak
near pH 4.6-4.8, while a non-halophile shows a bimodal distribution with a
second basic peak near 9.8-10.2. A median alone cannot distinguish "uniformly
mildly acidic" from "strongly bimodal", and those are different organisms.

Every bin in the observed range is emitted for every genome, zeros included, so
a plot draws a continuous profile rather than joining across gaps.

### Reference figures

Measured on the five reference genomes: median pI **4.15-4.30**, below both
published salt-in medians — *Halobacterium* NRC-1 (5.03) and *Salinibacter
ruber* (5.92). Lysine 1.7-2.3% against a typical ~5-6%. R/K 2.7-3.9. N+Q
4.4-5.3%, so the acidity is genuine rather than amide-derived. Profile is
unimodal with a peak at pH 4.0.

*Natrialba magadii* is the most extreme on every axis, consistent with
haloalkaliphily.

### References

- Oren A (2013) *Front Microbiol* 4:315 — Asn/Gln confound; 0.2 pH profiles;
  reference medians.
- Tadeo X et al. (2009) *PLoS Biol* 7(12):e1000257 — lysine frequency; salt
  effect independent of total charge.
- Kozlowski LP (2017) *Nucleic Acids Res* 45:D1112-D1116 — pKa set choice.

---

## TAXONOMY

One row per genome. **GTDB-Tk only** — see `docs/ARCHITECTURE.md` §7
for why Kraken2 is deliberately excluded from this table (it's a QC
signal, not a taxonomy assignment, and never overwrites GTDB-Tk).

| Field | Req? | Type | Notes |
|---|---|---|---|
| `genome_id` / `sample_id` | required | str | |
| `classification` | required | str | GTDB-Tk's native `d__...;p__...;...;s__...` string, unmodified |
| `domain`, `phylum`, `class`, `order`, `family`, `genus`, `species` | required* | str | syntactic split of `classification` on GTDB-Tk's own `rank__` prefixes; a rank GTDB-Tk left unresolved is `NA`, not guessed (*"required" as columns — individual values may legitimately be `NA`) |
| `fastani_reference`, `fastani_ani`, `fastani_af` | optional | — | closest reference genome + ANI/alignment fraction |
| `classification_method` | optional | str | how GTDB-Tk reached this call (ANI screen vs. placement, etc.) |
| `msa_percent`, `red_value` | optional | float | alignment coverage, relative evolutionary divergence |
| `note`, `warnings` | optional | str | GTDB-Tk's own free-text caveats — passed through, not parsed further |

**Identifier:** `genome_id`.

**Provenance:** `source_tool` = `GTDB-Tk`.

**Category:** inferred (phylogenetic placement + ANI comparison against
a reference tree — not a direct measurement).

---

## QC

One row per genome — the MIMAG-style aggregate gate. This is the
canonical-layer equivalent of what `bin/merge_qc.py` already computes;
see "Relationship to `merge_qc.py`" below for how the two relate.

| Field | Req? | Type | Notes |
|---|---|---|---|
| `genome_id` / `sample_id` | required | str | |
| `mimag_quality` | required | str | one of `high_quality`/`medium_quality`/`low_quality`/`fail`/`unclassified`, per `assets/qc_thresholds.yml` |
| `pass` | required | bool | **policy, not derivation** — true when `mimag_quality` is in `gate.pass_bands` (`assets/qc_thresholds.yml`), default `[high_quality, medium_quality]`. See below. |
| `checkm2_completeness`, `checkm2_contamination` | optional | float | duplicated from `GENOME` deliberately — this table is meant to be a self-contained gating record |
| `busco_complete_percent`, `busco_single_percent`, `busco_duplicated_percent`, `busco_fragmented_percent`, `busco_missing_percent` | optional | float | independent, ortholog-based completeness estimate — never merged with `checkm2_completeness` (§2 "keep independent evidence sources separate") |
| `kraken2_top_taxon`, `kraken2_top_rank`, `kraken2_top_percent` | optional | str/float | the single highest-covered classified taxon — **a builder-level summarization** of Kraken2's full per-taxon tree (the parser preserves the whole tree; picking a top hit is explicitly builder work, `bin/parsers/common.py` rule H) |
| `barrnap_5s_present`, `barrnap_16s_present`, `barrnap_23s_present`, `barrnap_all_present` | optional | bool | derived from Barrnap's full per-feature table |
| `trnascan_count` | optional | int | non-pseudogene tRNA count, derived from tRNAscan-SE's full per-tRNA table |

**Identifier:** `genome_id`.

**`pass` is a policy decision, deliberately separated from the band.**
It used to be computed as "not `fail` and not `unclassified`", which
silently admitted `low_quality` — a genome with 0% completeness and 0%
contamination classified as `low_quality` and passed, so under
`--qc_gate_mode hard_gate` it reached functional annotation and
comparative genomics. That conflated two different questions: *what MIMAG
band is this genome?* and *should it be analysed?*

`mimag_quality` remains the pure MIMAG call and is unchanged.
`gate.pass_bands` in `assets/qc_thresholds.yml` now answers the second
question explicitly. The default excludes `low_quality`; adding it back is
a one-line config change, made deliberately rather than inherited by
accident. An unrecognised band name is rejected outright, since a typo
would otherwise silently exclude every genome. Both implementations
(`build_qc_table.py` and `merge_qc.py`) read the same setting, and a
parametrised test asserts they agree.

**Relationship to `merge_qc.py`:** `bin/merge_qc.py` (wired into
`modules/local/merge_qc/`, currently production) computes a
similar-shaped summary directly from native tool output, with its own
independent `parse_*()` functions per tool. That duplicates logic that
now properly belongs in `bin/parsers/`
(`docs/ARCHITECTURE_DECISIONS.md` open decision #4) —
`build_qc_table.py` is the corrected-path implementation: it calls
`bin/parsers/*.py` directly rather than re-parsing native output
itself. **Both still exist, and they are now required to agree.** Equivalence was
demonstrated against a real fixture (`docs/FINAL_DEBUG_AUDIT.md` §9): the
union of `build_qc_table.py`, `build_genome_table.py` and
`build_taxonomy_table.py` is a strict superset of `merge_qc.py`'s output,
differing only in column names. Two genuine divergences were found and
fixed — Kraken2 top-hit selection, and MIMAG treatment of missing tRNA
evidence — and parametrised tests in `tests/bin/test_merge_qc.py` now
assert the two agree on every band and top-hit case, so they cannot
silently drift apart again.

Migrating `MERGE_QC`'s wiring over to the canonical builders remains
outstanding: `merge_qc.py` also emits `passed_genomes.tsv`,
`failed_genomes.tsv`, `.xlsx` and `.json`, which the gate and reporting
paths consume, so the swap is a real integration step rather than a
refactor. It is tracked as the remaining duplication in
`docs/FINAL_CORE_RELEASE_AUDIT.md`.

**Category:** computed (the gate decision itself, applying explicit
thresholds) over a mix of predicted (CheckM2) and computed (BUSCO,
Kraken2, Barrnap, tRNAscan-SE) component values.

---

## SSU HETEROGENEITY — intragenomic 16S rRNA variation

One row per genome: `ssu_heterogeneity_table.tsv`, derived from the 16S copies
EXTRACT_16S recovered.

**Contracts:** C-IDENT, C-ABS.

### What this measures, and what it does not

Variation among the 16S rRNA gene **copies within one genome**. This is not
diversity among organisms, and the distinction is not pedantic: intragenomic
variation is a documented source of inflated diversity estimates in amplicon
studies, so the looser name invites precisely the misreading that matters.

**SCIENTIFIC BOUNDARY.** A descriptive QC metric based on observed sequence
differences after deterministic global alignment. It is **not**:

- an evolutionary distance;
- a phylogenetic branch length;
- a model-corrected substitution distance;
- a substitute for structural rRNA alignment;
- evidence, by itself, of taxonomic distinctness.

### Why an extremophile pipeline needs it

A survey of 2,013 complete genomes found intragenomic heterogeneity in 952,
with 87.5% of divergence below 1% — and identified thermophiles and halophiles
as harbouring highly divergent copies, i.e. as the documented exception to that
rule (Sun et al. 2013).

So a copy count alone is insufficient for this clade. Two genomes can each
report three 16S copies while one has identical copies and the other has
several percent divergence, and only the second undermines a single-locus
phylogeny.

### Method

| Setting | Value |
|---|---|
| alignment | Needleman-Wunsch, affine gaps (Gotoh) |
| match / mismatch | +1 / -1 |
| gap open / extend | -10 / -1 |
| distance | uncorrected p-distance |

Every one of these is written into the table as a column, so a file separated
from this document still states how its numbers were made.

**p-distance, pairwise-deletion denominator:**

```
100 x  mismatched columns where BOTH copies carry a nucleotide
       -------------------------------------------------------
       columns where BOTH copies carry a nucleotide
```

**Affine rather than linear gaps.** A linear penalty scores a 20 bp indel as
twenty independent events, which would inflate apparent divergence exactly
where a truncated copy meets an intact one — the case this metric most needs to
get right.

**Gaps excluded from the denominator, reported separately** as
`ssu_max_gap_run_bp`. Without that separation a copy truncated by an assembly
break reads as a highly divergent paralogue, which is a different and much more
interesting biological claim than the data supports.

**No substitution model, deliberately.** With two to five sequences the
transition/transversion and rate parameters cannot be estimated from the data,
so a K2P or GTR correction would be an artifact of imported defaults rather
than a measurement. Raw identity is also what the reference survey reports,
which keeps these numbers comparable to the published figures.

### Columns

| Column | Meaning |
|---|---|
| `ssu_copy_count` | copies recovered |
| `ssu_comparisons` | pairwise comparisons performed |
| `ssu_max_divergence_pct`, `ssu_mean_divergence_pct` | p-distance |
| `ssu_identical_pairs` | pairs identical apart from case |
| `ssu_length_min`, `ssu_length_max` | truncation flag |
| `ssu_max_gap_run_bp` | longest contiguous alignment gap |
| `ssu_representative_id`, `ssu_representative_contig`, `ssu_selection_rule` | provenance, may be empty |
| `ssu_selection_status` | `selected` or `not_selected` |
| `ssu_alignment_method`, `ssu_match`, `ssu_mismatch`, `ssu_gap_open`, `ssu_gap_extend`, `ssu_distance_method` | computational contract |

### Counts are zero; maxima are absent

A single-copy genome forms no pairs. So `ssu_comparisons = 0` and
`ssu_identical_pairs = 0` — both true counts over an empty set — while
`ssu_max_divergence_pct` and `ssu_max_gap_run_bp` are **empty**, because a
maximum over an empty set does not exist. Writing 0 there would be a claim, not
an absence (C-ABS).

### Representative provenance is consumed, not re-derived

`SELECT_REPRESENTATIVE_16S` emits its decision as a TSV, and this builder reads
it. One rule, one implementation: a second copy of the selection logic here
could drift out of step while both continued to look correct.

That module runs in the COMPARATIVE stage, and this is a QC measure, so the
input is optional:

```
EXTRACT_16S
    |--> ssu_heterogeneity          (always)
    `--> SELECT_REPRESENTATIVE_16S  (comparative)
             `--> representative columns, when that stage ran
```

Under `--skip_comparative` the representative columns are blank and
`ssu_selection_status` records `not_selected` — the table does not disappear.

### Reference figures

Five reference genomes: divergence **0.0-0.2717%**, all below 1%. sample5
highest at 4 substitutions in 1472 bp. sample4 carries three copies — two
chromosomal, one on a plasmid — differing by a single base.

### Reference

- Sun DL, Jiang X, Wu QL, Zhou NY (2013) Intragenomic heterogeneity of 16S rRNA
  genes causes overestimation of prokaryotic diversity. *Appl Environ Microbiol*
  79(19):5962-5969.

---

## CAZYME

One row per **(gene, base CAZy family) observation**, unioned across dbCAN's
three annotation tools.

**Source: three per-tool files, not the summary.**

```
diamond.out               DIAMOND hits: E-value, bit score, %identity, EC
dbCAN_hmm_results.tsv     HMMER domain hits: i-Evalue, coverage, coordinates
dbCANsub_hmm_results.tsv  eCAMI subfamily, substrate, coordinates
```

`overview.tsv` is **no longer a data source**. dbCAN documents it as a summary,
and reading it cost three things:

1. **Rows.** It leaves *Recommend Results* as `-` when dbCAN does not call a
   gene a CAZyme, and `dbcan_overview.py` dropped those rows outright. That
   discarded **194 of 413** observations in the reference run — 39-56% per
   genome, hardest on the GH-poorest genomes, i.e. biased against exactly the
   divergent enzymes this project exists to find.
2. **Statistics.** E-value, bit score, percent identity, coverage and alignment
   coordinates exist only in the per-tool files. `overview.tsv`'s own `EC#`
   column is `-` on every row of the reference run while DIAMOND reports real
   EC numbers.
3. **Conflicting calls.** See `family_conflict` below.

**Row universe change, measured on sample4:** 32 rows under 0.4.0, **76** under
0.5.0. Class composition, consensus-only vs all evidence — GH 3 -> 24,
GT 24 -> 37, CE 0 -> 2, PL 0 -> 1. The two zeroes are the clearest case: under
0.4.0 that genome appears to encode no carbohydrate esterases and no
polysaccharide lyases at all. That is a filtering artifact, not a measurement.

**Storage level: `cazy_subfamily`. Union key: `base_family`. These differ, and
the distinction is the point.**

Two suffixes, two different answers:

| Token | Kind | Treatment |
|---|---|---|
| `GH13_49` | official CAZy subfamily — curated, stable across releases | **kept** |
| `GT4_e2133` | dbCAN-sub eCAMI cluster — not curated, not stable, no cross-genome correspondence | **stripped** |

CAZy defines subfamilies precisely *because* family level is functionally
ambiguous: GH13 spans alpha-amylase, pullulanase and cyclodextrin
glucanotransferase. Collapsing `GH13_11`, `GH13_22`, `GH13_26` and `GH13_49`
into one `GH13` column asserts those enzymes are interchangeable. They are not.

The governing asymmetry: **subfamily aggregates to family; family cannot
recover subfamily.** So the canonical table stores the finest scientifically
valid resolution, and coarser views are derived from it — `base_family` is one
groupby away, `cazy_class` one more.

This matches `bin/parsers/dbcan_cgc.py`, so the CAZyme and CGC layers describe
the same enzymes at the same resolution, and mirrors the SULFATASE layer, where
`S1_8` is stored and `S1` derived with C-AGG asserted.

**C-AGG now applies to CAZyme**, asserted in `build_cazyme_matrix.py` before
anything is written and re-derived independently in `validate_canonical.py`.
Measured on the reference run: consensus 50 features, resolved 75 (was 46 / 68
at `base_family`).

**Union key: the BASE family.** Tools report different specificity for the same
domain — HMMER emits `GT81`, dbCAN-sub `GT81_e16`, DIAMOND `GT81`. They are
unioned on class+number with the subfamily stripped, because that is the level
at which they make the same claim; keying on the full token would make all
three appear to disagree. The subfamily is retained as an attribute, from
dbCAN-sub, the only tool that assigns one.

**This is confirmed on real data, and it is real biology, not a parser bug.**
On `sample1`, gene `NZ_CP054707.1_1845` appears twice with the identical family
`GT2`, because dbCAN-sub found two GT2 domains in it — the raw row is
`GT2(20-140)` / `GT2(20-144)+GT2(148-252)` / `GT2` / `3` /
`GT2|GT2`, with the `|` count in *Recommend Results* matching dbCAN_sub's `+`
count. The row count is correct. What is missing is a discriminator: the parser
drops coordinates, so the two rows are indistinguishable and
(`sample_id`, `gene_id`, `cazyme_family`) is **not** unique. Across `sample1`
this is the difference between 98 rows and 101 domains from 3 multi-domain
genes.

**The coordinates are recoverable, from a second file.** `overview.tsv` alone
cannot separate the two rows, but `dbCANsub_hmm_results.tsv` carries proper
`Target From` / `Target To` fields, and for this gene it holds exactly two GT2
records at 20–144 and 148–252 — reproducing the `GT2(20-144)+GT2(148-252)` that
`overview.tsv` shows in its dbCAN_sub column.

`domain_start` / `domain_end` therefore complete the key. An earlier revision
of this contract specified an ordinal `domain_index` on the belief that
coordinates were unavailable; that was wrong, and coordinates are evidence
where an ordinal is bookkeeping.

| Field | Req? | Type | Notes |
|---|---|---|---|
| `genome_id` / `sample_id` | required | str | |
| `gene_id` | required | str | FK to `GENE`/`PROTEIN` |
| `cazyme_family` | required | str | dbCAN's cleaned token (e.g. `"GH13_49"`) — this is the split source, see below |
| `raw_cazyme_hit` | optional | str | dbCAN's fully uncleaned text for the same hit (may carry coordinate ranges, e.g. `"GH13(1-300)"`) — pass-through, kept for traceability, never the split source |
| `cazy_class` | required | str | **builder-derived** from `cazyme_family` — leading letter code (`GH`/`GT`/`PL`/`CE`/`AA`/`CBM`) |
| `family` | required | str | **builder-derived** — the numeric family (e.g. `"13"`) |
| `subfamily` | optional | str | **builder-derived** — the suffix after `_`, in **either** notation: official CAZy (`GH5_4` → `"4"`) or dbCAN-sub eCAMI cluster (`GT81_e16` → `"e16"`). The leading `e` is retained, because `e16` is *not* CAZy subfamily 16. `NA` when the hit has no subfamily |
| `domain_start` / `domain_end` | optional | int | **joined** from `dbCANsub_hmm_results.tsv` (`Target From` / `Target To`) — the domain's position in the protein. `NA` when dbCAN-sub did not call this family on this gene |
| `substrate_evidence` | required | str | why `substrate` holds what it holds: `dbcan_sub` (called, substrate named) · `dbcan_sub_no_substrate` (called, dbCAN reported `-`) · `not_in_dbcan_sub` (family came from dbCAN_hmm or DIAMOND; dbCAN-sub never saw this gene/family) · `dbcan_sub_unpaired` (row counts differed, not paired positionally) · `dbcan_sub_absent` (no result file for this genome). An empty `substrate` cell is ambiguous alone; these are different scientific claims |
| `cazy_subfamily` | required | str | **the canonical storage level** — official CAZy subfamily kept, eCAMI cluster stripped (`GH13_49` → `GH13_49`; `GT4_e2133` → `GT4`) |
| `base_family` | required | str | class+number, all suffixes stripped (`GT81_e16` → `GT81`) — the **union key**, not the storage level. Derived views aggregate to it |
| `unclassified_family` | required | bool | true for CAZy's unclassified buckets (`GH0`, `GT0`, `AA0`). These are **real CAZy designations**, not parse failures, but they name no specific family and must be excluded from family-level composition deliberately |
| `n_tools` | required | int | how many of the three tools called **this family on this gene**. NOT dbCAN's `#ofTools` — see the evidence-tier note |
| `evidence_tools` | required | str | which tools called it, `;`-joined: `DIAMOND` / `dbCAN_hmm` / `dbCAN_sub` |
| `family_source` | required | str | which tool supplied the reported token, by dbCAN's own precedence (dbCAN_sub > dbCAN_hmm > DIAMOND) |
| `consensus_call` | required | bool | `n_tools >= 2`. **Stricter than dbCAN's rule** — see below |
| `family_conflict` | required | bool | true when tools name entirely disjoint families on this gene. Both calls are retained as separate rows |
| `ec_number` | optional | str | EC from DIAMOND's CAZy subject ID. `overview.tsv`'s `EC#` is `-` on every reference row |
| `evalue` / `bit_score` / `percent_identity` | optional | str | DIAMOND alignment statistics, verbatim |
| `hmm_coverage` | optional | str | HMMER coverage, verbatim |
| `substrate` | optional | str | dbCAN-sub's substrate prediction for this domain's subfamily, `;`-joined when dbCAN names more than one. **Not from `overview.tsv`** — see below |
| `cgc_id` | **not yet populated** | — | see "Known gaps" |

**Identifier:** compound (`sample_id`, `gene_id`, `base_family`) — unique by
construction, since the union collapses each gene-family to one row.

Legacy note, retained because it explains a defect: under 0.4.0 the key was
(`sample_id`, `gene_id`, `cazyme_family`), which was *not* unique — a
multi-domain gene repeated it exactly. Rows where dbCAN-sub did not call the family have no
coordinates and remain unkeyed at domain level; that is a documented limit of
the source, not a defect.

**Splitting `cazyme_family` — the exact rule** (implemented in
`build_cazyme_table.py`, tested in
`tests/bin/builders/test_build_cazyme_table.py`): a leading run of letters
is `cazy_class`, the first run of digits after it is `family`, and an
optional trailing `_` + optional `e` + digits is `subfamily`. Examples:
`"GH13"` → class `GH`, family `13`, subfamily `NA`. `"GH13_49"` → class `GH`,
family `13`, subfamily `49`. `"GT81_e16"` → class `GT`, family `81`, subfamily
`e16`. `"CBM50"` → class `CBM`, family `50`. A token that doesn't match this
shape at all is kept with `cazy_class`/`family`/`subfamily` all `NA` and the
original string intact in `cazyme_family` — never dropped, never guessed.

**The eCAMI suffix was a real defect, and it is worth recording why it hid.**
The pattern was originally `^([A-Za-z]+)(\d+)(?:_(\d+))?$` — digits-only in
the subfamily group, which matches CAZy's official notation but not
dbCAN-sub's eCAMI cluster notation. Because a failed match returned `NA` for
*all three* fields, an unrecognised suffix silently discarded the class as
well: **38 of 63 rows (60%) had no `cazy_class`**, which blocks GH/GT/PL/CE/AA/
CBM composition — the project's core analysis. The fix (subfamily group
becomes `e?\d+`) is deterministic and invents nothing; after it, 0 of 63 rows
lack a class. The fixtures had contained only official tokens, so every test
was green throughout.

**Evidence tiers — and why `n_tools` is NOT dbCAN's `#ofTools`.**

dbCAN defines a CAZyme as one "predicted by at least 2 tools" (its own
documentation). Verified against the reference run, that count is **per gene**,
not per family. Four genes across two genomes show what this hides:

```
gene                dbCAN_hmm       dbCAN_sub         DIAMOND  #ofTools  Recommend
NZ_CP039139.1_2673  GH179(34-280)   GH109_e7(35-174)  -        2         GH109_e7
NZ_CP039139.1_2690  GH179(29-352)   GH109_e2(7-271)   -        2         GH109_e2
NC_013922.1_3365    GH179           GH109_e7          -        2         GH109_e7
NC_013922.1_9       GH179           GH109_e7          -        2         GH109_e7
```

HMMER says **GH179**, dbCAN-sub says **GH109** — the tools genuinely disagree.
dbCAN reports GH109 with the appearance of two-tool support and **discards the
GH179 call entirely**; it appears in no dbCAN summary output.

`n_tools` here counts tools **per (gene, family)**, which is the stricter and
more honest measure. Independently validated on two genomes:

```
sample5:  ours 52, dbCAN 56, ours-not-dbCAN 0
sample4:  ours 30, dbCAN 32, ours-not-dbCAN 0
```

Zero false positives in both. Every difference is a case where dbCAN's
gene-level tally credits a single-tool family call with two-tool support.

**These two numbers must never be reconciled.** See C-UNIV.

**`family_conflict` preserves the disagreement.** Both GH179 and GH109 become
rows with `n_tools = 1`, flagged, rather than one being silently dropped. A
disagreement between annotation methods is a finding — and genes where methods
disagree are precisely the divergent proteins a haloarchaeal CAZyme survey
should be examining.

**Label, do not delete.**
dbCAN leaves *Recommend Results* as `-` when only one of its tools fires, and
following that rule as a filter discards a **genome-dependent** fraction of
candidates: measured across the five fixtures, 39% / 47% / 50% / 56% / 47%
overall, and for GH specifically 43% / 55% / **86%** / **77%** / 55%. The two
GH-poorest genomes lose the most, so the filter penalises exactly the divergent
enzymes this project exists to find. Concretely: consensus-only GH per 1000
proteins spans 10-fold (8.5 / 5.0 / 0.8 / 1.2 / 4.3), while all-candidate GH
spans under 3-fold (14.8 / 10.9 / 5.6 / 5.1 / 9.6). The genome *ordering*
holds either way; the *magnitude* is a filtering artifact.

The contract is therefore **label, do not delete**: every candidate row is
kept, and `n_tools` / `evidence_tools` / `family_source` / `consensus_call`
record what dbCAN actually said. A consumer wanting dbCAN's default behaviour
filters on `consensus_call == true` — explicitly, in the analysis layer, where
the choice is visible.

**Accompanying reporting rule.** Any cross-genome CAZyme comparison must report
**both tiers**, with the per-genome `n_tools` distribution as a supplementary
table. A consensus-only figure carries the 86%-vs-43% discard skew and must not
be published alone.

**`substrate` comes from dbCAN-sub, not from `overview.tsv`.** The real
`overview.tsv` has columns `Gene ID` / `EC#` / `dbCAN_hmm` / `dbCAN_sub` /
`DIAMOND` / `#ofTools` / `Recommend Results` — and **no Substrate column**.
dbCAN 4.x wrote one; 5.1.2 does not.

The value is therefore joined from `<genome>/dbCANsub_hmm_results.tsv`, which
is where dbCAN itself gets it. That file is **per protein**, not per CGC and
not per family: `Target Name` is the Prodigal FASTA identifier and `Subfam Name`
carries exactly the token shape `cazyme_family` uses (`GT2`, `AA2_e1`,
`GT81_e16`), with no `.hmm` suffix and no normalisation. So the join is direct
and the value is a genuine tool prediction, requiring no family-inference
caveat.

**The join is 1:1, verified.** Across the reference five-genome run, all **207**
`(gene, family)` groups present in both files have **identical row counts** —
zero mismatches. Where counts match and the overview rows are otherwise
indistinguishable, assigning sorted coordinates in sorted order is the only
self-consistent assignment. Row count is preserved by construction (the builder
adds columns, never rows), which protects the C-COUNT agreement with
`cazyme_matrix`.

Substrate remains **sparse by nature**: 39 of 236 rows carry one in the
reference run, because most subfamilies have no substrate mapping. That is a
real negative, not a failure.

`fam-substrate-mapping.tsv` must **not** be used to back-fill the remainder
without a provenance field marking the value family-inferred rather than
tool-predicted.

**Provenance:** `source_tool` = `dbCAN`, `parser` = `dbcan_overview`
(+ `dbcan_cgc` for `cgc_id`).

**Category:** predicted (HMM/DIAMOND/eCAMI consensus homology
prediction — dbCAN's "recommend results" column is already a
cross-tool consensus call, not a single raw score).

---

## CAZYME MATRICES

Four canonical matrices, produced by `build_cazyme_matrix.py` from
`cazyme_table.tsv`. Each carries a provenance header line recording its tier
and level, so a file can never be read without knowing which question it
answers:

```
# archeaflow cazyme count matrix; tier=consensus; level=base_family
```

| File | Tier | Kind |
|---|---|---|
| `cazyme_matrix.tsv` | consensus | count |
| `cazyme_presence_absence.tsv` | consensus | presence/absence |
| `cazyme_matrix_resolved.tsv` | resolved | count |
| `cazyme_presence_absence_resolved.tsv` | resolved | presence/absence |

**Both tiers are always built.** The CAZYME section requires any cross-genome
comparison to report both, and a rule that depends on someone remembering to
regenerate the other tier will not hold. The unsuffixed names carry the
**consensus** tier, so code that grabs `cazyme_matrix.tsv` without reading this
document gets the conservative, dbCAN-conformant number.

Reference figures on the five-genome run: consensus 214 rows over 46 features;
resolved 418 rows over 68 features.

**Columns are `base_family` by default, and this matters.**
`cazyme_family` carries dbCAN-sub's eCAMI cluster suffix, and an eCAMI cluster
is not a CAZy subfamily — it is a clustering artifact of dbCAN-sub's database.
Measured on the reference run: 140 distinct `cazyme_family` tokens against 68
`base_family`, and **GT4 alone — 49 rows, present in all five genomes — splits
across 33 `cazyme_family` columns**, most holding a single genome.

An ordination, distance or indicator-species analysis over such a matrix
measures eCAMI clustering rather than CAZyme repertoire: two genomes with
homologous GT4 enzymes share no column unless dbCAN-sub assigned the identical
cluster. This is the C-INST failure — a per-instance label used where a
comparable feature is required. Subfamily detail is not lost; it remains in
`cazyme_table.subfamily`, and `--level cazyme_family` still produces the split
matrix on request.

**Contracts:** C-IDENT, C-COUNT, C-PA, C-UNIV.

**Genome universe** is fixed before tier filtering, so a genome whose every
observation a tier removes still keeps a zero-filled row. Both tiers therefore
share a row universe.

**Feature universes differ between tiers** and this is correct, not a defect: a
family seen only in single-tool evidence has no column under `consensus`. Two
tiers must be aligned on the union of their features before being compared cell
by cell.

**C-COUNT applies per tier.** A matrix reconciles against the rows of
`cazyme_table.tsv` *that belong to its own tier*, never against the whole
table.

---

## CGC — CAZyme Gene Clusters

Two canonical matrices, built from `<genome>/cgc_standard_out.tsv` via
`bin/parsers/dbcan_cgc.py`, which exposes two named views of the same file:
`--type genes` (annotation evidence) and `--type membership` (all cluster
members, including unannotated ones).

| File | Answers |
|---|---|
| `cgc_annotation_matrix.tsv` | Which annotation evidence occurs in this genome's CGCs? |
| `cgc_summary_matrix.tsv` | What is the structural CGC repertoire of this genome? |

**Contracts:** C-IDENT, C-COUNT, C-AGGST, C-INST.

**Namespaced columns.** Annotation-matrix columns are
`annotation_type:annotation_hit` — `CAZyme:GH109`, `TC:3.A.1.1.24`,
`SULFATLAS:S1_8`, `STP:TrmB`. The namespace is part of the identifier so two
vocabularies cannot collide on the same token.

**Multi-annotation genes are split, not truncated.** A `Gene Annotation` cell
may carry several annotations joined by `+`, e.g.
`CAZyme|GH13_49+SULFATLAS|S1_8` — a gene that is simultaneously a glycoside
hydrolase and a sulfatase. The parser emits one record per annotation, so both
reach their respective totals. Three such genes occur in the reference run.

**Feature granularity matches the CAZYME layer.** `dbcan_cgc.py` strips
dbCAN-sub eCAMI clusters (`GH109_e7` → `GH109`) while keeping official CAZy
subfamilies (`GH13_49` unchanged) — the same rule `cazy_subfamily` applies
since schema 0.6.0.

**No CGC presence/absence matrix exists, deliberately.** `CGC1`, `CGC2` are
per-genome instance identifiers, not homologous features: `CGC1` in one genome
has no relationship to `CGC1` in another. A P/A matrix over them would look
symmetric with the CAZyme matrices and mean nothing. This is C-INST, and the
absence is the correct design, not an omission.

**Zero-CGC genomes: counts are 0, averages are ABSENT.** Per C-AGGST:

```
n_cgcs = 0               TRUE      total_cgc_length_bp = 0   TRUE (empty sum)
total_genes = 0          TRUE      mean_cgc_length_bp        NA (undefined)
total_cazymes = 0        TRUE      median/max_cgc_length_bp  NA
                                   mean_genes_per_cgc        NA
```

Writing `0.0` into a mean over zero clusters is a false claim, and a downstream
average across genomes would pull that fictitious zero into the result.

**`mean_genes_per_cgc` is asserted**, not assumed, to equal
`total_genes / n_cgcs`. The two are computed by different routes — a per-CGC
mean and a distinct-gene count — and coincide only while no gene belongs to two
clusters. The builder raises if they diverge.

### The identity defect that made this layer empty

Until 2026-08-23, every ArcheaFlow run reported **zero CGCs for every genome**,
and the output was indistinguishable from a genuine biological negative.

Prodigal emits two identifiers for the same gene: `.faa` headers use
`<seqid>_<n>` (`NC_013922.1_1`), the GFF `ID=` uses `<contig_ordinal>_<n>`
(`1_1`). dbCAN attaches CAZyme annotations — computed from the `.faa` — onto
GFF features by protein ID, so the mismatch silently prevented every CAZyme
from being typed in `cgc.gff`. CGC-Finder requires a CAZyme signature plus one
other type to call a cluster, so `cgc_standard_out.tsv` came back header-only
while dbCAN exited 0 and every other output was populated.

The other signature types were unaffected — DIAMOND and HMMER key on the `.faa`
protein ID directly — which is why `total_cgc_info.tsv` held 1297 signature
genes (508 STP, 456 TC, 201 Peptidase, 90 TF, 42 Sulfatase) and **zero
CAZymes**.

Fixed by `modules/local/dbcan_gff_normalize`, which builds the mapping from the
`.faa` headers and asserts FAA↔GFF is a bijection in both directions before
writing. Confirmed by controlled experiment in the 5.1.2 container, one
variable changed:

```
raw Prodigal GFF   ->  0 CAZyme features in cgc.gff,  0 CGCs
normalized GFF     -> 32 CAZyme features in cgc.gff, 13 CGCs   (sample4)
```

Reference figures after the fix: **85 CGCs across five genomes** (19/22/9/13/22),
471 clustered genes, 188 annotation features. Control: `cazyme_table` and
`sulfatase_table` are byte-identical before and after, confirming the change
touched only the CGC path.

This is the third occurrence of the Prodigal dual-ID hazard, after
`gene_table`↔`protein_table` and the `cazyme`→`gene` foreign key. Any new
component that joins Prodigal's GFF to its proteins must reconcile the two
forms explicitly.

---

## CGC GENE TABLE — per-gene cluster membership

One row per gene belonging to a CAZyme Gene Cluster: `cgc_gene_table.tsv`.

**Contracts:** C-IDENT, C-ABS, C-INST.

`cgc_annotation_matrix` and `cgc_summary_matrix` are both genome-level
aggregates. Neither can say what a cluster looks like, or whether a given
sulfatase sits inside one. This table is what makes a CGC a genomic
**neighbourhood** rather than a count.

### Columns

| Column | Meaning |
|---|---|
| `genome_id` | C-IDENT identity |
| `cgc_id` | per-genome instance (`CGC1`, `CGC2`) — see C-INST below |
| `gene_id` | FASTA-form identifier, joins to `gene_table` and `protein_table` |
| `contig_id`, `gene_start`, `gene_stop`, `gene_length_bp`, `gene_strand` | genomic position |
| `gene_type` | dbCAN's primary type call, or empty |
| `n_annotations` | how many annotations the source cell carried |
| `is_cazyme`, `is_transporter`, `is_tf`, `is_stp`, `is_sulfatase`, `is_peptidase` | derived flags |
| `cazyme_family` | canonical notation; `;`-joined if several |
| `sulfatase_token` | e.g. `S1_8`; `;`-joined if several |
| `annotation_raw` | the source cell, unmodified |
| `source_tool`, `parser`, `parser_version`, `run_id` | provenance |

### EVIDENCE SEMANTICS — CAZyme and sulfatase annotations

This table contains multiple annotation evidence paths that must remain
semantically distinct.

**1. CGC-level dbCAN annotation.** `gene_type` is dbCAN's primary gene-type
assignment in the CGC context. It is not a complete representation of every
annotation associated with the gene.

**2. Derived CGC annotation flags.** `is_cazyme` is derived from the dbCAN CGC
annotation context and indicates that the gene was typed as a CAZyme in that
context. `is_sulfatase` is derived from the complete CGC annotation field
rather than from `gene_type` alone. This is necessary because a gene may have
`gene_type = CAZyme` while simultaneously carrying a sulfatase annotation.

**3. Canonical CAZyme evidence.** The canonical `cazyme_table` represents the
ArcheaFlow CAZyme evidence obtained through its configured CAZyme annotation
workflow. It is a separate observation from the CGC-level `is_cazyme` call.

**These evidence paths must not be silently reconciled.** Differences between
CGC `is_cazyme` and canonical `cazyme_table` are retained as observations
rather than treated as errors — the canonical table is a union across DIAMOND,
HMMER and dbCAN-sub, while the CGC context uses dbCAN's own typing, so neither
is a subset of the other by construction.

Similarly, sulfatase detection uses the full CGC annotation content and is not
inferred solely from `gene_type`.

**Worked example.** `NC_013922.1_1157` carries
`CAZyme|GH13_49+SULFATLAS|S1_8`. Its `gene_type` is `CAZyme`. Counting
sulfatases from `gene_type` alone would miss it; `is_sulfatase` does not.

### Unannotated members are rows

dbCAN types only the signature genes and leaves the rest null. Those genes are
members of the cluster and part of its structure, so they appear here with
`gene_type` empty and every flag false. 18 of sample4's 62 clustered genes
carry no annotation; dropping them would silently shorten every locus.

An empty `gene_type` therefore means "dbCAN did not type this gene", not
"missing data" (C-ABS).

### C-INST: `cgc_id` is an instance, not a feature

`CGC1` in one genome has no relationship to `CGC1` in another. The identifier
is meaningful only within `genome_id`, so **no presence/absence matrix over
`cgc_id` exists or should be built** — the same rule that governs
`cgc_annotation_matrix`.

### Family notation

Follows schema 0.6.0: official CAZy subfamilies retained (`GH13_49`), dbCAN-sub
eCAMI clusters stripped (`GH109_e7` → `GH109`). `annotation_raw` preserves the
source cell so nothing is unrecoverable.

### Genomes with no clusters

Contribute no rows. That is an absence of members, not a zero-length member;
the genome-level zero is recorded in `cgc_summary_matrix` (AF-6).

### Reference figures

471 clustered genes across five genomes. CGC counts 19/22/9/13/22 and
sulfatase-in-CGC counts 8/6/1/1/2, both matching `cgc_summary_matrix` — two
code paths computing the same quantities differently and agreeing.

---

## FUNCSCAN

Three per-genome canonical tables — `amp_table.tsv`, `arg_table.tsv`,
`bgc_table.tsv` — registered from validated normalized FUNCScan handoffs by
`bin/builders/build_funcscan_tables.py`. This is the first adapter-sourced
canonical layer: FUNCScan runs in the child harness (ArcheaFlow Adapter Dev),
and the parent has no `bin/parsers/funcscan.py`. The normalized summaries are
shaped by the child's `adapters/funcscan/normalizer.py` (stage 2G-B), then
transported intact by `adapter_result_consumer` into `CANONICAL_DATA`'
`funcscan_handoffs` staging, where this builder registers them into the
canonical tables.

One row per detected record: the capability's own cells are transcribed and
every other capability's cells stay empty (never fabricated). A record may
fill only its own capability's columns; a row that fills another capability's
columns contradicts the normalized contract and is rejected, not trimmed.

**Three tables, one schema convention.**

| File | Capability | Transcribed cells (beyond the shared identity) |
|---|---|---|
| `arg_table.tsv` | ARG — antimicrobial-resistance genes | `contig_id`, `gene_id`, `start`, `end`, `strand`, `gene_symbol`, `gene_name`, `reference_database_name`, `reference_database_version`, `reference_accession`, `resistance_mechanism`, `analysis_software_name`, `analysis_software_version`, `sequence_identity`, `coverage_percentage`, `coverage_depth`, `coverage_ratio` |
| `amp_table.tsv` | AMP — antimicrobial peptides | `contig_id`, `target_id`, `peptide_name`, `peptide_family`, `peptide_gene`, `peptide_source`, `prob_macrel`, `prob_neubi`, `prob_ampir`, `prob_amplify`, `evalue_hmmer`, `pident`, `evalue_dramp` |
| `bgc_table.tsv` | BGC — biosynthetic gene clusters | `contig_id`, `gene_id`, `product_class`, `prediction_tool`, `start`, `end`, `bgc_probability`, `bgc_complete`, `bgc_length`, `mibig_id`, `pfam_domains`, `interpro_id` |

Every row opens with the shared identity
`genome_id, sample_id, feature_id, category, status` — `category` is the
capability name, `status` is the record's normalized status (always
`detected`; the records a child emits normally) — and closes with a fixed
provenance tail (below). A `run_id` column is appended last when the builder
runs under a Nextflow session (`ARCHEAFLOW_RUN_ID`); it is the only value
that differs between identical runs.

**Provenance tail** (all ten columns on every row):

| Column | Meaning |
|---|---|
| `adapter` | `funcscan` |
| `pipeline` | `nf-core/funcscan` |
| `pipeline_version` | the pipeline version the child's run_manifest records |
| `adapter_run_id` | the run id the child's run_manifest records |
| `source_file` / `source_row` | the child's summarized records file and 1-based row the record came from |
| `normalized_records_file` | the records path the run_manifest's stage section declared |
| `source_tool` | `nf-core/funcscan` (matches the parent's `source_tool = tool` convention) |
| `parser` | `funcscan.normalizer` — the child normalizer that shaped the summary stands in for `bin/parsers/<name>.py` |
| `parser_version` | `1.0` |

**Identity.** The genome identity is the id-manifest genome id; the staged
name is mapped through `genome_ids.tsv`, never read from a path or a folder
name. The run_manifest's single declared `sample_id` must agree with the
manifest's genome id — disagreement is a loud error ("identity is
ambiguous"), and a handoff absent from the manifest is refused outright.
CLI/standalone registration (no manifest) falls back to the run_manifest's
own sample_id. **`feature_id` is child-native** (the normalized records'
identifier, e.g. `amp_contig1_pos1`), not a Prodigal gene id; see the
identity caveat under C-IDENT and the Known gaps entry.

**Identity cross-checks are part of registration, not a separate step.** Before
anything is written, the manifest-to-handoff agreement, the fixed-width
records rows, the required columns, each capability's evidence rule
(ARG ≥ one of `gene_symbol`/`gene_name`/`reference_accession`; AMP
`contig_id` and ≥ one probability/evalue; BGC `prediction_tool` +
`contig_id` + `product_class`), and the fill-only-your-capability rule are all
checked; any failure writes nothing (all-or-nothing).

**Scope guard.** Only AMP/ARG/BGC are registerable. A handoff carrying any
other capability (cazyme, sulfatase, cgc, substrate) is a loud failure, not a
skipped table — routing those is a later milestone.

**Consult the child contract for what a record means.** These tables
transcribe the child's validated summary. Ambiguity about whether a hit is an
unintegrated prediction lives upstream (stage 2G-B); the parent registers what
the child declares, with the evidence rules re-asserted here so a summary not
produced under those rules cannot register malformed rows as if it were.

Reference figures: **none on real runs yet** — 2G-C was wired behind a
stub-guarded path and validated on module and unit fixtures. Real-run figures
land with adapter integration.

---

## MAG

`mag_table.tsv` — one row per binned genome (MAG), registered from a validated
normalized nf-core/mag handoff (MAG05-C) by
`bin/builders/build_mag_table.py`. Its architecture mirrors FUNCSCAN: MAG05
runs in the child harness (ArcheaFlow Adapter Dev) and the parent has no
`bin/parsers/mag.py`. Only a magic handoff whose `run_manifest.yml` declares
`manifest_version: "1.1"` plus a `mags` list is transported by
`adapter_result_consumer` into `CANONICAL_DATA`'s `mag_handoffs` staging. A
v1.0-era MAG envelope is validated but not transported — v1.0 tolerance is the
adapter parser's job (docs/ADAPTER_INTEGRATION_ARCHITECTURE.md), and the
parent refuses to register a handoff that could silently lose the newly
contractual v1.1 fields (`pipeline_version`, `run_id`, the per-MAG stage
evidence). The frozen contract is `core/canonical/schemas/mag.schema.yml`.

**Frozen 23-column schema** (columns 1–7 are the identity/ownership block and
are required on every row; 8–23 are optional and stay empty when evidence is
absent — never fabricated):

| # | Column | Meaning |
|---|---|---|
| 1 | `genome_id` | the parent genome the binned genome belongs to (id-manifest genome id — a MAG's own `genome_id` is never read) |
| 2 | `sample_id` | canonical genome sample id |
| 3 | `mag_id` | the child's bin id |
| 4 | `bin_fasta` | the MAG FASTA path, normalized-root relative |
| 5 | `source_assembly` | the assembly the bins came from, as `assembly/<sample>/<sample>.contigs.fa` |
| 6 | `pipeline` | `nf-core/mag` |
| 7 | `pipeline_version` | the pipeline version the handoff records |
| 8 | `binner` | the binning tool the child ran |
| 9 | `assembler` | the parent MAG05 assembler choice (`params.mag_assembler`) — the only seam; never inferred |
| 10 | `run_id` | the MAG05 sub-run id the handoff declares — NOT the parent session stamp, so `check_provenance`'s run-id cross-check excludes `mag_table` |
| 11 | `native_bin_id` | the child's intra-run bin identifier |
| 12 | `completeness` / 13 `contamination` | the child's CheckM completeness/contamination (blank when QC left no evidence) |
| 14 | `binqc_status` | `SKIPPED` exactly when that MAG's QC produced no evidence; blank when it ran |
| 15 | `mag_qc_status` | `ASSESSED` exactly when the handoff carries this MAG's normalized QC record (so 12/13 are transcribed); `UNASSESSED` when it does not (so both stay empty). Never a pass/fail — see below |
| 16 | `classification` | the GTDB-Tk taxonomy string |
| 17 | `taxonomy_status` | `SKIPPED` exactly when the handoff carries no taxonomy evidence; blank when it ran |
| 18–21 | `taxonomy_framework` / `taxonomy_tool` / `taxonomy_database` / `taxonomy_database_release` | the GTDB framework/tool/database/release (e.g. `GTDB` / `GTDB-Tk` / `GTDB` / `R232`) |
| 22 | `taxonomy_marker_set` | the marker set (e.g. `ar122`) |
| 23 | `taxonomy_tool_version` | always empty — no producer exists |

**Identity.** The key is `(genome_id, mag_id)`, unique table-wide. Genome
identity comes from the id-manifest only; the handoff's own `genome_id` is
never read, and a mags entry that smuggles a disagreeing `genome_id` is a loud
"cannot replace the parent genome identity" error. The manifest's single
declared `sample_id` must agree with the manifest's genome id, and a handoff
absent from the manifest is refused.

The published dataset must also be checkable *after the fact*, so
`CANONICAL_TABLES` republishes the id-manifest it was given as
`canonical/genome_ids.tsv` and `check_mag_tables` validates `mag_table` rows
against **that manifest, not `genome_table`**. `genome_table` only holds
samples that produced a QUAST+CheckM2 row, so a raw-reads sample that was
binned into MAGs is legitimately absent from it while still being a real,
identified sample — validating against `genome_table` failed a correct C.1 run
for `Guerrero_A5_2M`. A MAG `genome_id` outside the manifest is a contract
violation, and an absent manifest is a `FAIL`, not a `SKIP`: a MAG row whose
identity cannot be checked is not a MAG row that has been verified. The
FUNCSCAN subset-identity check uses the same manifest for the same reason.

**Quality state is explicit, and "recovered" is not "assessed".** MAG05
recovers a bin whatever its quality, so every recovered bin is registered. What
the parent must not do is let an unmeasured bin be indistinguishable from a
measured one: before 1.2 a bin with no QC evidence was identifiable only by an
empty `completeness`/`contamination` pair, which is exactly what a QC-passed MAG
with unrecorded values would also look like. `mag_qc_status` (1.2, additive)
closes that gap:

| Value | Meaning |
|---|---|
| `ASSESSED` | the handoff carries this MAG's QC record, so `completeness` and `contamination` are transcribed from it |
| `UNASSESSED` | it does not, so both value columns stay empty |

The vocabulary is closed, and the verdict is a measurement state, **never a
pass/fail**: MIMAG thresholds are a C.2 decision and no run performed one, so
no row may carry a quality verdict. `check_mag_tables` enforces the agreement
in both directions — an `UNASSESSED` row with a value is a fabricated
measurement, an `ASSESSED` row without both values claims evidence that is not
there, and a verdict that contradicts `binqc_status` is refused.

The verdict is derived **only** from the presence of the QC record. It is never
read off nf-core/mag's own BUSCO step: that is a binner self-check, not the
MIMAG quality gate, and in the C.1 run the unassessed fragments reported 2.6%
and 10.3% complete through it. Restating that as canonical completeness would
report a binner diagnostic as a quality assessment.

**Evidence rules are stage-level, and a missing stage is stated, not bluffed.**
The binary mapping decision of the stage where a Q/C tool ran (`qc_tool`,
`binqc_tool`) never reaches the parent, so a *per-MAG* QC row is required
evidence whenever QC ran: `qc/<sample>/<mag_id>_qc.tsv`, strictly parsed as
one `mag_id \t completeness \t contamination` row whose `mag_id` must match.
`binqc_status` is `SKIPPED` exactly when that file is absent, and
`mag_qc_status` is `UNASSESSED` in the same case. Taxonomy ran exactly when the manifest
carries a `taxonomy:` block, in which case it must also carry the summary
(`taxonomy/<sample>/gtdbtk.ar122.summary.tsv`) covering every MAG and the
optional `taxonomy_metadata.yml`; metadata values that disagree with the
manifest's `taxonomy:` block are an error. `taxonomy_status` is `SKIPPED`
exactly when the handoff declares no taxonomy evidence.

**Paths.** Every table-referenced file is normalized-root-relative with
containment and existence checks; absolute or `..`-escaping paths are refused.
`source_assembly` follows the layout convention above and must exist whenever
the handoff declares MAGs.

**Header-only zero is data, not absence.** A v1.1 handoff whose `mags` list is
validated empty registers a header-only `mag_table.tsv` (C-ABS), exactly like
an empty FUNCSCAN BGC summary — the adapter seam ran and found nothing, which
is distinct from the adapter seam never having run. When the seam did not run,
no MAG table is written at all (AF-6). MIMAG pass semantics are not invented
anywhere in this layer.

**Consult the child contract for what a bin means.** These tables transcribe
the child's validated normalizer. Ambiguity about binning quality itself lives
upstream; the parent asserts the evidence rules above and refuses anything that
cannot register under them.

**Reference figures — real C.1 run (`mag_only_run_03`, 2026-09-26).** One
raw-reads sample (`Guerrero_A5_2M`) produced three recovered bins from
nf-core/mag 5.5.0 with the contamination stage disabled, so **all three rows
are `UNASSESSED`** with empty `completeness`/`contamination` and
`binqc_status=SKIPPED`; `taxonomy_status=SKIPPED` (GTDB-Tk skipped). The three
MAGs register against an id-manifest of 5 entries while `genome_table` holds
only the 4 QUAST+CheckM2 genomes — the case that made the manifest, not
`genome_table`, the correct reference universe. Validated green at
`75 passed, 0 failed, 1 skipped`.

---

## SULFATASE

One row per SulfAtlas DIAMOND hit, from `<genome>/diamond.out.sulfatlas`
(dbCAN 5.x) or `diamond.out.sulfatase` (4.x), via
`bin/parsers/dbcan_sulfatase.py`.

**Filename note.** The real dbCAN 5.x filename is `.sulfatlas`, not
`.sulfatase`. Three legacy scripts each guessed a different spelling and would
have silently reported zero sulfatases. Both are searched; finding both for one
genome is an error, not a silent choice.

**Two subfamily fields, and only one is a feature.**

| Field | Example | Use |
|---|---|---|
| `sulfatase_family` | `S1` | family-level feature |
| `sulfatase_subfamily` | `8` | descriptive only — **never a matrix column** |
| `sulfatase_subfamily_token` | `S1_8` | the subfamily-level feature |
| `subfamily_assigned` | `False` for a bare `S3` hit | whether dbCAN named a subfamily |

A SulfAtlas subfamily number is meaningful only within its family: an `8` from
S1 and an `8` from S3 are unrelated enzymes. Pivoting on the bare number merges
them into one column — the C-INST failure. The level is therefore not offered
by the matrix builder at all.

**Bare family hits are kept at family resolution.** dbCAN reports some hits as
a plain `S3` or `S4` with no subfamily. Their subfamily-level token is the
family itself, so they appear in both matrices. Measured on sample4: 3 of 92
rows. An earlier builder dropped them from the subfamily matrix only, giving a
family total of 92 against a subfamily total of 89 — two canonical artifacts
from one table disagreeing by construction.

**Provenance:** `source_tool` = `dbCAN`, `parser` = `dbcan_sulfatase`.

**Category:** predicted (homology).

**Note on E-values.** Values such as `3.2199999999999996e-45` come from dbCAN
that way; the float round-trip happens upstream. The parser reads with
`dtype=str` and preserves the string exactly. Do not "correct" it.

**Note on the `Database` column.** dbCAN 5.x writes 11 columns including
`Database = SULFATLAS`. The parser treats it as optional and, when absent,
leaves it missing rather than inferring a value.

Reference figures on the five-genome run: **387 rows, 36 subfamily tokens,
3 families** (S1 dominant).

---

## SULFATASE MATRICES

Four canonical matrices, produced by `build_sulfatase_matrix.py` from
`sulfatase_table.tsv`, each carrying a provenance header recording its level:

| File | Level | Kind |
|---|---|---|
| `sulfatase_matrix.tsv` | subfamily token | count |
| `sulfatase_presence_absence.tsv` | subfamily token | presence/absence |
| `sulfatase_family_matrix.tsv` | family | count |
| `sulfatase_family_presence_absence.tsv` | family | presence/absence |

**Contracts:** C-IDENT, C-COUNT, C-PA, **C-AGG**.

**C-AGG is asserted, not assumed.** `build_sulfatase_matrix.check_aggregation()`
raises before writing anything if any family count fails to equal the sum of
its subfamily tokens, naming the offending genome and family. Family membership
is taken from the table rather than from string prefixes, because a token such
as `S1_4.1.1` is not safely matched by prefix logic.

**Genome universe** comes from the genomes whose output was *read*, not from
those that produced rows, so a genome with zero sulfatase hits keeps a
zero-filled row. A genome silently absent from the matrix is indistinguishable
from one never analysed (AF-6).

**A count is hits, not distinct proteins.** One protein matching several
SulfAtlas entries contributes several rows. Use `target_id` in
`sulfatase_table.tsv` where distinct proteins are what an analysis needs.

---

## SUBSTRATE

One row per (gene, predicted substrate) pair.

| Field | Req? | Type | Notes |
|---|---|---|---|
| `genome_id` / `sample_id` | required | str | |
| `gene_id` | required | str | FK to `GENE`/`PROTEIN` |
| `substrate` | required | str | dbCAN's substrate prediction, exactly as written |
| `cazy_family` | optional | str | the `CAZYME.cazyme_family` this substrate call is associated with, when the source row had one |

**Identifier:** compound (`sample_id`, `gene_id`, `substrate`).

**Provenance:** `source_tool` = `dbCAN`, source file =
`<genome>/dbCANsub_hmm_results.tsv`. **Not `dbcan_overview`** — that parser
reads `overview.tsv`, which under 5.1.2 has no substrate column at all.

**`substrate_matrix.tsv` and `CAZYME.substrate` will not sum to the same
number, and must not be reconciled.** They are built from different row
universes with different counting units. Three independent reasons, all
measured on the reference run:

1. **Row universe.** `substrate_matrix` reads *every* dbCAN-sub hit;
   `cazyme_table` derives from `overview.tsv`'s *Recommend Results*, already a
   cross-tool consensus. Of the groups present, **25** appear only in dbCAN-sub
   (substrate evidence the consensus discarded) and **24** only in the overview
   (families called by dbCAN_hmm or DIAMOND that dbCAN-sub never saw).
2. **Counting unit.** The matrix counts **unique proteins** per substrate; the
   table is **per domain row**. A protein with two chitin-bearing domains counts
   once in the matrix and twice in the table.
3. **Multi-label handling.** A group with several substrates fans out to one
   count each in the matrix, but stays in a single `;`-joined cell in the table.

Reference figures: 44 assignments in the matrix, 39 table rows carrying a
substrate. Neither is wrong. `substrate_evidence` is what lets a reader tell
which rows are in which universe.

**Category:** predicted.

---

## TAXPROFILER — read-level taxonomic profiles

Two canonical tables — `taxonomic_profile_table.tsv` and
`taxonomic_profile_status.tsv` — are registered from validated
nf-core/taxprofiler 2.0.1 handoffs by `bin/builders/build_taxprofiler_table.py`.
Taxprofiler classifies the **reads** of a sequencing sample; it is the
read-level counterpart of the MAG layer, not a second view of it.

**Read-level taxonomy is not MAG-level GTDB-Tk taxonomy.** `TAXONOMY` places
assembled bins on the GTDB tree with GTDB-Tk. Taxprofiler instead assigns
individual reads to reference taxa with Kraken2 (optionally re-estimated by
Bracken) against one database identified by its `db_name`. The two are
independent evidence streams with different reference databases, reference
trees and counting units (reads versus genomes). They are never summed,
joined by rank, or treated as agreeing: an unclassified read is not an absent
MAG, and a MAG can be classified while its sample's reads are not (and vice
versa). The parent does not compare them.

**Canonical files and frozen columns.**

- `taxonomic_profile_table.tsv` — one row per
  `(genome_id, tool, db_name, taxon_id)`:
  `genome_id, sample_id, tool, db_name, taxon_id, count, count_semantics,
  pipeline, pipeline_version, run_id, source_file, profile_status`.
- `taxonomic_profile_status.tsv` — one row per
  `(genome_id, tool, db_name)`:
  `genome_id, sample_id, tool, db_name, status, taxa_count, total_count,
  count_semantics, pipeline, pipeline_version, run_id`.

Those column lists are frozen. `count` is a string cell transcribed verbatim
(normally a base-10 integer) and `total_count` is the same integer sum over
the profile's rows; `taxa_count` is the number of distinct non-empty
`taxon_id` values.

**Count provenance.** `count` is transcribed verbatim from the child's
normalized taxpasta standardisation of the native Kraken2/Bracken report; it
is never recomputed, rounded or rescaled here. `count_semantics` is the
closed vocabulary the handoff declares: `classified_reads` for Kraken2 clade
read counts, `estimated_reads` for Bracken's re-estimated read counts. Counts
are integers and non-negative; a relative abundance is a loud error, never
accepted as an integer count. `source_file` is the handoff-relative evidence
copy of the native taxpasta table and is verified to resolve inside the
handoff.

**Sample/genome identity.** `genome_id` is the id-manifest id (parent
meta-authoritative) and `sample_id` is the sample the child handoff declares;
the two must agree, and each handoff contributes only rows whose `sample_id`
equals the one its manifest declares. A row claiming another sample is a
cross-sample leak and a hard failure, never a silent filter. For a
single-sample read-level run the identity key is the sequencing sample
itself, so `genome_id == sample_id` is the normal case.

**Child sub-run identity versus parent run identity.** `run_id` is the
**child** nf-core/taxprofiler sub-run's id, recorded in the child's
`run_manifest.yml`. It is distinct from the parent ArcheaFlow run id
(`ARCHEAFLOW_RUN_ID`); because this frozen column is already occupied by the
child id, the parent run id is not stamped alongside it. A child re-run stays
traceable without rewriting parent identity. The parent's shared staging
directory name (`<sample_id>.taxprofiler`) is child-owned and is never used
to derive identity.

**Status vocabulary and meaning.** `status` (and `profile_status` in the
profile table) is a closed vocabulary:

| Status | Meaning |
|---|---|
| `SUCCESS` | the stage ran and the profile carries at least one non-zero count |
| `NO_HITS` | the stage ran but every transcribed count is zero (a validated zero, not an absent profile) |
| `SKIPPED` | the stage did not run (e.g. Bracken disabled); the profile is inert and never counted as a zero hit |

`FAILED` is deliberately absent: a failed child never passes the dispatch
gate, so it never reaches canonical registration. A header-only records file
is a validated zero (`NO_HITS` when the stage ran); a missing header, a
missing records file, or a records/status contradiction is a loud error.

**Single-sample and multi-sample behavior.** nf-core/taxprofiler runs once
per request and its normalized output directory is run-wide: each
`profiles/*.records.tsv` contains the rows of every sample in that run. The
adapter's `adapter_result_consumer` splits that run-wide evidence into one
per-sample handoff per id-manifest sample, copying each records file and
retaining only rows whose `sample_id` equals the handoff's declared sample,
keeping the original header (and a header-only file for a zero-taxa sample).
Single-sample output follows the same path — a one-row universe — rather than
a special case. The run-wide normalized directory is never modified.

**MVP limitation — one Kraken2/Bracken database pair.** The MVP supports one
database that carries both the Kraken2 index and the Bracken k-mer
distributions, requested as a single `bracken` database row: nf-core/taxprofiler
runs the Kraken2 step of a Bracken job itself, so that one row yields both the
Kraken2 report and the Bracken re-estimation. `--taxprofiler_kraken2_db` and
`--taxprofiler_bracken_db` must therefore name the same directory. The
adapter rejects a dedicated `kraken2` row that shares its `db_name` with the
`bracken` row, because taxprofiler 2.0.1 then runs Bracken twice and fails
its `TAXPASTA_MERGE` step on duplicate output names. Parameter validation also
rejects a second Kraken2 or Bracken row: the normalizer keys stage state by
tool, so a second pair could silently overwrite the first pair's status
semantics. Multi-database support is a later milestone, not a silent
extension.

**Scope — paired-end Illumina.** MVP scope is Illumina paired-end short reads
only. `instrument_platform` must be declared explicitly as `ILLUMINA` and is
never inferred from filenames; long-read and other platforms are rejected at
input validation rather than run under undefined semantics. `run_kraken2`,
`run_bracken` and `run_profile_standardisation` must be enabled and
standardised output must be taxpasta TSV. Taxpasta metadata columns requested
with `taxpasta_add_*` are excluded from sample-column detection and require an
explicit `taxpasta_taxonomy_dir`.

Reference figures: **none on real data** — this layer was validated on module
and unit fixtures, not against a real biological database or dataset. No
validation against real Kraken2/Bracken databases is claimed.

---

## Known gaps

Stated here rather than silently left out of the tables above, per the
project rule against fabricating fields:

- **`CAZYME.confidence` — CLOSED, and renamed.** The column this gap was
  describing is dbCAN's `#ofTools`, and it is present in the real 5.1.2
  `overview.tsv`. It is now captured as `n_tools`, alongside
  `evidence_tools`, `family_source` and `consensus_call` (see the CAZYME
  section). It was deliberately *not* named `confidence`: a count of agreeing
  tools is not a confidence score, and naming it one would invite readers to
  treat it as a probability.
- **`CAZYME.cgc_id`** — an earlier version of `build_cazyme_table.py`
  tried to join this in from `dbcan_cgc.py`'s gene-level output. That
  parser's `GENE_ID_ALIASES`/`GENE_ANNOTATION_COLS` don't currently
  capture a per-gene CGC-cluster-id column at all — verified by
  running it against a real `cgc_standard_out.tsv`-shaped fixture (see
  `tests/bin/builders/`), which came back with `gene_id`/
  `annotation_type`/`annotation_hit`/`raw_hit` and nothing identifying
  *which* cluster. The join was removed rather than shipped
  non-functional. A real fix is a `dbcan_cgc.py` change (capture
  whichever column identifies the CGC number per gene row), not a
  builder-layer one.
- **`PROTEIN.molecular_weight` / `.theoretical_pi` / `.gravy` /
  `.amino_acid_composition`** — explicitly Priority-16 (Python
  analysis layer) work per the project's own phase ordering ("only
  after the canonical layer is stable"). `build_protein_table.py`
  intentionally stops at `sequence_length`.
- **No `DISTANCE`/ANI entity** — Mash and FastANI produce
  genome-genome pairwise distance/ANI matrices, which don't fit the
  seven per-genome-row entities above (they're relational, one row per
  *pair* of genomes, not per genome). Out of scope for the "at
  minimum" list this document was asked to cover; a natural 8th entity
  if/when a comparative-genomics builder is written.
- **`seqkit`, `mash`, `fastani`, `cdhit` parsers don't exist yet**
  (`bin/parsers/README.md`). None of them block a canonical entity
  above — `seqkit` would be a second, redundant source for `GENOME`'s
  assembly-structure fields (QUAST already covers them); `mash`/
  `fastani` feed the not-yet-defined `DISTANCE` entity; `cdhit` has no
  Nextflow module yet either. Writing these parsers before something
  needs their output would be exactly the "add parsers to fill
  directories" anti-pattern the project brief warns against.
- **No machine-enforced schema validation** (e.g. a `pandera`/
  JSON-Schema layer under a prospective `assets/schemas/`, referenced
  in a comment in `subworkflows/local/input_validation.nf`). This
  document is the schema of record for now; enforcing it at
  builder-runtime (failing loudly if a required column is missing or
  the wrong dtype) would be a natural extension of
  `bin/builders/common.py`, not a new parallel system — not built in
  this pass since nothing downstream consumes these tables yet to
  create pressure for it.
- **FUNCSCAN — only AMP/ARG/BGC are routed.** 2G-C registers exactly the
  three capabilities above. A FUNCScan handoff carrying cazyme,
  sulfatase, cgc or substrate is refused loudly rather than partially
  registered; routing those capabilities into canonical tables is a
  later milestone.
- **FUNCSCAN `feature_id`s are child-native.** They are the normalized
  records' identifiers (`amp_contig1_pos1`), not Prodigal gene ids, so a
  FUNCSCAN row cannot be joined to `GENE`/`PROTEIN`/`CAZYME` today. An
  equivalence mapping to Prodigal features (or a documented decision that
  none exists) is work after 2G-C; until then the C-IDENT caveat stands.

## Cross-cutting invariants

The entity sections above define what each *column* means. These define what
must stay true *between* tables — the properties no single entity definition
can express, and the ones a validator can check mechanically.

Each has an ID so a failure can be cited.

### C-IDENT — identity

```
∀ rows r:  r.genome_id ∈ id_manifest.genome_id
∀ rows r:  r.genome_id ≠ ∅
```

`genome_id` never derives from a path, a staged filename, a folder name or a
glob ordering. A duplicate `genome_id` is an input error, never silently
deduplicated downstream.

**The reconciliation that must happen before any gene-level identity check.**
Prodigal uses two ID schemes by design: FASTA headers are `<seqid>_<n>`
(`NZ_CP054707.1_1079`) while the GFF attribute is `ID=<contig_ordinal>_<n>`
(`ID=1_1079`). A raw set-diff of the two always fails and means nothing — the
check must map contig ordinal → seqid first. dbCAN's `overview.tsv` `Gene ID`
uses the FASTA form, which is what the canonical chain needs.

Verified on real data for `sample1`: all 3186 Prodigal proteins map 1:1 to GFF
CDS features after that mapping, and every gene in dbCAN's `overview.tsv`
exists in the protein set. This correspondence had previously been assumed
rather than asserted.

**Asserting it found a live defect.** Run across all five genomes, the
documented `(sample_id, gene_id)` key joined **0 of 18,009** `GENE` rows to
`PROTEIN`, because `GENE` was built from the GFF form while `PROTEIN` and
`CAZYME` use the FASTA form. Corrected in `build_gene_table.py`; see the GENE
section. The lesson generalises: a foreign key that nothing currently joins on
is a foreign key nothing has ever tested.

**FUNCSCAN tables are deliberately outside the strict equality check.** The
FUNCSCAN tables cover a *subset* of the id-manifest genomes — only those with
a SUCCESS adapter envelope and a transported handoff — so adding them to
`check_identity`'s reference-universe equality would fail on any run where an
adapter stage was skipped, and their `feature_id`s are child-native, not
Prodigal genes. `check_funcscan_tables` instead asserts, for each FUNCSCAN
table, that every row's `genome_id` is in the identity reference (a subset
relationship), and the known-gaps FUNCSCAN entry records the consequence: a
FUNCSCAN row cannot be joined to `GENE`/`PROTEIN` until an equivalence mapping
exists. The MAG table is the same shape of exception: `check_mag_tables`
asserts the subset relationship and its `(genome_id, mag_id)` key is
child-native (a bin, not a genome), so it too stays outside the strict
equality check.

**Non-canonical reporting adapters are excluded from contract registration
(AF-8).** `multiqc_rna_qc` (`build_multiqc_rna_qc.py`) is a reporting adapter:
it compresses BARRNAP / tRNAscan-SE / 16S output into a MultiQC custom-content
YAML for the separate MULTIQC process and never writes into `canonical/`. It is
deliberately not a canonical artifact, downstream analysis must not depend on
it as one, and `test_every_builder_has_a_data_contract_entry` exempts it by
name.

### C-COUNT / C-PA — count and presence/absence matrices

For every count matrix and its presence/absence counterpart:

```
P/A[i,j] = 1  if COUNT[i,j] > 0
P/A[i,j] = 0  otherwise

rows(P/A)    == rows(COUNT)      same genomes, same order
columns(P/A) == columns(COUNT)   same features, same order
values(P/A)  ⊆ {0, 1}
values(COUNT) ⊆ ℕ₀               no NaN — an unobserved pair is 0
```

A genome with zero observations still gets a row, **provided the stage ran**
(C-ABS governs the case where it did not).

This is the reference case for a `validate_matrix_pair(count, pa)` utility that
does not yet exist; the invariant is currently checked by ad-hoc snippets,
which is exactly the fragility it should replace.

### C-AGG — hierarchical aggregation

Where a hierarchy exists (subfamily → family):

```
family_count[f] = Σ subfamily_count[s]   for all s mapped to f
```

The family level is **derived**, never independently parsed. If the two
disagree, the family artifact is wrong by construction. Subfamily suffixes are
never collapsed — see the CAZYME splitting rule for why `e16` ≠ `16`.

### C-ABS — absence is not zero

```
stage skipped         →  artifact ABSENT
stage ran, zero hits  →  artifact PRESENT, zero-valued
```

An absent artifact says no observation was attempted. A zero-valued artifact is
a positive finding. Collapsing the two destroys information that cannot be
recovered from the output tree.

**A live inconsistency between layers.** The `DBCAN` module deliberately treats
a header-only `overview.tsv` as a valid zero-hit biological result — its
comments record that an earlier `[ ! -s ]` check was wrong for exactly that
reason. But `build_cazyme_table.py` raises
`ValueError("All dbCAN overview files parsed to zero CAZyme hits")`. Only one
of these can be right, and C-ABS says it is the module. This only bites when
*every* genome is empty, but the two layers currently disagree about what zero
means. It is real: `sample1`'s `cgc_standard_out.tsv` is header-only (85 bytes)
with a 0-byte `CGC.faa` — a genuine zero-CGC archaeon, not a failure.

### C-INST — instances are not features

A feature comparable across genomes may be a matrix column. An instance local
to one genome may not.

`GH13` is homologous across genomes; `CGC1` is a per-genome instance that
happens to sort first. A `CGC1`/`CGC2` presence/absence matrix would look
symmetric with the CAZyme matrices and mean nothing.

**This is why no generic CGC presence/absence table is specified, and the
absence is deliberate.** The meaningful cross-genome CGC representations are
annotation-feature presence (with the vocabulary namespaced into the column
name — `CAZyme:GH13`, `TC:3.A.1…`, `SULFATLAS:S1_7`, `PEPTIDASE:M24…`, so two
vocabularies cannot collide on the same token) and structural aggregates
(`n_cgcs`, `total_genes`, `mean_genes_per_cgc`, length statistics). If a future
contributor proposes a CGC P/A matrix for symmetry with the CAZyme tables, this
paragraph is the answer.

### C-UNIV — comparable universes

Two canonical artifacts may only be compared or reconciled when they share a
row universe and a counting unit. Where they do not, the contract must say so
explicitly and the tables must carry a column that lets a reader tell them
apart.

The live case is `substrate_matrix` (all dbCAN-sub hits, counted per protein)
versus `cazyme_table.substrate` (consensus rows, counted per domain). Both are
correct; summing one against the other is not. `substrate_evidence` is the
distinguishing column.

The general hazard: two tables from the same run, over different universes,
with nothing in either saying so. Anyone who compares them gets a discrepancy
and no way to find out why — and the natural response is to "fix" the one that
looks lower.

### Validators

Each invariant should be a function, not a habit. None are written yet:

| Validator | Enforces |
|---|---|
| `validate_identity(table, manifest)` | C-IDENT |
| `validate_matrix_pair(count, pa)` | C-COUNT, C-PA |
| `validate_aggregation(sub, fam, mapping)` | C-AGG |
| `validate_absence(canonical_dir, run_manifest)` | C-ABS |
| `check_funcscan_tables(tables, report, canonical_dir)` (`tests/contracts/validate_canonical.py`) | FUNCSCAN: subset identity vs the run's id-manifest (`genome_ids.tsv`), status discipline, category-per-column, provenance required |
| `check_mag_tables(tables, report, canonical_dir)` (`tests/contracts/validate_canonical.py`) | MAG: frozen 23-column header, `(genome_id, mag_id)` key uniqueness, nf-core/mag identity, `binqc_status`/`taxonomy_status` discipline (`""` ran / `SKIPPED` no evidence), `assembler` seam intact, `mag_qc_status` verdict discipline (closed vocabulary, consistent with the evidence and with `binqc_status`), subset identity vs the run's id-manifest (`genome_ids.tsv`, absent = FAIL) |

`validate_matrix_pair` is the one to write first: it applies to every count/PA
pair in the system and replaces the snippets currently doing the job by hand.
`check_funcscan_tables` and `check_mag_tables` are the only validators written
so far besides the ad-hoc matrix snippets that predate this table.

---

## COMPARATIVE

`build_comparative_tables.py` (`archeaflow_build.py comparative_tables`) turns
native MASH and FastANI output into the three canonical comparative artifacts
`mash_table.tsv`, `fastani_table.tsv` and `comparative_summary.json`, all under
`canonical/`. Identity comes exclusively from the `comparative_ids`
id-manifest (`genome_id<TAB>staged_filename`) staged alongside; native
filenames in MASH/FastANI rows are resolved through it, and a pair naming a
file outside the manifest is a loud error, never a skipped row.

**Row universe (both tables).** Every ordered pair `(genome_i, genome_j)` of
id-manifest genome ids, taken over manifest ids sorted deterministically
(cartesian product, ordered). No pair from outside the manifest, and no pair
missing: either is a build failure, so the matrices are complete by
construction.

### mash_table.tsv

- **Identifier / key** — the pair `(genome_i, genome_j)`.
- **Columns** — `genome_i`, `genome_j` (canonical genome ids), `mash_distance`,
  `p_value`, `shared_hashes` — all transcribed verbatim from the native MASH
  row (values kept as the tool wrote them).
- **Value domain** — MASH distance / p-value / shared-hash counts as emitted.
- **Sort order** — manifest-sorted pair order; stable across runs.
- **Missing-value semantics** — no `NA` rows exist: completeness failure is a
  loud error, so a present table is a complete table.
- **Identity source** — the `comparative_ids` id-manifest only; never a
  filename.
- **Provenance** — `comparative_summary.json` records `schema_version`,
  `parser_version`, `genome_ids`, `n_genomes`, expected/observed pair counts
  and the `sha256` of each emitted TSV.

### fastani_table.tsv

- **Identifier / key** — the pair `(genome_i, genome_j)`.
- **Columns** — `genome_i`, `genome_j`, `ani`, `aligned_fragments`,
  `total_query_fragments`, `status`.
- **Value domain** — `status` is `OK` (the three numeric fields carry values)
  or `NO_RESULT` (they are empty). An `OK` row missing a number, or a
  `NO_RESULT` row carrying one, is an error.
- **Missing-value semantics** — a pair FastANI did not report is emitted as a
  `NO_RESULT` row with empty numeric cells, so the matrix is never ragged:
  absence is a stated result, not a dropped row.
- **Sort order / identity source / provenance** — as `mash_table.tsv`.

### comparative_summary.json

Deterministic JSON (`sort_keys=True`, indent 2) summarising schema/parser
versions, expected vs observed MASH pairs, FastANI status counts
(`OK` / `NO_RESULT`), and the `sha256` of both TSVs, so the comparative
artifacts are self-verifying.

---

## CANDIDATE MANIFEST

`candidate_manifest.json` is the ArcheaFlow Core → TIA handoff artifact
(`bin/builders/build_candidate_manifest.py`), not a canonical *table*. It is a
boundary object — everything upstream of it is Core's responsibility, everything
downstream is TIA's — and it is registered here because it is a produced,
depended-upon artifact: AF-8 requires a contract for anything downstream relies
on. TIA reads it via `load_candidate_manifest()` and re-verifies sequence
integrity independently.

- **Identifier** — the compound `(genome_id, gene_id)` (a `protein_id` alone is
  not unique: Prodigal restarts numbering in every genome), with
  `sequence_sha256` carried for integrity checking.
- **Row universe** — every `protein_table` protein that carries at least one
  CAZyme annotation, joined by `(genome_id, gene_id)` against `cazyme_table`.
  Proteins with no CAZyme annotation are counted in
  `summary.n_proteins_without_cazyme_annotation`, never silently dropped.
- **Required per-candidate fields** — `genome_id`, `gene_id`, `protein_id`,
  `sequence`, `sequence_sha256`, `canonicalisation_version`, plus the
  `selection` object (`reason = "cazyme_annotated"`, `cazyme_hit_count`,
  `all_cazyme_families`, `source_tool`). The builder refuses to proceed without
  the `REQUIRED_PROTEIN_COLUMNS` present in the protein input.
- **Optional fields** — `sequence_length`, `cazyme_family`, `cazyme_class`,
  `cazyme_subfamily` — null/absent when the source had none; when a protein has
  several CAZyme hits they are all reported in `selection.all_cazyme_families`,
  and choosing one annotation as primary is explicitly not Core's job.
- **Value domain** — strings from the underlying canonical tables;
  `sequence_sha256` is carried through unchanged and never recomputed (Core
  computed it when it built the protein table; TIA recomputes it on receipt).
- **Sort order** — deterministic (`json.dump(sort_keys=True, indent=2)` +
  trailing newline); byte-identical output for byte-identical input.
- **Missing-value semantics** — emitted only when at least one candidate
  exists: a run whose annotation stage produced nothing exits nonzero and
  writes no handoff, because an empty manifest would report success for a run
  that found nothing to hand over (C-ABS: stage found none).
- **Identity source** — the canonical PROTEIN/CAZYME tables, whose identity
  comes from the workflow id-manifest; nothing here derives identity from a
  filename, staged path or task directory.
- **Provenance** — `manifest_version` and a `producer` block
  (`pipeline`, `archeaflow_version`, `archeaflow_run_id`, `builder`,
  `builder_version`).

---

## GENOMIC ATLAS

`atlas_report.html` (with `atlas_source_manifest.json`) is the end-of-run
Genomic Atlas, rendered by `bin/builders/build_genomic_atlas.py` inside
`modules/local/multiqc_genomic/` (process `ATLAS_TABLES`). It is a boundary
artifact, not a canonical *table*: it is rendered directly from the canonical
directory in one invocation, and it re-reads nothing from a prior run. The
builder is the only bridge from canonical TSVs to the report, and no
canonical table is edited to suit it. It is registered here because the atlas
report depends on it (AF-8).

- **Identifier** — per section: genome/sample rows keyed by the raw
  `genome_id`/`mag_id` internally and displayed as `Bin n`, derived from the
  shared label helper in `bin/build_cazyme_report.py`; the raw id is retained
  in each row's identifier cell.
- **Row universe** — one row per MAG present in `mag_table.tsv`; a source
  table absent from the run is an explicit labelled status panel, never an
  empty plot and never a measure of zero.
- **Column universe** — carried verbatim from the source tables (mag/gene/
  protein/proteome/pi/amp/arg/bgc/mash/fastani/taxonomy/genome/qc/ssu
  columns); the CAZyme-owned tables are listed as CAZyme-owned and are not
  re-published.
- **Value domain** — numbers stay numeric; strings from the underlying
  tables, unmodified; taxonomy shown only when a validated classification
  exists.
- **Sort order** — natural-numeric by `Bin n` (`Bin 2` before `Bin 10`);
  deterministic for identical input, run id and companion-report presence,
  except for the embedded `rendered_at_utc` timestamp (tested). It is not
  byte-identical across builds.
- **Missing-value semantics** — absent input is a labelled status panel; gene
  and protein tables are evaluated independently, so an absent/malformed
  table is never rendered as zero while a header-only table is a real zero.
  The data-coverage section lists the atlas-owned canonical set with present/
  absent status under one documented denominator.
- **Identity source** — the tables' own genome/sample columns, whose
  identity comes from the workflow id-manifest; nothing here derives
  identity from a filename, staged path or task directory.
- **Stale-data guard** — every consumed input is content-hashed into
  `atlas_source_manifest.json`; `--check-stale` fails when an input changed
  or was removed. It also fails when a member of the atlas source inventory
  was absent at build time but is present now, and when the manifest's
  `atlas_version` differs from the running builder (data-only freshness would
  miss renderer changes). Files outside that inventory (optional extras,
  CAZyme-owned tables, unrelated artifacts) are ignored. A failed build
  renames any prior report to `atlas_report.superseded.html`, removes the
  freshness manifest, and writes `atlas_build_failed.json`, so a stale report
  cannot be presented as current.
- **Provenance** — `ATLAS_TABLES` versions record (`genomic_atlas:
  "2.0.0"`); full section/file specification lives in
  `docs/GENOMIC_ATLAS.md`.

---

## Category reference

| Entity | Fields | Category | Why |
|---|---|---|---|
| GENOME | assembly stats | computed | deterministic calculation from the FASTA (QUAST) |
| GENOME | completeness/contamination | predicted | CheckM2's own trained ML model estimate |
| GENE / PROTEIN | all | predicted | ab initio gene calling (Prodigal) |
| TAXONOMY | all | inferred | phylogenetic placement + ANI comparison, not direct measurement |
| QC | busco/kraken2/barrnap/trnascan fields | computed | deterministic search/matching, no trained model |
| QC | checkm2 fields | predicted | see GENOME |
| QC | mimag_quality/pass | computed | explicit threshold rule applied to the fields above |
| CAZYME / SUBSTRATE | all | predicted | HMM/DIAMOND/eCAMI consensus homology prediction |
| FUNCSCAN (amp/arg/bgc) | all | predicted | child-side model/HMM prediction (FUNCScan), not parent measurement |