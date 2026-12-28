"""Which copies are silent on purpose, and the text of a finding (a module of clones/api.py)."""
import ast
import functools
import os
import re

from raccode.clones.script_code import are_shipped_apart, code_of, is_importable, script_advice
from raccode.clones.tree import Step

SHOWN_HOLES = 3
SHOWN_COPIES = 3
SHOWN_WORK = 2   # so much of what the lines of one side do
SHOWN_TEXT = 32
VERSION_FOLDER_PATTERN = re.compile(r"^(?:api[-_]?)?(?:v|version[-_]?)?\d+(?:[-_.]\d+)*(?:[-_]?(?:alpha|beta|rc|preview)\d*)?$",
                                    re.IGNORECASE)
VERSION_MARK_PATTERN = re.compile(r"(?P<name>|.*[-_.])v(?:ersion)?[-_]?\d+(?:[-_.]\d+)*(?:[-_]?(?:alpha|beta|rc|preview)\d*)?", re.IGNORECASE)
EXAMPLE_NAME_PATTERN = re.compile(r"(?:[-_.](?:example|sample|template|dist))(?=\.\w+$)", re.IGNORECASE)
OLD_VERSION_NAMES = {"legacy", "deprecated", "old"}
MARKED_VERSION_PATTERN = re.compile(r"^(?:(?:api[-_]?)?v\d+(?:[-_.]\d+)*(?:[-_]?(?:alpha|beta|rc|preview)\d*)?|legacy|deprecated|old)$",
                                    re.IGNORECASE)   # a plain number can be a year or a chapter
OPERATORS = {"Add": "+", "Sub": "-", "Mult": "*", "Div": "/", "Mod": "%", "FloorDiv": "//", "Eq": "==", "NotEq": "!=",
             "Lt": "<", "LtE": "<=", "Is": "is", "IsNot": "is not", "In": "in", "NotIn": "not in", "and": "and", "or": "or"}


class Core:
    """What the other checks know about files and about copies made on purpose. Their modules are imported at the first
    question: rules/copies.py may ask this package too."""

    def __init__(self):
        self.homes = {}   # name -> its module; the value is asked of the module each time

    @functools.cached_property
    def modules(self):
        from raccode import core, facts, index, surely_unused
        from raccode.rules import constants, copies
        return [core, facts, copies, constants, index, surely_unused]

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name not in self.homes:
            home = next((module for module in self.modules if hasattr(module, name)), None)
            if home is None:
                raise AttributeError(name)
            self.homes[name] = home
        return getattr(self.homes[name], name)


CORE = Core()


# ---- silent on purpose ----
def are_versions(file_path, other_file):
    """The paths differ first in a version: api/v1/views.py and api/v2/views.py, views/v0/orders.py and
    views/legacy/orders.py, or only one of them has the folder of a version: serializers/v0/orders.py and
    serializers/orders.py. An old version stays as its clients know it."""
    own, other = file_path.split("/"), other_file.split("/")
    start = next((place for place, (one, another) in enumerate(zip(own, other)) if one != another), None)
    if start is None:
        return False
    versions = [os.path.splitext(parts[start])[0] for parts in (own, other)]
    if all(VERSION_FOLDER_PATTERN.match(part) or part in OLD_VERSION_NAMES for part in versions):
        return any(map(VERSION_FOLDER_PATTERN.match, versions))   # legacy/ against deprecated/ says nothing of a version
    return any(MARKED_VERSION_PATTERN.match(part) and rest[start + 1:] == without[start:]
               for part, rest, without in zip(versions, (own, other), (other, own)))


def are_two_versions(file_path, other_file):
    """The same path in two versions of an interface side by side, each marked with its v: shop/v1/orders.py and
    shop/v2/orders.py, api_v1/ and api_v2beta1/, orders_v1.py and orders_v2.py. However equal, both have to stay as they are."""
    own, other = file_path.split("/"), other_file.split("/")
    differing = [(os.path.splitext(one)[0], os.path.splitext(another)[0]) for one, another in zip(own, other) if one != another]
    if len(own) != len(other) or len(differing) != 1:
        return False
    versions = [VERSION_MARK_PATTERN.fullmatch(part) for part in differing[0]]
    return None not in versions and versions[0]["name"] == versions[1]["name"]


def is_example_beside(file_path, other_file):
    """settings_example.py or settings.sample.py next to settings.py: people copy the one to make the other."""
    for example, made in ((file_path, other_file), (other_file, file_path)):
        folder, name = os.path.split(example)
        if EXAMPLE_NAME_PATTERN.search(name) and os.path.join(folder, EXAMPLE_NAME_PATTERN.sub("", name)) == made:
            return True
    return False


def are_deployed_apart(own_file, other_file):
    """Two program trees that are shipped alone, or two images that hold only their own folder: no module both can
    import. The copies still have to change together."""
    own_image, other_image = CORE.image_folder(own_file), CORE.image_folder(other_file)
    return own_file != other_file and CORE.is_mirrored_module(own_file, other_file) or own_file.endswith(".py") \
        and bool(own_image and other_image) and own_image != other_image \
        and os.path.dirname(own_image) == os.path.dirname(other_image)


