"""Tests for build_funcscan_tables.py (2G-C canonical registration).

These run the builder directly over synthetic handoffs written to tmp_path,
mirroring the normalized layout the 2G-B FUNCScan normalizer produces and the
ADAPTER_RESULT_CONSUMER transport copies. The builder is the only place where
the adapter handoff crosses into the canonical layer, so every failure mode it
refuses — malformed manifests, identity disagreements, capability smuggling,
rows its own evidence rules would never emit — is asserted here.
"""

import csv
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "bin" / "builders"))
import build_funcscan_tables as bft  # noqa: E402

ACCEPTED_FIELDS = frozenset(bft.RECORD_COLUMNS) | {"NA"}
GCA1 = "GCA_900110615"
GCA2 = "GCA_000025685"
GOOD_VERSION = "4.0.0"
GOOD_RUN = "funcscan-test-run-1"


def _records_rows(rows):
    """A well-formed records file is a header-only file when ``rows`` is empty
    and otherwise every row carries exactly the normalized header's width."""
    ordered = list(bft.RECORD_COLUMNS)
    if not rows:
        return [ordered]
    out = [ordered]
    for partial in rows:
        cell = {c: "" for c in ordered}
        assert not (set(partial) - ACCEPTED_FIELDS), f"unknown cell: {set(partial)}"
        for key, value in partial.items():
            if key == "NA" or value is None:
                continue
            assert key in cell, f"cell {key!r} is not a normalized record column"
            cell[key] = str(value)
        out.append([cell[c] for c in ordered])
    return out


def _write_records(handoff_dir, category, rows, sample_id, name="records.tsv"):
    rel = Path("functional") / sample_id / f"{category}.{name}"
    dest = handoff_dir / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        writer.writerows(_records_rows(rows))
    return rel.as_posix()


def _hit(category, sample_id, feature_id, source_row=2, **overrides):
    base = {
        "category": category,
        "sample_id": sample_id,
        "genome_id": sample_id,
        "feature_id": feature_id,
        "status": bft.DETECTED,
        "run_id": GOOD_RUN,
        "source_file": f"functional/{sample_id}/{category}/summary.txt",
        "source_row": source_row,
    }
    if category == "amp":
        base.update(contig_id="contig1", prob_ampir="0.9824", evalue_hmmer="1.2e-29")
    elif category == "arg":
        base.update(gene_symbol="blt", reference_accession="ARO:3001041")
    elif category == "bgc":
        base.update(prediction_tool="antiSMASH", contig_id="contig1",
                    product_class="polyketide")
    base.update(overrides)
    return base


def _write_handoff(root, name, *, samples=(GCA1,), pipeline="nf-core/funcscan",
                   version=GOOD_VERSION, run_id=GOOD_RUN, stages=None,
                   records=None):
    """Write one handoff directory; ``records`` lists (category, state, rows)."""
    handoff = root / name
    handoff.mkdir(parents=True, exist_ok=True)

    if records is None:
        records = [
            ("amp", "SUCCESS", [_hit("amp", samples[0], "amp_contig1_pos1")]),
            ("arg", "SUCCESS", [_hit("arg", samples[0], "arg_contig5")]),
            ("bgc", "NO_HITS", []),
        ]

    stage_blocks = {}
    for category, state, rows in records:
        if state == "SKIPPED":
            stage_blocks[category] = {"state": "SKIPPED", "normalized": False}
            continue
        rel = _write_records(handoff, category, rows, samples[0])
        stage_blocks[category] = {
            "state": state,
            "normalized": True,
            "records": rel,
            "count": len(rows),
        }
    if stages is not None:
        stage_blocks.update(stages)
    # The normalizer's run_manifest always declares every capability; absent
    # categories in a synthetic handoff mean they never ran.
    for category in bft.CAPABILITIES:
        if category not in stage_blocks:
            stage_blocks[category] = {"state": "SKIPPED", "normalized": False}

    manifest = {
        "pipeline": pipeline,
        "pipeline_version": version,
        "run_id": run_id,
        "samples": [{"sample_id": s} for s in samples],
        "capabilities_normalized": list(bft.CAPABILITIES),
        "stages": stage_blocks,
    }
    with open(handoff / "run_manifest.yml", "w", encoding="utf-8") as fh:
        import yaml
        yaml.safe_dump(manifest, fh, sort_keys=False)
    return handoff


