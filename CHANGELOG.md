# Changes

English | [Русский](CHANGELOG.ru.md)

## 1.0.1

- The report has fewer rules, [the list](docs/rules.md) shows all of them. A setting that names another one is not applied, and the report says so.
- A partial clone (`git clone --filter=blob:none`) is checked with an older git too. With git 2.43, the one of Ubuntu 24.04, the report said "NOT CHECKED".
- Files that a sparse checkout left out of the folder are named as not checked in every clone. In an ordinary clone they were passed over without a word.
- `raccode clones` says why it could not search when git fails, and ends with the exit code 4. It ended with a traceback.
- The hint for a missing engine names `uv tool` or `uv pip` where the environment has no pip.
- Exact versions of the dependencies for Python 3.10 to 3.14; only PyYAML stays a range, and tree-sitter is older with Python 3.10. `raccode` installs neither Django nor Celery any more and fits next to any version of them and of their type stubs.
- `raccode graph` goes by the Python version of the project. It went by the one that `raccode` itself runs with.

## 1.0.0

The first public version.

- The report on a branch, on a whole project (`--all`), on one folder (`--path`) and on one file (`--file`), with [every rule in plain words](docs/rules.md).
- The commands [`tests`](docs/tests-command.md) and [`graph`](docs/graph.md), and `clones`, `script-standard` and `project-rules`.
- [Settings of a project](docs/settings.md), and a page for [programs that start the checks](docs/for-programs.md).
- [How often the report is right](docs/accuracy.md), and what was not measured.