def is_intended_copy(own_file, other_file):
    """Kept on purpose for another reason than being deployed apart: a migration, two themes, a file made from a
    template, an example: each one is read alone, so examples that repeat each other are meant to."""
    return CORE.is_intended_copy(own_file, other_file) and not (
        are_deployed_apart(own_file, other_file) and not CORE.is_same_file_on_disk(own_file, other_file)
        and not CORE.is_intended_copy(own_file, own_file) and not CORE.is_intended_copy(other_file, other_file))


def is_deliberate_copy(own, other, region, are_tests=False, is_small=True, is_whole=False):
    """Nobody would join these lines of two functions: a sync and an async one, two versions of an API, and what the other
    checks of copies leave out (migrations, examples, templates, code bound to its module). is_small: few lines are the
    same. Two route handlers with their own parameters, two functions that call a helper of their module, two that open a
    file next to them: neither can call the other one, but many equal lines of them can be one function that both call.
    is_whole: the two are one function from the first line to the last."""
    if are_versions(own.file, other.file) or is_example_beside(own.file, other.file) or not are_tests and is_intended_copy(own.file, other.file) \
            or not own.file.endswith(".py") and CORE.is_copy_between_apps(own.file, other.file) \
            or cannot_be_joined(own, other, region) \
            or not own.file.endswith(".py") and (
                is_marked_deprecated(own) or is_marked_deprecated(other) or are_shipped_apart(own, other)):
        return True
    tree = CORE.parsed_repository_file(own.file)   # None for a file that is not Python
    if tree is None or own.kind == "class":
        return False
    node = CORE.function_node_at(tree, own.line, own.name) if is_small or is_whole else None
    if node is None:
        return False
    if is_whole and is_place_of_framework(own, node, tree, other):
        return True
    return is_small and CORE.is_module_bound_copy(own.file, node, tree, other.file, other.name, other.line)


def cannot_be_joined(own, other, region):
    """No function can hold the lines for both, however equal they are: a sync and an async one that waits in them, env.py
    of two folders of migrations, the options of two modules."""
    if own.file.endswith(".py") and ("async" in own.marks) != ("async" in other.marks) and (region is None or waits(
            *(own.file, region.own_lines) if "async" in own.marks else (other.file, region.other_lines))):
        return True
    tree = CORE.parsed_repository_file(own.file)
    if tree is None or own.kind == "class":
        return False
    return CORE.imports_alembic_context(tree) \
        or region is not None and CORE.is_module_option_declaration(own.file, own.name, *region.own_lines)


def is_sure_copy_kept_apart(own, other, region):
    """The few reasons that hold for equal code too. The others (route handlers with other parameters, a hook that starts
    from super(), __new__, one side in a folder of a version) say that few equal lines are chance; many are a copy."""
    return are_two_versions(own.file, other.file) or is_example_beside(own.file, other.file) or cannot_be_joined(own, other, region) \
        or is_marked_deprecated(own) or is_marked_deprecated(other) \
        or not own.file.endswith(".py") and are_shipped_apart(own, other)


def is_marked_deprecated(entry):
    """By a decorator or a warning, not by a docstring, which can speak of another function that is deprecated."""
    if not entry.file.endswith(".py"):
        return code_of(entry.file).is_deprecated(entry.line, entry.name)
    tree = CORE.parsed_repository_file(entry.file)
    node = CORE.function_node_at(tree, entry.line, entry.name) if tree is not None else None
    return node is not None and CORE.is_deprecated_function(node, reads_docstring=False)


def is_place_of_framework(own, node, tree, other):
    """Two whole functions with the same lines that people keep apart, at any size: a hook that starts from super() of its
    own name, __new__ of a class, a method of at most three lines, one that fills a field of a serializer, a function that
    is deprecated, two that only test their input the same way, and what fills_interface_of_module lists."""
    other_tree = CORE.parsed_repository_file(other.file)
    other_node = CORE.function_node_at(other_tree, other.line, other.name) if other_tree is not None else None
    if other_node is None:
        return False
    are_methods = own.kind == other.kind == "method" and (own.file, own.owner) != (other.file, other.owner)
    if any(map(CORE.is_deprecated_function, (node, other_node))):
        return True   # kept for its callers until it goes
    work = [work_after_guards(item) for item in (node, other_node)]
    if None not in work and work[0] != work[1]:
        return True
    if are_methods and (own.short_name == other.short_name == "__new__" or CORE.is_trivial_function(node)
                        or CORE.is_serializer_hook(own.name, node)
                        or CORE.extends_own_super(node) and CORE.extends_own_super(other_node)):
        return True
    return CORE.fills_interface_of_module(own.file, node, tree, other.file, other_node, other_tree)


