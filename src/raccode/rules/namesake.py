"""New definitions whose name stands elsewhere in the project, and no place of them means the definition (UNUSED_NEW_CODE).

A search for the name says "used" in two cases where nothing is: the project calls another definition of the same name; or it only imports the name,
lists it in __all__ or speaks of it in a comment. Here each place is asked whom it means, by the imports and definitions of the file it stands in. A place
that cannot be told counts as a use. Methods are not asked about: an object of an unknown class calls the methods of all classes that have the name, and
such a name is most often their common interface."""
import re
import textwrap

from raccode.clones import unused as unused_copies
from raccode.core import MIGRATION_FILE_PATTERN, finding_rule_id, is_silent_rule, join_in_folders, read_text
from raccode.facts import expect_name_uses, name_uses
from raccode.index import parsed_repository_file
from raccode.surely_unused import MAYBE_LIBRARY, NO_IMPORTER, are_names_read_at_run_time, definition_named, is_read_by_code, may_be_called_from_outside
from raccode.syntax import ast, code_of_comment

NAMESAKE, ONLY_IMPORTED = "namesake", "imported"   # the forms, see SUB_RULES_BY_FORM
PARTS_OF_UNUSED = {"UNUSED_NEW_CODE/unused-namesake": ("UNUSED_NEW_CODE/unused-namesake", "UNUSED_NEW_CODE/unused-namesake-hint")}   # the name in the Note: what is not looked for
LISTED_PATTERN = r"^__all__\b[^\n]*[\[(][^\])]*[\"']{}[\"']"
READ_IN_COMMENT_PATTERN = r"#\s*type:.*\b{0}\b|^\s*(>>>|\.\.\.)\s.*\b{0}\b"   # a type comment, an example that is run as a test
TAKES_ALL_OF_PROGRAM_PATTERN = re.compile(r"\bFire\(\s*\)|\bimport\s+__main__\b")
ASKS_ANY_NAME_PATTERN = re.compile(r"(?<![.\w])(?<!def )(eval|exec)\(|\b(locals|dir)\(\)|\bFire\(\s*\)|\bimport\s+__main__\b|\b(pickle|dill|joblib)\.loads?\(|\bembed\(")
LOADED_AS_TEXT_PATTERN = r"\b(sys\.modules\[|(import_module|__import__|run_module)\()\s*[\"']([\w.]*\.)?{}[\"']"
PACKAGE_LEFT_OPEN_PATTERN = r"[\"'](?:[^\"'\n]*[.}}])?{}\.(\w*)(?:\{{|%|[\"']\s*[+%])"   # "app." + part, f"app.{{part}}"
HANDLER_NAMES = {"handler", "lambda_handler"}   # a cloud calls it by the path of the file, and each program has its own
READ_BY_HOST_PATTERN = re.compile(r"(^|/)(lambda_function|function_app|handler)\.py$|(^|/)fabfile/")
REVISION_PATH_PATTERN = re.compile(r"(^|/)(migrations|alembic|versions)/")
LINES_OF_A_STATEMENT = 12   # of a commented one written over several lines
READ_WITH_NEIGHBOURS = 20   # places of a name; behind them a comment is read by its own line
SWITCHED_OFF_PATTERN = re.compile(r"(?:new )?(?:function|class) (\w+) is used nowhere, only commented-out code names it \((.*?)\)\.", re.DOTALL)
WHEN_SWITCHED_OFF = "if it was switched off on purpose, keep it with a word on when it comes back, else delete it"
KEPT_BY_ITS_WORDS = re.compile(r"(?i)\bplaceholders?\b|\bproof[- ]of[- ]concept\b|\bpoc\b|\bstubs?\b|\bnot yet\b|\bfuture (?:use|integration|version)|\bfor (?:the )?future\b|\bextension points?\b|"
                               r"\bdeprecated\b|\bbackwards?[- ]compat|\bkept (?:for|only|so|because)\b")
TOLD_AS_REMOVED = {"system_check_removed_details", "system_check_deprecated_details"}   # Django: a field without a use, its old migrations import it
DEFINED_PATTERN = re.compile(r"\s*(?:async\s+def|def|class)\s+(\w+)")


