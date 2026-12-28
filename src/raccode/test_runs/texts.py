"""The words of a test: what it imports and which requests it makes, also when it fails or Python cannot read its file."""
import ast
import functools
import os
import re

from raccode.core import read_text
from raccode.test_runs import mutants
from raccode.test_runs.changes import named_tests, tree_of

# the test names an address, not the code
REQUEST = re.compile(r"client\w*\s*(?:\([^()]*\))?\s*\.\s*(?:get|post|put|patch|delete|head|options|generic|request|open)\s*\(|(?:\b|[a-z])Client\s*\(|\btest_client\s*\(")
IMPORT = re.compile(r"^[ \t]*(?:from[ \t]+([\w.]+)[ \t]+import[ \t]+(\([^)]*\)|[^\n]*)|import[ \t]+([^\n#]+))", re.MULTILINE)
PREPARES = ("setUp", "setUpTestData", "setUpClass", "setup_method", "setup_class", "setup")


@functools.lru_cache(maxsize=None)
def text_of_test(test):
    """The text of file::Class::name, of the whole file when the test does not stand there under this name."""
    file, _, name = test.partition("::")
    text = read_text(file)
    node = dict(named_tests(tree_of(text))).get(name.replace("::", "."))
    return text if node is None else "\n".join(text.split("\n")[mutants.first_line_of(node) - 1:node.end_lineno])


def imports_by_text(text, files):
    """Whether the text, which Python may not read, imports one of the files."""
    named = set()
    for package, names, modules in IMPORT.findall(text):
        named.add(package.lstrip("."))
        named.update((package + "." + name).lstrip(".") for name in re.findall(r"(\w+)(?:\s+as\s+\w+)?", names))
        named.update(name.split()[0] for name in modules.split(",") if name.strip())
    dotted = ["." + os.path.splitext(file)[0].replace("/", ".") for file in files]
    dotted = [name[:-len(".__init__")] if name.endswith(".__init__") else name for name in dotted]
    return any(name and target.endswith("." + name) for name in named for target in dotted)


@functools.lru_cache(maxsize=None)
def text_with_helpers(test):
    """The text of a test with what runs before it and the functions of its file it calls."""
    file, _, name = test.partition("::")
    lines, texts = read_text(file).split("\n"), {}
    for full, node in named_functions(tree_of(read_text(file))):
        texts[full] = "\n".join(lines[mutants.first_line_of(node) - 1:node.end_lineno])
    owner = name.replace("::", ".").rpartition(".")[0]
    own = {full.rpartition(".")[2]: text for full, text in texts.items() if full.rpartition(".")[0] in ("", owner)}
    waiting, found = [text_of_test(test), *(own[one] for one in PREPARES if one in own)], []
    while waiting:
        found.append(waiting.pop())
        waiting += [own.pop(called) for called in re.findall(r"\b(\w+)\s*\(", found[-1]) if called in own]
    return "\n".join(found)


def named_functions(tree, prefix=""):
    for node in ast.iter_child_nodes(tree) if tree is not None else ():
        if isinstance(node, ast.ClassDef):
            yield from named_functions(node, prefix + node.name + ".")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield prefix + node.name, node
