"""Repairs a program can write into the code of a finding: change(case) -> Variant whose lines hold the repaired code.

They make the "correct neighbour" of a real finding: the smallest right change, everything else as people wrote it.
A sub-rule needs at least two; what takes more understanding than this stands in ci/rule_forms/pairs/ by hand."""
import ast
import re

from rule_forms.case import Case
from rule_forms.source import BUILTINS, FUNCTIONS, LOOPS, Edit, free_names, fresh_name, grouped, is_load, need, own_nodes


def only(found):
    need(len(found) == 1)
    return found[0]


def nodes_at(case, *kinds):
    """Nodes of the statement of the finding that touch its line, the statement itself included; not the blocks below it."""
    pending, found = [case.statement], []
    while pending:
        node = pending.pop()
        if isinstance(node, kinds) and node.lineno <= case.line <= node.end_lineno:
            found.append(node)
        for name, value in ast.iter_fields(node):
            if name in ("body", "orelse", "finalbody", "handlers") and isinstance(value, list):
                continue
            pending += [item for item in (value if isinstance(value, list) else [value]) if isinstance(item, ast.AST)]
    return found


def replaced(case, name, node, new, *more):
    return case.variant(name, [*more, Edit(case.text.start(node), case.text.end(node), new)])


def lines_before(case, statement, *lines):
    text = case.text
    start = text.line_start(statement)
    indent = text.indent(statement)
    return Edit(start, start, "".join(indent + line + "\n" for line in lines), False)


# ---------- COUNT_FOR_EXISTS ----------

def counted(case):
    """(comparison, source of the queryset, is the answer "there are none") of rows.count() > 0 and its like."""
    for node in nodes_at(case, ast.Compare):
        left, right, sign = node.left, node.comparators[0], type(node.ops[0])
        if isinstance(left, ast.Constant):
            left, right = right, left
            sign = {ast.Lt: ast.Gt, ast.Gt: ast.Lt, ast.LtE: ast.GtE, ast.GtE: ast.LtE}.get(sign, sign)
        if len(node.ops) == 1 and isinstance(right, ast.Constant) and isinstance(left, ast.Call) \
                and isinstance(left.func, ast.Attribute) and left.func.attr == "count" and not left.args:
            some = {(ast.Gt, 0), (ast.NotEq, 0), (ast.GtE, 1)}
            none = {(ast.Eq, 0), (ast.Lt, 1), (ast.LtE, 0)}
            need((sign, right.value) in some | none)
            rows = grouped(case.text, left.func.value)
            return node, "({})".format(rows) if "\n" in rows else rows, (sign, right.value) in none
    need(False)


def exists(case):
    node, rows, is_none = counted(case)
    return replaced(case, "exists()", node, "{}{}.exists()".format("not " if is_none else "", rows))


def exists_in_a_name(case):
    node, rows, is_none = counted(case)
    need(not isinstance(case.statement, LOOPS))
    name = fresh_name(case.text, "has_rows")
    return replaced(case, "exists() in a name", node, ("not " if is_none else "") + name,
                    lines_before(case, case.statement, "{} = {}.exists()".format(name, rows)))


def number_is_needed(case):
    """The number itself is shown as well: one count() answers both questions."""
    node, rows, _ = counted(case)
    need(not isinstance(case.statement, LOOPS))
    name = fresh_name(case.text, "number")
    sign = case.text.between(case.text.end(node.left), case.text.start(node.comparators[0]))
    need(isinstance(node.left, ast.Call))
    return replaced(case, "the number is used too", node, "{}{}{}".format(name, sign, case.text.of(node.comparators[0])),
                    lines_before(case, case.statement, "{} = {}.count()".format(name, rows), "print({})".format(name)))


# ---------- HTTP_WITHOUT_TIMEOUT ----------

def request_of(case):
    calls = [node for node in nodes_at(case, ast.Call) if isinstance(node.func, ast.Attribute) and node.func.lineno <= case.line
             and node.func.attr in ("get", "post", "put", "patch", "delete", "head", "options", "request")]
    return only(calls)


