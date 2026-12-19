# ArcheaFlow — Architecture Decisions Log

This file records deviations from the canonical architecture, and
decisions deliberately left open rather than resolved silently, per
the project rule: *"If an existing component violates the
architecture: REPORT THE VIOLATION FIRST, then propose the smallest
correction. Do not silently rewrite working modules."*

Each entry: what was found, why it wasn't changed (or how it was),
and what a future decision would need to settle it.

---

## 2026-08-08 — Phase 1 audit and execution-core build-out

### Status found

The repository (`archeaflow-scaffold.zip`) had a solid, working
execution and parser layer already in place, but was **not runnable**:
`main.nf` and `workflows/archeaflow.nf` did not exist, even though
`nextflow.config` already pointed `manifest.mainScript` at `main.nf`.

What already existed and was preserved as-is (no rewrites):

- 21 modules under `modules/local/**`, each with `versions.yml`
  emission, tagged/aggregate channel conventions, and honest `// TODO`
  comments on unverified container tags (checkm2, kraken2, dbcan,
  eggnogmapper, interproscan).
- 5 subworkflows: `assembly_qc`, `genome_qc`, `qc` (composes the first
  two + busco/barrnap/trnascan + merge_qc + multiqc),
  `functional_annotation` (prodigal → dbcan/eggnog/interproscan),
  `comparative_genomics` (mash+fastani distance tracks; mafft→trimal→iqtree
  phylogenomics track).
- 13 parsers + `common.py` under `bin/parsers/`, already following a
  consistent `parse(input_path, sample_id=None) -> ParserResult`
  contract with column-alias resolution, required/optional column
  handling, full-row preservation, and CLI entry points.
- nf-test coverage for all 5 subworkflows.

### What this pass added

- `main.nf`, `workflows/archeaflow.nf`,
  `subworkflows/local/input_validation.nf`,
  `subworkflows/local/utils_archeaflow_pipeline.nf` — wiring the
  existing subworkflows into a runnable pipeline. No existing module
  or subworkflow file was modified.
- `bin/parsers/gtdbtk.py` v1.0.0 → v1.1.0: added the `domain`/
  `phylum`/`class`/`order`/`family`/`genus`/`species` rank-split
  columns that ARCHITECTURE.md section 7 requires and the original
  parser didn't produce. Purely additive (new columns; original
  `classification` string untouched); existing tests unaffected.

### Open decisions — NOT resolved by this pass

**1. QC → downstream gating is documented but not wired.**
`assets/qc_thresholds.yml` says genomes should be "checked ... before
[being] allowed into the comparative-genomics stage," and `MERGE_QC`
already computes `passed_genomes.tsv` / `failed_genomes.tsv`. But
`workflows/archeaflow.nf` currently sends every input genome to
`FUNCTIONAL_ANNOTATION` and `COMPARATIVE_GENOMICS` regardless of
MIMAG pass/fail — this pass did not add the filter. This is a
scientific-methodology decision (which genomes reach downstream
biological interpretation), not a plumbing one, so it's flagged here
instead of assumed. **Needs a decision**: gate by default, gate behind
a new `--gate_on_qc` flag, or leave ungated permanently with QC
reported alongside everything (current behavior).

**2. Taxonomy tools and CAZyme analysis are grouped differently than
the architecture doc's file names.**
ARCHITECTURE.md lists a single `taxonomy.nf` (GTDB-Tk + FastANI + Mash
+ Kraken2) and a separate `cazyme_analysis.nf`. The repo instead has
GTDB-Tk + Kraken2 inside `genome_qc` (they gate genome quality) and
Mash + FastANI inside `comparative_genomics` (distance metrics for
phylogenomics); dbCAN lives inside `functional_annotation`. This
split predates this pass (documented in `modules/local/README.md`)
and every subworkflow involved is tested and working — renaming/
splitting them to match the doc's literal file names would touch
working code for a naming difference only, which rule 0 says not to
do without a real contradiction forcing it. **Needs a decision**:
update ARCHITECTURE.md to match the working split (cheapest, no code
risk), or schedule an actual subworkflow split later.

