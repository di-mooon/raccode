"""Checks of the repository before a pull request (standard library only).

What is checked: the modules of the package and the scripts of ci/ are Python 3.10, no f-string needs 3.12 (PEP 701); no code after
return, raise, continue or break; no name is defined twice; the catalogue of rules (data/review-rules-catalog.json of the package): each
code and kind the checks print is described, none is left over, each kind has forms in ci/unit/review_forms/<code>.py, default_off comes
with a measurement and a reason; docs/rules*.md are made from the catalogue (ci/rules_guide.py); the pages in both languages fit together
(ci/check_docs.py); with --base: a changed package has a higher __version__.

Run it from any folder, it checks the clone the script is in:
    python ci/check_package.py [--base <commit>] [--root <folder>] [--update-docs]
Before a pull request: --base origin/main (after git fetch). It prints one line for each problem and ends with exit code 1,
or prints "check-package: ok" and ends with exit code 0.
"""
import argparse
import ast
import io
import json
import re
import subprocess
import sys
import tokenize
from pathlib import Path

import check_docs
import package_source
import rules_guide

GIT_TIMEOUT_SECONDS = 120
HOOK_PYTHON_VERSION = (3, 10)   # requires-python in pyproject.toml
NEWLINES_PATTERN = re.compile(r"\s*[\r\n]+\s*")

violations = []


def add_violation(text):
    violations.append(NEWLINES_PATTERN.sub(" ", text))


def relative_path(root, path):
    """The path from the root of the repository, with /."""
    try:
        return Path(path).relative_to(root).as_posix()
    except ValueError:
        return Path(path).as_posix()


def read_text(path):
    """The text of a file in UTF-8, without a BOM at its start."""
    return Path(path).read_bytes().decode("utf-8", errors="replace").lstrip("\ufeff")


def run_command(arguments, root, timeout_seconds):
    """(exit code, stdout, stderr), or None when the program did not start or took too long."""
    try:
        completed = subprocess.run(
            arguments, cwd=str(root), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout_seconds,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return (
        completed.returncode,
        completed.stdout.decode("utf-8", errors="replace"),
        completed.stderr.decode("utf-8", errors="replace"),
    )


def string_quote(token_text):
    """The quote of a string or of the start of an f-string, without the prefix: one or three characters."""
    body = token_text.lstrip("rRbBuUfFtT")
    return body[:3] if body[:3] in ("'''", '"""') else body[:1]


def fstring_newer_than_310(source):
    """(line, what) of the first f-string that only Python 3.12 or newer can read (PEP 701), or None. It finds what
    ast.parse(feature_version) lets pass on 3.12+: a backslash, a comment or a string with the same quotes inside the expression, an
    expression on several lines in an f-string with single quotes. Before 3.12 such a text does not compile: nothing to check there."""
    if sys.version_info < (3, 12):
        return None
    quotes = []   # of the open f-strings, the outer one first
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.FSTRING_START:
            if quotes and string_quote(token.string).startswith(quotes[-1]):
                return token.start[0], "an f-string with the same quotes inside an f-string"
            quotes.append(string_quote(token.string))
        elif token.type == tokenize.FSTRING_END:
            quotes.pop()
        elif not quotes or token.type == tokenize.FSTRING_MIDDLE and len(quotes) == 1:
            continue
        elif "\\" in token.string and token.type in (tokenize.STRING, tokenize.FSTRING_MIDDLE):
            return token.start[0], "a backslash in the expression of an f-string"
        elif token.type == tokenize.COMMENT:
            return token.start[0], "a comment in the expression of an f-string"
        elif token.type == tokenize.STRING and string_quote(token.string).startswith(quotes[-1]):
            return token.start[0], "a string with the same quotes in the expression of an f-string"
        elif token.type == tokenize.NL and len(quotes[-1]) == 1:
            return token.start[0], "an expression on several lines in an f-string with single quotes"
    return None


def script_files(root):
    """The scripts of ci/ and the modules of the package."""
    return sorted((root / "ci").glob("*.py")) + sorted(package_source.package_folder(root).rglob("*.py"))


def check_hook_python(root):
    """The modules of the package and the scripts of ci/ are read and compiled as Python HOOK_PYTHON_VERSION; an f-string of
    PEP 701 (3.12+) is a problem (fstring_newer_than_310).

    False: the check was skipped, because the parser of a Python before 3.10 does not know the syntax of 3.10."""
    if sys.version_info < HOOK_PYTHON_VERSION:
        return False
    for script_file in script_files(root):
        shown_path = relative_path(root, script_file)
        try:
            source = script_file.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            add_violation("{}: not UTF-8; save it as UTF-8 without BOM".format(shown_path))
            continue
        try:
            ast.parse(source, filename=shown_path, feature_version=HOOK_PYTHON_VERSION)
            compile(source, shown_path, "exec", dont_inherit=True)
            newer = fstring_newer_than_310(source)
            if newer:
                raise SyntaxError(newer[1], (shown_path, newer[0], 0, ""))
        except SyntaxError as error:
            add_violation("{}:{}: syntax error for Python {}.{}: {}".format(
                shown_path, error.lineno or 0, HOOK_PYTHON_VERSION[0], HOOK_PYTHON_VERSION[1], error.msg))
    return True


UNREACHABLE_AFTER = (ast.Return, ast.Raise, ast.Continue, ast.Break)


def check_unreachable_code(root):
    """Code after return, raise, continue or break in the same block, in every .py file of the repository (git ls-files):
    it never runs, and nothing says so."""
    listed = run_command(["git", "-c", "core.quotepath=off", "ls-files", "*.py"], root, 30)
    if listed is not None and listed[0] == 0:
        files = [root / line for line in listed[1].splitlines() if line.strip()]
    else:   # not git: every .py file outside of .git
        files = [path for path in root.rglob("*.py") if ".git" not in path.parts]
    for file_path in sorted(files):
        try:
            tree = ast.parse(file_path.read_bytes().decode("utf-8"), filename=str(file_path))
        except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
            continue   # other checks tell about reading and syntax
        for node in ast.walk(tree):
            for field in ("body", "orelse", "finalbody"):
                block = getattr(node, field, None)
                if not isinstance(block, list):
                    continue
                for statement, following in zip(block, block[1:]):
                    if isinstance(statement, UNREACHABLE_AFTER):
                        add_violation("{}:{}: code after {} in the same block never runs (line {}): move it or remove it".format(
                            relative_path(root, file_path), following.lineno, type(statement).__name__.lower(), statement.lineno))


DEFINITION_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
CONSTANT_PATTERN = re.compile(r"_?[A-Z][A-Z0-9_]*\Z")
REPEATING_DECORATORS = {"overload", "register", "setter", "getter", "deleter"}   # they are written by repeating the name


def assigned_names(statement):
    """The names a statement gives a value: A = 1, A: int = 1, A, B = 1, 2."""
    targets = statement.targets if isinstance(statement, ast.Assign) else \
        [statement.target] if isinstance(statement, ast.AnnAssign) and statement.value is not None else []
    return [node.id for target in targets for node in ast.walk(target)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store)]


