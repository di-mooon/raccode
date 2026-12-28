"""SQLAlchemy: a second row makes the question itself fail. scalar_one_or_none() and one_or_none() raise MultipleResultsFound as soon as two rows match; two requests at once both
get None and both add the row, because no unique rule stands in the way. From then on every request with this key ends in an error."""
import re

from raccode.core import CHECK, is_silent_rule, is_test_file, sub_rule_of
from raccode.flow import api as flow_module
from raccode.model import base
from raccode.model.reach import contexts
from raccode.model.unique_columns import columns_of, unique_sets
from raccode.shared import project_model
from raccode.syntax import ast

FAILS_ON_TWO = {"scalar_one_or_none", "one_or_none"}
CONDITIONS = {"where", "filter", "filter_by"}
SELECTS = {"select", "query"}
HOLDS_OFF = re.compile(r"with_for_update|advisory|on_conflict|IntegrityError|(?:\b|_)lock\b|Lock\b|SERIALIZABLE|\block_|\.merge\(|begin_nested")
TAKES_ONE = re.compile(r"\.limit\(\s*1\s*\)|\.distinct\(")
MADE_ANEW = re.compile(r"uuid|random|secrets|token|\bnow\b|utcnow|\btime\(|\bnext\(|count|generate|hash", re.I)
STEPS_BACK = 3
QUESTION_FIX = "add a unique constraint over these columns (and a migration), catch IntegrityError around the commit and read the row again, or use insert(...).on_conflict_do_nothing()"


def check_second_row_of_question(file_path, changed_lines, findings):
    """NO_TRANSACTION/second-row-breaks-question"""
    if is_silent_rule("NO_TRANSACTION/second-row-breaks-question") or is_test_file(file_path):
        return
    model = project_model()
    source = model.source(file_path)
    if ".add(" not in source or not any(model.files_with(word) for word in sorted(FAILS_ON_TWO)) or model.tree(file_path) is None or not any(word in source for word in ("sqlalchemy", "sqlmodel", "select", "query")):
        return
    for line, message in SecondRows(model, file_path).find():
        if line in changed_lines:
            findings.add(CHECK, file_path, line, "NO_TRANSACTION", message, QUESTION_FIX, sub_rule=sub_rule_of("NO_TRANSACTION", "second-row-breaks-question"))


