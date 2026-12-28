# Installation

English | [Русский](install.ru.md)

You need Python 3.10 or newer, and git to check a branch.

## From PyPI

```bash
uv tool install raccode
```

[uv](https://docs.astral.sh/uv/getting-started/installation/) keeps the package as a separate program. A new version later: `uv tool upgrade raccode`.

To give a whole team the same version, make it a development dependency of your project. The exact versions then stand in the `uv.lock` of the project:

```bash
uv add --dev raccode
uv run raccode
```

Without uv: `python -m pip install --upgrade raccode`. A Python that came with your Linux may answer `externally-managed-environment`; then use uv or pipx.

The package does not have to be in the environment of the project you check. Only [the command `tests`](tests-command.md) needs something there.

## From a clone

```bash
git clone https://github.com/di-mooon/raccode.git
cd raccode
uv tool install --force .
```

With exactly the versions the tests run with: `uv sync --locked --no-dev`, then `uv run --no-dev raccode`. Without uv: `python -m pip install --upgrade .`

## From a file or a folder

One wheel file: `uv tool install --force <file>`. The dependencies come from the usual source of packages.

You can also put the package and all its dependencies into one folder. uv has no command for this, pip has. Do it in a clone, on the same operating system and with the same version of Python as on the computers where it will be installed:

```bash
python -m pip wheel --wheel-dir <folder> .
```

Install from it:

```bash
uv tool install --force --no-index --find-links <folder> raccode
```

## Check the installation

```bash
raccode --version
```

## Dependencies

You do not install anything by hand: all of it comes with the package, about 100 MB on the disk. `pyproject.toml` names the ranges of versions that fit, in the list `dependencies`; `uv.lock` holds the exact versions the tests run with.

| Package | What it is for | Without it | Licence |
|---|---|---|---|
| `tree-sitter`, `tree-sitter-javascript`, `tree-sitter-typescript` | reads JavaScript and TypeScript | only a few simple checks of these files are left; the report says `not checked` and names the packages | MIT |
| `PyYAML` | reads CI files, compose files and other YAML | Dockerfiles, compose files, CI files, manifests and scripts are not compared with the project; the report says so | MIT |
| `pyrefly` | the graph of the project: who calls a function, who writes a field | the search goes by name and also finds other functions with the same name | MIT |
| `django-stubs`, `djangorestframework-stubs` | types of Django and Django REST Framework for the graph; the first one also installs Django | the graph knows less about projects that use them | MIT |
| `celery-types` | types of Celery for the graph | the graph knows less about projects with Celery | Apache-2.0 |

These packages bring others: Django, `asgiref` and `sqlparse` (BSD), `django-stubs-ext` and `tomli` (MIT), `types-PyYAML` and `tzdata` (Apache-2.0), `typing-extensions` (PSF-2.0). `tomli` comes only with Python 3.10, `tzdata` only on Windows.

No dependency is copied into this package. Each one is installed from its own source, under its own licence.

## Linters

The package does not install linters. It runs those your project already uses: ruff, flake8, ESLint, shellcheck, ansible-lint. When a linter is missing, the end of the report says so.

## Build the package

```bash
uv build
```

The version is `__version__` in `src/raccode/__init__.py`.
