"""UNKNOWN_MEMBER/project-import, the other side: the branch takes a module or a name of a module away, and a file it did not touch still imports it.

    from shop.prices import total     # main.py, unchanged; the branch renamed total() in shop/prices.py

The check of names reads changed lines only, so the file that stops with ImportError now is never read by it."""
from raccode.core import CHECK, MIGRATION_FILE_PATTERN, is_silent_rule, is_skipped_path, is_test_file, is_whole_project, read_base_version, sub_rule_of
from raccode.names.api import NameChecks
from raccode.rules.lost_names import python_files_of_branch
from raccode.shared import project_model
from raccode.syntax import ast, parse_python

MOST_ASKED = 200    # files that import from what the branch changed
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def check_lost_imports(changed_lines_by_file, base_commit, findings):
    if is_silent_rule("UNKNOWN_MEMBER/project-import") or not base_commit or is_whole_project(base_commit):
        return
    model = project_model()
    lost = lost_names_of_modules(model, base_commit)
    checks, asked = NameChecks(model, only={"project-import"}) if lost else None, 0
    for file in sorted({file for path in lost for file in model.files_with(import_word(path))}):
        if is_test_file(file) or is_skipped_path(file) or not names_one(model.source(file) or "", lost):
            continue
        asked += 1
        if asked > MOST_ASKED:
            break
        for hit in checks.find(file):
            if hit.sub_rule == "project-import" and not hit.is_of(changed_lines_by_file.get(file, ())) and is_lost(hit.answer, lost):
                findings.add(CHECK, file, hit.line, "UNKNOWN_MEMBER", hit.message + "; this branch took it away", "import it from where it is now, or keep it",
                             sub_rule=sub_rule_of("UNKNOWN_MEMBER", "project-import"))


def import_word(path):
    """The word an import of the module is written with."""
    parts = path[:-3].split("/")
    return parts[-2] if parts[-1] == "__init__" and len(parts) > 1 else parts[-1]


def names_one(source, lost):
    return any(import_word(path) in source and (names is None or any(name in source for name in names)) for path, names in lost.items())


def is_lost(answer, lost):
    if answer.kind == "module":
        return answer.part in lost and lost[answer.part] is None or answer.part[:-3] + "/__init__.py" in lost
    return bool(lost.get(answer.owner)) and any(name in lost[answer.owner] for name in answer.part.split("`, `"))


def lost_names_of_modules(model, base_commit):
    """{file: names its module has no more, None when the file is gone}"""
    found = {}
    for path in python_files_of_branch(base_commit):
        if not path.endswith(".py") or MIGRATION_FILE_PATTERN.search(path) or is_test_file(path) or is_skipped_path(path):
            continue
        before = importable_names(read_base_version(base_commit, path))
        if before is None:
            continue
        if path not in model.files:
            found[path] = None
            continue
        now = importable_names(model.source(path))
        gone = before - now if now is not None else ()
        if gone:
            found[path] = gone
    return found


def importable_names(text):
    """Names an import can ask the module for; None for a text that cannot be read."""
    tree = parse_python(text) if text is not None else None
    if tree is None:
        return None
    names, pending = set(), list(tree.body)
    while pending:
        node = pending.pop()
        if isinstance(node, SCOPES):
            names.add(node.name)
            continue
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.alias):
            names.add((node.asname or node.name).partition(".")[0])
        pending.extend(ast.iter_child_nodes(node))
    return names
