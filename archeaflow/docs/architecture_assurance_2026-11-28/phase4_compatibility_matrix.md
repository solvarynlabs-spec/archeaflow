# Stage 6 Phase 4 identity and compatibility matrix

*Assurance date: 2026-11-28. Read-only source/test/document inspection only. No test, workflow, Git mutation, or source change was performed. The immutable `docs/architecture_audit_2026-11-28/` baseline was not modified.*

Path references are relative to `/Users/mohammedtayyib/Desktop/archeaFlow` unless prefixed with `../ArcheaFlow_adapter_dev/`.

## 1. Scope

This document addresses Workstream A: Phase 4 identity and compatibility, especially mixed legacy/canonical batches. It answers A1–A7 and assigns stable finding IDs `AF-A6-*`.

Statuses: **VERIFIED**, **IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED**, **UNRESOLVED**, **PLANNED**, **LEGACY**, **NOT_APPLICABLE**.

## 2. Explicit answers A1–A7

### A1 — Gate level

**Submission-level gate.** `IDENTITY_FINALIZE_SUBMISSION.out.envelopes.collect()` is fanned out, and one Boolean is computed once from the collected envelope list:

- `workflows/archeaflow.nf:468-475` collects and multi-maps envelopes.
- `workflows/archeaflow.nf:548-557` computes `ch_phase4_enabled` with `collected.any { ... envelope.samples.any { sample_id ==~ /[0-9a-f]{64}/ } }`.
- `modules/local/identity_publish_phase4/main.nf:31,38-39` gates the whole process with `when: phase4_enabled`.
- `workflows/archeaflow.nf:578-594` invokes `IDENTITY_PUBLISH_PHASE4` once for the submission.

There is no per-sample Phase 4 process gate.

### A2 — Mixed submission behavior

**No explicit Phase 4 contract. Upstream normally rejects mixed identity-mode samplesheets, but a heterogeneous candidate set reaching Phase 4 is treated as one canonical-enabled submission and fails late.**

- Baseline ambiguity: `docs/architecture_audit_2026-11-28/architecture_audit_report.md:152`; `architecture_boundaries.md:53`; `architecture_risks_and_open_questions.md:42-44`.
- Evidence-matrix conflict: `docs/architecture_audit_2026-11-28/architecture_evidence_matrix.md:210` says non-canonical labels skip Phase 4; actual gate uses `any` (`workflows/archeaflow.nf:548-557`).
- Mixed samplesheet rows are rejected by identity resolver: `identity/src/archeaflow_identity/resolution.py:333-345`; `bin/identity/identity_parent.py:293-299`; test source `tests/identity/test_parent_identity_helper.py:138-150`.
- Parent does not filter candidates to canonical-only: `bin/identity/phase4_parent.py:337-446,460-658`.
- Publisher enforces canonical lowercase SHA-256 IDs: `bin/identity/phase4_publisher.py:171,183,392`; `bin/identity/phase4_identity.py:194-198,315-319`.

If heterogeneous candidates reach Phase 4 through a manually staged envelope, resume artifact, future mode change, or another path bypassing samplesheet resolution, the gate enables publication, all candidates are assembled, and the publisher fails on the non-canonical identity. No per-sample partial publication is implemented.

### A3 — Can a legacy sample participate in Phase 4?

**Not in any supported successful scenario.** At the gate, a legacy label cannot enable Phase 4. Inside an enabled batch, a legacy candidate is included by the parent and then rejected by the publisher.

- Legacy rows preserve labels; no fabricated canonical ID: `identity/src/archeaflow_identity/resolution.py:302-318,126-131`.
- Canonical IDs are lowercase SHA-256: `identity/src/archeaflow_identity/identities.py:15-24`; `digests.py:10-22`.
- Gate matches lowercase 64-hex only: `workflows/archeaflow.nf:553-555`.
- Legacy-only is skipped: `modules/local/identity_publish_phase4/main.nf:38-39`; baseline `architecture_boundaries.md:53`.

### A4 — Can a canonical be skipped because a legacy sample is present?

**No, not at the Phase 4 gate.** The `any` gate enables Phase 4 if one canonical-looking envelope sample ID exists; a legacy-looking sample does not suppress it. If mixed envelopes reach the gate, the batch fails as a whole at the publisher rather than skipping the canonical sample.

Supported samplesheet paths still reject mixed identity modes upstream at `resolution.py:333-345`.

### A5 — Atomicity/consistency with heterogeneous candidates

