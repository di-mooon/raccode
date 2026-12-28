"""Python front end of the search of copies: functions of a file as statement trees (a module of clones/api.py,
).

The syntax tree is only read: other checks read the same one.
"""
import ast
import collections
import functools
import string

from raccode.clones.tree import (
    EMPTY, Node, NormalForm, Step, Unit, any_of, choice, compared, glued_text, joined, label_id, negated, read_once, tree_numbers,
)
from raccode.model.base import all_nodes, listed_nodes

FUNCTION_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef)
NO_FUNCTION = ast.parse("def fields(): pass").body[0]   # the fields of a class are expressions outside any function
LOG_METHODS = {"debug", "info", "warning", "error", "critical", "exception"}
REWRITTEN_TYPES = (ast.For, ast.AsyncFor, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
PLAIN_DECORATORS = {"staticmethod", "classmethod"}
NEVER_TEMPORARY = 2   # counted as written twice: a parameter, the name of an except or of a nested function


def own_body(function):
    """Statements without the docstring."""
    body = function.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        return body[1:]
    return body


def parameter_nodes(arguments):
    return [*arguments.posonlyargs, *arguments.args, *([arguments.vararg] if arguments.vararg else []),
            *arguments.kwonlyargs, *([arguments.kwarg] if arguments.kwarg else [])]


def iterate_units(syntax_tree):
    """(node, qualified name, class node or None, is nested in a function) of every function of the file."""
    pending = [(syntax_tree, "", None, False)]
    while pending:
        node, prefix, owner, is_nested = pending.pop()
        for child in reversed(list(ast.iter_child_nodes(node))):
            if isinstance(child, ast.ClassDef):
                pending.append((child, prefix + child.name + ".", child, is_nested))
            elif isinstance(child, FUNCTION_TYPES):
                yield child, prefix + child.name, owner if isinstance(node, ast.ClassDef) else None, is_nested
                pending.append((child, prefix + child.name + ".", None, True))
            elif isinstance(child, (ast.stmt, ast.ExceptHandler, ast.match_case)):
                pending.append((child, prefix, owner, is_nested))


def units_of(syntax_tree, file_path):
    """Units of every function of the file and of the fields of every class, in the order of their lines."""
    units = [fields_unit(node, name, file_path) for node, name in iterate_classes(syntax_tree)]
    for function, name, owner, is_nested in iterate_units(syntax_tree):
        first_line = min([function.lineno, *[decorator.lineno for decorator in function.decorator_list]])
        units.append(Unit(name, file_path, first_line, function.end_lineno, "method" if owner is not None else "function",
                          name.rsplit(".", 1)[0] if owner is not None else "", functools.partial(content_of, function),
                          is_nested))
    return sorted(units, key=lambda unit: unit.line)


def content_of(function):
    form = FunctionForm(function)
    return form.parameters, form.steps, functools.partial(function_marks, function)


def wide_steps(function):
    """The normal form that asks only whether two whole functions are equal; None where it is the same as the usual one."""
    if not any(isinstance(node, REWRITTEN_TYPES) or is_log_with_values(node) for node in all_nodes(function)):
        return None
    return FunctionForm(function, is_wide=True).steps


def is_log_with_values(node):
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in LOG_METHODS and len(node.args) > 1


def function_marks(function):
    """async: it awaits, so a function that does not cannot do its work; coroutine: written as async def, also without an
    await: a plain function that calls it gets no result; super: it calls the method it overrides;
    stub: abstract or without a body; decorated: a call of it does more than its body (a check of access, a task, a
    route); @<number>: the text of the decorators; =<number>: the whole of wide_steps."""
    marks = {"coroutine"} if isinstance(function, ast.AsyncFunctionDef) else set()
    for node in all_nodes(function):
        if isinstance(node, (ast.Await, ast.AsyncFor, ast.AsyncWith)):
            marks.add("async")
        elif isinstance(node, ast.Attribute) and node.attr == function.name and isinstance(node.value, ast.Call) \
                and isinstance(node.value.func, ast.Name) and node.value.func.id == "super":
            marks.add("super")
    if any(isinstance(item, (ast.Name, ast.Attribute)) and (getattr(item, "id", "") or getattr(item, "attr", "")).startswith(
            "abstract") for item in function.decorator_list):
        marks.add("stub")
    if any(getattr(item, "id", "") not in PLAIN_DECORATORS for item in function.decorator_list):
        marks.update(("decorated", "@{}".format(label_id(" ".join(map(ast.dump, function.decorator_list))))))
    steps = wide_steps(function)
    if steps is not None:
        marks.add("={}".format(tree_numbers(steps)[2]))
    return marks


def iterate_classes(syntax_tree):
    """(node, qualified name) of every class outside of functions."""
    pending = [(syntax_tree, "")]
    while pending:
        node, prefix = pending.pop()
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                yield child, prefix + child.name
                pending.append((child, prefix + child.name + "."))
            elif isinstance(child, (ast.If, ast.Try)):
                pending.append((child, prefix))


def fields_unit(node, name, file_path):
    """The fields of a class as a unit of kind "class": size: int = 3 is a step "field" with the value "size"."""
    form, steps = FunctionForm(NO_FUNCTION), []
    for statement in node.body:
        targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target] \
            if isinstance(statement, ast.AnnAssign) else []
        kids = form.expressions([item for item in (getattr(statement, "annotation", None), statement.value)
                                 if item is not None]) if targets else ()
        steps.extend(Step("field", target.id, kids, statement.lineno, (), statement.end_lineno)
                     for target in targets if isinstance(target, ast.Name))
    line = min([node.lineno, *[decorator.lineno for decorator in node.decorator_list]])
    return Unit(name, file_path, line, node.end_lineno, "class", "", lambda: ((), steps, frozenset))


