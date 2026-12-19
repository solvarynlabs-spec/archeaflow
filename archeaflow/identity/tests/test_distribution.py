try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib

import unittest
from pathlib import Path

from archeaflow_identity import VERSION


PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


class TestDistributionConfiguration(unittest.TestCase):
    def test_pyproject_runtime_pin_is_exact_reference_version(self):
        config = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
        self.assertEqual(config["project"]["requires-python"], "==3.12.4")

    def test_pyproject_version_matches_package_version(self):
        config = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
        self.assertEqual(config["project"]["version"], "1.1.0")
        self.assertEqual(config["project"]["version"], VERSION)

    def test_console_script_entry_point_is_declared(self):
        config = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
        self.assertEqual(
            config["project"]["scripts"]["archeaflow-identity"],
            "archeaflow_identity.cli:main",
        )

    def test_no_external_runtime_dependencies(self):
        config = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
        self.assertEqual(config["project"]["dependencies"], [])


if __name__ == "__main__":
    unittest.main()