class SecondRows:
    def __init__(self, model, file):
        self.model, self.file = model, file

    def find(self):
        for function in [node for node in ast.walk(self.model.tree(self.file)) if isinstance(node, base.FUNCTION_NODES)]:
            own = list(base.own_nodes(function))
            added = [node for node in own if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add" and len(node.args) == 1]
            if not added or HOLDS_OFF.search(ast.unparse(function)):
                continue
            given = {}
            for node in own:
                if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                    for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                        if isinstance(target, ast.Name):
                            given.setdefault(target.id, []).append(node)
            found = next(((call.lineno, text) for call in added for text in [self._second(function, own, given, call)] if text), None)
            if found is not None and self._may_run_twice_at_once(function):   # last: who calls the function is the dearest question
                yield found

    def _may_run_twice_at_once(self, function):
        """A request reaches the function, and not all that call it hold a lock or catch the error. A task of the schedule runs once at a time."""
        info = self.model.function_info(function, self.file)
        if info is None or "request" not in contexts(self.model, info, self.file):
            return False
        callers = [site.function for site in self.model.callers(info, tests=False) if site.function is not None]
        return not callers or not all(HOLDS_OFF.search(ast.unparse(caller.node)) for caller in callers)

    def _second(self, function, own, given, call):
        made = self._value_before(call.args[0], given, call.lineno)
        row = self._class_of(made.func, self.file) if isinstance(made, ast.Call) else None
        if row is None:
            return None
        for name, nodes in given.items():
            for node in nodes:
                if node.lineno >= call.lineno or not self._is_asked(own, name, node.lineno, call):
                    continue
                asked = self._question(node.value, given, node.lineno, self.file, STEPS_BACK)
                if asked is None or asked[0].name != row.name or not self._is_same_key(asked[1], made, given) \
                        or self._second_is_refused(row, asked[1], made, given) or self._holds_new_row(asked[1], given):
                    continue
                return "{} is asked for by ({}) with {}() at line {}, then a new one is added; no unique rule covers these columns: two requests at once both get None and add two rows, " \
                    "and from then on {}() raises MultipleResultsFound for this key".format(row.name.rpartition(".")[2], ", ".join(sorted(asked[1])), asked[2], node.lineno, asked[2])
        return None

    def _is_asked(self, own, name, line, call):
        """if row is None: add(...), or if row: return / raise before add(...)."""
        for node in own:
            if isinstance(node, ast.If) and line <= node.lineno <= call.lineno:
                answer = self._what_is_asked(node.test, name)
                inside = any(item is call for statement in node.body for item in ast.walk(statement))
                if inside and answer == "none" or not inside and answer == "some" and (any(item is call for statement in node.orelse for item in ast.walk(statement))
                                                                                     or isinstance(node.body[-1], (ast.Return, ast.Raise, ast.Continue))):
                    return True
        return False

    def _what_is_asked(self, test, name):
        """"none" for `row is None`, `not row`, `row is None and email`; "some" for `row`, `row is not None`; None for a question about its fields."""
        if isinstance(test, ast.BoolOp):
            return "none" if any(self._what_is_asked(part, name) == "none" for part in test.values) else None
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            return {"some": "none", "none": "some"}.get(self._what_is_asked(test.operand, name))
        is_none = isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.comparators[0], ast.Constant) and test.comparators[0].value is None
        asked = test.left if is_none else test
        asked = asked.target if isinstance(asked, ast.NamedExpr) else asked
        if getattr(asked, "id", None) != name:
            return None
        return "none" if is_none and isinstance(test.ops[0], (ast.Is, ast.Eq)) else "some"

    @staticmethod
    def _value_before(node, given, line):
        """order of session.add(order): what it was made of, when it is given once."""
        if isinstance(node, ast.Name):
            found = [item for item in given.get(node.id, ()) if item.lineno <= line]
            return max(found, key=lambda item: item.lineno).value if found else None
        return node

    def _question(self, node, given, line, file, ways):
        """(class, {column: value}, name of the call) of a question that fails on two rows; also through result = session.execute(statement) and a function that returns it."""
        node = node.value if isinstance(node, ast.Await) else node
        if not isinstance(node, ast.Call):
            return None
        last = flow_module.last_name(node.func)
        if last in FAILS_ON_TWO and isinstance(node.func, ast.Attribute):
            parts = self._parts(node.func.value, given, line, STEPS_BACK)
            if any(TAKES_ONE.search(ast.unparse(part)) for part in parts):
                return None
            calls = [item for part in parts for item in ast.walk(part) if isinstance(item, ast.Call)]
            selected = [self._class_of(item.args[0], file) for item in calls if flow_module.last_name(item.func) in SELECTS and len(item.args) == 1]
            selected += [self._class_of(item.value, file) for part in parts for item in ast.walk(part) if isinstance(item, ast.Attribute) and item.attr == "query" and self._class_of(item.value, file)]
            if len(selected) != 1 or selected[0] is None or any(flow_module.last_name(item.func) in ("join", "outerjoin", "group_by", "or_") for item in calls):
                return None
            columns = self._columns(selected[0], [item for item in calls if flow_module.last_name(item.func) in CONDITIONS])
            return (selected[0], columns, last) if columns else None
        if ways > 0:
            found = [item for item in self.model.resolve_call(node, file) if getattr(item, "node", None) is not None and isinstance(item.node, base.FUNCTION_NODES)]
            if len(found) != 1:
                return None
            own = list(base.own_nodes(found[0].node))
            returned = [item for item in own if isinstance(item, ast.Return) and item.value is not None]
            inner = {}
            for item in own:
                if isinstance(item, ast.Assign) and isinstance(item.targets[0], ast.Name):
                    inner.setdefault(item.targets[0].id, []).append(item)
            if len(returned) != 1 or HOLDS_OFF.search(ast.unparse(found[0].node)):
                return None
            asked = self._question(self._value_before(returned[0].value, inner, returned[0].lineno), inner, returned[0].lineno, found[0].file, ways - 1)
            return (asked[0], dict.fromkeys(asked[1]), asked[2]) if asked is not None else None
        return None

    def _parts(self, node, given, line, ways):
        """The expression with the values of its names: result, statement. The names inside where(...) are values of the question, not parts of it."""
        found = [node]
        asked = {id(item) for call in ast.walk(node) if isinstance(call, ast.Call) and flow_module.last_name(call.func) in CONDITIONS for argument in call.args + call.keywords for item in ast.walk(argument)}
        for item in ast.walk(node):
            if isinstance(item, ast.Name) and id(item) not in asked and ways > 0 and item.id in given:
                before = [one for one in given[item.id] if one.lineno < line]
                for one in before:
                    found += self._parts(one.value, {key: value for key, value in given.items() if key != item.id}, one.lineno + 1, ways - 1)
                    # query = query.where(...): both lines belong to the question
        return found

    def _columns(self, row, asks):
        """{column: value} of equal questions; None when a part of the question is something else that may let several rows in."""
        columns = {}
        for ask in asks:
            for keyword in ask.keywords:
                if keyword.arg is None:
                    return None
                columns[keyword.arg] = keyword.value
            for argument in ask.args:
                for part in argument.args if isinstance(argument, ast.Call) and flow_module.last_name(argument.func) == "and_" else [argument]:
                    if isinstance(part, ast.Compare) and len(part.ops) == 1 and isinstance(part.ops[0], (ast.Eq, ast.Is)):
                        pair = next((pair for pair in ((part.left, part.comparators[0]), (part.comparators[0], part.left))
                                     if isinstance(pair[0], ast.Attribute) and getattr(self._class_of(pair[0].value, row.file) or self._class_of(pair[0].value, self.file), "name", None) == row.name), None)
                        if pair is None:
                            return None
                        columns[pair[0].attr] = pair[1]
                    elif isinstance(part, ast.Call) and isinstance(part.func, ast.Attribute) and part.func.attr in ("is_", "is_not", "isnot") and isinstance(part.func.value, ast.Attribute):
                        columns[part.func.value.attr] = part.args[0] if part.args else None
                    else:
                        return None
        return columns if columns and set(columns) <= set(columns_of(self.model, row)) else None

    def _class_of(self, node, file):
        found = self.model.resolve(node, file) if base.dotted_text(node) else None
        return self.model.class_info(found) if found is not None and found.file else None

    def _holds_new_row(self, columns, given):
        """owner_id=user.id of user = User(...): no other request knows this row."""
        for value in columns.values():
            root = (base.dotted_text(value) or "").split(".")[0] if value is not None else ""
            if any(isinstance(one.value, ast.Call) and self._class_of(one.value.func, self.file) is not None for one in given.get(root, ())):
                return True
        return False

    def _is_same_key(self, columns, made, given):
        """The new row answers the question: Member(email=email) after where(Member.email == email). A value that cannot be seen is taken for the same."""
        written = {word.arg: word.value for word in made.keywords}
        for name, value in columns.items():
            if value is None or name not in written:
                continue
            first, second = (self._value_before(item, given, made.lineno) or item for item in (value, written[name]))
            if len({ast.unparse(item) for item in (value, written[name], first, second)}) == 4 and not (isinstance(first, ast.Constant) ^ isinstance(second, ast.Constant)):
                return False
            if isinstance(first, ast.Constant) and isinstance(second, ast.Constant) and first.value != second.value:
                return False
        return True

    def _second_is_refused(self, row, asked, made, given):
        """A unique rule covers what both requests write: the asked columns, others with the same value each time, and those with a constant default."""
        written = {word.arg: word.value for word in made.keywords if word.arg is not None}
        alike = set(asked) | {name for name, value in written.items() if not self._is_made_anew(value, given)}
        if not any(word.arg is None for word in made.keywords):
            alike |= {name for name, column in columns_of(self.model, row).items() if name not in written and column.is_filled_alike}
        alike -= {name for name, value in asked.items() if isinstance(value, ast.Constant) and value.value is None}   # two NULLs do not clash
        return any(names <= alike and condition <= alike | set(asked) for names, condition in unique_sets(self.model, row))

    def _is_made_anew(self, value, given, steps=STEPS_BACK):
        """token=secrets.token_hex(), or a name that holds it: the second request writes another value."""
        if MADE_ANEW.search(" ".join(ast.unparse(item.func) for item in ast.walk(value) if isinstance(item, ast.Call))) or isinstance(value, ast.Constant) and value.value is None:
            return True
        return steps > 0 and any(self._is_made_anew(one.value, given, steps - 1) for item in ast.walk(value) if isinstance(item, ast.Name) for one in given.get(item.id, ()))
