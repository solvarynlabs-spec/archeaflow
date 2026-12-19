# ArcheaFlow — Full System Architecture

**Scope:** ArcheaFlow Core · AMI/TIA · AlphaFold 3 · D3
**As of:** 2026-08-22
**Status:** Core EXECUTED end-to-end on 5 real genomes · G1/G3/G8 closed ·
G2 partially closed (5 of 7 databases real and validated) · TIA-01 PASS ·
TIA-02 9/10 · **TIA FROZEN** (`docs/RELEASES/TIA_FREEZE.md`)

> Statuses below are current as of the date above. The dated audits in
> `docs/RELEASES/` record what was known on *their* dates and are not
> back-edited; where they disagree with this file, this file is current.

---

## 1. The four systems and what each owns

Four systems, one direction of flow, no shared responsibilities. This
separation is the project's central architectural commitment — it is what makes
each stage independently auditable.

```
┌─────────────────────────────────────────────────────────────────────┐
│  ARCHEAFLOW CORE          genome → gene → protein → annotation      │
│  (Nextflow / nf-core)     QC · taxonomy · CAZyme · canonical tables │
└──────────────────────────────┬──────────────────────────────────────┘
                               │  candidate_manifest.json
                               │  ← THE ONLY INTERFACE
┌──────────────────────────────▼──────────────────────────────────────┐
│  AMI / TIA                identity gate → descriptors → intelligence│
│  (Python package)         → candidate selection → structure handoff │
└──────────────────────────────┬──────────────────────────────────────┘
                               │  af3_input.json
┌──────────────────────────────▼──────────────────────────────────────┐
│  ALPHAFOLD 3              sequence → predicted structure            │
│  (ami/structural/)                                                  │
└──────────────────────────────┬──────────────────────────────────────┘
                               │  dynamics_request
┌──────────────────────────────▼──────────────────────────────────────┐
│  D3                       structure → MD simulation → result        │
│  (GROMACS / OpenMM)       NOT STARTED                               │
└─────────────────────────────────────────────────────────────────────┘
```

**Boundary rules, enforced:**

- Descriptor computation never moves into Core.
- Database annotation never moves into TIA.
- TIA never redefines a Core biological identity.
- The two repositories share **no source file** — they communicate through one
  machine-readable artifact.

---

## 2. Repository layout

Two separate trees. They share exactly one path (`.gitignore`) and no code.

```
ArcheaFlow/                          archeaflow-ami/
├── main.nf                          ├── ami/
├── nextflow.config                  │   ├── candidate/     ← AMI contract
├── nextflow_schema.json             │   ├── sequence/      ← hashing
├── conf/                            │   ├── tia/           ← TIA layers
│   ├── base.config                  │   │   └── descriptors/
│   ├── modules.config               │   ├── structural/
│   └── test.config                  │   │   └── alphafold3/
├── workflows/archeaflow.nf          │   ├── schemas/
├── subworkflows/local/  (8)         │   └── tests/
├── modules/local/       (23)        ├── modules/local/     (3)
├── bin/                             ├── tests/
│   ├── parsers/         (15)        └── pyproject.toml
│   ├── builders/        (11)
│   ├── merge_qc.py
│   ├── collate_versions.py
│   └── archeaflow_build.py
├── assets/
├── docs/
└── tests/
```

---

## 3. ArcheaFlow Core — execution plane

### 3.1 DAG

```
main.nf
 ├─ PIPELINE_INITIALISATION
 ├─ ARCHEAFLOW ─────────────────────────────────────────────────┐
 │   ├─ INPUT_VALIDATION      samplesheet → [meta, fasta]        │
 │   │                        meta = {id, sample_id, genome_id}  │
 │   ├─ QC                    (if !skip_qc)                      │
 │   │   ├─ ASSEMBLY_QC       SEQKIT_STATS · QUAST               │
 │   │   ├─ GENOME_QC         CHECKM2 · GTDBTK · KRAKEN2         │
 │   │   ├─ BUSCO · BARRNAP · TRNASCAN                           │
 │   │   ├─ MERGE_QC          MIMAG classification + gate        │
 │   │   └─ MULTIQC                                              │
 │   ├─ [qc_gate_mode]        report_only | hard_gate            │
 │   ├─ FUNCTIONAL_ANNOTATION (if !skip_annotation)              │
 │   │   └─ PRODIGAL → DBCAN · EGGNOGMAPPER · INTERPROSCAN       │
 │   ├─ COMPARATIVE_GENOMICS  (if !skip_comparative)             │
 │   │   ├─ MASH_SKETCH → MASH_PASTE → MASH_DIST                 │
 │   │   ├─ FASTANI                                              │
 │   │   └─ MAFFT → TRIMAL → IQTREE   ← 16S markers (§9, G8)     │
 │   └─ CANONICAL_DATA        parsers → builders → tables        │
 ├─ SOFTWARE_VERSIONS         from processes that actually ran   │
 └─ PIPELINE_COMPLETION ──────────────────────────────────────────┘
```