def opening_call(case):
    """urlopen(...), smtplib.SMTP(...), imaplib.IMAP4_SSL(...)"""
    named = [(node, ast.unparse(node.func).split(".")[-1]) for node in nodes_at(case, ast.Call) if isinstance(node.func, (ast.Name, ast.Attribute))]
    return only([node for node, name in named if name == "urlopen" or re.match(r"(?:SMTP|IMAP4|POP3|FTP|HTTPS?Connection|Telnet)", name)])


def opened_with_timeout(case):
    return case.variant("timeout=10", [with_argument(case, opening_call(case), "timeout=10")])


def opened_with_setting(case):
    return case.variant("timeout from the settings", [case.import_edit("from settings import OPEN_TIMEOUT"),
                                                      with_argument(case, opening_call(case), "timeout=OPEN_TIMEOUT")])


def with_argument(case, call, argument):
    inside = case.text.between(case.text.end(call.func), case.text.end(call) - 1).strip()
    comma = "" if inside == "(" or inside.endswith(",") else ", "
    place = case.text.end(call) - 1
    return Edit(place, place, comma + argument)


def timeout_number(case):
    return case.variant("timeout=10", [with_argument(case, request_of(case), "timeout=10")])


def timeout_pair(case):
    return case.variant("timeout=(3, 30)", [with_argument(case, request_of(case), "timeout=(3, 30)")])


def timeout_constant(case):
    name = fresh_name(case.text, "REQUEST_TIMEOUT")
    first = next(item for item in case.text.tree.body if not isinstance(item, (ast.Import, ast.ImportFrom, ast.Expr)))
    need(first.lineno <= case.line)
    start = case.text.line_start(first)
    return case.variant("timeout from a constant", [Edit(start, start, "{} = 10\n".format(name), False),
                                                    with_argument(case, request_of(case), "timeout=" + name)])


# ---------- QUERY_IN_LOOP/get-per-row ----------

def lookup_of(case):
    """(call, model, field, value, loop) of Model.objects.get(field=value) in a for loop of the function."""
    calls = [node for node in nodes_at(case, ast.Call) if isinstance(node.func, ast.Attribute) and node.func.attr == "get"
             and not node.args and len(node.keywords) == 1 and node.keywords[0].arg in ("pk", "id")
             and ast.unparse(node.func.value).endswith(".objects")]
    call = only(calls)
    loop = next((item for item in case.text.ancestors(case.statement) if isinstance(item, LOOPS + FUNCTIONS)), None)
    need(isinstance(loop, ast.For))
    rows = case.text.of(loop.iter)   # it is read once more before the loop: a name or a query, not a call that does something
    need(not isinstance(loop.iter, ast.Call) or ".objects." in rows or rows.endswith((".all()", ".iterator()")))
    known = {node.id for node in ast.walk(loop.target) if isinstance(node, ast.Name)}
    names = {node.id for node in ast.walk(call.keywords[0].value) if is_load(node)}
    need(names and names <= known)
    return call, case.text.of(call.func.value), case.text.of(call.keywords[0].value), loop


def loaded_before(case):
    call, manager, value, loop = lookup_of(case)
    name = fresh_name(case.text, "rows_by_key")
    keys = "[{} for {} in {}]".format(value, case.text.of(loop.target), case.text.of(loop.iter))
    return replaced(case, "in_bulk before the loop", call, "{}[{}]".format(name, value),
                    lines_before(case, loop, "{} = {}.in_bulk({})".format(name, manager, keys)))


def loaded_into_a_dict(case):
    call, manager, value, loop = lookup_of(case)
    name = fresh_name(case.text, "rows_by_key")
    keys = "[{} for {} in {}]".format(value, case.text.of(loop.target), case.text.of(loop.iter))
    return replaced(case, "a dict of the rows before the loop", call, "{}[{}]".format(name, value),
                    lines_before(case, loop, "{0} = {{row.pk: row for row in {1}.filter(pk__in={2})}}".format(name, manager, keys)))