def silently_replaced(tree):
    """[(name, line of the first definition, line of the second)]: a function, a class or a CONSTANT of the top level is defined
    twice, and the second definition replaced the first without a word. Not a repetition: branches of if and try (one of them runs), a
    second value made from the first (NAMES = NAMES | {...}), @overload."""
    defined, repeated = {}, []
    for statement in tree.body:
        if isinstance(statement, DEFINITION_TYPES):
            decorators = {ast.unparse(decorator).split("(")[0].split(".")[-1] for decorator in statement.decorator_list}
            names = [] if decorators & REPEATING_DECORATORS else [statement.name]
        else:
            read = {node.id for node in ast.walk(statement) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)}
            names = [name for name in assigned_names(statement)
                     if name not in read and (CONSTANT_PATTERN.match(name) or name in defined)]
        for name in names:
            if name in defined:
                repeated.append((name, defined[name], statement.lineno))
            defined[name] = statement.lineno
    return repeated


def public_names(tree):
    """{name: line} of the public names at the top level of a module, with the branches of if and try. What except puts in the place
    of an import (import yaml, or yaml = None without it) is no definition."""
    names, pending = {}, [(statement, frozenset()) for statement in tree.body]
    while pending:
        statement, replaced = pending.pop(0)
        if isinstance(statement, (ast.If, ast.Try, ast.With)):
            pending += [(child, replaced) for child in ast.iter_child_nodes(statement) if isinstance(child, ast.stmt)]
        if isinstance(statement, ast.Try):
            imported = {(alias.asname or alias.name).partition(".")[0] for child in statement.body
                        if isinstance(child, (ast.Import, ast.ImportFrom)) for alias in child.names}
            pending += [(child, replaced | imported) for handler in statement.handlers for child in handler.body]
        found = [statement.name] if isinstance(statement, DEFINITION_TYPES) else assigned_names(statement)
        for name in found:
            if not name.startswith("_") and name not in replaced:
                names.setdefault(name, statement.lineno)
    return names


