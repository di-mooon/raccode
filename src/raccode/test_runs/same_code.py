"""Which changed lines of a function do what they did before: only the layout, a comment, the annotation of a local name or the words of a message are new.

In doubt a line does something else: a line left out here is never asked about."""
import ast
import copy
import difflib
import re

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
TELLS = re.compile(r"(?:\w+\.)*(?:logger|logging|log|_logger|_log)\.(?:debug|info|warning|warn|error|exception|critical|fatal|log)$")
TEXT_ARGUMENTS = {"description", "help", "help_text", "verbose_name", "verbose_name_plural", "short_description", "epilog"}
# their texts are only shown; elsewhere a description is a value: filter(description=...)
TAKES_TEXTS = re.compile(r"(?s:.*\.)?(?:ArgumentParser|add_parser|add_argument|add_argument_group|add_mutually_exclusive_group|option|Option|argument|Argument|"
                         r"\w*Field|Query|Path|Body|Header|extend_schema|OpenApiParameter|swagger_auto_schema)$")
PRINTS = re.compile(r"print$|(?:sys|self)\.(?:stdout|stderr)\.write$")
TRANSLATED = re.compile(r"(?:\w+\.)*(?:_|gettext|gettext_lazy|ngettext|ngettext_lazy|pgettext|pgettext_lazy)$")
HARMLESS_CALL = re.compile(r"(?:str|repr|type|isinstance)$")
ONLY_TEXT = re.compile(r"(?s:.*)\.(?:format|join|strip|lower|upper|title)$")   # of a text: thread.join() waits
NEEDS_ALL_NAMES = re.compile(r"(?:locals|vars|dir|eval|exec)$")
MAY_DO = (ast.Await, ast.Yield, ast.YieldFrom, ast.NamedExpr, ast.Subscript, ast.GeneratorExp, ast.ListComp, ast.SetComp, ast.DictComp, ast.Starred)


def has_no_effect(node):
    """Nothing happens when it is computed, as far as the text tells: no unknown call, nothing that may not be there, no iterator read to its end."""
    return not any(isinstance(inner, MAY_DO) or isinstance(inner, ast.Call) and not is_harmless_call(inner) or may_fail(inner) for inner in ast.walk(node))


def may_fail(node):
    """a.b.c when a.b is None, a / b when b is 0. A name and one attribute of it are taken to be there."""
    if isinstance(node, ast.Attribute):
        return isinstance(node.value, ast.Attribute) and ast.unparse(node.value.value) not in ("self", "cls")
    return isinstance(node, ast.BinOp) and not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult)) and not isinstance(node.left, (ast.JoinedStr, ast.Constant))


def is_harmless_call(call):
    name = ast.unparse(call.func)
    return HARMLESS_CALL.match(name) is not None or ONLY_TEXT.match(name) is not None and is_text(call.func.value) and (
        call.func.attr != "join" or all(isinstance(argument, (ast.List, ast.Tuple)) for argument in call.args))


def is_text(node):
    return isinstance(node, (ast.JoinedStr, ast.Constant)) or isinstance(node, ast.Call) and ast.unparse(node.func) in ("str", "repr")


def blocks_of(node):
    """[(name, statements)] of the blocks of a statement."""
    found = [(name, getattr(node, name)) for name in ("body", "orelse", "finalbody") if isinstance(getattr(node, name, None), list) and getattr(node, name)]
    for part in getattr(node, "handlers", ()):
        found.append(("except " + (ast.unparse(part.type) if part.type else ""), part.body))
    for part in getattr(node, "cases", ()):
        found.append(("case {} if {}".format(ast.unparse(part.pattern), ast.unparse(part.guard) if part.guard else ""), part.body))
    return found


def only_tells(statement):
    """A log line, or a condition with nothing else under it."""
    if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant) or isinstance(statement, ast.Pass):
        return True
    if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
        call = statement.value
        return TELLS.match(ast.unparse(call.func)) is not None and all(map(has_no_effect, [*call.args, *(word.value for word in call.keywords)]))
    if isinstance(statement, ast.If):
        return has_no_effect(statement.test) and all(map(only_tells, statement.body + statement.orelse))
    return False


def names_only_told(function):
    """Local names that are read in log lines and nowhere else."""
    told = {id(inner) for node in ast.walk(function) if isinstance(node, ast.stmt) and only_tells(node) for inner in ast.walk(node)}
    read = {}
    if any(isinstance(node, ast.Call) and NEEDS_ALL_NAMES.match(ast.unparse(node.func)) for node in ast.walk(function)):
        return set()
    for node in ast.walk(function):
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Store):
            read.setdefault(node.id, []).append(id(node) in told)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            read.update({name: [False] for name in node.names})
    return {name for name, places in read.items() if all(places)}