### 3.2 The three planes

| Plane | Location | Responsibility |
|---|---|---|
| **Execution** | `main.nf`, `workflows/`, `subworkflows/`, `modules/`, `conf/` | Run tools, stage files, manage channels |
| **Data** | `bin/parsers/`, `bin/builders/` | Turn tool output into canonical records |
| **Reporting** | MultiQC, `software_versions.yml` | Aggregate and record provenance |

The execution plane knows nothing about canonical schemas; the data plane knows
nothing about Nextflow. They meet at exactly one process: `CANONICAL_TABLES`.

### 3.3 Parser layer (15)

*(Count unchanged. `dbcan_cgc` exposes two named views, `--type genes` and
`--type summary`, rather than one overloaded output — a native file that
carries two different kinds of statement gets two views, not a convention.)*

Each parser turns one tool's native output into a `ParserResult`
(`data`, `sample_id`, `source`, `parser`, `parser_version`, `warnings`,
`metadata`). Contract in `bin/parsers/common.py`.

`prodigal` · `quast` · `checkm2` · `busco` · `barrnap` · `trnascan` ·
`kraken2` · `gtdbtk` · `dbcan_overview` · `dbcan_cgc` · `dbcan_sulfatase` ·
`eggnog` · `interproscan` · `signalp` (not wired) · `common`

### 3.4 Builder layer (11)

Builders join parser output into canonical tables. Shared helpers in
`builder_common.py`; sequence canonicalization and hashing in
`sequence_identity.py`.

| Builder | Output |
|---|---|
| `build_genome_table` | assembly metrics + completeness/contamination |
| `build_gene_table` | coordinates, strand, attributes |
| `build_protein_table` | **sequence, sequence_sha256, canonicalisation_version** |
| `build_taxonomy_table` | GTDB lineage |
| `build_qc_table` | MIMAG band + gate verdict |
| `build_cazyme_table` | family/class/subfamily + evidence |
| `build_cazyme_matrix` | genome × family counts |
| `build_substrate_matrix` | genome × substrate counts |
| `build_candidate_manifest` | **the Core → TIA handoff artifact** |

**Invocation:** all go through `bin/archeaflow_build.py`. Nextflow puts `bin/`
on a task's `PATH` but **not** its subdirectories, so `bin/builders/*.py` is
staged yet not callable by name — a dispatcher was the minimal fix that avoided
either flattening the layout or writing nine shims.

---

## 4. Identity — the spine

```
genome_id → gene_id → protein_id → sequence → sequence_sha256
          → canonicalisation_version → cazyme_family
          → candidate record → structure_id / job_name
          → dynamics_request_hash → simulation_id → d3_result_hash
   └─── Core owns ───┘└─ TIA ─┘└─ AF3 ─┘└──── D3 ────┘
```

**Never identity:** filenames · staged paths · Nextflow work directories ·
task IDs · absolute paths · FASTA ordering.

**Scoping rule that bites in practice:** `protein_id` is unique only *within* a
genome — Prodigal's ids restart at `1_1` for every genome. The globally unique
key is the tuple `(genome_id, gene_id, protein_id)`. This has already caused one
defect and remains open in two places (§9).

**How identity survives `collect()`:** builders need every genome at once, so
channels must be collected — and `collect()` discards `meta`. Rather than
recovering identity downstream from filenames, `CANONICAL_DATA` writes it down
first: `collectFile` emits a `genome_id <TAB> staged_filename` manifest straight
from each channel's `meta`. Filenames become a lookup key only, and a staged
file absent from the manifest is a hard error.

