"""The pages of docs/ that are made from the catalogue of rules, each one in English and in Russian:

    docs/rules.md             every rule in plain words; the texts are in ci/rules_about.txt
    docs/rules-reference.md   the table of all rules and their kinds; the English one is --list-rules --markdown of the package

    python ci/rules_guide.py            write them, the same as python ci/check_package.py --update-docs

ci/check_package.py compares them: a rule without a text in one of the languages fails the check.

ci/rules_about.txt: a line "= English name | Russian name" starts a section. A rule is its code on a line of its own and the lines
"en | title | what it finds and what goes wrong | what to do" and "ru | ..." below it. ci/docs_templates/ holds the text around the rules
and words.txt, the words of the tables: key | English | Russian.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import package_source

ROOT = Path(__file__).resolve().parent.parent
TEXTS, TEMPLATES = Path("ci/rules_about.txt"), Path("ci/docs_templates")
CATALOG = Path("src") / package_source.PACKAGE / "data/review-rules-catalog.json"
LANGUAGES = {"en": ".md", "ru": ".ru.md"}   # language -> the end of the file name
PARTS = 3   # title, what it finds, what to do
CYRILLIC = re.compile("[\u0400-\u04ff]")
RULE_ROW = re.compile(r"^\| `(\w+)` \| (RVC\d+) \| (.+?) \| (\w+) \| (.+?) \| (.+?) \| (.*?) \| ")
KIND_ROW = re.compile(r"^\| `(\w+)/([\w-]+)` \| (\w+) \| (.+?) \| ")
SHOWN_AS = {"NO_DENIAL_TEST": ("ENDPOINT_TESTS", "no-denial-test"), "NO_QUERY_COUNT_TEST": ("ENDPOINT_TESTS", "no-query-count-test")}   # the report shows them as a kind of another code
REFERENCE_LINKS = """
English | [Русский](rules-reference.ru.md)

