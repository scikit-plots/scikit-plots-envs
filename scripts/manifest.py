#!/usr/bin/env python3
"""
Collect generated lock files into this repository and keep ``MANIFEST.json``.

Why this exists
---------------
Every lock in this repository is produced by the generator in
``scikit-plots/scikit-plots`` (``docker/environments.json``,
``.github/scripts/``), one cell per tool and Python version. Cells are
regenerated independently (a single version, or a run in which one cell
failed), so provenance is recorded per cell, not per repository: which
source commit, which Python, which tool version, when, and the SHA-256 of
every file.

Usage
-----
::

    python scripts/manifest.py collect ARTIFACTS_DIR [--repo .] [--json]
    python scripts/manifest.py check [--repo .] [--json]

``collect`` reads every ``<tool>-py<X.Y>/`` folder under ``ARTIFACTS_DIR``
(one workflow artifact each, holding the lock files and ``meta.json``),
copies the lock files to ``<tool>/py<XY>/`` and updates that cell in
``MANIFEST.json``; cells it does not see are kept as they were. ``check``
fails when a listed file is missing or its hash differs, or when a lock
folder is not listed. Exit status: 0 success, 1 check failed, 2 bad input.

Notes
-----
User note
    ``MANIFEST.json`` answers "where did this lock come from": open the
    ``source_commit`` in scikit-plots to see the exact requirements it was
    resolved from.

Developer note
    Standard library only, Python 3.8+. ``collect`` validates every artifact
    before it writes anything, and writes ``MANIFEST.json`` atomically, so a
    bad artifact leaves the repository unchanged. File names are fixed per
    tool (``TOOLS``); nothing else is copied.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Sequence

SCHEMA = 1
MANIFEST = "MANIFEST.json"
SOURCE_REPOSITORY = "scikit-plots/scikit-plots"
#: Tool -> files that make one environment.
TOOLS: Dict[str, tuple] = {
    "uv": ("pyproject.toml", "uv.lock"),
    "pipenv": ("Pipfile", "Pipfile.lock"),
}
META_KEYS = ("source_commit", "python", "tool_version", "generated")
_ARTIFACT = re.compile(r"^(uv|pipenv)-py(3\.\d+)$")
_FOLDER = re.compile(r"^py3(\d+)$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")


class ManifestError(ValueError):
    """An artifact or the manifest is malformed."""


def sha256(path: Path) -> str:
    """Return the hex SHA-256 of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def folder(version: str) -> str:
    """``"3.10"`` -> ``"py310"``."""
    return "py" + version.replace(".", "")


def packages(tool: str, directory: Path) -> int:
    """Return the number of locked packages of one environment."""
    if tool == "uv":
        text = (directory / "uv.lock").read_text(encoding="utf-8")
        return sum(1 for line in text.splitlines() if line == "[[package]]")
    lock = json.loads((directory / "Pipfile.lock").read_text(encoding="utf-8"))
    return len(lock.get("default", {})) + len(lock.get("develop", {}))


