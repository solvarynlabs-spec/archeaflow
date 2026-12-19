"""Tests for build_mag_table.py (MAG05-C canonical registration).

These run the builder directly over synthetic handoffs written to tmp_path,
mirroring the normalized layout the MAG05 adapter produces and the
ADAPTER_RESULT_CONSUMER transport copies. The builder is the only place where
a MAG05 handoff crosses into the canonical layer, so every failure mode it
refuses — wrong manifest version, identity disagreements, adapter genome_id
smuggling, escaping paths, inconsistent evidence staging — is asserted here.
"""

import csv
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "bin" / "builders"))
import build_mag_table as bmt  # noqa: E402

SM1 = "GCA_900110615"
SM2 = "GCA_000025685"
GOOD_VERSION = "5.5.0"
GOOD_RUN = "sample1-minigut"
DEFAULT_LINEAGE = "d__Archaea;p__Halobacteriota;c__Halobacteria"
DEFAULT_TAXONOMY = {"framework": "GTDB", "tool": "GTDB-Tk", "database": "GTDB",
                    "database_release": "R232", "marker_set": "ar122"}


def _write_handoff(root, name, *, sample_id=SM1, mags=None, version=GOOD_VERSION,
                   run_id=GOOD_RUN, manifest_version="1.1", pipeline="nf-core/mag",
                   taxonomy=None, qc=True, summary=None, metadata_yml=True,
                   assembly=True, manifest_extra=None):
    """Write one MAG05 normalized handoff directory.

    ``mags`` lists the entry dicts (default: one MAG_001/binneb2 entry).
    ``taxonomy``: a dict to use as the manifest taxonomy block + metadata
    metadata_yml, ``False`` to write no taxonomy at all, ``None`` for default.
    ``metadata_yml``: ``True`` (mirror the taxonomy block), ``False`` (no
    taxonomy_metadata.yml), or a dict to write a deliberately different file.
    ``qc``: ``True`` (default QC for every mag), ``False`` (no QC evidence),
    or a {mag_id: (completeness, contamination)} map.
    """
    handoff = root / name
    handoff.mkdir(parents=True, exist_ok=True)

    if mags is None:
        mags = [{
            "mag_id": "MAG_001", "sample_id": sample_id,
            "binner": "semibin2",
            "native_bin_id": "SPAdes-SemiBin2-sample1.0.fa",
            "fasta": f"bins/{sample_id}/MAG_001.fa",
        }]
    for m in mags:
        fa = handoff / m["fasta"]
        resolved = os.path.normpath((handoff / m["fasta"]).resolve())
        if not str(resolved).startswith(str(handoff.resolve()) + os.sep):
            continue  # deliberately invalid reference; never materialise it
        fa.parent.mkdir(parents=True, exist_ok=True)
        fa.write_text(f">{m['mag_id']}\nACGT\n")

    if assembly:
        a = handoff / f"assembly/{sample_id}/{sample_id}.contigs.fa"
        a.parent.mkdir(parents=True, exist_ok=True)
        a.write_text(f">{sample_id}\nACGTACGT\n")

    if taxonomy is not False:
        if taxonomy is None:
            taxonomy = dict(DEFAULT_TAXONOMY)
        if summary is None:
            summary = {m["mag_id"]: DEFAULT_LINEAGE for m in mags}
        s = handoff / f"taxonomy/{sample_id}/gtdbtk.ar122.summary.tsv"
        s.parent.mkdir(parents=True, exist_ok=True)
        lines = ["user_genome\tclassification"]
        lines += [f"{k}\t{v}" for k, v in summary.items()]
        s.write_text("\n".join(lines) + "\n")
        if metadata_yml:
            mfields = metadata_yml if isinstance(metadata_yml, dict) else taxonomy
            md = handoff / f"taxonomy/{sample_id}/taxonomy_metadata.yml"
            md.write_text("".join(f"{k}: {v}\n" for k, v in mfields.items()))

    if qc:
        qc_map = qc if isinstance(qc, dict) else {
            m["mag_id"]: ("96.4", "1.8") for m in mags}
        for mid, (comp, cont) in qc_map.items():
            p = handoff / f"qc/{sample_id}/{mid}_qc.tsv"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f"mag_id\tcompleteness\tcontamination\n{mid}\t{comp}\t{cont}\n")

    manifest = {
        "manifest_version": manifest_version,
        "pipeline": pipeline,
        "pipeline_version": version,
        "run_id": run_id,
        "samples": [{"sample_id": sample_id}],
        "mags": mags,
    }
    if taxonomy is not False:
        manifest["taxonomy"] = taxonomy
    if manifest_extra:
        manifest.update(manifest_extra)
    import yaml
    (handoff / "run_manifest.yml").write_text(yaml.safe_dump(manifest, sort_keys=False))
    return handoff