def check_repeated_definitions(root):
    """A name of the top level is defined twice in one script of ci/ or one module of the package: only the second one works.
    And one public name in two modules of the checks (the top folder of the package and rules/): a reader and grep find the wrong one,
    a test replaces the wrong one. Every module with a command of its own has main(). In the other subpackages all modules have the
    same names on purpose (CODE, rules)."""
    package = package_source.package_folder(root)
    places = {}   # public name -> (file, line) in the first module of the checks that has it
    for file_path in script_files(root):
        try:
            tree = ast.parse(file_path.read_bytes().decode("utf-8"), filename=str(file_path))
        except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
            continue   # other checks tell about reading and syntax
        path = relative_path(root, file_path)
        for name, first_line, second_line in silently_replaced(tree):
            add_violation("{}:{}: {} is already defined in line {}: the second definition replaces the first without a word; keep "
                          "one of them or give the second another name".format(path, second_line, name, first_line))
        if file_path.parent not in (package, package / "rules") or file_path.name.startswith("__"):
            continue
        for name, line_number in public_names(tree).items():
            if name in places:
                add_violation("{}:{}: {} is already in the module {}:{}: import it from there or take another name".format(
                    path, line_number, name, *places[name]))
            elif name != "main":
                places[name] = (path, line_number)


REVIEW_CODE_PATTERN = re.compile(r"\A[A-Z][A-Z0-9_]{2,}\Z")


def file_rule_ids(tree):
    """The kinds of the rules about files (files/rules_*.py): Finding(CODE, "kind", path, line, ...). CODE is a constant of the
    module; the kind is a literal, or the name sub_rule that gets a literal or "literal if ... else literal" in the module. Each module
    has its own CODE: source is the text of one module, in several modules joined together these rules are not seen."""
    codes = [node.value.value for node in tree.body if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
             and [getattr(target, "id", "") for target in node.targets] == ["CODE"]]
    if len(codes) != 1:
        return set()
    named = [value.value for node in ast.walk(tree) if isinstance(node, ast.Assign)
             and [getattr(target, "id", "") for target in node.targets] == ["sub_rule"]
             for value in ((node.value.body, node.value.orelse) if isinstance(node.value, ast.IfExp) else (node.value,))
             if isinstance(value, ast.Constant)]
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Finding" and len(node.args) > 1:
            sub_rule = node.args[1]
            found.update([sub_rule.value] if isinstance(sub_rule, ast.Constant) else named)
    return {"{}/{}".format(codes[0], sub_rule) for sub_rule in found}


