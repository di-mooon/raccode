"""Functions that people are likely to change together with one function, the likeliest first: they call it or are called by it, use
the same rare names, were changed in the same commits before. No single sign is enough, so the ranks of all are added up.

A hint for a plan and not a fact: in the history of open projects about one of fifteen of the named functions was really changed with it."""
import ast
import collections
import math
import os
import re
import subprocess

from raccode.diffs import PREFIXES, batch_contents, hunks
from raccode.graph.query import CERTAIN, FUNCTION_KINDS, is_test
from raccode.runtime import PARTIAL_CLONE

EACH = 10            # functions one sign may name
FLAT = 10            # the first of a list is worth 1/10, the second 1/11: a place in two lists beats the first place in one
FEW_SHARE = 30       # a name that more functions have, and more than 2 % of all, says nothing
COMMITS = 15         # last commits that touched the function
LARGE_COMMIT = 15    # files or functions: such a commit is a move or a new style
GIT_TIME_LIMIT = 10  # seconds
OLD_CODE = re.compile(r"(?:^|/)(?:migrations|versions)/")
CALLS, CALLED, NAMES, HISTORY = "calls it", "is called by it", "uses the same rare names", "changed in the same commits before"


def related(graph, node, index, limit=EACH):
    """[(Node, [signs])]. index: of the functions of the project (clones/), None when it is not there."""
    signs = {CALLS: callers(graph, node), CALLED: callees(graph, node), HISTORY: history(graph, node), NAMES: []}
    if index is not None:
        signs[NAMES] = [item for entry in sharing_names(node, index)[:2 * EACH] for item in graph.find("{}::{}".format(entry.file, entry.name))[:1]]
    score, why, found = collections.Counter(), {}, {}
    for sign, nodes in signs.items():
        nodes = [item for item in dict((item.id, item) for item in nodes if is_other(node, item)).values()][:EACH]
        for rank, item in enumerate(nodes):
            score[item.id] += 1 / (FLAT + rank)
            why.setdefault(item.id, []).append(sign)
            found[item.id] = item
    return [(found[number], why[number]) for number, _score in score.most_common(limit)]


def is_other(node, item):
    """Not in the file the reader has open, not a test, not the past of the data."""
    return item.kind in FUNCTION_KINDS and item.path != node.path and not is_test(item.path) and not OLD_CODE.search(item.path)


def outermost(graph, node):
    """The function around an inner function."""
    while node is not None and node.parent:
        above = graph.by_id(node.parent)
        if above is None or above.kind not in FUNCTION_KINDS:
            break
        node = above
    return node


def callers(graph, node):
    return [outermost(graph, place.scope) for place in graph.callers(node).places if place.state == CERTAIN]


def callees(graph, node):
    return [item for _name, _record, targets in graph.callees(node) for item, why in targets if not why]


# ---------- the same rare names ----------

