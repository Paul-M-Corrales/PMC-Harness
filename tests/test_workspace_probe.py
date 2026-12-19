"""Local fixtures for the PMC workspace preflight; no client policy is exercised."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import workspace_probe  # noqa: E402


class WorkspaceProbeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "project"
        self.root.mkdir()
        (self.root / "README.md").write_text("ordinary fixture\n", encoding="utf-8")

    def test_allowed_read(self):
        result = workspace_probe.probe(self.root, Path("README.md"), cwd=self.root)
        self.assertEqual(result["status"], "read_ok")
        self.assertNotIn("ordinary fixture", str(result))

    def test_wrong_root_stops_before_read(self):
        other = Path(self.temp.name) / "other"
        other.mkdir()

        def forbidden(_path):
            self.fail("reader ran in the wrong root")

        result = workspace_probe.probe(self.root, Path("README.md"), cwd=other, reader=forbidden)
        self.assertEqual(result["status"], "wrong_root")

    def test_simulated_policy_rejection(self):
        def rejected(_path):
            raise PermissionError("rejected: blocked by policy")

        result = workspace_probe.probe(self.root, Path("README.md"), cwd=self.root, reader=rejected)
        self.assertEqual(result["status"], "policy_rejected")
        self.assertIn("blocked by policy", result["observed"])

    def test_missing_file_and_unavailable_reader(self):
        missing = workspace_probe.probe(self.root, Path("absent.md"), cwd=self.root)
        unavailable = workspace_probe.probe(self.root, Path("README.md"), cwd=self.root, reader=None)
        self.assertEqual(missing["status"], "missing_file")
        self.assertEqual(unavailable["status"], "tool_unavailable")

    def test_generic_failure_keeps_observed_response(self):
        def denied(_path):
            raise PermissionError("access denied")

        result = workspace_probe.probe(self.root, Path("README.md"), cwd=self.root, reader=denied)
        self.assertEqual(result["status"], "undetermined")
        self.assertIn("access denied", result["observed"])


if __name__ == "__main__":
    unittest.main()
