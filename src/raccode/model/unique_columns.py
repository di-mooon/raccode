"""Which columns of a table may not repeat: unique=True, UniqueConstraint, a unique index, an Alembic migration of a SQLAlchemy class, and for a
Django model too a script with SQL and what its migrations have put into the database."""
import os
import re

from raccode.model.base import constant_value, dotted_text, is_test_path, keyword_value, last_part, string_elements
from raccode.model.index import text_on_disk
from raccode.syntax import ast

RULE_IN_MIGRATION = re.compile(r"UniqueConstraint|unique_together|RemoveConstraint|AlterUniqueTogether|DeleteModel")
MIGRATION = re.compile(r"^class Migration\b", re.M)
ARGUMENTS_OF_OPERATION = {   # of the operations that make or drop a unique rule, in their order
    "AddConstraint": ("model_name", "constraint"), "RemoveConstraint": ("model_name", "name"), "AlterUniqueTogether": ("name", "unique_together"), "CreateModel": ("name", "fields", "options"),
    "DeleteModel": ("name",)}
COLUMN_CALLS = {"Column", "mapped_column", "Field"}
SQL_UNIQUE = re.compile(r"\bUNIQUE\b(?:\s+(?:KEY|INDEX|CONSTRAINT))?(?:\s+IF\s+NOT\s+EXISTS)?[\s`\"\w.]*?(?:\bON\s+[`\"\w.]+\s*(?:USING\s+\w+\s*)?)?\(([^()]*)\)", re.I)
SQL_COLUMN = re.compile(r"(?:^|[,(])\s*[`\"]?(\w+)[`\"]?\s+\w+[^\n,]*?\b(?:UNIQUE|PRIMARY\s+KEY)\b", re.I | re.M)
SQL_CONDITION = re.compile(r"\A\s*CREATE\s+UNIQUE\b.*\bWHERE\b(.*)", re.I | re.S)
SQL_COMMENT = re.compile(r"--[^\n]*|/\*(?!!).*?\*/", re.S)
SQL_DROP = re.compile(r"\bDROP\s+(?:INDEX|CONSTRAINT|KEY)\s+(?:CONCURRENTLY\s+)?(?:IF\s+EXISTS\s+)?[`\"]?(?:\w+[`\"]?\.[`\"]?)?(\w+)", re.I)
SQL_NAMED = re.compile(   # one named unique rule: UNIQUE KEY one (a, b), CONSTRAINT one UNIQUE (a, b), CREATE UNIQUE INDEX one ON shop (a, b)
    r"(?:\bCONSTRAINT\s+[`\"]?(?=\w+[`\"]?\s+UNIQUE)|\bUNIQUE\s+(?:KEY\s+|INDEX\s+)(?:CONCURRENTLY\s+)?(?:IF\s+NOT\s+EXISTS\s+)?[`\"]?)(\w+)[^()]*\([^()]*\)", re.I)
SQL_WORDS = re.compile(r"\b(?:CREATE\s+(?:UNIQUE|TABLE)|ALTER\s+TABLE|DROP\s+(?:INDEX|CONSTRAINT))\b", re.I)


def class_bodies(row):
    return [item.node for item in row.mro if isinstance(getattr(item, "node", None), ast.ClassDef)]


def columns_of(model, row):
    """{attribute: Column} of the class and the classes above it."""
    found = {}
    for item in row.mro:
        for statement in item.node.body if isinstance(getattr(item, "node", None), ast.ClassDef) else ():
            target = statement.targets[0] if isinstance(statement, ast.Assign) else statement.target if isinstance(statement, ast.AnnAssign) else None
            if isinstance(target, ast.Name) and target.id not in found and (isinstance(statement, ast.AnnAssign) or isinstance(statement.value, ast.Call)):
                found[target.id] = Column(target.id, [statement, *_said_by_annotation(model, statement, item.file)])
    return found


def _said_by_annotation(model, statement, file):
    """email: Mapped[unique_text] of unique_text = Annotated[str, mapped_column(unique=True)]"""
    for name in ast.walk(statement.annotation) if isinstance(statement, ast.AnnAssign) else ():
        found = model.resolve(name, file) if isinstance(name, ast.Name) else None
        if isinstance(getattr(found, "node", None), (ast.Assign, ast.AnnAssign)):
            yield found.node


