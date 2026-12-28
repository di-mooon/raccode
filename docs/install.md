# Installation

English | [Русский](install.ru.md)

You need Python 3.10 or newer, and git to check a branch.

## From PyPI

```bash
uv tool install raccode
```

[uv](https://docs.astral.sh/uv/getting-started/installation/) keeps the package as a separate program. A new version later: `uv tool upgrade raccode`.

To give a whole team the same version, name it in the command, or make it a development dependency of your project:

```bash
uvx raccode@<version>
uv add --dev raccode
```

The first command never meets the packages of the project. The second one puts raccode among them, see [what it fits next to](#dependencies).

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

You do not install anything by hand: all of it comes with the package, about 65 MB on the disk. What a finding depends on has an exact version, the same on every system and for Python 3.10, 3.11, 3.12, 3.13 and 3.14. Only `tree-sitter` is older with Python 3.10: the newer one does not support it.

| Package | Version | What it is for | Without it | Licence |
|---|---|---|---|---|
| `tree-sitter`, `tree-sitter-javascript`, `tree-sitter-typescript` | 0.27.0 (0.26.1 with Python 3.10), 0.25.0, 0.23.2 | reads JavaScript and TypeScript | only a few simple checks of these files are left; the report says `not checked` and names the packages | MIT |
| `PyYAML` | 6.0.1 or newer, below 7 | reads CI files, compose files and other YAML | Dockerfiles, compose files, CI files, manifests and scripts are not compared with the project; the report says so | MIT |
| `pyrefly` | 1.5.3 | the graph of the project: who calls a function, who writes a field | the search goes by name and also finds other functions with the same name | MIT |

**Next to your project.** Neither Django nor Celery is among them, so raccode fits next to any version of both, also next to `django-stubs`, `djangorestframework-stubs` and `celery-types` of your own. Two cases do not fit into one environment: a project with another version of `pyrefly` or `tree-sitter`, and one with PyYAML 5. There `uv tool install raccode` or `uvx` is the way: the program gets an environment of its own and still sees the packages of your project.

The types of Django, Django REST Framework, Celery, PyYAML and `asgiref` lie in the package itself, in `raccode/stubs`: copies of `django-stubs` and `djangorestframework-stubs` (MIT), `celery-types` and `types-PyYAML` (Apache-2.0), `asgiref` (BSD-3-Clause). `stubs/versions.txt` names the versions, `stubs/licenses` holds the licences. All other packages are installed from their own source, under their own licence.

## Linters

The package does not install linters. It runs those your project already uses: ruff, flake8, ESLint, shellcheck. When a linter is missing, the end of the report says so.

## Build the package

```bash
uv build
```

The version is `__version__` in `src/raccode/__init__.py`.