def _register(tmp_path, handoffs=(GCA1,), manifest_lines=None, env_run_id=None):
    root = tmp_path / "handoffs"
    root.mkdir(parents=True, exist_ok=True)
    for name in handoffs:
        if not (root / name).exists():
            _write_handoff(root, name)

    manifest = tmp_path / "ids.tsv"
    if manifest_lines:
        manifest.write_text("".join(
            f"{gid}\t{name}\n" for gid, name in manifest_lines))
        manifest_arg = str(manifest)
    else:
        manifest_arg = None

    out = tmp_path / "out"
    saved = os.environ.get("ARCHEAFLOW_RUN_ID")
    if env_run_id:
        os.environ["ARCHEAFLOW_RUN_ID"] = env_run_id
    try:
        bft.register(str(root), manifest_arg, str(out))
    finally:
        if saved is None:
            os.environ.pop("ARCHEAFLOW_RUN_ID", None)
        else:
            os.environ["ARCHEAFLOW_RUN_ID"] = saved
    return out


def _read(out, filename):
    return pd.read_csv(out / filename, sep="\t", dtype=str, keep_default_na=False)


def test_register_projects_each_capability_with_provenance(tmp_path):
    out = _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))

    assert sorted(p.name for p in out.iterdir()) == [
        "amp_table.tsv", "arg_table.tsv", "bgc_table.tsv"]

    amp = _read(out, "amp_table.tsv")
    assert list(amp.columns) == list(bft.CAPABILITY_TABLES["amp"][1]) + ["run_id"]
    assert len(amp) == 1
    assert amp.iloc[0]["genome_id"] == GCA1
    assert amp.iloc[0]["sample_id"] == GCA1
    assert amp.iloc[0]["feature_id"] == "amp_contig1_pos1"
    assert amp.iloc[0]["category"] == "amp"
    assert amp.iloc[0]["status"] == "detected"
    assert amp.iloc[0]["adapter"] == "funcscan"
    assert amp.iloc[0]["pipeline"] == "nf-core/funcscan"
    assert amp.iloc[0]["pipeline_version"] == GOOD_VERSION
    assert amp.iloc[0]["adapter_run_id"] == GOOD_RUN
    assert amp.iloc[0]["source_tool"] == "nf-core/funcscan"
    assert amp.iloc[0]["parser"] == "funcscan.normalizer"
    assert amp.iloc[0]["parser_version"] == "1.0"
    assert amp.iloc[0]["source_row"] == "2"
    assert amp.iloc[0]["prob_ampir"] == "0.9824"
    # Cells the record left empty stay empty, never fabricated.
    assert amp.iloc[0]["evalue_dramp"] == ""
    assert amp.iloc[0]["peptide_name"] == ""

    arg = _read(out, "arg_table.tsv")
    assert len(arg) == 1
    assert arg.iloc[0]["feature_id"] == "arg_contig5"
    assert arg.iloc[0]["reference_accession"] == "ARO:3001041"
    assert arg.iloc[0]["strand"] == ""

    bgc = _read(out, "bgc_table.tsv")
    assert len(bgc) == 0
    assert list(bgc.columns) == list(bft.CAPABILITY_TABLES["bgc"][1]) + ["run_id"]


def test_register_zero_hit_is_a_header_only_table(tmp_path):
    out = _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))
    bgc = _read(out, "bgc_table.tsv")
    assert bgc.empty
    assert set(bgc.columns) == set(bft.CAPABILITY_TABLES["bgc"][1]) | {"run_id"}


def test_register_skipped_capability_writes_no_table(tmp_path):
    records = [
        ("amp", "SUCCESS", [_hit("amp", GCA1, "amp_contig1_pos1")]),
        ("arg", "SUCCESS", [_hit("arg", GCA1, "arg_contig5")]),
        ("bgc", "SKIPPED", []),
    ]
    _write_handoff(tmp_path / "handoffs", f"{GCA1}.funcscan",
                   records=records)
    out = _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))
    assert (out / "bgc_table.tsv").exists() is False
    assert (out / "amp_table.tsv").exists() is True


def test_register_all_skipped_writes_nothing(tmp_path):
    records = [(c, "SKIPPED", []) for c in bft.CAPABILITIES]
    _write_handoff(tmp_path / "handoffs", f"{GCA1}.funcscan",
                   records=records)
    out = _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))
    assert list(out.iterdir()) == []