This page is made by `python ci/check_package.py --update-docs` from the catalogue of rules, do not edit it by hand. In plain words: [rules.md](rules.md).
"""


def read_texts(text):
    """[({language: name of the section}, [(code, {language: (title, about, advice)})])]"""
    sections = []
    for line in filter(None, map(str.strip, text.splitlines())):
        parts = [part.strip() for part in line.split(" | ")]
        if line.startswith("= "):
            sections.append((dict(zip(LANGUAGES, [parts[0][2:], *parts[1:]])), []))
        elif parts[0] in LANGUAGES:
            sections[-1][1][-1][1][parts[0]] = tuple(parts[1:])
        else:
            sections[-1][1].append((line, {}))
    return sections


def problems(sections, codes):
    """What is wrong with the texts: a rule or a language that is missing, a rule nobody knows, a rule described twice."""
    entries = [entry for _names, listed in sections for entry in listed]
    named = [code for code, _texts in entries]
    found = ["section {}: a name in every language is needed".format("/".join(names.values())) for names, _listed in sections if set(names) != set(LANGUAGES)]
    for code, texts in entries:
        for language in LANGUAGES:
            parts = texts.get(language, ())
            if not parts:
                found.append("{}: no text in the language {}".format(code, language))
            elif len(parts) != PARTS or not all(parts):
                found.append('{}: the line "{}" needs {} parts with " | " between them'.format(code, language, PARTS))
        if CYRILLIC.search(" ".join(texts.get("en", ()))):
            found.append("{}: the English text has Russian letters".format(code))
    found += ["{}: no description".format(code) for code in sorted(set(codes) - set(named))]
    found += ["{}: the catalogue has no such rule".format(code) for code in sorted(set(named) - set(codes))]
    return found + ["{}: described twice".format(code) for code in sorted({code for code in named if named.count(code) > 1})]


def read_words(root):
    """{language: {key: word}} of words.txt"""
    rows = [[part.strip() for part in line.split(" | ")] for line in (root / TEMPLATES / "words.txt").read_text(encoding="utf-8").splitlines() if line]
    return {language: {row[0]: row[place] for row in rows} for place, language in enumerate(LANGUAGES, 1)}


def state_of(rule, levels):
    """(state, level) by the kinds that work without settings: ("on" | "off" | (on, all kinds), "BLOCKING" | "CHECK" | "both levels")."""
    kinds = rule.get("sub_rules") or []
    working = [] if rule.get("default_off") else [kind for kind in kinds if not kind.get("default_off")]
    if rule.get("default_off") or kinds and not working:
        state = "off"
    else:
        state = "on" if len(working) == len(kinds) else (len(working), len(kinds))
    known = {levels.get("{}/{}".format(rule["code"], kind["id"]), rule["severity"]) for kind in working or kinds} or {rule["severity"]}
    return state, "BLOCKING" if known == {"BLOCKING"} else "CHECK" if known <= {"CHECK", "note"} else "both levels"


def shown_rule(code, catalog):
    """The entry of the catalogue; for a code the report shows as a kind of another one, that other code with this kind only."""
    if code not in SHOWN_AS:
        return catalog[code]
    other, kind = SHOWN_AS[code]
    return {**catalog[other], "sub_rules": [item for item in catalog[other]["sub_rules"] if item["id"] == kind]}


def anchor(name):
    """The link GitHub makes for a heading."""
    return re.sub(r"[^\w\- ]", "", name.lower()).replace(" ", "-")


def guide(root, language, catalog, levels, sections, words):
    """docs/rules.md in one language."""
    listed_sections, lines = [], []
    for names, listed in sections:
        listed_sections.append("- [{0}](#{1}): {2}".format(names[language], anchor(names[language]), len(listed)))
        lines += ["## " + names[language], ""]
        for code, texts in listed:
            title, about, advice = texts[language]
            state, level = state_of(shown_rule(code, catalog), levels)
            shown_state = words[state] if isinstance(state, str) else words["some kinds"].format(*state)
            lines += ["### " + title, "", "`{}` · {} · {} · {}".format(code, catalog[code]["number"], shown_state, words[level]), "", about, "",
                      "**{}** {}".format(words["advice"], advice), ""]
    template = (root / TEMPLATES / ("rules" + LANGUAGES[language])).read_text(encoding="utf-8")
    return filled(template, count=str(len(catalog)), sections="\n".join(listed_sections), rules="\n".join(lines).rstrip())


def filled(template, **values):
    """The template with its {marks} replaced; other braces stay as they are."""
    return re.sub(r"\{(\w+)\}", lambda mark: values.get(mark.group(1), mark.group(0)), template)


def package_reference(root):
    """What the package prints for --list-rules --markdown."""
    # without what a program that starts the checks passes, and without settings: the pages show the levels of the package
    environment = {name: value for name, value in package_source.package_environment(root).items() if not name.startswith(("RACCODE_", "REVIEW_", "DUPLICATES_"))}
    done = subprocess.run([sys.executable, "-m", package_source.PACKAGE, "--list-rules", "--markdown"], cwd=str(root), capture_output=True, text=True,
                          encoding="utf-8", timeout=60, env=environment)
    if done.returncode != 0:
        raise ValueError("--list-rules --markdown failed: {}".format((done.stderr.strip() or done.stdout.strip())[-300:]))
    return done.stdout


def reference_in_russian(root, reference, catalog, words):
    """The rows of the English table with the words of words.txt and the field what_ru of the catalogue."""
    codes, kinds = [], []
    for line in reference.splitlines():
        rule, kind = RULE_ROW.match(line), KIND_ROW.match(line)
        if rule:
            code, number, area, level, state, turn_off, linter = rule.groups()
            codes.append("| `{}` | {} | {} | {} | {} | {} | {} | {} |".format(
                code, number, area, level, state_word(state, words), words[turn_off], linter, cell(catalog[code]["what_ru"])))
        elif kind:
            code, name, level, state = kind.groups()
            entry = next(item for item in catalog[code]["sub_rules"] if item["id"] == name)
            kinds.append("| `{}/{}` | {} | {} | {} |".format(code, name, words.get(level, level) if level == "note" else level, state_word(state, words), cell(entry["what_ru"])))
    if len(codes) != len(catalog) or len(kinds) != sum(len(rule.get("sub_rules") or ()) for rule in catalog.values()):
        raise ValueError("--list-rules --markdown: {} rules and {} kinds read, the catalogue has another number".format(len(codes), len(kinds)))
    template = (root / TEMPLATES / "rules-reference.ru.md").read_text(encoding="utf-8")
    return filled(template, codes="\n".join(codes), kinds="\n".join(kinds))


def state_word(state, words):
    return words[state] if state in words else words["of kinds"].format(*re.findall(r"\d+", state))


def cell(text):
    return text.replace("|", "\\|")


def pages(root):
    """{path of a page: its text}. ValueError: what is wrong with the texts or the catalogue."""
    catalog = {rule["code"]: rule for rule in json.loads((root / CATALOG).read_text(encoding="utf-8"))}
    sections = read_texts((root / TEXTS).read_text(encoding="utf-8"))
    wrong = problems(sections, catalog)
    if wrong:
        raise ValueError("; ".join(wrong))
    words, reference = read_words(root), package_reference(root)
    levels = {"{}/{}".format(row[1], row[2]): row[3] for row in map(KIND_ROW.match, reference.splitlines()) if row}
    title, _, rest = reference.partition("\n")
    found = {"docs/rules" + end: guide(root, language, catalog, levels, sections, words[language]) for language, end in LANGUAGES.items()}
    return {**found, "docs/rules-reference.md": title + "\n" + REFERENCE_LINKS + rest,
            "docs/rules-reference.ru.md": reference_in_russian(root, reference, catalog, words["ru"])}


def write_pages(root):
    """Writes the pages, returns the paths of those that changed."""
    changed = [path for path, text in pages(root).items() if not (root / path).is_file() or (root / path).read_text(encoding="utf-8") != text]
    for path, text in pages(root).items():
        (root / path).write_text(text, encoding="utf-8", newline="\n")
    return changed


def main():
    try:
        changed = write_pages(ROOT)
    except ValueError as error:
        print("rules-guide: {}".format(error), file=sys.stderr)
        return 1
    print("rules-guide: {}".format("written " + ", ".join(changed) if changed else "nothing to change"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