**3. `ch_marker_fastas` has no upstream source.**
`comparative_genomics`'s MAFFT→TrimAl→IQ-TREE track requires
per-locus marker FASTAs that nothing in the pipeline currently
produces (single-copy-ortholog extraction is Phase-3 builder work,
`build_supermatrix.py`, not written yet). `workflows/archeaflow.nf`
passes `Channel.empty()` for now, which safely no-ops that track
without fabricating input. Not a bug — a placeholder for a Phase 3
builder that doesn't exist yet.

**4. `merge_qc.py` reads GTDB-Tk's raw `summary.tsv` itself rather
than going through `bin/parsers/gtdbtk.py`.**
This is a pre-existing, small duplication: `MERGE_QC`'s
`parse_gtdbtk()` pulls just `classification` directly off the native
TSV instead of calling the canonical parser. Reasonable for now (the
canonical/builder layer that would unify QC-summary generation with
the parser layer doesn't exist yet — that's Phase 2), but worth
resolving once `bin/builders/` exists rather than growing more ad hoc
readers like it in the meantime.

**5. `docs/`, `bin/builders/`, `R/`, `assets/schemas/` do not exist yet.**
Per the project's own Phase 1→2 ordering, these are correctly out of
scope for this pass. Listed here only so the gap is explicit rather
than assumed-done: canonical schemas (`GenomeRecord`, `GeneRecord`,
`ProteinRecord`, `TaxonomyRecord`, `CAZymeRecord`, `QCRecord`,
`SubstrateRecord`) are undocumented, and no builder turns parser
output into the `*_table.tsv` / matrix datasets section 12 describes.
The parser layer itself (section 9) is largely done and good; the
canonical/builder layers downstream of it are not started.

### Not validated

`nextflow run` was not executed against this build — this sandbox has
no Nextflow runtime and none of the reference databases
(`checkm2_db`, `gtdbtk_db`, `kraken2_db`, `dbcan_db`, `eggnog_db`,
`interproscan_db`, `busco_lineage`) that a real run needs regardless.
The new files were written by matching the exact channel/tuple shapes
already verified in the existing modules' `output:` blocks and the
existing nf-test fixtures, and checked for balanced syntax, but a
real `nextflow run -profile test,conda` (or `nf-test`) pass on an
actual Nextflow install is still needed before calling Phase 1 closed.

---

## 2026-08-09 — Audit + canonical data contract & builder layer

Full findings: `docs/AUDIT_REPORT.md` (uses the exact `EXISTS/CORRECT`
/ `NEEDS CORRECTION` / `INCOMPLETE` / `UNCONNECTED` / `DUPLICATED` /
`MISSING` / `CONFLICTING` taxonomy the project brief specifies). This
entry only tracks what it means for the 5 open decisions above, plus
what's newly open.

### Fixes made (small, additive — nothing rewritten)

- `modules/local/quast`: added the `transposed_report.tsv` output
  emit `bin/parsers/quast.py` actually needs (it was never declared,
  even though QUAST writes the file by default) — a real, previously
  uncaught parser↔module mismatch, found by checking each parser
  against its module's actual output filenames rather than trusting
  either side in isolation.
