"""Names in queries that no field, relation or annotation of the model has: the query raises FieldError when it runs.

Left to the type checkers: a name of the model itself written as an argument of a queryset method (django-stubs reads those)."""
import ast
import re

from raccode.model.base import all_nodes, AttributeInfo, Record, constant_value, dotted_text, keyword_value, last_part
from raccode.model.loading import is_unbound
from raccode.names.closed import MISSING, holds
from raccode.names.sinks import BY_KEYS, BY_VALUE, SAME_ROWS, QuerySinks
from raccode.names.texts import CHANGES, covers, once

FILTERS = {"filter", "exclude", "get", "aget", "get_or_create", "aget_or_create", "update_or_create", "aupdate_or_create", "create", "acreate"}
MAKERS = {name for name in FILTERS if "create" in name}
ORDERS = {"order_by", "latest", "earliest", "alatest", "aearliest", "distinct"}
FIELD_LISTS = {"values", "values_list", "only", "defer", "in_bulk"}
EXPRESSIONS = {"annotate", "alias", "aggregate", "aaggregate", "update", "aupdate"}
ROWS = {"dates", "datetimes"}
METHODS = FILTERS | ORDERS | FIELD_LISTS | EXPRESSIONS | ROWS
SHORTCUTS = {"django.shortcuts.get_object_or_404", "django.shortcuts.get_list_or_404", "django.shortcuts.aget_object_or_404",
             "django.shortcuts.aget_list_or_404"}
MAX_STEPS = 8
OTHER_QUERY = {"Subquery", "Exists", "OuterRef", "Value", "RawSQL"}
ALL_ARGUMENTS = {"Coalesce", "Concat", "Greatest", "Least", "SearchVector", "NullIf", "StrIndex", "ConcatPair"}
# expressions whose first argument, given as a text, is the name of a field; SearchQuery("cheese") and KeyTextTransform("city", ...) are not
FIRST_ARGUMENT = ALL_ARGUMENTS | {
    "F", "Count", "Sum", "Avg", "Min", "Max", "StdDev", "Variance", "ArrayAgg", "StringAgg", "JSONBAgg", "BitAnd", "BitOr", "BitXor", "BoolAnd",
    "BoolOr", "AnyValue", "Cast", "Collate", "Lower", "Upper", "Length", "Trim", "LTrim", "RTrim", "Left", "Right", "Substr", "Replace", "Reverse",
    "Repeat", "LPad", "RPad", "Chr", "Ord", "MD5", "SHA1", "SHA224", "SHA256", "SHA384", "SHA512", "Abs", "Ceil", "Floor", "Round", "Sqrt", "Power",
    "Mod", "Exp", "Ln", "Log", "Sign", "FirstValue", "LastValue", "Lag", "Lead", "NthValue", "TrigramSimilarity", "TrigramDistance"}
DEFAULTS = {"defaults", "create_defaults"}
ASKS = re.compile(r"\.\s*(?:" + "|".join(sorted(METHODS)) + r")\s*\(|_or_404\b")
INSIDE = r"[^()]*(?:\((?:[^()]|\([^()]*\))*\)[^()]*)*"   # the arguments of a call up to here, with calls among them
# a function that may hand a parameter on to a query, by the words of its file: sinks.py reads it itself
MAY_BE_SINK = re.compile(r"\b(?:" + "|".join(sorted(BY_VALUE)) + r")\(|\b(?:" + "|".join(sorted(BY_KEYS)) + r")\(" + INSIDE + r"\*\*|\b(?:values|values_list|only|defer)\(" + INSIDE + r"\*\w")
SINK_WORDS = tuple(name + "(" for name in sorted(BY_VALUE)) + ("**", "values(", "values_list(", "only(", "defer(")
SECOND_NAME = re.compile(r"^[ \t]*(?:\w+\.)*(\w+)[ \t]*(?::[^=\n]+)?=[ \t]*([\w.]+)[ \t]*(?:\(|$)", re.M)
WORD_BEFORE, WORD_AFTER = re.compile(r"\w+(?=[ \t]*$)"), re.compile(r"[ \t]*(\w+)")
DEFINED = re.compile(r"^[ \t]*(?:async[ \t]+)?(?:def|class)[ \t]+(\w+)", re.M)


def _renamed(source):
    """(new name, old name) of every `sort_rows as ordered`."""
    parts = source.split(" as ")
    for left, right in zip(parts, parts[1:]):
        old, new = WORD_BEFORE.search(left[-80:]), WORD_AFTER.match(right)
        if old and new:
            yield new.group(1), old.group()


