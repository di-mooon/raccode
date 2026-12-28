"""NO_TRANSACTION/balance-race for SQLAlchemy and SQLModel: product = session.query(Product).filter(...).first(); product.stock -= n; session.commit().

Two requests at once read the same number, each writes its own answer, and one change is lost. Told only for a sum of money or a number the project refuses by, in code
a request runs, when nothing in the function, in its callers or in the settings of the database holds the row."""
import re

from raccode.core import CHECK, is_silent_rule, is_test_file, sub_rule_of
from raccode.facts import refuses_by_number
from raccode.model import base
from raccode.model.reach import contexts
from raccode.shared import project_model
from raccode.syntax import ast

GIVES_ONE_ROW = {"first", "one", "one_or_none", "scalar_one", "scalar_one_or_none", "scalar", "get", "get_or_404", "first_or_404", "one_or_404"}
KEEPS_ROWS = {"scalars", "unique", "execute", "exec", "scalar", "options", "where", "filter", "filter_by", "order_by", "limit", "join", "outerjoin", "execution_options", "populate_existing", "distinct"}
MONEY_COLUMNS = {"Numeric", "DECIMAL", "NUMERIC", "Decimal", "decimal.Decimal", "MONEY"}
NUMBER_COLUMNS = MONEY_COLUMNS | {"Integer", "BigInteger", "SmallInteger", "INTEGER", "BIGINT", "SMALLINT", "Float", "Double", "REAL", "int", "float"}
ONE_AT_A_TIME = re.compile(r"with_for_update|FOR UPDATE|advisory|[Ll]ock\b|Lock\(|\block|_lock|SERIALIZABLE|REPEATABLE|[Mm]utex|\.acquire\(|setnx|\bnx=True|\.rowcount|begin_immediate|BEGIN IMMEDIATE|version_id")
STRICT_DATABASE = re.compile(r"isolation_level\s*[\"']?\s*[=:]\s*[\"'](?:SERIALIZABLE|REPEATABLE READ)")
ENDS_TRANSACTION = re.compile(r"\.(?:commit|flush|begin)\(")
STEPS_TO_READ = 3
BALANCE_FIX = "write update({0}).where({0}.id == ..., {0}.{1} >= n).values({1}={0}.{1} - n) and ask rowcount, or read the row with with_for_update() in the same transaction"


def check_session_balance(file_path, changed_lines, findings):
    """NO_TRANSACTION/balance-race"""
    if is_silent_rule("NO_TRANSACTION/balance-race") or is_test_file(file_path):
        return
    model = project_model()
    source = model.source(file_path)
    if not ENDS_TRANSACTION.search(source) or not any(word in source for word in ("query", "select", ".get(")) or model.tree(file_path) is None or not model.web.tables:
        return
    for line, name, column, row in SessionRaces(model, file_path).find(changed_lines):
        findings.add(CHECK, file_path, line, "NO_TRANSACTION", "{}.{} is read, changed in Python and saved without a row lock: two requests at once read the same value and one change is lost.".format(name, column),
                     BALANCE_FIX.format(base.last_part(row), column), sub_rule=sub_rule_of("NO_TRANSACTION", "balance-race"))