---

## 5. The frozen canonicalization contract

One specification, **two independent implementations**. Independence is
deliberate: TIA's job at the boundary is to recompute a digest for itself, and
importing Core's function would make that check circular.

| | Core | TIA |
|---|---|---|
| Implementation | `bin/builders/sequence_identity.py` | `ami/sequence/hashing.py` |
| Version | `CANONICALISATION_VERSION = "1.0"` | must match, asserted by test |

**Rules (in order):** strip whitespace → uppercase → remove **exactly one**
terminal `*` → reject internal `*` → reject residues outside
`ACDEFGHIKLMNPQRSTVWY` + `U`/`O`/`X` → SHA-256 the canonical sequence.

`U` and `O` are accepted because selenocysteine and pyrrolysine genuinely occur
in archaea. `B`/`Z`/`J` are rejected because each stands for one of two
residues, making the hash ambiguous.

**Enforced by 32 cross-repository tests** over 12 cases (ordinary, wrapped,
lowercase, terminal stop, internal stop, X, U, O, illegal, empty, double stop,
non-ASCII). Any disagreement is a hard fail. Tests skip as `NOT_EXECUTED` when
Core is absent — never silently pass.

---

## 6. The Core → TIA interface

```
protein_table.tsv ┐
                  ├→ build_candidate_manifest.py → candidate_manifest.json
cazyme_table.tsv  ┘                                        │
                                                            ▼
                                    ami.tia.load_candidate_manifest()
                                                            │
                                              TIAIdentityValidator
                                            ┌───────────────┴──────────────┐
                                       verified records            hard failure
```

Each candidate carries: `genome_id`, `gene_id`, `protein_id`, `sequence`,
`sequence_sha256`, `canonicalisation_version`, `sequence_length`,
`cazyme_family`, `cazyme_class`, `cazyme_subfamily`, selection info, and
producer `archeaflow_version` / `archeaflow_run_id`.

**No descriptor is computed in Core.** Selection is *recorded*, not invented;
multiple CAZyme hits are reported, not resolved.

---

## 7. TIA — phase architecture

### 7.1 The identity gate (TIA-01, PASS)

The hard boundary. Nothing reaches analysis without passing it.

1. Required ids present · 2. Sequence valid · 3. **SHA-256 recomputed
independently and matched** · 4. Length consistent · 5. No duplicate or
conflicting identity · 6. Annotation and provenance carried through.

Typed errors, never suppressed: `MissingIdentityError` ·
`SequenceValidationError` · `SequenceHashMismatchError` ·
`SequenceLengthMismatchError` · `IdentityConflictError`.

### 7.2 The record

`TIAEnzymeRecord` = verified identity + annotation + evidence + provenance +
**eight descriptor blocks**, one per phase.

```
DescriptorStatus:  NOT_COMPUTED · COMPUTED · FAILED · NOT_APPLICABLE
                   (no state meaning "probably fine")
```

**A descriptor never carries a number unless it computed.** `0.0` is a
legitimate scientific value — net charge can be zero, aromatic fraction can be
zero — so a placeholder zero would be indistinguishable from a measurement.
Enforced in Python *and* in the JSON schema.

### 7.3 Phase roadmap

| Phase | Block | Status |
|---|---|---|
| TIA-01 | identity gate | **PASS** |
| TIA-02 | `sequence_descriptors` — MW, pI, net charge, GRAVY, aliphatic index, instability, 4 fractions | **9/10** — instability blocked |
| TIA-03 | `structural_descriptors` | ⬜ |
| TIA-04 | `extremophile_descriptors` — surface acidic fraction, halophilic charge measures | ⬜ |
| TIA-05 | `integrated_evidence` | ⬜ |
| TIA-06 | `mechanistic_profile` | ⬜ |
| TIA-07 | `active_site` | ⬜ |
| TIA-08 | `prioritization` | ⬜ |
| TIA-09 | `structure_readiness` | ⬜ |
| TIA-10 | record hash | ⬜ |

### 7.4 TIA-02 descriptor engine

`ami/tia/descriptors/`: `constants.py` (every constant stated and versioned) ·
`physicochemical.py` (nine pure functions) · `instability.py` (algorithm +
table loader) · `engine.py` (block assembly) · `errors.py` (`DescriptorValue`).