class Column:
    def __init__(self, name, statements):
        self.calls = [node for statement in statements for node in ast.walk(statement) if isinstance(node, ast.Call) and last_part(dotted_text(node.func) or "") in COLUMN_CALLS]
        self.names = {name} | {text for text in map(name_in_table, self.calls) if text}

    def says(self, word):
        """unique=True, also in sa_column=Column(...) and sa_column_kwargs={"unique": True}"""
        return any(is_said(call, word) for call in self.calls)

    @property
    def is_filled_alike(self):
        """default="new": both rows get it when nobody gives a value."""
        return any(isinstance(keyword_value(call, word), ast.Constant) and constant_value(keyword_value(call, word)) is not None for call in self.calls for word in ("default", "server_default"))


def is_said(call, word):
    extra = keyword_value(call, "sa_column_kwargs")
    pairs = zip(extra.keys, extra.values) if isinstance(extra, ast.Dict) else ()
    return constant_value(keyword_value(call, word)) is True or any(constant_value(key) == word and constant_value(value) is True for key, value in pairs if key is not None)


def name_in_table(call):
    """email = Column("email_address", String)"""
    first = call.args[0] if call.args else keyword_value(call, "name")
    text = constant_value(first) if first is not None else None
    return text if isinstance(text, str) else None


def unique_sets(model, row):
    """[(columns, columns of the condition)] in the names of the class: a partial index holds only for the rows of its condition."""
    kept = model.__dict__.setdefault("_facts", {}).setdefault("unique columns", {})
    if row.name not in kept:
        kept[row.name] = _read(model, row)
    return kept[row.name]


def _read(model, row):
    columns = columns_of(model, row)
    found = [({name}, set()) for name, column in columns.items() if column.says("unique")] + [({name for name, column in columns.items() if column.says("primary_key")}, set())]
    attribute = {text: name for name, column in columns.items() for text in column.names}
    bodies = class_bodies(row)
    named = next((constant_value(statement.value) for body in bodies for statement in body.body
                  if isinstance(statement, ast.Assign) and getattr(statement.targets[0], "id", None) == "__tablename__"), None)
    short = last_part(row.name)
    tables = {named} if named else {short.lower(), re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", short).lower()}   # SQLModel and Flask-SQLAlchemy give the name themselves
    listed = [names for body in bodies for call in ast.walk(body) if isinstance(call, ast.Call) for names in [_listed(call, 0)] if names]
    for file, call, last, above in _calls_of_project(model):
        if last in ("create_unique_constraint", "create_index"):
            told = [constant_value(item) for item in call.args[1:2] if isinstance(constant_value(item), str)] or [above]
            if told[0] is None or told[0] in tables:
                listed.append(_listed(call, 1))
        elif above in tables:
            listed.append(([name_in_table(call)], "") if last in COLUMN_CALLS and is_said(call, "unique") else _listed(call, 0))
        elif last == "Index" and file == row.file and any(isinstance(item, ast.Attribute) and last_part(dotted_text(item.value) or "") == last_part(row.name) for item in call.args):
            listed.append(_listed(call, 0))
    listed += _said_in_scripts(model, tables)
    for names, condition in filter(None, listed):
        if names and all(name in attribute for name in names):
            found.append(({attribute[name] for name in names}, {attribute[word] for word in re.findall(r"\w+", condition) if word in attribute}))
    return [(names, condition) for names, condition in found if names]


def _calls_of_project(model):
    """[(file, call, its name, table around it)] of the calls that may make a unique rule."""
    kept = model.__dict__.setdefault("_facts", {})
    if "calls with unique" not in kept:
        kept["calls with unique"] = found = []
        for file in [file for file in model.files if "nique" in model.source(file)]:
            tree = model.tree(file)
            for call, above in _calls_with_table(tree) if tree is not None else ():
                last = last_part(dotted_text(call.func) or "")
                if last in ("create_unique_constraint", "create_index", "Index") or above is not None and (last in COLUMN_CALLS or last in ("UniqueConstraint", "PrimaryKeyConstraint")):
                    found.append((file, call, last, above))
    return kept["calls with unique"]


def _calls_with_table(tree):
    """(call, name of the table around it): op.create_table("orders", Column(...), UniqueConstraint(...)), op.add_column("orders", Column(...))."""
    inside = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.With):   # with op.batch_alter_table("orders") as batch: batch.create_unique_constraint("one", ["email"])
            for item in node.items:
                if isinstance(item.context_expr, ast.Call) and last_part(dotted_text(item.context_expr.func) or "") == "batch_alter_table" and item.context_expr.args:
                    inside.update((id(one), constant_value(item.context_expr.args[0])) for statement in node.body for one in ast.walk(statement))
        if isinstance(node, ast.Call):
            last = last_part(dotted_text(node.func) or "")
            if last in ("create_table", "add_column", "Table") and node.args:
                inside.update((id(item), constant_value(node.args[0])) for argument in node.args[1:] for item in ast.walk(argument))
            yield node, inside.get(id(node))