def review_finding_codes(source):
    """The codes of findings in a module: a literal in findings.add/self.add/append (the first 5 arguments) and in the tuple of
    a pattern (BLOCKING or CHECK, ..., "CODE", ...)."""
    tree = ast.parse(source)
    codes = {rule_id.split("/")[0] for rule_id in file_rule_ids(tree)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("add", "append"):
            values = node.args[:5]
        elif isinstance(node, ast.Tuple) and node.elts and isinstance(node.elts[0], ast.Name) and \
                node.elts[0].id in ("BLOCKING", "CHECK"):
            values = node.elts
        else:
            continue
        codes.update(value.value for value in values if isinstance(value, ast.Constant) and isinstance(value.value, str)
                     and REVIEW_CODE_PATTERN.match(value.value))
    return codes


SUB_RULE_PATTERN = re.compile(r"\A([A-Z][A-Z0-9_]{2,})/([a-z][a-z0-9-]*)\Z")   # the same as in core.py
SUB_RULE_ID_PATTERN = re.compile(r"\A[a-z][a-z0-9]*(?:-[a-z0-9]+)*\Z")
MAXIMUM_SUB_RULE_WORDS = 4
# The ways to write a form differently (ci/unit/review_forms/<code>.py): each has a form, or AXES[id][axis] = "n/a: reason"
REVIEW_FORM_AXES = ("naming", "receiver", "arguments", "iteration", "binding", "strings", "wrapping", "async",
                    "py2", "js")


def string_value(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def literal_code_of(call):
    """The literal code of a finding among the first 5 arguments of add()."""
    return next((string_value(value) for value in call.args[:5]
                 if string_value(value) and REVIEW_CODE_PATTERN.match(string_value(value))), None)


def sub_rules_by_form(tree):
    """SUB_RULES_BY_FORM of the package: code -> the set of its kinds (the values of the dictionary)."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "SUB_RULES_BY_FORM"
                                                for target in node.targets) and isinstance(node.value, ast.Dict):
            result = {}
            for key, value in zip(node.value.keys, node.value.values):
                if string_value(key) and isinstance(value, ast.Dict):
                    result[string_value(key)] = {string_value(item) for item in value.values if string_value(item)}
            return result
    return {}


def named_set_strings(tree, name):
    """The strings of the set NAME = {...} of a module."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name
                                                for target in node.targets) and isinstance(node.value, ast.Set):
            return {string_value(item) for item in node.value.elts if string_value(item)}
    return set()


def review_finding_sub_rules(source, by_form=None):
    """The kinds a module prints: (set of "CODE/kind", codes of add() without sub_rule, problems of writing). They come from
    the literal sub_rule="..." in add(), from sub_rule_of("CODE", ...) (all values of SUB_RULES_BY_FORM for this code) and from the
    strings "CODE/kind" in patterns (BLOCKING or CHECK, ...). by_form is SUB_RULES_BY_FORM when it is in another file (core.py);
    None: in this one."""
    tree = ast.parse(source)
    by_form = sub_rules_by_form(tree) if by_form is None else by_form
    used, codes_without, problems = file_rule_ids(tree), set(), []
    for node in ast.walk(tree):
        if isinstance(node, ast.Tuple) and node.elts and isinstance(node.elts[0], ast.Name) and \
                node.elts[0].id in ("BLOCKING", "CHECK"):
            used.update(value for value in map(string_value, node.elts) if value and SUB_RULE_PATTERN.match(value))
            continue
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add"):
            continue
        code = literal_code_of(node)
        keyword = next((item for item in node.keywords if item.arg == "sub_rule"), None)
        if keyword is None:
            if code:
                codes_without.add((code, node.lineno))
            continue
        value = keyword.value
        if string_value(value) is not None:
            if string_value(value) and code:
                used.add("{}/{}".format(code, string_value(value)))
            elif string_value(value):
                problems.append('line {}: sub_rule="{}" without a literal code in add()'.format(node.lineno, string_value(value)))
            elif code:
                codes_without.add((code, node.lineno))
        elif isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "sub_rule_of" \
                and value.args and string_value(value.args[0]):
            form_code = string_value(value.args[0])
            if code and form_code != code:
                problems.append("line {}: sub_rule_of(\"{}\", ...) in add() of the code {}".format(node.lineno, form_code, code))
            if form_code not in by_form:
                problems.append("line {}: sub_rule_of(\"{}\", ...), but SUB_RULES_BY_FORM has no {}".format(
                    node.lineno, form_code, form_code))
            used.update("{}/{}".format(form_code, sub_rule) for sub_rule in by_form.get(form_code, ()))
        elif not (isinstance(value, ast.Name) and value.id == "sub_rule"):   # a wrapper hands on its parameter sub_rule
            problems.append('line {}: sub_rule is neither a literal nor sub_rule_of("CODE", ...)'.format(node.lineno))
    return used, codes_without, problems


def review_form_problems(root, rule_ids_by_code):
    """Each kind has Form(rule_id, axis, FLAGGED, ...) and Form(..., NOT_FLAGGED, ...) in ci/unit/review_forms/<code>.py, and for
    each axis of REVIEW_FORM_AXES a form (axis_variant "<axis>: <variant>") or AXES[rule_id][axis] = "n/a: reason"."""
    problems = []
    for code, rule_ids in sorted(rule_ids_by_code.items()):
        forms_file = root / "ci" / "unit" / "review_forms" / "{}.py".format(code.lower())
        if not forms_file.is_file():
            problems.append("{} is missing: forms FLAGGED and NOT_FLAGGED of the kinds {}".format(
                relative_path(root, forms_file), ", ".join(sorted(rule_ids))))
            continue
        try:
            tree = ast.parse(read_text(forms_file))
        except SyntaxError as error:
            problems.append("{}: cannot be read: {}".format(relative_path(root, forms_file), error))
            continue
        kinds, axes = {}, {}
        tables = {target.id: node.value for node in tree.body if isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict)
                  for target in node.targets if isinstance(target, ast.Name)}   # AXES[...] = the name of a table of the module
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Form" and \
                    len(node.args) >= 3 and string_value(node.args[0]) and isinstance(node.args[2], ast.Name):
                rule_id = string_value(node.args[0])
                kinds.setdefault(rule_id, set()).add(node.args[2].id)
                axis = (string_value(node.args[1]) or "").split(":")[0].strip()
                axes.setdefault(rule_id, set()).add(axis)
            elif isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "AXES"
                                                      for target in node.targets) and isinstance(node.value, ast.Dict):
                for key, value in zip(node.value.keys, node.value.values):
                    value = tables.get(value.id) if isinstance(value, ast.Name) else value
                    if string_value(key) and isinstance(value, ast.Dict):
                        axes.setdefault(string_value(key), set()).update(
                            string_value(axis) for axis, reason in zip(value.keys, value.values)
                            if string_value(axis) and (string_value(reason) or "").startswith("n/a:"))
        for rule_id in sorted(rule_ids):
            missing_kinds = {"FLAGGED", "NOT_FLAGGED"} - kinds.get(rule_id, set())
            if missing_kinds:
                problems.append("{}: {} has no forms {}".format(relative_path(root, forms_file), rule_id,
                                                              ", ".join(sorted(missing_kinds))))
            missing_axes = [axis for axis in REVIEW_FORM_AXES if axis not in axes.get(rule_id, set())]
            if missing_axes:
                problems.append('{}: {} says nothing about the axes {} (a form, or AXES["{}"]["<axis>"] = "n/a: reason")'.format(
                    relative_path(root, forms_file), rule_id, ", ".join(missing_axes), rule_id))
    return problems