# ---------- DEAD_CHECK/never ----------

def condition_of(case):
    statement = case.statement
    need(isinstance(statement, ast.If) and case.text.of(statement).startswith("if"))   # an elif is a part of another one
    return statement


def check_taken_out(case):
    statement, text = condition_of(case), case.text
    if statement.orelse:
        first, last = statement.orelse[0], statement.orelse[-1]
        need(text.line_start(first) > text.line_start(statement) and not text.of(first).startswith("elif"))
        need(not (isinstance(first, ast.If) and text.indent(first) == text.indent(statement)))
        start, end = text.line_start(first), text.line_end(last)
        rest = text.reindented(start, end, text.indent(first), text.indent(statement))
        return case.variant("the check is taken out", [Edit(text.line_start(statement), text.line_end(statement), rest)])
    block, _ = text.block_of(statement)
    new = text.indent(statement) + "pass\n" if len(block) == 1 else text.indent(statement) + "print()\n"
    return case.variant("the check is taken out", [Edit(text.line_start(statement), text.line_end(statement), new)])


def values_read_again(case):
    """Everything the condition reads is set by unknown code just before: now it may be true."""
    statement = condition_of(case)
    need(case.function is not None)
    names = sorted({node.id for node in ast.walk(statement.test) if is_load(node)} - {"self", "cls"} - BUILTINS
                   - set(case.imports) - case.module_names())
    need(names)
    maker = fresh_name(case.text, "read_again")
    lines = ["{0} = {1}({0})".format(name, maker) for name in names]
    return case.variant("the values are read again", [case.import_edit("from other import " + maker), lines_before(case, statement, *lines)])


# ---------- rows of a loop: the advice of the finding itself ----------

def queryset_edits(case, value, addition):
    """The edits that put .select_related(...) behind the queryset a loop or a field reads."""
    text = case.text
    if isinstance(value, ast.Name):   # rows = Model.objects...; for row in rows
        function = case.function
        need(function is not None)
        value = only([node.value for node in own_nodes(function) if isinstance(node, ast.Assign) and len(node.targets) == 1
                      and isinstance(node.targets[0], ast.Name) and node.targets[0].id == value.id])
    need(isinstance(value, (ast.Call, ast.Attribute)) and ("objects" in text.of(value) or text.of(value).endswith(")")))
    need("[" not in text.of(value).rsplit(")", 1)[-1])
    source = grouped(text, value)
    return [Edit(text.start(value), text.end(value), ("({})".format(source) if "\n" in source else source) + addition)]


def advice_followed(case):
    """add .select_related('owner') to the queryset of the loop / queryset = Order.objects.select_related('owner')"""
    said = re.search(r"\.(?:select|prefetch)_related\([^()]*\)(?:\.(?:select|prefetch)_related\([^()]*\))*", case.said)
    need(said is not None)
    line = re.search(r"inside the loop of line (\d+)", case.said)
    if line:
        loop = case.text.statement_at(int(line.group(1)))
        need(isinstance(loop, ast.For))
        value = loop.iter
    else:
        need(isinstance(case.statement, ast.Assign) and "queryset" in case.text.of(case.statement.targets[0]))
        value = case.statement.value
    edits = queryset_edits(case, value, said.group(0))
    return case.variant("the advice of the finding is followed", [edit._replace(is_place=line is None) for edit in edits])


# ---------- len(rows) ----------

def counted_by_the_database(case):
    call = only([node for node in nodes_at(case, ast.Call) if isinstance(node.func, ast.Name) and node.func.id == "len" and len(node.args) == 1])
    rows = grouped(case.text, call.args[0])
    return replaced(case, ".count()", call, ("({})".format(rows) if "\n" in rows else rows) + ".count()")


# ---------- a function or class nobody uses ----------