**Phase 4 publication is atomic and idempotent inside the publisher. The end-to-end parent+publisher path is not atomic for heterogeneous candidates.**

Publisher transaction:

- Lock capability probe: `bin/identity/phase4_publisher.py:1190-1219,1293`.
- One exclusive lock: `:1295-1302`.
- Load/validate/merge under lock: `:1316-1328`.
- Staged fsynced generation: `:1330-1347`.
- Reuse or atomic install: `:1361-1375`.
- Atomic `CURRENT` replacement and post-commit verification: `:1379-1399`.
- Cleanup/lock release: `:1408-1423`.

Parent pre-publish side effects:

- All candidate bytes are registered as Phase 3 sequence objects before `publish_generation`: `bin/identity/phase4_parent.py:660-686`.
- Single publisher call: `:688-696`.
- Object writes are idempotent/conflict-checked: `bin/identity/phase3_identity.py:758-805`.
- TSV append is lock-protected/immutable-conflict-checked: `:839-883`.

A canonical-enabled batch with a legacy/non-canonical candidate can add Phase 3 object files and `sequence_object.tsv` rows, then fail at publisher validation. The Phase 4 generation and `CURRENT` remain unchanged, but Phase 3 is additively modified.

### A6 — Phase 3 preservation in every supported scenario

**Existing Phase 3 records are preserved and never rewritten. Phase 4 is additive, not strictly side-effect-free.**

- Baseline preservation: `docs/architecture_audit_2026-11-28/architecture_boundaries.md:49`; evidence matrix `:216-218`.
- Phase 4 reuses known digests and upserts only new rows: `bin/identity/phase4_parent.py:660-686`.
- Existing objects accepted only when byte-identical: `bin/identity/phase3_identity.py:758-805`.
- TSV upsert preserves existing rows and rejects immutable conflicts: `:839-883`.
- Publisher reads Phase 2/3 evidence and writes only Phase 4 area: `bin/identity/phase4_publisher.py:137-234,1282-1286,1330-1387`.
- No-MAG fallback: `modules/local/identity_finalize_phase3/main.nf:161-246`; `bin/identity/phase3_identity.py:1284-1294`.

Scenario conclusions:

- canonical-only with eligible candidates: existing Phase 3 rows preserved; missing objects/rows may be added.
- canonical-only reads-only/empty candidates: no candidate object rows added; header-only generation may still be published.
- legacy-only: Phase 4 skipped; no Phase 4 receipt/generation.
- no MAG handoffs: header-only Phase 3 artifacts and `no_phase3.json`.
- invalid/heterogeneous handoff: existing Phase 3 rows preserved, but additive writes may occur before publisher failure.

### A7 — Retry/locking/idempotency in mixed batches

**Well-defined for canonical-supported publication; unspecified for mixed batches.**

- Identical generation reuse: `bin/identity/phase4_publisher.py:1361-1375`.
- Atomic pointer replacement/post-commit verification: `:1379-1399`.
- Lock released in `finally`: `:1419-1423`.
- Test source asserts identical retry reuse: `tests/identity/test_phase4_publisher.py:438-447`.
- Test source asserts one exclusive lock and concurrent serialization: `:782-834`.
- Process test source asserts resume reuse: `tests/identity/identity_publish_phase4.nf.test:428-485`.

For mixed batches there is no explicit retry/locking contract. Parent Phase 3 object registration uses separate per-object and per-TSV locks (`bin/identity/phase3_identity.py:787-805,850-882`) before the publisher lock. A retry would likely reuse/verify objects, add no conflicting rows, then fail again at canonical validation. No Phase 4 generation or `CURRENT` commit occurs, but Phase 3 additive writes may already have happened.

## 3. Behavior matrix