# The findings about scripts come from this module: its codes and kinds are in the catalogue too
SCRIPT_STANDARD_MODULE = "standards/script_standard.py"
RULES_CATALOG = "data/review-rules-catalog.json"
OPS_RULES = "data/ops-rules.json"   # rules that are neither in the pages nor in the count of README; their codes, kinds and numbers are taken


def review_check_sources(root):
    """[(file, text)] of the modules of the package, without the module of the script standard: it has its own table of kinds."""
    folder = package_source.package_folder(root)
    return [(module, module.read_text(encoding="utf-8")) for module in sorted(folder.rglob("*.py"))
            if module != folder / SCRIPT_STANDARD_MODULE]


def script_standard_source(root):
    """The text of the checks of scripts; empty when there is no such file."""
    module = package_source.package_folder(root) / SCRIPT_STANDARD_MODULE
    return module.read_text(encoding="utf-8") if module.is_file() else ""


def review_checks_source(root):
    """The texts of the modules as one text: it does not matter in which of them a table or a set of codes is."""
    return "\n".join(source for _, source in review_check_sources(root))


CODE_NUMBER_PATTERN = re.compile(r"\ARVC\d{3}\Z")


def check_code_numbers(catalog_path, catalog):
    """The number of a code stands in `# noqa` of other projects: each code has one, and it is never used twice."""
    seen = {}
    for item in catalog:
        number = item.get("number", "")
        if not CODE_NUMBER_PATTERN.match(number):
            add_violation("{}: {}: no number (number: RVC and three digits, the next free one; never change one that is used)".format(catalog_path, item["code"]))
        elif number in seen:
            add_violation("{}: two codes have the number {}: {} and {}".format(catalog_path, number, seen[number], item["code"]))
        seen[number] = item["code"]