class Hit(Record):
    """A place where a name is used that the closed set does not have. because: other lines the finding is made of, a branch that changed one of them made it."""
    __slots__ = ("sub_rule", "file", "line", "name", "answer", "target", "message", "fix", "because")

    def is_of(self, changed_lines):
        return self.line in changed_lines or any(line in changed_lines for line in self.because or ())


class QueryNames:
    def __init__(self, offers, texts):
        self.model, self.offers, self.texts, self.sinks = offers.model, offers, texts, QuerySinks(offers.model)
        self.budget, self.kept, self._names = texts.budget, texts.kept, None
        self._calls = None

    def find(self, file):
        if not self.model.django.used:
            return
        words = self._sink_names()
        if not ASKS.search(self.model.source(file)) and not (words and self._calls.search(self.model.source(file))):
            return
        tree = self.model.tree(file)
        for node in all_nodes(tree) if tree is not None else ():
            if not isinstance(node, ast.Call):
                continue
            self.budget.check()
            if isinstance(node.func, ast.Attribute) and node.func.attr in METHODS and (node.args or node.keywords):
                info = self.row_of(node.func.value, file)
                if info is not None and not self._is_written_here(node, file):
                    yield from self._check_method(node, node.func.attr, info, file)
            elif isinstance(node.func, ast.Name) and node.func.id.endswith("_or_404") and node.args:
                definition = self.model.resolve(node.func, file)
                if definition is not None and definition.name in SHORTCUTS:
                    info = self.row_of(node.args[0], file)
                    if info is not None:
                        yield from self._check_lookups(node.keywords, node.args[1:], info, file, plain=True)
            if len(node.args) + len(node.keywords) > 1 and last_part(dotted_text(node.func) or getattr(node.func, "attr", "")) in words:   # the rows and the names
                for function in self.model.resolve_call(node, file):
                    for sink in self.sinks.of(function) if getattr(function, "node", None) is not None and function.file else ():
                        yield from self._check_sink(node, sink, file)

    def learn(self):
        """What find() reads once of the whole project."""
        self._sink_names()
        self.offers.made("")

    def _sink_names(self):
        """Names of the functions and classes of the files that hand names on to a query."""
        if self._names is None:
            self._names = {name for file in self.model.files if holds(self.model.source(file), SINK_WORDS, MAY_BE_SINK) for name in DEFINED.findall(self.model.source(file))}
            # sort = report.sort, by_title = Sorter("title"), import sort_rows as ordered: the call has the other name
            pairs = {(found[0], found[1].rpartition(".")[2]) for source in map(self.model.source, self.model.files) if self._names for found in SECOND_NAME.findall(source)}
            pairs |= {pair for source in map(self.model.source, self.model.files) if self._names and " as " in source for pair in _renamed(source)}
            for _step in range(2):
                self._names |= {new for new, old in pairs if old in self._names}
            self._calls = re.compile(r"\b(?:" + "|".join(sorted(self._names)) + r")\(") if self._names else None
        return self._names

    def _check_sink(self, node, sink, file):
        """sort_queryset(orders, request, ["title"]): the names go to order_by() inside the function."""
        rows, names = (argument_of(self.model, node, file, sink.function, item) for item in (sink.rows, sink.names))
        info = self.row_of(rows, file) if rows is not None and names is not None else None
        if info is None:
            return
        read = {"value": self.texts.values, "elements": self.texts.elements, "keys": self.texts.keys}[sink.way]
        for text, place, where in read(names, file):
            yield from self._check_text(text, place, where, info, node, file)

    def _is_written_here(self, node, file):
        """Order.create(...) or a manager with a filter() of its own: the method of the project decides what the names mean."""
        found = self.model.type_of(node.func.value, file)
        return found is not None and found.kind == "class" or any(target.file for target in self.model.resolve_call(node, file))

    def row_of(self, node, file):
        """ModelInfo of a queryset, a manager, or a model class."""
        found = self.model.type_of(node, file)
        if found is None:
            return self._late_row(node, file, 0) if "get_model" in self.model.source(file) else None
        if found.kind not in ("queryset", "manager", "class"):
            return None
        return self.offers.django.model(found)

    @once
    def _late_row(self, node, file, depth):
        """The model of get_model("shop", "Order").objects.filter(...), also through a constant, a class attribute or a variable."""
        if depth > MAX_STEPS:
            return None
        if isinstance(node, ast.Call):
            name = last_part(dotted_text(node.func) or "")
            texts = [constant_value(item) for item in node.args]
            if name == "get_model" and texts and all(isinstance(text, str) for text in texts):
                return self.offers.django.model_by_label(".".join(texts[:2]))
            if isinstance(node.func, ast.Attribute) and node.func.attr in SAME_ROWS:
                return self._late_row(node.func.value, file, depth + 1)
            return None
        if isinstance(node, ast.Attribute):
            if node.attr in ("objects", "_default_manager"):
                return self._late_row(node.value, file, depth + 1)
            function = self.model.enclosing_function(node, file)
            if isinstance(node.value, ast.Name) and node.value.id == "self" and function is not None and function.cls is not None:
                _owner, found = function.cls.find(node.attr)
                if isinstance(found, AttributeInfo) and found.value is not None and not found.in_init:
                    return self._late_row(found.value, found.file, depth + 1)
            return None
        if not isinstance(node, ast.Name):
            return None
        rows = [self._late_row(value, file, depth + 1) for kind, value, statement in self.texts.bindings(node.id, node, file)[0]
                if kind == "value" and not covers(statement, node)]   # orders = narrow(orders): the one before
        if rows:
            return rows[0] if all(row is rows[0] for row in rows) else None
        definition = self.model.resolve(node, file)
        value = getattr(definition.node, "value", None) if definition is not None and definition.kind == "constant" else None
        return self._late_row(value, definition.file, depth + 1) if value is not None else None

    # ---------- the names of one call ----------
    def _check_method(self, node, method, info, file):
        if method in FILTERS:
            conditions = node.args if method not in MAKERS else []   # the first argument of get_or_create() is defaults
            hits = self._check_lookups([item for item in node.keywords if item.arg not in DEFAULTS], conditions, info, file, plain=False)
            for hit in hits:   # Order(total=1) and with it create() take a property of the class too
                if method not in MAKERS or hit.name not in DEFAULTS and self.offers.attribute(info.cls, hit.name).state == MISSING:
                    yield hit
        elif method in ORDERS | FIELD_LISTS | ROWS:
            arguments = node.args[:1] if method in ROWS else node.args if method != "in_bulk" else []
            for argument in arguments:
                if isinstance(argument, ast.Constant):
                    if method in ROWS or "__" in str(argument.value) and method in ("values", "values_list"):
                        yield from self._check_text(argument.value, argument, file, info, node, file)
                elif isinstance(argument, ast.Starred):
                    for text, place, where in self.texts.elements(argument.value, file):
                        yield from self._check_text(text, place, where, info, node, file)
                elif method in ORDERS and isinstance(argument, (ast.Name, ast.Subscript, ast.IfExp, ast.JoinedStr, ast.BinOp, ast.Attribute)) \
                        or method in ORDERS and isinstance(argument, ast.Call) and isinstance(argument.func, ast.Attribute) \
                        and argument.func.attr in CHANGES | {"get"}:
                    for text, place, where in self.texts.values(argument, file):
                        yield from self._check_text(text, place, where, info, node, file)
                else:
                    yield from self._check_expression(argument, info, file)
            for keyword in node.keywords:
                yield from self._check_expression(keyword.value, info, file)
        elif method in EXPRESSIONS:
            for argument in node.args:
                yield from self._check_expression(argument, info, file)
            for keyword in node.keywords:
                yield from self._check_expression(keyword.value, info, file)
                if keyword.arg is None and method in ("update", "aupdate"):
                    for text, place, where in self.texts.keys(keyword.value, file):
                        yield from self._check_text(text, place, where, info, node, file)

    def _check_lookups(self, keywords, arguments, info, file, plain):
        """plain: names of the model itself count too, no type checker reads this call."""
        for keyword in keywords:
            if keyword.arg is None:
                for text, place, where in self.texts.keys(keyword.value, file):
                    yield from self._check_text(text, place, where, info, keyword.value, file)
            elif plain or "__" in keyword.arg:
                yield from self._check_text(keyword.arg, keyword, file, info, keyword, file)
        for argument in arguments:
            yield from self._check_expression(argument, info, file)

    def _check_text(self, text, place, where, info, call, file):
        """The place is in the file of the query, else the query itself is shown."""
        text = text.lstrip("-+") if isinstance(text, str) else ""
        if not text or text == "?" or not text.replace("_", "a").isalnum():
            return
        answer = self.offers.query_path(info, text)
        if answer.state == MISSING:
            yield Hit(sub_rule="query-name", file=file, line=(place if where == file else call).lineno, name=text, answer=answer, target=info)

    def _check_expression(self, node, info, file):
        """Names inside Q(), F(), Count(), When() and other expressions that are written in the call."""
        if isinstance(node, ast.Starred):
            node = node.value
        if isinstance(node, ast.BinOp):
            yield from self._check_expression(node.left, info, file)
            yield from self._check_expression(node.right, info, file)
        elif isinstance(node, ast.UnaryOp):
            yield from self._check_expression(node.operand, info, file)
        elif isinstance(node, (ast.List, ast.Tuple)):
            for item in node.elts:
                yield from self._check_expression(item, info, file)
        elif isinstance(node, ast.Name):
            yield from self._check_variable(node, info, file)
        elif isinstance(node, ast.Call):
            yield from self._check_call(node, info, file)

    def _check_variable(self, node, info, file):
        """query = Q(name=1); query |= Q(title=1); orders.filter(query). Read once for a model and a file: p = q | Q(...), q = p | Q(...) in a
        loop has no end, and in b = a | a, c = b | b the work would double with each line."""
        key = ("variable", info.cls.key, id(node))
        if key in self.kept:
            return
        self.kept[key] = node   # held, so its id stays its own
        self.budget.check()
        found, _scope = self.texts.bindings(node.id, node, file)
        for kind, value, _statement in found:
            if kind in ("value", "more") and isinstance(value, (ast.Call, ast.BinOp, ast.UnaryOp)) and not covers_name(value, node.id):
                yield from self._check_expression(value, info, file)

    def _check_call(self, node, info, file):
        if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, (ast.Call, ast.BinOp)):
            if node.func.attr in ("desc", "asc", "bitand", "bitor", "over"):   # F("name").desc()
                yield from self._check_expression(node.func.value, info, file)
            return
        definition = self.model.resolve(node.func, file) if dotted_text(node.func) else None
        if definition is None or definition.external != "django" or not definition.name.startswith(("django.db.models", "django.contrib.postgres")):
            return
        name = last_part(definition.name)
        if name in OTHER_QUERY:
            return
        if name in ("Q", "When"):
            for keyword in node.keywords:
                if keyword.arg in ("then", "_connector", "_negated"):
                    continue
                if keyword.arg is None:
                    for text, place, where in self.texts.keys(keyword.value, file):
                        yield from self._check_text(text, place, where, info, keyword.value, file)
                else:
                    yield from self._check_text(keyword.arg, keyword, file, info, keyword, file)
            for argument in node.args:
                if isinstance(argument, ast.Tuple) and argument.elts and isinstance(constant_value(argument.elts[0]), str):
                    yield from self._check_text(argument.elts[0].value, argument.elts[0], file, info, node, file)
                else:
                    yield from self._check_expression(argument, info, file)
            return
        if name in ALL_ARGUMENTS:
            names, rest = node.args, []
        elif name in FIRST_ARGUMENT or name.startswith(("Trunc", "Extract")):
            names, rest = node.args[:1], node.args[1:]
        else:
            names, rest = [], node.args
        for argument in names:
            text = constant_value(argument)
            if isinstance(text, str):
                yield from self._check_text(text, argument, file, info, node, file)
            else:
                yield from self._check_expression(argument, info, file)
        for argument in rest:
            if not isinstance(argument, ast.Constant):
                yield from self._check_expression(argument, info, file)
        inner = keyword_value(node, "filter")
        if inner is not None:
            yield from self._check_expression(inner, info, file)
        ordering = keyword_value(node, "order_by") or keyword_value(node, "ordering")
        if ordering is not None:
            items = ordering.elts if isinstance(ordering, (ast.List, ast.Tuple)) else [ordering]
            for item in items:
                text = constant_value(item)
                if isinstance(text, str):
                    yield from self._check_text(text, item, file, info, node, file)
                else:
                    yield from self._check_expression(item, info, file)


def argument_of(model, call, file, function, parameter):
    """The node a call gives for a parameter of the function, None when it is not written there."""
    value = keyword_value(call, parameter.name)
    if value is not None or parameter.index is None or any(isinstance(item, ast.Starred) for item in call.args):
        return value
    position = parameter.index - (1 if _has_object(model, call, file, function) else 0)
    return call.args[position] if 0 <= position < len(call.args) else None


def _has_object(model, call, file, function):
    """The first parameter is filled by Python: report.sort(...), Report(...), report(...); not by Report.sort(report, ...) or in the body of the class."""
    if function.cls is None or function.is_static:
        return False
    if not isinstance(call.func, ast.Name):
        return not is_unbound(model, function, call, file)
    target = model.type_of(call.func, file)   # sort = report.sort, sort = Report.sort
    if target is None or target.kind != "function":
        return True
    return target.receiver is not None and (target.receiver.kind != "class" or function.is_classmethod)


def covers_name(node, name):
    return any(isinstance(item, ast.Name) and item.id == name for item in ast.walk(node))
