"""A small function that repeats another one whole (a module of clones/api.py).

The search counts what one shared function saves, and a function of five lines saves little. But the same five lines with a
name of their own are one rule written twice. So nothing is counted against them here: the text has to be equal, every
name in it has to mean the same on both sides, and there has to be a place where one function can stand for both. A copy of one to three
statements is true as well, but hardly anybody joins it (a function for both, an import and a call are no less to read): it has a name of its own,
short-copy-hint."""
import ast
import collections
import functools
import os
import posixpath
import re
import sys

from raccode.clones.intent import are_opposite_names
from raccode.clones.literal import Shapes, short_mark
from raccode.clones.meaning import free_names, node_of, places_bound_to_modules, places_of_signature
from raccode.clones.proven import (
    VENDORED_PATTERN, are_one_package_twice, are_plugins, are_sync_and_async, equal_tail, have_one_home,
    is_wanted, modules_in_common, package_folder,
)
from raccode.clones.report import (
    CORE, are_deployed_apart, are_versions, is_example_beside, is_intended_copy, is_marked_deprecated,
)
from raccode.clones.unused import CannotTellError, files_with_word
from raccode.clones.worth import OLD_PATTERN, SAMPLE_PATTERN, is_little_work, is_put_away

MOST_LINES = 10   # a longer one is told by the other sub-rules
NEAR = 8   # equal functions: each is compared with so many before it
LEAST_STEPS = 2   # with one, the body is as short as the call of a shared function that would take its place
STEPS = (ast.BinOp, ast.Compare, ast.BoolOp, ast.IfExp, ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With, ast.AsyncWith, ast.Raise, ast.comprehension,
         ast.Lambda, ast.Subscript)
PLAIN_TYPES = {"int", "float", "bool", "str", "bytes", "Decimal", "date", "datetime", "time", "timedelta"}
PUT_ASIDE_PATTERN = re.compile(r"(^|/)(old|bak)/", re.IGNORECASE)
PARTS_OF_PYTHON = 25   # modules named as those of Python side by side: a copy of Python's own library


def text_of(entry):
    """(mark of the body up to the names of its variables, its lines); None when it cannot be read or does one thing only."""
    tree = CORE.parsed_repository_file(entry.file)
    node = CORE.function_node_at(tree, entry.line, entry.name) if tree is not None else None
    body = CORE.body_without_docstring(node) if node is not None else None
    if not body or len(body) == 1 and isinstance(body[0], ast.Raise) or steps_of(node) < LEAST_STEPS:   # raise NotImplementedError(): nothing is written yet
        return None
    shapes, places = Shapes(node), {}
    statements = [shapes.by_statement[item] for item in body]
    numbers = ",".join(str(places.setdefault(name, len(places))) for name in shapes.names)
    return short_mark("|".join(text for text, _ in statements) + "#" + numbers), CORE.body_line_count(node)


def is_little(entry):
    return is_little_work(CORE.body_without_docstring(node_of(entry)))


def steps_of(function):
    """How much a function decides itself: its calls, tests, loops, operators and what it writes into objects. super().save() and a plain
    return add nothing, and neither does rows.all(), which names no condition; a call with two conditions and a text put together out of two parts
    say two things."""
    count, waiting = 0, list(CORE.body_without_docstring(function))
    while waiting:
        node = waiting.pop()
        if isinstance(node, ast.Call):
            if is_call_of_super(node):
                waiting += [*node.args, *(word.value for word in node.keywords)]
                continue
            is_everything = isinstance(node.func, ast.Attribute) and node.func.attr == "all" and not node.args and not node.keywords
            count += 2 if len(node.keywords) > 1 else not is_everything
        elif isinstance(node, ast.JoinedStr):
            count += 2 if sum(isinstance(part, ast.FormattedValue) for part in node.values) > 1 else 1
        elif isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
            count += sum(isinstance(target, (ast.Attribute, ast.Subscript)) for target in (node.targets if isinstance(node, ast.Assign) else [node.target]))
        elif isinstance(node, ast.Dict):
            count += len(node.keys) > 1
        else:
            count += isinstance(node, STEPS) and not (isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store))
        waiting += ast.iter_child_nodes(node)
    return count


def is_call_of_super(call):
    owner = call.func.value if isinstance(call.func, ast.Attribute) else None
    return isinstance(owner, ast.Call) and getattr(owner.func, "id", "") == "super"