def unused_definition(case):
    node = case.statement
    need(isinstance(node, FUNCTIONS + (ast.ClassDef,)))
    owner = case.text.parents.get(node)
    need(isinstance(owner, (ast.Module, ast.ClassDef)))
    return node, owner


def definition_deleted(case):
    node, _ = unused_definition(case)
    return case.variant("deleted", [without(case, node)])


def used_in_its_module(case):
    node, owner = unused_definition(case)
    need(isinstance(owner, ast.Module))
    end = len(case.text.data)
    return case.variant("used in its own module", [Edit(end, end, "\n\nHANDLERS = [{}]\n".format(node.name), False)])


def used_in_another_module(case):
    """The call stands at the top level: a new function around it would be unused itself, and the rule rightly names it."""
    node, owner = unused_definition(case)
    path, _ = case.neighbour_module("caller")
    if isinstance(owner, ast.Module):
        code = "from {} import {}\n\nMADE = {}(1)\n".format(module_of(case.path), node.name, node.name)
    else:
        need(isinstance(node, FUNCTIONS) and isinstance(case.text.parents.get(owner), ast.Module))
        code = "from {0} import {1}\n\nMADE = {1}(1)\nANSWER = MADE.{2}()\n".format(module_of(case.path), owner.name, node.name)
    end = len(case.text.data)
    return case.variant("used in another module", [Edit(end, end, "\n", False)], {path: code})


# ---------- a constant that is there already: ... is already in NAME (file.py:12) ----------

def constant_imported(case):
    said = re.search(r"already in (\w+) \(([\w./-]+\.py):\d+\)", case.said)
    statement = case.statement
    need(said is not None and isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name))
    need(isinstance(case.text.parents.get(statement), ast.Module) and said.group(2) != case.path)
    first, own = said.group(1), statement.targets[0].id
    line = "from {} import {}{}\n".format(module_of(said.group(2)), first, "" if first == own else " as " + own)
    return case.variant("the first one is imported", [Edit(case.text.line_start(statement), case.text.line_end(statement), line)])


def constant_through_its_module(case):
    said = re.search(r"already in (\w+) \(([\w./-]+)/(\w+)\.py:\d+\)", case.said)
    statement = case.statement
    need(said is not None and isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name))
    need(isinstance(case.text.parents.get(statement), ast.Module) and "{}/{}.py".format(said.group(2), said.group(3)) != case.path)
    own, module = statement.targets[0].id, fresh_name(case.text, said.group(3), said.group(3) + "_module")
    uses = [node for node in ast.walk(case.text.tree) if is_load(node) and node.id == own]
    line = "from {} import {}{}\n".format(module_of(said.group(2) + "/x.py")[:-2], said.group(3), "" if module == said.group(3) else " as " + module)
    edits = [Edit(case.text.line_start(statement), case.text.line_end(statement), line)]
    return case.variant("the first one is read through its module", edits + [
        Edit(case.text.start(node), case.text.end(node), "{}.{}".format(module, said.group(1))) for node in uses])


# ---------- copies of functions and methods: the finding names the first one as file:line ----------

def copied_function(case):
    node = case.statement if isinstance(case.statement, FUNCTIONS) else case.function
    need(node is not None)
    owner = case.text.parents.get(node)
    need(isinstance(owner, ast.Module) or isinstance(owner, ast.ClassDef) and isinstance(case.text.parents.get(owner), ast.Module))
    need(node.body[0].lineno > node.lineno and not any(isinstance(item, (ast.Yield, ast.YieldFrom)) for item in own_nodes(node)))
    return node, owner if isinstance(owner, ast.ClassDef) else None


def first_copy(case):
    """The place of the other function: (case, function, class or None)."""
    for path, line in re.findall(r"([\w./-]+\.py):(\d+)", case.said):
        if path in case.files and (path, int(line)) != (case.path, case.line):
            other = Case(case.files, path, int(line))
            node, owner = copied_function(other)
            need((path, node.name) != (case.path, copied_function(case)[0].name) or owner is not None)
            return other, node, owner
    need(False)