def test_register_cli_mode_uses_declared_sample_identity(tmp_path):
    # No manifest: the identity is the sample the SUCCESS envelope registered.
    out = _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))
    amp = _read(out, "amp_table.tsv")
    assert amp.iloc[0]["genome_id"] == GCA1


def test_register_manifest_identity_is_read_not_guessed(tmp_path):
    # The manifest is read (identity is not silently the sample_id) only when
    # it is present and agrees with the handoff; disagreement is a loud error
    # (asserted separately below).
    _write_handoff(tmp_path / "handoffs", f"{GCA1}.funcscan")
    out = _register(
        tmp_path, handoffs=(f"{GCA1}.funcscan",),
        manifest_lines=[(GCA1, f"{GCA1}.funcscan")])
    amp = _read(out, "amp_table.tsv")
    assert amp.iloc[0]["genome_id"] == GCA1
    assert amp.iloc[0]["sample_id"] == GCA1


def test_register_manifest_genome_id_must_agree_with_handoff_sample(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{GCA1}.funcscan")
    with pytest.raises(bft.HandoffError, match="identity is ambiguous"):
        _register(tmp_path, handoffs=(f"{GCA1}.funcscan",),
                  manifest_lines=[(GCA2, f"{GCA1}.funcscan")])


def test_register_handoff_absent_from_manifest_is_refused(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{GCA1}.funcscan")
    with pytest.raises(bft.HandoffError, match="not listed in the genome-id manifest"):
        _register(tmp_path, handoffs=(f"{GCA1}.funcscan",),
                  manifest_lines=[(GCA1, "some_other.funcscan")])


def test_register_non_funcscan_pipeline_rejected(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{GCA1}.funcscan",
                   pipeline="nf-core/mag")
    with pytest.raises(bft.HandoffError, match="not a FUNCScan normalized handoff"):
        _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))


def test_register_missing_pipeline_version_or_run_id_rejected(tmp_path):
    for missing in ("pipeline_version", "run_id"):
        manifest = {
            "pipeline": "nf-core/funcscan",
            "pipeline_version": GOOD_VERSION,
            "run_id": GOOD_RUN,
            "samples": [{"sample_id": GCA1}],
            "stages": {},
        }
        manifest[missing] = "  "
        _write_handoff(tmp_path / "handoffs", f"{GCA1}.funcscan",
                       version=manifest["pipeline_version"],
                       run_id=manifest["run_id"])
        with pytest.raises(bft.HandoffError, match="non-empty"):
            _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))


def test_register_non_mapping_run_manifest_rejected(tmp_path):
    root = tmp_path / "handoffs"
    root.mkdir()
    handoff = root / f"{GCA1}.funcscan"
    handoff.mkdir()
    (handoff / "run_manifest.yml").write_text("- just\n- a\n- list\n")
    with pytest.raises(bft.HandoffError, match="YAML mapping"):
        _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))


def test_register_wrong_sample_count_rejected(tmp_path):
    skipped = [(c, "SKIPPED", []) for c in bft.CAPABILITIES]
    for samples in ((), (GCA1, GCA2)):
        with pytest.raises(bft.HandoffError, match="exactly one sample"):
            _write_handoff(tmp_path / "handoffs",
                           f"{GCA1}.funcscan", samples=samples, records=skipped)
            _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))


def test_register_unknown_capability_rejected(tmp_path):
    with pytest.raises(bft.HandoffError, match="outside"):
        _write_handoff(tmp_path / "handoffs",
                       f"{GCA1}.funcscan",
                       stages={"cazyme": {"state": "SUCCESS", "records": "x.tsv"}})
        _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))


def test_register_unexpected_stage_state_rejected(tmp_path):
    records = [
        ("amp", "SUCCESS", [_hit("amp", GCA1, "amp_contig1_pos1")]),
        ("arg", "QUARANTINED", []),
        ("bgc", "NO_HITS", []),
    ]
    with pytest.raises(bft.HandoffError, match="unexpected state"):
        _write_handoff(tmp_path / "handoffs",
                       f"{GCA1}.funcscan", records=records)
        _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))


