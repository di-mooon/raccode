# Settings

English | [Русский](settings.ru.md)

## Turn off one line

```python
for order in orders:
    print(order.customer.name)  # noqa: RVC061 never more than three orders
```

- After `noqa:` comes the number of the rule. The report prints the numbers below the findings, and they stand in the [list of rules](rules-reference.md). Several numbers are separated by commas, also together with the codes of ruff: `# noqa: E501, RVC061`.
- One kind of a rule only: `# noqa: RVC061/admin-list`. The finding names the kind after the word `Rule:`.
- JavaScript and TypeScript: `// noqa: RVC061`. HTML: `<!-- noqa: RVC061 -->`.
- The comment stands in the line of the finding, or alone in the line above it.
- A `# noqa` without a number does not turn off the findings of this package.
- The name of a rule works too (`# noqa: N_PLUS_ONE`), but flake8 and wemake do not know such names and then switch off all their own rules in this line. So write the number.
- Ruff with the rules RUF100 or RUF102 calls these numbers unnecessary. Tell ruff about them: `external = ["RVC"]` in `[tool.ruff.lint]`.
- The report lists the new `noqa` comments of the branch, so that the reviewer sees them.

## Settings of the project

1. Open `pyproject.toml` of your project and add a table. The file may stand in the root of the repository or in a folder, for example `backend/pyproject.toml`:

   ```toml
   [tool.raccode]
   exclude = ["legacy/", "*/generated/*"]    # do not check these folders
   ignore = ["RVC035"]                       # never show this rule
   base-branch = "origin/develop"            # what to compare a branch with

   [tool.raccode.per-file-ignores]
   "tests/*" = ["RVC061"]                    # do not show this rule in tests
   ```

2. If you have no `pyproject.toml`, or do not want to change it, make a file `raccode.toml` next to it. It has the same keys, but without `tool.raccode`:

   ```toml
   exclude = ["legacy/", "*/generated/*"]
   ignore = ["RVC035"]
   base-branch = "origin/develop"

   [per-file-ignores]
   "tests/*" = ["RVC061"]
   ```

3. Run `raccode --all`. The end of the report says what the settings turned off and how many findings that removed. A misspelled key or code is named there too, with a similar name that exists.

### Where the file stands

A file of settings works for its own folder and everything below it. The paths in it start at that folder:

| Where it stands | What `ignore` works for | How to leave out `backend/legacy` |
|---|---|---|
| `pyproject.toml` | the whole project | `exclude = ["backend/legacy/"]` |
| `backend/pyproject.toml` | only `backend` | `exclude = ["legacy/"]` |

A folder of the root can be named in `backend/pyproject.toml` too: `exclude = ["tools/"]` finds it if `backend` has no such folder.

There may be several files: one for `backend`, another one for `frontend`. They are looked for in the root and at most three folders deep. When a folder is not in git and you run with `--path`, the files in the folders above it are read too.

`ignore` is for rules, `exclude` is for folders, files and masks. Code is not compared with excluded files when copies are looked for. But calls from excluded files count: a function that only they call is not reported as unused.

### All keys

The table `[tool.raccode]` in `pyproject.toml`, or a file of its own: `raccode.toml` or `.raccode.toml`. If a folder has both, `pyproject.toml` is not read. A rule is written with its name or its number.

```toml
[tool.raccode]
exclude = ["legacy", "*/generated/*"]       # folders, files and masks: say nothing about them, compare nothing with them
ignore = ["DUPLICATE_BLOCK"]                # do not show
check = ["DRF_N_PLUS_ONE"]                  # show, but do not demand a repair (CHECK)
enable = ["QUERY_IN_PROPERTY"]              # switch on a rule that is off by default
all-codes = false                           # true: switch on everything that is off
django-dir = "backend"                      # where manage.py is; empty: find it
frontend-dir = "frontend"
base-branch = "origin/develop"              # what to compare a branch with
tests-time-limit = 480                      # raccode tests: seconds for the whole run
tests-workers = 0                           # how many runs of tests at once; 0: decide by processors and memory, at most 4
tests-memory-limit = 0                      # MB for one run; 0: a share of the free memory
tests-network = false                       # true: let the tests use the internet
tests-disposable = false                    # true: everything the tests can reach may be lost (a copy of the project, a test machine)
max-output-lines = 80                       # on the screen; shared equally: blocking, logic and access, copies and leftovers, the rest

[tool.raccode.per-file-ignores]
"tests/*" = ["RVC061"]

[tool.raccode.reasons]                     # not required: the report prints the reason
DUPLICATE_BLOCK = "migrations copy code on purpose"
```

