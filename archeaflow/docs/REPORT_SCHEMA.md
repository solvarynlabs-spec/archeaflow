# ArcheaFlow report contract

**Report generator version: 0.3.0** · applies to `bin/build_cazyme_report.py`

The CAZyme & Carbohydrate Functional Landscape report. What it reads, what it
derives, what it refuses to render, and the evidence semantics it holds.

Read alongside `DATA_CONTRACTS.md`, which defines the tables this consumes.

---

## What this document is for

The report displays numbers that do not appear in any canonical table: tier
totals, enrichment ratios, clustered fractions. Those are derived, and a
derivation is a claim. This file states each one, so a reader can check the
report's arithmetic without reading its source, and so a future change to the
generator can be checked against what it was supposed to do.

---

## Inputs

All read from one canonical directory. **Never raw dbCAN output**, no network,
no external database. The report is therefore reproducible from an archived
canonical directory alone, with no pipeline and no databases present.

| File | Required | Used for |
|---|---|---|
| `cgc_gene_table.tsv` | yes | CGC atlas, locus view, cluster composition |
| `cazyme_table.tsv` | yes | tier derivation, class and family counts |
| `sulfatase_table.tsv` | yes | sulfatase landscape |
| `cazyme_matrix.tsv` | no | cross-check, consensus tier |
| `cazyme_matrix_resolved.tsv` | no | cross-check, resolved tier |
| `provenance.yml` | no | footer |

A missing required file is a hard error naming the file and what depends on it.
A missing optional matrix is reported as *not cross-checked*, which is stated
separately from a disagreement — an absent check is not a passed one.

### Cross-run mixing

Every input must come from the same canonical directory. The report does not
verify this beyond what the tables themselves carry, so joining tables from
different runs would relate observations that were never computed together.
The `run_id` on every canonical row is what makes such a mix detectable;
`validate_canonical.py` is where it is checked.

---

## Evidence semantics

These are the rules the report holds. They are not presentation choices.

### `gene_type` is never used for counting

In `cgc_gene_table`, `gene_type` is dbCAN's **single primary** call in the CGC
context. It is not a complete representation of every annotation on the gene.

All category counts use the annotation-derived `is_*` flags. A gene with
`gene_type = CAZyme` that also carries a sulfatase annotation is counted in
**both** categories.

Consequence, stated in the interface: **category counts overlap and do not sum
to the gene total.**

### CGC `is_cazyme` is not canonical CAZyme evidence

`is_cazyme` means dbCAN typed the gene as a CAZyme in the cluster context.
`cazyme_table` is a different observation, derived across DIAMOND, HMMER and
dbCAN-sub. Neither is a subset of the other by construction.

A gene may appear in one and not the other. **The report does not reconcile
them.** Differences are retained as observations.

### Sulfatases have no evidence tier

Consensus/resolved applies to CAZymes only. Sulfatase observations are one
annotation layer. Appearing in `sulfatase_table` does not make an observation
high-confidence; the E-value is shown per row and no threshold is applied in
the report — a threshold would belong in the builder, where it could be
recorded and validated.

### Absence

| Rendering | Means |
|---|---|
| `0` | observed zero |
| blank / hatched cell | zero observations, hoverable, still a reading |
| *unknown* | the evidence layer did not determine it |
| omitted panel | the evidence is too sparse to present comparatively |

**Never** is unknown rendered as zero. The substrate panel is omitted for
exactly this reason, with the coverage figure computed at run time and stated.

---

## Derived quantities

### CAZyme evidence tier

Derived from `cazyme_table`, not read from the matrices, so the tier control
works from one file regardless of which matrices a run produced.

| Tier | Rule |
|---|---|
| consensus | `consensus_call=True`, `n_tools≥2`, `unclassified_family=False` |
| resolved | every row with `unclassified_family=False` — consensus plus single-tool |
| excluded | `unclassified_family=True` — in neither tier, counted separately |

`consensus ⊆ resolved`. Their sum with excluded equals the row count.

**Consensus is the default** because it is the conservative choice. The
resolved figure is displayed alongside so the difference is visible without a
click. Neither is described as "high confidence": the terms are defined by the
predicates above and by nothing else.

### Tier effect per class

Reported per CAZy class, not as one overall ratio: the effect is not evenly
distributed, and averaging across six classes dilutes it.

- **Totals** are over every genome.
- **Ratios** are per genome, computed only where the consensus count is
  non-zero. A genome excluded from the ratio for that reason is counted and
  the count displayed.
