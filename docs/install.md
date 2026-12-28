# Installation

English | [Русский](install.ru.md)

You need Python 3.10 or newer, and git to check a branch.

## From PyPI

```bash
python -m pip install --upgrade raccode
```

A Python that came with your Linux may answer `externally-managed-environment`. Then install the package as a separate program:

```bash
pipx install raccode
```

The package does not have to be in the environment of the project you check. Only [the command `tests`](tests-command.md) needs something there.

## From a clone

```bash
git clone https://github.com/di-mooon/raccode.git
cd raccode
python -m pip install --upgrade .
```

With pipx: `pipx install --force .`

## From a file or a folder

One wheel file: `python -m pip install --upgrade <file>`. pip takes the dependencies from its usual source of packages.

You can also put the package and all its dependencies into one folder. Do it in a clone, on the same operating system and with the same version of Python as on the computers where it will be installed:

```bash
python -m pip wheel --wheel-dir <folder> .
```

Install from it:

```bash
python -m pip install --no-index --find-links <folder> --upgrade raccode
```

## Check the installation

```bash
python -m pip check
raccode --version
```

## Dependencies

You do not install anything by hand: pip brings all of it with the package, about 100 MB on the disk. The versions stand in `pyproject.toml`, in the list `dependencies`.

| Package | What it is for | Without it | Licence |
|---|---|---|---|
| `tree-sitter`, `tree-sitter-javascript`, `tree-sitter-typescript` | reads JavaScript and TypeScript | only a few simple checks of these files are left; the report says `not checked` and names the packages | MIT |
| `PyYAML` | reads CI files, compose files and other YAML | Dockerfiles, compose files, CI files, manifests and scripts are not compared with the project; the report says so | MIT |
| `pyrefly` | the graph of the project: who calls a function, who writes a field | the search goes by name and also finds other functions with the same name | MIT |
| `django-stubs`, `djangorestframework-stubs` | types of Django and Django REST Framework for the graph; the first one also installs Django | the graph knows less about projects that use them | MIT |
| `celery-types` | types of Celery for the graph | the graph knows less about projects with Celery | Apache-2.0 |

These packages bring others: Django, `asgiref` and `sqlparse` (BSD), `django-stubs-ext` and `tomli` (MIT), `types-PyYAML` and `tzdata` (Apache-2.0), `typing-extensions` (PSF-2.0). `tomli` comes only with Python 3.10, `tzdata` only on Windows.

No dependency is copied into this package. pip installs each one from its own source, under its own licence.

## Linters

The package does not install linters. It runs those your project already uses: ruff, flake8, ESLint, shellcheck, ansible-lint. When a linter is missing, the end of the report says so.

## Build the package

```bash
python -m pip wheel --no-deps --wheel-dir dist .
```

The version is `__version__` in `src/raccode/__init__.py`.
