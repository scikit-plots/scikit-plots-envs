# scikit-plots-envs

Pre-pinned Python environments for [scikit-plots](https://github.com/scikit-plots/scikit-plots),
for **every Python version from 3.8 to 3.15**, with uv and Pipenv.

The scikit-plots repository keeps only the versions it currently maintains
(`docker/environments.json`, `main`). This repository keeps all of them
(`all`), including end-of-life interpreters, so a project pinned to Python
3.8 or 3.9 still gets a lock that resolves, installs and imports.

## Layout

| Folder | Files | Use |
|---|---|---|
| `uv/py38/` ... `uv/py315/` | `pyproject.toml`, `uv.lock` | `uv sync --frozen --project uv/py311` |
| `pipenv/py38/` ... `pipenv/py315/` | `Pipfile`, `Pipfile.lock` | `PIPENV_PIPFILE=pipenv/py311/Pipfile pipenv sync --dev` |
| `MANIFEST.json` | | where each lock came from (below) |

Each environment holds scikit-plots' runtime requirements (`requirements/default.txt`)
and its development set (`requirements/all.txt`, as the `dev` group or
`[dev-packages]`). With uv, `--no-dev` installs the runtime set only.

## Where each lock came from

`MANIFEST.json` records, for every tool and version (a "cell"): the
scikit-plots `source_commit` its requirements were resolved from, the Python
version, the tool version, the date, the number of locked packages and the
SHA-256 of each file. Cells are regenerated independently, so they can come
from different commits; open the commit to see the exact requirements.

## How it is updated

`.github/workflows/regenerate.yml` (monthly, or by hand) checks out
scikit-plots at a ref, reads the versions from its
`docker/environments.json`, and runs scikit-plots' own generator
(`.github/scripts/flatten_reqs.py`, `uv_project_from_reqs.py`,
`floors_from_uv_lock.py`). Every cell installs its lock and imports numpy,
scipy, pandas, matplotlib and scikit-learn before it is published. The
results arrive as one pull request here; a cell that fails keeps its previous
lock.

Pipenv cells are locked without installing the development set: the
Pipfile is written from the requirements (scikit-plots'
`.github/scripts/pipfile_from_reqs.py`), locked, and only the runtime set
is installed as a check, the way `uv sync --no-dev` checks a uv cell.

Two rules of the policy apply to old interpreters:

- `env_markers`: the MCP SDK needs Python 3.10, so the 3.8 and 3.9
  environments are resolved without it.
- `pipenv_uv_floors`: on 3.8 and 3.9, pip's resolver (used by Pipenv)
  backtracks into releases that no longer build, so each requirement gets a
  lower bound (`>=`) from uv's lock of the same requirements. Never an exact
  pin.

A dry run (`publish: false`) locks and verifies the requested cells without
opening a pull request.

`.github/workflows/check.yml` fails a pull request whose files differ from
`MANIFEST.json` (`python scripts/manifest.py check`).

## Seed

The first locks (uv for 3.8 to 3.15, Pipenv for 3.8 and 3.9) were generated
on 2026-12-06 from scikit-plots pull request 1133 and verified there; Pipenv
for 3.10 to 3.15 is added by the first workflow run. The workflow reads
`docker/environments.json`, which reaches scikit-plots `main` with that pull
request; until then run it with `source_ref` set to its branch.
