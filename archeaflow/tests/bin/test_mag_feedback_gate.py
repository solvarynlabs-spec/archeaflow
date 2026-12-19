import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bin"))
import mag_feedback_gate as gate  # noqa: E402


def test_success_when_every_planned_sample_is_observed():
    assert gate.validate(
        ["sampleA", "sampleB"], ["sampleB", "sampleA"], ["sample1"], ["MAG_A", "MAG_B"]
    ) is True


def test_empty_plan_and_observed_is_success():
    assert gate.validate([], [], [], []) is True


def test_missing_planned_sample_fails_loudly():
    with pytest.raises(gate.GateError) as exc:
        gate.validate(["sampleA", "sampleB"], ["sampleA"], [], ["MAG_A"])
    message = str(exc.value)
    assert "sampleB" in message
    assert "no valid MAG assembly" in message


def test_duplicate_original_fasta_and_mag_fails_loudly():
    with pytest.raises(gate.GateError) as exc:
        gate.validate(["sampleA"], ["sampleA"], ["sampleA"], ["MAG_A"])
    message = str(exc.value)
    assert "sampleA" in message
    assert "duplicate functional analyses" in message


def test_duplicate_mag_id_across_source_samples_fails_loudly():
    with pytest.raises(gate.GateError) as exc:
        gate.validate(
            ["sampleA", "sampleB"], ["sampleA", "sampleB"], [], ["MAG_A", "MAG_A"]
        )
    message = str(exc.value)
    assert "duplicate MAG bin identity" in message
    assert "MAG_A" in message


def test_duplicate_mag_id_within_one_list_is_rejected():
    with pytest.raises(gate.GateError) as exc:
        gate.validate(["sampleA"], ["sampleA"], [], ["MAG_A", "MAG_A", "MAG_B"])
    message = str(exc.value)
    assert "duplicate MAG bin identity" in message
    assert "MAG_A" in message
    assert "MAG_B" not in message.split("duplicate MAG bin identity")[1]


@pytest.mark.parametrize(
    "planned, observed, existing, bin_ids",
    [
        ("sampleA", [], [], []),
        ([], "sampleA", [], []),
        ([], [], "sampleA", []),
        ([1], [], [], []),
        ([], [""], [], []),
        ([], [], [], [1]),
        ([], [], [], ["MAG_A", ""]),
    ],
)
def test_non_string_or_non_list_inputs_fail(planned, observed, existing, bin_ids):
    with pytest.raises(gate.GateError):
        gate.validate(planned, observed, existing, bin_ids)


def test_cli_writes_gate_only_on_success(tmp_path):
    planned = tmp_path / "planned.json"
    observed = tmp_path / "observed.json"
    existing = tmp_path / "existing.json"
    bin_ids = tmp_path / "bin_ids.json"
    planned.write_text(json.dumps(["sampleA"]), encoding="utf-8")
    observed.write_text(json.dumps(["sampleA"]), encoding="utf-8")
    existing.write_text(json.dumps([]), encoding="utf-8")
    bin_ids.write_text(json.dumps(["MAG_A"]), encoding="utf-8")
    gate_file = tmp_path / "gate.txt"
    result = gate.main(
        [
            "--planned",
            str(planned),
            "--observed",
            str(observed),
            "--existing",
            str(existing),
            "--bin-ids",
            str(bin_ids),
            "--gate",
            str(gate_file),
        ]
    )
    assert result == 0
    assert gate_file.read_text(encoding="utf-8") == "ok\n"


def test_cli_fails_without_writing_gate_on_missing_sample(tmp_path):
    planned = tmp_path / "planned.json"
    observed = tmp_path / "observed.json"
    existing = tmp_path / "existing.json"
    bin_ids = tmp_path / "bin_ids.json"
    planned.write_text(json.dumps(["sampleA"]), encoding="utf-8")
    observed.write_text(json.dumps([]), encoding="utf-8")
    existing.write_text(json.dumps([]), encoding="utf-8")
    bin_ids.write_text(json.dumps([]), encoding="utf-8")
    gate_file = tmp_path / "gate.txt"
    result = gate.main(
        [
            "--planned",
            str(planned),
            "--observed",
            str(observed),
            "--existing",
            str(existing),
            "--bin-ids",
            str(bin_ids),
            "--gate",
            str(gate_file),
        ]
    )
    assert result == 1
    assert not gate_file.exists()


def test_cli_fails_without_writing_gate_on_duplicate_bin_id(tmp_path):
    planned = tmp_path / "planned.json"
    observed = tmp_path / "observed.json"
    existing = tmp_path / "existing.json"
    bin_ids = tmp_path / "bin_ids.json"
    planned.write_text(json.dumps(["sampleA", "sampleB"]), encoding="utf-8")
    observed.write_text(json.dumps(["sampleA", "sampleB"]), encoding="utf-8")
    existing.write_text(json.dumps([]), encoding="utf-8")
    bin_ids.write_text(json.dumps(["MAG_A", "MAG_A"]), encoding="utf-8")
    gate_file = tmp_path / "gate.txt"
    result = gate.main(
        [
            "--planned",
            str(planned),
            "--observed",
            str(observed),
            "--existing",
            str(existing),
            "--bin-ids",
            str(bin_ids),
            "--gate",
            str(gate_file),
        ]
    )
    assert result == 1
    assert not gate_file.exists()
