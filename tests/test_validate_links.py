"""Link policy tests for tools/validate_skills.py.

Two groups:
  * Mock-based tests simulate links by patching ``is_link``. They run everywhere.
  * Real tests create actual junctions (Windows, no privileges needed) or
    symbolic links. Symbolic links need privileges on Windows; when they cannot
    be created the tests are SKIPPED with the reason, never silently passed.

The key assertion is that nothing is opened or listed through a link or inside
its target: a recorder wraps the read and listing functions, so it is not
enough that the final result contains an error.
"""
import builtins
import io
import os
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import validate_skills as vs  # noqa: E402


def norm(path) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(path)))


def make_skill(root: Path, name: str = "my-skill", body: str = "See [ref](references/a.md).\n") -> Path:
    skill = root / name
    (skill / "references").mkdir(parents=True)
    (skill / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Does X.\n---\n{body}", encoding="utf-8")
    (skill / "references" / "a.md").write_text("# A\n", encoding="utf-8")
    return skill


class Recorder:
    """Records every path passed to the read/list functions the validator can use."""

    def __init__(self):
        self.paths: list[str] = []
        self._stack = ExitStack()

    def _wrap(self, original, position=0, method=False):
        def wrapper(*args, **kwargs):
            target = args[position] if len(args) > position else kwargs.get("file", kwargs.get("path"))
            if target is not None and not isinstance(target, int):
                self.paths.append(norm(target))
            return original(*args, **kwargs)

        return wrapper

    def __enter__(self):
        for owner, name in ((builtins, "open"), (io, "open"), (os, "scandir"), (os, "listdir")):
            self._stack.enter_context(mock.patch.object(owner, name, self._wrap(getattr(owner, name))))
        for name in ("read_text", "read_bytes"):
            original = getattr(Path, name)
            self._stack.enter_context(mock.patch.object(Path, name, self._wrap(original, 0)))
        return self

    def __exit__(self, *exc):
        self._stack.close()

    def touched(self, forbidden) -> list[str]:
        """Recorded paths equal to, or inside, any forbidden path."""
        bad = []
        for seen in self.paths:
            for item in forbidden:
                item = norm(item)
                if seen == item or seen.startswith(item + os.sep):
                    bad.append(seen)
        return bad


def make_junction(link: Path, target: Path) -> bool:
    if os.name != "nt":
        return False
    done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True)
    return done.returncode == 0 and link.exists()


def make_symlink(link: Path, target: Path):
    """Return None on success or the reason it could not be created."""
    try:
        os.symlink(target, link, target_is_directory=target.is_dir())
    except (OSError, NotImplementedError) as exc:
        return f"{exc.__class__.__name__}: {exc}"
    return None


# Literal Windows reparse tag values, so the tests do not depend on the ``stat``
# module defining them (it does not on Linux/macOS).
TAG_SYMLINK = 0xA000000C
TAG_MOUNT_POINT = 0xA0000003
TAG_CLOUD = 0x9000001A  # an unrelated tag, such as a cloud placeholder


