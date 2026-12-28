"""A task that is sent before the row it is about is committed: the worker is another connection, it looks for the row and does not find
it. Told only when the row was made in the transaction that is still open and the task gets its key."""
import re

from raccode.core import CHECK, MIGRATION_FILE_PATTERN, is_silent_rule, is_test_file, sub_rule_of
from raccode.facts import CELERY_START_METHODS, is_atomic_context, is_commit_aware_task_call
from raccode.flow import api as flow_module
from raccode.model import base
from raccode.model.reach import contexts, reach_of
from raccode.shared import project_model
from raccode.syntax import ast

SENDS = CELERY_START_METHODS | {"send", "enqueue", "send_with_options"}
ROW_KEYS = {"id", "pk", "uuid", "uid", "guid", "slug"}
ROW_MAKERS = {"create", "acreate", "get_or_create", "update_or_create", "create_user"}
READS_ONE = {"get", "aget", "get_object_or_404", "first", "filter", "select_for_update", "in_bulk"}
ATOMIC_REQUESTS = re.compile(r"ATOMIC_REQUESTS[\"']?\s*\]?\s*[:=]\s*True")
ALWAYS_EAGER = re.compile(r"^\s*[\"']?(?:CELERY_)?(?:TASK_)?ALWAYS_EAGER[\"']?\s*[:=]\s*True", re.M)
OWN_START = re.compile(r"^[ \t]+def (?:delay|apply_async)\(", re.M)
FIX = "transaction.on_commit(lambda: task.delay(row.pk)), or task.delay_on_commit(row.pk)"


def check_early_tasks(file_path, changed_lines, findings):
    """TASK_BEFORE_COMMIT/new-row-not-committed, TASK_BEFORE_COMMIT/signal-inside-transaction"""
    if is_silent_rule("TASK_BEFORE_COMMIT/new-row-not-committed", "TASK_BEFORE_COMMIT/changed-row-not-committed", "TASK_BEFORE_COMMIT/signal-inside-transaction") or is_test_file(file_path) or MIGRATION_FILE_PATTERN.search(file_path) or "/management/commands/" in "/" + file_path:
        return
    model = project_model()
    if not model.django.used or model.tree(file_path) is None:
        return
    source = model.source(file_path)
    if not any(name + "(" in source for name in SENDS) and "atomic" not in source and not EarlyTasks(model, file_path).requests_are_atomic:
        return
    for line, sub_rule, message in EarlyTasks(model, file_path).find():
        if line in changed_lines:
            findings.add(CHECK, file_path, line, "TASK_BEFORE_COMMIT", message, FIX, sub_rule=sub_rule_of("TASK_BEFORE_COMMIT", sub_rule))