def equal_groups(index, probes):
    """Lists of functions with one text, small ones, each list with a function that is asked about."""
    asked, by_key = {id(entry) for entry in probes}, collections.defaultdict(list)
    for entry in index.entries:
        if entry.kind != "class" and "stub" not in entry.marks:
            by_key[entry.key].append(entry)
    for entries in by_key.values():
        if len(entries) < 2 or asked.isdisjoint(map(id, entries)):
            continue
        by_text = collections.defaultdict(list)
        for entry in entries:
            text = text_of(entry)
            if text is not None and text[1] <= MOST_LINES:
                by_text[text[0]].append(entry)
        yield from (group for group in by_text.values() if len(group) > 1 and not asked.isdisjoint(map(id, group)))


@functools.lru_cache(maxsize=None)
def is_library_of_python(folder):
    """A folder with string.py, json/, email/ and so on: Python itself, shipped with an application."""
    names = {name.removesuffix(".py") for name in (os.listdir(folder or ".") if os.path.isdir(folder or ".") else ())}
    return len(names & sys.stdlib_module_names) >= PARTS_OF_PYTHON


def why_left_alone(entry):
    """Code nobody would change for a copy: of another project, of a sample, old, put away, or known to be a copy."""
    folders = entry.file.split("/")[:-1]
    if VENDORED_PATTERN.search(entry.file) or any(is_library_of_python("/".join(folders[:count])) for count in range(1, len(folders) + 1)):
        return "foreign"
    if any(pattern.search(entry.file) for pattern in (SAMPLE_PATTERN, OLD_PATTERN, PUT_ASIDE_PATTERN)) or is_put_away(entry.file):
        return "sample or old"
    if is_marked_deprecated(entry):
        return "deprecated"
    return "known" if is_wanted(entry) else ""


def why_apart(index, own, other):
    """Two files without a place for a function of both."""
    files = own.file, other.file
    if own.file == other.file:
        return ""
    if are_versions(*files) or is_example_beside(*files) or is_intended_copy(*files) or are_deployed_apart(*files):
        return "versions, examples, deployed apart"
    if package_folder(own.file) != package_folder(other.file) or are_one_package_twice(*files):
        return "packages"
    is_loaded_together = modules_in_common(index, *files)
    if not is_loaded_together and (equal_tail(*files) > 1 or are_plugins(index, *files)):
        return "folders with the same files"
    if (any(map(CORE.is_program_script, files)) or all(map(CORE.SCRIPT_FOLDER_PATTERN.search, files))) and len(set(map(os.path.dirname, files))) == 2:
        return "scripts"
    return "" if is_loaded_together or have_one_home(index, *files) or are_in_one_package(*files) else "no common module"


def are_in_one_package(own_file, other_file):
    """The nearest folder around both is a package: each can import what stands there."""
    folder = posixpath.commonpath([os.path.dirname(own_file), os.path.dirname(other_file)]) if "/" in own_file and "/" in other_file else ""
    return bool(folder) and os.path.isfile(os.path.join(folder, "__init__.py"))


def decorators_of(entry):
    """[(the decorator without its arguments, the whole of it)], in the order of their text."""
    return sorted((ast.dump(node.func if isinstance(node, ast.Call) else node), ast.dump(node)) for node in node_of(entry).decorator_list)


def are_registered_apart(own, other):
    """@receiver(post_save, sender=Owner) here, @receiver(post_save, sender=Group) there: one work under two keys."""
    first, second = decorators_of(own), decorators_of(other)
    return first != second and [name for name, _ in first] == [name for name, _ in second]


