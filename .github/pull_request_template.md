**What changes, and why**

**A rule is new or changed**

- [ ] there are forms that must be flagged and forms that must not (`ci/unit/review_forms/`)
- [ ] it was read on projects it was not made on: ... of ... findings right (at least 20 places)
- [ ] no common linter finds this already
- [ ] its texts are there in English and in Russian (`ci/rules_about.txt`, the catalogue)

**Checks**

- [ ] `python ci/check_package.py --base origin/main`
- [ ] `python ci/unit_tests.py`
- [ ] `__version__` is raised, if something under `src/` or `pyproject.toml` changed

I agree that this contribution is under the MIT licence of the project.
