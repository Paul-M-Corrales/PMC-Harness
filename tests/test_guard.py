"""The guard blocks secrets and destructive commands, asks before publishing, and fails closed."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "hooks"))
import pmc_guard  # noqa: E402


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.rules = pmc_guard.load_rules(self.tmp.name)

    def act(self, tool, **args):
        return pmc_guard.decide({"tool_name": tool, "tool_input": args}, self.rules)[0]

    def test_secrets(self):
        for path in ("/p/.env", r"C:\p\secrets\a.txt", "/home/u/.ssh/id_rsa", "/p/key.pem"):
            self.assertEqual(self.act("Read", file_path=path), "deny", path)
        self.assertEqual(self.act("Read", file_path="/p/.env.example"), "pass")
        self.assertEqual(self.act("Bash", command="cat .env"), "deny")

    def test_search_filters_count_as_paths(self):
        self.assertEqual(self.act("Grep", path=".", glob=".env*", pattern="x"), "deny")
        self.assertEqual(self.act("Glob", pattern="**/*.pem"), "deny")
        self.assertEqual(self.act("Glob", pattern="*.{pem,key}"), "deny")
        self.assertEqual(self.act("Bash", command="cat .env*"), "deny")
        self.assertEqual(self.act("Grep", pattern=".env", glob="*.py"), "pass")

    def test_commands(self):
        for command in ("rm -rf out", "git push --force", "git reset --hard", "Remove-Item x -Recurse"):
            self.assertEqual(self.act("Bash", command=command), "deny", command)
        for command in ("git push origin main", "npm install x", "pip install y"):
            self.assertEqual(self.act("Bash", command=command), "ask", command)
        self.assertEqual(self.act("Bash", command="python -m unittest"), "pass")

    def test_project_rules_only_add(self):
        config = Path(self.tmp.name, ".claude")
        config.mkdir()
        (config / "guard.json").write_text(json.dumps({"denyRead": [], "denyCommands": [r"\bshutdown\b"]}), encoding="utf-8")
        self.rules = pmc_guard.load_rules(self.tmp.name)
        self.assertEqual(self.act("Bash", command="shutdown now"), "deny")
        self.assertEqual(self.act("Read", file_path=".env"), "deny")

    def test_as_a_hook(self):
        def run(text):
            return subprocess.run([sys.executable, str(ROOT / "hooks" / "pmc_guard.py")], input=text,
                                  capture_output=True, text=True).returncode
        deny = {"cwd": self.tmp.name, "tool_name": "Read", "tool_input": {"file_path": ".env"}}
        self.assertEqual(run(json.dumps(deny)), 2)
        self.assertEqual(run(json.dumps({"cwd": self.tmp.name, "tool_name": "Read", "tool_input": {"file_path": "a"}})), 0)
        self.assertEqual(run("not json"), 2)


if __name__ == "__main__":
    unittest.main()