- A ranking claim ("the largest inflation falls on the genome with the least
  of this class") is emitted **only when the data supports it**, checked per
  class rather than asserted.

### Class composition scale

**Count mode** uses one absolute maximum computed across **both** tiers and
never recalculated on toggle, so bar length is comparable between tiers.

**Proportion mode** normalises each genome to 100%. It answers a different
question — composition, not magnitude — and does not use the shared scale.

### Sulfatase clustering

| Quantity | Definition |
|---|---|
| clustered | `sulfatase_table.target_id` is a member of a cluster in `cgc_gene_table` |
| isolated | not a member of any cluster |
| clustered fraction | clustered / **all sulfatase observations** |

Membership comes from the canonical join, **never** from comparing
coordinates. Isolated is the normal state.

**The join key is `target_id`, not `sul_id`.** `sul_id` is the SulfAtlas
subfamily label and repeats across rows; it is not a gene identifier and a join
on it would match nothing.

### Sulfatase enrichment

For a subfamily: its share of the clustered set divided by its share of the
isolated set.

- Where the isolated count is zero the ratio is **undefined**, not infinite,
  and renders as *inside only*.
- **Both raw counts are displayed beside every ratio, always.** A ratio can
  rest on two observations against three; a multiplier quoted later without its
  counts would carry an authority it never had.
- A scale caveat states the genome count and that ratios on single-digit counts
  are provisional.

### Subfamily richness

A count of distinct subfamily labels per genome. **Not** a diversity index —
not Shannon, not Simpson, not evenness — and not described as one.

### CAZy context

For each subfamily found in clusters, the CAZy families present in those
clusters. **Observed co-occurrence only.** No substrate is inferred, no
pathway asserted, no composite score computed.

---

## What refuses to render

The generator exits non-zero and writes **no file** when:

1. **A required input is missing** — named, with what depends on it.
2. **Derived family counts disagree with a canonical matrix** — on any cell,
   or on the genome universe, or on the family universe, in either direction.
   The matrix is not silently adopted, and no genome or family is dropped to
   make the comparison succeed.
3. **Class totals do not reconcile with family totals** — both are built in one
   pass but by separate guards, so a row carrying a family without a
   `cazy_class` would enter the heatmap and not the bars.
4. **A gene typed as a sulfatase in the CGC layer is absent from
   `sulfatase_table`** — a disagreement between two evidence paths, not
   resolved by preferring one.

Checks 2 and 4 run in one direction each, and the direction is the point.
Check 4 reversed — requiring every sulfatase to be clustered — would abort on
the ~95% that legitimately are not.

**A wrong number must not reach the page**, not even with a warning attached.

---

## Presentation rules that carry meaning

**Genomic scale.** Loci are drawn at a constant pixels-per-kilobase factor, so
a cluster's width reflects its span. The default is the declared scientific
scale; zoom changes it and labels itself as changed. There is no minimum track
width: a short cluster is drawn short.

A **per-gene** minimum of 6 px applies so very short genes remain visible and
clickable. This is a bounded, uniform distortion and genes drawn at the floor
are counted in the legend.

**Multi-role genes** carry one marker per additional annotation. A three-role
gene shows two markers; no role is dropped.

**Colour never carries information alone.** Clustered/isolated, selection
state, and evidence level each have a textual or shape indicator.

**Matrix cells** switch text colour at the midpoint of the scale, and matrices
sit on a neutral ground — inside a matrix colour is the data, and a tinted
ground would shift every cell's apparent value.

---

## Provenance shown

From `provenance.yml`: run id, pipeline version, Nextflow version, container
engine, run start. Plus generation time and generator version.

Database identity is shown as the **content fingerprint** where no release
version is knowable. A release version is never invented.

---

## Tests

`tests/bin/test_build_cazyme_report.py` — 26 cases.

Several exist because the defect occurred: `Counter` unimported; a `main()`
name referenced in `render()`; per-class totals summed only over genomes with
consensus evidence, publishing CE as 18 against a true 23; matrix
disagreements rendered as a footer note rather than refused.

---

## Known limitations

- **Family granularity.** The heatmap shows `cazy_subfamily`, so `GH13` and
  `GH13_49` are separate columns. Summing a base family across the matrix is
  not correct; the contract documents the resolution, the panel does not warn.
- **Multi-contig clusters** would render as if contiguous rather than being
  flagged. Absent from data seen so far.
- **Zero-span clusters** would divide by zero in the locus view. Absent so far.
- **Substrate** is not presented. Coverage is computed and stated.