| Scenario | Expected behavior — contract/baseline only | Observed behavior — source-derived | Exact evidence | Status | Result |
|---|---|---|---|---|---|
| canonical-only | Phase 4 enabled for canonical envelope sample IDs; one submission-level immutable generation published after Phase 3. | Gate uses lowercase 64-hex regex; any canonical sample enables one process. Parent builds candidates and calls publisher once. Publisher publishes under one lock and atomically replaces `CURRENT`. | `docs/architecture_audit_2026-11-28/architecture_boundaries.md:40-51`; evidence matrix `:131,140,211-224`; `workflows/archeaflow.nf:468-475,548-557,574-594`; `modules/local/identity_publish_phase4/main.nf:16-39,41-70`; `bin/identity/phase4_parent.py:688-696`; `bin/identity/phase4_publisher.py:1266-1423`. | VERIFIED | Source-consistent; no tests executed in this audit. |
| legacy-only | Phase 4 skipped; legacy outputs unchanged. | Gate false when no envelope sample ID matches lowercase 64-hex; `when: phase4_enabled` suppresses task. No receipt/generation produced. | `architecture_boundaries.md:53`; risks `:44`; evidence matrix `:210`; `workflows/archeaflow.nf:545-557`; `modules/local/identity_publish_phase4/main.nf:38-39`; `resolution.py:302-318,126-131`. | VERIFIED | Source-consistent; no tests executed in this audit. |
| mixed | No explicit contract; baseline unresolved. | Upstream mixed samplesheet modes rejected. If heterogeneous candidates reach Phase 4, `any` gate enables publication; parent does not filter; publisher requires canonical lowercase SHA-256 and fails. Legacy candidates can trigger Phase 3 registration first. | `architecture_audit_report.md:152`; `architecture_boundaries.md:53`; risks `:42-44`; `resolution.py:333-345`; `identity_parent.py:293-299`; `workflows/archeaflow.nf:548-557`; `phase4_parent.py:337-446,460-658,660-696`; `phase4_publisher.py:171,183,392`; `phase4_identity.py:315-319`; `tests/identity/test_parent_identity_helper.py:138-150`. | UNRESOLVED | No defined policy; fail-late, not per-sample. |
| empty candidate set | No explicit contract. | Canonical-enabled batch with only ineligible inputs and no MAG outputs produces empty candidate tables; publisher can serialize header-only TSVs and publish generation with `CURRENT`. Test source expects zero-row success. | `phase4_parent.py:384-446`; `phase4_identity.py:37-39`; `phase4_publisher.py:765-795,905-960,963-984,1324-1387`; `tests/identity/identity_publish_phase4.nf.test:292-331`; `tests/identity/test_data/phase4/envelopes/mag_reads.json:19-28`. | IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | Behavior exists; contract silent. `CURRENT` may move to empty generation. |
| invalid identity handoff | Fail closed; malformed/invalid claims must stop or reject, not be rewritten/fabricated. | MAG handoff writer takes `sample_id` from caller. Parent consumer checks manifest version, shape, and envelope claims; Phase 4 parent checks one v1.1 MAG handoff and declared sample; provenance byte-check; publisher enforces canonical SHA-256. Phase 3 registration occurs before publisher validation. | `docs/architecture_audit_2026-11-28/architecture_audit_report.md:138`; `docs/ARCHITECTURE.md:362-370`; `../ArcheaFlow_adapter_dev/adapters/mag/normalizer.py:411-445`; `modules/local/adapter_result_consumer/main.nf:327-360`; `phase4_parent.py:541-569,610-634,660-696`; `phase4_publisher.py:171,183,392`; `phase4_identity.py:194-198,315-319`; `tests/identity/test_phase4_parent_helper.py:382-397`. | IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | Fail-closed at validation; not end-to-end side-effect-free. |
| retry after successful publication | Immutable generation + `CURRENT`; all-or-none install and idempotent reuse. | Identical retry reuses generation, preserves pointer bytes, leaves one generation dir and empty staging. One exclusive lock; post-commit verification. | evidence matrix `:140,221`; boundaries `:50`; `phase4_publisher.py:1295-1302,1361-1375,1379-1399,1408-1423`; `tests/identity/test_phase4_publisher.py:438-447,782-834`; `tests/identity/test_phase4_parent.py:305-317`; `identity_publish_phase4.nf.test:428-485`. | IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED | Canonical retry source-consistent; mixed retry unspecified. |

## 4. Findings

### AF-A6-001 — Mixed-batch Phase 4 behavior explicitly unresolved — HIGH
**Status:** UNRESOLVED. Baseline: `architecture_audit_report.md:152`; `architecture_boundaries.md:53`; risks `:42-44`; contradictory evidence matrix `:210`; gate `workflows/archeaflow.nf:548-557`.
**Failure scenario:** canonical-capable submission also contains a legacy-looking envelope/candidate; operator cannot predict skip, partial publish, or fail.
**Impact:** unpredictable run semantics and contradictory operator expectations.

