# ArcheaFlow Core + TIA/AF3 Integration Audit

> **Status note added 2026-09-06.** This audit is a record of its date, not of
> the current state. The blockers it raises were subsequently addressed; see
> `git log` and `docs/DATA_CONTRACTS.md` for where the canonical layer now
> stands. Its `NOT_READY` verdict should be read as historical.


**Date:** 2026-08-12
**Trees:** ArcheaFlow Core (Phase-4 release) · AMI/TIA + AlphaFold 3
**Purpose:** integrate rigorously, validate databases, and decide whether the
Core → TIA contract can be frozen.

## Final decision

> **NOT_READY** — 7 of 25 acceptance-gate conditions pass. 18 are
> `BLOCKED_BY_ENVIRONMENT`.

**TIA is NOT frozen.** `docs/RELEASES/TIA_FREEZE.md` has deliberately not been
written: freezing a contract that has never been exercised against a real
database or a real tool would record an untested guarantee as a settled one.

What *did* complete is the part of the gate that does not need external tools:
the Core ↔ TIA sequence contract is now exact, proven by execution, and
regression-tested in both directions.

---

## 1. Environment (determines every BLOCKED item below)

Confirmed absent, with no network to obtain them: `run_dbcan`,
`interproscan.sh`, `emapper.py`, `gtdbtk`, `checkm2`, `busco`, `kraken2`,
`nextflow`, `nf-test`, `conda`, `docker`. `pip install` fails — the index is
unreachable.

Consequence, stated once and applied consistently: **every requirement of the
form "install X, run X, observe X's real output" is `BLOCKED_BY_ENVIRONMENT`.**
That includes the highest-priority item, the dbCAN CLI discovery. No CLI was
guessed, no database was mocked and presented as validated, and no static
inspection is reported as PASS.

---

## 2. Merge inventory

Two trees, deliberately kept separate. They share exactly **one** path
(`.gitignore`) and no source file, so there was nothing to overwrite and no
duplicate implementation to reconcile at the file level.

| | ArcheaFlow Core | AMI/TIA |
|---|---|---|
| Role | genome → … → canonical tables → candidate selection | candidate validation → descriptors → structure handoff |
| Layout | `main.nf`, `workflows/`, `subworkflows/`, `modules/`, `bin/`, `conf/` | `ami/`, `modules/`, `tests/`, `pyproject.toml` |
| Python tests | 91 | 383 |

**Merge map:** no merge. The two trees stay separate and communicate through
one machine-readable artifact — the candidate manifest (§6). That preserves the
architectural boundary the brief makes non-negotiable: no descriptor computation
moved into Core, no database annotation moved into TIA, and TIA does not
redefine Core identities.

### Conflicting contract found and resolved

One genuine conflict existed, in the only place the two trees overlap
semantically: **sequence canonicalization**. Both implement it; they disagreed.
Resolved in §3.

---

## 3. Sequence canonicalization — the one frozen specification

Core's implementation is the baseline contract. AMI/TIA now implements the same
specification **independently** — deliberately not by importing Core's code,
because TIA's job at the boundary is to recompute a digest for itself. Importing
Core's function would make the check circular: it would prove only that one
function agrees with itself.

Frozen rules, both sides: strip whitespace → uppercase → remove **exactly one**
terminal `*` → reject internal `*` → reject illegal residues → accept the 20
standard residues plus U/O/X → SHA-256 the canonical sequence → never hash
filenames, headers or paths.

### Defects found in AMI and fixed

| Defect | Effect | Status |
|---|---|---|
| `rstrip("*")` | removed **all** trailing stops, so `MKAV**` hashed as clean `MKAV` while Core rejected it | **FIXED** — removes exactly one |
| `errors="ignore"` | silently dropped non-ASCII, making the hash **non-injective**: `MKAV`, `MKAVé` and `MKAV\u200b` shared a digest | **FIXED** — strict encode |
| no rejection | canonicalized internal stops and illegal residues into valid-looking digests | **FIXED** — rejects, never substitutes |

### Equivalence: measured before and after

