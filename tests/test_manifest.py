"""Tests for scripts/manifest.py (standard library only, Python 3.8+)."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "manifest.py"
SPEC = importlib.util.spec_from_file_location("manifest", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
M = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = M
SPEC.loader.exec_module(M)

REPO = Path(__file__).resolve().parents[1]
COMMIT = "a" * 40


def artifact(base: Path, tool: str, version: str, **meta) -> Path:
    d = base / f"{tool}-py{version}"
    d.mkdir(parents=True)
    if tool == "uv":
        (d / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
        (d / "uv.lock").write_text("version = 1\n\n[[package]]\nname = \"a\"\n", encoding="utf-8")
    else:
        (d / "Pipfile").write_text("[packages]\n", encoding="utf-8")
        (d / "Pipfile.lock").write_text(json.dumps({"default": {"a": {}}, "develop": {"b": {}}}), encoding="utf-8")
    values = {"source_commit": COMMIT, "python": version, "tool_version": "1.0", "generated": "2026-12-11"}
    values.update(meta)
    (d / "meta.json").write_text(json.dumps(values), encoding="utf-8")
    return d


class TestCollectAndCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.art = self.tmp / "art"
        self.art.mkdir()

    def test_collect_then_check(self):
        artifact(self.art, "uv", "3.8")
        artifact(self.art, "pipenv", "3.10")
        self.assertEqual(M.collect(self.art, self.repo), ["pipenv 3.10", "uv 3.8"])
        data = json.loads((self.repo / "MANIFEST.json").read_text(encoding="utf-8"))
        self.assertEqual(data["environments"]["uv"]["3.8"]["packages"], 1)
        self.assertEqual(data["environments"]["pipenv"]["3.10"]["packages"], 2)
        self.assertEqual(data["environments"]["pipenv"]["3.10"]["path"], "pipenv/py310")
        self.assertEqual(M.check(self.repo), [])

    def test_partial_run_keeps_other_cells_and_sorts_numerically(self):
        artifact(self.art, "uv", "3.10")
        M.collect(self.art, self.repo)
        second = self.tmp / "art2"
        artifact(second, "uv", "3.9", source_commit="b" * 40)
        M.collect(second, self.repo)
        cells = json.loads((self.repo / "MANIFEST.json").read_text(encoding="utf-8"))["environments"]["uv"]
        self.assertEqual(list(cells), ["3.9", "3.10"])
        self.assertEqual(cells["3.10"]["source_commit"], COMMIT)
        self.assertEqual(cells["3.9"]["source_commit"], "b" * 40)

    def test_collect_is_idempotent(self):
        artifact(self.art, "uv", "3.8")
        M.collect(self.art, self.repo)
        first = (self.repo / "MANIFEST.json").read_bytes()
        M.collect(self.art, self.repo)
        self.assertEqual((self.repo / "MANIFEST.json").read_bytes(), first)

    def test_bad_artifact_writes_nothing(self):
        artifact(self.art, "uv", "3.8")
        artifact(self.art, "uv", "3.9", python="3.10")
        with self.assertRaises(M.ManifestError):
            M.collect(self.art, self.repo)
        self.assertFalse((self.repo / "MANIFEST.json").exists())
        self.assertFalse((self.repo / "uv").exists())

    def test_artifact_refusals(self):
        cases = {
            "name": lambda: (self.art / "conda-py3.8").mkdir(),
            "short sha": lambda: artifact(self.art, "uv", "3.8", source_commit="abc"),
            "empty meta": lambda: artifact(self.art, "uv", "3.8", tool_version=""),
        }
        for label, make in cases.items():
            with self.subTest(label):
                shutil.rmtree(self.art)
                self.art.mkdir()
                make()
                with self.assertRaises(M.ManifestError):
                    M.collect(self.art, self.repo)
        shutil.rmtree(self.art)
        self.art.mkdir()
        (artifact(self.art, "pipenv", "3.8") / "Pipfile.lock").unlink()
        with self.assertRaises(M.ManifestError):
            M.collect(self.art, self.repo)

    def test_check_finds_drift(self):
        artifact(self.art, "uv", "3.8")
        M.collect(self.art, self.repo)
        (self.repo / "uv" / "py38" / "uv.lock").write_text("changed\n", encoding="utf-8")
        (self.repo / "uv" / "py311").mkdir()
        errors = M.check(self.repo)
        self.assertTrue(any("differs" in e for e in errors), errors)
        self.assertTrue(any("py311: not in" in e for e in errors), errors)

    def test_cli(self):
        artifact(self.art, "uv", "3.8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(M.main(["--repo", str(self.repo), "collect", str(self.art), "--json"]), 0)
            self.assertEqual(M.main(["--repo", str(self.repo), "check"]), 0)
        self.assertIn('"uv 3.8"', out.getvalue())
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(M.main(["--repo", str(self.repo), "collect", str(self.tmp / "none")]), 2)


class TestRepository(unittest.TestCase):
    def test_committed_tree_matches_manifest(self):
        self.assertEqual(M.check(REPO), [])


if __name__ == "__main__":
    unittest.main()