### AF-A6-002 — Parent registers heterogeneous candidate bytes into Phase 3 before publisher validation — HIGH
**Status:** UNRESOLVED for mixed atomicity; source behavior VERIFIED. Evidence: `phase4_parent.py:660-696` vs `phase4_publisher.py:171,183,392`.
**Failure scenario:** legacy/non-64-hex candidate in canonical-enabled batch; Phase 3 objects/rows added, then publication fails.
**Impact:** failed Phase 4 runs can change authoritative Phase 3 storage additively; existing records are not rewritten.

### AF-A6-003 — Empty candidate sets publish header-only generation — MEDIUM
**Status:** IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED. Evidence: `phase4_parent.py:384-446`; `phase4_publisher.py:765-795,905-960,1324-1387`; `identity_publish_phase4.nf.test:292-331`.
**Failure scenario:** canonical run with no eligible FASTA/assembly/MAG candidates still advances `CURRENT`.
**Impact:** absence of registerable evidence may be hidden as successful publication.

### AF-A6-004 — Gate identity test and publisher identity contract duplicated — MEDIUM
**Status:** VERIFIED for duplication; policy UNRESOLVED. Evidence: regex `workflows/archeaflow.nf:553-555`; publisher membership/syntax `phase4_publisher.py:171,183,392`; `phase4_identity.py:315-319`.
**Failure scenario:** 64-hex-looking legacy label enables gate but fails publisher.
**Impact:** late failure after candidate assembly and Phase 3 writes.

### AF-A6-005 — Process nf-tests do not cover gate boundary — MEDIUM
**Status:** IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED. Evidence: all six tests set `input[14] = true` at `tests/identity/identity_publish_phase4.nf.test:227,272,317,359,416,472`; historical `.nf-test.log:8-24`.
**Failure scenario:** gate regression for legacy-only or mixed behavior is not detected.
**Impact:** unresolved boundary has no process-level regression protection.

### AF-A6-006 — Adapter/normalized handoff validates identity later than canonical identity — MEDIUM
**Status:** IMPLEMENTED_NOT_INDEPENDENTLY_VERIFIED. Evidence: `../ArcheaFlow_adapter_dev/adapters/mag/normalizer.py:411-445`; `modules/local/adapter_result_consumer/main.nf:327-360`; `phase3_identity.py:1041-1050`; `phase4_identity.py:315-319`.
**Failure scenario:** non-canonical but non-empty `sample_id` passes adapter handoff and Phase 3, then fails Phase 4.
**Impact:** work and possible Phase 3 writes occur before rejection.

## 5. Proposed remediation (not applied)

1. Decide and document the mixed-batch contract first. Recommended: keep upstream "consistently canonical or legacy-only" rule and make Phase 4 gate all-or-none on validated canonical mode.
2. Replace regex gate heuristic with envelope identity mode / `canonical_sample_identity.tsv` membership, requiring all envelope samples canonical.
3. Validate all candidates before writing any Phase 3 object/row, or defer `sequence_object.tsv` upserts until after successful `publish_generation`.
4. Define empty-candidate rule: fail closed or document header-only generations and add receipt marker.
5. Unify canonical identity enforcement via one helper used by gate, consumer, Phase 3 and publisher.
6. Extend nf-test cases to gate false, legacy-only, mixed, invalid handoff and empty candidates.
7. Reconcile `architecture_evidence_matrix.md:210` with current gate behavior.

## 6. Compatibility considerations

Legacy-only submissions must remain unchanged; canonical-only successful submissions should stay byte-stable; Phase 3 append-only semantics and byte-identical reuse must remain; resume/idempotency must remain; adapter handoff shapes must not be silently altered; reads-only empty-generation policy requires an explicit decision; mixed-mode receipts need an explicit marker if adopted.

## 7. Required regression tests

Gate-level workflow tests for canonical-only, legacy-only, mixed samplesheet, mixed envelopes reaching Phase 4, and invalid handoff; Phase 3 preservation snapshots; empty-candidate policy tests; identity validation tests; retry/locking/idempotency tests; expanded process-level nf-test coverage.

## 8. Cross-reference to immutable baseline

- R07 → AF-A6-001 through AF-A6-006.
- Positive mitigation "Phase 4 single locked transaction" → AF-A6-002 (publisher atomicity confirmed; parent path not atomic).
- Evidence matrix row `:210` → AF-A6-001 (contradiction requiring reconciliation).

## 9. Assurance limitations

No tests or workflows were executed. Test files and the historical `.nf-test.log` were read as evidence only. Line numbers reflect current authoritative working trees and may drift after edits.