| # | Case | Before | After |
|---|---|---|---|
| 1 | ordinary | agree | agree |
| 2 | wrapped FASTA | agree | agree |
| 3 | lowercase | agree | agree |
| 4 | one terminal stop | agree | agree |
| 5 | internal stop | **DISAGREE** | agree (both reject) |
| 6 | X | agree | agree |
| 7 | U | agree | agree |
| 8 | O | agree | agree |
| 9 | illegal residue | **DISAGREE** | agree (both reject) |
| 10 | empty | **DISAGREE** | agree (both reject) |
| 11 | double terminal stop | **DISAGREE** | agree (both reject) |
| 12 | non-ASCII | **DISAGREE** | agree (both reject) |

**Before: 5 disagreements. After: 0/12.** `PASS`

Permanently regression-tested in `ami/tests/test_cross_repository_hashing.py`
(32 tests), which loads Core's implementation from `$ARCHEAFLOW_CORE` and
compares. If Core is absent the tests **skip and report NOT EXECUTED**, never
PASS — a silently skipped equivalence test proves nothing.

`CANONICALISATION_VERSION` is asserted equal on both sides, so a future
one-sided change to the rules fails immediately rather than silently
invalidating every published hash.

### Fallout, handled rather than suppressed

Tightening AMI's canonicalization broke 10 existing AMI tests. Each was
examined individually:

- **`match_registry_to_fasta` crashed** on a FASTA record with an illegal
  residue. That was a real gap: a bad record is a *mismatch to report*, not a
  reason to abandon a survey of the whole file. It now records
  `INVALID_SEQUENCE: <reason>` in place of the hash and continues.
- **Four test helpers hashed their own invalid fixtures eagerly** and now raise
  before the gate is reached. Helpers updated; the tests still assert on the
  validation error, which is what they were actually about.
- **`test_canonicalize_strips_trailing_stop_codon`** asserted the *old* contract
  (internal stops passed through). Replaced with four tests asserting the new
  one, each recording that the change was deliberate.

---

## 4. Database inventory and validation state

Using the brief's states. **No database advanced past `DECLARED`.**

| Database | Version | Config parameter | Passed to tool as | Expected markers | State |
|---|---|---|---|---|---|
| dbCAN | 5.1.2 | `--dbcan_db` | `--db_dir` | `db`, `CAZyDB*`, `dbCAN-HMMdb*`, `dbCAN_sub.hmm` | `DECLARED` |
| eggNOG-mapper | 2.1.12 | `--eggnog_db` | `--data_dir` | `eggnog.db`, `eggnog_proteins.dmnd` | `DECLARED` |
| InterProScan | 5.78-109.0 | `--interproscan_db` | bind-mount (§5) | `interpro.xml`, member-db dirs | `DECLARED` |
| GTDB-Tk | 2.7.2 | `--gtdbtk_db` | `GTDBTK_DATA_PATH` | `taxonomy/`, `markers/`, `msa/`, `metadata/` | `DECLARED` |
| CheckM2 | 1.1.0 | `--checkm2_db` | `--database_path` | DIAMOND db file | `DECLARED` |
| BUSCO | 6.1.0 | `--busco_lineage` | `-l` | lineage dataset dir | `DECLARED` |
| Kraken2 | 2.1.3 | `--kraken2_db` | `--db` | `hash.k2d`, `opts.k2d`, `taxo.k2d` | `DECLARED` |

**Reason every one is `DECLARED` and not higher:** the tool that would consume
it is not installed, and the database itself is not present. Nothing was mocked
to advance a state. A directory existing is not validation, and this report does
not treat it as such.

Production databases remain external to Git; `tests/workflow/test_data/dummy_db/`
remains a separate, 0-byte-placeholder test hierarchy and was **not** replaced.
A CI check fails the build if any file over 5 MB is committed.

### Preflight (strengthened, and testable without the databases)

`validateDatabase()` now, for **all seven**:

- fails if the path is missing;
- fails if it is a file where a directory is required;
- **fails on an empty directory** — the failure that actually happens in
  practice (a mount that did not attach, or an archive that extracted into a
  nested subdirectory);