def _register(tmp_path, handoffs=(f"{SM1}.mag",), manifest_lines=None,
              assembler=None, env_run_id=None):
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
        bmt.register(str(root), manifest_arg, str(out), assembler)
    finally:
        if saved is None:
            os.environ.pop("ARCHEAFLOW_RUN_ID", None)
        else:
            os.environ["ARCHEAFLOW_RUN_ID"] = saved
    return out


def _read(out):
    return pd.read_csv(out / "mag_table.tsv", sep="\t", dtype=str,
                       keep_default_na=False)


def test_register_projects_a_mag_with_the_full_23_column_schema(tmp_path):
    out = _register(tmp_path, handoffs=(f"{SM1}.mag",))

    assert sorted(p.name for p in out.iterdir()) == ["mag_table.tsv"]
    df = _read(out)
    assert list(df.columns) == list(bmt.COLUMNS)
    assert len(df) == 1

    row = df.iloc[0]
    assert row["genome_id"] == SM1
    assert row["sample_id"] == SM1
    assert row["mag_id"] == "MAG_001"
    assert row["bin_fasta"] == f"bins/{SM1}/MAG_001.fa"
    assert row["source_assembly"] == f"assembly/{SM1}/{SM1}.contigs.fa"
    assert row["pipeline"] == "nf-core/mag"
    assert row["pipeline_version"] == GOOD_VERSION
    assert row["binner"] == "semibin2"
    assert row["run_id"] == GOOD_RUN
    assert row["native_bin_id"] == "SPAdes-SemiBin2-sample1.0.fa"
    assert row["completeness"] == "96.4"
    assert row["contamination"] == "1.8"
    assert row["binqc_status"] == ""
    assert row["mag_qc_status"] == bmt.QC_ASSESSED
    assert row["classification"] == DEFAULT_LINEAGE
    assert row["taxonomy_status"] == ""
    assert row["taxonomy_framework"] == "GTDB"
    assert row["taxonomy_tool"] == "GTDB-Tk"
    assert row["taxonomy_database"] == "GTDB"
    assert row["taxonomy_database_release"] == "R232"
    assert row["taxonomy_marker_set"] == "ar122"


def test_unmeasured_mag_is_explicitly_unassessed_not_silently_blank(tmp_path):
    """A MAG with no QC evidence is registered, but says it is unmeasured.

    MAG05 recovers a bin whatever its quality, so the bin is registered either
    way. What must never happen is the two cases collapsing into one
    indistinguishable row: before 1.2 a bin with no QC evidence was
    identifiable only by an empty completeness/contamination pair, which is
    exactly what a QC-passed MAG with unrecorded values would also look like.
    The whole point of the remediation is that a consumer can tell them apart
    without inferring anything from the bin itself.
    """
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag", qc=False)
    out = _register(tmp_path, handoffs=(f"{SM1}.mag",))

    row = _read(out).iloc[0]
    # The bin is still registered — "recovered" is not conditional on quality.
    assert row["mag_id"] == "MAG_001"
    # And its quality state is explicit rather than implied by blank columns.
    assert row["mag_qc_status"] == bmt.QC_UNASSESSED
    assert row["binqc_status"] == bmt.SKIPPED
    # No measurement is invented to go with the verdict.
    assert row["completeness"] == ""
    assert row["contamination"] == ""