def _listed(call, skipped):
    """(columns of a unique rule, text of its condition): names as texts or attributes. skipped: the name of the rule and the table stand before the list."""
    last = last_part(dotted_text(call.func) or "")
    if last not in ("UniqueConstraint", "PrimaryKeyConstraint", "create_unique_constraint") and not (last in ("Index", "create_index") and constant_value(keyword_value(call, "unique")) is True):
        return None
    condition = " ".join(ast.unparse(word.value) for word in call.keywords if word.arg and word.arg.endswith("_where"))
    given = call.args[1:] if last == "Index" else call.args
    if skipped:
        given = next((item.elts for item in [*call.args, *(word.value for word in call.keywords)] if isinstance(item, (ast.List, ast.Tuple))), [])
    names = [constant_value(item) if isinstance(item, ast.Constant) else item.attr if isinstance(item, ast.Attribute) else None for item in given]
    return (names, condition) if names and all(isinstance(name, str) for name in names) else None


def _said_in_scripts(model, tables):
    listed = []
    for text in _scripts(model, tables):
        text = SQL_NAMED.sub(lambda match: " " if match.group(1).lower() in model.__dict__["_facts"]["sql dropped"] else match.group(), text)
        limits = SQL_CONDITION.search(text)
        listed += [([part.strip().strip("`\"").split(" ")[0] for part in names.split(",")], limits.group(1) if limits else "") for names in SQL_UNIQUE.findall(text)]
        listed += [([name], "") for name in SQL_COLUMN.findall(text)]
    return listed


def unique_in_scripts(model, row):
    """[names of fields] of a Django model whose columns a script or RunSQL("ALTER TABLE ... ADD UNIQUE (...)") keeps from repeating."""
    kept = model.__dict__.setdefault("_facts", {}).setdefault("unique in scripts", {})
    if row.name not in kept:
        fields = {}
        for name, field in row.fields.items():
            told = constant_value(field.keywords["db_column"]) if field.keywords and field.keywords.get("db_column") is not None else None
            fields[(told if isinstance(told, str) else name + "_id" if field.is_relation else name).lower()] = name
        listed = _said_in_scripts(model, {row.db_table}) if row.db_table else []
        kept[row.name] = [tuple(fields[name.lower()] for name in names) for names, condition in listed
                          if names and not condition and all(name.lower() in fields for name in names)]
    return kept[row.name]


def unique_in_migrations(model, row):
    """[(names of fields, True for a rule with a condition)]: the unique rules the migrations of the application have left in the database. The class may not name them."""
    found = []
    for folder, tables in _tables_of_migrations(model).items():
        above = folder.rpartition("/")[0]   # shop/migrations belongs to shop
        if row.cls.file.startswith(above + "/" if above else "") or last_part(above.replace("/", ".")) == row.app_label:
            found += tables.get(row.short_name.lower(), {}).values()
    return [(names, condition) for listed in found for texts, condition in listed for names in [tuple(map(row.field_called, texts))] if all(name in row.fields for name in names)]


def _tables_of_migrations(model):
    """{folder: {model in lower case: {name of the rule: [(names of fields, has a condition)]}}} after the last migration."""
    kept = model.__dict__.setdefault("_facts", {})
    if "unique in migrations" not in kept:
        kept["unique in migrations"] = found = {}
        for file in sorted(file for file in model.files if RULE_IN_MIGRATION.search(model.source(file)) and MIGRATION.search(model.source(file)) and not is_test_path(file)):
            tables = found.setdefault(file.rpartition("/")[0], {})
            for call in _operations(model.tree(file)):
                _apply(tables, call)
    return kept["unique in migrations"]