**Partial-result contract:** block status is `COMPUTED` only when all ten
descriptors computed; otherwise `FAILED` — **while still retaining the nine that
worked**, each with its own status. Block status answers *"is the set
complete?"*; per-descriptor status answers *"is this number real?"* Neither is
answerable from the other.

**Ambiguity policy:** `X` is an unknown residue, not an average one — every
descriptor that depends on knowing it reports `FAILED`. `U`/`O` are *known*
residues: mass and fractions compute; GRAVY and charge fail because the 1982
scale and the EMBOSS pKa set do not cover them. Different situations, stated
differently.

---

## 8. Determinism and provenance

**Determinism by construction, not by test alone.** Every descriptor is a pure
function of the sequence: no I/O, no clock, no randomness, no global state.

| Rule | Where enforced |
|---|---|
| No filesystem path in canonical output | `source_file_label()` drops the staged component |
| No timestamp in record content | run metadata lives in the `gate_report()` envelope |
| Canonical tables byte-identical across runs | regression test with differing staging dirs |
| Versions recorded per block | `_provenance`: constants, scales, pKa set, table source |
| `software_versions.yml` from real execution | skipped process contributes nothing; `-stub-run` stamped `execution: stub` |

---

## 9. Known gaps, by owner

| # | Gap | Owner |
|---|---|---|
| G1 | ~~dbCAN CLI incompatible~~ **CLOSED.** Two distinct faults, both fixed and re-run: `ext.args '--cgc_substrate'` is 4.x syntax that 5.1.2's click `easy_substrate` rejects outright (exit 2 in seconds — correct value is empty, since `easy_substrate` predicts substrate by design); and conda ignored dbCAN's own `pyproject` pin, installing pyHMMER 0.12.1 where 5.1.2 calls `.decode()` on attributes that version returns as `str`. `environment.yml` now pins `pyhmmer=0.11.0` / `python=3.12`. dbCAN has since run through the module on all five genomes | Core |
| G2 | **Partially closed.** Five databases are real, staged and validated by execution: dbCAN (~4.9 GB, `~/db/archeaflow/dbcan`), CheckM2, Kraken2, BUSCO `archaea_odb12.2`, plus QUAST/SeqKit needing none. Still `DECLARED` only: eggNOG (~20 GB), InterProScan (~5 GB bundle), GTDB-Tk (~98 GB, and `pplacer` is Linux-only so macOS/conda cannot build it) | Core |
| G3 | ~~No `.nf` file has ever been parsed~~ **CLOSED.** First parse and stub run succeeded (all 33 processes), followed by a full real run: `-profile real,docker`, 5 genomes, 65 tasks, 52m57s, SUCCESS | Core |
| G4 | `ami/candidate/registry.py` keys uniqueness on `protein_id` alone → raises on the 2nd genome | AMI |
| G5 | AF3 output naming keys on `protein_id` → collision across genomes | AF3 |
| G6 | TIA-02 instability index needs `data/diwv.json` (400 published constants) | TIA-02 |
| G7 | Zero containers pinned by digest (23 modules) | Core |
| G8 | ~~Phylogenomics track has no marker source~~ **CLOSED for 16S.** `BARRNAP → EXTRACT_16S → collectFile` now feeds `ch_marker_fastas`; the full chain has run on five genomes and produced a tree with UFBoot support whose topology recovers family-level haloarchaeal taxonomy. A multi-locus protein supermatrix remains unwritten — that is a different, still-open gap | Core |
| G10 | ~~Resource labels are unmeasured nf-core defaults~~ **CLOSED 2026-08-24.** Three processes moved off shared labels onto measured ones, sized at ~2x observed peak from the 2026-08-18 trace: dbCAN `process_high` 72 GB -> `process_dbcan` 8 GB (measured 2.8-3.4, was 21x); CheckM2 `process_db_heavy` 128 GB -> `process_checkm2` 16 GB (measured 7.7, was 17x); Kraken2 `process_db_heavy` 128 GB -> `process_kraken2` 8 GB (measured 2.3-3.4, was 38x). CheckM2 and Kraken2 carried a database-heavy label because they have reference databases, but a database on disk is not memory — Kraken2 uses `--memory-mapping`. `process_high` and `process_db_heavy` are unchanged: GTDB-Tk, eggNOG and InterProScan remain unmeasured and genuinely may need them. The `process_mafft`/`process_iqtree` half of this finding was already stale — both are defined at 4 cpus. Verified: full annotation run schedules and completes with no `--max_cpus`/`--max_memory`, 17 tasks, 20m11s | Core |
| G11 | **`conf/modules.config` has no `EXTRACT_16S` block**, so the extracted 16S FASTA is never published to `--outdir` in a real run | Core |
| G12 | **`cazyme_table.substrate` is empty**: dbCAN 5.1.2's `overview.tsv` carries no Substrate column. Must come from `substrate_prediction.tsv` or be documented as unavailable — never back-filled from a family→substrate mapping without a labelled provenance field | Core |
| G9 | `merge_qc.py` duplicates parser logic; equivalence proven, migration pending | Core |