class EarlyTasks:
    def __init__(self, model, file):
        self.model, self.django, self.file = model, model.django, file
        self._kept = model.__dict__.setdefault("_facts", {}).setdefault("early tasks", {})

    # ---------- settings ----------
    @property
    def requests_are_atomic(self):
        if "atomic requests" not in self._kept:
            texts = [self.model.source(file) for file in self.django.settings_files if not base.is_test_path(file)]
            self._kept["atomic requests"] = any(ATOMIC_REQUESTS.search(text) for text in texts)
        return self._kept["atomic requests"]

    @property
    def never_early(self):
        """The tasks run in the request itself in every settings file, or the project has its own way to wait for the commit."""
        if "never early" not in self._kept:
            files = [file for file in self.django.settings_files if not base.is_test_path(file)]
            eager = [file for file in files if ALWAYS_EAGER.search(self.model.source(file)) and not re.search(r"dev|local|debug", file)]
            waits = any(OWN_START.search(self.model.source(file)) for file in self.model.files_with("on_commit"))   # a task class of the project
            self._kept["never early"] = bool(eager) and len(files) == 1 or waits
        return self._kept["never early"]

    # ---------- the search ----------
    def find(self):
        tree = self.model.tree(self.file)
        for function in [node for node in ast.walk(tree) if isinstance(node, base.FUNCTION_NODES)]:
            info = self.model.function_info(function, self.file)
            if info is None or self.never_early:
                continue
            told = set()
            for body, words in self.open_parts(info, function):
                for sub_rule, places in (("new-row-not-committed", self._early(function, body, words)), ("changed-row-not-committed", self._early_change(body, words))):
                    for line, message in places:
                        if line not in told:
                            told.add(line)
                            yield line, sub_rule, message
            yield from self._in_signal(info, function)

    def transaction_at(self, info, line, steps=2):
        """Words about the transaction that is open at this line of the function, its own one or one every caller has opened; "" when none is seen, or when the
        function also runs without a caller the project shows: a view of its own address, a save() of the library, a function that is given away."""
        for body, words in self.open_parts(info, info.node):
            if body[0].lineno <= line <= body[-1].end_lineno:
                return words
        sites = self.model.callers(info, tests=False) if steps else []
        if not sites or reach_of(self.model).direct(info) is not None or reach_of(self.model).other_ways(info, sites):
            return ""
        above = [self.transaction_at(site.function, site.node.lineno, steps - 1) if getattr(site.function, "node", None) is not None and site.function.key != info.key else "" for site in sites]
        return above[0] + (" of the caller" if "of the caller" not in above[0] else "") if all(above) else ""

    def open_parts(self, info, function):
        """([statements that run in an open transaction], words about it)"""
        if any(is_atomic_context(item) for item in function.decorator_list):
            yield function.body, "transaction.atomic"
            return
        names = [ast.unparse(item) for item in function.decorator_list]
        if self.requests_are_atomic and not any("non_atomic" in name for name in names) and contexts(self.model, info, info.file) == {"request"} \
                and not self._is_non_atomic(info):
            yield function.body, "the transaction of the request (ATOMIC_REQUESTS)"
            return
        for node in base.own_nodes(function):
            if isinstance(node, (ast.With, ast.AsyncWith)) and any(is_atomic_context(item.context_expr) for item in node.items):
                yield node.body, "transaction.atomic"

    def _is_non_atomic(self, info):
        return info.cls is not None and any("non_atomic" in ast.unparse(item) for item in info.cls.node.decorator_list) if info.cls is not None else False

    def _early(self, function, body, words):
        calls = [node for statement in body for node in self._now(statement) if isinstance(node, ast.Call)]
        made = self._made_rows(body)
        if not made:
            return
        for call in sorted(calls, key=lambda item: item.lineno):
            sent = self._sent_key(call, made)
            if sent is None or made[sent][0] > call.lineno or self._apart(body, made[sent][2], call):
                continue
            if self._is_send(call):
                task = self._task(call)
                if self._waits(call) or task is not None and (self._comes_again(task) or not self._reads_row(task)):
                    continue
                yield call.lineno, self._words(words, made[sent], sent, ast.unparse(call.func))
            else:
                inner = self._sends_inside(call, made, sent)
                if inner is not None:
                    yield call.lineno, self._words(words, made[sent], sent, "{}() ({}:{})".format(inner[0], inner[1], inner[2]))

    def _early_change(self, body, words):
        """row.state = "paid"; row.save(); task.delay(row.pk) where the task asks for the state: it reads the old one."""
        changed = self._changed_rows(body)
        for call in (node for statement in body for node in self._now(statement) if isinstance(node, ast.Call)) if changed else ():
            if not self._is_send(call) or self._waits(call):
                continue
            sent = self._sent_key(call, changed)
            if sent is None or changed[sent][0] > call.lineno or self._apart(body, changed[sent][2], call):
                continue
            task = self._task(call)
            if task is None or self._comes_again(task) or not self._reads_row(task):
                continue
            field = next((field for field in sorted(changed[sent][1]) if self._reads_field(task.node, field)), None)
            if field is not None:
                yield call.lineno, "{} gets the key of {}, whose {} is changed at line {} inside {} that is still open: the worker can start before the commit and reads the " \
                    "old value".format(ast.unparse(call.func), sent, field, changed[sent][0], words)

    def _changed_rows(self, body):
        """{name: (line of save(), {fields})} of rows that were there before and are changed in the statements."""
        nodes = [node for statement in body for node in self._now(statement)]
        fields = {}
        for node in nodes:
            for target in node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AugAssign) else ():
                if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name):
                    fields.setdefault(target.value.id, []).append((target.attr, node))
        found, made = {}, self._made_rows(body)
        for call in nodes:
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "save" and isinstance(call.func.value, ast.Name):
                name = call.func.value.id
                kind = self.model.type_of(call.func.value, self.file)
                row = self.django.model(kind) if kind is not None and kind.kind == "instance" else None
                own = {field for field, node in fields.get(name, ()) if row is not None and field in row.fields and node.lineno <= call.lineno}
                if own and name not in made and name not in found:
                    found[name] = (call.lineno, own, call)
        return found

    @staticmethod
    def _reads_field(function, field):
        return any(isinstance(node, ast.Attribute) and node.attr == field and isinstance(node.ctx, ast.Load)
                   or isinstance(node, ast.keyword) and node.arg is not None and node.arg.split("__")[0] == field for node in ast.walk(function))

    @staticmethod
    def _words(words, made, name, sender):
        return "{} gets the key of {}, made at line {} inside {} that is still open: the worker can start before the commit and does not find the row, " \
               "and after a rollback the row never exists".format(sender, name, made[0], words)

    @staticmethod
    def _now(statement):
        """Nodes that run now: not in a lambda, a nested function or on_commit()."""
        pending = [statement]
        while pending:
            node = pending.pop()
            if isinstance(node, (ast.Lambda, *base.FUNCTION_NODES, ast.ClassDef)) or isinstance(node, ast.Call) and "on_commit" in ast.unparse(node.func):
                continue
            yield node
            pending.extend(ast.iter_child_nodes(node))

    def _made_rows(self, body):
        """{name: (line, table)} of the rows written for the first time in the statements."""
        found, built = {}, {}
        for node in sorted((node for statement in body for node in self._now(statement) if isinstance(node, (ast.Assign, ast.Call))), key=lambda item: item.lineno):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                name = flow_module.last_name(node.value.func)
                target = node.targets[0]
                first = target.elts[0] if isinstance(target, ast.Tuple) and target.elts else target
                if not isinstance(first, ast.Name):
                    continue
                if first.id in found and not self._apart(body, found[first.id][2], node):
                    del found[first.id]
                elif first.id in found:   # if new: order = create() else: order = get()
                    continue
                if name in ROW_MAKERS or name == "save" and isinstance(node.value.func, ast.Attribute) and base.constant_value(base.keyword_value(node.value, "commit"), True) is not False:
                    row = self.django.model(self.model.type_of(first, self.file)) if self.model.type_of(first, self.file) is not None else self._row_made(node.value)
                    if row is not None:
                        found[first.id] = (node.lineno, row.short_name, node)
                else:
                    kind = self.model.type_of(node.value.func, self.file)
                    row = self.django.model(kind) if kind is not None and kind.kind == "class" else None
                    if row is not None:
                        built[first.id] = row
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "save" and isinstance(node.func.value, ast.Name) \
                    and node.func.value.id in built and node.func.value.id not in found:
                found[node.func.value.id] = (node.lineno, built[node.func.value.id].short_name, node)
        return found

    @staticmethod
    def _apart(body, first, second):
        """The two nodes stand in different branches of one question: only one of them runs."""
        for statement in body:
            for node in ast.walk(statement):
                if isinstance(node, ast.If) and node.orelse:
                    parts = [{id(item) for part in block for item in ast.walk(part)} for block in (node.body, node.orelse)]
                    if any(id(first) in one and id(second) in other for one, other in (parts, parts[::-1])):
                        return True
        return False

    def _row_made(self, call):
        found = self.model.type_of(call.func.value, self.file) if isinstance(call.func, ast.Attribute) else None
        return self.django.model(found) if found is not None and found.kind in ("queryset", "manager") else None

    @staticmethod
    def _sent_key(call, made):
        """The row whose key (order.id, str(order.pk)) is an argument of the call, also inside args=[...]."""
        for argument in [*call.args, *(keyword.value for keyword in call.keywords)]:
            for node in ast.walk(argument):
                if isinstance(node, ast.Attribute) and (node.attr in ROW_KEYS) and isinstance(node.value, ast.Name) and node.value.id in made:
                    return node.value.id
        return next((argument.id for argument in call.args if isinstance(argument, ast.Name) and argument.id in made), None)

    # ---------- the task ----------
    @staticmethod
    def _is_send(call):
        return isinstance(call.func, ast.Attribute) and call.func.attr in SENDS and not is_commit_aware_task_call(call) and (
            call.func.attr in CELERY_START_METHODS or call.func.attr.startswith("enqueue"))

    @staticmethod
    def _waits(call):
        return any(keyword.arg in ("countdown", "eta") for keyword in call.keywords)

    def _task(self, call):
        definition = self.model.resolve(call.func.value, self.file) if base.dotted_text(call.func.value) else None
        return self.model.function_info(definition) if definition is not None else None

    def _comes_again(self, task):
        """autoretry_for, or a retry when the row is not there."""
        text = "\n".join(ast.unparse(item) for item in task.node.decorator_list)
        if "autoretry_for" in text:
            return True
        return any(isinstance(node, ast.ExceptHandler) and ".retry(" in ast.unparse(node) and (node.type is None or re.search(r"DoesNotExist|\bException\b", ast.unparse(node.type)))
                   for node in ast.walk(task.node))

    @staticmethod
    def _reads_row(task):
        names = {item.name for item in base.parameters_of(task.node)}
        return any(isinstance(node, ast.Call) and flow_module.last_name(node.func) in READS_ONE and any(
            isinstance(item, ast.Name) and item.id in names for item in ast.walk(node)) for node in ast.walk(task.node)) \
            or any(isinstance(node, ast.Call) and flow_module.last_name(node.func) not in SENDS and any(isinstance(item, ast.Name) and item.id in names for item in node.args)
                   for node in ast.walk(task.node))

    def _sends_inside(self, call, made, sent):
        """(name of the task call, file, line): a function of the project gets the row and sends its key at once."""
        targets = [target for target in self.model.resolve_call(call, self.file) if getattr(target, "node", None) is not None and target.file]
        if len(targets) != 1:
            return None
        target = targets[0]
        if any(is_atomic_context(item) for item in target.node.decorator_list):
            pass   # a block inside the open one: the outer commit counts
        names = [item.name for item in base.parameters_of(target.node)]
        names = names[1:] if target.cls is not None and not target.is_static else names
        given = {name for name, argument in zip(names, call.args) if self._is_the_row(argument, sent)}
        given |= {keyword.arg for keyword in call.keywords if keyword.arg and self._is_the_row(keyword.value, sent)}
        other = EarlyTasks(self.model, target.file)
        for node in (node for statement in target.node.body for node in self._now(statement)):
            if isinstance(node, ast.Call) and self._is_send(node) and not self._waits(node) and any(
                    isinstance(item, ast.Name) and item.id in given for argument in [*node.args, *(word.value for word in node.keywords)] for item in ast.walk(argument)):
                task = other._task(node)
                if task is None or not self._comes_again(task) and self._reads_row(task):
                    return target.name, target.file, node.lineno
        return None

    @staticmethod
    def _is_the_row(argument, sent):
        return isinstance(argument, ast.Name) and argument.id == sent or isinstance(argument, ast.Attribute) and argument.attr in ROW_KEYS and flow_module.key(argument.value) == sent

    # ---------- post_save ----------
    def _in_signal(self, info, function):
        """@receiver(post_save, sender=Order): send.delay(instance.id), while orders are made inside a transaction."""
        sender = self._sender(function)
        if sender is None:
            return
        for node in (node for statement in function.body for node in self._now(statement)):
            if not (isinstance(node, ast.Call) and self._is_send(node)) or self._waits(node):
                continue
            if not any(isinstance(item, ast.Attribute) and item.attr in ROW_KEYS and isinstance(item.value, ast.Name) and item.value.id == "instance"
                       for argument in [*node.args, *(word.value for word in node.keywords)] for item in ast.walk(argument)):
                continue
            task = self._task(node)
            if task is not None and (self._comes_again(task) or not self._reads_row(task)):
                continue
            place = self._made_in_transaction(sender)
            if place is not None:
                yield node.lineno, "signal-inside-transaction", "{} runs in post_save of {}, and {} makes such rows inside a transaction that is still open then: the worker can start " \
                    "before the commit and does not find the row".format(ast.unparse(node.func), sender.short_name, place)
                return

    def _sender(self, function):
        for item in function.decorator_list:
            if isinstance(item, ast.Call) and flow_module.last_name(item.func) == "receiver" and item.args and "post_save" in ast.unparse(item.args[0]):
                given = base.keyword_value(item, "sender")
                kind = self.model.type_of(given, self.file) if given is not None else None
                return self.django.model(kind) if kind is not None and kind.kind == "class" else None
        return None

    def _made_in_transaction(self, row):
        kept = self._kept.setdefault("made in transaction", {})
        if row.name not in kept:
            kept[row.name] = self._find_maker(row)
        return kept[row.name]

    def _find_maker(self, row):
        for file in self.model.passing([file for file in self.model.files if not base.is_test_path(file) and "/migrations/" not in "/" + file and "/management/" not in "/" + file
                                        and ("atomic" in self.model.source(file) or self.requests_are_atomic and row.short_name in self.model.source(file))]):
            tree = self.model.tree(file)
            other = EarlyTasks(self.model, file)
            for function in [node for node in ast.walk(tree) if isinstance(node, base.FUNCTION_NODES)] if tree is not None else ():
                info = self.model.function_info(function, file)
                for body, _words in other.open_parts(info, function) if info is not None else ():
                    for _name, (line, table, _node) in other._made_rows(body).items():
                        if table == row.short_name:
                            return "{}:{}".format(file, line)
        return None
