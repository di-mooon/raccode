# For a program that starts the checks

English | [Русский](for-programs.ru.md)

A person does not need this page. It is for a program that starts the package: a CI job, an editor, a tool of a team. The calls and their answers stand in [Settings](settings.md#a-program-that-starts-the-checks). This page says what the program can pass in environment variables.

Without these variables the settings come from the project, and a comment in the code turns a finding off.

## Variables

| Variable | What it carries |
|---|---|
| `RACCODE_EXCEPTIONS` | `base`: everything that turns findings off is read from the base branch, see below |
| `RACCODE_SETTINGS` | a JSON file: settings stronger than those of the project |
| `RACCODE_DEFAULTS` | a JSON file: settings for what the project does not say |
| `RACCODE_DECISIONS` | a JSON file: the rules that are off, only CHECK, or switched on |
| `RACCODE_FALSE_FINDINGS` | a JSON file: findings that somebody called wrong |
| `RACCODE_PROJECT_RULES` | a JSON file: rules of this project only |
| `RACCODE_MARK_COMMAND` | the command to run for a wrong finding, with `{code}` and `{place}` (`shop/a.py:12`). The report prints it instead of the advice about `# noqa` |
| `RACCODE_COMMAND` | how the reader calls the checks. The report prints it instead of `raccode` |
| `RACCODE_PYTHON` | the Python with Django, ruff and flake8 for a project without a virtual environment |
| `RACCODE_REQUIRED` | the version the program needs. If the package is older, or its first number is another one, nothing is checked and the exit code is 4 |

Name the files with their full paths. A file that is missing or broken is not applied, and a line `Note:` of the report says so.

With `RACCODE_EXCEPTIONS=base` a change of the settings works only after it is merged, and `base-branch` of the project does not count. A new comment `review-check: allow` turns nothing off and is reported. A `# noqa: RVC061` always works.

## Settings

The first place that names a setting wins: its own environment variable, `RACCODE_SETTINGS`, the project, `RACCODE_DEFAULTS`. Both files use the names of the [environment variables](settings.md#environment-variables):

```json
{"BASE_BRANCH": "origin/main", "REVIEW_ON_EDIT": "off", "RUFF_ON_EDIT": "on", "REVIEW_MAX_OUTPUT_LINES": "80"}
```

`REVIEW_ON_EDIT=off` leaves only the rules of the project, and the one about a test that hangs, in the check [after an edit](settings.md#one-file-after-an-edit).

## Decisions

```json
{
  "source": "own/review.json",
  "ignore": ["DUPLICATE_BLOCK"],
  "check": ["DRF_N_PLUS_ONE"],
  "enable": ["QUERY_IN_PROPERTY"],
  "per-file-ignores": {"scripts/*": ["UNUSED_NEW_CODE"]},
  "reasons": {"DUPLICATE_BLOCK": "migrations copy code on purpose"},
  "rules": [{"code": "UNUSED_NEW_CODE", "paths": ["cli/*"], "as": "off", "reason": "called by hand from the shell", "decision": "docs/cli.md"}]
}
```

- The keys are those of the [settings of the project](settings.md#all-keys), and both count together.
- `source` is how the report calls this file. If it is a file of the repository, a branch that changes it is told about it. With `RACCODE_EXCEPTIONS=base` pass the text the file has in the base branch.
- An entry of `rules` needs a reason of at least 15 characters and the place of the decision. `as` is `off` or `check`.
- A rule about security becomes CHECK, it does not disappear.

## Wrong findings

```json
[{"rule": "N_PLUS_ONE", "file": "shop/views.py", "line": "for row in rows:", "under": "def index(request):", "reason": "two rows at most"}]
```

- `rule` is a code, or `CODE/kind` for one kind. `file` is the path from the root of the repository.
- `line` is the text of the line without the spaces around it. Without `line` the entry works for the whole file.
- `under` is the nearest line above that has a smaller indent and is neither empty nor a comment, also without spaces. It is `""` for a line that has none.
- The report prints the reason.

## Rules of one project

```json
[{"files": ["backend/warehouse/**/*.py"], "added": "shelf_code\\s*=.*box_code", "unless": "# reviewed", "say": "shelf_code keeps the code of the shelf (WH-...), not of the box", "note": "docs/warehouse.md"}]
```

- A changed line of `files` that fits the regular expression `added` is a finding with the text `say`, if nothing in the file fits `unless`.
- `note` is where the rule is written down. `unless` and `note` may be left out.
- `raccode project-rules <file>` reads such a file and names its mistakes, each with the number and the `note` of its entry. With a mistake the exit code is 1.