---

## 10. Test architecture

| Level | Scope | Status |
|---|---|---|
| L1 Python unit | Core 91 · AMI/TIA 383 | **473/474 PASS** |
| L2 schema/contract | record · manifest · cross-repo hash | **PASS** |
| L3 module nf-tests | 3 files | `NOT_EXECUTED` |
| L4 subworkflow nf-tests | 4 files | `NOT_EXECUTED` |
| L5 workflow stub run | full DAG | **PASS** — 33 processes, exit 0 |
| L6 real external tools | 16 tools | **13 EXECUTED**, 3 `BLOCKED_BY_ENVIRONMENT` (eggNOG, InterProScan, GTDB-Tk) |
| L7 biological end-to-end | 5 real genomes | **PASS** — 65 tasks, 52m57s, SUCCESS |
| L8 same-input non-regression | canonical tables | **PASS** — all five tables byte-identical to the standalone runs |

Static inspection is never reported as PASS; a skipped test is never reported as
PASS.

**Two structural cautions about the levels above.**

*A byte-level comparison at L8 is meaningful only when the genomes, inputs,
database version, tool versions, execution scope and `ext.args` all match.* A
two-genome run compared against a five-genome baseline produces FAILs that are
arithmetic, not regressions — every baseline must record those six conditions
alongside its values.

*L3/L4 tests launched outside the repository root do not load `conf/`.* Nextflow
resolves `nextflow.config` from the launch directory and the script's own
directory, so a standalone test executes every process with empty
`task.ext.args`. A green isolated test therefore says nothing about configured
behaviour.

---

## 11. Critical path to production

```
1. ✅ nextflow run . -profile test,docker -stub          (G3 closed)
2. ✅ dbCAN 5.1.2 installed, CLI and pyHMMER pin fixed   (G1 closed)
3. ◐  stage databases: 5 of 7 real and validated;
      eggNOG / InterProScan / GTDB-Tk outstanding        (G2)
4. ✅ real biological run end-to-end, 5 genomes          (L7 PASS)
5. ▢  generate candidate manifest from that run; TIA verifies it
6. ✅ set resource labels from the measured peaks        (G10 closed)
7. ▢  AlphaFold 3 production inference
8. ▢  D3 dynamics
```

Step 5 is now the pivot: everything upstream of it has executed on real data,
and TIA is frozen, so the next real evidence is a manifest produced by a real
Core run passing TIA's identity gate. Step 6 is not cosmetic — the pipeline is
unrunnable on a 16 GB machine under any profile that loads `conf/base.config`
until the labels reflect the measured peaks in G10.

---

## 12. Reference documents

| Document | Contents |
|---|---|
| `docs/RELEASES/ARCHAEAFLOW4_TIA_INTEGRATION_AUDIT.md` | Integration audit, final gate, NOT_READY decision |
| `docs/FINAL_CORE_RELEASE_AUDIT.md` | Core readiness (B1–B5) |
| `docs/LAUNCH_READINESS_AUDIT.md` | Launch blockers and artifacts |
| `docs/TIA_PHASE_01_AUDIT.md` | Identity gate |
| `docs/TIA_PHASE_02_AUDIT.md` | Sequence descriptors |
| `docs/DATA_CONTRACTS.md` | Canonical table schemas |
| `docs/DATABASE_SETUP.md` | Database acquisition and layout |
| `ami/schemas/tia_record.schema.json` | TIA record wire contract |
| `ami/schemas/candidate.schema.json` | AMI candidate contract |
