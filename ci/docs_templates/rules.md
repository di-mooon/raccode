# Rules in plain words

English | [Русский](rules.ru.md)

There are {count} rules. For each of them this page says what it finds, what goes wrong because of it, and what to do.

Below the name of a rule you see:

- **the code and the number**: the report and the settings use them to name the rule;
- **the state**: on, off, or on in part. Many rules have several kinds, and only the exact ones work without settings;
- **who decides**: "repair before you merge" or "the reviewer decides". In the second case a finding may not matter for your project.

Examples of code and all kinds of a rule: `raccode --explain <CODE>`. Switch on a rule that is off: `enable = ["<CODE>"]` in `[tool.raccode]`. Switch one off: `ignore = ["<CODE>"]`. More about it: [settings](settings.md).
The full technical table: [rules-reference.md](rules-reference.md).

This page is made by `python ci/check_package.py --update-docs`, do not edit it by hand. Its texts are in `ci/rules_about.txt`.

## Sections

{sections}

{rules}