class SessionRaces:
    def __init__(self, model, file):
        self.model, self.file = model, file

    def find(self, lines=None):
        for function in [node for node in ast.walk(self.model.tree(self.file)) if isinstance(node, base.FUNCTION_NODES)]:
            own = list(base.own_nodes(function))
            steps = [step for step in map(step_of_number, own) if step is not None and (lines is None or step[0].lineno in lines)]
            if not steps or self._is_held(function) or not ENDS_TRANSACTION.search(ast.unparse(function)):
                continue
            given = values_by_name(own)
            for node, name, column in steps:
                table = self._table_of(name, node.lineno, given)
                if table is not None and self._matters(table, column) and not self._is_worked_out_before(own, node, name, column) and self._is_run_by_requests(function):
                    yield node.lineno, name, column, table.name

    def _is_held(self, function):
        return ONE_AT_A_TIME.search(ast.unparse(function)) is not None or any(
            STRICT_DATABASE.search(self.model.source(file)) for file in self.model.files_with("isolation_level"))

    def _is_run_by_requests(self, function):
        info = self.model.function_info(function, self.file)
        if info is None or "request" not in contexts(self.model, info, self.file):
            return False
        callers = [site.function for site in self.model.callers(info, tests=False) if site.function is not None]
        return not any(ONE_AT_A_TIME.search(ast.unparse(caller.node)) for caller in callers)

    def _is_worked_out_before(self, own, step, name, column):
        """count_totals(invoice) sets invoice.total, then invoice.total += adjustment: the number does not come from the read."""
        for call in own:
            if isinstance(call, ast.Call) and call.lineno < step.lineno and any(isinstance(item, ast.Name) and item.id == name for item in call.args + [word.value for word in call.keywords]):
                for info in self.model.resolve_call(call, self.file):
                    if any(isinstance(item, ast.Attribute) and item.attr == column and isinstance(item.ctx, ast.Store) for item in ast.walk(info.node)):
                        return True
        return False

    def _matters(self, table, column):
        found = table.columns.get(column)
        kind = base.last_part(found.type) if found is not None and found.type else None
        if kind not in NUMBER_COLUMNS or "version_id_col" in ast.unparse(table.cls.node):
            return False
        return kind in MONEY_COLUMNS or refuses_by_number(self.model, table.name, column)

    def _table_of(self, name, line, given):
        """The table whose row the name holds: every value before the line is one row read through the session, or a new one of the same table."""
        values = [value for at, value in given.get(name, ()) if at <= line]
        tables, reads = set(), 0
        for value in values:
            table = self.row(value, given, self.file)
            new = None if table is not None or not isinstance(value, ast.Call) else self._table(value.func, self.file)
            if table is None and new is None:
                return None
            reads += table is not None
            tables.add(table or new)
        return tables.pop() if reads and len(tables) == 1 else None

    def row(self, node, given, file, steps=STEPS_TO_READ):
        """TableInfo of session.query(Product).filter(...).first(), (await session.execute(select(Product).where(...))).scalar_one_or_none(), session.get(Product, 1)
        and of a function of the project that returns one of them."""
        node = node.value if isinstance(node, ast.Await) else node
        if not isinstance(node, ast.Call) or not steps:
            return None
        last = base.last_part(base.dotted_text(node.func) or getattr(node.func, "attr", "") or "")
        if last in ("get", "get_one") and isinstance(node.func, ast.Attribute) and len(node.args) >= 2:
            return self._table(node.args[0], file)
        if last in GIVES_ONE_ROW and isinstance(node.func, ast.Attribute):
            inside = node.args[0] if last == "scalar" and node.args else node.func.value
            return self._selected(inside, given, file, steps)
        found = [item for item in self.model.resolve_call(node, file) if isinstance(getattr(item, "node", None), base.FUNCTION_NODES)]
        if len(found) != 1 or ONE_AT_A_TIME.search(ast.unparse(found[0].node)):
            return None
        own = list(base.own_nodes(found[0].node))
        inner, tables = values_by_name(own), set()
        for returned in [item.value for item in own if isinstance(item, ast.Return) and item.value is not None and base.constant_value(item.value, "") is not None]:
            values = [value for _, value in inner.get(returned.id, ())] if isinstance(returned, ast.Name) else [returned]
            tables |= {self.row(value, inner, found[0].file, steps - 1) for value in values} or {None}
        return tables.pop() if len(tables) == 1 else None

    def _selected(self, node, given, file, steps):
        """The table of query(Product).filter(...), select(Product).where(...), session.execute(statement).scalars(), Product.query."""
        while steps:
            node = node.value if isinstance(node, ast.Await) else node
            if isinstance(node, ast.Name):
                tables = {self._selected(value, {key: values for key, values in given.items() if key != node.id}, file, steps - 1) if not names_itself(value, node.id) else "same"
                          for _, value in given.get(node.id, ())} - {"same"}
                return tables.pop() if len(tables) == 1 else None
            if isinstance(node, ast.Attribute) and node.attr == "query":
                return self._table(node.value, file)
            if not isinstance(node, ast.Call):
                return None
            last = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if last in ("select", "query") or isinstance(node.func, ast.Name) and self._is_select(node.func, file):
                return self._table(node.args[0], file) if len(node.args) == 1 else None
            if last not in KEEPS_ROWS or not isinstance(node.func, ast.Attribute):
                return None
            node = node.args[0] if last in ("execute", "exec", "scalars", "scalar") and node.args else node.func.value
        return None

    def _is_select(self, node, file):
        """from sqlalchemy import select as sa_select"""
        found = self.model.resolve(node, file)
        return found is not None and found.name in ("sqlalchemy.select", "sqlmodel.select", "sqlalchemy.future.select")

    def _table(self, node, file):
        found = self.model.resolve(node, file) if base.dotted_text(node) else None
        info = self.model.class_info(found) if found is not None and found.file else None
        return self.model.web.tables.get(info.name) if info is not None else None


def names_itself(value, name):
    """statement = statement.where(...)"""
    return any(isinstance(item, ast.Name) and item.id == name for item in ast.walk(value))


def values_by_name(nodes):
    found = {}
    for node in nodes:
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                for item in ast.walk(target) if isinstance(target, (ast.Tuple, ast.List)) else [target]:
                    if isinstance(item, ast.Name):
                        found.setdefault(item.id, []).append((node.lineno, node.value if item is target else ast.Constant(None)))
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            for item in ast.walk(node.target):
                if isinstance(item, ast.Name):
                    found.setdefault(item.id, []).append((item.lineno, ast.Constant(None)))   # a row of a list: how it was read is not followed
    return found


def step_of_number(node):
    """(node, "product", "stock") of product.stock -= n and of product.stock = product.stock - n, also with (product.stock or 0)."""
    if isinstance(node, ast.AugAssign) and isinstance(node.op, (ast.Add, ast.Sub)):
        target = node.target
    elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.value, ast.BinOp) and isinstance(node.value.op, (ast.Add, ast.Sub)):
        target, left = node.targets[0], node.value.left
        left = left.values[0] if isinstance(left, ast.BoolOp) and isinstance(left.op, ast.Or) else left
        if ast.unparse(left) != ast.unparse(target):
            return None
    else:
        return None
    if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id not in ("self", "cls"):
        return node, target.value.id, target.attr
    return None