def check_review_sub_rules(root, catalog):
    """Each kind the checks print is in the catalogue and the other way round; a code with kinds has no add() without sub_rule; the id
    of a kind is right (up to 4 words, not repeated, no field security); CHECK_ONLY_CODES names only kinds of the catalogue; each kind has
    its forms. The kinds are looked for in all modules of the package, the script standard too: the findings are in one report."""
    folder = package_source.package_folder(root)
    catalog_path = relative_path(root, folder / RULES_CATALOG)
    script_path = relative_path(root, folder)
    standard_path = relative_path(root, folder / SCRIPT_STANDARD_MODULE)
    catalog_rule_ids = {}
    for item in catalog:
        sub_rules = item.get("sub_rules")
        if sub_rules is None:
            continue
        if not isinstance(sub_rules, list) or not sub_rules:
            add_violation("{}: {}: sub_rules is a list with at least one kind".format(catalog_path, item["code"]))
            continue
        ids = []
        for sub_rule in sub_rules:
            sub_rule_id = sub_rule.get("id", "") if isinstance(sub_rule, dict) else ""
            if not (isinstance(sub_rule_id, str) and SUB_RULE_ID_PATTERN.match(sub_rule_id)) or \
                    len(sub_rule_id.split("-")) > MAXIMUM_SUB_RULE_WORDS:
                add_violation("{}: {}: wrong id of a kind {!r}: words in small letters with - between them, up to {} words".format(
                    catalog_path, item["code"], sub_rule_id, MAXIMUM_SUB_RULE_WORDS))
                continue
            if sub_rule_id in ids:
                add_violation("{}: {}: the kind {} is there twice".format(catalog_path, item["code"], sub_rule_id))
            if "security" in sub_rule:
                add_violation("{}: {}/{}: a kind has no field security, the code decides about it".format(
                    catalog_path, item["code"], sub_rule_id))
            missing_fields = [field for field in ("what_en", "what_ru", "example", "fix_en") if not sub_rule.get(field)]
            if missing_fields:
                add_violation("{}: {}/{}: these fields are missing: {}".format(catalog_path, item["code"], sub_rule_id,
                                                                ", ".join(missing_fields)))
            if sub_rule.get("severity", "CHECK") not in ("BLOCKING", "CHECK") or sub_rule.get("severity") == item.get("severity"):
                add_violation("{}: {}/{}: severity of a kind is BLOCKING or CHECK, and only when it is not the one of the code".format(
                    catalog_path, item["code"], sub_rule_id))
            ids.append(sub_rule_id)
        catalog_rule_ids[item["code"]] = {"{}/{}".format(item["code"], sub_rule_id) for sub_rule_id in ids}
    all_catalog_ids = set().union(*catalog_rule_ids.values()) if catalog_rule_ids else set()
    used = set()
    tree = ast.parse(review_checks_source(root))
    by_form = sub_rules_by_form(tree)
    sources = [(relative_path(root, script), source, by_form) for script, source in review_check_sources(root)]
    sources.append((standard_path, script_standard_source(root), None))
    for path, path_source, forms in sources:
        path_used, codes_without, problems = review_finding_sub_rules(path_source, forms)
        used |= path_used
        for problem in problems:
            add_violation("{}: {}".format(path, problem))
        for code, line_number in sorted(codes_without):
            if code in catalog_rule_ids:
                add_violation("{}: line {}: add() of the code {} without sub_rule, but this code has kinds"
                              .format(path, line_number, code))
    for rule_id in sorted(used - all_catalog_ids):
        add_violation("{}: prints the kind {}, and {} does not have it".format(script_path, rule_id, catalog_path))
    for rule_id in sorted(all_catalog_ids - used):
        add_violation("{}: no check prints the kind {}: remove it or add sub_rule=".format(
            catalog_path, rule_id))
    for rule_id in sorted(value for value in named_set_strings(tree, "CHECK_ONLY_CODES")
                          if SUB_RULE_PATTERN.match(value) and value not in all_catalog_ids):
        add_violation("{}: CHECK_ONLY_CODES: the catalogue has no kind {}".format(script_path, rule_id))
    for problem in review_form_problems(root, catalog_rule_ids):
        add_violation(problem)


def default_off_problem(rule_id, entry, security_codes, may_be_off):
    """What is wrong with the field default_off of a code or a kind; empty: nothing. security_codes are the codes about security,
    may_be_off those of them (a code or CODE/kind) that a person allowed to be off."""
    if rule_id.split("/")[0] in security_codes and not {rule_id, rule_id.split("/")[0]} & may_be_off:
        return "{}: a code about security must not be off by default (noise is no reason to switch such a check off)".format(rule_id)
    if not (isinstance(entry, dict) and set(entry) == {"noise", "reason_en"}
            and all(isinstance(value, str) and value.strip() for value in entry.values())):
        return '{}: default_off is {{"noise": "<the measurement, for example 14 of 34 right>", "reason_en": "<one line>"}}'.format(rule_id)
    return ""


def hidden_by_code(catalog):
    """Kinds with a measurement of their own ("measured") and no default_off of their own that the entry of their code switches off."""
    return ["{}/{}".format(item["code"], sub_rule["id"]) for item in catalog if "default_off" in item
            for sub_rule in item.get("sub_rules") or () if isinstance(sub_rule, dict) and "measured" in sub_rule and "default_off" not in sub_rule]


def levels_in_checks(source):
    """{"CODE/kind": {"BLOCKING", "CHECK"}}: the levels written as names in add() calls whose code and kind are literals too."""
    levels = {}
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add" and node.args):
            continue
        code, level = literal_code_of(node), getattr(node.args[0], "id", "")
        kind = next((string_value(item.value) for item in node.keywords if item.arg == "sub_rule"), None)
        if code and kind and level in ("BLOCKING", "CHECK"):
            levels.setdefault("{}/{}".format(code, kind), set()).add(level)
    return levels


LOWERED_IN_THE_REPORT = {"HTTP_WITHOUT_TIMEOUT/silenced-call"}   # its line always has a noqa without a reason: the report makes such a finding CHECK


def check_levels(catalog_path, catalog, sources):
    """The level of a kind in the catalogue is the one its check prints: the pages and --explain show the catalogue. CHECK_ONLY_CODES
    turns BLOCKING into CHECK later, so these kinds are left out."""
    lowered, printed = set(LOWERED_IN_THE_REPORT), {}
    for source in sources:
        lowered |= named_set_strings(ast.parse(source), "CHECK_ONLY_CODES")
        for rule_id, levels in levels_in_checks(source).items():
            printed.setdefault(rule_id, set()).update(levels)
    for item in catalog:
        for sub_rule in item.get("sub_rules") or ():
            rule_id = "{}/{}".format(item["code"], sub_rule.get("id", ""))
            level = sub_rule.get("severity", item.get("severity"))
            if not {item["code"], rule_id} & lowered and level not in printed.get(rule_id, {level}):
                add_violation("{}: {}: the check prints {}, the catalogue says {}: give this kind its own severity".format(
                    catalog_path, rule_id, ", ".join(printed[rule_id]), level))