def meant_by_nobody(candidates):
    """{(file, line, name): (form, what the places with the name are, the advice)} of the functions and classes (file, line, name, kind) that no code uses."""
    candidates = [candidate for candidate in candidates if candidate[3] in ("function", "class") and not MIGRATION_FILE_PATTERN.search(candidate[0]) and not REVISION_PATH_PATTERN.search(candidate[0])]
    expect_name_uses(sorted({name for _file, _line, name, _kind in candidates}))
    found = {}
    for file_path, line, name, _kind in candidates:
        others = other_definitions(name, file_path, line)
        if others and is_silent_rule(*PARTS_OF_UNUSED["UNUSED_NEW_CODE/unused-namesake"]):
            continue   # off by default: nothing is read for what would be hidden
        if name in unused_copies.words_of_new_files() or name in HANDLER_NAMES or not is_meant_by_nobody(file_path, line, name, bool(others)):
            continue
        used = next((other for other in others if is_read_by_code(*other)), None)   # a name many define and nobody reads is a convention: somebody asks each of them for it
        if used is not None:
            found[file_path, line, name] = NAMESAKE, "the project uses {}:{} under this name".format(*used), "delete it and its imports, or use it where the task needs it"
        elif not others:
            found[file_path, line, name] = ONLY_IMPORTED, *told_of_places(file_path, line, name)
    return found


def told_of_places(file_path, line, name):
    """(what stands at the places of a name no code uses, the advice). The strongest place speaks for all: an import, then __all__, then code in a comment, then words."""
    own = definition_named(parsed_repository_file(file_path), line, name)
    places = sorted((use[:2] for use in name_uses(name) if use[0] != file_path or not line <= use[1] <= getattr(own, "end_lineno", line)), key=lambda place: (place[0] == file_path, *place))
    in_code = [place for place in places if place[0].endswith(".py")]   # a guide can name it too
    lines = {path: lines_with(parsed_repository_file(path), name) for path in {place[0] for place in in_code}}
    for kind, told, advice in (("import", "{}:{} only imports it", "delete it and its imports, or use it where the task needs it"),
                               ("list", "{}:{} only lists it in __all__", "delete it and its place in the list, or use it where the task needs it")):
        place = next((place for place in in_code if place[1] in lines[place[0]][kind]), None)
        if place is not None:
            return told.format(*place), advice
    texts = {path: (read_text(path) or "").split("\n") for path in lines}
    commented = [place for place in in_code if place[1] not in lines[place[0]]["text"]]
    place = next((place for number, place in enumerate(commented) if is_in_code_of_comment(texts[place[0]], place[1], name, number < READ_WITH_NEIGHBOURS)), None)
    if place is not None:
        return "only commented-out code names it ({}:{})".format(*place), WHEN_SWITCHED_OFF
    path, number = (in_code or places or [(file_path, line)])[0]
    return "{}:{} only speaks of it{}".format(path, number, " in a comment or a docstring" if path.endswith(".py") else ""), "delete it and those words, or use it where the task needs it"


def lines_with(syntax_tree, name):
    """The lines of a file where an import takes the name, where __all__ lists it, and those inside of texts."""
    lines = {"import": set(), "list": set(), "text": set()}
    for node in ast.walk(syntax_tree):
        if isinstance(node, ast.ImportFrom) and any(alias.name == name for alias in node.names):
            lines["import"].update(range(node.lineno, node.end_lineno + 1))
        elif isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)) and any(getattr(target, "id", "") == "__all__" for target in getattr(node, "targets", [getattr(node, "target", None)])):
            lines["list"].update(item.lineno for item in ast.walk(node) if isinstance(item, ast.Constant) and item.value == name)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            lines["text"].update(range(node.lineno, node.end_lineno + 1))
    return lines


def is_in_code_of_comment(lines, line, name, with_neighbours):
    """# path("desk/", Desk.as_view()), also as one line of a statement over several: # from app.views import (  #     Desk,  # )"""
    first = last = line - 1
    if not lines[first].lstrip().startswith("#"):
        return False   # words behind a statement
    text = lines[first].strip().lstrip("#").strip()
    if is_code_with(text, name) or is_part_of_code(text, name):
        return True
    if not with_neighbours:
        return False
    while first and line - 1 - first < LINES_OF_A_STATEMENT and lines[first - 1].lstrip().startswith("#"):
        first -= 1
    while last + 1 < len(lines) and last - line + 1 < LINES_OF_A_STATEMENT and lines[last + 1].lstrip().startswith("#"):
        last += 1
    block, at = [re.sub(r"^\s*#+", "", text) for text in lines[first:last + 1]], line - 1 - first
    return any(is_code_with(textwrap.dedent("\n".join(block[start:end])), name) for start in range(at + 1) for end in range(at + 1, len(block) + 1))


