import os
import tempfile
import unittest
from pathlib import Path

from archeaflow_identity import (
    REFERENCE_PYTHON_VERSION,
    VERSION,
    build_provenance_payload,
    validate_provenance_payload,
    write_provenance,
)


SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "install_shared_wheel.py"


class TestOfflineDeploymentContract(unittest.TestCase):
    def test_script_exists(self):
        self.assertTrue(SCRIPT.is_file())

    def test_script_pins_reference_runtime_and_version(self):
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertIn(f'EXPECTED_PYTHON = "{REFERENCE_PYTHON_VERSION}"', source)
        self.assertIn(f'EXPECTED_VERSION = "{VERSION}"', source)

    def test_install_commands_exclude_pythonpath(self):
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertIn('env.pop("PYTHONPATH", None)', source)
        self.assertIn('"--no-index"', source)
        self.assertIn('"--no-deps"', source)

    def test_provenance_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            wheel = Path(directory) / "archeaflow_identity-1.1.0-py3-none-any.whl"
            wheel.write_bytes(b"offline-wheel")
            payload = build_provenance_payload(wheel)
            validate_provenance_payload(payload)
            output = Path(directory) / "runtime.provenance.json"
            write_provenance(output, payload)
            self.assertEqual(
                output.read_text(encoding="utf-8").count("wheel_sha256"), 1
            )

    def test_environment_helper_removes_pythonpath(self):
        previous = os.environ.get("PYTHONPATH")
        os.environ["PYTHONPATH"] = "/must/not/be/used"
        try:
            namespace = {"__name__": "not_main"}
            exec(
                compile(SCRIPT.read_text(encoding="utf-8"), str(SCRIPT), "exec"),
                namespace,
                namespace,
            )
            cleaned = namespace["_clean_env"]()
            self.assertNotIn("PYTHONPATH", cleaned)
        finally:
            if previous is None:
                os.environ.pop("PYTHONPATH", None)
            else:
                os.environ["PYTHONPATH"] = previous


if __name__ == "__main__":
    unittest.main()