def check_default_off(catalog_path, catalog, source):
    """default_off in the catalogue has a measurement and a reason; a code of SECURITY_CODES has it only when
    SECURITY_CODES_MAY_BE_OFF names it: a person decided that."""
    tree = ast.parse(source)
    security_codes, may_be_off = named_set_strings(tree, "SECURITY_CODES"), named_set_strings(tree, "SECURITY_CODES_MAY_BE_OFF")
    for item in catalog:
        entries = [(item["code"], item["default_off"])] if "default_off" in item else []
        entries += [("{}/{}".format(item["code"], sub_rule.get("id", "")), sub_rule["default_off"])
                    for sub_rule in item.get("sub_rules") or () if isinstance(sub_rule, dict) and "default_off" in sub_rule]
        for rule_id, entry in entries:
            problem = default_off_problem(rule_id, entry, security_codes, may_be_off)
            if problem:
                add_violation("{}: {}".format(catalog_path, problem))
    for rule_id in hidden_by_code(catalog):
        add_violation("{}: {}: this kind has a measurement (measured), and default_off of its code switches it off: give default_off to the kinds "
                      "without a measurement and take it from the code, or give this kind its own default_off".format(catalog_path, rule_id))


def ops_rules(root):
    """The rules of OPS_RULES as a list; empty when there is no such file."""
    file = package_source.package_folder(root) / OPS_RULES
    return [rule for group in json.loads(file.read_text(encoding="utf-8"))["rules"].values() for rule in group] if file.is_file() else []


def check_review_rules(root, are_docs_updated=False):
    """The catalogue of rules: it has each code the checks print and no other one, and the pages about the rules are made from it."""
    catalog_file = package_source.package_folder(root) / RULES_CATALOG
    shown = relative_path(root, catalog_file)
    try:
        listed = json.loads(catalog_file.read_text(encoding="utf-8"))
        catalog = listed + ops_rules(root)
        catalog_codes = {item["code"] for item in catalog}
    except (OSError, ValueError, KeyError, TypeError) as error:
        add_violation("{}: the catalogue of rules cannot be read: {}".format(shown, error))
        return
    source = review_checks_source(root)
    source_codes = set().union(*(review_finding_codes(text) for _, text in review_check_sources(root)),
                               review_finding_codes(script_standard_source(root)))
    check_code_numbers(shown, catalog)
    check_review_sub_rules(root, catalog)
    check_default_off(shown, catalog, source)
    check_levels(shown, catalog, [text for _, text in review_check_sources(root)] + [script_standard_source(root)])
    missing = sorted(source_codes - catalog_codes)
    if missing:
        add_violation("{}: the codes {} are missing: describe them (code, number, area, severity, analog, linter_misses, what_en, "
                      "what_ru, why_en, fix_en, example, notes)".format(shown, ", ".join(missing)))
    extra = sorted(catalog_codes - source_codes - {"ENDPOINT_TESTS"})
    if extra:
        add_violation("{}: no check prints the codes {} any more: remove them from the catalogue".format(shown, ", ".join(extra)))
    check_rules_pages(root, are_docs_updated)
    for problem in check_docs.problems(root, len(listed)):
        add_violation(problem)


def check_rules_pages(root, are_docs_updated):
    """docs/rules*.md: each rule is explained in both languages, its number and state are those of the catalogue."""
    try:
        if are_docs_updated:
            rules_guide.write_pages(root)
            return
        expected = rules_guide.pages(root)
    except (OSError, ValueError) as error:
        add_violation("{}: {}".format(rules_guide.TEXTS.as_posix(), error))
        return
    for path, text in expected.items():
        if not (root / path).is_file() or read_text(root / path) != text:
            add_violation("{} is older than the catalogue or the texts: python ci/check_package.py --update-docs".format(path))