def test_assessed_and_unassessed_mags_are_distinguishable_in_one_table(tmp_path):
    """A binner run that recovers some good and some fragment bins keeps both.

    This is the real Guerrero_A5_2M shape: nf-core/mag emitted three bins where
    one carried QC evidence and the tiny fragments did not, because the
    contamination stage was disabled. Every bin must survive registration, and
    the table must not imply the fragments were measured or, worse, that they
    passed.
    """
    mags = [
        {"mag_id": "MAG_001", "sample_id": SM1, "binner": "semibin2",
         "native_bin_id": "SPAdes-SemiBin2-sample1.0.fa",
         "fasta": f"bins/{SM1}/MAG_001.fa"},
        {"mag_id": "MAG_002", "sample_id": SM1, "binner": "semibin2",
         "native_bin_id": "SPAdes-SemiBin2-sample1.1.fa",
         "fasta": f"bins/{SM1}/MAG_002.fa"},
        {"mag_id": "MAG_003", "sample_id": SM1, "binner": "semibin2",
         "native_bin_id": "SPAdes-SemiBin2-sample1.2.fa",
         "fasta": f"bins/{SM1}/MAG_003.fa"},
    ]
    # Only MAG_001 has a QC record; .1 and .2 are the low-quality fragments.
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag", mags=mags,
                   qc={"MAG_001": ("91.5", "0.0")})
    out = _register(tmp_path, handoffs=(f"{SM1}.mag",))

    df = _read(out)
    assert len(df) == 3, "no recovered bin may be dropped for being unmeasured"
    by_id = df.set_index("mag_id")

    assert by_id.loc["MAG_001", "mag_qc_status"] == bmt.QC_ASSESSED
    assert by_id.loc["MAG_001", "completeness"] == "91.5"
    assert by_id.loc["MAG_001", "binqc_status"] == ""

    for fragment in ("MAG_002", "MAG_003"):
        assert by_id.loc[fragment, "mag_qc_status"] == bmt.QC_UNASSESSED
        assert by_id.loc[fragment, "binqc_status"] == bmt.SKIPPED
        assert by_id.loc[fragment, "completeness"] == ""
        assert by_id.loc[fragment, "contamination"] == ""

    # The verdict is a per-MAG column, not one value stamped on the run.
    assert set(df["mag_qc_status"]) == {bmt.QC_ASSESSED, bmt.QC_UNASSESSED}


def test_quality_verdict_is_derived_from_evidence_not_from_busco(tmp_path):
    """A binner-native BUSCO result must not become a quality verdict.

    nf-core/mag's own BUSCO step is a binner self-check, not the MIMAG quality
    gate, and in the C.1 run the MAG fragments scored 2.6% and 10.3% complete
    through that path. Reading a completeness number off BUSCO and reporting it
    as a canonical completeness would restate a binner diagnostic as a quality
    assessment. The verdict tracks only the presence of the QC record.
    """
    # A handoff with no MAG QC file, but with a binner's own BUSCO output
    # present and reporting high completeness.
    handoff = _write_handoff(tmp_path / "handoffs", f"{SM1}.mag", qc=False)
    busco = handoff / "busco" / SM1 / "run_busco" / "short_summary.specific.busco.tsv"
    busco.parent.mkdir(parents=True, exist_ok=True)
    busco.write_text("C:99.4%\tS:0.6%\t123\t4\n")

    out = _register(tmp_path, handoffs=(f"{SM1}.mag",))

    row = _read(out).iloc[0]
    assert row["mag_qc_status"] == bmt.QC_UNASSESSED
    assert row["completeness"] == "", "BUSCO must not be transcribed as canonical completeness"
    assert row["contamination"] == ""


def test_quality_verdict_does_not_invent_a_pass_verdict(tmp_path):
    """The verdict is a measurement state, never a pass/fail token.

    MIMAG thresholds are a C.2 decision and are explicitly out of scope here.
    Even a MAG with excellent transcribed values gets ASSESSED, never a
    quality label, so no consumer can read a pass verdict that no run
    performed and no threshold authorised.
    """
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag",
                   qc={"MAG_001": ("98.0", "0.5")})
    out = _register(tmp_path, handoffs=(f"{SM1}.mag",))

    row = _read(out).iloc[0]
    assert row["mag_qc_status"] == bmt.QC_ASSESSED
    assert "PASS" not in row["mag_qc_status"].upper()
    assert "high" not in row["mag_qc_status"].lower()
    # The verdict vocabulary is closed, so no future value can sneak in.
    assert bmt.QC_ASSESSED in {"ASSESSED", "UNASSESSED"}
    assert bmt.QC_UNASSESSED in {"ASSESSED", "UNASSESSED"}


def test_register_multiple_mags_for_one_genome(tmp_path):
    mags = [
        {"mag_id": "MAG_001", "sample_id": SM1, "binner": "semibin2",
         "native_bin_id": "x.0.fa", "fasta": f"bins/{SM1}/MAG_001.fa"},
        {"mag_id": "MAG_002", "sample_id": SM1, "binner": "metabat2",
         "native_bin_id": "y.fa", "fasta": f"bins/{SM1}/MAG_002.fa"},
    ]
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag", mags=mags)
    out = _register(tmp_path, handoffs=(f"{SM1}.mag",))

    df = _read(out)
    assert len(df) == 2
    assert set(df["mag_id"]) == {"MAG_001", "MAG_002"}
    assert (df["genome_id"] == SM1).all()


