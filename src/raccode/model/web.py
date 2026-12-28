"""Facts of FastAPI, SQLAlchemy and SQLModel projects: routes with their dependencies, tables with columns,
relationships and constraints. Part of the project model (model/api.py), reached as model.web."""
import ast

from raccode.model.base import (
    all_nodes, ExternalClass, Record, constant_value, dotted_text, keyword_value, last_part, own_nodes, parameters_of,
)

METHODS = ("get", "post", "put", "patch", "delete", "head", "options", "trace")
ROUTERS = ("fastapi.APIRouter", "fastapi.FastAPI", "starlette.applications.Starlette", "starlette.routing.Router")
DEPENDS = {"fastapi.Depends", "fastapi.Security", "fastapi.params.Depends", "fastapi.params.Security"}
DECLARATIVE = "sqlalchemy.orm.DeclarativeBase"
SQL_MODEL = "sqlmodel.SQLModel"
FLASK_ALCHEMY = "flask_sqlalchemy"
COLUMN_CALLS = {"Column", "mapped_column"}
PYTHON_TYPES = {   # Python value of a column type of SQLAlchemy
    "String": "str", "Text": "str", "Unicode": "str", "UnicodeText": "str", "VARCHAR": "str", "CHAR": "str", "TEXT": "str", "Integer": "int",
    "BigInteger": "int", "SmallInteger": "int", "INTEGER": "int", "BIGINT": "int", "SMALLINT": "int", "Boolean": "bool", "BOOLEAN": "bool",
    "Float": "float", "FLOAT": "float", "Double": "float", "DateTime": "datetime.datetime", "TIMESTAMP": "datetime.datetime",
    "Date": "datetime.date", "Time": "datetime.time", "Interval": "datetime.timedelta", "LargeBinary": "bytes"}


class RouteInfo(Record):
    """dependencies: dotted names of the functions and classes behind Depends() of the function, its Annotated types and the
    decorator; router_dependencies: those of the router and of the include_router() calls above it, on every way to it.
    dependencies_known: False when one of the lists is computed: there may be more.
    full_path: with the prefixes above it, None when no router chain with known prefixes leads to an application."""
    __slots__ = ("function", "methods", "path", "full_path", "response_model", "dependencies", "router_dependencies", "dependencies_known", "router",
                 "status_code", "file", "line", "node", "options")


class RouterInfo(Record):
    """parents: [(key of the router above, prefix, dependencies, True when these are all)] of its include_router() calls."""
    __slots__ = ("key", "name", "prefix", "dependencies", "dependencies_known", "parents", "is_app", "file", "line")


class ColumnInfo(Record):
    """type: name of the SQL type («String») or of the Python one in Mapped[...]; None when it is not known.
    nullable, unique, index, primary_key: True, False or None for a computed value. foreign_key: «table.column»."""
    __slots__ = ("name", "db_name", "type", "nullable", "unique", "index", "primary_key", "foreign_key", "on_delete", "has_default", "default",
                 "server_default", "length", "annotation", "file", "line", "node", "table")


class RelationshipInfo(Record):
    __slots__ = ("name", "target", "many", "back_populates", "cascade", "lazy", "secondary", "file", "line", "node")


class TableInfo:
    """A mapped class. relationships: {name: dotted target or None}; relationship_info: {name: RelationshipInfo}."""

    def __init__(self, cls, table):
        self.cls, self.table = cls, table
        self.columns, self.relationship_info, self.constraints, self.unique_sets = {}, {}, [], []

    @property
    def name(self):
        return self.cls.name

    def __repr__(self):
        return "TableInfo({!r}, {!r})".format(self.name, self.table)