def check_hooks_path(root):
    """A warning, no violation: core.hooksPath of the clone is set and does not lead to its own .githooks (a full path into another
    clone or into a folder that does not exist: the hooks of git do not run, and git says nothing). Not set, or not git: empty."""
    result = run_command(["git", "config", "--local", "--get", "core.hooksPath"], root, GIT_TIMEOUT_SECONDS)
    if result is None or result[0] != 0 or not result[1].strip():
        return ""
    value = result[1].strip()
    target = Path(value) if Path(value).is_absolute() else root / value
    try:
        same = target.resolve() == (root / ".githooks").resolve()
    except OSError:
        same = False
    if same and value == ".githooks":
        return ""
    why = "no such folder" if not target.is_dir() else ("another clone" if not same else "a full path")
    return ("warning: core.hooksPath = {} ({}): the git hooks of this clone do not run, or those of another one do. "
            "Repair: git config core.hooksPath .githooks".format(value, why))


PACKAGE_REL = ("src", "pyproject.toml")   # what a user installs
PACKAGE_VERSION_PATTERN = re.compile(r'^__version__ = "([\d.]+)"', re.MULTILINE)


def package_version(text):
    """The version of the package as numbers: (1, 10, 0) is more than (1, 9, 0); without the line __version__: empty."""
    found = PACKAGE_VERSION_PATTERN.search(text)
    return tuple(map(int, found.group(1).split("."))) if found else ()


def check_package_version(root, base_commit):
    """The line __version__ is there; with a base: a changed package has a higher version, without it nobody gets
    the change."""
    version_file = package_source.package_folder(root) / "__init__.py"
    if not version_file.is_file():
        return
    shown = relative_path(root, version_file)
    version = package_version(version_file.read_text(encoding="utf-8"))
    if not version:
        add_violation('{}: the line __version__ = "X.Y.Z" is missing'.format(shown))
        return
    if not base_commit:
        return
    changed = run_command(["git", "diff", "--name-only", base_commit, "--", *PACKAGE_REL], root, GIT_TIMEOUT_SECONDS)
    old = run_command(["git", "show", "{}:./{}".format(base_commit, shown)], root, GIT_TIMEOUT_SECONDS)
    if not changed or changed[0] != 0 or not changed[1].strip() or not old or old[0] != 0:   # the base does not have the package yet
        return
    if version <= package_version(old[1]):
        add_violation("{}: the package has changed, and __version__ is not higher: raise it".format(shown))


DEPENDENCY_LISTS = re.compile(r"^dependencies = \[$.*?^\]|^\[project\.optional-dependencies\]$.*?(?=^\[|\Z)", re.MULTILINE | re.DOTALL)
QUOTED = re.compile(r"""(["'])((?:(?!\1).)+)\1""")   # "x==1; python_version < '3.11'" is one text
DEVELOPMENT_LISTS = re.compile(r"^\[dependency-groups\]$.*?(?=^\[|\Z)", re.MULTILINE | re.DOTALL)


def check_test_dependencies(root):
    """What only the tests need ([dependency-groups]) is no dependency of the package: everybody would get it."""
    project = root / "pyproject.toml"
    if not project.is_file():
        return
    text = "\n".join(line for line in project.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#"))
    needed, tests = (dict.fromkeys(name_of_requirement(item) for part in pattern.findall(text) for _quote, item in QUOTED.findall(part))
                     for pattern in (DEPENDENCY_LISTS, DEVELOPMENT_LISTS))
    for name in tests:
        if name in needed:
            add_violation("pyproject.toml: only the tests need {} ([dependency-groups]), take it out of the dependencies of the package".format(name))


def name_of_requirement(text):
    found = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", text)
    return re.sub(r"[-_.]+", "-", found.group(1)).lower() if found else ""


def main():
    if hasattr(sys.stdout, "reconfigure") and not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")   # a program reads the output (a git hook): bytes in UTF-8
    parser = argparse.ArgumentParser(description="Checks of the repository before a pull request")
    parser.add_argument("--base", default="", help="a commit to compare the version of the package with, for example origin/main")
    parser.add_argument("--root", default="", help="the root of the repository (default: the clone with this script)")
    parser.add_argument("--update-docs", action="store_true", help="write docs/rules*.md from the catalogue and ci/rules_about.txt")
    arguments = parser.parse_args()
    root = Path(arguments.root).resolve() if arguments.root else Path(__file__).resolve().parent.parent
    if not package_source.package_folder(root).is_dir():
        print("check-package: no package in {}".format(root))
        return 1
    skipped_note = "" if check_hook_python(root) else "the syntax was not checked: Python 3.10 or newer is needed"
    check_unreachable_code(root)
    check_repeated_definitions(root)
    check_review_rules(root, arguments.update_docs)
    check_package_version(root, arguments.base.strip())
    check_test_dependencies(root)
    if violations:
        print("\n".join(violations))
    else:
        print("check-package: ok")
    for note in (skipped_note, check_hooks_path(root)):
        if note:
            print("check-package: " + note)
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