def test_register_duplicate_key_rejected_within_a_handoff(tmp_path):
    mags = [
        {"mag_id": "MAG_001", "sample_id": SM1, "binner": "semibin2",
         "native_bin_id": "x.0.fa", "fasta": f"bins/{SM1}/MAG_001.fa"},
        {"mag_id": "MAG_001", "sample_id": SM1, "binner": "metabat2",
         "native_bin_id": "y.fa", "fasta": f"bins/{SM1}/MAG_001_dup.fa"},
    ]
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag", mags=mags)
    with pytest.raises(bmt.HandoffError, match="duplicate"):
        bmt.register(str(tmp_path / "handoffs"), None, str(tmp_path / "out"), None)


def test_register_duplicate_key_rejected_across_handoffs(tmp_path):
    # Force a cross-handoff collision by making both handoffs target the same
    # genome and recovering the same MAG.
    _write_handoff(tmp_path / "handoffs2", f"{SM1}.mag")
    _write_handoff(tmp_path / "handoffs2", f"{SM2}.mag", sample_id=SM1,
                   mags=[{"mag_id": "MAG_001", "sample_id": SM1,
                          "binner": "x", "fasta": f"bins/{SM1}/MAG_001.fa"}])
    with pytest.raises(bmt.HandoffError, match="duplicate"):
        bmt.register(str(tmp_path / "handoffs2"), None, str(tmp_path / "out2"), None)


def test_register_v11_manifest_accepted(tmp_path):
    out = _register(tmp_path, handoffs=(f"{SM1}.mag",))
    assert (out / "mag_table.tsv").exists()