def waits(file_path, lines):
    """Is there an await in these lines? Without one a plain function can hold them, for sync and async code."""
    tree = CORE.parsed_repository_file(file_path)
    if tree is None:
        return True
    if not hasattr(tree, "lines_with_await"):   # kept with the tree: asked for thousands of pairs of one large file
        tree.lines_with_await = [node.lineno for node in ast.walk(tree)
                                 if isinstance(node, (ast.Await, ast.AsyncFor, ast.AsyncWith))]
    return any(lines[0] <= line <= lines[1] for line in tree.lines_with_await)


IDIOMS = ("is_delegation_chain", "is_short_hook_override", "is_short_route_handler", "is_state_predicate",
          "is_short_protocol_method", "is_short_signal_receiver", "is_super_extension", "extends_own_super")


def is_short_idiom(own, other):
    """A few equal lines that a framework or the language asks of every class: a hook, a protocol method, a call of
    super(). Asked for the copies too short to say by their size that they are work of their own."""
    tree = CORE.parsed_repository_file(own.file)
    node = CORE.function_node_at(tree, own.line, own.name) if tree is not None else None
    if node is None:
        return True   # nothing is known about it: such a short pair is not reported
    return any(getattr(CORE, name)(node) for name in IDIOMS) \
        or own.is_nested and CORE.body_line_count(node) <= CORE.MAXIMUM_NESTED_COPY_LINES \
        or CORE.is_serializer_hook(own.name, node) or own.kind == other.kind == "method" and CORE.is_trivial_function(node) \
        or CORE.other_file_overrides_base(own.file, own.name, (other.name, other.file), tree)


def work_after_guards(node):
    """if not user: return error; if not user.is_active: return error; return run(user): the text of the last statement with
    a number for each parameter, when all before it are guard clauses; else None. Two functions with another one share no
    more than the test of their input."""
    body = CORE.body_without_docstring(node)
    guards = [item for item in body[:-1] if isinstance(item, ast.If) and not item.orelse
              and all(isinstance(inner, (ast.Return, ast.Raise)) for inner in item.body)]
    if not len(guards) == len(body) - 1 >= 1:
        return None
    arguments = node.args
    names = [item.arg for item in (*arguments.posonlyargs, *arguments.args, arguments.vararg, *arguments.kwonlyargs,
                                   arguments.kwarg) if item is not None]
    return re.sub(r"\bName\(id='(\w+)'", lambda found: "Name({}".format(names.index(found[1]) if found[1] in names
                                                                        else found[1]), ast.dump(body[-1]))


# ---- the text ----
def shown_lines(first, last):
    return "line {}".format(first) if first == last else "lines {}-{}".format(first, last)


def shown(node):
    """A short text of a node: Awards, 'open', load(...), line 12."""
    kind, value, kids = node.kind, node.value, node.kids
    if isinstance(node, Step):
        return shown_lines(node.line, node.end_line)
    if kind in OPERATORS and not kids:
        return OPERATORS[kind]
    if kind in RESULT_NAMES and not kids and not value:
        return RESULT_NAMES[kind]
    if kind == "place":
        return "line {}".format(node.line)
    if kind == "attr" and kids:
        text = "{}.{}".format(shown(kids[0]), value)
    elif kind == "call" and kids:
        text = "{}({})".format(shown(kids[0]), "..." if len(kids) > 1 else "")
    elif kind == "kw" and kids:
        text = "{}={}".format(value, shown(kids[0]))
    elif kind == "pair" and len(kids) == 2:
        text = "{}: {}".format(shown(kids[0]), shown(kids[1]))
    elif kind == "item" and len(kids) == 2:
        text = "{}[{}]".format(shown(kids[0]), shown(kids[1]))
    elif kind == "text" and kids:
        text = "'{}'".format(kids[0].value)
    elif kind in OPERATORS and len(kids) > 1:
        text = " {} ".format(OPERATORS[kind]).join(map(shown, kids))
    elif kind == "binary" and len(kids) == 2:
        text = "{} {} {}".format(shown(kids[0]), OPERATORS.get(value, value), shown(kids[1]))
    elif kind == "not":
        text = "not " + shown(kids[0])
    elif value:
        text = "'{}'".format(value) if kind == "words" else OPERATORS.get(value, value)
    else:
        text = {"list": "[...]", "tuple": "(...)", "set": "{...}", "dict": "{...}", "comp": "[... for ...]",
                "choice": "... if ... else ...", "lambda": "lambda", "empty": "nothing"}.get(kind, kind)
    text = " ".join(text.split())
    return text if len(text) <= SHOWN_TEXT else text[:SHOWN_TEXT - 3] + "..."


def nodes_in_lines(step, node):
    """The nodes of a statement and of the blocks under it. The rest of a function stands under its guard clause in the
    normal form, so only those in the lines of the statement."""
    if step.line <= node.line <= step.end_line:
        yield node
    for kid in node.kids:
        yield from nodes_in_lines(step, kid)
    for _, block in getattr(node, "blocks", ()):
        for inner in block:
            yield from nodes_in_lines(step, inner)