def classes_of(syntax_tree):
    """[name, line, end line, names of the bases as written] of every class."""
    return [[name, node.lineno, node.end_lineno, [ast.unparse(base) for base in node.bases
                                                  if isinstance(base, (ast.Name, ast.Attribute))]]
            for node, name in iterate_classes(syntax_tree)]


class FunctionForm:
    """parameters and steps (the normal form) of one function."""

    def __init__(self, function, is_wide=False):
        self.is_wide = is_wide   # clones/tree.py, NormalForm
        self.parameters = [argument.arg for argument in parameter_nodes(function.args)]
        self.loads, self.stores, self.locals = collections.Counter(), collections.Counter(), set(self.parameters)
        self.collect_names(function)
        self.steps = NormalForm(self.block(own_body(function)), self.loads, self.stores, is_wide).steps

    def collect_names(self, function):
        outside, stores = set(), self.stores
        for statement in function.body:
            for node in (statement, *listed_nodes(statement)):
                if isinstance(node, ast.Name):
                    if isinstance(node.ctx, ast.Load):
                        self.loads[node.id] += 1
                    else:
                        stores[node.id] += 1
                elif isinstance(node, ast.arg):
                    stores[node.arg] += NEVER_TEMPORARY
                elif isinstance(node, ast.ExceptHandler):
                    if node.name:
                        stores[node.name] += NEVER_TEMPORARY
                elif isinstance(node, FUNCTION_TYPES):
                    stores[node.name] += NEVER_TEMPORARY
                elif isinstance(node, (ast.MatchAs, ast.MatchStar)):
                    if node.name:
                        stores[node.name] += 1
                elif isinstance(node, ast.MatchMapping):
                    if node.rest:
                        stores[node.rest] += 1
                elif isinstance(node, (ast.Global, ast.Nonlocal)):
                    outside.update(node.names)
        self.locals.update(stores)
        self.locals -= outside
        for name in self.parameters:
            stores[name] += NEVER_TEMPORARY

    # ---- expressions ----
    def expression(self, node):
        if node is None:
            return EMPTY
        method = getattr(self, "of_" + type(node).__name__.lower(), None)
        if method is not None:
            return method(node)
        return Node(type(node).__name__, "", self.expressions(
            kid for kid in ast.iter_child_nodes(node) if isinstance(kid, ast.expr)), node.lineno)

    def expressions(self, nodes):
        return [self.expression(node) for node in nodes]

    def local(self, name, line):
        return Node("local", name, (), line)

    def of_name(self, node):
        return Node("local" if node.id in self.locals else "global", node.id, (), node.lineno)

    def of_constant(self, node):
        return Node("const", repr(node.value), (), node.lineno)

    def of_await(self, node):
        return self.expression(node.value)

    def of_attribute(self, node):
        return Node("attr", node.attr, (self.expression(node.value),), node.lineno)

    def of_starred(self, node):
        return Node("star", "", (self.expression(node.value),), node.lineno)

    def of_subscript(self, node):
        return Node("item", "", (self.expression(node.value), self.expression(node.slice)), node.lineno)

    def of_slice(self, node):
        return Node("slice", "", self.expressions((node.lower, node.upper, node.step)), node.lineno)

    def of_dict(self, node):
        return Node("dict", "", [Node("pair", "", (self.expression(key), self.expression(value)), value.lineno)
                                 for key, value in zip(node.keys, node.values)], node.lineno)

    def of_list(self, node):
        return Node("list", "", self.expressions(node.elts), node.lineno)

    def of_tuple(self, node):
        return Node("tuple", "", self.expressions(node.elts), node.lineno)

    def of_set(self, node):
        return Node("set", "", self.expressions(node.elts), node.lineno)

    def of_lambda(self, node):
        return Node("lambda", "", [*[self.local(argument.arg, node.lineno) for argument in parameter_nodes(node.args)],
                                   self.expression(node.body)], node.lineno)

    def of_boolop(self, node):
        return joined("and" if isinstance(node.op, ast.And) else "or", self.expressions(node.values), node.lineno)

    def of_unaryop(self, node):
        operand = self.expression(node.operand)
        if isinstance(node.op, ast.Not):
            return negated(operand)
        if isinstance(node.op, ast.USub) and operand.kind == "const":
            return Node("const", "-" + operand.value, (), node.lineno)
        return Node("unary", type(node.op).__name__, (operand,), node.lineno)

    def of_compare(self, node):
        """0 < x < 9 is 0 < x and x < 9."""
        parts, left = [], self.expression(node.left)
        for operator, comparator in zip(node.ops, node.comparators):
            right = self.expression(comparator)
            parts.append(compared(type(operator).__name__, left, right, node.lineno))
            left = right
        return joined("and", parts, node.lineno)

    def of_ifexp(self, node):
        return choice(*self.expressions((node.test, node.body, node.orelse)), node.lineno)

    def of_joinedstr(self, node):
        parts = []
        for value in node.values:
            if isinstance(value, ast.Constant):
                parts.append(str(value.value))
            else:
                inner = self.expression(value.value)
                spec = ast.unparse(value.format_spec) if value.format_spec is not None else ""
                parts.append(Node("format", spec, (inner,), inner.line) if spec else inner)
        return glued_text(parts, node.lineno)

    def of_binop(self, node):
        left, line = node.left, node.lineno
        if isinstance(node.op, ast.Mod) and is_text(left):
            text = self.percent_text(left.value, node.right.elts if isinstance(node.right, ast.Tuple) else [node.right], line)
            if text is not None:
                return text
        if isinstance(node.op, ast.Add):
            operands = added_operands(node)
            if any(isinstance(operand, ast.JoinedStr) or is_text(operand) for operand in operands):
                return glued_text([operand.value if is_text(operand) else self.expression(
                    operand.args[0] if is_text_call(operand) else operand) for operand in operands], line)
        return Node("binary", type(node.op).__name__, (self.expression(left), self.expression(node.right)), line)

    def percent_text(self, template, values, line):
        """"%s of %s" % (a, b) as a text with values; None when a field is not a plain one."""
        pieces = template.replace("%d", "%s").split("%s")
        if len(pieces) != len(values) + 1 or any("%" in piece for piece in pieces) or any(isinstance(value, ast.Starred) for value in values):
            return None
        parts = [pieces[0]]
        for value, piece in zip(values, pieces[1:]):
            parts.extend((self.expression(value), piece))
        return glued_text(parts, line)

    def formatted(self, template, node):
        """"{} of {name}".format(a, name=b) as a text with values; None when a field is not a plain one."""
        by_name, parts, position = {keyword.arg: keyword.value for keyword in node.keywords}, [], 0
        try:
            fields = list(string.Formatter().parse(template))
        except ValueError:
            return None
        for words, field, spec, conversion in fields:
            parts.append(words)
            if field is None:
                continue
            if spec or conversion:
                return None
            if field == "" or field.isdigit():
                index = int(field) if field else position
                position += 1
                if index >= len(node.args) or isinstance(node.args[index], ast.Starred):
                    return None
                parts.append(self.expression(node.args[index]))
            elif field in by_name:
                parts.append(self.expression(by_name[field]))
            else:
                return None
        return glued_text(parts, node.lineno)

    def of_call(self, node):
        function = node.func
        if isinstance(function, ast.Attribute) and function.attr == "format" and is_text(function.value):
            text = self.formatted(function.value.value, node)
            if text is not None:
                return text
        if isinstance(function, ast.Name) and function.id not in self.locals:
            literal = self.collection_call(function.id, node)
            if literal is not None:
                return literal
        positional = None
        if self.is_wide and isinstance(function, ast.Attribute) and function.attr in LOG_METHODS and len(node.args) > 1 and is_text(node.args[0]):
            text = self.percent_text(node.args[0].value, node.args[1:], node.lineno)   # log.info("of %s", name) is log.info(f"of {name}")
            positional = None if text is None else [text]
        positional = self.expressions(node.args) if positional is None else positional
        named = [Node("kw", keyword.arg or "**", (self.expression(keyword.value),), keyword.value.lineno)
                 for keyword in node.keywords]
        if isinstance(function, ast.Attribute) and function.attr == "get" and len(positional) == 2 \
                and positional[1].kind == "const" and positional[1].value == "None":
            positional.pop()   # row.get("size", None) is row.get("size")
        if len(positional) == 1 and not named and positional[0].kind == "comp" and isinstance(function, ast.Name) and function.id == "any" \
                and function.id not in self.locals:
            element, *clauses = positional[0].kids
            return any_of(element, clauses, node.lineno)
        called = self.expression(function)
        if positional:
            positional[0] = read_once(called, positional[0])
        return Node("call", "", (called, *positional, *named), node.lineno)

    def collection_call(self, name, node):
        """dict(a=1) as {"a": 1}, list() as [], list(x for x in y) as [x for x in y]."""
        line = node.lineno
        if name == "dict" and not node.args and all(keyword.arg for keyword in node.keywords):
            return Node("dict", "", [Node("pair", "", (Node("const", repr(keyword.arg), (), keyword.value.lineno),
                                                       self.expression(keyword.value)), keyword.value.lineno)
                                     for keyword in node.keywords], line)
        if name == "dict" and len(node.args) == 1 and not node.keywords and isinstance(node.args[0], (ast.GeneratorExp, ast.ListComp)) \
                and isinstance(node.args[0].elt, ast.Tuple) and len(node.args[0].elt.elts) == 2 \
                and not any(isinstance(item, ast.Starred) for item in node.args[0].elt.elts):
            return self.comprehension("dict", node.args[0].elt.elts, node.args[0].generators, line)
        if name in ("list", "tuple", "set") and not node.keywords:
            if not node.args:
                return Node(name, "", (), line)
            if len(node.args) == 1 and isinstance(node.args[0], (ast.GeneratorExp, ast.ListComp)):
                return Node("comp", name, self.expression(node.args[0]).kids, line)
        return None

    def comprehension(self, value, elements, generators, line):
        clauses = []
        for generator in generators:
            conditions = []
            for condition in generator.ifs:
                test = self.expression(condition)
                conditions.extend(test.kids if test.kind == "and" else (test,))
            clauses.append(Node("gen", "", (self.expression(generator.target), self.expression(generator.iter),
                                            *conditions), line))
        return Node("comp", value, (*self.expressions(elements), *clauses), line)

    def of_listcomp(self, node):
        return self.comprehension("list", [node.elt], node.generators, node.lineno)

    def of_setcomp(self, node):
        return self.comprehension("set", [node.elt], node.generators, node.lineno)

    def of_generatorexp(self, node):
        return self.comprehension("", [node.elt], node.generators, node.lineno)

    def of_dictcomp(self, node):
        return self.comprehension("dict", [node.key, node.value], node.generators, node.lineno)

    def of_namedexpr(self, node):
        return Node("walrus", "", (self.expression(node.target), self.expression(node.value)), node.lineno)

    # ---- statements ----
    def block(self, statements):
        return [step for statement in statements for step in self.statement(statement)]

    def statement(self, statement):
        method = getattr(self, "do_" + type(statement).__name__.lower(), None)
        if method is not None:
            return method(statement)
        return [self.step(statement, type(statement).__name__.lower(), self.expressions(
            kid for kid in ast.iter_child_nodes(statement) if isinstance(kid, ast.expr)))]

    @staticmethod
    def step(statement, kind, kids=(), blocks=(), value=""):
        return Step(kind, value, kids, statement.lineno, blocks, statement.end_lineno)

    @staticmethod
    def do_pass(statement):
        return []

    do_import = do_importfrom = do_global = do_nonlocal = do_pass

    def do_expr(self, statement):
        return [] if isinstance(statement.value, ast.Constant) \
            else [self.step(statement, "do", (self.expression(statement.value),))]

    def do_return(self, statement):
        is_empty = statement.value is None or isinstance(statement.value, ast.Constant) and statement.value.value is None
        return [self.step(statement, "return", () if is_empty else (self.expression(statement.value),))]

    def do_if(self, statement):
        return [self.step(statement, "if", (self.expression(statement.test),), (
            ("then", self.block(statement.body)), ("else", self.block(statement.orelse))))]

    def do_annassign(self, statement):
        return [] if statement.value is None else [
            self.step(statement, "assign", self.expressions((statement.target, statement.value)))]

    def do_assign(self, statement):
        target, value = statement.targets[0], statement.value
        if len(statement.targets) == 1 and isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple) \
                and len(target.elts) == len(value.elts) and all(isinstance(item, ast.Name) for item in target.elts) \
                and not {item.id for item in target.elts} & {item.id for item in ast.walk(value)
                                                             if isinstance(item, ast.Name)} \
                and not any(isinstance(item, ast.Starred) for item in value.elts):
            return [self.step(statement, "assign", self.expressions(pair)) for pair in zip(target.elts, value.elts)]
        if len(statement.targets) == 1 and isinstance(value, ast.BinOp):   # total = total + x is total += x
            own, left = self.expression(target), self.expression(value.left)
            if own.key == left.key and (own.kind != "local" or own.value == left.value):
                if own.kind == "local":
                    self.loads[own.value] -= 1
                return [self.step(statement, "augment", (own, self.expression(value.right)), (),
                                  type(value.op).__name__)]
        return [self.step(statement, "assign", self.expressions([*statement.targets, value]))]

    def do_augassign(self, statement):
        if isinstance(statement.target, ast.Name):
            self.stores[statement.target.id] += 1   # total += x reads the name too: never a temporary one
        return [self.step(statement, "augment", self.expressions((statement.target, statement.value)), (),
                          type(statement.op).__name__)]

    def do_for(self, statement):
        return [self.step(statement, "for", self.expressions((statement.target, statement.iter)), (
            ("loop", self.block(statement.body)), ("after", self.block(statement.orelse))))]

    do_asyncfor = do_for

    def do_while(self, statement):
        return [self.step(statement, "while", (self.expression(statement.test),), (
            ("loop", self.block(statement.body)), ("after", self.block(statement.orelse))))]

    def do_with(self, statement):
        steps = self.block(statement.body)
        for item in reversed(statement.items):
            kids = [self.expression(item.context_expr)]
            if item.optional_vars is not None:
                kids.append(self.expression(item.optional_vars))
            steps = [Step("with", "", kids, item.context_expr.lineno, (("with", steps),), statement.end_lineno)]
        return steps

    do_asyncwith = do_with

    def do_try(self, statement):
        handlers = []
        for handler in statement.handlers:
            kinds = self.expression(handler.type)
            if kinds.kind == "tuple":
                kinds = Node("set", "", kinds.kids, kinds.line)
            name = [self.local(handler.name, handler.lineno)] if handler.name and self.loads[handler.name] else []
            handlers.append(Step("except", "", (kinds, *name), handler.lineno, (("except", self.block(handler.body)),),
                                 handler.end_lineno))
        last = [Step("finally", "", (), statement.finalbody[0].lineno, (("finally", self.block(statement.finalbody)),),
                     statement.end_lineno)] if statement.finalbody else []
        return [self.step(statement, "try", (), (("try", self.block([*statement.body, *statement.orelse])),
                                                 ("handlers", handlers), ("last", last)))]

    do_trystar = do_try

    def do_functiondef(self, statement):
        line = statement.lineno
        parameters = [self.local(argument.arg, line) for argument in parameter_nodes(statement.args)]
        return [self.step(statement, "def", (self.local(statement.name, line), Node("tuple", "", parameters),
                                             *self.expressions(statement.decorator_list)),
                          (("def", self.block(own_body(statement))),))]

    do_asyncfunctiondef = do_functiondef

    def do_classdef(self, statement):
        return [self.step(statement, "class", self.expressions(statement.bases),
                          (("class", self.block(statement.body)),), statement.name)]

    def do_match(self, statement):
        """A match is a chain of if: case 1 is subject == 1, case Point(x=0) is isinstance(subject, Point) and
        subject.x == 0; a name in a pattern is an assignment."""
        subject, rejected = self.expression(statement.subject), []
        for case in reversed(statement.cases):
            tests, names = [], []
            self.pattern(case.pattern, subject, tests, names)
            if case.guard is not None:
                tests.append(self.expression(case.guard))
            body = [*names, *self.block(case.body)]
            line = case.pattern.lineno
            rejected = body if not tests else [
                Step("if", "", (joined("and", tests, line),), line, (("then", body), ("else", rejected)),
                     statement.end_lineno)]
        return rejected

    def pattern(self, pattern, subject, tests, names):
        line = pattern.lineno

        def part(position):
            return Node("item", "", (subject, Node("const", str(position), (), line)), line)
        if isinstance(pattern, ast.MatchValue):
            tests.append(compared("Eq", subject, self.expression(pattern.value), line))
        elif isinstance(pattern, ast.MatchSingleton):
            tests.append(Node("Is", "", (subject, Node("const", repr(pattern.value), (), line)), line))
        elif isinstance(pattern, ast.MatchAs):
            if pattern.pattern is not None:
                self.pattern(pattern.pattern, subject, tests, names)
            if pattern.name:
                names.append(Step("assign", "", (self.local(pattern.name, line), subject), line))
        elif isinstance(pattern, ast.MatchOr):
            choices = []
            for option in pattern.patterns:
                inner = []
                self.pattern(option, subject, inner, names)
                choices.extend([joined("and", inner, line)] if inner else [])
            if choices and all(option.kind == "Eq" for option in choices):
                tests.append(Node("In", "", (subject, Node("set", "", [option.kids[1] for option in choices], line)), line))
            elif choices:
                tests.append(joined("or", choices, line))
        elif isinstance(pattern, ast.MatchClass):
            tests.append(Node("call", "", (Node("global", "isinstance", (), line), subject, self.expression(pattern.cls)),
                              line))
            for position, inner in enumerate(pattern.patterns):
                self.pattern(inner, part(position), tests, names)
            for name, inner in zip(pattern.kwd_attrs, pattern.kwd_patterns):
                self.pattern(inner, Node("attr", name, (subject,), line), tests, names)
        elif isinstance(pattern, ast.MatchMapping):
            for key, inner in zip(map(self.expression, pattern.keys), pattern.patterns):
                tests.append(Node("In", "", (key, subject), line))
                self.pattern(inner, Node("item", "", (subject, key), line), tests, names)
        elif isinstance(pattern, ast.MatchSequence):
            for position, inner in enumerate(pattern.patterns):
                if not isinstance(inner, ast.MatchStar):
                    self.pattern(inner, part(position), tests, names)


def is_text(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def is_text_call(node):
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "str" \
        and len(node.args) == 1 and not node.keywords


def added_operands(node):
    """a + b + c as [a, b, c]"""
    operands, pending = [], [node]
    while pending:
        current = pending.pop()
        if isinstance(current, ast.BinOp) and isinstance(current.op, ast.Add):
            pending.extend((current.right, current.left))
        else:
            operands.append(current)
    return operands