- `ignore`, `check`, `enable` and `per-file-ignores` also take one kind of a rule: `N_PLUS_ONE/admin-list`.
- A rule about security in `ignore` becomes CHECK, it does not disappear. The [table of rules](rules-reference.md) marks these rules with "only to CHECK".
- An unknown rule or key is not applied. The report says so and offers a similar one.

### Environment variables

An environment variable is stronger than the file.

| Variable | The same as |
|---|---|
| `BASE_BRANCH` | `base-branch` |
| `REVIEW_ALL_CODES` (`on`, `off`) | `all-codes` |
| `REVIEW_DJANGO_DIR`, `REVIEW_FRONTEND_DIR` | `django-dir`, `frontend-dir` |
| `REVIEW_MAX_OUTPUT_LINES` | `max-output-lines` |
| `REVIEW_TESTS_TIME_LIMIT`, `REVIEW_TESTS_WORKERS`, `REVIEW_TESTS_MEMORY_LIMIT` | `tests-time-limit`, `tests-workers`, `tests-memory-limit` |
| `REVIEW_TESTS_NETWORK`, `REVIEW_TESTS_DISPOSABLE` | `tests-network`, `tests-disposable` |

These have no key in the file:

| Variable | What it does |
|---|---|
| `DUPLICATES_GATE=block` | findings about proven copies become BLOCKING |
| `REVIEW_GENERATED_PATTERNS` | masks of generated files, separated by commas; they replace the built-in list |
| `REVIEW_TESTS_SHARED_SERVER=yes` | see [the command `tests`](tests-command.md#databases) |
| `RUFF_ON_EDIT=on` | see [one file after an edit](#one-file-after-an-edit) |

## The line ATTENTION

A line `ATTENTION:` right after the first line means that the report answers only a part of the question. It does not change the exit code.

- The branch from `--base` or `base-branch` cannot be compared with. The line says why, and which branch was taken instead.
- In a partial clone (`git clone --filter=blob:none`) the old text of the changed files is missing and could not be fetched. The package asks git for it once, in one request, for at most 60 seconds and without asking for a password. If this fails, these files are named, and the others are checked. `--all` and `--path` do not need the old text.

## Other programs

### One file after an edit

An editor or another program can ask about one file right after an edit:

```bash
raccode --file app/views.py
```

- It shows only BLOCKING findings on the changed lines, and short notes. The exit code is 3 when there is a BLOCKING finding.
- It does not touch the file. With `RUFF_ON_EDIT=on` ruff first makes its safe repairs and formats the file, with the settings of your project.
- `--lines 10-24,40-41` names the lines the edit wrote: a note about a copy is given for these lines only. BLOCKING findings are shown for every line your branch changed. `--json` prints one JSON object per line, one for each finished part.
- `--build-index` reads the project into the cache that `--file` needs, in the background and without output.

### A program that starts the checks

Any program can start this package, for example an editor or a CI job. The arguments are the same.

| Call | Answer |
|---|---|
| `--version` | name and version |
| `--catalog` | all rules as JSON |
| `--source-hash` | a hash of the code and the tables of the package: results saved under another hash are out of date |
| `--find`, `--explain`, `--list-rules` | the same text as for a person |
| `--file --json` | see above |
| `graph json` | see [the graph](graph.md#for-other-programs) |
| `tests --json` | see [the command `tests`](tests-command.md) |
| `script-standard <file>` | the rules for scripts on whole files in PowerShell, bash or Ansible, every finding; the exit code is 0 |

What a program can pass in environment variables (settings of its own, wrong findings, rules of one project, exceptions from the base branch) stands in [For a program that starts the checks](for-programs.md).

A version that breaks one of these calls raises the first number of the version.

### All copies of a project

```bash
raccode clones .
```

This lists the copies in the whole project and counts them, also those the branch did not touch. `--output report.txt` writes them into a file, `--json` prints JSON, `--tests` adds the copies among tests.