def shown_block(node):
    """lines 12-15 (raises ValidationError, calls load()): what gets lost when the two become one."""
    if not isinstance(node, Step):
        return shown(node)
    work = {}
    for inner in nodes_in_lines(node, node):
        kid = inner.kids[0] if inner.kids else None
        while kid is not None and inner.kind == "raise" and kid.kind == "call" and kid.kids:
            kid = kid.kids[0]
        if inner.kind == "raise" and kid is not None:
            work["raises " + str(kid.value)] = 0
        elif inner.kind == "call" and kid is not None and kid.kind in ("attr", "global", "local") and kid.value:
            work.setdefault("calls {}()".format(kid.value), 1)
        elif inner.kind in ("assign", "augment") and kid is not None and kid.kind == "attr":
            work.setdefault("writes " + shown(kid), 0)
        elif inner.kind == "return":
            work.setdefault("returns", 2)
    raised = {"calls {}()".format(text[7:]) for text in work if text.startswith("raises ")}
    texts = sorted((text for text in work if text not in raised), key=work.get)[:SHOWN_WORK]
    return shown(node) + (" ({})".format(", ".join(texts)) if texts else "")


RESULT_NAMES = {"return": "return", "assign": "assignment", "do": "statement"}
HOLE_ORDER = {"bound": 0, "global": 0, "field": 0, "attr": 1, "kw": 1, "const": 2, "words": 2, "call": 2}


def shown_difference(hole):
    if hole.own.kind == "place":
        return "{} runs under another condition".format(shown(hole.own))
    if hole.own.kind == "bound":
        return "each module has its own {}".format(hole.own.value) if hole.own.value == hole.other.value \
            else "{} -> {}".format(hole.other.value, hole.own.value)
    if hole.own.kind == "written":
        return "line {} reads {} as another statement wrote it".format(hole.own.line, hole.own.value)
    return "{} -> {}".format(shown(hole.other), shown(hole.own))


def shown_places(holes):
    """", 2 places differ: Awards -> Fields, AwardSchema -> FieldSchema": the existing code first."""
    holes = sorted(holes, key=lambda hole: HOLE_ORDER.get((hole.other or hole.own).kind, 3)
                   if hole.own is not None and hole.other is not None else 4)
    if not holes:
        return ""
    texts = []
    for hole in holes[:SHOWN_HOLES]:
        if hole.other is None:
            texts.append("only here " + shown_block(hole.own))
        elif hole.own is None:
            texts.append("only there " + shown_block(hole.other))
        else:
            texts.append(shown_difference(hole))
    more = len(holes) - SHOWN_HOLES
    return ", {} place{}: {}{}".format(len(holes), " differs" if len(holes) == 1 else "s differ", ", ".join(texts),
                                       " and {} more".format(more) if more > 0 else "")


def shown_changes(holes):
    """"30 -> 60, added order.is_refunded": what a change did to a function whose copy stayed as it was."""
    texts = []

    def tested(node):   # a guard clause is kept the other way round: what is asked, not how it is kept
        return shown(node.kids[0] if node.kind == "not" and node.kids else node)
    for hole in holes[:SHOWN_HOLES]:
        if hole.other is None:
            texts.append("added " + tested(hole.own))
        elif hole.own is None:
            texts.append("removed " + (shown(hole.other) + " of the copy" if isinstance(hole.other, Step) else tested(hole.other)))
        else:
            texts.append(shown_difference(hole))
    more = len(holes) - SHOWN_HOLES
    return ", ".join(texts) + (" and {} more".format(more) if more > 0 else "")


def decorators_note(pairs):
    """The bodies are compared: two routes or two checks of access around the same body are told in words."""
    def texts(entry):
        return [mark for mark in entry.marks if mark.startswith("@")]
    return ", the decorators differ" if any(texts(pair.own) != texts(pair.other) for pair in pairs) else ""


def frame_note(pairs, is_override=False):
    """What makes two functions with the same statements different: decorators, async def, parameters, the order of the
    statements. Where nothing is found and the texts are not equal, that is said: the normal form does not know everything."""
    one_async = any(("coroutine" in pair.own.marks) != ("coroutine" in pair.other.marks) for pair in pairs)
    equal = [pair for pair in pairs if not pair.match.holes and pair.own.file.endswith(".py")]
    parameters = any(frame_of(pair.own, is_override) != frame_of(pair.other, is_override) for pair in equal)
    notes = decorators_note(pairs) + (ONE_IS_ASYNC if one_async else "") + (OTHER_PARAMETERS if parameters else "") + "".join(
        {order_note(pair.match.region) for pair in pairs if pair.match.region is not None})
    if not notes and is_override and any(has_own_attribute(pair.own) for pair in equal):
        return OWN_NAMES
    return notes or (OTHER_TEXT if any(plain_text(pair.own) != plain_text(pair.other) for pair in equal if pair.own.kind != "class") else "")