- reports missing marker files — hard failure where the layout is stable
  (Kraken2), advisory where it varies by version;
- never falls back to another database and never continues with an empty one.

dbCAN and InterProScan were previously existence-only; both are now checked.

---

## 5. dbCAN and InterProScan

### dbCAN — `BLOCKED_BY_ENVIRONMENT`

The brief's highest-priority item, and the one that cannot be done here.
Required: install dbCAN 5.1.2, run `run_dbcan --version`, `--help`,
`easy_substrate --help`, record the exact output, run a real fixture, then
update the module to match the observed CLI.

`run_dbcan` is absent and cannot be installed. **No correction was guessed.**
A wrong CLI would produce output the three existing dbCAN parsers were never
written against — and would then invite "fixing" those parsers to match output
that never existed, corrupting the CAZyme chain at its source.

The module's positional invocation remains known-incompatible with the 5.1.2
subcommand interface. This is the single largest blocker to Core readiness.

### InterProScan — `FIXED`, real test `BLOCKED_BY_ENVIRONMENT`

The database was declared and staged but **never referenced** in the command,
so the tool ran against whatever data directory it found while reporting
success. Worse than failing: the output looks valid.

There is no `--data-dir` flag to add. InterProScan **5.x** resolves its data
directory from a fixed install-relative location; `--datadir` belongs to
InterProScan **6**, a separate Nextflow-native pipeline. No flag was invented.

Fix: bind-mount the configured database over the container's data directory
(`containerOptions`), so the directory the tool reads *is* the one configured,
by construction. The module then refuses to run blind — it fails if there is no
container engine, if the mount target is empty, or if the mounted contents do
not match the supplied database, printing both listings.

Deliberate consequence: annotation now requires docker/singularity. Under
`-profile conda` the mount cannot happen, so the module fails rather than
silently annotating against packaged data.

**The chain database → environment → invocation → output is connected in code
but has never been executed.** Not PASS.

---

## 6. Core → TIA handoff — `PASS`

New: `bin/builders/build_candidate_manifest.py`, producing one machine-readable
artifact joining the canonical PROTEIN and CAZYME tables.

Every candidate carries: `genome_id`, `gene_id`, `protein_id`, `sequence`,
`sequence_sha256`, `canonicalisation_version`, `sequence_length`,
`cazyme_family`, `cazyme_class`, `cazyme_subfamily`, selection information
(`reason`, hit count, all families found, source tool), plus producer
`archeaflow_version` and `archeaflow_run_id`.

No descriptor is computed there. Selection is *recorded*, not invented, and
multiple CAZyme hits are reported rather than resolved — choosing a primary
annotation is evidence-integration work and belongs downstream.

Executed against the real fixtures: **4 candidates from 4 proteins.**

TIA reads it via `load_candidate_manifest()` and independently verifies:
**4/4 verified, 0 failures.** Tested hard-fail paths (9 tests,
`ami/tests/test_core_tia_handoff.py`):

| Scenario | Result |
|---|---|
| tampered sequence | `SequenceHashMismatchError`, untampered candidate still verifies |
| tampered digest | `SequenceHashMismatchError` |
| mismatched `canonicalisation_version` | refused at load — a digest is only meaningful with the rules that produced it |
| empty manifest | refused — an empty handoff is not a successful one |
| missing `cazyme_family` | `MissingIdentityError` |
| filesystem path in manifest | asserted absent |

`protein_id` `1_1` appearing in both genomes is correctly handled as valid
ArcheaFlow data, not a clash — the compound key `(genome_id, gene_id,
protein_id)` is what identifies a protein.

---

## 7. Canonical data and identity chain — `PASS` (Python layer)

PROTEIN table contains `genome_id`, `gene_id`, `protein_id`, `sequence`,
`sequence_sha256`, `canonicalisation_version`, `sequence_length`. No TIA
descriptor is computed in Core.

Identity chain verified over the real fixtures: gene→protein 4/4,
cazyme→gene 5/5, cazyme→protein 5/5, **zero orphans**. Canonical tables are
byte-identical across differently-named staging directories. No stage derives
biological identity from a filename, staged path or work directory.