def test_register_v10_manifest_rejected(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag", manifest_version="1.0")
    with pytest.raises(bmt.HandoffError, match="v1.0 is tolerated"):
        _register(tmp_path, handoffs=(f"{SM1}.mag",))


def test_register_absent_manifest_version_rejected(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag",
                   manifest_extra={"manifest_version": None})
    with pytest.raises(bmt.HandoffError, match="manifest_version"):
        _register(tmp_path, handoffs=(f"{SM1}.mag",))


def test_register_paths_are_relative_only(tmp_path):
    out = _register(tmp_path / "w", handoffs=(f"{SM1}.mag",))
    df = _read(out)
    assert not any(os.path.isabs(v) for v in df["bin_fasta"])
    assert not any(os.path.isabs(v) for v in df["source_assembly"])
    assert df.iloc[0]["bin_fasta"] == f"bins/{SM1}/MAG_001.fa"
    assert not df.iloc[0]["bin_fasta"].startswith("/")


@pytest.mark.parametrize("bad_fasta", [
    "/absolute/bins/X.fa",
    "../escaping.fa",
    "bins/../../../outside.fa",
])
def test_register_path_outside_the_root_rejected(tmp_path, bad_fasta):
    mags = [{"mag_id": "MAG_001", "sample_id": SM1, "binner": "semibin2",
             "fasta": bad_fasta}]
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag", mags=mags)
    with pytest.raises(bmt.HandoffError, match="absolute|outside the handoff"):
        _register(tmp_path, handoffs=(f"{SM1}.mag",))


def test_register_optional_qc_absent_is_skipped(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag", qc=False)
    out = _register(tmp_path, handoffs=(f"{SM1}.mag",))
    df = _read(out)
    assert df.iloc[0]["completeness"] == ""
    assert df.iloc[0]["contamination"] == ""
    assert df.iloc[0]["binqc_status"] == "SKIPPED"


def test_register_optional_taxonomy_absent_is_skipped(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag", taxonomy=False)
    out = _register(tmp_path, handoffs=(f"{SM1}.mag",))
    df = _read(out)
    assert df.iloc[0]["classification"] == ""
    assert df.iloc[0]["taxonomy_status"] == "SKIPPED"
    assert df.iloc[0]["taxonomy_framework"] == ""
    assert df.iloc[0]["taxonomy_tool"] == ""
    assert df.iloc[0]["taxonomy_database"] == ""
    assert df.iloc[0]["taxonomy_database_release"] == ""
    assert df.iloc[0]["taxonomy_marker_set"] == ""
    assert df.iloc[0]["taxonomy_tool_version"] == ""


def test_register_taxonomy_tool_version_stays_empty(tmp_path):
    out = _register(tmp_path, handoffs=(f"{SM1}.mag",))
    df = _read(out)
    assert set(df["taxonomy_tool_version"]) == {""}


def test_register_assembler_comes_only_from_the_parent_seam(tmp_path):
    out = _register(tmp_path, handoffs=(f"{SM1}.mag",), assembler="megahit")
    assert _read(out).iloc[0]["assembler"] == "megahit"

    out2 = _register(tmp_path / "w2", handoffs=(f"{SM1}.mag",), assembler=None)
    assert _read(out2).iloc[0]["assembler"] == ""


def test_register_adapter_genome_id_cannot_replace_parent_identity(tmp_path):
    # A rogue mags entry carrying an adapter MAG genome_id that disagrees with
    # the parent identity is refused, not silently transcribed.
    mags = [{"mag_id": "MAG_001", "sample_id": SM1, "binner": "semibin2",
             "fasta": f"bins/{SM1}/MAG_001.fa", "genome_id": "ADAPTER-MAG-9"}]
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag", mags=mags)
    with pytest.raises(bmt.HandoffError, match="cannot replace the parent genome identity"):
        _register(tmp_path, handoffs=(f"{SM1}.mag",))

    # A mags entry repeating the parent identity is redundant and ignored;
    # the registered genome_id stays the manifest's.
    mags_ok = [dict(mags[0], genome_id=SM1)]
    _write_handoff(tmp_path / "handoffs2", f"{SM1}.mag", mags=mags_ok)
    out = _register(tmp_path / "w2", handoffs=(f"{SM1}.mag",))
    assert _read(out).iloc[0]["genome_id"] == SM1


def test_register_runs_deterministically_and_idempotently(tmp_path):
    out1 = _register(tmp_path / "w1", handoffs=(f"{SM1}.mag",))
    out2 = _register(tmp_path / "w1", handoffs=(f"{SM1}.mag",))
    assert (out1 / "mag_table.tsv").read_bytes() == (out2 / "mag_table.tsv").read_bytes()


def test_register_run_id_is_the_manifest_stamp_not_the_session(tmp_path):
    # stamp_run_id=False: the parent session id must not overwrite the #10
    # column, whose semantic is the MAG05 sub-run id.
    out = _register(tmp_path, handoffs=(f"{SM1}.mag",), env_run_id="abc123456789")
    df = _read(out)
    assert list(df.columns) == list(bmt.COLUMNS)  # no extra appended run_id
    assert set(df["run_id"]) == {GOOD_RUN}


def test_register_zero_mag_handoff_is_a_header_only_table(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag", mags=[], qc=False,
                   taxonomy=False, assembly=False)
    out = _register(tmp_path, handoffs=(f"{SM1}.mag",))
    df = _read(out)
    assert df.empty
    assert list(df.columns) == list(bmt.COLUMNS)


def test_register_handoff_absent_from_manifest_is_refused(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag")
    with pytest.raises(bmt.HandoffError, match="not listed in the genome-id manifest"):
        _register(tmp_path, handoffs=(f"{SM1}.mag",),
                  manifest_lines=[(SM1, "some_other.mag")])


def test_register_manifest_identity_must_agree_with_handoff_sample(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag")
    with pytest.raises(bmt.HandoffError, match="identity is ambiguous"):
        _register(tmp_path, handoffs=(f"{SM1}.mag",),
                  manifest_lines=[(SM2, f"{SM1}.mag")])


def test_register_non_mag_pipeline_rejected(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag", pipeline="nf-core/funcscan")
    with pytest.raises(bmt.HandoffError, match="not a MAG05 normalized handoff"):
        _register(tmp_path, handoffs=(f"{SM1}.mag",))


def test_register_missing_source_assembly_rejected(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag", assembly=False)
    with pytest.raises(bmt.HandoffError, match="does not exist"):
        _register(tmp_path, handoffs=(f"{SM1}.mag",))


def test_register_taxonomy_runs_but_summary_missing_a_mag_rejected(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag",
                   summary={"MAG_999": DEFAULT_LINEAGE})
    with pytest.raises(bmt.HandoffError, match="no classification for"):
        _register(tmp_path, handoffs=(f"{SM1}.mag",))


def test_register_taxonomy_declared_but_summary_missing_rejected(tmp_path):
    _write_handoff(tmp_path / "handoffs2", f"{SM1}.mag", taxonomy=False)
    (tmp_path / "handoffs2" / f"{SM1}.mag" / "taxonomy").mkdir(parents=True, exist_ok=True)
    # patch the manifest back to declaring taxonomy so the run claims it ran
    import yaml
    hp = tmp_path / "handoffs2" / f"{SM1}.mag"
    m = yaml.safe_load((hp / "run_manifest.yml").read_text())
    m["taxonomy"] = dict(DEFAULT_TAXONOMY)
    (hp / "run_manifest.yml").write_text(yaml.safe_dump(m, sort_keys=False))
    with pytest.raises(bmt.HandoffError, match="does not exist"):
        bmt.register(str(tmp_path / "handoffs2"), None, str(tmp_path / "out"), None)


def test_register_taxonomy_metadata_disagreement_rejected(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag",
                   metadata_yml=dict(DEFAULT_TAXONOMY, database_release="R220"))
    with pytest.raises(bmt.HandoffError, match="disagreement"):
        _register(tmp_path, handoffs=(f"{SM1}.mag",))


def test_register_malformed_qc_file_rejected(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag", qc=False)
    qc = tmp_path / "handoffs" / f"{SM1}.mag" / "qc" / SM1
    qc.mkdir(parents=True, exist_ok=True)
    (qc / "MAG_001_qc.tsv").write_text("not\ta\tqcf\nfile\n")
    with pytest.raises(bmt.HandoffError, match="not a normalized MAG QC file"):
        _register(tmp_path, handoffs=(f"{SM1}.mag",))


def test_register_qc_file_for_another_mag_rejected(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag", qc=False)
    qc = tmp_path / "handoffs" / f"{SM1}.mag" / "qc" / SM1
    qc.mkdir(parents=True, exist_ok=True)
    (qc / "MAG_001_qc.tsv").write_text(
        "mag_id\tcompleteness\tcontamination\nMAG_666\t10\t20\n")
    with pytest.raises(bmt.HandoffError, match="belongs to"):
        _register(tmp_path, handoffs=(f"{SM1}.mag",))


def test_register_missing_pipeline_version_or_run_id_rejected(tmp_path):
    for missing in ("pipeline_version", "run_id"):
        hp = _write_handoff(tmp_path / "h", f"{SM1}.mag")
        import yaml
        m = yaml.safe_load((hp / "run_manifest.yml").read_text())
        m[missing] = "  "
        (hp / "run_manifest.yml").write_text(yaml.safe_dump(m, sort_keys=False))
        with pytest.raises(bmt.HandoffError, match="non-empty"):
            bmt.register(str(tmp_path / "h"), None, str(tmp_path / "out"), None)
        (hp / "run_manifest.yml").unlink()


def test_register_is_all_or_nothing(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag")
    bad = tmp_path / "handoffs" / f"{SM2}.mag"
    bad.mkdir()
    (bad / "run_manifest.yml").write_text("- not\n- a\n- mapping\n")
    with pytest.raises(bmt.HandoffError, match="YAML mapping"):
        bmt.register(str(tmp_path / "handoffs"), None, str(tmp_path / "out"), None)
    assert not (tmp_path / "out").exists()


def test_register_no_handoffs_fails_loud(tmp_path):
    root = tmp_path / "empty"
    root.mkdir()
    with pytest.raises(bmt.HandoffError, match="no handoff directories"):
        bmt.register(str(root), None, str(tmp_path / "out"), None)


def test_cli_accepts_the_nextflow_invocation_shape(tmp_path):
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag")
    result = subprocess.run(
        [sys.executable, "bin/builders/build_mag_table.py",
         "--handoffs-dir", str(tmp_path / "handoffs"),
         "--assembler", "megahit",
         "--output-dir", str(tmp_path / "out")],
        cwd=Path(__file__).resolve().parents[3],
        capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    df = _read(tmp_path / "out")
    assert len(df) == 1
    assert df.iloc[0]["assembler"] == "megahit"
    assert df.iloc[0]["genome_id"] == SM1


def test_cli_runs_through_the_dispatcher(tmp_path):
    import os
    _write_handoff(tmp_path / "handoffs", f"{SM1}.mag")
    env = dict(os.environ)
    REPO = Path(__file__).resolve().parents[3]
    env["PATH"] = f"{REPO / 'bin'}{os.pathsep}{env['PATH']}"
    result = subprocess.run(
        ["archeaflow_build.py", "mag_table",
         "--handoffs-dir", str(tmp_path / "handoffs"),
         "--output-dir", str(tmp_path / "out")],
        env=env, capture_output=True, text=True,
        cwd=REPO)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "out" / "mag_table.tsv").exists()