@pytest.mark.parametrize("override,pattern", [
    ({"category": "arg"}, "does not match the records file category"),
    ({"sample_id": GCA2}, "claims sample"),
    ({"genome_id": GCA2}, "genome_id"),
    ({"status": "present"}, "is not 'detected'"),
    ({"feature_id": ""}, "no feature_id"),
])
def test_register_rejects_row_that_violates_the_registered_identity(tmp_path,
                                                                    override,
                                                                    pattern):
    with pytest.raises(bft.HandoffError, match=pattern):
        _write_handoff(tmp_path / "handoffs",
                       f"{GCA1}.funcscan",
                       records=[("amp", "SUCCESS",
                                 [dict(_hit("amp", GCA1, "amp_x"), **override)])])
        _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))


def test_register_rejects_row_filling_another_capability_columns(tmp_path):
    with pytest.raises(bft.HandoffError, match="different capability"):
        _write_handoff(tmp_path / "handoffs",
                       f"{GCA1}.funcscan",
                       records=[("amp", "SUCCESS",
                                 [_hit("amp", GCA1, "amp_x",
                                       prediction_tool="antiSMASH")])])
        _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))


@pytest.mark.parametrize("category,overrides,pattern", [
    ("arg", {"gene_symbol": "", "gene_name": "", "reference_accession": ""},
     "carries no evidence"),
    ("amp", {"contig_id": ""}, "missing required 'contig_id'"),
    ("amp", {"prob_macrel": "", "prob_neubi": "", "prob_ampir": "",
             "prob_amplify": "", "evalue_hmmer": ""}, "carries no evidence"),
    ("bgc", {"prediction_tool": ""}, "missing required 'prediction_tool'"),
    ("bgc", {"contig_id": ""}, "missing required 'contig_id'"),
])
def test_register_reasserts_child_evidence_rules(tmp_path, category, overrides,
                                                 pattern):
    with pytest.raises(bft.HandoffError, match=pattern):
        _write_handoff(tmp_path / "handoffs",
                       f"{GCA1}.funcscan",
                       records=[(category, "SUCCESS",
                                 [_hit(category, GCA1, f"{category}_x",
                                       **overrides)])])
        _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))


def test_register_accepts_bgc_row_with_empty_product_class(tmp_path):
    """Real comBGC (deepBGC) rows legitimately carry no product class; the
    pass-through value must not block registration."""
    _write_handoff(tmp_path / "handoffs",
                   f"{GCA1}.funcscan",
                   records=[("bgc", "SUCCESS",
                             [_hit("bgc", GCA1, "bgc_x",
                                   product_class="")])])
    out = _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))
    bgc = _read(out, "bgc_table.tsv")
    assert len(bgc) == 1
    assert bgc.iloc[0]["product_class"] == ""


def test_register_records_path_escaping_handoff_rejected(tmp_path):
    with pytest.raises(bft.HandoffError, match="escapes the handoff"):
        _write_handoff(tmp_path / "handoffs",
                       f"{GCA1}.funcscan",
                       stages={"amp": {"state": "SUCCESS",
                                       "records": "../outside/amp.tsv"}})
        _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))


def test_register_declared_records_file_missing_on_disk_rejected(tmp_path):
    with pytest.raises(bft.HandoffError, match="does not exist"):
        _write_handoff(tmp_path / "handoffs",
                       f"{GCA1}.funcscan",
                       stages={"amp": {"state": "SUCCESS",
                                       "records": "functional/x/amp.tsv"}})
        _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))


def test_register_rejects_field_count_mismatch_in_records(tmp_path):
    for i, bad_row in enumerate((["arg", GCA1, GCA1],
                                 ["arg", GCA1, GCA1] + ["x"] * 50)):
        root = tmp_path / f"handoffs{i}"
        handoff = root / f"{GCA1}.funcscan"
        handoff.mkdir(parents=True, exist_ok=True)
        rel = "functional/x/records.tsv"
        (handoff / rel).parent.mkdir(parents=True, exist_ok=True)
        with (handoff / rel).open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            w.writerow(bft.RECORD_COLUMNS)
            w.writerow(bad_row)
        _write_handoff(root,
                       f"{GCA1}.funcscan",
                       records=[("amp", "SKIPPED", [])],
                       stages={"arg": {"state": "SUCCESS", "records": rel}})
        mf = Path(root) / f"{GCA1}.funcscan" / "run_manifest.yml"
        import yaml as _y
        print("MANI", i, _y.safe_load(mf.read_text())["stages"])
        recf = Path(root) / f"{GCA1}.funcscan" / rel
        print("REC", i, recf.read_text().splitlines()[1][:40], "len", len(recf.read_text().splitlines()[1].split("\t")))
        with pytest.raises(bft.HandoffError, match="fields.*header"):
            bft.register(str(root), None, str(root / "out"))