**Not verified:** that these tables come from a *real pipeline run*. They are
produced by the builders executed directly over fixtures, because Nextflow is
absent. That distinction is the difference between §7 PASS and the gate item
"canonical tables generated by real pipeline", which is BLOCKED.

---

## 8. QC policy — `PASS`

`mimag_quality` (the MIMAG band) and the gate verdict remain explicitly
separate. `gate.pass_bands` in `assets/qc_thresholds.yml` defaults to
`[high_quality, medium_quality]`, excluding `low_quality`. Both QC
implementations read the same setting, and a parametrised test asserts they
agree on every band. No threshold was changed.

---

## 9. Test results

| Level | Scope | Result |
|---|---|---|
| L1 Python unit | Core 91 · AMI/TIA 383 | **474 run: 473 PASS, 1 BLOCKED** |
| L2 schema/contract | record + manifest + cross-repo | **PASS** |
| L3 module nf-tests | 3 files exist | `NOT_EXECUTED` — no nf-test binary |
| L4 subworkflow nf-tests | 4 files exist | `NOT_EXECUTED` — no nf-test binary |
| L5 workflow nf-test | 1 file exists | `NOT_EXECUTED` — no nf-test binary |
| L6 real external tools | 16 tools | `BLOCKED_BY_ENVIRONMENT` — none installed |
| L7 biological end-to-end | — | `BLOCKED_BY_ENVIRONMENT` |

The 1 BLOCKED unit test is `test_cli.py::test_writes_all_three_reports_and_verified_fasta`,
which needs pytest's `capsys`. Blocked at baseline, before any of this work —
an offline-harness limitation, not a defect. Not reported as PASS.

`pytest` and `jsonschema` could not be installed; both are shimmed by a
deliberately minimal offline harness kept **outside** both repositories. Results
obtained through it are reported as such.

---

## 10. Files changed

**ArcheaFlow Core:** `bin/builders/build_candidate_manifest.py` (new);
`tests/bin/builders/test_canonical_integration.py` (dispatcher count).

**AMI/TIA:** `ami/sequence/hashing.py` (frozen contract, three defects fixed);
`ami/sequence/__init__.py`; `ami/tia/identity.py` (error translation,
`load_candidate_manifest`); `ami/tia/__init__.py`;
`ami/tests/test_cross_repository_hashing.py` (new, 32 tests);
`ami/tests/test_core_tia_handoff.py` (new, 9 tests);
`ami/tests/test_hashing.py` and four TIA test helpers (updated for the frozen
contract, each recording why).

**Unchanged:** the AF3 layer, all databases, all scientific thresholds, the
descriptor-selection philosophy. No new TIA intelligence and no new biological
scoring was added.

---

## 11. Final acceptance gate

```
[ ] dbCAN 5.1.2 installed and actually tested ....... BLOCKED_BY_ENVIRONMENT (not installable)
[ ] dbCAN real command validated .................... BLOCKED_BY_ENVIRONMENT
[ ] dbCAN real database consumed .................... BLOCKED_BY_ENVIRONMENT
[ ] dbCAN outputs validated ......................... BLOCKED_BY_ENVIRONMENT
[ ] dbCAN parsers validated against actual outputs .. BLOCKED_BY_ENVIRONMENT
[ ] InterProScan database actually consumed ......... code FIXED; execution BLOCKED
[ ] InterProScan real test passed ................... BLOCKED_BY_ENVIRONMENT
[ ] eggNOG database consumed and tested ............. BLOCKED_BY_ENVIRONMENT
[ ] GTDB-Tk database tested ......................... BLOCKED_BY_ENVIRONMENT
[ ] CheckM2 database tested ......................... BLOCKED_BY_ENVIRONMENT
[ ] BUSCO database tested ........................... BLOCKED_BY_ENVIRONMENT
[ ] Kraken2 database tested ......................... BLOCKED_BY_ENVIRONMENT
[x] database provenance recorded .................... PASS
[x] no hidden database fallback ..................... PASS
[ ] canonical tables generated by real pipeline ..... BLOCKED_BY_ENVIRONMENT (no Nextflow)
[x] sequence + SHA256 present in PROTEIN table ...... PASS
[x] Core/TIA hash algorithms identical .............. PASS
[x] cross-repository hash tests pass ................ PASS (12/12 cases, 32 tests)
[x] identity chain preserved ........................ PASS (zero orphans)
[ ] software_versions.yml from actual execution ..... BLOCKED_BY_ENVIRONMENT
[x] no staged filename used as biological identity .. PASS
[ ] module/subworkflow/workflow tests pass .......... NOT_EXECUTED (no nf-test)
[ ] small real biological run passes ................ BLOCKED_BY_ENVIRONMENT
[x] TIA candidate manifest generated ................ PASS
[x] TIA accepts and independently verifies it ....... PASS (4/4, hard-fail tested)
[ ] TIA then frozen ................................. NOT DONE — see below
```

