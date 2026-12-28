# raccode

English | [Русский](https://github.com/di-mooon/raccode/blob/main/README.ru.md)

raccode checks a branch before a person reviews it. It reads the lines you changed together with the rest of the project, and tells about mistakes that one file alone does not show: a copy of a function that already exists, a query for every row of a list, a value that is passed and never read, a test that cannot fail.

It reads Python (Django, Django REST Framework, Celery), JavaScript and TypeScript, migrations, templates, tests, scripts in bash and PowerShell, Ansible, Dockerfiles, compose files and CI files.

The name is made of *raccoon* and *code*: it rummages through the project and pulls out dead code, copies and forgotten things.

## What it finds

| Topic | Example of a finding |
|---|---|
| Copies and unused code | `full_price` does the same as `price_with_delivery` in another file, with other names |
| Database speed | the serializer reads `customer`, the view does not load it: one query for every row |
| Two requests at once | tickets are counted against a limit and then sold without a lock: two people buy the last one |
| Access | `**request.data` goes into the model: the client can write any field, also the owner |
| Names that do not exist | the admin page searches by `customer__title`, and `Customer` has no field `title` |
| Other services | `urlopen()` without a time limit: a slow server stops the program |
| Tests | the test accepts the answer 200 and the answer 404, so it says nothing |
| Files around the code | the Dockerfile copies a file the repository does not have; a script runs a download without checking it |

There are 146 rules. [Every rule in plain words](https://github.com/di-mooon/raccode/blob/main/docs/rules.md) says what each one finds, what goes wrong and what to do.

## What it does not do

- **It has no linter rules of its own.** It runs the linters of your project (ruff, flake8 with wemake-python-styleguide, ESLint, shellcheck, ansible-lint) with the settings of your project, and shows what they say about the changed lines.
- **It does not run your code.** There are two exceptions. When models have changed, it calls `manage.py makemigrations --check`, which starts Django; `--no-django` switches this off. The separate command `raccode tests` runs your tests.
- **It does not change your code.** You decide what to repair.
- **It does not replace a reviewer.** It does not know what the task was.

## Install

Python 3.10 or newer.

```bash
uv tool install raccode
```

[uv](https://docs.astral.sh/uv/getting-started/installation/) keeps it as a separate program, away from the packages of your project. `uvx raccode` tries it without installing. Without uv: `pip install raccode`.

Everything it needs comes with it, about 65 MB. It brings neither Django nor Celery and fits next to any version of them. [Installation in detail](https://github.com/di-mooon/raccode/blob/main/docs/install.md): from a clone, from a folder of wheel files, the list of dependencies with their licences.

## First run

Go to the root of the repository you want to check, on the branch with your changes:

```bash
raccode
```

This is the report for a small demo project. The notes at its end are left out here:

```text
Review checks: 1 blocking, 5 to check (1 of them similar code), in 9 changed files (base main).

BLOCKING (confirm each, then fix before push):
  scripts/install_tools.sh:3 [SH_CURL_PIPE_SHELL] downloaded code is run straight from the network. Fix: download to a file, check its SHA256 (sha256sum -c), then run it. Rule: SH_CURL_PIPE_SHELL/pipe-to-shell.

CHECK (the reviewer decides; drop false positives with a reason):
  orders/rates.py:8 [HTTP_WITHOUT_TIMEOUT] urlopen() without timeout: a slow or dead server holds the worker (and the user's request) forever. Fix: pass timeout= from a constant or settings, and catch URLError. Rule: HTTP_WITHOUT_TIMEOUT/urlopen-unattended.
  orders/serializers.py:7 [DRF_N_PLUS_ONE] OrderSerializer now reads customer; OrderList (orders/views.py:22) does not load it in its queryset: one query per row. Not proven: whether the rows can become many. Fix: add .select_related('customer') to the queryset in get_queryset of the view. Rule: DRF_N_PLUS_ONE/serializer-changed-hint.
  Dockerfile:3 [DOCKERFILE] COPY requirements.txt: the repository has no such path, the build stops here. Fix: copy the path that exists, or make the file before the build. Rule: DOCKERFILE/copy-missing.
  orders/test_views.py:3 [TEST_PROVES_NOTHING] the test passes with a success (200) and with an error (404): it does not say what the endpoint must do. Fix: assert the one status this request must get. Rule: TEST_PROVES_NOTHING/any-status.

SIMILAR CODE (to check too, read it last; whether to join it is a matter of judgement; files that share the most stand first):
  orders/views.py:13 [DUPLICATE_FUNCTION] full_price is the same code as price_with_delivery in orders/prices.py:6, 1 place differs: FREE_DELIVERY_FROM -> Decimal(...). Fix: give price_with_delivery a parameter for what differs and call it. Rule: DUPLICATE_FUNCTION/likely-copy.
```

Each line has the place, the code of the rule, what is wrong, how to repair it, and the exact kind of the rule.

What else you can ask:

```bash
raccode --all                      # the whole project, not a branch
raccode --path back/api            # one folder or file as it is now; may be repeated; works outside of git too
raccode --base origin/develop      # compare with another branch
raccode --only N_PLUS_ONE,XSS      # only these rules, the other checks do not run
raccode --all --output report.txt  # every line of the report into a file, UTF-8
raccode --explain N_PLUS_ONE       # one rule: what it finds, why, an example, the fix
raccode --list-rules               # all rules
raccode --file app/views.py        # one file right after an edit: only BLOCKING findings
raccode --find order total         # existing functions, classes, components and constants with these words
raccode tests                      # run the tests: which changed lines do they not check?
raccode graph callers Order.close  # who calls this method
```

The last two have their own pages: [the command `tests`](https://github.com/di-mooon/raccode/blob/main/docs/tests-command.md), [the graph of the project](https://github.com/di-mooon/raccode/blob/main/docs/graph.md).

## Levels and exit codes

- **BLOCKING**: repair it before you merge. Findings of ruff and errors of ESLint are here too.
- **CHECK**: read it and decide. Some of these findings are true and still not worth a change.

| Exit code | Meaning |
|---|---|
| 0 | the report is made, with findings or without them |
| 2 | wrong arguments |
| 3 | only with `--file`: there is a BLOCKING finding |
| 4 | nothing was checked; the first line says why |

A line `ATTENTION:` below the first line means that the report answers only a part of the question, for example because the branch to compare with was not found. The exit code stays the same. [More about it](https://github.com/di-mooon/raccode/blob/main/docs/settings.md#the-line-attention).

## Turn off one finding

Write the number of the rule at the end of the line, or alone in the line above, and say why:

```python
for order in orders:
    print(order.customer.name)  # noqa: RVC061 never more than three orders
```

In JavaScript and TypeScript it is `// noqa: RVC061`, in HTML `<!-- noqa: RVC061 -->`. The report shows new `noqa` comments of the branch to the reviewer. [Other forms, and how to make ruff accept these numbers](https://github.com/di-mooon/raccode/blob/main/docs/settings.md#turn-off-one-line).

## Settings of the project

In `pyproject.toml`, or without the prefix `tool.raccode` in a file `raccode.toml`:

```toml
[tool.raccode]
exclude = ["legacy/", "*/generated/*"]    # do not check these folders
ignore = ["RVC035"]                       # never show this rule
enable = ["QUERY_IN_PROPERTY"]            # switch on a rule that is off by default
base-branch = "origin/develop"            # what to compare a branch with

[tool.raccode.per-file-ignores]
"tests/*" = ["RVC061"]                    # do not show this rule in tests
```

The end of the report says what the settings turned off, and names a misspelled key or code. [All keys](https://github.com/di-mooon/raccode/blob/main/docs/settings.md).

## How often it is right

In the rules about Python, Django and tests, about one finding in four is not worth a change, so a person decides about each of them. This was measured on 120 random findings for each row, in projects of other people, at most three from one project. Language models read them, not the people of those projects. "Right" means that the finding is true and worth a change.

| What was checked | Right | Without similar code | Similar code only |
|---|---|---|---|
| whole projects (`--all`) | 89 of 120, 74 % (65 to 83) | 44 of 60, 73 % | 45 of 60, 75 % |
| branches | 87 of 120, 72 % (63 to 81) | 51 of 69, 74 % | 36 of 51, 71 % |

In brackets: the 95 % interval. Findings that were simply not true: 10 of 120 in whole projects, 7 of 120 in branches. The other misses are true, but nobody would change the code because of them. Another model called 84 of the same 120 findings in whole projects right, 70 %.

**Not measured:** the share for JavaScript and TypeScript, scripts, Ansible, Docker and CI files, and for some rules about security, for example secrets and XSS. The table says nothing about them.

Rules that were right less often are usually off by default. [How it was measured, and older figures](https://github.com/di-mooon/raccode/blob/main/docs/accuracy.md).

## Limits

- The figures above are for many rules together. They are no promise for your project. No finding does not mean no mistake.
- It reads code without running it. A name that is put together while the program runs is not seen.
- **Windows:** the graph and the command `tests` were never run there. The paths, locks and file names of the graph were only simulated in tests.
- **Windows and macOS:** the kernel does not give the limits that `tests` uses on Linux, so it can measure less there.
- The graph and the search for copies read the whole project, so the first run on a big one takes longer.

## A finding is wrong?

Please [open an issue](https://github.com/di-mooon/raccode/issues/new?template=false-finding.md) with the rule, the smallest code that shows it, and why the finding is wrong. Wrong findings are the most useful reports for this project. Do not send code you may not publish: change the names, or write a small example.

## Contribute

[CONTRIBUTING.md](https://github.com/di-mooon/raccode/blob/main/CONTRIBUTING.md) says how to set up the project and how to add or change a rule.

## Licence

[MIT](https://github.com/di-mooon/raccode/blob/main/LICENSE). Parts made from other open projects: [THIRD_PARTY_NOTICES.md](https://github.com/di-mooon/raccode/blob/main/THIRD_PARTY_NOTICES.md).