- `assets/multiqc_config.yml`: un-staled (`checkm2`/`gtdbtk` now exist
  and are back in `module_order`; also corrected a second error caught
  while fixing the first — GTDB-Tk does have MultiQC support, verified
  against MultiQC's own changelog).
- `tests/README.md`, `modules/local/README.md`: stale coverage
  claim / trivial count typo, corrected.
- Removed a stray committed `__pycache__`; added `.gitignore`.

### New, not silently fixed

- `modules/local/dbcan`'s CLI likely targets a pre-5.x convention —
  the module's own comment already flagged this; this pass corroborated
  it via current upstream docs (dbCAN 5.x uses a subcommand CLI) but
  did **not** rewrite the invocation without enough certainty about
  the exact right one for the pinned 5.1.2.
- `conf/test.config` doesn't set `skip_qc`/DB params, so `-profile
  test` currently stops at `requireParams` rather than running — a
  workflow-design decision, flagged not patched.
- `docs/ARCHITECTURE_DECISIONS.md`'s own prior claim of "nf-test
  coverage for all 5 subworkflows" doesn't match the actual file
  listing — `comparative_genomics` has none. Correcting that claim
  here: **4 of 5**, not 5 of 5.

### Open decisions — status update

**1. QC gating** — still open, not resolved. Still needs the same
choice as before (gate by default / behind a flag / stay ungated).

**2. Taxonomy/CAZyme subworkflow naming** — **resolved**: wrote
`docs/ARCHITECTURE.md` §12 documenting the as-built split (GTDB-Tk+
Kraken2 in `genome_qc`, Mash+FastANI in `comparative_genomics`, dbCAN
in `functional_annotation`) as the authoritative architecture, per
this log's own "cheapest, no code risk" recommendation. No code
changed.

**3. `ch_marker_fastas`** — still open, unchanged. Still correctly a
Phase-3 (`build_supermatrix.py`) concern, not attempted.

**4. `merge_qc.py` duplicates parser logic** — still open, but no
longer just a documented risk with no path off it: `bin/builders/
build_qc_table.py` (this pass) is the corrected-path implementation,
built and tested against synthetic fixtures. `merge_qc.py` itself was
**not** touched — it and `build_qc_table.py` read the QUAST output
differently (`report.tsv` vs. the now-added `transposed_report.tsv`),
so swapping `MERGE_QC`'s wiring over is a real integration step that
needs validating against one real run's output, not a mechanical
find-and-replace. Both currently exist; they aren't required to agree
until that migration happens.

**5. `docs/`, `bin/builders/`, `R/`, `assets/schemas/`** — **partially
resolved**. `docs/ARCHITECTURE.md` and `docs/DATA_CONTRACTS.md` now
exist (7 canonical entities, every field grounded in a verified real
parser output). `bin/builders/` now exists — all 8 builders from the
brief's Section 14 list, plus `builder_common.py`. `R/` and
`assets/schemas/` remain out of scope, correctly (Phase 2/3, downstream
of this pass).

### New builder layer — what it cost to get right

`bin/builders/README.md` has the full list. Worth recording here since
it's exactly the kind of thing rule 0 cares about: **4 real bugs**
were caught by actually running the builders against constructed
fixtures rather than by inspection — a `sys.modules` name collision
between `bin/builders/common.py` and `bin/parsers/common.py`, a
Kraken2 "top hit" rule that let a trivial domain-level row drown out
a real genus-level one, a column-name collision in the CAZyme builder,
and an empty-string-vs-`NaN` gap in the substrate matrix. All four are
documented in place (module docstrings + `bin/builders/README.md`),
not just fixed and forgotten. A CGC-cluster-id join was attempted for
`CAZYME.cgc_id` and removed when testing showed the underlying parser
doesn't actually capture that column yet — logged as a real gap in
`docs/DATA_CONTRACTS.md` rather than shipped looking functional.

### Not validated

Same caveat as the previous entry, still true: no Nextflow runtime,
no reference databases, no real `nextflow run`. What *is* newly
validated: all 8 builders + the new `prodigal.py` parser, via 32
passing `pytest` cases (`tests/bin/`) run against a committed
2-sample synthetic fixture tree (`tests/bin/builders/test_data/`),
including a cross-builder integration test that checks
`GENE`/`PROTEIN` key identically and every `CAZYME` row traces back to
a real gene — the genome→gene→protein identity chain the brief is
most insistent about, actually checked, not just asserted in a
docstring.

### Final architecture status: YELLOW

Not RED: the execution plane runs (conceptually — unverified against
real Nextflow), the parser layer is complete and correct, and the
canonical/builder layer this pass adds is real, tested code, not
scaffolding. Not GREEN: no real Nextflow execution has ever happened
against this repository, `conf/test.config` can't currently drive one
even if it were available, one subworkflow has no test coverage, and
`merge_qc.py`'s migration to the corrected-path builder is still
undone. Nothing found in this pass should block moving forward on
Priority 7-8 (porting the existing standalone R/Python analysis onto
these builder outputs) — but a real `nextflow run` against real data,
whenever that becomes possible, should happen before trusting any of
this against genuine haloarchaeal genomes.

---

## 2026-08-10 — Real execution: Nextflow/nf-test installed, 5 real bugs found and fixed, end-to-end stub-run verified GREEN

The previous two entries' "not validated" caveat is now substantially
closed. A working Nextflow 25.04.6 and nf-test 0.9.2 were obtained
(GitHub release assets are reachable even though nextflow.io's and
askimed's own CDNs aren't) and used to actually run this pipeline —
not just read it — for the first time. Full findings, ratings, and the
test matrix: `docs/AUDIT_REPORT.md`. This entry covers what changed and
why.

### 5 real bugs found by actually running the pipeline, all fixed and re-verified

None of these were visible from reading the code in isolation — each
one is two individually-ordinary pieces of code that only break where
they meet, and every fix below was re-run to confirm it actually
worked, not just reasoned about:

1. **`input_validation.nf` double-wrapped an already-a-channel value.**
   `PIPELINE_INITIALISATION` already does `Channel.fromPath(input,
   checkIfExists: true)`; `INPUT_VALIDATION` did it again on the
   result. Fixed by using the channel directly.
2. **`MASH_DIST` input-staging collision.** Intentionally called with
   the same sketch file as both `reference` and `query`
   (all-vs-all self-comparison), but plain `path` inputs made Nextflow
   try to stage the identical file under its own basename for both
   declarations at once. Fixed with explicit, distinct `stageAs` names.
3. **`workflow.onComplete`/`onError` closure scoping.** Referencing the
   implicit `workflow` binding a second time from inside these closures
   throws a `NullPointerException` when the closure is defined inside
   an included subworkflow file rather than top-level `main.nf` —
   confirmed as a general Nextflow/Groovy issue with an isolated
   2-file reproduction before fixing. Fixed by capturing `workflow`
   into a local variable first.
4. **`params.max_cpus`/`max_memory`/`max_time` were completely dead
   config** — declared, consumed nowhere. Wired into Nextflow's native
   `resourceLimits`; found in the process a real, documented limitation
   (config-evaluation order means it can't see params set by the *same*
   profile that activates it) and used the standard, reliable nf-core
   pattern (direct `withLabel:` overrides) for `conf/test.config`'s own
   needs instead of relying on `resourceLimits` alone.
5. **`bin/merge_qc.py`'s kraken2 top-hit logic** — found by actually
   doing the comparison item 4 of last entry's open decisions called
   for (run both `merge_qc.py` and `build_qc_table.py` against the same
   fixtures, compare outputs, investigate every difference). Pooling
   species+genus rows and taking the raw max percentage picks a
   less-specific hit whenever they diverge; fixed with the same
   most-specific-first search already used in `build_qc_table.py`.
   This is the one and only real behavioral difference the comparison
   found — everything else the two implementations agree on exactly
   for these fixtures.

### End-to-end result

`nextflow run . -profile test -stub-run`: **SUCCESS**, exit 0, every
module in QC + functional_annotation + comparative_genomics (Mash/
FastANI track) submitted and completed — 30 stub tasks, first genuine
whole-pipeline execution this repository has ever had. Built the
fixtures this needed: `tests/workflow/test_data/` (2-genome
samplesheet + dummy DB directories matching each DB-dependent module's
actual input declaration) and rewrote `conf/test.config` to actually
be runnable (it previously wasn't — see the audit entry above).

`nf-test`: now genuinely operational (0.8.2's bundled Groovy can't
parse Java 21 class files — needed 0.9.2). The 4 pre-existing
subworkflow tests correctly attempt real tool execution and correctly
fail here (`seqkit`/`quast.py`/`prodigal`/`kraken2`: command not found
— no bioconda access in this environment, not a pipeline bug) —
**deliberately not retrofitted to stub mode**, since that would change
what they validate for anyone with real tools installed. Added
`tests/workflow/main.nf.test` instead: a new, explicitly-`-stub-run`
whole-pipeline test, 2 cases (default `report_only` mode; new
`hard_gate` mode), both passing. This is additive, not a replacement
for the 4 real-execution tests.

### QC gating — resolved from "open decision" to an explicit parameter

`params.qc_gate_mode` (`nextflow.config`): `'report_only'` (default,
today's exact existing behavior, unchanged) or `'hard_gate'` (excludes
MIMAG-failed genomes from `functional_annotation`/
`comparative_genomics`, still fully present in QC outputs). Building
the filter surfaced its own real bug — `passed_genomes.tsv` is
genuinely empty under `-stub-run` (no header), and `splitCsv(header:
true)` throws rather than treating that as zero rows — fixed with
defensive parsing, covered by the second `tests/workflow/main.nf.test`
case. **Not validated against a real pass/fail mix** — stub mode can't
produce one; only the wiring (both modes complete successfully, gating
correctly excludes/includes) is verified.

### dbCAN — confirmed, not just flagged

`pip install dbcan==5.1.2` (matching the module's exact pin) and ran
the real `run_dbcan --help` / `run_dbcan easy_substrate --help`.
Confirmed: 5.1.2 is a subcommand CLI (`CAZyme_annotation` /
`cgc_finder` / `substrate_prediction`, or combined `easy_CGC` /
`easy_substrate`), and `easy_substrate` requires `--mode`,
`--output_dir`, `--input_raw_data`, `--db_dir` — none of which
`modules/local/dbcan/main.nf`'s current positional-arg script passes.
**Module not rewritten** — two real unknowns remain (whether
`easy_substrate` still accepts a pre-computed Prodigal GFF or does its
own gene-calling, which would affect the genome→gene→protein identity
chain; and the actual output filenames the 3 `dbcan_*.py` parsers would
need to match), and dbCAN's reference databases are multi-GB downloads
not obtainable in this environment to verify a rewrite against. Full
detail in the module's own header comment.

### Mechanical audits (Sections 21-29, 38-39 of the hardening prompt)

- **No Dockerfiles/container definitions exist anywhere in this
  repository** — confirmed by search, not assumed. This pipeline relies
  entirely on external bioconda/biocontainers images referenced by
  `container` directives, a standard and reasonable nf-core convention,
  not a gap.
- **TODO sweep**: 17 real-code matches, 15 of them the identical,
  already-self-documented "container build hash not verified" caveat
  (one consistent, honest, low-risk pattern — not 15 separate issues).
  No stale/forgotten TODOs found.
- **Dead-code patterns** (`except: pass`, bare `print()`): 3
  `except Exception` blocks found, all reviewed and found legitimate
  (a multi-delimiter parse-attempt loop that still raises if every
  attempt fails; two numeric-coercion helpers that return `None`
  explicitly rather than silently swallowing). `print()` calls all
  correctly target `stderr`, not `stdout`.
- **Secrets/personal-path sweep**: clean. No keys, tokens, passwords,
  or personal/absolute paths found anywhere in the repository.

### Not done in this pass, and why

Real (non-stub) execution of any actual bioinformatics tool — no
bioconda/container registry access in this environment, and no
reference databases (GTDB-Tk/Kraken2/CheckM2/dbCAN/eggNOG/InterProScan
all need multi-GB downloads this environment cannot make). Docker image
building — no `docker` binary available and none installable. A real
`dbCAN` module rewrite — see above. R/Python analysis layer — still
correctly downstream of this pass per the project's own phase
ordering.

### Final architecture status: **GREEN** (up from YELLOW)

The two blockers that kept the previous entry at YELLOW — "no real
Nextflow execution has ever happened" and "`conf/test.config` can't
currently drive one" — are both resolved: real execution happened, and
it succeeded, repeatedly, across the full DAG. What's left is real
*tool* execution (needs bioconda/database access this environment
doesn't have) and real *data* (needs actual haloarchaeal genomes) —
both genuine next milestones, not remaining bugs in what this pass
could reach.

---

## 2026-08-11 — Database architecture, validation, and nf-core alignment

Full inventory and per-database setup: `docs/DATABASE_SETUP.md` (new).
This entry covers what changed, one more confirmed bug, and the
nf-core alignment check.

### What changed

- **`checkIfExists: true`** added to every `file(params.*_db)` call in
  `workflows/archeaflow.nf` (previously bare `file()` — a missing
  database would only surface as an obscure Nextflow staging error
  deep in the DAG, not a clear message at startup).
- **`validateDatabase()`** — new preflight function, checks expected
  marker files inside each database directory, not just that the
  directory exists. Calibrated to real confidence per database (hard
  fail for Kraken2's long-stable `hash.k2d`/`opts.k2d`/`taxo.k2d`;
  warn-only for CheckM2/GTDB-Tk/BUSCO/eggNOG-mapper, where the
  documented layout is real but hasn't been checked against every
  version; not checked at all for dbCAN/InterProScan, both of which
  have confirmed, unrelated wiring problems that make a structural
  check premature — see below). Verified both paths actually work:
  ran the pipeline against a deliberately incomplete Kraken2 database
  (hard-fails, fast, clear message, zero tasks submitted) and a
  deliberately incomplete GTDB-Tk database (warns, still completes) —
  not just written and assumed correct. Regression test added
  (`tests/workflow/main.nf.test`, 3rd case).
- **`docs/DATABASE_SETUP.md`** — full inventory, per-database
  acquisition commands, sizes, and expected layouts, grounded in
  verified-current information (GTDB-Tk Release 232/~98GB confirmed
  via GTDB-Tk's own current docs; CheckM2's `uniref100.KO.1.dmnd`
  layout confirmed via its own README; eggNOG-mapper's diamond-mode
  ~4GB vs. hmmer-mode ~80GB distinction confirmed, relevant since this
  pipeline only needs the smaller one) rather than assumed from
  general knowledge alone.

### One more confirmed bug: InterProScan's database isn't wired in at all

`modules/local/interproscan/main.nf` declares `path db` as a required
input (`--interproscan_db`, enforced by `requireParams`), but the
`script:` block never references it — `interproscan.sh` runs without
being told about the configured database at all. Not fixed: checked
(not guessed) what the real fix needs, and it's genuinely
version-specific — most current InterProScan documentation online is
for InterProScan 6, an architecturally different, separately-distributed
Nextflow-native pipeline (`nextflow run ebi-pf-team/interproscan6
--datadir ...`), not applicable to the InterProScan 5.78_109.0 this
module actually pins. For 5.x, the documented pattern is a
version-locked data directory at a fixed relative path (or, for the
official container, volume-mounted to `/opt/interproscan/data`) —
whether the bioconda `interproscan` recipe this module actually uses
follows that same convention needs checking against the installed
package, which wasn't available in this environment. Full detail and
two concrete fix options in the module's own header comment.

This is now the **second** confirmed-broken database-dependent module
(dbCAN was the first, prior entry) — both found by the same discipline
(check the real thing, don't infer from memory or general docs), both
left unfixed for the same reason (a wrong guess here is worse than an
honestly flagged gap), and both are real blockers for a genuine
end-to-end run regardless of how well the databases themselves are
prepared.

### Why no database manifest was built

Considered and deliberately not implemented — full reasoning in
`docs/DATABASE_SETUP.md`'s "Why there's no database manifest file"
section. Short version: ArcheaFlow has 7 databases, each used by
exactly one tool, each needing exactly one path — the existing
`--*_db` parameters already are the "single coherent mechanism" the
hardening brief asks for. A CSV/YAML manifest layer would re-express
the same 7 name→path pairs with more ceremony, which is exactly the
over-engineering the same brief separately warns against.

### Git safety — confirmed, not assumed

Checked directly: no file anywhere in the repository references a
repo-relative database path (`grep -rn "ArcheaFlow_DB"` across all
`.nf`/`.config`/`.py` files returns nothing outside the new
documentation), every `--*_db` default is `null` (forces an explicit
external path), and the repository itself is 1.7 MB with no file over
10 MB. Nothing for `.gitignore` to add on the database front — the
existing `work/`/`results/`/`.nf-test/` patterns already cover the
categories that could plausibly grow large.

### nf-core alignment check

Not claimed "nf-core compliant" — checked specific points against
current nf-core convention:

| Aspect | Status | Note |
|---|---|---|
| `manifest {}` block | Aligned | name/author/description/mainScript/nextflowVersion/version all present; `homePage` still has a placeholder `<org>` — trivial, worth fixing before any public release |
| Samplesheet/param validation | Partially aligned | No `nf-schema`/`nf-validation` plugin, no `nextflow_schema.json` — a deliberate, already-documented choice (`subworkflows/local/input_validation.nf`'s own comment), not an oversight. A schema file could still be added purely for `--help` output/documentation without adopting the runtime-validation plugin, if that's ever wanted. |
| Module/subworkflow structure | Aligned | Standard `modules/local/`, `subworkflows/local/`, one `main.nf` per module, `meta.yml`-adjacent conventions followed throughout |
| Resource labels (`process_single`/`_low`/`_medium`/`_high`) | Aligned | Standard nf-core label vocabulary, reused correctly |
| Test profile | Aligned (as of this pass) | `-profile test` now genuinely runs (`-stub-run`); wasn't runnable at all before |
| Containers | Partially aligned | Standard bioconda/biocontainers reliance; no container digests pinned (all `// TODO`, consistently documented — see prior entries) |
| `versions.yml` collection | Aligned | Every module writes one, standard pattern |
| Database configuration | N/A (nf-core doesn't mandate one mechanism) | See "why no manifest" above — the brief's own Section 2 says not to force a single pattern across tools whose official installation models differ |

### Test results (this session)

`nf-test tests/workflow/main.nf.test`: 3/3 passing (2 from last
session, 1 new — database validation hard-fail). `pytest tests/bin/`:
35/35 passing, unaffected by this session's changes (all Nextflow/config
layer, no Python touched). Both re-run clean immediately before
packaging.

### Final readiness assessment

Ratings below use the same non-inflated scale as the previous entry's
addendum (`docs/AUDIT_REPORT.md`) — a score reflects what's actually
been checked, not what looks plausible.

| Dimension | /10 | Why |
|---|---|---|
| Architecture | 9 | Held up under real execution across two hardening passes now |
| Database architecture | 7 | Inventory complete, acquisition documented per-database with verified-current info, validation real and tested — capped below 8 by the 2 confirmed-broken modules (dbCAN, InterProScan) still unfixed |
| Nextflow integration | 8 | Full DAG proven end-to-end (stub); real per-database preflight now genuine, not decorative |
| Database configuration | 8 | Simple, correct-for-its-actual-complexity mechanism, deliberately not over-built into a manifest |
| Database reproducibility | 5 | Versions documented per-database in `DATABASE_SETUP.md`; no auto-captured database-version provenance (explained, not solved — see that doc's "Provenance" section) |
| Container strategy | 5 | Conda path fully specified and now genuinely tested; zero digests pinned; InterProScan's container-vs-conda question directly unresolved |
| Parsers | 9 | Unchanged from prior entry — still 13/13 verified plus 1 new, tested |
| Builders | 9 | Unchanged from prior entry |
| Testing | 8 | 3 new passing nf-test cases with real assertions (not just "did it run"), 35 Python tests, all re-verified this session |
| Provenance | 6 | Tool-version provenance solid (`versions.yml`); database-version provenance is documented-but-manual by design, not automated |
| Documentation | 9 | `DATABASE_SETUP.md` joins `ARCHITECTURE.md`/`DATA_CONTRACTS.md`/`AUDIT_REPORT.md`, all cross-referenced and kept in sync with what was actually verified |
| Personal-PC usability | 8 | No hard-coded paths anywhere (checked, not assumed); every database is a plain `--param`; sizes and commands documented so a solo researcher can actually follow this without institutional infrastructure |
| Production readiness | 3 | Up slightly from the prior entry's 2 — real validation now catches bad databases before wasting compute — but still fundamentally blocked on the same thing: no real tool has run against real data, and 2 of 7 database-dependent modules are now *confirmed*, not just suspected, broken |

Two things stand between this and a real result, in priority order:
fix the dbCAN and InterProScan module wiring (both diagnosed
precisely, neither guessed at), then get real databases onto real
hardware and actually run it.

---

## 2026-08-22 — Documentation reconciliation after the 14–17 August execution passes

This entry closes the gap between what the code does and what `docs/` said it
did. No code changed in this pass; the documents did.

### Why this was needed

`docs/ARCHITECTURE.md` §5 stated that QC gating was *"reported, not enforced"*
and that every genome reached annotation regardless of pass/fail, while
`docs/usage.md` in the same directory documented `--qc_gate_mode hard_gate`
reading `passed_genomes.tsv`. Both could not be true. The gate is real — it
sits at `workflows/archeaflow.nf:354`.

The same pattern held for the phylogenomics track, which three documents
described as a permanent no-op after it had already run end to end on five
genomes.

**A document that says a component never runs, when it runs, is worse than no
document**: it is actively consulted, and it is wrong. Reconciling the set was
worth more than adding to it.

### Statuses corrected

| Item | Was documented as | Actually |
|---|---|---|
| QC gate | reported, not enforced | implemented; `--qc_gate_mode`, verified on 5 genomes |
| `ch_marker_fastas` | `Channel.empty()`, no source | fed by `BARRNAP → EXTRACT_16S → collectFile` |
| G3 — Nextflow never parsed | open | closed: stub run, then 65-task real run |
| G1 — dbCAN CLI | broken | closed: `ext.args` and pyHMMER pin both fixed |
| G8 — phylogenomics | no marker source | closed for 16S; supermatrix still unwritten |
| InterProScan database | declared but unwired | wired by bind-mount; data still unstaged |
| Parser / builder counts | 13 / 8 | 15 / 11 |
| BUSCO lineage | `archaea_odb10` | `archaea_odb12.2` under the `real` profile |

### Decisions recorded, not merely statuses

**1. Dated audits are never back-edited.** `AUDIT_REPORT.md`,
`FINAL_DEBUG_AUDIT.md`, `FINAL_CORE_RELEASE_AUDIT.md`,
`LAUNCH_READINESS_AUDIT.md` and both `ARCHAEAFLOW4_*` files moved to
`docs/RELEASES/` and carry a correction header pointing forward. An audit is a
record of what was known on a date; editing it to say something else destroys
the only thing it is good for. Mixing dated audits with current-state docs in
one flat directory is what let §5 and `usage.md` drift apart unnoticed.

**2. CAZYME contract revised — schema version 0.4.0.** Four changes, all
grounded in real dbCAN 5.1.2 output:

- `subfamily` now covers the dbCAN-sub eCAMI form (`GT81_e16` → `e16`), not
  only official CAZy notation. The digits-only pattern had been silently
  discarding `cazy_class` too, leaving 38 of 63 rows (60%) classless.
- `domain_index` added. `(sample_id, gene_id, cazyme_family)` is not unique for
  multi-domain genes, and coordinates are dropped, so an ordinal is the only
  discriminator that invents nothing.
- `n_tools` / `evidence_tools` / `family_source` / `consensus_call` added, all
  read verbatim. This also closes the `CAZYME.confidence` known gap — the
  column was always there as `#ofTools`. It is deliberately *not* named
  `confidence`: a count of agreeing tools is not a probability.
- `substrate` documented as empty under 5.1.2, which has no Substrate column.

**3. The consensus filter is recorded, not applied.** Following dbCAN's
`>= 2 tools` rule as a filter discards a genome-dependent 39–56% of candidates
(43–86% for GH specifically), and the two GH-poorest genomes lose the most — so
the filter penalises exactly the divergent enzymes this project exists to find.
Consensus-only GH per 1000 proteins spans 10-fold across the fixture; all
candidates span under 3-fold. Ordering holds; magnitude does not. Rule adopted:
**label, do not delete**, and any cross-genome comparison reports both tiers.

**4. Cross-cutting invariants added to `DATA_CONTRACTS.md`** (C-IDENT, C-COUNT,
C-PA, C-AGG, C-ABS, C-INST), and the numbered laws AF-1…AF-12 added as
`ARCHITECTURE.md` §15 so `tests/architecture/` has something to cite.

### Open, and deliberately left open

- **C-ABS layer disagreement.** The `DBCAN` module treats a header-only
  `overview.tsv` as a valid zero-hit result; `build_cazyme_table.py` raises on
  it. C-ABS says the module is right. Only bites when every genome is empty.
  Not silently patched — it is a contract question, and it is now written down.
- **`substrate` source** — `substrate_prediction.tsv` or documented as
  unavailable. No back-fill from `fam-substrate-mapping.tsv` without a
  provenance field marking the value family-inferred.
- **Resource labels** (G10) remain inherited nf-core defaults, 3–23× above
  measured peaks, and `process_mafft` / `process_iqtree` are undefined labels
  falling through to 1 cpu.
- **No `EXTRACT_16S` block** in `conf/modules.config` (G11), so the extracted
  16S never reaches `--outdir`.
- **Validators unwritten.** `validate_matrix_pair` first.

### Not validated in this pass

Nothing was executed. This was a documentation reconciliation against evidence
already recorded in the audits and run logs — every status change above cites a
run that happened, not one performed here.
