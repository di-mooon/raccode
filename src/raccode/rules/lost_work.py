"""Work that has no effect: a change of a row that nothing reads or saves afterwards, a form whose own clean() switches the unique checks off,
a write that failed while the visitor gets the answer of success."""
import re

from raccode.core import CHECK, MIGRATION_FILE_PATTERN, is_silent_rule, is_test_file, sub_rule_of
from raccode.flow import api as flow_module
from raccode.model import base
from raccode.model.reach import contexts
from raccode.shared import project_model
from raccode.syntax import ast

READS_A_ROW = {"get", "aget", "first", "afirst", "last", "alast", "latest", "earliest", "get_object_or_404", "aget_object_or_404"}
WRITE_NAMES = {"save", "asave"}
MODEL_FORM = "django.forms.ModelForm"
ASKS_ITSELF = re.compile(r"\.(filter|exists|exclude|count)\(|\bobjects\.|validate_unique|IntegrityError")
LOST_FIXES = {
    "change-dropped": "save the row (save(update_fields=['{0}'])), or delete the assignment",
    "field-not-in-update": "add '{0}' to update_fields, or delete the assignment"}
ROW_CHANGES = WRITE_NAMES | {"create", "acreate", "update", "aupdate", "delete", "adelete", "bulk_create", "bulk_update", "get_or_create", "update_or_create", "add", "remove", "set"}
TELLS_NOBODY = re.compile(r"^(?:\w+\.)*(?:log|logger|logging|LOG|LOGGER|_logger|print|traceback|sentry_sdk|capture_exception|getLogger\(.*\))\b", re.I)
SIDE_WORK = re.compile(r"(?:^|[^a-z])(?:logs?|audits?|track\w*|stats?|statistics?|metrics?|history|notif\w*|activity|activities|visits?|views?_count|last_\w+)(?![a-z])")
ANSWER_FIX = "tell the visitor that it failed: answer with an error (or messages.error) in the except, or let the error through"
UNIQUE_FIX = "call super().clean() first: def clean(self): cleaned_data = super().clean(); ..."