def bases_note(hierarchy, own_class, other_class):
    """The same methods over other bases: what the bases do is not the same work."""
    own, other = (hierarchy.bases.get(place, ()) for place in (own_class, other_class))
    return "" if sorted(own) == sorted(other) else ", the bases differ ({} / {})".format(*(", ".join(bases) or "none" for bases in (own, other)))


def lines_of_body(entry):
    """From the first statement after the description to the last line."""
    body = function_node(entry).body
    first = body[1] if ast.get_docstring(function_node(entry), clean=False) is not None and body[1:] else body[0]
    return body[-1].end_lineno - first.lineno + 1


def call_of_base(own, base):
    """How a method that adds nothing hands on to the one it overrides: return super().save(...)."""
    node, name = function_node(own), own.short_name
    marks = {getattr(mark, "id", getattr(mark, "attr", "")) for mark in node.decorator_list}
    if isinstance(node, ast.AsyncFunctionDef) and any(isinstance(part, (ast.Yield, ast.YieldFrom)) for part in ast.walk(node)):
        return "go through super().{}(...)".format(name)
    if marks & {"property", "cached_property"}:
        return "return {}super().{}".format("await " if isinstance(node, ast.AsyncFunctionDef) else "", name)
    called = "{}.{}(...)".format(base.name.rpartition(".")[0], name) if "staticmethod" in marks else "super().{}(...)".format(name)
    return "return {}{}".format("await " if isinstance(node, ast.AsyncFunctionDef) else "", called)


def gives_a_subclass(own, base, hierarchy):
    """def __getitem__(self, index) -> CarMesh over -> Mesh: the same lines, but who has the subclass gets the closer type, and it needs a method to say so."""
    hints = [getattr(function_node(entry), "returns", None) for entry in (own, base)]
    if None in hints or not own.file.endswith(".py"):
        return False
    try:
        hints = [ast.parse(hint.value, mode="eval").body if isinstance(hint, ast.Constant) and isinstance(hint.value, str) else hint for hint in hints]
    except (SyntaxError, ValueError):
        return False
    parts = [list(ast.walk(hint)) for hint in hints]
    if [type(part) for part in parts[0]] != [type(part) for part in parts[1]]:
        return False
    closer = 0
    for here, there in zip(*parts):
        name, other = (getattr(part, "id", getattr(part, "attr", None)) for part in (here, there))
        if name == other:
            continue
        places = hierarchy.find(name, own.file), hierarchy.find(other, base.file)
        if None in places or places[1] not in hierarchy.ancestors(*places[0]):
            return False
        closer += 1
    return closer > 0


ONE_IS_ASYNC = ", only one of the two is async def"
OTHER_PARAMETERS = ", the parameters differ"
OTHER_ORDER = ", the statements stand in another order"
OWN_NAMES = ", self.__names are others in each class"
OTHER_TEXT = ", written another way: read both"


def is_told_unlike(message):
    """The two are one by the normal form, yet something was found that differs: a reader decides, the gate does not block."""
    return any(note in message for note in (ONE_IS_ASYNC, OTHER_PARAMETERS, OTHER_ORDER, OWN_NAMES, OTHER_TEXT))


def order_note(region):
    return OTHER_ORDER if region.is_reordered else ""


def part_note(own, other, region):
    """The same for lines of two functions."""
    if order_note(region) or region.holes or not own.file.endswith(".py"):
        return order_note(region)
    return "" if plain_text(own, region.own_lines) == plain_text(other, region.other_lines) else OTHER_TEXT


def function_node(entry):
    tree = CORE.parsed_repository_file(entry.file) if entry.file.endswith(".py") else None
    return CORE.function_node_at(tree, entry.line, entry.name) if tree is not None else None


def statements_in(body, lines):
    """The outermost statements that stand in these lines as a whole."""
    for one in body:
        if lines[0] <= one.lineno and one.end_lineno <= lines[1]:
            yield one
        elif one.lineno <= lines[1] and one.end_lineno >= lines[0]:
            for part in ast.iter_child_nodes(one):
                yield from statements_in([part] if isinstance(part, ast.stmt) else part.body if isinstance(part, (ast.ExceptHandler, ast.match_case)) else (), lines)


def has_own_attribute(entry):
    """self.__token of a class is not the one of its base."""
    node = function_node(entry)
    return node is not None and any(isinstance(item, ast.Attribute) and item.attr.startswith("__") and not item.attr.endswith("__") for item in ast.walk(node))


def bound_in(node):
    """Names one node gives a value to: x = 1, except E as x, case x, def x()."""
    if isinstance(node, ast.Name):
        return {node.id} if isinstance(node.ctx, ast.Store) else set()
    if isinstance(node, ast.arg):
        return {node.arg}
    return {node.name} if isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar, ast.FunctionDef, ast.AsyncFunctionDef)) and node.name else set()