def load(repo: Path) -> dict:
    """Return the manifest, or an empty one when the file does not exist yet."""
    path = repo / MANIFEST
    if not path.exists():
        return {"schema": SCHEMA, "source_repository": SOURCE_REPOSITORY, "environments": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != SCHEMA or not isinstance(data.get("environments"), dict):
        raise ManifestError(f"{MANIFEST}: expected schema {SCHEMA} with an 'environments' object")
    return data


def read_artifact(directory: Path) -> dict:
    """
    Validate one artifact folder and return its cell.

    Raises
    ------
    ManifestError
        On an unexpected folder name, a missing lock file, an incomplete or
        mismatching ``meta.json``, or a lock that lists no packages.
    """
    match = _ARTIFACT.match(directory.name)
    if not match:
        raise ManifestError(f"{directory.name}: expected <uv|pipenv>-py<3.X>")
    tool, version = match.groups()
    missing = [n for n in TOOLS[tool] if not (directory / n).is_file()]
    if missing:
        raise ManifestError(f"{directory.name}: missing {', '.join(missing)}")
    try:
        meta = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ManifestError(f"{directory.name}: meta.json: {exc}") from exc
    absent = [k for k in META_KEYS if not isinstance(meta.get(k), str) or not meta[k]]
    if absent:
        raise ManifestError(f"{directory.name}: meta.json lacks {', '.join(absent)}")
    if not _COMMIT.match(meta["source_commit"]):
        raise ManifestError(f"{directory.name}: source_commit must be a full commit SHA")
    if meta["python"] != version:
        raise ManifestError(f"{directory.name}: meta.json python {meta['python']!r} != {version!r}")
    count = packages(tool, directory)
    if count < 1:
        raise ManifestError(f"{directory.name}: the lock lists no packages")
    return {
        "tool": tool,
        "version": version,
        "cell": {
            "path": f"{tool}/{folder(version)}",
            **{k: meta[k] for k in META_KEYS},
            "packages": count,
            "files": {n: sha256(directory / n) for n in TOOLS[tool]},
        },
        "source": directory,
    }


def _write_json(path: Path, data: dict) -> None:
    text = json.dumps(data, indent=2) + "\n"  # key order set by collect()
    handle, temp = tempfile.mkstemp(dir=str(path.parent), prefix=".manifest-")
    with os.fdopen(handle, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(temp, path)


def collect(artifacts: Path, repo: Path) -> List[str]:
    """
    Copy every artifact into place and update its manifest cell.

    Returns
    -------
    list of str
        The cells updated, as ``"<tool> <version>"``.
    """
    data = load(repo)
    cells = [read_artifact(d) for d in sorted(artifacts.iterdir()) if d.is_dir()]
    if not cells:
        raise ManifestError(f"{artifacts}: no artifact folders")
    for item in cells:  # every artifact is valid: now write
        target = repo / item["cell"]["path"]
        target.mkdir(parents=True, exist_ok=True)
        for name in TOOLS[item["tool"]]:
            shutil.copyfile(item["source"] / name, target / name)
        data["environments"].setdefault(item["tool"], {})[item["version"]] = item["cell"]
    data["environments"] = {
        tool: dict(sorted(cells_.items(), key=lambda kv: tuple(map(int, kv[0].split(".")))))
        for tool, cells_ in sorted(data["environments"].items())
    }
    _write_json(repo / MANIFEST, data)
    return [f"{c['tool']} {c['version']}" for c in cells]


def check(repo: Path) -> List[str]:
    """Return every problem found; an empty list means the tree matches the manifest."""
    try:
        data = load(repo)
    except (ManifestError, ValueError) as exc:
        return [str(exc)]
    errors: List[str] = []
    listed = set()
    for tool, cells in data["environments"].items():
        if tool not in TOOLS:
            errors.append(f"unknown tool {tool!r}")
            continue
        for version, cell in cells.items():
            listed.add(f"{tool}/{folder(version)}")
            if cell.get("path") != f"{tool}/{folder(version)}":
                errors.append(f"{tool} {version}: path {cell.get('path')!r}")
            for name, digest in cell.get("files", {}).items():
                path = repo / cell.get("path", "") / name
                if not path.is_file():
                    errors.append(f"{tool} {version}: {name} missing")
                elif sha256(path) != digest:
                    errors.append(f"{tool} {version}: {name} differs from the manifest")
            if set(cell.get("files", {})) != set(TOOLS[tool]):
                errors.append(f"{tool} {version}: files {sorted(cell.get('files', {}))}")
    for tool in TOOLS:
        base = repo / tool
        if base.is_dir():
            for child in sorted(base.iterdir()):
                if child.is_dir() and _FOLDER.match(child.name) and f"{tool}/{child.name}" not in listed:
                    errors.append(f"{tool}/{child.name}: not in {MANIFEST}")
    return errors


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the command line; return the exit status."""
    parser = argparse.ArgumentParser(prog="manifest.py", description=__doc__.split("\n\n")[0].strip())
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    sub = parser.add_subparsers(dest="command", required=True)
    col = sub.add_parser("collect", help="copy artifacts into place and update the manifest")
    col.add_argument("artifacts", type=Path)
    col.add_argument("--json", action="store_true")
    chk = sub.add_parser("check", help="verify the tree against the manifest")
    chk.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    repo = args.repo.resolve()
    if args.command == "collect":
        try:
            updated = collect(args.artifacts, repo)
        except (ManifestError, OSError) as exc:
            print(f"manifest.py: error: {exc}", file=sys.stderr)
            return 2
        print(json.dumps({"updated": updated}) if args.json else "\n".join(f"updated {u}" for u in updated))
        return 0
    errors = check(repo)
    if args.json:
        print(json.dumps({"ok": not errors, "errors": errors}, indent=2))
    else:
        for line in errors:
            print(f"ERROR {line}")
        print("manifest=" + ("PASS" if not errors else "FAIL"))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