def module_of(path):
    need(all(part.isidentifier() for part in path[:-3].split("/")))
    return (path[:-len("/__init__.py")] if path.endswith("/__init__.py") else path[:-3]).replace("/", ".")


def work_of(node):
    """The statements without the docstring."""
    is_text = isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant) and isinstance(node.body[0].value.value, str)
    need(len(node.body) > is_text)
    return node.body[is_text:]


def calling(case, node, name, more=()):
    """The edit that makes the body one call of name with the parameters of the function."""
    given = node.args
    parts = [item.arg for item in given.posonlyargs + given.args] + (["*" + given.vararg.arg] if given.vararg else [])
    parts += ["{0}={0}".format(item.arg) for item in given.kwonlyargs] + ["{0}={0}".format(item) for item in more]
    parts += ["**" + given.kwarg.arg] if given.kwarg else []
    work, text = work_of(node), case.text
    call = "{}return {}{}({})\n".format(text.indent(work[0]), "await " if isinstance(node, ast.AsyncFunctionDef) else "", name, ", ".join(parts))
    return Edit(text.line_start(work[0]), text.line_end(work[-1]), call)


def without(case, node):
    """The edit that takes a function out of the file or of its class."""
    text, owner = case.text, case.text.parents[node]
    is_alone = isinstance(owner, ast.ClassDef) and len(owner.body) == 1
    return Edit(text.line_start(node), text.line_end(node), text.indent(node) + "pass\n" if is_alone else "")


def in_both(case, other, name, own_edits, other_edits, new_files=(), whole=()):
    if other.path == case.path:
        return case.variant(name, own_edits + [edit for edit in other_edits if edit not in own_edits], new_files, whole)
    text, _ = other.text.apply(other_edits, [other.line])
    return case.variant(name, own_edits, dict(new_files, **{other.path: text}), whole)


def first_is_called(case):
    node, _ = copied_function(case)
    other, first, owner = first_copy(case)
    need(owner is None and type(node) is type(first) and not first.decorator_list)
    need(len(node.args.args) == len(first.args.args) and len(node.args.kwonlyargs) == len(first.args.kwonlyargs) == 0)
    if other.path == case.path:
        return case.variant("the first one is called", [calling(case, node, first.name)])
    name = fresh_name(case.text, first.name, "first_" + first.name)
    line = "from {} import {}{}".format(module_of(other.path), first.name, "" if name == first.name else " as " + name)
    return case.variant("the first one is called", [case.import_edit(line), calling(case, node, name)])


def first_is_imported(case):
    node, cls = copied_function(case)
    other, first, owner = first_copy(case)
    need(owner is None and cls is None and other.path != case.path and not node.decorator_list and not first.decorator_list)
    line = "from {} import {}{}".format(module_of(other.path), first.name, "" if node.name == first.name else " as " + node.name)
    return case.variant("the first one is imported, the copy deleted", [case.import_edit(line), without(case, node)])


