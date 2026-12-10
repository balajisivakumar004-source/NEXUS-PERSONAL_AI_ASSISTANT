import sys
import tomllib
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


class TestDependencyMetadataConsistency(unittest.TestCase):
    """Focused MAINT-C-01B checks for PEP 621 / requirements / constraints consistency."""

    @classmethod
    def setUpClass(cls):
        cls.pyproject_path = PROJECT_ROOT / "pyproject.toml"
        cls.requirements_path = PROJECT_ROOT / "requirements.txt"
        cls.constraints_path = PROJECT_ROOT / "constraints.txt"

        with cls.pyproject_path.open("rb") as f:
            cls.pyproject = tomllib.load(f)

        cls.req_lines = [
            line.strip()
            for line in cls.requirements_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        cls.constraint_lines = [
            line.strip()
            for line in cls.constraints_path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]

    def test_cryptography_declared_and_pinned_consistently(self):
        project_deps = self.pyproject["project"]["dependencies"]
        self.assertIn("cryptography>=41.0.5,<51.0.0", project_deps)
        self.assertIn("cryptography>=41.0.5,<51.0.0", self.req_lines)
        self.assertIn("cryptography==50.0.2", self.constraint_lines)

    def test_pyproject_and_requirements_runtime_parity(self):
        project_deps = self.pyproject["project"]["dependencies"]
        self.assertEqual(len(project_deps), len(set(project_deps)))
        self.assertEqual(set(project_deps), set(self.req_lines))

    def test_cheroot_remains_optional_and_dev_extra_intact(self):
        project_deps = self.pyproject["project"]["dependencies"]
        self.assertFalse(any(dep.lower().startswith("cheroot") for dep in project_deps))
        self.assertFalse(any(dep.lower().startswith("cheroot") for dep in self.req_lines))

        opt_deps = self.pyproject["project"]["optional-dependencies"]
        self.assertIn("production", opt_deps)
        self.assertEqual(opt_deps["production"], ["cheroot>=10.0.0,<12.0.0"])

        self.assertIn("dev", opt_deps)
        self.assertEqual(
            opt_deps["dev"],
            ["pytest>=8.0.0,<9.0.0", "coverage>=7.0.0,<8.0.0"],
        )


if __name__ == "__main__":
    unittest.main()
