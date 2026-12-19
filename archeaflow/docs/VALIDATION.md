# ArcheaFlow — Validation

**Current as of 2026-08-22.** Level numbering follows
`ARCHITECTURE_MAP.md` §10, which is the numbering already cited elsewhere in
the repository. This file explains what each level can and cannot prove; the
map holds the pass/fail table.

The governing idea:

> Different failure classes need different validation levels. *"pytest passed,
> therefore the pipeline is scientifically correct"* is false, and every level
> below exists because a real defect walked past the level beneath it.

---

## 1. What each level actually proves

| Level | Scope | Answers | Cannot answer |
|---|---|---|---|
| **L1** | Python unit | Does the contract hold against controlled fixtures? | Whether the fixtures resemble reality |
| **L2** | Schema / cross-repo contract | Do the wire formats agree between components? | Whether either side matches the tools |
| **L3** | Module `nf-test` | Does one process wire up? | Whether it runs with production config |
| **L4** | Subworkflow `nf-test` | Do processes compose? | Same |
| **L5** | Workflow stub run | Are channels, dependencies, outputs and guards correct? | Whether any tool produces the assumed output |
| **L6** | Real external tools | Does canonicalization survive actual third-party output? | Whether the DAG stages it correctly |
| **L7** | Biological end-to-end | Does the whole chain execute on real data? | Whether results are stable across runs |
| **L8** | Same-input non-regression | Are results reproducible under identical conditions? | Whether the science is right |

Above L8 is scientific review, which no test replaces.

## 2. Which level caught what, here

This is the part worth internalising, because the pattern is consistent.

- **L5** caught the `--skip_qc` defect: `ch_marker_fastas` reaching into
  `QC.out` from inside a different guard, breaking the phylogenetic branch
  whenever QC was skipped. A stub run found it. No unit test could have.
- **L6** caught the `cgc_standard_out_summary.tsv` assumption. Everything below
  L6 passed while the assumption was wrong, because the fixtures encoded the
  same assumption.
- **L6** also caught the eCAMI regex, the missing Substrate column, and the
  `sulfatlas` / `sulfatase` filename. All three were green at L1.
- **L7** caught the resource-label problem, because a 72 GB request against a
  16 GB machine only fails when something tries to schedule it.

**L1 through L4 validate the code against its own assumptions. Only L6 and
above validate the assumptions.** That is why a green L1 suite is necessary and
nowhere near sufficient, and why "🟢 tested" in a README means less than the
date of the last real run.

## 3. Two structural traps

### The comparability rule (L8)

A byte-level comparison is meaningful **only** when all six of these match:

```
same genomes            same inputs
same database version   same tool versions
same execution scope    same ext.args
```

If any differ, a FAIL is arithmetic, not a regression. This has already cost
real time: a two-genome run compared against a five-genome baseline produced
FAILs that were read as regressions and were a different row universe.

**Every baseline file must record those six conditions alongside its values.** A
baseline without its conditions is a trap set for a future reader.

### The config-loading trap (L3/L4)

Nextflow resolves `nextflow.config` from the launch directory and the script's
own directory. A standalone module or subworkflow test launched from anywhere
but the repository root therefore runs **every process with empty
`task.ext.args`**.

Observed consequence: trimAl appeared to be a no-op, producing output
byte-identical to its input, and it looked like a defect in trimAl or in the
wiring. With `conf/modules.config` loaded, `-automated1` trims as expected and
`-B 1000` produces bootstrap support. The test was green either way.

**A green isolated test says nothing about configured behaviour.** Either
launch from the repository root or pass `-c` explicitly.

## 4. Cross-tool agreements

Independent agreement between tools that were never told about each other is
stronger evidence than any single tool's self-report. These are worth citing in
an audit:

| Agreement | What it rules out |
|---|---|
| Kraken2 identified all five genomes correctly at 100%, unprompted | Sample mislabelling anywhere upstream |
| QUAST GC 68.25% ≈ Prodigal GC 68.24% (`sample1`) | The wrong FASTA reaching one of the two |
| dbCAN `overview.tsv` byte-identical Docker vs conda | Backend-dependent results |
| QC summary byte-identical native vs containerised | Environment-dependent QC |
| MAFFT gap-stripped digests identical to pre-alignment input | Alignment silently editing sequence |
| CAZyme class totals sum exactly from isolated to end-to-end runs | Non-determinism in the canonical layer |
| IQ-TREE topology recovers family-level haloarchaeal taxonomy | Marker extraction producing nonsense |

The last one carries a caveat that must travel with it: byte-identical 16S
copies produce IQ-TREE's minimum branch lengths and a meaningless low support
value at the split between them. That number is an artifact of the fixture, not
a weak inference, and must never reach a figure without the explanation.

## 5. Known validation gaps

| Gap | Consequence |
|---|---|
| Resource labels unmeasured (G10) | Unrunnable on the dev machine under `base.config`; peaks are 3–23× below declared |
| ~~`process_mafft` / `process_iqtree` undefined~~ | **CLOSED.** Both are defined in `conf/base.config` at 4 cpus. The claim was stale — a fixed thing still recorded as broken |
| No `EXTRACT_16S` block in `conf/modules.config` (G11) | Extracted 16S never published to `--outdir` |
| Standalone tests bypass `conf/` | Green isolated tests prove only wiring |
| Canonical layer never containerised | `MERGE_QC` and `CANONICAL_TABLES` run host Python |
| No `validate_matrix_pair` utility | C-PA checked by ad-hoc snippets |
| No L1 suite for the pre-existing parsers | Marked reviewed, not automatically tested |
| `maxForks = 1` on heavy processes in the `real` profile | ~3 of 10 pool cores used across a 53-minute run; dbCAN serialised and throttled to 2 cpus despite measuring 520–620% CPU when given more |
| Genomic Atlas unvalidated on real data | Builder unit tests (5) + `-stub` wire-check green; 2-genome real-tools pass and full-campaign `-resume` still to run — report claims **executed**, not validated |

## 6. Minimum bar before a release claim

A property may be claimed only with the evidence beside it. Anything short of
this is reported as **executed**, not **validated** — the two words are not
interchangeable, and the difference is the whole point of this document.

| Claim | Required evidence |
|---|---|
| Identity (AF-1) | L8 identity validation green on real canonical output |
| Determinism (AF-10) | L8 rerun with all six comparability conditions recorded, byte-identical |
| Provenance (AF-9) | Every canonical table carries `source_tool` / `parser` / `parser_version`, joinable to that run's `versions.yml` |
| Contract stability (AF-8) | L6 rerun after a tool or database upgrade, canonical diff empty |
| Explicit absence (AF-6) | L5 run with a stage skipped, artifact confirmed **absent**, not zero |
| Matrix invariants (C-PA) | `validate_matrix_pair` green on every count/PA pair |
| Aggregation invariants (C-AGG) | `validate_aggregation` green |
| Reproducibility | All of the above on the same archived dataset |