class WebFacts:
    def __init__(self, model):
        self.project = model
        self._routes = self._routers = self._tables = self._used = None
        self._own_columns = {}

    # ---------- small helpers ----------
    def _named(self, node, file):
        definition = self.project.resolve(node, file) if node is not None and dotted_text(node) else None
        return definition.name if definition is not None and not definition.ambiguous else None

    def _constant(self, node, file):
        return self.project.django.constant(node, file) if node is not None else None

    def _flag(self, call, name, file, default):
        value = keyword_value(call, name)
        if value is None:
            return None if any(word.arg is None for word in call.keywords) else default
        value = self._constant(value, file)
        return value if isinstance(value, bool) else None

    # ---------- routes ----------
    @property
    def routes(self):
        if self._routes is None:
            self._routes = []
            files = [file for file in self.project.files if self._speaks_of_routes(self.project.source(file)) and self.project.tree(file) is not None]
            self._routers = {}
            for file in files:
                self._read_routers(file)
            for file in files:
                for node in all_nodes(self.project.tree(file)):
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        for item in node.decorator_list:
                            self._read_decorator(item, node, file)
                    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_api_route":
                        self._read_added(node, file)
        return self._routes

    @staticmethod
    def _speaks_of_routes(text):
        return "fastapi" in text or "APIRouter" in text or "@router." in text or "_router." in text or "include_router" in text

    @property
    def routers(self):
        """{key: RouterInfo} of the APIRouter and FastAPI objects of the project."""
        self.routes
        return self._routers

    def _router_key(self, node, file):
        """Key of the router object an expression names; None when it is not a router of the project."""
        found = self.project.type_of(node, file)
        if found is None or found.kind != "instance" or not any(found.name == name or self.project.is_subclass(found, name) for name in ROUTERS):
            return None
        definition = self.project.resolve(node, file) if dotted_text(node) else None
        if definition is not None and definition.file and not definition.ambiguous:
            return definition.key
        function = self.project.enclosing_function(node, file)   # a router made inside a function
        return (file, function.qualname if function is not None else "", dotted_text(node)) if dotted_text(node) else None

    def _read_routers(self, file):
        for node in all_nodes(self.project.tree(file)):
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Call):
                target = node.targets[0] if isinstance(node, ast.Assign) else node.target
                made = self.project.type_of(node.value, file) if isinstance(target, ast.Name) else None
                if made is None or made.kind != "instance" or not any(self.project.is_subclass(made, name) for name in ROUTERS):
                    continue
                function = self.project.enclosing_function(node, file)
                key = (file, target.id) if function is None else (file, function.qualname, target.id)
                prefix = keyword_value(node.value, "prefix")
                text = self._constant(prefix, file) if prefix is not None else ""
                router = self._router(key)
                router.name, router.file, router.line = target.id, file, node.lineno
                router.prefix = text if isinstance(text, str) else None
                router.is_app = not self.project.is_subclass(made, "fastapi.APIRouter")
                router.dependencies, router.dependencies_known = self._listed_dependencies(keyword_value(node.value, "dependencies"), file)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "include_router" and node.args:
                parent, child = self._router_key(node.func.value, file), self._router_key(node.args[0], file)
                if child is not None:
                    prefix = keyword_value(node, "prefix")
                    text = self._constant(prefix, file) if prefix is not None else ""
                    dependencies, known = self._listed_dependencies(keyword_value(node, "dependencies"), file)
                    self._router(child).parents.append((parent, text if isinstance(text, str) else None, dependencies, known))

    def _router(self, key):
        if key not in self._routers:
            self._routers[key] = RouterInfo(key=key, name=key[-1], prefix="", dependencies=[], dependencies_known=True, parents=[], is_app=False)
        return self._routers[key]

    def _above(self, key, seen=()):
        """(prefix, dependencies, True when these are all) of a router with everything above it. A router included twice: the prefix
        of the first way, the dependencies that every way has."""
        router = self._routers.get(key)
        if router is None or key in seen:
            return None, [], False
        if router.is_app or not router.parents:
            return router.prefix if router.is_app else None, list(router.dependencies), router.dependencies_known and router.is_app
        prefixes, ways, known = [], [], router.dependencies_known
        for parent, included, more, sure in router.parents:
            above, higher, complete = self._above(parent, seen + (key,)) if parent is not None else (None, [], False)
            ways.append(higher + more)
            known = known and sure and complete
            whole = above is not None and included is not None and router.prefix is not None
            prefixes.append(above + included + router.prefix if whole else None)
        shared = [name for name in ways[0] if all(name in way for way in ways[1:])]
        return prefixes[0], shared + router.dependencies, known

    def _depends(self, node, file):
        """Dotted name behind Depends(x); "" for one that is computed; None when the node is not Depends()."""
        if not isinstance(node, ast.Call) or self._named(node.func, file) not in DEPENDS:
            return None
        target = node.args[0] if node.args else keyword_value(node, "dependency")
        target = target.func if isinstance(target, ast.Call) else target   # Depends(allow("admin"))
        return self._named(target, file) or (dotted_text(target) if target is not None else None) or ""

    def _listed_dependencies(self, node, file, depth=0):
        """([name], True when these are all) of dependencies=[Depends(x), ...], also through a constant, a sum or list()."""
        if node is None or isinstance(node, ast.Constant) and node.value is None:
            return [], True
        if isinstance(node, (ast.List, ast.Tuple)):
            found, known = [], True
            for item in node.elts:
                if isinstance(item, ast.Starred):
                    names, sure = self._listed_dependencies(item.value, file, depth + 1)
                else:
                    name = self._depends(item, file)
                    names, sure = [name] if name else [], bool(name)
                found, known = found + names, known and sure
            return found, known
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = self._listed_dependencies(node.left, file, depth + 1), self._listed_dependencies(node.right, file, depth + 1)
            return left[0] + right[0], left[1] and right[1]
        if isinstance(node, ast.Call) and dotted_text(node.func) in ("list", "tuple") and len(node.args) == 1:
            return self._listed_dependencies(node.args[0], file, depth + 1)
        definition = self.project.resolve(node, file) if depth < 4 and dotted_text(node) else None
        value = self.project.value_of(definition)
        return self._listed_dependencies(value, definition.file, depth + 1) if value is not None else ([], False)

    def dependencies_of(self, function):
        """[(parameter name, dotted name of what it depends on)] of a function: from defaults and Annotated types."""
        found = []
        for parameter in parameters_of(function.node):
            name = self._depends(parameter.default, function.file) if parameter.default is not None else None
            if name is None and parameter.annotation is not None:
                name = self._annotated(parameter.annotation, function.file, parameter)
            if name:
                found.append((parameter.name, name))
        return found

    def _reads_all(self, function):
        """dependencies_of() left nothing out: every Depends() names something, every annotation is one the model can read."""
        for parameter in parameters_of(function.node):
            if parameter.default is not None and self._depends(parameter.default, function.file) == "":
                return False
            text = dotted_text(parameter.annotation) if parameter.annotation is not None else None
            if text and self.project.resolve(parameter.annotation, function.file) is None:
                return False
        return True

    def _annotated(self, node, file, parameter, depth=0):
        """Depends() inside Annotated[T, Depends(x)], also through a name: CurrentUser = Annotated[User, Depends(current_user)]."""
        if isinstance(node, ast.Subscript) and last_part(dotted_text(node.value) or "") == "Annotated" and isinstance(node.slice, ast.Tuple):
            for item in node.slice.elts[1:]:
                name = self._depends(item, file)
                if name is not None:
                    if not name or isinstance(item, ast.Call) and not item.args and not item.keywords:   # Depends(): the class itself
                        return self._named(node.slice.elts[0], file)
                    return name
            return None
        definition = self.project.resolve(node, file) if depth < 4 and dotted_text(node) else None
        if definition is not None and definition.kind == "constant" and definition.file:
            value = self.project.value_of(definition)
            return self._annotated(value, definition.file, parameter, depth + 1) if value is not None else None
        return None

    def _read_decorator(self, item, node, file):
        if not isinstance(item, ast.Call) or not isinstance(item.func, ast.Attribute):
            return
        method = item.func.attr
        if method not in METHODS and method not in ("api_route", "websocket", "route"):
            return
        key = self._router_key(item.func.value, file)
        if key is not None:
            self._add_route(self.project.function_at(node, file), item, key, method, file, node.lineno)

    def _read_added(self, node, file):
        key = self._router_key(node.func.value, file)
        target = node.args[1] if len(node.args) > 1 else keyword_value(node, "endpoint")
        definition = self.project.resolve(target, file) if target is not None and dotted_text(target) else None
        function = self.project.function_info(definition) if definition is not None else None
        if key is not None and function is not None:
            self._add_route(function, node, key, "api_route", file, node.lineno)

    def _add_route(self, function, call, key, method, file, line):
        path = self._constant(call.args[0] if call.args else keyword_value(call, "path"), file)
        if method in METHODS:
            methods = [method]
        else:
            listed = keyword_value(call, "methods")
            texts = [constant_value(item) for item in listed.elts] if isinstance(listed, (ast.List, ast.Tuple, ast.Set)) else ["get"]
            methods = ["websocket"] if method == "websocket" else sorted(text.lower() for text in texts if isinstance(text, str))
        model = keyword_value(call, "response_model")
        shown = self.project.types.annotation_type(model, file) if model is not None else None
        if model is None and function is not None and function.node.returns is not None:
            shown = self.project.types.annotation_type(function.node.returns, function.file)
        prefix, above, above_known = self._above(key)
        listed, listed_known = self._listed_dependencies(keyword_value(call, "dependencies"), file)
        router = self._routers.get(key)
        own = [name for _parameter, name in self.dependencies_of(function)] if function is not None else []
        self._routes.append(RouteInfo(
            function=function, methods=methods, path=path if isinstance(path, str) else None, response_model=shown,
            full_path=prefix + path if prefix is not None and isinstance(path, str) else None,
            dependencies=own + listed, router_dependencies=above, dependencies_known=above_known and listed_known and function is not None and self._reads_all(function),
            router=router, status_code=keyword_value(call, "status_code"), file=file, line=line, node=call,
            options={word.arg: word.value for word in call.keywords if word.arg}))

    # ---------- tables ----------
    @property
    def uses_tables(self):
        if self._used is None:
            self._used = any(module.split(".")[0] in ("sqlalchemy", "sqlmodel", FLASK_ALCHEMY)
                             for summary in self.project.project.summaries.values() for module in summary["m"])
        return self._used

    @property
    def tables(self):
        """{dotted name: TableInfo} of the mapped classes that have a table (no mixins, no abstract bases)."""
        if self._tables is None:
            self._tables = {}
            if self.uses_tables:
                found = {info.name: info for base in (DECLARATIVE, SQL_MODEL) for info in self.project.subclasses(base)}
                for info in self.project.classes:
                    members = self.project.project.summary(info.file)["c"].get(info.qualname, [0, [], None, [], []])[4]
                    if "__tablename__" in members or "__table__" in members:
                        found.setdefault(info.name, info)
                read = [table for table in map(self._read_table, found.values()) if table is not None]
                self._tables = {table.name: table for table in read}
                for table in read:
                    self._finish_table(table)
        return self._tables

    def table(self, target):
        info = target if hasattr(target, "own_attributes") else self.project.class_info(getattr(target, "definition", None) or target)
        found = self.tables.get(info.name) if info is not None else None
        return found if found is not None and found.cls == info else None

    def _read_table(self, info):
        if self.project.is_subclass(info, SQL_MODEL):
            flag = keyword_value(info.node, "table")
            if constant_value(flag) is not True:
                return None
        abstract = info.own_attributes.get("__abstract__")
        if abstract is not None and constant_value(abstract.value) is True:
            return None
        named = info.attributes.get("__tablename__")
        name = self._constant(named.value, named.file) if named is not None and named.value is not None else None
        table = TableInfo(info, name if isinstance(name, str) else None)
        for item in reversed(info.mro):
            if not isinstance(item, ExternalClass):
                for column in self._columns_of_class(item):
                    if isinstance(column, ColumnInfo):
                        table.columns[column.name] = column
                    else:
                        table.relationship_info[column.name] = column
        if named is None and "__table__" not in info.attributes and not table.columns:
            return None
        has_key = any(column.primary_key for column in table.columns.values())
        return table if named is not None or has_key or "__table__" in info.attributes or "__tablename__" in info.methods else None

    def _columns_of_class(self, info):
        if info.key not in self._own_columns:
            found = []
            for name, attribute in info.own_attributes.items():
                if not attribute.in_init and not name.startswith("__"):
                    item = self._read_attribute(info, name, attribute)
                    if item is not None:
                        found.append(item)
            for name, method in info.own_methods.items():   # @declared_attr def user_id(cls): return Column(...)
                if any(last_part(text or "") in ("declared_attr", "directive") for text in method.decorators):
                    returned = [node.value for node in own_nodes(method.node) if isinstance(node, ast.Return)]
                    if len(returned) == 1 and isinstance(returned[0], ast.Call):
                        item = self._read_call(info, name, returned[0], None, method.line)
                        if item is not None:
                            found.append(item)
            self._own_columns[info.key] = found
        return self._own_columns[info.key]

    def _called(self, call, file):
        """Column, mapped_column, relationship, Field, Relationship when the call is the one of SQLAlchemy or SQLModel."""
        name = self._named(call.func, file)
        if name is not None:
            return last_part(name) if name.split(".")[0] in ("sqlalchemy", "sqlmodel") else None
        if isinstance(call.func, ast.Attribute):   # db.Column of Flask-SQLAlchemy
            owner = self.project.type_of(call.func.value, file)
            if owner is not None and owner.name.startswith(FLASK_ALCHEMY + "."):
                return call.func.attr
        return None

    def _read_attribute(self, info, name, attribute):
        call = attribute.value
        if isinstance(call, ast.Call):
            return self._read_call(info, name, call, attribute.annotation, attribute.line)
        if attribute.annotation is None:
            return None
        mapped = self._mapped(attribute.annotation)
        if mapped is not None:   # name: Mapped[str]
            return self._column(info, name, None, mapped, attribute.line, True)
        if self.project.is_subclass(info, SQL_MODEL) and last_part(dotted_text(getattr(attribute.annotation, "value", None)) or "") != "ClassVar":
            return self._column(info, name, None, attribute.annotation, attribute.line, True, default=call)
        return None

    @staticmethod
    def _mapped(annotation):
        """T of Mapped[T]; None for another annotation."""
        if isinstance(annotation, ast.Subscript) and last_part(dotted_text(annotation.value) or "") in ("Mapped", "WriteOnlyMapped", "DynamicMapped"):
            return annotation.slice
        return None

    def _read_call(self, info, name, call, annotation, line):
        called = self._called(call, info.file)
        inner = self._mapped(annotation) if annotation is not None else None
        if called in COLUMN_CALLS:
            return self._column(info, name, call, inner, line, inner is not None and called == "mapped_column")
        if called in ("relationship", "dynamic_loader", "Relationship"):
            return self._relationship(info, name, call, inner if inner is not None else annotation, line)
        if called == "Field" and annotation is not None:
            column = keyword_value(call, "sa_column")
            if isinstance(column, ast.Call) and self._called(column, info.file) == "Column":
                return self._column(info, name, column, None, line, False)
            return self._column(info, name, call, annotation, line, True)
        return None

    def _is_optional(self, annotation, file):
        """True or False when the annotation says whether None is a value; None when it cannot be read."""
        node = annotation
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            try:
                node = ast.parse(node.value, mode="eval").body
            except SyntaxError:
                return None
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            return self._is_optional(node.left, file) or self._is_optional(node.right, file)
        if isinstance(node, ast.Constant):
            return node.value is None
        if isinstance(node, ast.Subscript):
            head = last_part(dotted_text(node.value) or "")
            if head == "Annotated" and isinstance(node.slice, ast.Tuple):
                return self._is_optional(node.slice.elts[0], file)
            if head == "Union" and isinstance(node.slice, ast.Tuple):
                return any(self._is_optional(item, file) for item in node.slice.elts)
            return head == "Optional"
        found = self.project.types.annotation_type(node, file)
        return bool(found.optional) if found is not None else False

    def _column(self, info, name, call, annotation, line, by_annotation, default=None):
        file, words = info.file, {}
        arguments = list(call.args) if call is not None else []
        if call is not None:
            words = {word.arg: word.value for word in call.keywords if word.arg}
        flag = (lambda option, fallback: self._flag(call, option, file, fallback)) if call is not None else lambda option, fallback: fallback
        db_name, kind, length, foreign, on_delete = name, None, None, None, None
        if arguments and isinstance(constant_value(arguments[0]), str) and self._called_name(call, file) != "Field":
            db_name = arguments.pop(0).value
        for item in arguments + [words[option] for option in ("type_", "sa_type") if option in words]:
            target = item.func if isinstance(item, ast.Call) else item
            text = last_part(dotted_text(target) or "")
            if text == "ForeignKey" and isinstance(item, ast.Call):
                foreign, on_delete = self._foreign_key(item, file)
            elif kind is None and text and text[0].isupper() and text not in ("Computed", "Identity", "Sequence", "CheckConstraint"):
                kind = text
                size = item.args[0] if isinstance(item, ast.Call) and item.args else keyword_value(item, "length") if isinstance(item, ast.Call) else None
                length = self._constant(size, file) if size is not None else None
        if foreign is None and "foreign_key" in words:   # SQLModel
            foreign = self._constant(words["foreign_key"], file)
        primary = flag("primary_key", False)
        fallback = True
        if by_annotation and annotation is not None:
            fallback = self._is_optional(annotation, file)
        nullable = False if primary else flag("nullable", fallback)
        if kind is None and annotation is not None:
            found = self.project.types.annotation_type(annotation, file)
            kind = found.short_name if found is not None else None
        value = words.get("default", words.get("default_factory", default))
        return ColumnInfo(name=name, db_name=db_name, type=kind, nullable=nullable, unique=flag("unique", False), index=flag("index", False),
                          primary_key=primary, foreign_key=foreign, on_delete=on_delete, has_default=value is not None or "server_default" in words,
                          default=value, server_default=words.get("server_default"), length=length if isinstance(length, int) else None,
                          annotation=annotation, file=file, line=line, node=call)

    def _called_name(self, call, file):
        return self._called(call, file) if call is not None else None

    def _foreign_key(self, call, file):
        """(«table.column», ON DELETE rule) of ForeignKey("orders.id") or ForeignKey(Order.id)."""
        target = call.args[0] if call.args else keyword_value(call, "column")
        rule = self._constant(keyword_value(call, "ondelete"), file) if keyword_value(call, "ondelete") is not None else None
        text = self._constant(target, file) if target is not None else None
        if isinstance(text, str):
            return text, rule
        if isinstance(target, ast.Attribute):
            definition = self.project.resolve(target.value, file) if dotted_text(target.value) else None
            info = self.project.class_info(definition) if definition is not None and definition.file else None
            named = info.attributes.get("__tablename__") if info is not None else None
            table = self._constant(named.value, named.file) if named is not None else None
            if isinstance(table, str):
                return "{}.{}".format(table, target.attr), rule
        return None, rule

    def _relationship(self, info, name, call, annotation, line):
        target = call.args[0] if call.args else keyword_value(call, "argument")
        many, found = None, None
        if isinstance(target, ast.Lambda):
            target = target.body
        if target is not None:
            text = constant_value(target)
            found = text if isinstance(text, str) else self._named(target, info.file)
        if annotation is not None:
            inner, many = annotation, False
            text = constant_value(inner)
            if isinstance(text, str):
                try:
                    inner = ast.parse(text, mode="eval").body
                except SyntaxError:
                    inner = None
            if isinstance(inner, ast.Subscript) and last_part(dotted_text(inner.value) or "").lower() in ("list", "set", "sequence", "collection"):
                inner, many = inner.slice, True
            if found is None and inner is not None:
                found = self._class_in(inner, info.file)
        uselist = keyword_value(call, "uselist")
        if uselist is not None:
            many = constant_value(uselist)

        def text_of(option):
            value = keyword_value(call, option)
            return self._constant(value, info.file) if value is not None else None
        return RelationshipInfo(name=name, target=found, many=many, back_populates=text_of("back_populates") or text_of("backref"), lazy=text_of("lazy"),
                                cascade=text_of("cascade"), secondary=keyword_value(call, "secondary"), file=info.file, line=line, node=call)

    def _class_in(self, node, file):
        """Class name of T, Optional[T], T | None, "T"."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.BinOp):
            left = self._class_in(node.left, file)
            return left if left is not None else self._class_in(node.right, file)
        if isinstance(node, ast.Subscript) and last_part(dotted_text(node.value) or "") == "Optional":
            return self._class_in(node.slice, file)
        return (self._named(node, file) or dotted_text(node)) if not isinstance(node, ast.Constant) else None

    def _finish_table(self, table):
        """Targets written as text, constraints and unique sets: they need the other tables."""
        by_name = {}
        for item in self._tables.values():
            by_name.setdefault(item.cls.short_name, []).append(item)
        for item in table.relationship_info.values():
            if item.target is not None and item.target not in self._tables:
                same = by_name.get(last_part(item.target), [])
                item.target = same[0].name if len(same) == 1 else None
        arguments = table.cls.attributes.get("__table_args__")
        value = arguments.value if arguments is not None else None
        if value is None and "__table_args__" in table.cls.methods:   # @declared_attr
            returned = [node.value for node in own_nodes(table.cls.methods["__table_args__"].node) if isinstance(node, ast.Return)]
            value = returned[0] if len(returned) == 1 else None
        table.constraints = [node for node in value.elts if isinstance(node, ast.Call)] if isinstance(value, (ast.Tuple, ast.List)) else []
        table.unique_sets = [(name,) for name, column in table.columns.items() if column.unique]
        keys = tuple(name for name, column in table.columns.items() if column.primary_key)
        table.unique_sets += [keys] if keys else []
        for node in table.constraints:
            kind = last_part(dotted_text(node.func) or "")
            names = [constant_value(item) if not isinstance(item, ast.Name) else item.id for item in node.args[1 if kind == "Index" else 0:]]
            whole = not any(word.arg and word.arg.endswith("_where") for word in node.keywords)
            unique = kind == "UniqueConstraint" or kind == "Index" and constant_value(keyword_value(node, "unique")) is True
            if unique and whole and names and all(isinstance(name, str) for name in names):
                table.unique_sets.append(tuple(names))

    # ---------- types ----------
    def member_type(self, info, name):
        """Type text of a column of a loaded object: (text, optional); None when it says nothing about the name."""
        if not self.uses_tables:
            return None
        for item in info.mro:
            if isinstance(item, ExternalClass):
                continue
            if name in item.own_attributes or name in item.own_methods:
                column = next((found for found in self._columns_of_class(item) if found.name == name), None)
                if isinstance(column, ColumnInfo) and column.annotation is None and column.type in PYTHON_TYPES and column.nullable is not None:
                    return PYTHON_TYPES[column.type], column.nullable
                return None
        return None