class WithoutWords(ast.NodeTransformer):
    """The same code without the annotations of local names and without the words a person reads."""

    def visit_ClassDef(self, node):   # its annotations are fields
        return node

    def visit_AnnAssign(self, node):
        self.generic_visit(node)
        return node if node.value is None or not isinstance(node.target, ast.Name) else ast.Assign([node.target], node.value)

    def visit_Raise(self, node):
        if isinstance(node.exc, ast.Call):
            node.exc.args = [without_text(argument) for argument in node.exc.args]
        return self.generic_visit(node)

    def visit_Call(self, node):
        if TRANSLATED.match(ast.unparse(node.func)):
            node.args = [without_text(argument) for argument in node.args]
        elif PRINTS.match(ast.unparse(node.func)) and not any(word.arg == "file" for word in node.keywords):
            node.args = [without_text(argument) for argument in node.args]
        for word in node.keywords:
            if word.arg in TEXT_ARGUMENTS and (TAKES_TEXTS.match(ast.unparse(node.func)) or is_explained(node, word.value)):
                word.value = without_text(word.value)
        return self.generic_visit(node)


def is_explained(call, node):
    """Whole sentences in the call of a class: an option that explains itself, not a value that is looked for."""
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value.split()) >= 8 and re.match(r"(?:\w+\.)*[A-Z]\w*$", ast.unparse(call.func)) is not None


def without_text(node):
    """Only a text with a blank in it: "not_found" is a code that a program compares, f"/users/{name}" an address."""
    if isinstance(node, ast.JoinedStr):
        if not any(isinstance(value, ast.Constant) and re.search(r"\s", str(value.value).strip() if len(node.values) == 1 else str(value.value)) for value in node.values):
            return node
        node.values = [value for value in node.values if not isinstance(value, ast.Constant)]
    elif isinstance(node, ast.Constant) and isinstance(node.value, str) and re.search(r"\s", node.value.strip()):
        return ast.Constant("")
    elif isinstance(node, ast.BinOp):
        node.left, node.right = without_text(node.left), without_text(node.right)
    return node


def written(node):
    return ast.dump(WithoutWords().visit(copy.deepcopy(node)))


def head_of(node):
    """The statement without its blocks."""
    head = copy.copy(node)
    for name in ("body", "orelse", "finalbody", "handlers", "cases"):
        if hasattr(head, name):
            setattr(head, name, [])
    return head


def signature_of(function):
    """The head of the changed function. Its annotations count when somebody may read them: a decorator, a default like Depends(...)."""
    head = copy.deepcopy(head_of(function))
    defaults = [*head.args.defaults, *filter(None, head.args.kw_defaults)]
    if not head.decorator_list and not any(isinstance(inner, ast.Call) for default in defaults for inner in ast.walk(default)):
        head.returns = None
        for argument in ast.walk(head.args):
            if isinstance(argument, ast.arg):
                argument.annotation = None
    return written(head)


def units_of(function):
    """[(first line, last line, what it does and under which conditions)] of the statements that do more than tell."""
    found, told = [], names_only_told(function)

    def visit(body, around):
        for node in body:
            if only_tells(node) or isinstance(node, ast.Assign) and has_no_effect(node.value) and all(
                    isinstance(target, ast.Name) and target.id in told for target in node.targets):
                continue
            blocks = [] if isinstance(node, ast.ClassDef) else blocks_of(node)   # a class inside: one piece, its annotations are fields
            head = written(head_of(node) if blocks else node)
            last = max(node.lineno, min(statements[0].lineno for _name, statements in blocks) - 1) if blocks else node.end_lineno
            found.append((node.lineno, last, (around, head)))
            for part in [*getattr(node, "handlers", ()), *getattr(node, "cases", ())]:   # which error, which value: also with nothing under it
                first = getattr(part, "lineno", getattr(getattr(part, "pattern", None), "lineno", node.lineno))
                kind = ast.unparse(part.type) if getattr(part, "type", None) else "{} if {}".format(ast.unparse(part.pattern), part.guard and ast.unparse(part.guard)) if hasattr(part, "pattern") else ""
                found.append((first, max(first, part.body[0].lineno - 1), (around, head, kind)))
            for name, statements in blocks:
                visit(statements, (*around, (name, head)))
    visit(function.body, ())
    return found


def lines_that_do_other(function, before, changed):
    """The changed lines whose statements are not the ones of before. All of them when only a statement that is gone made the difference."""
    now, old = units_of(function), units_of(before)
    same = difflib.SequenceMatcher(None, [unit[2] for unit in old], [unit[2] for unit in now], autojunk=False).get_matching_blocks()
    kept = {position for block in same for position in range(block.b, block.b + block.size)}
    other = {line for position, (first, last, _what) in enumerate(now) if position not in kept for line in range(first, last + 1)}
    is_same = len(kept) == len(now) == len(old) and signature_of(function) == signature_of(before)
    return changed & other or (set() if is_same else set(changed))
