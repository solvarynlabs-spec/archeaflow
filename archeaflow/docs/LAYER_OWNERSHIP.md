# ArcheaFlow — Layer Ownership

**Current as of 2026-08-22.** Companion to `ARCHITECTURE.md` (what the layers
are, §2 and §15) and `ARCHITECTURE_MAP.md` (where the directories are, §2–3).
This file answers a third question those two do not: **what may a given
directory contain, and what may it never contain?**

The third column is the useful one. A directory is defined as much by what it
refuses as by what it holds, and a rule that is only implied gets violated by
the next contributor in good faith.

Rules cite the laws in `ARCHITECTURE.md` §15. `tests/architecture/` enforces
the mechanically checkable subset.

---

## `main.nf`, `workflows/`, `subworkflows/`, `modules/`

**Owns** — what runs, in what order, with which inputs, resources and container.

**May depend on** — `conf/`, and `bin/archeaflow_build.py` as the single
builder entrypoint.

**Must never contain**

- interpretation of a biological token — `GT81_e16`, `S1_7`, `CGC3` (AF-5)
- a direct call to `bin/builders/build_*.py` (AF-5)
- identity derived from a filename or a work path (AF-1)
- a stub that emits a fabricated biological sequence or value (AF-11)

The last rule has teeth from experience. A stub emitting a 100-nucleotide
poly-A "16S" record was removed from `modules/local/extract_16s/`, and the
fabricated artifact still existed at two paths on disk afterwards — one of them
inside a git-ignored directory, invisible to `git status` and perfectly visible
to any script globbing for FASTA. Removing the code is not the same as removing
the artifact.

---

## `conf/`

**Owns** — resource labels, `ext.args`, `publishDir`, profiles, database paths.

**Must never contain** — a scientific default presented as infrastructure.

`ext.args` **is** a scientific parameter, not a tuning knob: `-automated1`,
`-B 1000`, `-s 10000`, `-p single`, `-A` each change results. Treating that
file as plumbing is how a substantive change gets made without review.

Two standing hazards live here, both documented in `ARCHITECTURE_MAP.md` §9:

1. **Resource labels are inherited defaults, not measurements** (G10). They
   make the pipeline unrunnable on a 16 GB machine under any profile that loads
   `base.config`, and `process_mafft` / `process_iqtree` are labels that
   `base.config` does not define at all.
2. **A test launched outside the repository root does not load this
   directory.** Every process then runs with empty `task.ext.args`. A green
   isolated test says nothing about configured behaviour.

---

## `bin/parsers/`

**Owns** — every fact about a native file format: column aliases, filename
drift, annotation grammar, version quirks (AF-3).

**May depend on** — `common.py`, the standard library, pandas.

**Must never contain**

- a scientific decision about which observations matter (`common.py` rule H)
- an import from `bin/builders/` — the reverse edge only (AF-2)
- a fabricated value substituted for a missing column (AF-11)

A parser may **warn** that a column is absent. It may not invent it. The real
instance: `dbcan_overview.py` emits *"No substrate column found; substrate
field will be empty"* rather than mapping family → substrate and presenting the
result as a dbCAN prediction.

Where a native file genuinely carries two kinds of statement, the parser
exposes two **named views** rather than one overloaded output — `dbcan_cgc.py`
and its `--type {genes,summary}` is the reference case. A single output must
never be made to mean two things by convention.

---

## `bin/builders/`

**Owns** — canonical artifact construction, and the contracts in
`DATA_CONTRACTS.md`.

**May depend on** — `bin/parsers/` (via `builder_common.import_parser`),
`builder_common`, `sequence_identity`.

**Must never contain**

- a native filename or native-format assumption — parser work (AF-3)
- `if tool_version == …` (AF-3)
- an external tool invocation or a network call (AF-4)
- an undocumented filter (AF-4)

**Two departures are recorded rather than hidden**, both in the `EXCEPTIONS`
table of `tests/architecture/test_architecture_invariants.py`:

- `build_cazyme_matrix.py` imports `build_cazyme_table.build()`. This is a
  shared *derivation*, not a shared output file — it is why the eCAMI regex fix
  propagated to the matrix automatically. The cost is that the matrix cannot be
  rebuilt from a shipped `cazyme_table.tsv` alone, so an analyst holding only
  the canonical tables cannot regenerate it. An optional `--from-table` input
  would close that.
- `build_cazyme_table.py` takes `--dbcan-dir` and locates `overview.tsv` before
  handing the path to the parser. The native filename should move into the
  parser layer; until it does, this is a bounded and known departure rather
  than an undiscovered one.

---

## `bin/archeaflow_build.py`

**Owns** — the artifact-name → builder-module mapping, and the reason it exists:
Nextflow puts `bin/` on a task's `PATH` but **not its subdirectories**, so
`bin/builders/*.py` is staged yet not callable by name.

**Invariant** — every builder on disk is reachable through the dispatcher. This
is already covered by three regression tests, one of which asserts exactly that,
so a new builder cannot be added and silently left unwired.

**Must never contain** — a hard-coded builder count. A count is a fact about the
past; a set equality is a fact about the system.

---

## `tests/`

**Owns** — proof.

**Must never contain** — fixtures that do not resemble real tool output.

This is the most expensive recurring failure in the project, and it has
happened three times:

| Fixture assumed | Reality |
|---|---|
| CAZy tokens are `GH5` or `GH5_4` | dbCAN-sub emits `GT81_e16` — 60% of rows lost their class |
| `overview.tsv` has a Substrate column | dbCAN 5.1.2 has none |
| `cgc_standard_out_summary.tsv` exists | It does not; there are three other files |

Every one was green at unit level throughout. **A fixture is trustworthy only
after the same code has run against real tool output at least once and the two
agree.** Fixtures are for speed, not for truth.

`tests/workflow/test_data/` holds five genuinely distinct genomes, with five
distinct file digests confirmed and a README documenting each. That check
matters: an earlier two-genome fixture turned out to be one genome duplicated,
which meant every "cross-genome" Mash and FastANI result was a genome compared
against itself.

---

## `canonical/`

**Owns** — the data product.

Git-ignored, archived separately, versioned by schema.

**Must never contain** — anything not registered in `DATA_CONTRACTS.md` (AF-8).

---

## Hygiene rules learned the hard way

1. **Regenerable output is never committed.** The first commit swept in `null/`,
   `test_results*/`, `results_real/`, `__pycache__` and `.DS_Store`.
2. **Large databases live outside the tree.** ~150 GB across seven databases;
   CI enforces a 5 MB per-file ceiling for exactly this reason.
3. **Tags mark validated states.** `extract16s-validated` marks the commit whose
   behaviour a specific expected-digest file describes.
4. **Expected-value files are invariants, not snapshots.** The two `sample1` 16S
   digests have held across every fixture change, the rewiring and the full
   end-to-end run. That is what makes them worth keeping.
