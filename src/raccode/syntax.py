"""The module ast with cached walks and helpers over one syntax tree."""
import ast as stdlib_ast
import collections
import itertools
import re
import warnings

from raccode.model.base import child_nodes
from raccode.source import is_long_number, is_out_of_memory, parse_source


def cached_child_nodes(node):
    """Child nodes of an AST node, computed once and kept on the node: the checks walk every tree some forty
    times, and ast.iter_child_nodes (fields, getattr, isinstance) was most of the review time on big projects.
    The trees are never changed after parsing, so the kept children stay right."""
    try:
        return node.review_child_nodes
    except AttributeError:
        children = tuple(child_nodes(node))
        try:
            node.review_child_nodes = children
        except AttributeError:   # an object without attributes of its own: nothing to keep it on
            pass
        return children


WALK_KEPT_TYPES = (stdlib_ast.Module, stdlib_ast.ClassDef, stdlib_ast.FunctionDef, stdlib_ast.AsyncFunctionDef)


def nodes_under(node):
    """All nodes under the node, breadth first as ast.walk, without the node itself (so a kept order holds no
    reference back to its node: the tree is freed as soon as it is not used)."""
    found = list(cached_child_nodes(node))
    for current_node in found:   # the list grows while it is read: breadth first without a second queue
        try:
            found.extend(current_node.review_child_nodes)
        except AttributeError:
            found.extend(cached_child_nodes(current_node))
    return tuple(found)


def walk_nodes(node):
    """ast.walk with the kept children: the same nodes in the same order (breadth first). The order of a whole
    module, class or function is kept on it: the checks walk them many times, so it is given out by a plain iterator
    of the tuple, not by a generator that wakes up for every node."""
    if isinstance(node, WALK_KEPT_TYPES):
        try:
            order = node.review_walk_order
        except AttributeError:
            order = node.review_walk_order = nodes_under(node)
        return itertools.chain((node,), order)
    return walk_unkept_nodes(node)


def walk_unkept_nodes(node):
    """The lazy walk of a statement or an expression: many of its readers stop at the first match."""
    pending = list(cached_child_nodes(node))   # fails before the first node, as ast.walk
    yield node
    for current_node in pending:
        pending.extend(cached_child_nodes(current_node))
        yield current_node


BLOCK_FIELDS = ("body", "orelse", "finalbody", "handlers", "cases")


def import_nodes(syntax_tree):
    """The import statements of a module, also those in functions. An import stands in no expression, so none is walked."""
    found, pending = [], list(getattr(syntax_tree, "body", ()))
    for node in pending:
        if isinstance(node, (stdlib_ast.Import, stdlib_ast.ImportFrom)):
            found.append(node)
            continue
        for field in BLOCK_FIELDS:
            pending.extend(getattr(node, field, ()))
    return found


# The module ast of this script: the standard one with walk and iter_child_nodes over the kept children, so every
# check (and every new check) walks fast without calling other functions.
ast = type(stdlib_ast)("ast")
ast.__dict__.update(vars(stdlib_ast))
ast.walk = walk_nodes
ast.iter_child_nodes = lambda node: iter(cached_child_nodes(node))
CONSTANT_NAME_PATTERN = re.compile(r"^_?[A-Z][A-Z0-9_]*$")