def is_part_of_code(text, name):
    """One line of a list, a call, an import or a dict whose other lines are gone: path("desk/", Desk.as_view()),   Desk,   "desk": Desk"""
    text = text.strip()
    return text.endswith(",") and is_code_with("told({})".format(text), name) or text[:1] in "\"'" and is_code_with("told({{{}}})".format(text), name)


def is_code_with(text, name):
    if re.search(r"\b{}\b".format(re.escape(name)), text) is None:
        return False
    is_decorator = text.lstrip().startswith("@") and "\n" not in text.strip()
    tree = code_of_comment(text.rstrip() + "\ndef told(): pass" if is_decorator else text)
    return tree is not None and not is_sentence(tree) and any(name in (getattr(node, "id", ""), getattr(node, "attr", ""), getattr(node, "name", "")) for node in ast.walk(tree))


def is_sentence(tree):
    """ "with prices:" over a list of words: code opens what it calls or a field, a sentence begins with a bare name."""
    return isinstance(tree.body[0], ast.With) and all(isinstance(item.context_expr, ast.Name) and item.optional_vars is None for item in tree.body[0].items)


def join_switched_off(findings, is_whole, command):
    """What only commented-out code names was mostly switched off as a whole: one decision, so one line for a top folder. command: how to list them one by one."""
    join_in_folders(findings, is_whole, lambda finding: finding_rule_id(finding) if finding_rule_id(finding) == "UNUSED_NEW_CODE/unused-only-imported" and SWITCHED_OFF_PATTERN.match(finding[4]) else "",
                    lambda _kind, folder, found: ("{} new functions and classes{} are used nowhere, only commented-out code names them: {}.".format(
                        len(found), " of {}/".format(folder) if folder else "", ", ".join("{1} ({0[1]}:{0[2]}, named at {2})".format(finding, *SWITCHED_OFF_PATTERN.match(finding[4]).groups()) for finding in found)),
                        WHEN_SWITCHED_OFF.replace("it was", "they were").replace("keep it", "keep them").replace("it comes", "they come").replace("delete it", "delete them") + "; one by one: " + command))


def other_definitions(name, file_path, line):
    """[(file, line, name, whether it is a method)]"""
    return [(path, number, name, text[:1].isspace()) for path, number, text in name_uses(name) if (path, number) != (file_path, line) and path.endswith(".py")
            and (match := DEFINED_PATTERN.match(text)) is not None and match[1] == name]


def is_meant_by_nobody(file_path, line, name, has_namesake):
    try:
        return not is_read_by_code(file_path, line, name) and not may_be_called_from_outside(file_path, line, name, False) and not unused_copies.is_any_name_asked_of(file_path) \
            and not TAKES_ALL_OF_PROGRAM_PATTERN.search(read_text(file_path) or "") and not is_loaded_by_name(file_path) and not is_handed_on(file_path, name, has_namesake)
    except unused_copies.CannotTellError:
        return False


def is_handed_on(file_path, name, has_namesake):
    """Who imports the name may give it to others: under a star, by a name made at run time, to a tool that reads the file. With a namesake about, an import
    that may lead to this module is enough: which of the two its own importers get cannot be told."""
    if any(re.search(READ_IN_COMMENT_PATTERN.format(re.escape(name)), text) for _path, _line, text in name_uses(name)):
        return True
    own = names_of_module(file_path)
    if has_namesake and unused_copies.files_with(r"^\s*from\s+[\w.]*\b({})\s+import\s+\*|^\s*from\s+\.+\s+import\s+\*".format("|".join(map(re.escape, own))), "*.py"):
        return True
    for path in sorted({use[0] for use in name_uses(name) if use[0].endswith(".py") and use[0] != file_path}):
        sources = [node for node in ast.walk(parsed_repository_file(path)) if isinstance(node, ast.ImportFrom) and any(alias.name == name for alias in node.names)]
        if not sources:
            continue
        if has_namesake and any((node.module or "").rpartition(".")[2] in {"", *own} for node in sources):
            return True
        if unused_copies.READ_BY_A_TOOL_PATTERN.search(path) or READ_BY_HOST_PATTERN.search(path) or is_asked_for_names(path) \
                or is_loaded_by_name(path) or is_only_for_others(path) or is_taken_under_star(path) or is_in_class_body(path, name):
            return True
    return False


