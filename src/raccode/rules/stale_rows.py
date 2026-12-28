"""A row is read, a call to another service takes seconds, then save() writes every field of the row: what another request or task
has written into its other fields meanwhile is replaced by the old values. A finding names the place that writes such a field."""
import re

from raccode.core import CHECK, MIGRATION_FILE_PATTERN, is_silent_rule, is_test_file, sub_rule_of
from raccode.flow import api as flow_module
from raccode.model import base
from raccode.model.network import waits
from raccode.model.reach import contexts
from raccode.shared import project_model
from raccode.syntax import ast

READ_FIRST = {"get", "aget", "first", "afirst", "last", "get_object_or_404", "aget_object_or_404", "get_object"}
SAVES_ALL = re.compile(r"\ba?save\s*\(\s*[)#\\]")   # save() of every field, in the text of a file or a function
READ_AGAIN = {"refresh_from_db", "arefresh_from_db"}
SAVE_NAMES = {"save", "asave"}
SIGNS_OF_LIFE = re.compile(r"(^|_)(seen|ping|heartbeat|checked|updated|modified|activity|latency)(_|$)")   # the next beat repairs them
STALE_FIX = "save(update_fields=[...]) with the fields this code sets, or read the row again (select_for_update() in a short transaction) after the call"
TASK_MARKS = {"task", "shared_task", "periodic_task", "db_task", "job", "actor"}
HOOKS_OF_VIEWS = {"perform_update", "perform_create", "form_valid"}


def check_stale_rows(file_path, changed_lines, findings):
    """STALE_SAVE/other-field-lost"""
    if is_silent_rule("STALE_SAVE/other-field-lost") or is_test_file(file_path) or MIGRATION_FILE_PATTERN.search(file_path):
        return
    model = project_model()
    if not model.django.used or model.tree(file_path) is None or not SAVES_ALL.search(model.source(file_path)):
        return
    for line, message in StaleRows(model, file_path).find(changed_lines):
        findings.add(CHECK, file_path, line, "STALE_SAVE", message, STALE_FIX, sub_rule=sub_rule_of("STALE_SAVE", "other-field-lost"))