class IsLinkTest(unittest.TestCase):
    def fake_lstat(self, mode=stat.S_IFREG, **extra):
        return types.SimpleNamespace(st_mode=mode, **extra)

    def check(self, info, expected, tags):
        with mock.patch.object(vs, "_LINK_REPARSE_TAGS", tags), mock.patch.object(os, "lstat", return_value=info):
            self.assertEqual(vs.is_link("anything"), expected)

    def test_symlink_junction_and_ordinary_with_windows_tags(self):
        tags = (TAG_SYMLINK, TAG_MOUNT_POINT)
        cases = [
            (self.fake_lstat(stat.S_IFLNK), True),
            (self.fake_lstat(stat.S_IFDIR, st_reparse_tag=TAG_MOUNT_POINT), True),
            (self.fake_lstat(stat.S_IFREG, st_reparse_tag=TAG_SYMLINK), True),
            (self.fake_lstat(stat.S_IFREG, st_reparse_tag=0), False),
            (self.fake_lstat(stat.S_IFREG, st_reparse_tag=TAG_CLOUD), False),
            (self.fake_lstat(stat.S_IFREG), False),
        ]
        for info, expected in cases:
            with self.subTest(mode=info.st_mode, tag=getattr(info, "st_reparse_tag", None)):
                self.check(info, expected, tags)

    def test_without_windows_constants_symlink_is_still_detected(self):
        # Regression: on Linux/macOS the stat module has no IO_REPARSE_TAG_* constants.
        absent = types.SimpleNamespace()
        self.assertEqual(vs._link_reparse_tags(absent), ())
        cases = [
            ("regular file", self.fake_lstat(stat.S_IFREG), False),
            ("regular directory", self.fake_lstat(stat.S_IFDIR), False),
            ("symlink", self.fake_lstat(stat.S_IFLNK), True),
            ("tag 0 is not a link", self.fake_lstat(stat.S_IFREG, st_reparse_tag=0), False),
        ]
        for label, info, expected in cases:
            with self.subTest(case=label):
                self.check(info, expected, vs._link_reparse_tags(absent))

    def test_tag_lookup_uses_only_constants_that_exist(self):
        only_symlink = types.SimpleNamespace(IO_REPARSE_TAG_SYMLINK=TAG_SYMLINK)
        self.assertEqual(vs._link_reparse_tags(only_symlink), (TAG_SYMLINK,))
        self.assertEqual(vs._link_reparse_tags(stat), vs._LINK_REPARSE_TAGS)

    def test_real_ordinary_file_and_directory_are_not_links_even_without_tags(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(vs, "_LINK_REPARSE_TAGS", ()):
            (Path(tmp) / "f.txt").write_text("x", encoding="utf-8")
            self.assertFalse(vs.is_link(Path(tmp) / "f.txt"))
            self.assertFalse(vs.is_link(tmp))

    def test_missing_path_is_not_a_link(self):
        self.assertFalse(vs.is_link(Path(tempfile.gettempdir()) / "definitely-missing-xyz"))


class MockedLinkTest(unittest.TestCase):
    """Links simulated by patching is_link; the files are ordinary files."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.skill = make_skill(self.root)

    def validate(self, linked_paths):
        linked = {norm(p) for p in linked_paths}
        with mock.patch.object(vs, "is_link", side_effect=lambda p: norm(p) in linked):
            with Recorder() as rec:
                result = vs.validate_skill(self.skill)
        return result, rec

    def test_baseline_without_links_reads_everything(self):
        result, rec = self.validate([])
        self.assertEqual(result.errors, [])
        self.assertIn(norm(self.skill / "references" / "a.md"), rec.paths)

    def test_linked_markdown_file_is_not_read(self):
        target = self.skill / "references" / "a.md"
        result, rec = self.validate([target])
        self.assertEqual(rec.touched([target]), [])
        self.assertTrue(any("symbolic link or junction" in e and "a.md" in e for e in result.errors), result.errors)

    def test_linked_skill_md_is_not_read(self):
        target = self.skill / "SKILL.md"
        result, rec = self.validate([target])
        self.assertEqual(rec.touched([target]), [])
        self.assertTrue(any("SKILL.md is a symbolic link" in e for e in result.errors), result.errors)

    def test_linked_references_directory_is_not_listed_or_read(self):
        target = self.skill / "references"
        result, rec = self.validate([target])
        self.assertEqual(rec.touched([target]), [])
        self.assertTrue(any("references" in e and "symbolic link or junction" in e for e in result.errors))
        # the Markdown link into the linked directory is reported, not followed
        self.assertTrue(any("passes through a symbolic link" in e for e in result.errors), result.errors)

    def test_linked_skill_directory_is_not_listed_or_read(self):
        result, rec = self.validate([self.skill])
        self.assertEqual(rec.touched([self.skill]), [])
        self.assertTrue(any("the skill directory" in e for e in result.errors), result.errors)

    def test_linked_non_markdown_file_is_rejected_too(self):
        (self.skill / "assets").mkdir()
        asset = self.skill / "assets" / "logo.png"
        asset.write_bytes(b"png")
        result, rec = self.validate([asset])
        self.assertEqual(rec.touched([asset]), [])
        self.assertTrue(any("logo.png" in e for e in result.errors), result.errors)

    def test_link_argument_to_discover_is_refused(self):
        with mock.patch.object(vs, "is_link", side_effect=lambda p: norm(p) == norm(self.root)):
            with Recorder() as rec:
                with self.assertRaises(OSError):
                    vs.discover([self.root])
        self.assertEqual(rec.touched([self.root]), [])


class RealJunctionTest(unittest.TestCase):
    """Real directory junctions (Windows). Skipped elsewhere."""

    def setUp(self):
        if os.name != "nt":
            self.skipTest("junctions exist only on Windows")
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.outside = self.root / "outside"
        self.outside.mkdir()
        (self.outside / "ext.md").write_text("[broken](nope-does-not-exist.md)\n", encoding="utf-8")
        self.skill = make_skill(self.root / "skills")

    def _junction_or_skip(self, link, target):
        if not make_junction(link, target):
            self.skipTest("could not create a junction in this environment")
        # remove the junction (not its target) before the temp directory is cleaned
        self.addCleanup(lambda: os.path.lexists(link) and os.rmdir(link))

    def test_junction_to_external_directory_is_not_followed(self):
        link = self.skill / "linked"
        self._junction_or_skip(link, self.outside)
        self.assertTrue(vs.is_link(link))
        with Recorder() as rec:
            result = vs.validate_skill(self.skill)
        self.assertEqual(rec.touched([link, self.outside]), [])
        self.assertTrue(any("linked" in e and "symbolic link or junction" in e for e in result.errors), result.errors)
        self.assertFalse(any("nope-does-not-exist" in e for e in result.errors), "external file was read")

    def test_references_directory_replaced_by_junction(self):
        refs = self.skill / "references"
        (refs / "a.md").unlink()
        refs.rmdir()
        self._junction_or_skip(refs, self.outside)
        with Recorder() as rec:
            result = vs.validate_skill(self.skill)
        self.assertEqual(rec.touched([refs, self.outside]), [])
        self.assertTrue(result.errors)
        self.assertFalse(any("nope-does-not-exist" in e for e in result.errors))

    def test_skill_directory_itself_a_junction(self):
        real = self.root / "real-skill"
        make_skill(self.root / "tmp-src", "real-skill")
        os.replace(self.root / "tmp-src" / "real-skill", real)
        link = self.root / "skills" / "linked-skill"
        self._junction_or_skip(link, real)
        with Recorder() as rec:
            result = vs.validate_skill(link)
        self.assertEqual(rec.touched([link, real]), [])
        self.assertTrue(any("the skill directory" in e for e in result.errors), result.errors)

    def test_normal_references_still_work_with_nested_directories(self):
        nested = self.skill / "references" / "deeper"
        nested.mkdir()
        (nested / "b.md").write_text("# B\n", encoding="utf-8")
        (self.skill / "references" / "a.md").write_text("[b](deeper/b.md) [up](../SKILL.md)\n", encoding="utf-8")
        self.assertEqual(vs.validate_skill(self.skill).errors, [])


class RealSymlinkTest(unittest.TestCase):
    """Real symbolic links. Skipped, with the reason, when they cannot be created."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.outside = self.root / "outside"
        self.outside.mkdir()
        (self.outside / "ext.md").write_text("[broken](nope-does-not-exist.md)\n", encoding="utf-8")
        self.skill = make_skill(self.root / "skills")

    def _symlink_or_skip(self, link, target):
        reason = make_symlink(link, target)
        if reason:
            self.skipTest(f"cannot create a symbolic link ({reason})")

    def test_symlinked_markdown_file_outside_the_skill(self):
        link = self.skill / "references" / "ext.md"
        self._symlink_or_skip(link, self.outside / "ext.md")
        with Recorder() as rec:
            result = vs.validate_skill(self.skill)
        self.assertEqual(rec.touched([link, self.outside / "ext.md"]), [])
        self.assertTrue(any("ext.md" in e and "symbolic link" in e for e in result.errors), result.errors)
        self.assertFalse(any("nope-does-not-exist" in e for e in result.errors))

    def test_symlinked_skill_md(self):
        real = self.outside / "SKILL.md"
        real.write_text("---\nname: my-skill\ndescription: d\n---\nbody\n", encoding="utf-8")
        (self.skill / "SKILL.md").unlink()
        link = self.skill / "SKILL.md"
        self._symlink_or_skip(link, real)
        with Recorder() as rec:
            result = vs.validate_skill(self.skill)
        self.assertEqual(rec.touched([link, real]), [])
        self.assertTrue(any("SKILL.md is a symbolic link" in e for e in result.errors), result.errors)

    def test_symlinked_references_directory(self):
        refs = self.skill / "references"
        (refs / "a.md").unlink()
        refs.rmdir()
        self._symlink_or_skip(refs, self.outside)
        with Recorder() as rec:
            result = vs.validate_skill(self.skill)
        self.assertEqual(rec.touched([refs, self.outside]), [])
        self.assertTrue(result.errors)


if __name__ == "__main__":
    unittest.main()