def why_unparsed(source_text):
    """"line 3: Missing parentheses in call to 'print'"; "" for a text that parses."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            parse_source(source_text)
        return ""
    except SyntaxError as error:
        return "line {}: {}".format(error.lineno, error.msg)
    except (ValueError, RecursionError, MemoryError) as error:
        return str(error) or type(error).__name__


def parse_python(source_text):
    try:
        with warnings.catch_warnings():   # SyntaxWarning about the project's escapes is not a finding of the review
            warnings.simplefilter("ignore")
            return parse_source(source_text)
    except MemoryError as error:
        if is_out_of_memory(source_text, error):
            raise
        return None
    except (SyntaxError, ValueError, RecursionError):
        return None


def code_of_comment(text):
    """The tree of a comment that is code. None for a sentence with refund(order) in it, also one that parses by chance ("TODO: refund(order)", "refund(order) is slow")."""
    text = re.sub(r"^elif\b", "if", text.strip())
    tree = parse_python(text + " pass" if text.endswith(":") else text)
    if tree is None or not tree.body or isinstance(tree.body[0], ast.AnnAssign) and tree.body[0].value is None \
            or isinstance(tree.body[0], ast.Expr) and not isinstance(tree.body[0].value, (ast.Call, ast.Await)):
        return None
    return tree


def subscript_index(node):
    """The index of a subscript, also under Python 3.8 (ast.Index)."""
    index = node.slice
    return index.value if type(index).__name__ == "Index" else index


node_source = getattr(ast, "unparse", ast.dump)   # Python 3.8 has no ast.unparse: the dump keeps names and texts


def subscript_key(subscript_node):
    """The index of x[...]: Python 3.8 wraps it in ast.Index."""
    index_node = subscript_node.slice
    return index_node.value if type(index_node).__name__ == "Index" else index_node


def attribute_chain(node):
    """Names along a call chain: Order.objects.filter(...).first -> ['Order', 'objects', 'filter', 'first']."""
    names = []
    current_node = node
    while True:
        if isinstance(current_node, ast.Call):
            current_node = current_node.func
        elif isinstance(current_node, ast.Attribute):
            names.append(current_node.attr)
            current_node = current_node.value
        elif isinstance(current_node, ast.Name):
            names.append(current_node.id)
            break
        elif isinstance(current_node, ast.Subscript):
            current_node = current_node.value
        else:
            break
    names.reverse()
    return names


def called_name(call_node):
    if isinstance(call_node.func, ast.Attribute):
        return call_node.func.attr
    if isinstance(call_node.func, ast.Name):
        return call_node.func.id
    return ""


def keyword_value(call_node, keyword_name):
    for keyword in call_node.keywords:
        if keyword.arg == keyword_name:
            return keyword.value
    return None


def is_literal_text(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def literal_value(node):
    """Number or text of a literal; None for anything else (True, False, None and a number too long to be written are not constants to extract)."""
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
        operand = node.operand.value
        if isinstance(operand, (int, float)) and not isinstance(operand, bool):
            return None if is_long_number(operand) else -operand
        return None
    if isinstance(node, ast.Constant) and not isinstance(node.value, bool) and node.value is not None and not is_long_number(node.value):
        if isinstance(node.value, (int, float, str)):
            return node.value
    return None


CONSTANT_ARITHMETIC = {ast.Mult: lambda left, right: left * right, ast.Add: lambda left, right: left + right,
                       ast.Sub: lambda left, right: left - right}


def constant_value(node):
    """literal_value, or whole-number arithmetic of literals: REMINDER_DELAY_SECONDS = 15 * 60 is 900."""
    value = literal_value(node)
    if value is not None or not (isinstance(node, ast.BinOp) and type(node.op) in CONSTANT_ARITHMETIC):
        return value
    left, right = constant_value(node.left), constant_value(node.right)
    if not all(isinstance(side, int) for side in (left, right)):
        return None
    value = CONSTANT_ARITHMETIC[type(node.op)](left, right)
    return None if is_long_number(value) else value


def value_kind(value):
    return "text" if isinstance(value, str) else "number"


def function_arguments(arguments):
    """All parameters of a function or lambda, in order: positional-only, positional, *args, keyword-only, **kwargs."""
    items = list(getattr(arguments, "posonlyargs", [])) + list(arguments.args)
    if arguments.vararg is not None:
        items.append(arguments.vararg)
    items += list(arguments.kwonlyargs)
    if arguments.kwarg is not None:
        items.append(arguments.kwarg)
    return items


def iterate_functions(syntax_tree):
    """(qualified name, function node, is module level) for every function and method."""
    def visit(node, prefix, is_module_level):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qualified_name = prefix + child.name
                yield qualified_name, child, is_module_level
                for nested in visit(child, qualified_name + ".", False):
                    yield nested
            elif isinstance(child, ast.ClassDef):
                for nested in visit(child, prefix + child.name + ".", False):
                    yield nested
    for item in visit(syntax_tree, "", True):
        yield item


def node_line_range(node):
    decorators = getattr(node, "decorator_list", [])
    first_line = min([node.lineno] + [decorator.lineno for decorator in decorators])
    return first_line, getattr(node, "end_lineno", node.lineno)


def innermost_function_at(syntax_tree, line_number):
    """Qualified name and node of the innermost function whose lines include line_number."""
    found = (None, None)
    for qualified_name, function_node, _ in iterate_functions(syntax_tree):
        first_line, last_line = node_line_range(function_node)
        if first_line <= line_number <= last_line:
            if found[1] is None or function_node.lineno >= found[1].lineno:
                found = (qualified_name, function_node)
    return found


PARENT_MAPS_KEPT = 64   # parent maps of the last trees: callers of one function are read again for every name
_kept_parent_maps = collections.OrderedDict()   # id(tree) -> (tree, its parent map); the tree is kept, so its id stays


_caches_with_nodes = []


def holds_nodes(cached):
    """For a cached function whose questions or answers are nodes: each of them keeps the whole tree of its file."""
    _caches_with_nodes.append(cached)
    return cached


def forget_nodes():
    """Between two files of a giant project: the answers are asked again when they are needed."""
    for cached in _caches_with_nodes:
        cached.cache_clear()
    _kept_parent_maps.clear()


def calls_to(syntax_tree, name):
    """[ast.Call] of the tree with this last name, in the order of ast.walk(). They are sorted by name once, for a tree that is asked about every caller in it."""
    kept = getattr(syntax_tree, "calls_by_name", None)
    if kept is None:
        kept = syntax_tree.calls_by_name = {}
        for node in ast.walk(syntax_tree):
            if isinstance(node, ast.Call):
                kept.setdefault(called_name(node), []).append(node)
    return kept.get(name, [])


def build_parent_map(syntax_tree):
    """{child: parent} of the tree, kept for the last trees (the trees are never changed after parsing).
    The callers only read the map."""
    kept = _kept_parent_maps.get(id(syntax_tree))
    if kept is not None and kept[0] is syntax_tree:
        _kept_parent_maps.move_to_end(id(syntax_tree))
        return kept[1]
    parent_by_node = {}
    for node in ast.walk(syntax_tree):
        for child in cached_child_nodes(node):
            parent_by_node[child] = node
    _kept_parent_maps[id(syntax_tree)] = (syntax_tree, parent_by_node)
    if len(_kept_parent_maps) > PARENT_MAPS_KEPT:
        _kept_parent_maps.popitem(last=False)
    return parent_by_node


def class_base_names(class_node):
    return [attribute_chain(base)[-1] if attribute_chain(base) else "" for base in class_node.bases]


def iterate_constant_assignments(syntax_tree):
    """(qualified name, value node, statement) of UPPER_CASE assignments at module level and in class bodies."""
    def visit(body, prefix):
        for statement in body:
            if isinstance(statement, ast.ClassDef):
                for item in visit(statement.body, prefix + statement.name + "."):
                    yield item
            elif isinstance(statement, (ast.Assign, ast.AnnAssign)) and statement.value is not None:
                targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
                value_node = statement.value
                if prefix and isinstance(value_node, ast.Tuple) and len(value_node.elts) == 2 \
                        and all(isinstance(element, ast.Constant) for element in value_node.elts):
                    value_node = value_node.elts[0]   # TextChoices: DONE = "done", "Done"
                for target in targets:
                    if isinstance(target, ast.Name) and CONSTANT_NAME_PATTERN.match(target.id):
                        yield prefix + target.id, value_node, statement
    for item in visit(syntax_tree.body, ""):
        yield item


DEFINITION_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def is_literal_value(node):
    """'text', 3, None, {'error': 'Pattern is required'}, ['a', 'b']: a value written out, no name in it."""
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.Dict):
        return all(key is None or is_literal_value(key) for key in node.keys) \
            and all(is_literal_value(value) for value in node.values)
    return isinstance(node, (ast.List, ast.Tuple, ast.Set)) and all(is_literal_value(item) for item in node.elts)


def is_true_constant(node):
    return isinstance(node, ast.Constant) and node.value is True


def is_false_constant(node):
    return isinstance(node, ast.Constant) and node.value is False


def own_nodes(function_node):
    """Nodes of a function body without the bodies of nested functions, classes and lambdas (kept on the node: some
    twenty checks read them for every changed function), in the order of the code: by line, then column, so a
    setdefault(name, node.lineno) of a check keeps the first use. A node without a position (an operator, Load) and a
    node at the same place as its parent come in the order of the walk."""
    try:
        return iter(function_node.review_own_nodes)
    except AttributeError:
        pass
    found, pending = [], list(function_node.body)
    while pending:
        node = pending.pop()
        found.append(node)
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            pending.extend(cached_child_nodes(node))
    found = tuple(sorted(found, key=lambda node: (getattr(node, "lineno", 0), getattr(node, "col_offset", 0))))
    try:
        function_node.review_own_nodes = found
    except AttributeError:
        pass
    return iter(found)


def parameter_names(function_node):
    return [argument.arg for argument in function_arguments(function_node.args)]


def enclosing_node(node, parents, kinds):
    current = parents.get(node)
    while current is not None and not isinstance(current, kinds):
        current = parents.get(current)
    return current


NESTED_SCOPE_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def walk_same_scope(nodes, skipped=NESTED_SCOPE_NODES):
    """Nodes under the statements, without nested functions and classes (their code runs later, or never)."""
    pending = [node for node in nodes if not isinstance(node, skipped)]
    while pending:
        node = pending.pop()
        yield node
        pending.extend(child for child in ast.iter_child_nodes(node) if not isinstance(child, skipped))


def is_constant_value(node):
    """Order.Statuses.DONE, 'done', True, Job.STATUSES.FAILED.value, CaseStatus.triage: a value written in the code
    (a member of an enum class), not taken from the event."""
    if isinstance(node, ast.Constant):
        return True
    chain = attribute_chain(node) if isinstance(node, ast.Attribute) else []
    if len(chain) >= 3 and chain[-1] in ("value", "name"):
        chain = chain[:-1]   # Status.FAILED.value: the text of the member
    return len(chain) >= 2 and (re.match(r"^[A-Z][A-Z0-9_]*$", chain[-1]) is not None
                                or len(chain) == 2 and re.match(r"^[A-Z][a-z0-9]+[A-Z]?\w*$", chain[0]) is not None
                                and chain[0].endswith(("Status", "State", "Stage", "Statuses", "States")))


def decorator_name(decorator):
    chain = attribute_chain(decorator.func if isinstance(decorator, ast.Call) else decorator)
    return chain[-1] if chain else ""
