"""Checks of the pages people read: README, CONTRIBUTING, CHANGELOG and docs/, each one in English and in Russian. ci/check_package.py calls them.

A page and its translation link to each other in the first lines and have the same sections, tables, lists and commands. Links lead to
a file and a heading that exist. English pages have no Russian letters. The number of rules README names is the one of the catalogue.
"""
import re

END, RUSSIAN_END = ".md", ".ru.md"
FIRST_LINES = 6   # a reader sees the link to the other language without scrolling
CYRILLIC = re.compile("[\u0400-\u04ff]")
CODE_BLOCK = re.compile(r"^( *)```(\w*)\n(.*?)^\1```$", re.MULTILINE | re.DOTALL)
HEADING = re.compile(r"^(#{1,6}) (.+)$")
LINK = re.compile(r"\[((?:[^\[\]]|\[[^\]]*\])*)\]\(([^()\s]+)\)")
HOMEPAGE = re.compile(r'^Homepage = "([^"]+)"', re.MULTILINE)
RULE_COUNTS = {"README.md": re.compile(r"There are (\d+) rules"), "README.ru.md": re.compile(r"Всего правил (\d+)")}
RUSSIAN_ON_PURPOSE = {"docs/rules-reference.md": "Администраторы"}   # the name of a Windows group in the text of a rule


def page_paths(root):
    """The pages that exist in two languages, from the root of the repository."""
    return sorted(file.relative_to(root).as_posix() for file in [*root.glob("README*.md"), *root.glob("CONTRIBUTING*.md"), *root.glob("CHANGELOG*.md"), *(root / "docs").glob("*.md")])


def other_language(path):
    return path[:-len(RUSSIAN_END)] + END if path.endswith(RUSSIAN_END) else path[:-len(END)] + RUSSIAN_END


def without_code(text):
    """The text with its code blocks empty: a `#` in a command is no heading, a link in an example is no link."""
    return CODE_BLOCK.sub(lambda block: "{0}```\n{0}```".format(block.group(1)), text)


def skeleton(text):
    """[(level of the heading, heading, rows of tables, list items, code blocks)] of the sections."""
    sections = [[0, "", 0, 0, 0]]
    for line in without_code(text).splitlines():
        heading, stripped = HEADING.match(line), line.strip()
        if heading:
            sections.append([len(heading.group(1)), heading.group(2), 0, 0, 0])
        sections[-1][2] += stripped.startswith("|")
        sections[-1][3] += bool(re.match(r"(- |\d+\. )", stripped))
        sections[-1][4] += stripped.startswith("```")
    return sections


def commands(text):
    """The lines of the code blocks without comments and without the words in <...>: the same in both languages."""
    lines = [line for _indent, _language, body in CODE_BLOCK.findall(text) for line in body.splitlines()]
    return [re.sub(r"<[^<>]+>", "<>", re.sub(r"(^|\s+)# .*", "", line)).rstrip() for line in lines]


def pair_problems(path, text, russian_path, russian_text):
    """What differs between an English page and its Russian one."""
    found = []
    for here, content, there in ((path, text, russian_path), (russian_path, russian_text, path)):
        if there.rpartition("/")[2] not in "\n".join(content.splitlines()[:FIRST_LINES]):
            found.append("{}: no link to {} in the first {} lines".format(here, there, FIRST_LINES))
    ours, theirs = skeleton(text), skeleton(russian_text)
    for (level, heading, *counts), (russian_level, russian_heading, *russian_counts) in zip(ours, theirs):
        if (level, counts) != (russian_level, russian_counts):
            found.append('{}: the section "{}" has another level, or other numbers of table rows, list items or code blocks than "{}" in {}'.format(
                russian_path, russian_heading, heading, path))
            break
    else:
        if len(ours) != len(theirs):
            found.append("{}: {} sections, {} has {}".format(russian_path, len(theirs) - 1, path, len(ours) - 1))
    different = [pair for pair in zip(commands(text), commands(russian_text)) if pair[0] != pair[1]]
    if different:
        found.append("{}: an example differs from {}: {!r} and {!r}".format(russian_path, path, different[0][1], different[0][0]))
    return found


def anchors(text):
    """The links GitHub makes for the headings of a page; a second heading with the same words gets -1."""
    found = {}
    for line in without_code(text).splitlines():
        heading = HEADING.match(line)
        if heading:
            name = re.sub(r"[^\w\- ]", "", LINK.sub(r"\1", heading.group(2)).lower()).replace(" ", "-")
            found[name] = found.get(name, -1) + 1
    return {name if number == 0 else "{}-{}".format(name, number) for name, count in found.items() for number in range(count + 1)}


def link_problems(root, path, text, homepage):
    """Links into this repository, relative or with its address, that lead nowhere. PyPI shows README.md without the other files:
    a relative link does not work there."""
    found = []
    for _words, target in LINK.findall(without_code(text)):
        inside = homepage and target.startswith(homepage + "/")
        if target.startswith("http") and not inside:
            continue
        if not inside and path == "README.md":
            found.append("{}: {} is a relative link, PyPI does not follow it: write the full address".format(path, target))
        place, _, name = target.partition("#")
        if inside:
            place = place[len(homepage) + 1:]
            if place.startswith("issues/new?template="):
                place = ".github/ISSUE_TEMPLATE/" + place.partition("=")[2]
            elif place.startswith(("blob/main/", "tree/main/")):
                place = place[len("blob/main/"):]
            else:
                continue
            file = root / place
        else:
            file = (root / path).parent / place if place else root / path
        if not file.exists():
            found.append("{}: the link {} leads to a file that does not exist".format(path, target))
        elif name and name not in anchors(file.read_text(encoding="utf-8")):
            found.append("{}: the link {} leads to a heading that does not exist".format(path, target))
    return found


def russian_letters(path, text):
    """An English page with Russian letters, apart from the link to the translation."""
    kept = [line for line in text.splitlines()[:FIRST_LINES] if "[Русский](" not in line] + text.splitlines()[FIRST_LINES:]
    found = CYRILLIC.search("\n".join(kept).replace(RUSSIAN_ON_PURPOSE.get(path, "[Русский]"), ""))
    return ["{}: Russian letters in an English page".format(path)] if found else []


def problems(root, rule_count):
    """What is wrong with the pages of this repository."""
    paths, found = page_paths(root), []
    texts = {path: (root / path).read_text(encoding="utf-8") for path in paths}
    project = root / "pyproject.toml"
    homepage = HOMEPAGE.search(project.read_text(encoding="utf-8")) if project.is_file() else None
    for path in paths:
        other = other_language(path)
        if other not in texts:
            found.append("{}: the page in the other language, {}, is missing".format(path, other))
        elif not path.endswith(RUSSIAN_END):
            found += pair_problems(path, texts[path], other, texts[other])
        if not path.endswith(RUSSIAN_END):
            found += russian_letters(path, texts[path])
        found += link_problems(root, path, texts[path], homepage.group(1) if homepage else "")
        named = RULE_COUNTS[path].search(texts[path]) if path in RULE_COUNTS else None
        if path in RULE_COUNTS and (not named or int(named.group(1)) != rule_count):
            found.append("{}: the number of rules is not the one of the catalogue: {}".format(path, rule_count))
    return found
