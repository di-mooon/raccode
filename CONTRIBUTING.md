# How to contribute

English | [Русский](CONTRIBUTING.ru.md)

The most useful help is a report about a wrong finding: [open an issue](https://github.com/di-mooon/raccode/issues/new?template=false-finding.md) with the rule, the smallest code that shows it, and why the finding is wrong. You do not have to repair anything.

If you want to change the code, this page says how. For a new rule, please open an issue first: it saves you work when the rule does not fit.

## Set up

You need Python 3.10 or newer and git. In a clone of the repository:

```bash
python -m pip install -r ci/requirements-ci.txt .                 # what the package needs, and ruff
python -m venv .venv-tests                                        # a place where small test projects run
.venv-tests/bin/python -m pip install -r ci/requirements-ci.txt   # pytest, pytest-cov, pytest-django, Django
git config core.hooksPath .githooks                               # once in a clone: checks before a commit and a push
```

On Windows the third line starts with `.venv-tests\Scripts\python`.

The tests find `.venv-tests` themselves. Another Python is named by the environment variable `RACCODE_TEST_PYTHON`. Without both, the Python that runs the tests is taken; when it has no pytest and pytest-cov, the tests of the command `tests` fail and say what to install.

## Run the checks

```bash
python ci/unit_tests.py                         # all tests
python ci/unit_tests.py test_rc_files           # the tests of one module
python ci/check_package.py --base origin/main   # the catalogue, the pages in docs/, the version
```

The tests run the sources of your clone, not the installed package. The hooks run the same checks: before a commit for the changed modules, before a push also whether the version was raised. Do not go around them with `--no-verify`.

`ci/review_bank.py` and `ci/noise_bank.py` need collections of code that are not in the repository. You can ignore them.

## Where things are

In `src/raccode/`:

| Place | What is there |
|---|---|
| `rules/` | the checks, one module for each area |
| `logic/` | rules about the logic of the code; `logic/api.py` says how such a rule is written and connected |
| `files/` | Dockerfiles, compose files, CI files, manifests and scripts, compared with the whole project. Start with `files/api.py` |
| `sides/` | names that the program and its deployment files must share. Start with `sides/variables.py` |
| `standards/` | the rules for scripts |
| `clones/` | the search for copies in the whole project. It stands alone. Start with `clones/api.py` |
| `model/` | what the rules ask about the project: types, calls, Django, DRF, FastAPI. Start with `model/api.py` |
| `flow/` | where a value in a function comes from, and which conditions hold at a place. Start with `flow/api.py` |
| `graph/` | the graph of the project |
| `test_runs/` | the command `tests`, the only part that runs the tests of the checked project. `test_runs/inside.py` runs in the Python of that project: only the standard library, only syntax of Python 3.7 |
| `core.py`, `syntax.py`, `js.py`, `shapes.py`, `index.py`, `facts.py`, `endpoints.py`, `loads.py` | settings, git, syntax trees, facts about the whole project |
| `run.py` | which check runs for which file |
| `cli.py` | the command line and the report |
| `data/` | the catalogue of the rules, and tables |

In `ci/`: the tests (`unit/`), the checks of the repository (`check_package.py`), the texts of the pages about the rules (`rules_about.txt`, `docs_templates/`).

## Add or change a rule

1. **Write the check** in the module of its area. The first lines of each module say what it holds.
   - Facts about the whole project, for example who calls a function, are in `facts.py`. Helpers for one syntax tree are in `syntax.py`.
   - Import with full names: `from raccode.facts import name`. Rule modules do not import each other. When two of them need the same helper, move it to `facts.py`.
   - Use the `ast` of `raccode.syntax`, not `import ast`: it remembers walks through a tree. In `model/` and `flow/` plain `ast` is allowed.
   - Keep a module under 2500 lines. A function, class or constant has a name that no other module uses.
2. **Call the check** in `run.py` through `run_check`: in `check_python_logic` for a Python file, in `check_one_file` for other files. A rule in `files/` needs no call. It is a function that yields `Finding(CODE, "<kind>", path, line, message, fix, related)`, and it stands in `rules()` of its module; `related` names the other places it compared. Add its code to `CODES_OF_CHECK` there, so that `--only <CODE>` runs this check alone.
3. **Describe the code** in `src/raccode/data/review-rules-catalog.json`. Take the next free number: `RVC` and three digits. A number is never changed and never used again.
4. **Explain the rule** in `ci/rules_about.txt`, in English and in Russian: a title, what is wrong with the code and what it leads to, what to do. If you do not know Russian, write the English text twice and say so in the pull request: somebody will translate it.
5. **Make the pages:** `python ci/check_package.py --update-docs`. Do not edit `docs/rules*.md` by hand.
6. **Write the forms** in `ci/unit/review_forms/<code>.py`: small pieces of code that must be flagged, and similar ones that must not. The second part is the more important one. Tests of single branches go into `ci/unit/test_review_checks*.py`; there `mock.patch.object(review_checks, "name")` replaces the name in every module.
7. **Try the same mistake written differently** when the rule is about Python: `python ci/rule_forms_check.py <CODE> --show`. Add a pair in `ci/rule_forms/pairs/`:
   - the mistake, and the same mistake the way other people write it (`also`);
   - at least five right repairs (`repaired`);
   - the same construct in a place where it is no mistake (`harmless`).

   The command prints a hole when the rule answers wrongly. Repair the rule and add the form to `ci/unit/review_forms/<code>.py`. If a hole has to stay, `--update` writes it into `ci/rule_forms/known_holes.json`.
8. **Raise the version:** `__version__` in `src/raccode/__init__.py`, for each change under `src/` or in `pyproject.toml`. Without it pip does not install the change. A change that breaks [programs that start the checks](docs/settings.md#a-program-that-starts-the-checks) raises the first number. Say in [CHANGELOG.md](CHANGELOG.md) what changed for a user.

A new dependency goes into `pyproject.toml`, with a lower limit and an upper limit by the major version, and with its licence into the table of [docs/install.md](docs/install.md#dependencies).

## What a new rule needs

- **Forms** that are flagged and forms that are not.
- **A reading on projects it was not made on.** Run the rule on open projects you did not look at while you wrote it. Take findings at random and answer for each: is it true, and is it worth a change in this project? At least 20 places.
- **A result:** 80 % right to be on by default, 90 % right to have the level BLOCKING. With less, the rule can still be added, but it is off by default, and the catalogue says why.

Write in the pull request how many places you read and how many were right. A place where you are not sure is not right.

## What is not accepted

- A rule that a common linter already has. This package runs the linters of the project instead.
- A rule made for one project or one company.
- A test or a check made weaker so that it passes.

## Language and style

- Code, comments, messages of the report and the catalogue fields that end in `_en` are in English. The catalogue fields that end in `_ru` are in Russian.
- Each page of the documentation is there twice, `name.md` in English and `name.ru.md` in Russian, with the same headings, tables and examples. Change both.
- Plain words and short sentences. A comment says why, not what. No names of people, companies or private projects, no dates.

## Publish a version

This is for the owner of the repository.

1. Raise `__version__`, describe the changes in both change logs, merge it into `main`.
2. Put a tag with the same number on this commit: `git tag v1.0.1`, then `git push origin v1.0.1`.

[release.yml](.github/workflows/release.yml) does the rest: it runs all tests, builds the package, installs it with every supported Python, sends it to PyPI and makes a release on GitHub. It stops when the tag is not the version of the package. A version that is on PyPI cannot be replaced: repair the mistake and publish the next number.

## Licence

This project is under the [MIT licence](LICENSE). When you send a contribution, you agree that it is under the same licence.