class StaleRows:
    def __init__(self, model, file):
        self.model, self.django, self.file = model, model.django, file
        self.module, self.lines = flow_module.Module(model.tree(file), file, model.source(file)), model.source(file).split("\n")
        self._facts = model.__dict__.setdefault("_facts", {})

    def find(self, changed_lines=None):
        for function in self.module.functions:
            if not SAVES_ALL.search("\n".join(self.lines[function.lineno - 1:function.end_lineno])):
                continue
            saves = [node for node in base.own_nodes(function) if self._saves_all(node) and (changed_lines is None or node.lineno in changed_lines) and self._row_of(node) is not None]
            last = max((node.lineno for node in saves), default=0)
            slow = [(node, text) for node in base.own_nodes(function) if isinstance(node, ast.Call) and node.lineno < last for text in [waits(self.model, node, self.file)] if text] if saves else []
            info = self.model.function_info(function, self.file) if slow else None
            if info is None:
                continue
            try:
                flow = self.module.flow(function)
            except flow_module.FlowTooLarge:
                continue
            for call in saves:
                message = self._lost(info, function, flow, call, slow)
                if message:
                    yield call.lineno, message
                    break

    @staticmethod
    def _saves_all(node):
        return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in SAVE_NAMES and isinstance(node.func.value, ast.Name) \
            and not node.args and not node.keywords

    # ---------- the row ----------
    def _row_of(self, call):
        found = self.model.type_of(call.func.value, self.file)
        return self.django.model(found) if found is not None and found.kind == "instance" else None

    def _lost(self, info, function, flow, call, slow):
        name = call.func.value
        row = self._row_of(call)
        read = self._read_at(function, flow, name)
        if read is None:
            return None
        again = [node.lineno for node in base.own_nodes(function) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                 and (node.func.attr in READ_AGAIN and flow_module.key(node.func.value) == flow_module.key(name) or node.func.attr == "select_for_update")]
        between = [(node, text) for node, text in slow if read < node.lineno < call.lineno and not any(read <= line <= call.lineno for line in again)
                   and not self._apart(flow, node, call)]
        if not between:
            return None
        own = {target.attr for node in base.own_nodes(function) if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign))
               for item in (node.targets if isinstance(node, ast.Assign) else [node.target]) for target in ast.walk(item)
               if isinstance(target, ast.Attribute) and flow_module.key(target.value) == flow_module.key(name)}
        own |= {item.attr for node in base.own_nodes(function) if isinstance(node, ast.If) and node.lineno < between[0][0].lineno   # if not row.key: return, so it is written once
                for item in [node.test.operand if isinstance(node.test, ast.UnaryOp) else node.test] if isinstance(item, ast.Attribute) and flow_module.key(item.value) == flow_module.key(name)}
        other = self._other_writer(row, own, info)
        if other is None or not contexts(self.model, info, self.file) & {"request", "task"}:
            return None
        waited, text = between[0]
        return "{0} is read at line {1}, {2} at line {3} waits for an answer, then {0}.save() writes every field of {4}: a new {5} that {6}:{7} has saved meanwhile is " \
               "replaced by the old one".format(name.id, read, text[0], waited.lineno, row.short_name, *other)

    @staticmethod
    def _read_at(function, flow, name):
        """Line where the row was read from the database; None when it is made here or nobody knows how old it is."""
        if name.id == "self":
            return function.lineno
        lines = []
        for definition in flow.definitions(name):
            value = definition.value.value if isinstance(definition.value, ast.Await) else definition.value
            if definition.kind == "for" or definition.kind in ("assign", "walrus") and isinstance(value, ast.Call) and flow_module.last_name(value.func) in READ_FIRST:
                lines.append(definition.line)
            else:
                return None
        return max(lines) if lines else None

    @staticmethod
    def _apart(flow, first, second):
        """The two calls stand in different branches of one question, or the first one is left with return."""
        places, node = {}, first
        while node is not None:
            above = flow.parent.get(id(node))
            places[id(above)] = node
            node = above
        node = second
        while node is not None:
            above = flow.parent.get(id(node))
            if above is not None and id(above) in places:
                side = places[id(above)]
                if isinstance(above, ast.If) and side is not above.test and (side in above.orelse) != (node in above.orelse):
                    return True
                block = next((part for part in (getattr(side, "body", None), getattr(side, "orelse", None)) if isinstance(part, list) and part and any(
                    first is item for statement in part for item in ast.walk(statement))), None) if isinstance(side, ast.If) else None
                return block is not None and isinstance(block[-1], (ast.Return, ast.Raise, ast.Continue, ast.Break))
            node = above
        return False

    # ---------- the other place that writes ----------
    def _other_writer(self, row, own, info):
        """(field, file, line) of a request or a task that writes another field of a row that exists already."""
        around = {info.key}
        for one in (info,):
            around |= {site.function.key for site in self.model.callers(one, tests=False) if site.function is not None}
        for writer, file, line, field in self._writers(row):
            if field in own or SIGNS_OF_LIFE.search(field) or writer.key in around or any(site.function is not None and site.function.key == info.key for site in self.model.callers(writer, tests=False)):
                continue   # it runs before or after this code, not beside it
            if self._starts(writer, info) or self._are_chained(writer.name.rpartition(".")[2], info.name.rpartition(".")[2]):
                continue
            return field, file, line
        return None

    def _starts(self, writer, info):
        """The other place, or the one that calls it, writes the field and then starts this code: refresh.delay(order.pk)."""
        name = info.name.rpartition(".")[2]
        around = [writer.node] + [site.function.node for site in self.model.callers(writer, tests=False) if site.function is not None and site.function.node is not None]
        return any(isinstance(node, ast.Name) and node.id == name or isinstance(node, ast.Attribute) and (
            node.attr == name and getattr(self.model.resolve(node, writer.file), "key", None) == info.key or node.attr in ("delay", "apply_async", "s", "si") and flow_module.last_name(node.value) == name) for function in around for node in ast.walk(function))

    def _are_chained(self, first, second):
        """chain(load.si(), send.si()): one task waits for the other."""
        return any({first, second} <= {getattr(item, "attr", getattr(item, "id", None)) for item in ast.walk(node)}
                   for file in self.model.files_with("chain") if self.model.tree(file) is not None and first in self.model.source(file) and second in self.model.source(file)
                   for node in ast.walk(self.model.tree(file)) if isinstance(node, ast.Call) and flow_module.last_name(node.func) == "chain")

    def _writers(self, row):
        kept = self._facts.setdefault("writers of fields", {})
        if row.name not in kept:
            kept[row.name] = list(self._find_writers(row))
        return kept[row.name]

    @staticmethod
    def _is_view(function):
        """A person or another machine starts it at any moment. A step of the same work writes before or after this code."""
        if any(flow_module.last_name(getattr(mark, "func", mark)) in TASK_MARKS for mark in function.decorator_list):   # self.request of a Celery task is its message
            return False
        return bool({"request", "req"} & {item.name for item in base.parameters_of(function)}) or function.name in HOOKS_OF_VIEWS or any(
            isinstance(node, ast.Attribute) and node.attr == "request" and getattr(node.value, "id", None) == "self" for node in ast.walk(function))

    def _find_writers(self, row):
        names = [re.escape(name) for name, field in row.fields.items() if field is not None and not field.primary_key]
        if not names:
            return
        pattern = re.compile(r"\.(?:%s)\s*[-+|]?=(?!=)|\.a?update\(" % "|".join(names))
        for file in self.model.files:
            if base.is_test_path(file) or MIGRATION_FILE_PATTERN.search(file) or "/management/" in "/" + file or not pattern.search(self.model.source(file)):
                continue
            tree = self.model.tree(file)
            for function in ast.walk(tree) if tree is not None else ():
                found = list(self._writes(function, file, row)) if isinstance(function, base.FUNCTION_NODES) and self._is_view(function) else ()
                info = self.model.function_info(function, file) if found else None
                if info is not None and contexts(self.model, info, file) & {"request", "task"}:
                    for line, field in found:
                        yield info, file, line, field

    def _writes(self, function, file, row):
        """(line, field) of row.field = value; row.save() and of .update(field=value)."""
        saved = {flow_module.key(node.func.value) for node in base.own_nodes(function) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in SAVE_NAMES}
        given = {target.id: node.value for node in base.own_nodes(function) if isinstance(node, ast.Assign) for target in node.targets if isinstance(target, ast.Name)}
        read = {name for name, value in given.items() if flow_module.last_name(getattr(value, "func", value)) in READ_FIRST}   # not a row it makes
        read |= {node.target.id for node in base.own_nodes(function) if isinstance(node, ast.For) and isinstance(node.target, ast.Name)} | {"request", "self"}
        for node in base.own_nodes(function):
            if isinstance(node, (ast.Assign, ast.AugAssign)):
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    if isinstance(target, ast.Attribute) and target.attr in row.fields and flow_module.key(target.value) in saved \
                            and (base.dotted_text(target.value) or "").split(".")[0] in read:
                        found = self.model.type_of(target.value, file)
                        if found is not None and found.kind == "instance" and self._is_same(found, row):
                            yield node.lineno, target.attr
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("update", "aupdate") and node.keywords:
                named = [keyword.arg for keyword in node.keywords if keyword.arg in row.fields]
                found = self.model.type_of(node.func.value, file) if named else None
                if found is not None and found.kind in ("queryset", "manager") and self._is_same(found, row):
                    for field in named:
                        yield node.lineno, field

    def _is_same(self, found, row):
        other = self.django.model(found)
        return other is not None and other.name == row.name