INNER_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def names_to_number(function, is_whole):
    """The names that mean nothing outside: local variables and parameters given by place. Not: a name that is also read where nothing
    here gave it a value (it is one of the module), a field of a class, a parameter given by name when the whole function is asked, global and nonlocal."""
    known, kept = set(), {item.arg for item in function.args.kwonlyargs} if is_whole else set()

    def own_names(scope):
        """What the scope itself binds; a class inside keeps its names."""
        found, pending = set(), list(ast.iter_child_nodes(scope))
        while pending:
            one = pending.pop()
            if isinstance(one, (ast.Global, ast.Nonlocal)):
                kept.update(one.names)
            found |= bound_in(one)
            if not isinstance(one, (*INNER_SCOPES, ast.ClassDef)):
                pending.extend(ast.iter_child_nodes(one))
        return found

    pending = [(function, frozenset())]
    while pending:
        one, seen = pending.pop()
        if isinstance(one, ast.ClassDef):
            kept.update(own_names(one))
        elif one is function or isinstance(one, INNER_SCOPES):
            seen = seen | own_names(one)
            known |= seen
        if isinstance(one, ast.Name) and one.id not in seen:
            kept.add(one.id)
        pending.extend((kid, seen) for kid in ast.iter_child_nodes(one))
    return known - kept


def plain_text(entry, lines=None):
    """The statements of a function as code, those in these lines or all: names of local variables are numbered, a docstring and the
    hints of types say nothing. Two that are equal do the same, whatever the statements are."""
    node = function_node(entry)
    if node is None:
        return None
    body = node.body[1:] if ast.get_docstring(node, clean=False) is not None else node.body
    chosen = body if lines is None else list(statements_in(body, lines))
    names, numbers = names_to_number(node, lines is None), {}

    def told(item, in_class=False):
        if isinstance(item, list):
            return [told(one, in_class) for one in item]
        if not isinstance(item, ast.AST):
            return numbers.setdefault(item, len(numbers)) if isinstance(item, str) and item in names else repr(item)
        hint = getattr(item, "annotation", None)
        works = hint is not None and (in_class or any(isinstance(part, ast.Call) for part in ast.walk(hint)))   # Annotated[str, Depends(user)], a field of a class
        if isinstance(item, ast.AnnAssign) and item.value is not None and not works:
            return "Assign", [told(item.target)], told(item.value)
        fields = [type(item).__name__]
        for name, value in ast.iter_fields(item):
            if name in ("ctx", "kind", "returns", "type_comment", "type_params") or name == "annotation" and not works:   # hints
                continue
            is_name = name in ("id", "name", "arg") and isinstance(item, (ast.Name, ast.arg, ast.ExceptHandler, ast.MatchAs, ast.MatchStar, ast.FunctionDef, ast.AsyncFunctionDef))
            fields.append(told(value, isinstance(item, ast.ClassDef)) if is_name or not isinstance(value, str) else repr(value))
        return tuple(fields)
    if lines is not None:   # the numbers begin with these lines
        return told(chosen)
    arguments = node.args
    by_place = [*arguments.posonlyargs, *arguments.args]
    if entry.kind == "method" and by_place and not any(isinstance(item, ast.Name) and item.id == by_place[0].arg for item in ast.walk(node)):
        del by_place[0]   # a method that does not use self is a function
    by_name = sorted(zip([told(item) for item in arguments.kwonlyargs], [told(item) for item in arguments.kw_defaults]), key=repr)
    called = [told([*by_place, *filter(None, (arguments.vararg, arguments.kwarg))]), told(arguments.defaults), by_name]
    return called, told(chosen)


def frame_of(entry, is_override=False):
    """What a call may give to a function. is_override: the names too, whoever calls the one writes them for the other."""
    node = function_node(entry)
    if node is None:
        return None
    names, keywords, rest, options = signature_of(node)
    by_place = len(node.args.posonlyargs)
    if entry.kind == "method" and not any(isinstance(item, ast.Name) and item.id == "staticmethod" for item in node.decorator_list):   # self
        names, by_place = names[1:], max(by_place - 1, 0)
    return names if is_override else len(names), by_place, keywords, bool(rest), bool(options)


def signature_of(node):
    arguments = node.args
    return ([item.arg for item in (*arguments.posonlyargs, *arguments.args)], sorted(item.arg for item in arguments.kwonlyargs),
            arguments.vararg and arguments.vararg.arg, arguments.kwarg and arguments.kwarg.arg)


def line_of(entry):
    """The line of its def, where an editor goes and a noqa stands; entry.line is the one of its first decorator."""
    tree = CORE.parsed_repository_file(entry.file) if entry.file.endswith(".py") and entry.kind != "class" else None
    node = CORE.function_node_at(tree, entry.line, entry.name) if tree is not None else None
    return entry.line if node is None else node.lineno


def place_of(entry):
    return "{}:{}".format(entry.file, line_of(entry))