def sharing_names(node, index):
    """Entries of the functions that use the same names and constants, a name counts the more the fewer functions have it."""
    from raccode.clones.index import WORDS
    functions = [entry for entry in index.entries if entry.kind != "class"]
    asked = next((entry for entry in functions if entry.file == node.path and entry.name == node.qual), None)
    if asked is None:
        return []
    counts = collections.Counter(number for entry in functions for number in entry.features[WORDS])
    weights = {number: math.log((len(functions) + 1) / (counts[number] + 1)) for number in asked.features[WORDS]
               if 2 <= counts[number] <= max(FEW_SHARE, len(functions) // 50)}
    shared = [(sum([weights[number] for number in weights.keys() & entry.features[WORDS]]), entry) for entry in functions if entry.file != asked.file]
    shared = [pair for pair in shared if pair[0]]
    return [entry for _sum, entry in sorted(shared, key=lambda pair: (-pair[0], pair[1].file, pair[1].line))]


# ---------- history ----------

# the settings of a person change what git prints
PLAIN = [part for setting in ("core.quotepath=off", "diff.noprefix=false", "diff.mnemonicPrefix=false", "color.ui=false", "log.showSignature=false")
         for part in ("-c", setting)]


def git(root, arguments, given=None):
    try:
        done = subprocess.run(["git", *PLAIN, *arguments], cwd=root, input=given, capture_output=True, timeout=GIT_TIME_LIMIT)
    except (OSError, subprocess.SubprocessError):
        return b""
    return done.stdout if done.returncode == 0 else b""


def is_history_cut(graph, node):
    """git clone --filter=...: git log -L stops at the first old file that is not here, nothing is fetched."""
    return bool(git(graph.root, ["config", "--get-regexp", PARTIAL_CLONE])) and not log_of(graph, node)


def log_of(graph, node):
    return git(graph.root, ["log", "--no-merges", "-n", str(COMMITS), "--format=%x01%H", "-s", "-L", "{},{}:{}".format(node.line, node.last, node.path)])


def history(graph, node):
    """Functions the commits that touched these lines changed too, the most frequent first."""
    log = log_of(graph, node)
    commits = [line[1:].decode() for line in log.split() if line.startswith(b"\x01")]
    if not commits:
        return []
    text = git(graph.root, ["show", *PREFIXES, "--no-ext-diff", "--no-color", "-U0", "--format=%x01%H", "--no-renames", *commits, "--", "*.py"]).decode("utf-8", "replace")
    changed = collections.defaultdict(dict)   # commit -> path -> changed lines
    for part in re.split(r"^\x01", text, flags=re.MULTILINE)[1:]:
        commit, _, shown = part.partition("\n")
        for hunk in hunks(shown):
            if hunk.path is not None:
                changed[commit.strip()].setdefault(hunk.path, set()).update(range(hunk.first, hunk.first + max(1, hunk.count)))
    wanted = [(commit, path) for commit, files in changed.items() if len(files) <= LARGE_COMMIT
              for path in files if path != node.path and not is_test(path) and not OLD_CODE.search(path)]
    together = collections.defaultdict(set)
    for (commit, path), source in zip(wanted, blobs(graph.root, wanted), strict=False):
        together[commit].update((path, name) for name in functions_at(source, changed[commit][path]))
    counts = collections.Counter(item for items in together.values() if len(items) <= LARGE_COMMIT for item in sorted(items))   # equal counts: the newest first
    return [item for (path, name), _count in counts.most_common(2 * EACH) for item in graph.find("{}::{}".format(path, name))[:1]]


def blobs(root, wanted):
    """The files as the commits left them, by one process."""
    answer = git(root, ["cat-file", "--batch"], "".join("{}:{}\n".format(*item) for item in wanted).encode()) if wanted else b""
    return [content or b"" for content in batch_contents(answer, len(wanted))]


def functions_at(source, lines):
    """Qualified names of the outermost functions with one of the lines."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return

    def visit(body, prefix):
        for item in body:
            if isinstance(item, ast.ClassDef):
                yield from visit(item.body, prefix + item.name + ".")
            elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if not lines.isdisjoint(range(item.lineno, item.end_lineno + 1)):
                    yield prefix + item.name
            elif isinstance(item, (ast.If, ast.Try, ast.With)):
                yield from visit(item.body, prefix)

    yield from visit(tree.body, "")


def index_of_functions(root, at_once=True):
    """The index of clones/ for Python, None when more than a few files are to be read first."""
    from raccode.clones import api
    from raccode.graph.update import QUICK_FILES
    before = os.getcwd()
    os.chdir(root)   # clones/ knows the project as the current folder
    try:
        indexes, _notes = api.project_indexes(api.default_cache_path(), with_left_out=False, maximum_read=QUICK_FILES if at_once else None)
    finally:
        os.chdir(before)
    return next((index for index in indexes if index.language.name == "python"), None)