def _operations(tree):
    """The calls inside of operations = [...], in their order; what runs backwards is not among them."""
    for item in tree.body if tree is not None else ():
        for statement in item.body if isinstance(item, ast.ClassDef) and item.name == "Migration" else ():
            if isinstance(statement, (ast.Assign, ast.AugAssign, ast.AnnAssign)) and statement.value is not None and "operations" in [
                    getattr(target, "id", None) for target in getattr(statement, "targets", None) or [statement.target]]:
                yield from sorted((node for node in ast.walk(statement.value) if isinstance(node, ast.Call)), key=lambda node: (node.lineno, node.col_offset))


def _apply(tables, call):
    kind = last_part(dotted_text(call.func) or "")
    given = dict(zip(ARGUMENTS_OF_OPERATION.get(kind, ()), call.args), **{word.arg: word.value for word in call.keywords if word.arg})
    name = constant_value(given.get("model_name" if kind.endswith("Constraint") else "name"))
    if kind not in ARGUMENTS_OF_OPERATION or not isinstance(name, str):
        return
    rules = tables.setdefault(name.lower(), {})
    if kind == "AddConstraint":
        _add_constraint(rules, given.get("constraint"))
    elif kind == "RemoveConstraint":
        rules.pop(constant_value(given.get("name")), None)
    elif kind == "DeleteModel":
        rules.clear()
    elif kind == "AlterUniqueTogether":
        rules["unique_together"] = _together(given.get("unique_together"))
    elif kind == "CreateModel" and isinstance(given.get("options"), ast.Dict):
        options = {constant_value(key): value for key, value in zip(given["options"].keys, given["options"].values) if key is not None}
        rules["unique_together"] = _together(options.get("unique_together"))
        for item in getattr(options.get("constraints"), "elts", ()):
            _add_constraint(rules, item)


def _add_constraint(rules, node):
    if isinstance(node, ast.Call) and last_part(dotted_text(node.func) or "") == "UniqueConstraint":
        names = string_elements(keyword_value(node, "fields"))
        if names:
            rules[constant_value(keyword_value(node, "name"))] = [(names, keyword_value(node, "condition") is not None)]


def _together(node):
    """{("owner", "name")}, also set() and one flat tuple."""
    flat = string_elements(node)
    return [(flat, False)] if flat else [(names, False) for names in map(string_elements, getattr(node, "elts", ())) if names]


def _scripts(model, tables):
    """Statements with UNIQUE about the table, in .sql files and in texts of Python files."""
    kept = model.__dict__.setdefault("_facts", {})
    if "sql with unique" not in kept:
        texts = []
        for folder, folders, names in os.walk(model.root):
            folders[:] = [name for name in folders if not name.startswith(".") and name not in ("node_modules", "venv", "tests", "test", "docs")]
            texts += [text_on_disk(os.path.join(folder, name)) for name in names if name.endswith(".sql")]
        for file in model.files:
            source = model.source(file)
            if ("UNIQUE" in source or "nique " in source or "DROP " in source) and not is_test_path(file) and SQL_WORDS.search(source) and model.tree(file) is not None:
                back = {id(item) for node in ast.walk(model.tree(file)) if isinstance(node, ast.Call) and last_part(dotted_text(node.func) or "") == "RunSQL"
                        for told in [*node.args[1:2], keyword_value(node, "reverse_sql")] if told is not None for item in ast.walk(told)}
                texts += [node.value for node in ast.walk(model.tree(file)) if isinstance(node, ast.Constant) and isinstance(node.value, str)
                          and id(node) not in back and SQL_WORDS.search(node.value)]
        texts = [SQL_COMMENT.sub(" ", text) for text in texts if re.search(r"\bUNIQUE\b|\bPRIMARY\b|\bDROP\b", text, re.I)]
        kept["sql dropped"] = {match.group(1).lower() for text in texts for match in SQL_DROP.finditer(text)
                               if not re.search(r"\b(?:UNIQUE|CONSTRAINT)\b[^;()]*\b" + match.group(1) + r"\b", text[match.end():], re.I)}   # not DROP ... IF EXISTS before CREATE
        kept["sql with unique"] = [statement for text in texts if re.search(r"\bUNIQUE\b|\bPRIMARY\b", text, re.I) for statement in text.split(";") if re.search(r"\bUNIQUE\b", statement, re.I)]
    about = re.compile(r"\b(?:TABLE|ON)\s+(?:IF\s+NOT\s+EXISTS\s+|ONLY\s+)?[`\"\w.]*?\b(?:" + "|".join(map(re.escape, sorted(tables))) + r")\b", re.I)
    return [statement for statement in kept["sql with unique"] if about.search(statement)]