def is_side_work(text):
    """AuditLog, page_visits: nobody waits for its success."""
    return SIDE_WORK.search(re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", text).lower()) is not None


def check_lost_work(file_path, changed_lines, findings):
    """STATE_NOT_SAVED/change-dropped, STATE_NOT_SAVED/field-not-in-update, VALIDATOR_CHECKS_NOTHING/unique-check-off"""
    if is_silent_rule("STATE_NOT_SAVED/change-dropped", "STATE_NOT_SAVED/field-not-in-update") or is_test_file(file_path) or MIGRATION_FILE_PATTERN.search(file_path):
        return
    model = project_model()
    if not model.django.used or model.tree(file_path) is None:
        return
    for line, sub_rule, message, field in LostWork(model, file_path).changes():
        if line in changed_lines:
            findings.add(CHECK, file_path, line, "STATE_NOT_SAVED", message, LOST_FIXES[sub_rule].format(field), sub_rule=sub_rule_of("STATE_NOT_SAVED", sub_rule))


def check_unique_forms(file_path, changed_lines, findings):
    """VALIDATOR_CHECKS_NOTHING/unique-check-off"""
    if is_silent_rule("VALIDATOR_CHECKS_NOTHING/unique-check-off"):
        return
    model = project_model()
    if is_test_file(file_path) or not model.django.used or model.tree(file_path) is None or "def clean(" not in model.source(file_path):
        return
    for line, message in LostWork(model, file_path).open_forms():
        if line in changed_lines:
            findings.add(CHECK, file_path, line, "VALIDATOR_CHECKS_NOTHING", message, UNIQUE_FIX, sub_rule=sub_rule_of("VALIDATOR_CHECKS_NOTHING", "unique-check-off"))


def check_failed_writes(file_path, changed_lines, findings):
    """SWALLOWED_ERROR/failed-write-hidden"""
    if is_silent_rule("SWALLOWED_ERROR/failed-write-hidden"):
        return
    model = project_model()
    if is_test_file(file_path) or not model.django.used or model.tree(file_path) is None:
        return
    for line, message in LostWork(model, file_path).failed_writes():
        if line in changed_lines:
            findings.add(CHECK, file_path, line, "SWALLOWED_ERROR", message, ANSWER_FIX, sub_rule=sub_rule_of("SWALLOWED_ERROR", "failed-write-hidden"))


def check_unread_validity(file_path, changed_lines, findings):
    """SWALLOWED_ERROR/validity-not-read"""
    if is_silent_rule("SWALLOWED_ERROR/validity-not-read"):
        return
    model = project_model()
    if is_test_file(file_path) or model.tree(file_path) is None or ".is_valid()" not in model.source(file_path) or "cleaned_data" not in model.source(file_path):
        return
    for line, name in LostWork(model, file_path).unread_validity():
        if line in changed_lines:
            findings.add(CHECK, file_path, line, "SWALLOWED_ERROR", "nothing reads the answer of {0}.is_valid(), and the loop over {0} below takes cleaned_data: a row with an error has none of its values, it is passed over "
                         "or half read, and nobody is told".format(name), "if not {0}.is_valid(): show the form again with {0}.errors".format(name), sub_rule=sub_rule_of("SWALLOWED_ERROR", "validity-not-read"))


class LostWork:
    def __init__(self, model, file):
        self.model, self.django, self.file = model, model.django, file

    # ---------- changes of a row ----------
    def changes(self):
        module = flow_module.Module(self.model.tree(self.file), self.file, self.model.source(self.file))
        for function in module.functions:
            targets = [target for node in base.own_nodes(function) if isinstance(node, (ast.Assign, ast.AugAssign))
                       for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
                       if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)]
            targets = [target for target in targets if self._row(target) is not None]
            if not targets or any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("locals", "vars") for node in base.own_nodes(function)):
                continue
            try:
                flow = module.flow(function)
            except flow_module.FlowTooLarge:
                continue
            told = set()
            for target in targets:
                find = self._left_out_of_self if target.value.id == "self" else self._lost
                found = find(flow, function, target) if target.value.id not in told else None
                if found is not None:
                    told.add(target.value.id)
                    yield (target.lineno, *found, target.attr)

    def _row(self, target):
        found = self.model.type_of(target.value, self.file)
        row = self.django.model(found) if found is not None and found.kind == "instance" else None
        return row if row is not None and target.attr in row.fields else None

    def _lost(self, flow, function, target):
        name = target.value
        kinds = [self._read_here(definition) for definition in flow.definitions(name)]
        shared = {id(node.value) for node in base.own_nodes(function) if isinstance(node, ast.Assign) and len(node.targets) > 1}   # self.object = order = ...
        if not kinds or not all(kinds) or any(id(definition.value) in shared for definition in flow.definitions(name)):
            return None
        reads = [node for node in flow.reads_of(name.id) if node is not name]
        inside = {id(node) for node in base.own_nodes(function)}
        if any(id(node) not in inside for node in reads):   # a function inside keeps the row
            return None
        after = flow.units_after(flow.units_of(name))
        later = [node for node in reads if any(after[unit] for unit in flow.units_of(node)) and set(map(id, flow.definitions(node))) & set(map(id, flow.definitions(name)))]
        if any(after[unit] for definition in flow.definitions(name) for unit in flow.units_of(definition.node)):   # the next round of a loop reads another row first
            later = [node for node in later if node.lineno > name.lineno]
        uses = [node for node in later if not self._is_set(flow, node)]
        row = self._row(target)
        if not uses and kinds == ["read"] * len(kinds) and not any(self._gives_away(flow, node, row) for node in reads):
            return "change-dropped", "{0}.{1} is changed on a row that was just read, and nothing saves, returns or reads {0} afterwards: the change is lost".format(name.id, target.attr)
        saves = [flow.parent.get(id(flow.parent.get(id(node)))) for node in uses]
        if uses and all(isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr in WRITE_NAMES and call.func.value in uses for call in saves) \
                and not any(self._gives_away(flow, node, row) for node in reads if node not in uses):
            named = [base.string_elements(value) if value is not None else None for value in (base.keyword_value(call, "update_fields") for call in saves)]
            if all(names is not None and target.attr not in names and target.attr + "_id" not in names for names in named) and not self._saves_more(row):
                return "field-not-in-update", "{0}.{1} is changed, but save(update_fields=[{2}]) at line {3} leaves it out, and nothing reads {0} afterwards: the change is lost".format(
                    name.id, target.attr, ", ".join(map(repr, named[0])), saves[0].lineno)
        return None

    def _left_out_of_self(self, flow, function, target):
        """def close(self): self.closed_at = now(); self.save(update_fields=["status"]). Whoever called the method holds the row, but takes it for saved.
        Another method that may save the row in between, and a caller that saves it once more, keep the change."""
        info, row = self.model.function_info(function, self.file), self._row(target)
        if info is None or info.cls is None or any(isinstance(node, ast.Name) and node.id == "self" and not isinstance(node.ctx, ast.Load) for node in ast.walk(function)):
            return None
        after, names = flow.units_after(flow.units_of(target.value)), {target.attr, re.sub("_id$", "", target.attr), target.attr + "_id"}
        later = [node for node in base.own_nodes(function) if isinstance(node, ast.Call) and any(after[unit] for unit in flow.units_of(node))]
        saves = [call for call in later if isinstance(call.func, ast.Attribute) and call.func.attr in WRITE_NAMES and base.dotted_text(call.func.value) == "self"]
        named = [base.string_elements(value) if value is not None else None for value in (base.keyword_value(call, "update_fields") for call in saves)]
        if not saves or not all(found is not None and not names & set(found) for found in named) or self._saves_more(row):
            return None
        if any(self._may_save_self(call, names) for call in later if call not in saves) or any(self._saves_again(site, names, info) for site in self.model.calls_named(info.name, tests=False)):
            return None
        return "field-not-in-update", "self.{0} is changed, but save(update_fields=[{1}]) at line {2} leaves it out, and no other save of the row follows: the change is lost".format(
            target.attr, ", ".join(map(repr, named[0])), saves[0].lineno)

    def _may_save_self(self, call, names):
        """The row is an argument, stands in super(), is updated by a query, or a method of its own that is unknown or writes."""
        if any(isinstance(value, ast.Name) and value.id == "self" for value in [*call.args, *(word.value for word in call.keywords)]):
            return True
        if not isinstance(call.func, ast.Attribute):
            return isinstance(call.func, ast.Name) and call.func.id == "super"
        if any(word.arg in names or word.arg is None for word in call.keywords) and call.func.attr in ROW_CHANGES:
            return True
        if base.dotted_text(call.func.value) != "self":
            return False
        found = self.model.resolve_call(call, self.file)
        return not found and re.match(r"get_\w+_display$", call.func.attr) is None or any(re.search(r"\bsave\(|\bupdate\(|\bbulk_update\(|_save\b", ast.unparse(item.node)) for item in found)

    def _saves_again(self, site, names, method):
        """order.close(); order.save()   def save(self): self.close(); super().save()   A caller whose row has no known type counts too; a save before the call does not."""
        targets = self.model.resolve_call(site.node, site.file)
        if targets and method.key not in {found.key for found in targets}:
            return False
        if site.function is None or not isinstance(site.node.func, ast.Attribute):
            return True
        holder = base.dotted_text(site.node.func.value)
        for call in [node for node in ast.walk(site.function.node) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.lineno >= site.line]:
            if call.func.attr in ("bulk_update", "abulk_update") or call.func.attr in WRITE_NAMES and holder == "self" and isinstance(call.func.value, ast.Call):
                return True
            if call.func.attr in WRITE_NAMES and base.dotted_text(call.func.value) == holder:
                fields = base.keyword_value(call, "update_fields")
                listed = base.string_elements(fields) if fields is not None else None
                if listed is None or names & set(listed):
                    return True
        return False

    def _read_here(self, definition):
        """"read": the row of .get() and the like; "row": one of the rows of a query in a loop."""
        value = definition.value.value if isinstance(definition.value, ast.Await) else definition.value
        if definition.kind in ("assign", "walrus") and isinstance(value, ast.Call) and flow_module.last_name(value.func) in READS_A_ROW \
                and self._asks_the_table(value):
            return "read"
        return "row" if definition.kind == "for" and isinstance(value, ast.Call) else None

    def _asks_the_table(self, call):
        """Not rows_by_id.get(1): the dict keeps the row."""
        if not isinstance(call.func, ast.Attribute):
            return True
        found = self.model.type_of(call.func.value, self.file)
        return found is not None and found.kind in ("queryset", "manager") or call.func.attr.endswith("_or_404")

    @staticmethod
    def _is_set(flow, node):
        """row.field = value reads the name row, but nothing of the row."""
        above = flow.parent.get(id(node))
        return isinstance(above, ast.Attribute) and isinstance(above.ctx, ast.Store)

    @staticmethod
    def _gives_away(flow, node, row):
        """Another name may hold the row now: it is an argument, a value, or a relation that remembers it."""
        above = flow.parent.get(id(node))
        if isinstance(above, (ast.If, ast.While, ast.BoolOp, ast.UnaryOp, ast.Compare)):
            return False
        return not (isinstance(above, ast.Attribute) and (above.attr in row.fields or above.attr in ("pk", "id") or isinstance(above.ctx, ast.Store) or above.attr in WRITE_NAMES))

    @staticmethod
    def _saves_more(row):
        """save() of the project adds fields itself."""
        found = row.cls.find("save")[1]
        return getattr(found, "node", None) is not None and "update_fields" in ast.unparse(found.node)

    # ---------- a formset whose errors nobody reads ----------
    def unread_validity(self):
        for function in [node for node in ast.walk(self.model.tree(self.file)) if isinstance(node, base.FUNCTION_NODES)]:
            own = list(base.own_nodes(function))
            asked = [node.value for node in own if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute)
                     and node.value.func.attr == "is_valid" and not node.value.args and not node.value.keywords and base.dotted_text(node.value.func.value)]
            for call in asked:
                name = base.dotted_text(call.func.value)
                rounds = [node for node in own if isinstance(node, (ast.For, ast.AsyncFor)) and node.lineno > call.lineno and goes_over(node.iter, name)]
                if any("cleaned_data" in ast.unparse(statement) for node in rounds for statement in node.body) and not self._reads_errors(own, call):
                    yield call.lineno, name

    @staticmethod
    def _reads_errors(own, call):
        """.errors of anything, a second is_valid() whose answer is read, or the formset is given to a page, which shows them."""
        name = base.dotted_text(call.func.value)
        return any(isinstance(node, ast.Attribute) and node is not call.func and (node.attr.endswith("errors") or node.attr in ("is_valid", "has_error", "total_error_count")) for node in own) or any(
            isinstance(node, ast.Call) and re.search(r"(?i)render|Template|context", base.dotted_text(node.func) or "") and any(base.dotted_text(part) == name for part in ast.walk(node))
            or isinstance(node, ast.Dict) and any(base.dotted_text(value) == name for value in node.values) for node in own)

    # ---------- a write that failed ----------
    def failed_writes(self):
        for function in [node for node in ast.walk(self.model.tree(self.file)) if isinstance(node, base.FUNCTION_NODES)]:
            tries = [node for node in base.own_nodes(function) if isinstance(node, ast.Try)]
            writes = [node for node in base.own_nodes(function) if isinstance(node, ast.Call) and self._is_write(node)] if tries else []
            if not writes or is_side_work(function.name):
                continue
            for node in tries:
                inside = {id(item) for statement in node.body for item in ast.walk(statement)}
                handler = next((item for item in node.handlers if self._is_silent(item)), None)
                if handler is None or not all(id(item) in inside for item in writes) or is_side_work(ast.unparse(writes[0].func)):
                    continue
                answer = self._answer_after(function, node, inside)
                info = self.model.function_info(function, self.file) if answer is not None else None
                if info is not None and "request" in contexts(self.model, info, self.file):
                    yield handler.lineno, "{}() at line {} is the only write of {}; when it fails, the error goes to the log only and the visitor gets the same answer as after success " \
                        "(line {})".format(base.dotted_text(writes[0].func) or writes[0].func.attr, writes[0].lineno, function.name, answer.lineno)
                    break

    def _is_write(self, call):
        if not isinstance(call.func, ast.Attribute) or call.func.attr not in ROW_CHANGES:
            return False
        found = self.model.type_of(call.func.value, self.file)
        if found is not None and self.django.model(found) is not None:
            return True
        return call.func.attr == "save" and re.search(r"form|serializer", ast.unparse(call.func.value), re.I) is not None

    @staticmethod
    def _is_silent(handler):
        """except Exception: only a line in the log."""
        names = {flow_module.last_name(item) for item in (handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type])} if handler.type is not None else {"Exception"}
        return bool(names & {"Exception", "BaseException", "DatabaseError", "Error"}) and all(
            isinstance(item, ast.Pass) or isinstance(item, ast.Expr) and (isinstance(item.value, ast.Constant) or isinstance(item.value, ast.Call) and TELLS_NOBODY.search(ast.unparse(item.value.func)))
            for item in handler.body)

    @staticmethod
    def _answer_after(function, node, inside):
        """The return behind the try statement that both ways reach; None when something set in the try is read there."""
        later = [item for item in base.own_nodes(function) if getattr(item, "lineno", 0) > node.end_lineno]
        kept = {item.id for item in ast.walk(node) if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store)}
        if any(isinstance(item, ast.Name) and item.id in kept for item in later) or any(isinstance(item, ast.Return) and id(item) in inside for item in ast.walk(node)) \
                or any(isinstance(item, (ast.Return, ast.Raise)) for statement in node.orelse for item in ast.walk(statement)):
            return None
        return next((item for item in later if isinstance(item, ast.Return) and item.value is not None), None)

    # ---------- forms ----------
    def open_forms(self):
        """clean() of a ModelForm without super().clean(): Django then asks no unique rule, the database answers with an error."""
        for node in ast.walk(self.model.tree(self.file)):
            if not isinstance(node, ast.ClassDef):
                continue
            clean = next((item for item in node.body if isinstance(item, ast.FunctionDef) and item.name == "clean"), None)
            info = self.model.class_info(node, self.file) if clean is not None else None
            if info is None or not any(isinstance(item, base.ExternalClass) and (item.name in (MODEL_FORM, "django.forms.models.ModelForm")) for item in info.mro):
                continue
            text = ast.unparse(node)
            if self._calls_parent(clean) or ASKS_ITSELF.search(text) or "IntegrityError" in self.model.source(self.file):
                continue
            meta = self.django.meta_class(info)
            row = self._row_of_form(meta) if meta is not None else None
            names = self._names(meta, row) if row is not None else None
            rule = next((fields for fields in [(field.name,) for field in row.fields.values() if field.unique] + list(row.unique_together) if set(fields) <= names and not any(getattr(row.fields.get(name), "primary_key", False) for name in fields)), None) if names else None
            if rule is not None and not self._is_caught(info) and self._is_saved(info):
                yield clean.lineno, "clean() of {} does not call super().clean(): ModelForm.clean() is what switches the unique checks on, so a second {} with the same {} passes the form and " \
                    "save() fails with IntegrityError (an error page instead of a message)".format(node.name, row.short_name, ", ".join(rule))

    @staticmethod
    def _calls_parent(clean):
        return any(isinstance(node, ast.Attribute) and node.attr in ("clean", "_validate_unique") and not (isinstance(node.value, ast.Name) and node.value.id == "self" and node.attr == "clean")
                   for node in ast.walk(clean))

    def _row_of_form(self, meta):
        attribute = meta.attributes.get("model")
        return self.django.model_named(attribute.value, attribute.file) if attribute is not None and attribute.value is not None else None

    @staticmethod
    def _names(meta, row):
        fields, left = meta.attributes.get("fields"), meta.attributes.get("exclude")
        listed = base.string_elements(fields.value) if fields is not None and fields.value is not None else None
        if fields is not None and listed is None and base.constant_value(fields.value) != "__all__":
            return None
        gone = base.string_elements(left.value) if left is not None and left.value is not None else []
        if gone is None:
            return None
        names = set(listed) if listed is not None else {name for name, field in row.fields.items() if field is not None and not field.auto
                                                        and base.constant_value((field.keywords or {}).get("editable"), True) is not False}
        return names - set(gone)

    def _is_saved(self, info):
        """Somebody lets the form write the row and does not expect the error: a view that makes or changes rows, form = OrderForm(...) with form.save(), the form of an admin."""
        name = re.escape(info.name.rpartition(".")[2])
        for file in self.model.files_with(info.name.rpartition(".")[2]):
            tree = self.model.tree(file) if not is_test_file(file) else None
            for node in tree.body if tree is not None else ():
                if not isinstance(node, (ast.ClassDef, *base.FUNCTION_NODES)) or node is info.node:
                    continue
                text = ast.unparse(node)
                if not re.search(r"\b" + name + r"\b", text) or re.search(r"except (?:\w+\.)*(?:Exception|Error|DatabaseError)\b", text):
                    continue
                if isinstance(node, ast.ClassDef) and re.search(r"(?m)^    form(?:_class)? = (?:\w+\.)*" + name + r"$", text) and (
                        re.search(r"\bform\.save\(", text) or any(re.search(r"(?:Create|Update|Edit|Admin|Inline)", ast.unparse(parent)) for parent in node.bases) and "def form_valid" not in text
                        or "super().form_valid" in text and any(re.search(r"(?:Create|Update|Edit)", ast.unparse(parent)) for parent in node.bases)):
                    return True
                made = set(re.findall(r"\b(\w+) = (?:\w+\.)*" + name + r"\(", text))
                if any(re.search(r"\b" + form + r"\.save\(", text) for form in made):
                    return True
        return False

    def _is_caught(self, info):
        """Somebody who uses the form expects the error of the database."""
        return any("IntegrityError" in self.model.source(file) for file in self.model.files_with(info.name.rpartition(".")[2]))


def goes_over(node, name):
    """for form in formset, in formset.forms, in enumerate(formset)"""
    return any(base.dotted_text(item) in (name, name + ".forms", name + ".initial_forms", name + ".extra_forms") for item in ([node] if not isinstance(node, ast.Call) else node.args))