def is_loaded_by_name(path):
    """sys.modules["app.desk"], import_module(f"app.{part}"): what is asked of the module afterwards cannot be read here. A loader that says neither the
    module nor its package is no reason: such a one stands in many projects. import_module(f"app.{part}").run reads one name, and that is found."""
    folder, _, file_name = path.rpartition("/")
    if file_name == "__init__.py":
        folder, _, file_name = folder.rpartition("/")
    module, package = file_name.removesuffix(".py"), folder.rpartition("/")[2]
    if unused_copies.files_with(LOADED_AS_TEXT_PATTERN.format(re.escape(module)), "*.py"):
        return True
    begun = re.compile(PACKAGE_LEFT_OPEN_PATTERN.format(re.escape(package)))
    return bool(package) and any(module.startswith(rest) for other in unused_copies.files_with(unused_copies.LOADS_MODULES, "*.py")
                                 if re.search(unused_copies.ASKS_FOR_ANY_NAME, read_text(other) or "") for rest in begun.findall(read_text(other) or ""))


def is_only_for_others(path):
    """A file of nothing but imports is there for those who read it: a host, a tool. An __init__.py is the common way to list a package and says nothing."""
    body = parsed_repository_file(path).body
    return not path.endswith("__init__.py") and all(isinstance(node, (ast.Import, ast.ImportFrom)) or isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) for node in body)


def is_taken_under_star(path):
    module = names_of_module(path)[-1:]
    return bool(module) and bool(unused_copies.files_with(r"^\s*from\s+[\w.]*\b{}\s+import\s+\*".format(re.escape(module[0])), "*.py"))


def is_in_class_body(path, name):
    """class Desk: from app.prices import total; the heirs call self.total()."""
    return any(isinstance(part, ast.ImportFrom) and any(alias.name == name for alias in part.names)
               for node in ast.walk(parsed_repository_file(path)) if isinstance(node, ast.ClassDef) for part in node.body)


def names_of_module(file_path):
    """prices and the folders above it: any __init__.py on the way can hand the name on."""
    return [part for part in file_path[:-len(".py")].split("/") if part != "__init__"]


def is_asked_for_names(path):
    """globals()[kind] in the module, getattr(steps, kind) or for part in (steps, orders) elsewhere."""
    text, module = read_text(path) or "", names_of_module(path)[-1:]
    return bool(unused_copies.ASKS_ITSELF_PATTERN.search(text) or ASKS_ANY_NAME_PATTERN.search(text)) or are_names_read_at_run_time(path) or any(
        unused_copies.is_module_handed_on(parsed_repository_file(other), module[0])
        for other in (unused_copies.files_with(r"\bimport\b.*\b{}\b".format(re.escape(module[0])), "*.py") if module else ()) if other != path)


def is_worth_telling(form, file_path, name, doubt):
    """doubt: why somebody outside may use it, "" when nobody can. A list in __all__ and an import in __init__.py are how a library offers its names, so what
    is only imported is told without a doubt alone; a namesake also when the one open question is who installs or loads the module, and it offers no such name."""
    return not doubt or form == NAMESAKE and doubt in (MAYBE_LIBRARY, NO_IMPORTER) and not is_named_by_its_package(file_path, name) and not is_kept_by_its_words(file_path, name)


def is_kept_by_its_words(file_path, name):
    """The text of the module or of the definition says that it waits for something, shows something or stays for old callers."""
    tree = parsed_repository_file(file_path)
    own = [node for node in tree.body if getattr(node, "name", None) == name]
    return any(KEPT_BY_ITS_WORDS.search(ast.get_docstring(node) or "") for node in (tree, *own)) or any(
        isinstance(part, ast.Assign) and any(getattr(target, "id", "") in TOLD_AS_REMOVED for target in part.targets) for node in own for part in node.body)


def is_named_by_its_package(file_path, name):
    return any(path.endswith("/__init__.py") for path, _line, _text in name_uses(name)) \
        or re.search(LISTED_PATTERN.format(re.escape(name)), read_text(file_path) or "", re.MULTILINE) is not None