def advice(own, other, holes, hierarchy):
    """What to do, by where both functions live and which module can import the other."""
    parameter = " with a parameter for what differs" if holes else ""
    if not own.file.endswith(".py") and not own.kind == other.kind == "method":
        return script_advice(own, other, holes)
    if own.kind == other.kind == "method":
        if (own.file, own.owner) == (other.file, other.owner):
            return "keep one method{} and call it in both places".format(parameter)
        if hierarchy.is_override(own, other):
            if not holes:
                return "delete the method when what differs is not meant; else say why it is there"
            return "give what differs a method of its own and override only that one"
        base = hierarchy.common_base((own.file, own.owner), (other.file, other.owner))
        if calls_super(own):   # behind the class of the framework, where the common base may stand, nobody would call it
            return "move the method to a mixin that stands first in the bases of both classes{} and delete the copies".format(parameter)
        return "move the method to a base class or mixin of both classes{}{} and delete the copies".format(
            " (both extend {})".format(base) if base else "", parameter)
    if "decorated" in other.marks:
        return "move the body to one function{} and call it in both places".format(parameter)
    if other.is_nested or own.is_nested and own.file == other.file:
        return "move it to one function of the module{} and call it in both places".format(parameter)
    if own.file != other.file and (CORE.imports_file(other.file, own.file) or CORE.is_program_script(other.file)):
        return "move it to a module both can import{} ({} {})".format(
            parameter, other.file, "imports this file" if CORE.imports_file(other.file, own.file) else "is a script")
    if other.kind == "method":
        return "move the work to a function both can call{}".format(parameter)
    if own.file != other.file and is_private(other):
        return "move it to a shared module{} and call it in both places ({} is private to {})".format(
            parameter, other.short_name, other.file)
    if is_coroutine_for(own, other):
        return "move the work to a plain function{} and call it in both places".format(parameter)
    return "give {} a parameter for what differs and call it".format(other.short_name) if holes \
        else "call {} instead of keeping a copy".format(other.short_name)


def calls_super(entry):
    tree = CORE.parsed_repository_file(entry.file)
    node = CORE.function_node_at(tree, entry.line, entry.name) if tree is not None else None
    return node is not None and any(isinstance(inner, ast.Name) and inner.id == "super" for inner in ast.walk(node))


def is_private(entry):
    """_parse_row: its module may change it at any time, no other one calls it."""
    return entry.short_name.startswith("_") and not entry.short_name.endswith("__")


def is_coroutine_for(own, other):
    """The other one is async def and this one is not: a call gives it a coroutine, not the result."""
    return "coroutine" in other.marks and "coroutine" not in own.marks


def can_be_called(own, other):
    """Can own call the existing function as it is: a plain function of a module it can import, or its own method."""
    if not own.file.endswith(".py"):
        return own.file == other.file and not other.is_nested and other.kind != "method" or is_importable(own, other)
    if other.is_nested or {"stub", "decorated"}.intersection(other.marks) or is_coroutine_for(own, other):
        return False
    if own.file == other.file:
        return other.kind == "function" or own.owner == other.owner
    return other.kind == "function" and not is_private(other) and not CORE.is_program_script(other.file) and not CORE.imports_file(other.file, own.file)


def has_statements_between(holes, is_own=True):
    """Between the lines in common stand statements of this function only (is_own: of own, else of the other one), or a
    line runs under another condition: no one call can take the place of the lines."""
    sides = [(hole.own, hole.other) if is_own else (hole.other, hole.own) for hole in holes]
    return any(missing is None and isinstance(node, Step) for node, missing in sides) or any(
        hole.own is not None and hole.own.kind in ("place", "written") for hole in holes)


def part_advice(own, other, region, is_helper, is_own_helper):
    """The same for a part of a function: call the function that does it already, or make one. is_own_helper: this function
    is the one whose whole work stands in the other, as after "extract function" that left one of the copies."""
    holes = region.holes
    if not own.file.endswith(".py"):
        return script_advice(own, other, holes, region, is_helper and not has_statements_between(holes))
    parameter = ", with a parameter for what differs" if holes else ""
    if is_helper and can_be_called(own, other) and not has_statements_between(holes):
        return "call {} for these lines{}".format(other.short_name, parameter)
    if is_own_helper and can_be_called(other, own) and not has_statements_between(holes, is_own=False):
        return "call {} in {} for its lines{}".format(own.short_name, other.short_name, parameter)
    return "move these lines into one function{} and call it in both places{}".format(
        " with a parameter for what differs" if holes else "", LOOP_STAYS if ends_loop_outside(own, region.own_lines) else "")


LOOP_STAYS = "; it returns whether the loop goes on, the break or continue stays in the loop"