def test_register_rejects_unknown_or_missing_record_columns(tmp_path):
    unknown = list(bft.RECORD_COLUMNS) + ["_smuggled"]
    dest = tmp_path / "unknown.tsv"
    with open(dest, "w", newline="", encoding="utf-8") as fh:
        fh.write("\t".join(unknown) + "\n")
        fh.write("\t".join(["" for _ in unknown]) + "\n")
    handoff = tmp_path / "handoffs" / f"{GCA1}.funcscan"
    handoff.mkdir(parents=True)
    rel = "functional/x/records.tsv"
    (handoff / rel).parent.mkdir(parents=True)
    (handoff / rel).write_bytes(dest.read_bytes())
    _write_handoff(tmp_path / "handoffs",
                   f"{GCA1}.funcscan",
                   records=[("amp", "SKIPPED", [])],
                   stages={"arg": {"state": "SUCCESS", "records": rel}})
    with pytest.raises(bft.HandoffError, match="outside the normalized"):
        _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))

    missing = list(bft.REQUIRED_ROW_CELLS)[:-1]
    dest2 = tmp_path / "missing.tsv"
    with open(dest2, "w", newline="", encoding="utf-8") as fh:
        fh.write("\t".join(missing) + "\n")
    handoff2 = tmp_path / "handoffs2" / f"{GCA1}.funcscan"
    handoff2.mkdir(parents=True)
    rel2 = "functional/x/records.tsv"
    (handoff2 / rel2).parent.mkdir(parents=True)
    (handoff2 / rel2).write_bytes(dest2.read_bytes())
    _write_handoff(tmp_path / "handoffs2",
                   f"{GCA1}.funcscan",
                   records=[("amp", "SKIPPED", [])],
                   stages={"amp": {"state": "SUCCESS", "records": rel2}})
    with pytest.raises(bft.HandoffError, match="lacks required record column"):
        bft.register(str(tmp_path / "handoffs2"), None, str(tmp_path / "w2out"))


def test_register_is_all_or_nothing(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{GCA1}.funcscan")
    root = tmp_path / "handoffs"
    bad = root / f"{GCA2}.funcscan"
    bad.mkdir()
    (bad / "run_manifest.yml").write_text("- not\n- a\n- mapping\n")
    with pytest.raises(bft.HandoffError, match="YAML mapping"):
        _register(tmp_path, handoffs=(f"{GCA1}.funcscan",))
    # Validation happens before any file is written, so the malformed second
    # handoff cannot leave the first handoff's tables behind.
    assert not (tmp_path / "out").exists()


def test_register_no_handoffs_fails_loud(tmp_path):
    root = tmp_path / "handoffs"
    root.mkdir()
    with pytest.raises(bft.HandoffError, match="no handoff directories"):
        bft.register(str(root), None, str(tmp_path / "out"))


def test_register_runs_deterministically_and_idempotently(tmp_path):
    out1 = _register(tmp_path / "w1", handoffs=(f"{GCA1}.funcscan",))
    out2 = _register(tmp_path / "w1", handoffs=(f"{GCA1}.funcscan",))
    for fname in ("amp_table.tsv", "arg_table.tsv", "bgc_table.tsv"):
        assert (out1 / fname).read_bytes() == (out2 / fname).read_bytes()


def test_register_run_id_stamped_when_env_present(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{GCA1}.funcscan")
    out = _register(tmp_path, handoffs=(f"{GCA1}.funcscan",),
                    env_run_id="abc123456789")
    amp = _read(out, "amp_table.tsv")
    assert amp.iloc[0]["run_id"] == "abc12345"


def test_cli_accepts_the_nextflow_invocation_shape(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{GCA1}.funcscan")
    result = subprocess.run(
        [sys.executable, "bin/builders/build_funcscan_tables.py",
         "--handoffs-dir", str(tmp_path / "handoffs"),
         "--output-dir", str(tmp_path / "out")],
        cwd=Path(__file__).resolve().parents[3],
        capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "out" / "amp_table.tsv").exists()
