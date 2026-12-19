"""Shared synthetic run-directory fixtures.

Every fixture here is built in ``tmp_path``. The MAG-only run in
``~/Downloads/mag_adapter_mag05`` is never read or copied by these tests, per
the standing instruction to leave it untouched — and copying 29 real canonical
files would also drag a specific run's identity into every assertion.

The fixtures reproduce only the *shapes* the agent must handle, taken from
confirmed observations of a real run: the four-line Tier 1 gate record, the
two-level provenance document, the three TSV dialects, and the headerless
identity manifest.
"""

from __future__ import annotations

from pathlib import Path

import pytest

GATE_RECORD = """canonical_contract_gate: PASS
checked_at: 2026-09-29T19:25:18Z
validator: canonical/validate_canonical.py
validated: 29 file(s) + provenance.yml
"""

PROVENANCE = """# ArcheaFlow run provenance
run:
  run_id: a629da09-4577-452a-83ef-564ef3f1795f
  run_id_short: a629da09
  started_at: 2026-09-29T15:34:12.940903+01:00
  pipeline_version: 0.1.0-dev
  nextflow_version: 26.04.6
  container_engine: docker
databases:
  dbcan:
    status: FINGERPRINTED
    fingerprint: 5966cc0b03815c8c68e0824af6a3ea6904b770c03cd25289812d2642fed38374
    file_count: 14
"""

PROVENANCE_VARIANT = PROVENANCE.replace("0.1.0-dev", "0.2.0-dev")

CAZYME_MATRIX = (
    "# archeaflow cazyme count matrix; tier=resolved; level=cazy_subfamily\n"
    "genome_id\tAA1\tAA2\tAA3\n"
    "sample1\t1\t0\t2\n"
    "sample2\t0\t3\t1\n"
)

AMP_TABLE = (
    "genome_id\tsample_id\tfeature_id\tcategory\tstatus\tcontig_id\n"
    "sample1\tsample1\tnovel|NZ_CP054707.1\tamp\tdetected\tNZ_CP054707.1\n"
    "sample1\tsample1\tnovel|NZ_CP054708.1\tamp\tdetected\tNZ_CP054708.1\n"
)

# No header row. The validator splits each line on the first tab.
GENOME_IDS = (
    "Guerrero_A5_2M\tGuerrero_A5_2M.mag\n"
    "sample1\tsample1\n"
    "sample1\tsample1.barrnap.gff\n"
)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def make_run(
    root: Path,
    *,
    gate: bool = False,
    root_provenance: bool = True,
    canonical_provenance: bool = True,
    provenance_text: str | None = None,
    tables: dict | None = None,
    genome_ids: str | None = GENOME_IDS,
    canonical: bool = True,
) -> Path:
    """Build a synthetic run directory.

    Args:
        gate: Write ``canonical/validation_passed.txt``.
        root_provenance: Write authoritative root ``provenance.yml``.
        canonical_provenance: Write secondary ``canonical/provenance.yml``.
        tables: Extra canonical tables by filename.
        genome_ids: Identity manifest text; ``None`` omits the file.
        canonical: When False, produce a directory with no ``canonical/`` at all.
    """
    run_dir = root / "results"
    run_dir.mkdir(parents=True, exist_ok=True)

    if root_provenance:
        write(run_dir / "provenance.yml", provenance_text or PROVENANCE)

    if not canonical:
        return run_dir

    canonical_dir = run_dir / "canonical"
    canonical_dir.mkdir(parents=True, exist_ok=True)

    if genome_ids is not None:
        write(canonical_dir / "genome_ids.tsv", genome_ids)
    if canonical_provenance:
        write(canonical_dir / "provenance.yml", provenance_text or PROVENANCE)
    if gate:
        write(canonical_dir / "validation_passed.txt", GATE_RECORD)

    defaults = {
        "cazyme_matrix.tsv": CAZYME_MATRIX,
        "amp_table.tsv": AMP_TABLE,
    }
    for name, text in {**defaults, **(tables or {})}.items():
        write(canonical_dir / name, text)

    return run_dir


@pytest.fixture
def run_dir_factory(tmp_path):
    """Factory producing synthetic run directories under ``tmp_path``."""
    counter = {"n": 0}

    def factory(**kwargs) -> Path:
        counter["n"] += 1
        root = tmp_path / f"case{counter['n']}"
        root.mkdir()
        return make_run(root, **kwargs)

    return factory


@pytest.fixture
def verified_run(run_dir_factory) -> Path:
    """Gate record present, root provenance present and agreeing."""
    return run_dir_factory(gate=True)


@pytest.fixture
def unverified_run(run_dir_factory) -> Path:
    """No gate record. Must derive UNVERIFIED, never a Tier 2 fall-through."""
    return run_dir_factory(gate=False)


@pytest.fixture
def drift_run(run_dir_factory) -> Path:
    """Gate present while root and canonical provenance disagree.

    Standing in for a run whose recorded gate and current contents disagree;
    the agent reports the discrepancy and asserts no cause.
    """
    return run_dir_factory(gate=True, provenance_text=PROVENANCE_VARIANT, canonical_provenance=True)