def why_other_work(own, other):
    """The text is equal, the work is not: a name of each module, another default, sync and async, one method under two names, two quantities."""
    if ("coroutine" in own.marks) != ("coroutine" in other.marks) or are_sync_and_async(own, other):
        return "sync and async"
    if [name for name, _ in decorators_of(own)] != [name for name, _ in decorators_of(other)]:
        return "decorators"
    if own.file == other.file and own.name == other.name:
        return "defined twice"
    if own.owner and (own.file, own.owner) == (other.file, other.owner) and own.short_name.strip("_") == other.short_name.strip("_"):
        return "two names of one method"
    if are_opposite_names(own.short_name, other.short_name):
        return "opposite names"
    nodes = node_of(own), node_of(other)
    names = set(free_names(nodes[0]))
    if "__file__" in names or places_bound_to_modules(own, other, names) or places_of_signature(own, other):
        return "a name of each module"
    results = [node.returns.id if isinstance(node.returns, ast.Name) else "" for node in nodes]
    if results[0] != results[1] and PLAIN_TYPES.issuperset(results):
        return "another result"   # get_value() -> float, is_checked() -> bool
    if own.owner and (own.file, own.owner) == (other.file, other.owner) and own.short_name != other.short_name and parameters_of(nodes[0]) != parameters_of(nodes[1]):
        return "two quantities"   # magnification(camera, image) and image_size(camera, magnification) of one class
    if names_of_the_function_around(own, names) or names_of_the_function_around(other, names):
        return "a name of the function around"
    return ""


def parameters_of(function):
    every = function.args
    return [item.arg for item in (*every.posonlyargs, *every.args, *every.kwonlyargs, *filter(None, (every.vararg, every.kwarg)))]


def names_of_the_function_around(entry, names):
    """Those of the names that belong to the function around a nested one: total, which the outer function counts."""
    if not entry.is_nested:
        return set()
    around = [node for node in ast.walk(CORE.parsed_repository_file(entry.file)) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
              and node.lineno < entry.line and node.end_lineno >= entry.end_line]
    return {name for node in around for item in ast.walk(node) for name in (
        [item.arg] if isinstance(item, ast.arg) else [item.id] if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store) else [])} & names


def why_a_method(hierarchy, own, other):
    if any(entry.short_name.startswith("__") and entry.short_name.endswith("__") for entry in (own, other)):
        return "called by Python"
    return "override" if hierarchy.is_override(own, other) else ""


def is_told(told, own, other):
    """A finding names the two already, or their classes or modules."""
    return not told[id(own)].isdisjoint(told[id(other)])


def short_pairs(index, hierarchy, probes, told, is_old, note=None):
    """[(function that is told, the one it repeats)]. told: id of a function -> the findings that name it; is_old(own, other): the
    two were equal before the branch; note(own, other, reason): asked for every pair that is left out."""
    note, found = note or (lambda own, other, reason: None), []
    asked = {id(entry) for entry in probes}
    for group in equal_groups(index, probes):
        alone = {id(entry): why_left_alone(entry) for entry in group}
        for number, own in enumerate(group):
            for other in group[max(0, number - NEAR):number]:
                if asked.isdisjoint((id(own), id(other))):
                    continue
                reason = "told" if is_told(told, own, other) else alone[id(own)] or alone[id(other)] or why_other_work(own, other) \
                    or why_apart(index, own, other) or why_a_method(hierarchy, own, other) or ("old" if is_old(own, other) else "")
                if reason:
                    note(own, other, reason)
                else:
                    found.append((own, other))
    return found


def stands_alone(finding):
    """The name of one copy stands nowhere but at the copies: worth the long question whether somebody uses it."""
    files = {entry.file for entry in finding.members}
    for name in {entry.short_name for entry in finding.members}:
        try:
            if files.issuperset(files_with_word(name)) and any(
                    len(re.findall(r"\b{}\b".format(re.escape(name)), CORE.read_text(path) or "")) == sum(entry.short_name == name and entry.file == path for entry in finding.members)
                    for path in files if any(entry.short_name == name and entry.file == path for entry in finding.members)):
                return True
        except CannotTellError:
            return False
    return False


def is_written_by_a_program(files):
    """open("client.py", "w") in a script of the project: the next run writes the copies again."""
    for path in files:
        name = os.path.basename(path)
        for program in filter(None, (CORE.run_git(["grep", "--untracked", "-l", "-z", "-F", name, "--", "*.py"]) or "").split("\0")):
            tree = CORE.parsed_repository_file(program) if program not in files else None
            if tree is not None and any(isinstance(node, ast.Call) and opens_to_write(node, name) for node in ast.walk(tree)):
                return True
    return False


def opens_to_write(call, name):
    texts = [item.value for item in ast.walk(call) if isinstance(item, ast.Constant) and isinstance(item.value, str)]
    if not any(text.rpartition("/")[2] == name for text in texts):
        return False
    called = getattr(call.func, "id", getattr(call.func, "attr", ""))
    return called == "write_text" or called == "open" and any(text in ("w", "wt", "w+") for text in texts)
