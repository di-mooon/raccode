# How often the report is right

English | [Русский](accuracy.ru.md)

In the rules about Python, Django and tests, about one finding in four is not worth a change. This page says where that number comes from, and for which rules there is no number.

## Rules about Python, Django and tests

Measured in December 2026, shortly before the first public version: 120 random findings for each row, in projects of other people. "Right" means that the finding is true and worth a change.

| What was checked | Right | Without `likely-copy` and `possible-copy` | Only these two kinds |
|---|---|---|---|
| whole projects (`--all`) | 89 of 120, 74 % (65 to 83) | 44 of 60, 73 % | 45 of 60, 75 % |
| branches | 87 of 120, 72 % (63 to 81) | 51 of 69, 74 % | 36 of 51, 71 % |

In brackets: the 95 % interval, counted over projects. `likely-copy` and `possible-copy` are the two kinds of similar code that give the most findings.

Findings that were simply not true: 10 of 120 in whole projects, 7 of 120 in branches. The other misses are true, but it is not worth changing the code because of them.

## What was not measured

For these the share of right findings is not known:

- Rules about JavaScript and TypeScript, scripts, Ansible, Dockerfiles and compose files, CI files, migrations, templates.
- Rules about secrets, XSS, CSRF, tokens, personal data in logs, open endpoints and `fields = "__all__"`.
- What the linters of the project say.
- More than half of the kinds that are on have no number of their own.

## How it was measured

1. The projects were chosen before anybody looked at their findings. None of them had been used for an earlier measure of this kind. For branches, projects on which rules were made were left out.
2. The findings were drawn at random, at most three from one project.
3. Language models read them, not the people of those projects. Two readers got each finding with the code around it. Neither saw the answer of the other.
4. Where the two differed or were not sure, a stronger model decided.

A stronger model alone read the same 120 findings of whole projects and called 84 of them right, 70 %. So the number also depends on who reads. A person in your project may judge differently.

## Compared with an earlier measure

- **An earlier version:** the same readers called 91 of 120 right in whole projects and 100 of 120 in branches. The sets of projects are different, so the difference in branches is not proven.
- The kinds switched on between the two measures did worse in these places than the older ones: 10 of 22 against 166 of 218. The worst of them, `TEST_PROVES_NOTHING/constants-only` (0 of 5), is off now.
- **The first public version:** this measure was not repeated. Two kinds were switched on: `UNKNOWN_MEMBER/call-arguments` (35 right of 40 in new projects) and `FRAMEWORK_IGNORES/validators-not-run` (26 of 30).
- `DUPLICATE_FUNCTION/short-copy`, copies of small functions, was read again with the same strict question: 26 of 40. The other 14 are real copies too, but the readers would not join them.

## The command `tests`

Its findings are almost always true. On recent changes in projects of other people about 4 of 10 were worth a test of their own. [More about it](tests-command.md#how-to-read-the-findings).

## What the numbers do not say

- They are for many rules together, not for one rule and not for your project.
- They do not say how many mistakes the report misses.
- A rule that was right less often than about 7 times of 10 is usually off by default. [The list of all rules](rules-reference.md) shows which ones are on.