**7 PASS · 17 BLOCKED_BY_ENVIRONMENT · 1 NOT_EXECUTED.**

---

## 12. Unresolved defects

1. **dbCAN CLI incompatible with its pinned version.** The blocker. Needs the
   real tool. (§5)
2. **`ami/candidate/registry.py` keys uniqueness on `protein_id` alone** — will
   raise on the second genome of any multi-genome manifest. TIA's gate already
   fixed this class of defect; the registry has not. **Fix before running AMI on
   real multi-genome data.**
3. **AF3 output naming keys on `protein_id`** — two genomes' `1_1` collide in one
   output directory.
4. **No container is pinned by digest** across 23 Core modules; tags only.
5. **TIA-02 instability index** still needs the 400-value Guruprasad dipeptide
   table (`ami/tia/descriptors/data/diwv.json`) — confirmed again this session
   that it cannot be obtained here.
6. **No `.nf` file has ever been parsed.** Everything Nextflow-side is
   statically reviewed only.

---

## 13. Readiness

| Dimension | Score | Basis |
|---|---|---|
| Core ↔ TIA sequence contract | **5/5** | one frozen spec, two independent implementations, 12/12 agreement, regression-tested both ways |
| Core → TIA handoff | **5/5** | manifest generated and independently verified, hard-fail paths tested |
| Identity chain | **5/5** | zero orphans, no filename-derived identity, stable across staging |
| Canonical data | **4/5** | complete and correct — but produced by builders directly, not by a pipeline run |
| Database preflight | **3/5** | thorough and fails fast; never exercised against a real database |
| Database validation | **1/5** | all seven `DECLARED`, none consumed by its tool |
| Provenance | **3/5** | recorded correctly in code; `software_versions.yml` never produced by a real run |
| Nextflow execution | **1/5** | nothing has executed |
| **Overall** | **NOT_READY** | bounded by the databases and dbCAN |

---

## 14. TIA freeze status

**NOT FROZEN.** `docs/RELEASES/TIA_FREEZE.md` deliberately not written.

The freeze is supposed to record a contract that has been demonstrated. The
sequence-canonicalization half of it now has been, thoroughly. The rest — that
Core can actually produce a candidate manifest from a real pipeline run over
real databases — has not been demonstrated at all, and freezing on that basis
would record an untested guarantee as a settled one.

**What unblocks the freeze,** in order, in an environment with the tools and
databases present:

1. `nextflow run . -profile test,docker -stub` — parse-check everything; this
   will find real errors, since no `.nf` file has ever been parsed.
2. Install dbCAN 5.1.2; run `run_dbcan --help` and `easy_substrate --help`;
   correct the module against the observed CLI; re-run the dbCAN parsers
   against real output.
3. Stage the seven databases; confirm the preflight accepts each; execute one
   minimal real test per database and record versions.
4. One small real biological run end-to-end; confirm `software_versions.yml`
   reflects what executed.
5. Generate the candidate manifest from that run; confirm TIA verifies it.
6. **Then** freeze, recording the versions actually observed.

Per the stop conditions: no AlphaFold 3 production inference, no GROMACS, no
molecular dynamics, no D3 work was started.