def moved_to_a_module(case):
    """The work stands in a new module, both functions call it; names of the module of the copy become parameters."""
    node, _ = copied_function(case)
    other, first, _ = first_copy(case)
    text, work = case.text, work_of(node)
    need([item.arg for item in node.args.args] == [item.arg for item in first.args.args])
    end = text.line_end(node)
    taken = [name for name in free_names([node]) if name not in BUILTINS]
    need("super" not in free_names([node]) and "__class__" not in taken)
    more = [name for name in taken if name not in case.imports]
    need(set(more) <= case.module_names() and set(more) <= other.module_names() | set(other.imports) and not node.args.vararg and not node.args.kwarg)
    need(not node.decorator_list and node.returns is None)
    head = text.between(text.start(node), text.line_start(work[0]) if len(work) == len(node.body) else text.line_start(node.body[0]))
    closing = head.rindex(")")
    added = ("" if node.args.kwonlyargs or not more else ", *") + "".join(", " + name for name in more)
    need(not added or node.args.args and head[:closing].rstrip()[-1] != ",")
    head = head[:closing] + added + head[closing:]
    head = re.sub(r"^((?:async )?def )\w+", r"\1shared_work", "\n".join(line[len(text.indent(node)):] if number else line
                                                                          for number, line in enumerate(head.split("\n"))))
    source = head + text.reindented(text.line_start(node.body[0]), end, text.indent(node), "")
    path, module = case.neighbour_module("shared")
    lines = case.import_lines([name for name in taken if name in case.imports])
    code = "\n".join(lines) + "\n\n\n" * bool(lines) + source
    line, names = "from {} import shared_work".format(module), tuple(more)
    own = [case.import_edit(line), calling(case, node, "shared_work", names)]
    return in_both(case, other, "both call a new module", own, [other.import_edit(line), calling(other, first, "shared_work", names)], {path: code}, [path])


def moved_to_a_mixin(case):
    node, cls = copied_function(case)
    other, first, owner = first_copy(case)
    need(cls is not None and owner is not None and node.name == first.name and "super" not in free_names([node]))
    text = case.text
    taken = [name for name in free_names([node]) if name not in BUILTINS]
    need(cls.name not in taken)
    path, module = case.neighbour_module("shared")
    lines = case.import_lines([name for name in taken if name in case.imports])
    more = [name for name in taken if name not in case.imports]
    need(set(more) <= case.module_names())
    lines += ["from {} import {}".format(module_of(case.path), name) for name in more]
    method = text.reindented(text.line_start(node), text.line_end(node), text.indent(node), "    ")
    code = "\n".join(lines) + "\n\n\n" * bool(lines) + "class SharedPart:\n" + method

    def with_mixin(one, item):
        name_end = one.text.start(item) + len(re.match(r"class\s+\w+\s*", one.text.between(one.text.start(item), one.text.end(item))).group(0))
        has_brackets = one.text.between(name_end, name_end + 1) == "("
        is_empty = has_brackets and not item.bases and not item.keywords
        return Edit(name_end + has_brackets, name_end + has_brackets, "SharedPart" + ("" if is_empty else ", ") if has_brackets else "(SharedPart)")
    need(not cls.decorator_list and not owner.decorator_list)
    line = "from {} import SharedPart".format(module)
    return in_both(case, other, "both classes take the method from a mixin", [case.import_edit(line), with_mixin(case, cls), without(case, node)],
                   [other.import_edit(line), with_mixin(other, owner), without(other, first)], {path: code}, [path])


def table(*changes):
    return {change.__name__: change for change in changes}


REPAIRS = {
    "COUNT_FOR_EXISTS/count-compared": table(exists, exists_in_a_name, number_is_needed),
    "HTTP_WITHOUT_TIMEOUT/session-call": table(timeout_number, timeout_pair, timeout_constant),
    "QUERY_IN_LOOP/get-per-row": table(loaded_before, loaded_into_a_dict),
    "DEAD_CHECK/never": table(check_taken_out, values_read_again),
    "HTTP_WITHOUT_TIMEOUT/urlopen-call": table(opened_with_timeout, opened_with_setting),
    "HTTP_WITHOUT_TIMEOUT/stdlib-client": table(opened_with_timeout, opened_with_setting),
    "N_PLUS_ONE": table(advice_followed),
    "DRF_N_PLUS_ONE": table(advice_followed),
    "LEN_OF_QUERYSET": table(counted_by_the_database),
    "UNUSED_NEW_CODE": table(definition_deleted, used_in_its_module, used_in_another_module),
    "DUPLICATE_CONSTANT": table(constant_imported, constant_through_its_module),
    "DUPLICATE_FUNCTION": table(first_is_called, first_is_imported, moved_to_a_module, moved_to_a_mixin),
}
