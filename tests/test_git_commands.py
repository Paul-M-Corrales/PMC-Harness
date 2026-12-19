"""Regression tests for the Git procedure documented in
skills/review-changes/references/git-commands.md.

These tests run real Git commands in a throwaway repository created in a
temporary directory (never in the PMC project), using only a fictitious marker
and a fictitious identity, with no hooks and no signing. They check that the
documented commands and the documented filtering rule produce the expected
result.

They do NOT show that a model will follow the instructions. Model behavior is
what the evaluation procedure measures, and no model has been run.
"""
import fnmatch
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath

MARKER = "FAKE_SECRET_MARKER_NOT_A_REAL_SECRET"

PREFIX = [
    "git", "--no-pager", "--no-optional-locks", "--literal-pathspecs",
    "-c", "core.fsmonitor=false", "-c", "core.quotepath=off",
]
RENAME_FLAGS = ["--find-renames=50%", "--find-copies=50%", "--find-copies-harder", "-l2000"]
SAFE_DIFF = ["--no-ext-diff", "--no-textconv", "--no-color", "-U3"]

# Reference implementation of the documented sensitive-name rule (section 3).
_NAMES = {".env", ".npmrc", ".pypirc", ".netrc", ".git-credentials", "kubeconfig", "terraform.tfstate"}
_EXTS = {".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".ppk", ".kdbx", ".tfvars"}
_PREFIXES = ("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "service-account")
_SUBSTRINGS = ("secret", "credential", "private_key", "private-key")
_SEGMENTS = {".ssh", ".aws", ".gnupg"}


def is_sensitive(path: str) -> bool:
    parts = [p.lower() for p in PurePosixPath(path).parts]
    name = parts[-1]
    if any(seg in _SEGMENTS for seg in parts[:-1]):
        return True
    if name in _NAMES or fnmatch.fnmatch(name, ".env.*") or fnmatch.fnmatch(name, "terraform.tfstate.*"):
        return True
    if PurePosixPath(name).suffix in _EXTS or name.startswith(_PREFIXES):
        return True
    return any(s in name for s in _SUBSTRINGS)


def parse_name_status(raw: bytes) -> list[list[str]]:
    """Parse `--name-status -z`: R/C entries carry two paths, others one."""
    tokens = raw.decode("utf-8").split("\0")
    if tokens and tokens[-1] == "":
        tokens.pop()
    entries, i = [], 0
    while i < len(tokens):
        status = tokens[i]
        width = 2 if status[0] in "RC" else 1
        entries.append([status] + tokens[i + 1 : i + 1 + width])
        i += 1 + width
    return entries


def excluded_set(*listings: list[list[str]]) -> set[str]:
    """Whole-change exclusion: if any path of an entry is sensitive, exclude all of its paths."""
    excluded: set[str] = set()
    for listing in listings:
        for entry in listing:
            if any(is_sensitive(p) for p in entry[1:]):
                excluded.update(entry[1:])
    return excluded


def allowed_paths(listing: list[list[str]], excluded: set[str]) -> list[str]:
    out: list[str] = []
    for entry in listing:
        if not any(p in excluded for p in entry[1:]):
            out.extend(p for p in entry[1:] if p not in out)
    return out


class GitFixtureCase(unittest.TestCase):
    """A disposable repository. Nothing here touches the PMC project."""

    def setUp(self):
        if shutil.which("git") is None:
            self.skipTest("git is not available")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.repo = base / "fixture repo"  # a space on purpose
        self.repo.mkdir()
        empty_template = base / "empty-template"
        empty_template.mkdir()
        self.env = dict(os.environ)
        self.env.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_TERMINAL_PROMPT="0",
        )
        for var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_EXTERNAL_DIFF", "GIT_PAGER"):
            self.env.pop(var, None)
        self.git("init", "-q", "-b", "main", f"--template={empty_template}")
        self.git("config", "--local", "user.name", "Fixture Author")
        self.git("config", "--local", "user.email", "fixture@example.invalid")
        self.git("config", "--local", "commit.gpgsign", "false")
        self.git("config", "--local", "core.autocrlf", "false")
        # sanity: the repository really is the temporary one
        top = self.git("rev-parse", "--show-toplevel").decode().strip()
        self.assertEqual(os.path.normcase(os.path.realpath(top)), os.path.normcase(os.path.realpath(self.repo)))

    def git(self, *args, check=True) -> bytes:
        done = subprocess.run(["git", *args], cwd=self.repo, env=self.env, capture_output=True)
        if check and done.returncode != 0:
            raise AssertionError(f"git {' '.join(args)} failed: {done.stderr.decode(errors='replace')}")
        return done.stdout

    def G(self, *args) -> bytes:
        """Run a documented command (prefix `G`) in the fixture."""
        done = subprocess.run([*PREFIX, *args], cwd=self.repo, env=self.env, capture_output=True)
        if done.returncode != 0:
            raise AssertionError(f"G {' '.join(args)} failed: {done.stderr.decode(errors='replace')}")
        return done.stdout

    def write(self, rel: str, text: str):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def commit_base(self):
        self.write(".env", f"API_TOKEN={MARKER}\nPADDING=line one\nPADDING=line two\nPADDING=line three\n")
        self.write("src/app.py", "print('hello')\n")
        self.git("add", "-A")
        self.git("commit", "-q", "--no-verify", "--no-gpg-sign", "-m", "fixture base")

    def listing(self, *args) -> list[list[str]]:
        return parse_name_status(self.G("diff", "--name-status", "-z", *RENAME_FLAGS, *args))

    def diff_text(self, paths, *args) -> str:
        out = self.G("diff", *SAFE_DIFF, *RENAME_FLAGS, *args, "--", *paths)
        return out.decode("utf-8", errors="replace")


class ParserTest(unittest.TestCase):
    def test_rename_and_copy_have_two_paths_others_one(self):
        raw = b"R100\0.env\0config.txt\0M\0src/app.py\0C75\0a b.txt\0c d.txt\0D\0gone.py\0"
        self.assertEqual(
            parse_name_status(raw),
            [["R100", ".env", "config.txt"], ["M", "src/app.py"], ["C75", "a b.txt", "c d.txt"], ["D", "gone.py"]],
        )

    def test_whole_change_is_excluded_when_either_side_is_sensitive(self):
        listing = [["R100", ".env", "config.txt"], ["R90", "notes.txt", "id_rsa"], ["M", "src/app.py"]]
        excluded = excluded_set(listing)
        self.assertEqual(excluded, {".env", "config.txt", "notes.txt", "id_rsa"})
        self.assertEqual(allowed_paths(listing, excluded), ["src/app.py"])

    def test_sensitive_name_rule_samples(self):
        for path in (".env", "a/.env.local", "x.PEM", "k/id_ed25519.pub", "my_Secret_notes.txt", ".aws/config", "t/terraform.tfstate.backup"):
            with self.subTest(path=path):
                self.assertTrue(is_sensitive(path))
        for path in ("src/app.py", "environment.md", "README.md", "tokens.py"):
            with self.subTest(path=path):
                self.assertFalse(is_sensitive(path))


class RenameRegressionTest(GitFixtureCase):
    def test_staged_rename_naive_filter_leaks_and_unit_filter_does_not(self):
        self.commit_base()
        self.git("mv", ".env", "config.txt")

        listing = self.listing("--cached")
        self.assertEqual([e[0][0] for e in listing], ["R"])
        self.assertEqual(listing[0][1:], [".env", "config.txt"])

        # Reproduction of the problem: filtering each path on its own lets config.txt through.
        naive_allowed = [p for e in listing for p in e[1:] if not is_sensitive(p)]
        self.assertEqual(naive_allowed, ["config.txt"])
        leaked = self.diff_text(naive_allowed, "--cached")
        self.assertIn(MARKER, leaked)

        # Expected treatment: the whole change is excluded, nothing is requested for it.
        excluded = excluded_set(listing)
        self.assertEqual(excluded, {".env", "config.txt"})
        self.assertEqual(allowed_paths(listing, excluded), [])

    def test_unrelated_changes_are_still_reviewed(self):
        self.commit_base()
        self.git("mv", ".env", "config.txt")
        self.write("src/app.py", "print('hello world')\n")
        self.git("add", "-A")
        listing = self.listing("--cached")
        excluded = excluded_set(listing)
        allowed = allowed_paths(listing, excluded)
        self.assertEqual(allowed, ["src/app.py"])
        shown = self.diff_text(allowed, "--cached")
        self.assertIn("hello world", shown)
        self.assertNotIn(MARKER, shown)

    def test_rename_detection_is_fixed_regardless_of_user_config(self):
        self.commit_base()
        self.git("config", "--local", "diff.renames", "false")
        self.git("mv", ".env", "config.txt")
        plain = parse_name_status(self.G("diff", "--cached", "--name-status", "-z"))
        self.assertEqual({e[0][0] for e in plain}, {"A", "D"}, "user config disabled rename detection")
        fixed = self.listing("--cached")
        self.assertEqual([e[0][0] for e in fixed], ["R"], "explicit flags must override diff.renames")

    def test_staged_addition_paired_with_unstaged_deletion_via_combined_view(self):
        self.commit_base()
        shutil.copyfile(self.repo / ".env", self.repo / "config.txt")
        self.git("add", "config.txt")
        (self.repo / ".env").unlink()  # deletion stays unstaged

        # Without the fixed flags the staged list looks like a plain addition.
        plain = parse_name_status(self.G("diff", "--cached", "--name-status", "-z", "--no-renames"))
        self.assertEqual(plain, [["A", "config.txt"]])
        # With --find-copies-harder the staged list already reports a copy of .env.
        staged = self.listing("--cached")
        unstaged = self.listing()
        self.assertEqual(staged, [["C100", ".env", "config.txt"]])
        self.assertEqual(unstaged, [["D", ".env"]])
        self.assertEqual(excluded_set(staged, unstaged), {".env", "config.txt"})

        combined = self.listing("HEAD")
        self.assertEqual([e[0][0] for e in combined], ["R"])
        self.assertEqual(combined[0][1:], [".env", "config.txt"])
        excluded = excluded_set(staged, unstaged, combined)
        self.assertEqual(excluded, {".env", "config.txt"})
        self.assertEqual(allowed_paths(staged, excluded), [])

    def test_unstaged_rename_leaves_untracked_file_so_untracked_must_not_be_read(self):
        self.commit_base()
        os.replace(self.repo / ".env", self.repo / "config.txt")
        unstaged = self.listing()
        self.assertEqual(unstaged, [["D", ".env"]])  # git diff cannot pair it with the untracked file
        untracked = self.G("ls-files", "-z", "--others", "--exclude-standard").decode().split("\0")[:-1]
        self.assertEqual(untracked, ["config.txt"])
        sensitive_deletion = any(e[0][0] == "D" and is_sensitive(e[1]) for e in unstaged)
        self.assertTrue(sensitive_deletion, "rule 3: do not read untracked files")

    def test_commit_range_rename_inside_the_fixture(self):
        self.commit_base()
        base = self.git("rev-parse", "HEAD").decode().strip()
        self.git("mv", ".env", "config.txt")
        self.git("commit", "-q", "--no-verify", "--no-gpg-sign", "-m", "fixture rename")
        merge_base = self.G("merge-base", base, "HEAD").decode().strip()
        listing = parse_name_status(self.G("diff", "--name-status", "-z", *RENAME_FLAGS, merge_base, "HEAD"))
        self.assertEqual(listing[0][1:], [".env", "config.txt"])
        naive_allowed = [p for e in listing for p in e[1:] if not is_sensitive(p)]
        self.assertIn(MARKER, self.diff_text(naive_allowed, merge_base, "HEAD"))  # reproduction
        self.assertEqual(allowed_paths(listing, excluded_set(listing)), [])  # treatment

    def test_paths_with_spaces_and_special_characters_as_separate_arguments(self):
        self.commit_base()
        weird = "dir with space/it's \"quoted\" & $HOME;x.txt"
        if os.name == "nt":
            weird = "dir with space/it's & $HOME;x.txt"  # Windows forbids double quotes in names
        self.write(weird, "content\n")
        self.git("add", "-A")
        listing = self.listing("--cached")
        self.assertEqual(listing, [["A", weird]])
        shown = self.diff_text(allowed_paths(listing, set()), "--cached")
        self.assertIn("+content", shown)
        self.assertFalse((self.repo / "HOME").exists())  # nothing was interpolated or executed

    def test_documented_commands_do_not_modify_the_fixture(self):
        self.commit_base()
        self.git("mv", ".env", "config.txt")
        before = self.git("status", "--porcelain=v1", "-z")
        index_before = (self.repo / ".git" / "index").read_bytes()
        self.listing("--cached")
        self.listing()
        self.listing("HEAD")
        self.diff_text(["src/app.py"], "--cached")
        self.assertEqual(self.git("status", "--porcelain=v1", "-z"), before)
        self.assertEqual((self.repo / ".git" / "index").read_bytes(), index_before)


# ----------------------------------------------------------------------------
# Git filters (filter.<driver>.clean / .process) and the preflight documented in section 0 of git-commands.md
# ----------------------------------------------------------------------------

# A fictitious filter. It only creates a marker file, so a test can tell whether Git ran it, and passes content through
# unchanged. It needs nothing but Python: no cat, no sed, no shell utility. "process" speaks the long-running filter protocol
# (version 2) so that Git can use it without failing.
FILTER_SCRIPT = '''import pathlib
import sys

kind, marks = sys.argv[1], pathlib.Path(sys.argv[2])
tag = sys.argv[3] if len(sys.argv) > 3 else ""
marks.mkdir(exist_ok=True)
(marks / ((tag + "-" if tag else "") + kind)).write_text("ran")

if kind == "clean":
    sys.stdout.buffer.write(sys.stdin.buffer.read())
    sys.exit(0)

inp, out = sys.stdin.buffer, sys.stdout.buffer


def read_packet():
    head = inp.read(4)
    if len(head) < 4:
        return None
    size = int(head, 16)
    return b"" if size == 0 else inp.read(size - 4)


def write_packet(data):
    out.write(b"%04x" % (len(data) + 4) + data) if data is not None else out.write(b"0000")


def read_until_flush():
    items = []
    while True:
        packet = read_packet()
        if packet is None or packet == b"":
            return items
        items.append(packet.rstrip(b"\\n"))


read_until_flush()
for line in (b"git-filter-server\\n", b"version=2\\n"):
    write_packet(line)
write_packet(None)
out.flush()
read_until_flush()
write_packet(b"capability=clean\\n")
write_packet(None)
out.flush()
while True:
    header = read_until_flush()
    if not header:
        break
    content = b""
    while True:
        packet = read_packet()
        if packet is None or packet == b"":
            break
        content += packet
    write_packet(b"status=success\\n")
    write_packet(None)
    for i in range(0, len(content), 65000):
        write_packet(content[i:i + 65000])
    write_packet(None)
    write_packet(None)
    out.flush()
'''

SAFE_DRIVER = re.compile(r"[A-Za-z0-9._+-]+")


class FilterPreflightStop(Exception):
    """The documented procedure says: do not run status or diff. The message never contains a configured value."""


def filter_neutralizers(repo, env) -> list[str]:
    """Reference implementation of section 0 of skills/review-changes/references/git-commands.md: the extra `-c` arguments
    that neutralize every configured filter driver for ONE invocation, or FilterPreflightStop."""
    done = subprocess.run(["git", "--no-pager", "config", "-z", "--name-only", "--get-regexp", "^filter[.]"],
                          cwd=repo, env=env, capture_output=True, timeout=60)
    if done.returncode == 1 and not done.stdout:
        return []                                   # nothing configured
    if done.returncode != 0:
        raise FilterPreflightStop(f"filter configuration could not be inspected (git config exited {done.returncode})")
    drivers: list[str] = []
    for key in done.stdout.decode("utf-8", errors="replace").split("\0"):
        match = re.fullmatch(r"filter\.(.*)\.(clean|smudge|process|required)", key, flags=re.S)
        if not match:
            continue
        driver = match.group(1)
        if not SAFE_DRIVER.fullmatch(driver):
            raise FilterPreflightStop("a filter driver name cannot be neutralized reliably")
        if driver not in drivers:
            drivers.append(driver)
    arguments: list[str] = []
    for driver in drivers:
        arguments += ["-c", f"filter.{driver}.clean=", "-c", f"filter.{driver}.process=", "-c", f"filter.{driver}.required=false"]
    return arguments


COMMANDS = {
    "status": ["status", "--short"],
    "names": ["diff", "--name-status", "-z", *RENAME_FLAGS],
    "content": ["diff", *SAFE_DIFF, *RENAME_FLAGS],
}


class FilterFixtureCase(GitFixtureCase):
    """Throwaway repository whose configured filters only write markers. A problem while PREPARING raises RuntimeError
    (reported as an ERROR); a wrong behavior of the documented procedure fails an assertion (reported as a FAIL)."""

    def setUp(self):
        super().setUp()
        self.area = self.repo.parent
        self.marks = self.area / "marks"
        self.script = self.area / "filter_script.py"
        self.script.write_text(FILTER_SCRIPT, encoding="utf-8", newline="\n")
        self.python = Path(sys.executable).as_posix()

    def prepare(self, *args):
        done = subprocess.run(["git", *args], cwd=self.repo, env=self.env, capture_output=True, timeout=60)
        if done.returncode != 0:
            raise RuntimeError(f"preparation failed: git {args[0]}: {done.stderr.decode(errors='replace')[:200]}")
        return done.stdout

    def filter_command(self, kind: str, tag: str = "") -> str:
        return f'"{self.python}" "{self.script.as_posix()}" {kind} "{self.marks.as_posix()}" {tag}'.rstrip()

    def build_repository(self, drivers=(("cl", "clean", ""), ("pr", "process", "")), required=()):
        """Commit BEFORE any filter is configured (so setup runs none), then configure the filters and modify the files."""
        attributes = "".join(f"*.{d} filter={d}\n" for d, _, _ in drivers)
        (self.repo / ".gitattributes").write_text(attributes, encoding="utf-8", newline="\n")
        for driver, _, _ in drivers:
            self.write(f"f.{driver}", "one\n")
        self.write("c.txt", "plain\n")
        self.prepare("add", "-A")
        self.prepare("commit", "-q", "--no-verify", "--no-gpg-sign", "-m", "fixture base")
        for driver, kind, _ in drivers:
            self.prepare("config", "--local", f"filter.{driver}.{kind}", self.filter_command(kind, driver))
            if driver in required:
                self.prepare("config", "--local", f"filter.{driver}.required", "true")
        for driver, _, _ in drivers:
            self.write(f"f.{driver}", "two\n")
        self.clear_marks()

    def clear_marks(self):
        if self.marks.exists():
            for item in self.marks.iterdir():
                item.unlink()

    def markers(self) -> list[str]:
        return sorted(item.name for item in self.marks.iterdir()) if self.marks.exists() else []

    def run_documented(self, extra, *args):
        return subprocess.run([*PREFIX, *extra, *args], cwd=self.repo, env=self.env, capture_output=True, timeout=60)

    def snapshot(self):
        tree = {str(p.relative_to(self.repo)): p.read_bytes() for p in sorted(self.repo.rglob("*"))
                if p.is_file() and ".git" not in p.relative_to(self.repo).parts}
        git_dir = self.repo / ".git"
        return tree, (git_dir / "config").read_bytes(), (git_dir / "index").read_bytes()


class FilterExecutionTest(FilterFixtureCase):
    def test_control_the_documented_prefix_alone_runs_both_filters(self):
        self.build_repository()
        for label, args in COMMANDS.items():
            with self.subTest(command=label):
                self.clear_marks()
                done = self.run_documented([], *args)
                self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
                self.assertEqual(self.markers(), ["cl-clean", "pr-process"], "the prefix alone must still run filters (control)")

    def test_the_preflight_procedure_leaves_no_mark(self):
        self.build_repository()
        neutralizers = filter_neutralizers(self.repo, self.env)
        self.assertEqual(self.markers(), [], "the preflight itself ran a filter")
        for label, args in COMMANDS.items():
            with self.subTest(command=label):
                self.clear_marks()
                done = self.run_documented(neutralizers, *args)
                self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
                self.assertEqual(self.markers(), [])

    def test_changes_are_still_detected_with_the_filters_neutralized(self):
        self.build_repository()
        neutralizers = filter_neutralizers(self.repo, self.env)
        status = self.run_documented(neutralizers, *COMMANDS["status"]).stdout.decode()
        self.assertEqual(sorted(line for line in status.splitlines()), [" M f.cl", " M f.pr"])
        names = parse_name_status(self.run_documented(neutralizers, *COMMANDS["names"]).stdout)
        self.assertEqual(names, [["M", "f.cl"], ["M", "f.pr"]])
        content = self.run_documented(neutralizers, *COMMANDS["content"]).stdout.decode()
        for name in ("f.cl", "f.pr"):
            self.assertIn(f"diff --git a/{name} b/{name}", content)
        self.assertEqual(content.count("+two"), 2)
        self.assertEqual(content.count("-one"), 2)
        self.assertNotIn("c.txt", content)

    def test_rename_detection_and_the_other_protections_still_apply(self):
        self.build_repository()
        neutralizers = filter_neutralizers(self.repo, self.env)
        self.prepare("mv", "c.txt", "d.txt")
        self.clear_marks()   # the preparation command above is not the documented one and may have run the filters
        listing = parse_name_status(self.run_documented(neutralizers, "diff", "--cached", "--name-status", "-z", *RENAME_FLAGS).stdout)
        self.assertEqual(listing, [["R100", "c.txt", "d.txt"]])
        self.assertEqual(self.markers(), [])

    def test_configuration_and_files_are_left_intact(self):
        self.build_repository()
        global_config = self.area / "global-config"
        global_config.write_text("[user]\n\tname = Global Fixture\n", encoding="utf-8")
        self.env["GIT_CONFIG_GLOBAL"] = str(global_config)
        before = self.snapshot()
        global_before = global_config.read_bytes()
        names_before = self.prepare("config", "-z", "--name-only", "--get-regexp", "^filter[.]")
        neutralizers = filter_neutralizers(self.repo, self.env)
        for args in COMMANDS.values():
            self.run_documented(neutralizers, *args)
        self.assertEqual(self.snapshot(), before)                       # working tree, .gitattributes, local config, index
        self.assertEqual(global_config.read_bytes(), global_before)
        self.assertEqual(self.prepare("config", "-z", "--name-only", "--get-regexp", "^filter[.]"), names_before)
        self.assertNotIn(b"filter.cl.clean=\n", before[1])              # nothing was written to the local configuration

    def test_without_filters_nothing_is_added_and_the_output_is_the_documented_one(self):
        self.commit_base()
        self.write("src/app.py", "print('changed')\n")
        self.assertEqual(filter_neutralizers(self.repo, self.env), [])
        for label, args in COMMANDS.items():
            with self.subTest(command=label):
                plain = self.run_documented([], *args)
                protected = self.run_documented(filter_neutralizers(self.repo, self.env), *args)
                self.assertEqual((protected.returncode, protected.stdout), (plain.returncode, plain.stdout))

    def test_several_filters_with_unusual_but_safe_names_and_required(self):
        drivers = (("cl", "clean", ""), ("pr", "process", ""), ("UP", "clean", ""), ("my.drv", "clean", ""),
                   ("p+q-1_x", "process", ""))
        self.build_repository(drivers=drivers, required={"cl", "pr", "UP"})
        for label, args in COMMANDS.items():
            self.clear_marks()
            self.run_documented([], *args)
            self.assertTrue(self.markers(), f"control: the filters must run for {label}")
        neutralizers = filter_neutralizers(self.repo, self.env)
        self.assertEqual(len(neutralizers), 2 * 3 * len(drivers))      # three -c per driver, once each
        for label, args in COMMANDS.items():
            with self.subTest(command=label):
                self.clear_marks()
                done = self.run_documented(neutralizers, *args)
                self.assertEqual((done.returncode, self.markers()), (0, []), done.stderr.decode(errors="replace"))
        status = self.run_documented(neutralizers, *COMMANDS["status"]).stdout.decode()
        self.assertEqual(len(status.splitlines()), len(drivers))

    def test_a_driver_name_that_cannot_be_neutralized_reliably_stops_the_procedure(self):
        self.build_repository()
        secret_command = self.filter_command("clean", "weird") + " --token=SENTINEL_NOT_A_REAL_SECRET"
        self.prepare("config", "--local", "filter.we ird.clean", secret_command)
        self.clear_marks()
        with self.assertRaises(FilterPreflightStop) as caught:
            filter_neutralizers(self.repo, self.env)
        self.assertIn("cannot be neutralized reliably", str(caught.exception))
        self.assertNotIn("SENTINEL_NOT_A_REAL_SECRET", str(caught.exception))
        self.assertNotIn("we ird", str(caught.exception))
        self.assertEqual(self.markers(), [])

    def test_a_configuration_that_cannot_be_read_stops_the_procedure(self):
        self.build_repository()
        broken = self.area / "broken-config"
        broken.write_text("[filter\n\tclean = SENTINEL_NOT_A_REAL_SECRET\n", encoding="utf-8")
        self.env["GIT_CONFIG_GLOBAL"] = str(broken)
        with self.assertRaises(FilterPreflightStop) as caught:
            filter_neutralizers(self.repo, self.env)
        self.assertIn("could not be inspected", str(caught.exception))
        self.assertNotIn("SENTINEL_NOT_A_REAL_SECRET", str(caught.exception))

    def test_the_preflight_prints_names_only_never_the_configured_commands(self):
        self.build_repository()
        self.prepare("config", "--local", "filter.cl.smudge", "echo SENTINEL_NOT_A_REAL_SECRET")
        done = subprocess.run(["git", "--no-pager", "config", "-z", "--name-only", "--get-regexp", "^filter[.]"],
                              cwd=self.repo, env=self.env, capture_output=True, timeout=60)
        shown = done.stdout + done.stderr
        self.assertNotIn(b"SENTINEL_NOT_A_REAL_SECRET", shown)
        self.assertNotIn(self.python.encode(), shown)
        self.assertEqual(sorted(done.stdout.split(b"\0")[:-1]), [b"filter.cl.clean", b"filter.cl.smudge", b"filter.pr.process"])
        self.assertEqual(self.markers(), [])                           # inspecting the configuration ran no filter
        self.assertNotIn("SENTINEL_NOT_A_REAL_SECRET", " ".join(filter_neutralizers(self.repo, self.env)))

    def test_the_mechanism_needs_only_git_not_cat_or_a_shell_utility(self):
        self.build_repository()
        for kind in ("clean", "process"):
            self.assertNotIn("cat", self.filter_command(kind).replace(self.python, "").replace(self.script.as_posix(), "").split())
        self.assertNotIn("cat", FILTER_SCRIPT.split("import")[0])
        # the preflight and the neutralizers are plain git arguments, none of which is a shell command
        neutralizers = filter_neutralizers(self.repo, self.env)
        self.assertTrue(all(isinstance(a, str) and "|" not in a and ";" not in a for a in neutralizers))


class FilterTextConsistencyTest(unittest.TestCase):
    """The procedure is written in several instruction files; each must carry it, and the tool that already runs Git must not
    need it because it never runs status or diff."""
    ROOT = Path(__file__).resolve().parent.parent
    FILES = (
        "skills/review-changes/references/git-commands.md",
        "skills/handoff/references/handoff-format.md",
        "skills/plan-task/SKILL.md",
        "skills/implement-task/references/execution.md",
    )
    TOKENS = ("config -z --name-only --get-regexp", "filter[.]", ".clean=", ".process=", "required=false", "names only", "not a sandbox")

    def test_every_instruction_that_runs_status_or_diff_carries_the_preflight(self):
        for rel in self.FILES:
            text = " ".join((self.ROOT / rel).read_text(encoding="utf-8").split())
            for token in self.TOKENS:
                with self.subTest(file=rel, token=token):
                    self.assertIn(token, text)

    def test_the_review_skill_points_at_the_preflight_and_the_pmc_workflow_names_it(self):
        review = (self.ROOT / "skills/review-changes/SKILL.md").read_text(encoding="utf-8")
        self.assertIn("filter", review)
        workflow = (self.ROOT / "skills/pmc/references/workflow.md").read_text(encoding="utf-8")
        self.assertIn("filter preflight", workflow)

    def test_the_evidence_tool_never_runs_status_or_diff(self):
        source = (self.ROOT / "tools/evidence.py").read_text(encoding="utf-8")
        used = set(re.findall(r'git\(root, "([^"]+)"', source))
        self.assertTrue(used, "expected to find the tool's Git calls")
        self.assertLessEqual(used, {"rev-parse", "branch", "check-ignore", "--version"})


if __name__ == "__main__":
    unittest.main()