def ends_loop_outside(entry, lines):
    """A break or continue among the lines belongs to a loop that starts before them: in a function of its own it is a syntax error."""
    def is_inside(node, loop):
        if isinstance(node, (ast.Break, ast.Continue)):
            return lines[0] <= node.lineno <= lines[1] and loop is not None and loop.lineno < lines[0]
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            return False
        inner = node if isinstance(node, (ast.For, ast.AsyncFor, ast.While)) else loop
        after = getattr(node, "orelse", ()) if inner is node else ()
        return any(is_inside(child, loop if child in after else inner) for child in ast.iter_child_nodes(node))
    function = function_node(entry)
    return function is not None and any(is_inside(statement, None) for statement in function.body)


def is_imported_name(file_path, name):
    tree = CORE.parsed_repository_file(file_path)
    return tree is not None and any(name == (alias.asname or alias.name.partition(".")[0]) for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names)


def taken_from(file_path, name):
    """Where the imports of the file say a class comes from, as [(path of the module without .py, whether it can be a package that hands the class on)].
    Listed after "from shop.views import Listed": shop/views; views.Listed after "from shop import views": shop/views. [] when no import brings the name."""
    (head, *inner), folder, found = name.split(".")[:-1] or [name], os.path.dirname(file_path), []
    for node in CORE.import_nodes(CORE.parsed_repository_file(file_path)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if "." in name and (alias.asname or alias.name.partition(".")[0]) == head:
                    found.append(("/".join([*(alias.name if alias.asname else head).split("."), *inner]), True))
            continue
        base = [node.module.replace(".", "/")] if node.module else []
        for _ in range(node.level - 1):
            folder = os.path.dirname(folder)
        base = "/".join([folder] * bool(node.level and folder) + base)
        folder = os.path.dirname(file_path)
        for alias in node.names:
            if (alias.asname or alias.name) == head:
                found += [(base, "." not in name)] + [("/".join(filter(None, [base, alias.name, *inner])), True)] * ("." in name)
    return found


class Hierarchy:
    """Classes of the project and their bases, by the names in the files."""

    def __init__(self, index):
        self.by_name, self.bases, self.files, self.modules = {}, {}, list(index.classes_by_file), None
        for path, classes in index.classes_by_file.items():
            for name, _, _, bases in classes:
                self.bases[path, name] = bases
                self.by_name.setdefault(name.rsplit(".", 1)[-1], []).append((path, name))

    def find(self, name, file_path):
        """(file, class) of a base as written in the file: the class of the file itself, the only class of that name
        in the project, or the only one in a module the file imports; else None."""
        places = self.by_name.get(name.rsplit(".", 1)[-1], ())
        if "." in name and any(place[0] == file_path for place in places) and is_imported_name(file_path, name.partition(".")[0]):
            places = [place for place in places if place[0] != file_path]   # autodoc.Documenter is not the Documenter of this file, Outer.Inner is
        own = [place for place in places if place[0] == file_path]
        if not own and len(places) > 1:
            own = [place for place in places if CORE.imports_file(file_path, place[0])]
        places = own or places
        return places[0] if len(places) == 1 and (places[0][0] == file_path or self.can_come_from(file_path, name, places[0][0])) else None

    @functools.lru_cache(maxsize=None)
    def can_come_from(self, file_path, name, other):
        """The import of the name does not lead elsewhere: to a library, or to a module of the project that says nothing of such a class."""
        told = taken_from(file_path, name) if file_path.endswith(".py") else ()
        stem = "/" + CORE.file_stem(other)
        if not told or any(stem.endswith("/" + module) or is_package and "/{}/".format(module) in stem for module, is_package in told if module):
            return True
        word = re.compile(r"\b{}\b|import\s+\*|\b__getattr__\b".format(re.escape(name.rpartition(".")[2])))
        return any(word.search(CORE.read_text(path) or "") for module, _is_package in told for path in self.files_at(module))

    def files_at(self, module):
        """The files of the project an import of shop/views can mean."""
        if self.modules is None:
            self.modules = {}
            for path in self.files:
                self.modules.setdefault(CORE.file_stem(path).rpartition("/")[2], []).append(path)
        return [path for path in self.modules.get(module.rpartition("/")[2], ()) if ("/" + CORE.file_stem(path)).endswith("/" + module)]

    def ancestors(self, file_path, name):
        """(file, class) of every known base class, the nearest first."""
        found, pending = [], [(file_path, name)]
        while pending:
            place = pending.pop(0)
            for base in self.bases.get(place, ()):
                known = self.find(base, place[0])
                if known is not None and known not in found and known != (file_path, name):
                    found.append(known)
                    pending.append(known)
        return found

    def is_override(self, own, other):
        """One of the two methods overrides the other one."""
        if own.kind != "method" or other.kind != "method" or own.short_name != other.short_name:
            return False
        classes = (own.file, own.owner), (other.file, other.owner)
        return classes[0] in self.ancestors(*classes[1]) or classes[1] in self.ancestors(*classes[0])

    def common_base(self, own, other):
        """Name of the nearest base class of both, "" when they have none; own, other: (file, class)."""
        others = self.ancestors(*other)
        shared = [place for place in self.ancestors(*own) if place in others]
        return shared[0][1] if shared else ""
