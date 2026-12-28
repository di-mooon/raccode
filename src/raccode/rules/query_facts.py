"""query_facts.py - what the project model knows about the database queries of a function.

QueryFacts(model) answers about one place: step (a query in a loop), row_read and row_write (a relation, a property, a save of
the loop row), rows_of (rows Python counts or sums), filtered (a filter by a column), serialized (a query of a serializer),
read_of_view and listed (what a view answers with). The answer is a Step; a fact that is not proven is None."""
import ast
import re
import sys

from raccode.model.base import all_nodes, class_nodes, is_test_path as model_test_path, parent_pairs
from raccode.model.class_ways import runs_method
from raccode.model.growth import table_growth
from raccode.model.loading import loading, view_loading
from raccode.model.reach import contexts
from raccode.model.rows import row_bound
from raccode.model.usage import serializer_uses
from raccode.rules.query_walk import Reached, walk
from raccode.syntax import keyword_value, own_nodes

SERIALIZER = "rest_framework.serializers.BaseSerializer"
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
FOR_LOOPS = (ast.For, ast.AsyncFor)
IN_ORDER = re.compile(r"\b(?:order_by|reversed|sorted|sort|reverse)\(|\[::-1\]")
COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
RUNS = {"get", "first", "last", "count", "exists", "create", "get_or_create", "update_or_create", "update", "delete", "aggregate", "in_bulk",
        "earliest", "latest", "bulk_create", "bulk_update", "iterator", "explain"}
RUNS |= {"a" + name for name in RUNS} | {"set", "add", "remove", "clear", "aset", "aadd", "aremove", "aclear"}
LAZY = {"all", "filter", "exclude", "order_by", "distinct", "annotate", "alias", "reverse", "using", "only", "defer", "select_related",
        "prefetch_related", "select_for_update", "values", "values_list", "none", "union", "intersection", "difference", "extra", "dates",
        "datetimes", "get_queryset", "db_manager"}
LOOKUPS = {"first", "afirst", "get", "aget", "exists", "aexists", "last", "alast", "count", "acount", "filter", "all", "values", "values_list"}
ASKS_ONE = {"get", "first", "last", "latest", "earliest", "aget", "afirst", "alast", "alatest", "aearliest"}
CACHED_READS = {"all", "count", "exists", "acount", "aexists"}   # the prefetched rows answer them without a query
READS_ALL = {"list", "tuple", "set", "frozenset", "sorted", "len", "sum", "any", "all", "max", "min", "dict", "enumerate", "zip", "map",
             "filter", "bool", "reversed", "iter", "next", "str", "repr", "Counter", "OrderedDict", "deque", "chain"}
TAKES_ALL = {"extend", "join", "set", "aset", "update", "union", "difference", "intersection", "issubset", "issuperset", "from_iterable"}
BECOMES_SQL = LAZY | {"get", "Q", "Subquery", "Exists", "ArraySubquery", "When", "Case", "Coalesce", "Prefetch", "get_object_or_404",
                      "get_list_or_404", "update", "create", "FilteredRelation"}
PASS_ON = {"list", "tuple", "set", "frozenset", "sorted", "reversed", "enumerate", "iter", "zip", "dict", "map", "filter"}
ADDS = {"append", "add", "insert", "setdefault", "appendleft"}
MAX_WAY = 30   # names and functions on the way from a loop to the rows behind it
MANY_CALLERS = 40
SMALL = 25   # a loop of so many passes at most is not worth a set form
HEAVY_PREFIXES = ("requests.", "httpx.", "aiohttp.", "urllib3.", "subprocess.", "socket.", "smtplib.", "ftplib.", "paramiko.", "ldap.",
                  "ldap3.", "boto3.", "botocore.", "shutil.", "zipfile.", "tarfile.", "PIL.Image.", "docker.", "kubernetes.",
                  "urllib.request.", "http.client.", "imaplib.", "poplib.", "asyncssh.", "grpc.", "openai.", "stripe.",
                  "django.core.files.storage.", "django.core.management.call_command", "django.core.mail.")
KNOWN_PACKAGES = set(sys.stdlib_module_names) | {"builtins", "django", "rest_framework", "celery", "graphene", "structlog", "pytz", "dateutil"}
QUOTED_NAME = re.compile(r"[\"']([a-z][a-z0-9_]*)[\"']")
OUTSIDE_ATTRIBUTES = {"data", "POST", "GET", "query_params", "body", "FILES", "validated_data", "cleaned_data", "initial_data"}
PLAIN_CALLS = {"str", "int", "float", "bool", "len", "dict", "list", "round", "format", "repr", "max", "min"}
HAND_MADE = {"cleaned_data", "POST", "GET"}, {"getlist"}   # what a form of a page sends
OUTSIDE_CALLS = {"getlist", "json", "loads", "load", "safe_load", "reader", "DictReader", "iterparse", "fromstring"}
FETCH_METHODS = {"_fetch_all", "__iter__", "iterator", "_iterator"}
DJANGO_STATE = {"_result_cache", "_iterable_class", "_prefetch_done", "_fields", "query", "model"}   # of every queryset
PLAIN_STEPS = {"all", "filter", "exclude", "order_by", "distinct", "reverse", "iterator", "using", "select_for_update"}
COUNTS = {"len", "sum", "min", "max", "any", "all", "Counter", "mean", "fmean", "median", "mode", "stdev", "pstdev"}
ACCOUNT_CLASSES = {"django.contrib.auth.models.AbstractUser", "django.contrib.auth.models.User", "django.contrib.auth.base_user.AbstractBaseUser",
                   "django.contrib.auth.models.AbstractBaseUser"}
RARE = {"command", "migration", "test"}
COMMANDS = "/management/commands/"
WRITE_METHODS = {"create", "update", "save", "validate", "to_internal_value", "run_validation", "is_valid"}   # of a serializer: one object of a request
WALKED = {"grows", "rows", "parent", "input"}   # a loop of so many passes that one query in each of them counts
LIGHT_NAMES = {"django.core.mail.EmailMessage", "django.core.mail.EmailMultiAlternatives"}   # the message, not its send()


class Step:
    """The facts of one query call in a loop."""
    def __init__(self, **facts):
        self.__dict__.update(facts)

    def __repr__(self):
        return "Step({})".format(", ".join("{}={}".format(*item) for item in sorted(self.__dict__.items())))


class QueryFacts:
    def __init__(self, model):
        self.model = model
        self.parent_maps, self.heavy = {}, {}
        self.loader_names = self.many_names = self.many_targets = None
        self.keys_by_habit, self.own_fetch, self.all_relations, self.children, self.kept_names = {}, {}, None, None, None
        self.sizes, self.open_sizes, self.around_calls = {}, [], {}
        self.returned_is_read = False   # a return leaves the loop; the value a serializer method returns is read for each row

    # ---------- places in the tree ----------
    def parents(self, file):
        if file not in self.parent_maps:
            tree = self.model.tree(file)
            self.parent_maps[file] = {id(child): (parent, child) for child, parent in parent_pairs(tree)} if tree is not None else {}
        return self.parent_maps[file]

    def parent(self, node, file):
        found = self.parents(file).get(id(node))
        return found[0] if found else None

    def own_node(self, node, file):
        """The node of the model's tree at the place of a node of another parse."""
        if id(node) in self.parents(file):
            return node
        key = (node.lineno, node.col_offset, node.end_lineno, node.end_col_offset)
        for _parent, child in self.parents(file).values():
            if type(child) is type(node) and (child.lineno, child.col_offset, child.end_lineno, child.end_col_offset) == key:
                return child
        return None

    def around(self, node, file):
        """[(outer node, its child on the way)] from the node up to its function."""
        way, current = [], node
        while True:
            parent = self.parent(current, file)
            if parent is None:
                return way
            way.append((parent, current))
            if isinstance(parent, FUNCTIONS + (ast.ClassDef,)):
                return way
            current = parent

    def loops(self, node, file):
        """The loops that run the node in each pass, the innermost first: [(loop, target, source)]; source None: while."""
        found, way = [], self.around(node, file)
        for index, (parent, child) in enumerate(way):
            if isinstance(parent, FOR_LOOPS) and child is not parent.iter and child not in parent.orelse:
                found.append((parent, parent.target, parent.iter))
            elif isinstance(parent, ast.While) and child not in parent.orelse:
                found.append((parent, None, None))
            elif isinstance(parent, COMPREHENSIONS):
                generators = parent.generators
                inside = len(generators)
                if child in generators:   # in the source of a generator: the ones before it; in an if: its own too
                    inside = generators.index(child) + (way[index - 1][1] is not child.iter)
                for generator in reversed(generators[:inside]):
                    found.append((parent, generator.target, generator.iter))
        return found

    # ---------- does the call run a query in the pass ----------
    def runs(self, node, file, depth=0):
        """True: the query runs here in the pass; False: it is only built, or is a part of another query; None: not known."""
        name = node.func.attr if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) else ""
        return True if name in RUNS else self.is_read(node, file, depth)

    def is_read(self, node, file, depth):
        parent = self.parent(node, file)
        if isinstance(parent, ast.Attribute):
            call = self.parent(parent, file)
            if isinstance(call, ast.Call) and call.func is parent:
                if parent.attr in RUNS:
                    return True
                return self.is_read(call, file, depth) if parent.attr in LAZY else None
            return None
        if isinstance(parent, FOR_LOOPS + (ast.comprehension,)):
            return parent.iter is node or None
        if isinstance(parent, ast.Subscript):
            return self.is_read(parent, file, depth) if isinstance(parent.slice, ast.Slice) else True
        if isinstance(parent, (ast.Starred, ast.If, ast.While, ast.Assert, ast.UnaryOp, ast.YieldFrom)):
            return True   # a test loads the rows
        if isinstance(parent, ast.IfExp):
            return True if parent.test is node else self.is_read(parent, file, depth)
        if isinstance(parent, ast.BoolOp):
            return True if node is not parent.values[-1] else self.is_read(parent, file, depth)
        if isinstance(parent, ast.Compare):
            return any(isinstance(item, (ast.In, ast.NotIn)) for item in parent.ops) and node is not parent.left or None
        if isinstance(parent, (ast.BinOp, ast.Await)):
            return self.is_read(parent, file, depth)
        if isinstance(parent, (ast.Return, ast.Lambda)):
            return self.returned_is_read
        if isinstance(parent, (ast.AugAssign, ast.Expr)):
            return False   # rows |= ...: one query after the loop; a bare statement runs nothing
        if isinstance(parent, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
            targets = parent.targets if isinstance(parent, ast.Assign) else [parent.target]
            if len(targets) == 1 and isinstance(targets[0], ast.Name):
                return self.is_name_read(targets[0], parent, node, file, depth)
            return True if len(targets) == 1 and isinstance(targets[0], (ast.Tuple, ast.List)) else None
        if isinstance(parent, ast.keyword):
            call = self.parent(parent, file)
            return self.is_argument_read(call, parent.arg, file, depth) if isinstance(call, ast.Call) else None
        if isinstance(parent, ast.Call):
            return self.is_argument_read(parent, parent.args.index(node) if node in parent.args else None, file, depth)
        return None

    def is_name_read(self, target, statement, node, file, depth):
        """rows = X.objects.filter(...): some use of the name in the same pass reads the rows."""
        if depth > 3:
            return None
        loops = self.loops(node, file)
        if loops:
            area = loops[0][0]
        else:
            function = self.model.enclosing_function(node, file)
            area = function.node if function is not None else self.model.tree(file)
        answers = [self.is_read(statement, file, depth + 1)] if isinstance(statement, ast.NamedExpr) else [False]
        for item in ast.walk(area):
            if isinstance(item, ast.Name) and item.id == target.id and isinstance(item.ctx, ast.Load) \
                    and (item.lineno, item.col_offset) > (statement.end_lineno, statement.end_col_offset):
                answers.append(self.is_read(item, file, depth + 1))
        return True if True in answers else None if None in answers else False

    def is_argument_read(self, call, place, file, depth):
        name = last_name(call.func)
        if isinstance(call.func, ast.Name) and name in READS_ALL:
            return True
        if isinstance(call.func, ast.Attribute) and name in TAKES_ALL and place == 0 and not self.is_sql_union(call, file):
            return True
        if name in BECOMES_SQL:
            return False
        if depth > 3 or place is None:
            return None
        answers = set()
        for function in self.model.resolve_call(call, file) or ():
            names = [item.name for item in function.parameters]
            if function.cls is not None and not function.is_static:
                names = names[1:]
            wanted = place if isinstance(place, str) else names[place] if place < len(names) else None
            if wanted not in names:
                return None
            answers.add(self.is_parameter_read(function, wanted, depth + 1))
        return answers.pop() if len(answers) == 1 else None

    def is_sql_union(self, call, file):
        """first.union(second) of two querysets is one query; of two sets it reads the rows."""
        owner = self.model.type_of(call.func.value, file)
        return call.func.attr in LAZY and owner is not None and owner.kind in ("queryset", "manager")

    def is_parameter_read(self, function, name, depth):
        answers = set()
        for item in ast.walk(function.node):
            if isinstance(item, ast.Name) and item.id == name:
                if not isinstance(item.ctx, ast.Load):
                    return None
                answers.add(self.is_read(item, function.file, depth))
        return True if True in answers else None if None in answers or not answers else False

    # ---------- is the receiver the database ----------
    def is_database(self, node, file):
        """True: a call of a queryset, a manager or a model row; False: of another object; None: not known."""
        kind = self.model.type_of(node.func.value, file)
        if kind is None:
            return self.is_manager_name(node.func.value) or None
        if kind.kind in ("queryset", "manager"):
            return True
        if kind.kind == "instance":
            return self.model.django.model(kind) is not None
        return False if kind.kind in ("module", "function", "none") else None

    def is_manager_name(self, node):
        """order.payments.all(), found.objects.filter(...): the type of the row is not known, and the name is a set of rows on
        every model of the project that has it."""
        while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in LAZY:
            node = node.func.value
        if not isinstance(node, ast.Attribute):
            return False
        if self.many_names is None:
            tables = self.model.django.models.values()
            sets = {name for table in tables for name, relation in table.relations.items() if relation.many}
            self.many_names = sets - {name for table in tables for name in table.fields
                                      if name not in table.relations or not table.relations[name].many}
        return node.attr == "objects" or node.attr in self.many_names

    # ---------- is the relation loaded ----------
    def loaded(self, node, file):
        """row.lines.all() of rows that prefetch lines: True, not loaded: False, not known or no relation of a row: None."""
        if node.func.attr not in CACHED_READS:
            return None
        receiver = node.func.value
        if isinstance(receiver, ast.Call) and isinstance(receiver.func, ast.Attribute) and receiver.func.attr == "all":
            receiver = receiver.func.value   # row.lines.all().count()
        path, row = attribute_path(receiver)
        return self.is_path_loaded(row, path, file, 0) if path and row is not None else None

    def is_relation_of_row(self, node, file):
        """order.lines.all() of the row of a loop: a prefetch may have loaded it."""
        receiver = node.func.value
        if isinstance(receiver, ast.Call) and last_name(receiver.func) == "all" and isinstance(receiver.func, ast.Attribute):
            receiver = receiver.func.value
        path, row = attribute_path(receiver)
        return node.func.attr in CACHED_READS and bool(path) and row is not None and path != ["objects"]

    def is_path_loaded(self, row, path, file, depth):
        loop = next((item for item in self.loops(row, file) if item[1] is not None and row.id in names_of(item[1])), None)
        if loop is None and depth == 0 and isinstance(row, ast.Name):   # order = Order.objects.prefetch_related("lines").get(pk=pk)
            answer = loading(self.model, row, file)
            return True if answer is not None and answer.loads("__".join(path)) or self.is_loaded_for_serializer(row, path, file) else None
        if loop is None or depth > 4:
            return None
        source = loop[2]
        if self.is_loaded_by_hand(path[0], row, file):
            return True
        if any(isinstance(item, ast.Attribute) and item.attr == "union" for item in ast.walk(self.queryset_behind(source, file))):
            return None   # rows of two querysets: what one of them loads says nothing about the rows of the other
        answer = loading(self.model, source, file)
        known = answer.loads("__".join(path)) if answer is not None else None
        if known:
            return True
        name = "__".join(path)
        if known is None and answer is not None and name not in answer.sometimes \
                and (answer.by_hand and self.is_query(source, file) or self.is_plain_query(source, file)):
            known = False   # new rows of this function: what other code does to rows it holds does not reach them
        inner = self.queryset_behind(source, file)
        above, first = attribute_path(inner)
        if above and first is not None:   # for line in order.lines.all(): line.tags.all(): the path lines__tags of the orders
            found = self.is_path_loaded(first, above + path, file, depth + 1)
            if found is not None:
                return found
            if known is False and self.is_loaded_somewhere(above[-1], path[0]):
                return None   # order may come from orders.prefetch_related("lines__product")
        if known is None and not self.is_loaded_somewhere("", path[0]):
            return False   # nothing in the project loads a relation of that name
        return known

    def is_loaded_for_serializer(self, row, path, file):
        """obj.lines in get_total(self, obj): every place that gives the serializer its rows, one or many, has loaded them."""
        function = self.model.enclosing_function(row, file)
        if function is None or function.cls is None or function.is_static or not self.model.is_subclass(function.cls, SERIALIZER) \
                or [item.name for item in function.parameters[1:2]] != [row.id] or self.is_row_method(function.cls, function.name) is not True:
            return False
        uses, complete = self.list_uses(function.cls, function=function)
        return bool(uses) and complete and all(answer is not None and answer.loads(prefix + "__".join(path)) for _many, answer, prefix in uses)

    def queryset_behind(self, node, file):
        """order.lines for lines = list(order.lines.all()); for line in lines."""
        for _ in range(6):
            value = self.assigned_value(node, file) if isinstance(node, ast.Name) else None
            if value is not None:
                node = value
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("all", "iterator"):
                node = node.func.value
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in PASS_ON and node.args:
                node = node.args[0]
            else:
                break
        return node

    def is_query(self, source, file):
        rows = self.model.type_of(source, file)
        return rows is not None and rows.kind in ("queryset", "manager")

    def kept_values(self, node, file):
        """[(value, file)] the class gives self.rows, the None of a first declaration left out."""
        cls = self.model.enclosing_class(node, file)
        attribute = cls.attributes.get(node.attr) if cls is not None else None
        values = [value for value, _function, statement in attribute.assignments
                  if value is not None and not isinstance(statement, ast.AugAssign)
                  and not (isinstance(value, ast.Constant) and value.value is None)] if attribute is not None else []
        return [(value, attribute.file) for value in values]

    def is_rows(self, source, file, depth=0):
        """A queryset or a related manager, also where the type of a name is open: request.user.orders, a parameter every caller
        fills with a queryset. A name with several values: each of them."""
        kind = self.model.type_of(source, file)
        if kind is not None or depth > 4:
            return kind is not None and kind.kind in ("queryset", "manager")
        if self.is_manager_name(source):
            return True
        if isinstance(source, ast.Attribute) and isinstance(source.value, ast.Name) and source.value.id == "self":
            values = self.kept_values(source, file)
            return bool(values) and all(self.is_rows(value, place, depth + 1) for value, place in values)
        if isinstance(source, ast.Subscript):
            return isinstance(source.slice, ast.Slice) and self.is_rows(source.value, file, depth + 1)
        if isinstance(source, ast.Call):
            return isinstance(source.func, ast.Attribute) and source.func.attr in LAZY and self.is_rows(source.func.value, file, depth + 1)
        if not isinstance(source, ast.Name):
            return False
        values = []
        for binding, frame in self.bindings_at(source, file):
            value, statement = binding.value, binding.statement
            if isinstance(statement, (ast.Assign, ast.AnnAssign)) and value is not None and statement.value is value and not is_unpacked(statement):
                values.append((value, file))
                continue
            info = self.model.function_info(frame.node, file) if statement in (None, frame.node) else None
            given = self.arguments_of(info, source.id) if info is not None else []
            if not given:
                return False
            values += given
        return bool(values) and all(value is not None and self.is_rows(value, place, depth + 1) for value, place in values)

    def is_plain_query(self, source, file):
        """Order.objects.filter(...).order_by(...), order.lines.all(): every step from a manager of Django itself is seen here,
        and none of them loads a relation."""
        for _ in range(12):
            source = self.queryset_behind(source, file)
            if isinstance(source, ast.Call) and last_name(source.func) == "paginate_queryset" and source.args:
                source = source.args[0]   # page = paginator.paginate_queryset(orders, request)
            elif isinstance(source, ast.Subscript) and isinstance(source.slice, ast.Slice):
                source = source.value
            elif isinstance(source, ast.Call) and isinstance(source.func, ast.Attribute) and source.func.attr in PLAIN_STEPS:
                source = source.func.value
            else:
                break
        if not isinstance(source, ast.Attribute):
            return False
        if source.attr == "objects":
            found = self.model.resolve(source.value, file)
            table = self.model.django.model(found.name) if found is not None and found.name else None
        else:
            owner = self.model.type_of(source.value, file)
            parent = self.model.django.model(owner) if owner is not None and owner.kind == "instance" else None
            relation = parent.relations.get(source.attr) if parent is not None else None
            table = self.model.django.model(relation.target) if relation is not None and relation.many and relation.target else None
        return table is not None and not table.unknown_base and not table.unknown_manager \
            and all(manager.name.startswith("django.db.models.") for manager in table.managers.values())

    def is_loaded_somewhere(self, relation, name):
        """Some code outside the tests names the path relation__name, or loads name in a Prefetch of the relation. An empty
        relation: names the relation in a file that loads relations."""
        if self.loader_names is None:
            self.loader_names = self.read_loader_names()
        paths, single, nested = self.loader_names
        if not relation:
            return name in single
        return (relation, name) in paths or relation in nested and (name in nested[relation] or "?" in nested[relation])

    def read_loader_names(self):
        """({(relation, name)} of the paths written in the project, {name} of the texts in files that load relations,
        {relation: names a Prefetch of it loads, "?": not known which})."""
        paths, single, nested = set(), set(), {}
        for file in self.model.files:
            text = self.model.source(file) or ""
            if is_test_path(file) or "__" not in text and "_related" not in text:
                continue
            loads = "_related" in text or "Prefetch" in text or "prefetch" in text
            for quoted in QUOTED_NAME.findall(text):
                parts = quoted.split("__")
                paths |= set(zip(parts, parts[1:]))
                if loads:
                    single |= set(parts)
            if "Prefetch(" not in text or self.model.tree(file) is None:
                continue
            for node in all_nodes(self.model.tree(file)):
                if isinstance(node, ast.Call) and last_name(node.func) == "Prefetch" and node.args:
                    given = node.args[0].value if isinstance(node.args[0], ast.Constant) else ""
                    rows = [item.value for item in node.keywords if item.arg == "queryset"] + node.args[1:2]
                    names = {part for row in rows for item in ast.walk(row) if isinstance(item, ast.Constant) and isinstance(item.value, str)
                             for part in item.value.split("__")}
                    is_known = all(isinstance(item, (ast.Name, ast.Attribute, ast.Call, ast.Constant, ast.keyword, ast.expr_context)) for row in rows
                                   for item in ast.walk(row)) and not any(isinstance(row, ast.Name) for row in rows)
                    nested.setdefault(str(given).split("__")[-1], set()).update(names if is_known else names | {"?"})
        return paths, single, nested

    def is_loaded_by_hand(self, name, row, file):
        """prefetch_related_objects(rows, "lines") before the loop over the same rows, on every way to it."""
        function, loop = self.model.enclosing_function(row, file), self.loop_of_row(row, file)
        above = {id(parent) for parent, _child in self.around(row, file)}
        if loop is not None and any(isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) for item in ast.walk(loop[2])):
            return False   # rows.filter(active=True), rows.all(): a new query, other objects
        walked, start = (texts_of(loop[2]), loop[0].lineno) if loop is not None else ({row.id}, row.lineno)
        body = list(ast.walk(function.node if function is not None else self.model.tree(file)))
        for item in body:
            if not (isinstance(item, ast.Call) and item.lineno < start and last_name(item.func) in ("prefetch_related_objects", "aprefetch_related_objects")):
                continue
            loaded = {part.value.split("__")[0] for argument in item.args[1:] for part in ast.walk(argument)
                      if isinstance(part, ast.Constant) and isinstance(part.value, str)}
            switches = [parent for parent, _child in self.around(item, file) if isinstance(parent, ast.If) and id(parent) not in above]
            again = any(isinstance(part, ast.Name) and part.id in walked and isinstance(part.ctx, ast.Store) and item.end_lineno < part.lineno < start for part in body)
            if name in loaded and texts_of(item.args[0]) & walked and not again and all(
                    isinstance(switch.test, (ast.Name, ast.Attribute)) and ast.unparse(switch.test) in walked for switch in switches):
                return True
        return False

    def is_migration(self, file):
        """class Migration(migrations.Migration) in a folder of any name: it runs once."""
        return any(isinstance(node, ast.ClassDef) and node.name == "Migration" and any(last_name(base) == "Migration" for base in node.bases)
                   for node in self.model.tree(file).body)

    def runs_once(self, node, file):
        """Code outside a function runs when the file is loaded: a script for the shell, a constant."""
        node = self.own_node(node, file)
        return node is not None and self.model.enclosing_function(node, file) is None \
            and not any(isinstance(parent, ast.Lambda) for parent, _child in self.around(node, file))   # {"total": lambda order: sum(...)}

    # ---------- how long is the loop ----------
    def passes(self, node, file):
        """How long the loops around the node are together, those around the calls of its function included: "grows" (rows of a
        table that visitors fill), "rows" (rows of a table, its growth is not known), "parent" (rows of one parent object),
        "input" (data from outside the program), "values" (the different values of a column),
        "small" or None (not known)."""
        answers, product = [], 1
        for _loop, _target, source in self.loops(node, file):
            if source is None:
                return None   # while cables: a step looks for what the step before it found
            size = self.size(source, file)
            answers.append(size)
            product *= size if isinstance(size, int) else 1
        if answers and all(isinstance(item, int) for item in answers) and product <= 2 * SMALL:
            return "small"
        found = longest(answers)
        if found not in ("rows", "parent"):
            return found if isinstance(found, str) else None
        return longest([found, self.size_around_calls(node, file)])

    def size_around_calls(self, node, file):
        """for order in orders: order.weight(): the function of the node runs once per order."""
        info = self.model.enclosing_function(node, file)
        if info is None:
            return None
        if info.key not in self.around_calls:
            self.around_calls[info.key] = None   # a function that calls itself adds nothing
            self.around_calls[info.key] = self.read_size_around_calls(info)
        return self.around_calls[info.key]

    def read_size_around_calls(self, info):
        found = []
        for site in self.model.callers(info)[:MANY_CALLERS]:
            caller = self.model.enclosing_function(site.node, site.file)
            if is_test_path(site.file) or caller is None or contexts(self.model, caller, site.file) <= RARE:
                continue   # a command that walks a table once says nothing about the function in a request
            if caller.key != info.key:
                found += [size for size in (self.size(source, site.file) for _loop, _target, source in self.loops(site.node, site.file)
                                            if source is not None) if isinstance(size, str)]
                found.append(self.size_around_calls(site.node, site.file))
        return longest([size for size in found if size is not None])

    def size(self, source, file):
        """A number (at most so many items), "grows", "rows", "parent" or None."""
        if source is None:
            return None
        if id(source) not in self.sizes:
            self.sizes[id(source)] = None   # ids = ids + more: the name leads back to itself
            self.sizes[id(source)] = self.read_size(source, file) if len(self.open_sizes) < MAX_WAY else None
        return self.sizes[id(source)]

    def read_size(self, source, file):
        self.open_sizes.append(source)
        try:
            return self.size_of(source, file)
        finally:
            self.open_sizes.pop()

    def size_of(self, source, file):
        if isinstance(source, ast.SetComp) and isinstance(source.elt, ast.Attribute) and isinstance(source.elt.value, ast.Attribute):
            return None   # {host.inventory.owner for host in hosts}: how many owners differ is not known
        bound = row_bound(self.model, source, file)
        if bound is not None:
            if bound.limit is not None:
                if bound.limit > SMALL and bound.kind == "slice":
                    return None   # orders[:500]: hundreds of steps, but the code bounds them
                return "grows" if bound.limit > SMALL and bound.kind == "page" else bound.limit
            if bound.kind in ("choices", "literal", "setting", "keys"):
                return SMALL
            if bound.kind == "parent":
                return "parent"
            if bound.kind in ("slice", "range"):
                return None   # orders[:limit]
        rows = self.model.type_of(source, file)
        row = rows.params[0] if rows is not None and rows.params else None
        table = self.model.django.model(row) if row is not None and row.kind == "instance" else None
        is_query = rows is not None and rows.kind in ("queryset", "manager")
        if table is None:
            table = self.model.django.model(self.table_of_manager(source, file) or "")
            is_query = is_query or table is not None
        if self.is_list_of_values(source, file):
            return "values"   # the currencies of the orders: how many differ is not known
        if table is not None:
            growth = table_growth(self.model, table.name)
            if growth is not None and growth.kind == "reference":
                return SMALL
            if self.is_one_by_habit(source, file, table) or self.is_picked_by_hand(source, file):
                return None
            if self.is_of_one_parent(source, file, table):
                return "parent"
            if growth is not None and growth.kind is not None:
                return "grows"
        if is_query:
            return "rows"
        if rows is None and self.table_of_rows(source, file) is not None:   # shop.orders.all() of a shop of an unknown type
            growth = table_growth(self.model, self.table_of_rows(source, file).name)
            return SMALL if growth is not None and growth.kind == "reference" else "parent"
        return self.size_of_items(source, file) or ("rows" if table is not None else "input" if self.is_outside(source, file) else None)

    def is_one_by_habit(self, source, file, table):
        """Profile.objects.filter(user=name) where the project also reads Profile.objects.get(user=name): the code counts on one row,
        though no constraint of the table says so."""
        columns, call = set(), self.queryset_behind(source, file)
        while isinstance(call, (ast.Call, ast.Attribute)):
            if isinstance(call, ast.Call) and last_name(call.func) == "filter":
                columns.update((item.arg or "").removesuffix("_id") for item in call.keywords)
            call = call.func if isinstance(call, ast.Call) else call.value
        return bool(columns) and any(key <= columns for key in self.habit_keys(table))

    def habit_keys(self, table):
        """The sets of columns by which the project gets one row of the table."""
        if table.name not in self.keys_by_habit:
            found = self.keys_by_habit[table.name] = set()
            for site in self.model.calls_named("get"):
                call = site.node
                if not call.keywords or call.args or is_test_path(site.file) or not isinstance(call.func, ast.Attribute) \
                        or not isinstance(call.func.value, ast.Attribute) or call.func.value.attr not in ("objects", "_default_manager"):
                    continue
                names = [(item.arg or "").removesuffix("_id") for item in call.keywords]
                owner = self.model.django.model(self.model.resolve(call.func.value.value, site.file)) \
                    if all(name and "__" not in name for name in names) and isinstance(call.func.value.value, (ast.Name, ast.Attribute)) else None
                if owner is not None and owner.name == table.name:
                    found.add(frozenset(names))
        return self.keys_by_habit[table.name]

    def is_of_one_parent(self, source, file, table):
        """filter(item=source), filter(item_id=pk): an exact lookup of a foreign key of the table takes one value, so one parent."""
        call = self.queryset_behind(source, file)
        while isinstance(call, (ast.Call, ast.Attribute)):
            if isinstance(call, ast.Call) and last_name(call.func) == "filter":
                for item in call.keywords:
                    relation = table.relations.get((item.arg or "").removesuffix("_id"))
                    if relation is not None and relation.kind in ("fk", "o2o"):
                        return True
            call = call.func if isinstance(call, ast.Call) else call.value
        return False

    def is_picked_by_hand(self, source, file):
        """The rows one user marked in a form or typed with commas: form.cleaned_data["teams"], filter(pk__in=request.POST.getlist("pk"))."""
        if self.is_outside(source, file, signs=HAND_MADE):
            return True
        call = self.queryset_behind(source, file)
        while isinstance(call, (ast.Call, ast.Attribute)):
            if isinstance(call, ast.Call) and last_name(call.func) == "filter" and any(
                    (item.arg or "").endswith("__in") and self.is_outside(item.value, file, signs=HAND_MADE) for item in call.keywords):
                return True
            call = call.func if isinstance(call, ast.Call) else call.value
        return False

    def is_outside(self, node, file, depth=0, signs=None):
        """A value a client, a file or another program sends: request.data["ids"], json.loads(text)["users"], a row of a csv file."""
        if depth > 8 or node is None:
            return False
        attributes, calls = signs or (OUTSIDE_ATTRIBUTES, OUTSIDE_CALLS)
        if isinstance(node, ast.Subscript):
            return self.is_outside(node.value, file, depth + 1, signs)
        if isinstance(node, ast.BoolOp):
            return any(self.is_outside(item, file, depth + 1, signs) for item in node.values)
        if isinstance(node, ast.Attribute):
            return node.attr in attributes
        if isinstance(node, ast.Call):
            name = last_name(node.func)
            if name in calls or signs is not None and name == "split" and len(node.args) == 1 and is_comma(node.args[0]):
                return True
            if isinstance(node.func, ast.Attribute) and name in ("get", "items", "values", "keys", "pop", "copy"):
                return self.is_outside(node.func.value, file, depth + 1, signs)
            if isinstance(node.func, ast.Name) and name in PASS_ON and node.args:
                return any(self.is_outside(item, file, depth + 1, signs) for item in node.args)
            return any(isinstance(item, (ast.Return, ast.Yield, ast.YieldFrom)) and self.is_outside(item.value, function.file, depth + 1, signs)
                       for function in self.model.resolve_call(node, file) or () for item in own_nodes(function.node))
        return isinstance(node, ast.Name) and self.is_outside_name(node, file, depth, signs)

    def is_outside_name(self, name, file, depth, signs):
        for _loop, target, source in self.loops(name, file):
            if source is not None and any(isinstance(item, ast.Name) and item.id == name.id for item in ast.walk(target)):
                return self.is_outside(source, file, depth + 1, signs)
        for binding, frame in self.bindings_at(name, file):
            value, statement = binding.value, binding.statement
            if isinstance(statement, (ast.Assign, ast.AnnAssign)) and value is not None and statement.value is value and not is_unpacked(statement):
                if self.is_outside(value, file, depth + 1, signs):
                    return True
            elif statement in (None, frame.node) and name.id in self.model.scope(frame.node).parameters:
                info = self.model.function_info(frame.node, file)
                if info is not None and any(self.is_outside(value, given, depth + 1, signs) for value, given in self.arguments_of(info, name.id)):
                    return True
        return False

    def bindings_at(self, name, file):
        """[(binding, frame)] that may give a local name its value at this place."""
        frames = self.model.frames(name, file)
        if len(frames) < 2 or not self.model.scope(frames[-1].node).binds(name.id):
            return []   # a name of the module: a constant, or what row_bound knows
        scope = self.model.scope(frames[-1].node)
        return [(binding, frames[-1]) for binding, _flag in scope.reaching(name.id, frames[-1].steps, self.model.around([frames[-1]], name))]

    def is_list_of_values(self, source, file):
        """values_list("currency").distinct(), values("status").annotate(...): one row per value of a column, not of the table."""
        names, columns, steps = set(), [], 0
        while steps < 8:
            while isinstance(source, (ast.Call, ast.Attribute, ast.Subscript)):
                if isinstance(source, ast.Call) and isinstance(source.func, ast.Name) and source.func.id in PASS_ON and source.args:
                    source = source.args[0]
                    continue
                if isinstance(source, ast.Call) and isinstance(source.func, ast.Attribute):
                    names.add(source.func.attr)
                    if source.func.attr in ("values", "values_list"):
                        columns += [item.value for item in source.args if isinstance(item, ast.Constant)]
                source = source.func if isinstance(source, ast.Call) else source.value
            value = self.assigned_value(source, file) if isinstance(source, ast.Name) else None
            if value is None:
                break
            source, steps = value, steps + 1
        if not columns or not names & {"distinct", "annotate"}:
            return False
        return not any(str(column).rsplit("__", 1)[-1] in ("pk", "id", "uuid") or str(column).endswith("_id") for column in columns)

    def assigned_value(self, name, file):
        """The one value a local name can have at this place."""
        found = self.bindings_at(name, file)
        if len(found) != 1 or not isinstance(found[0][0].statement, (ast.Assign, ast.AnnAssign)) or is_unpacked(found[0][0].statement):
            return None
        return found[0][0].value

    def size_of_items(self, source, file):
        """The size of a collection by the way the code makes it."""
        if isinstance(source, COMPREHENSIONS):
            return longest([self.size(item.iter, file) for item in source.generators])
        if isinstance(source, ast.BinOp) and isinstance(source.op, (ast.Add, ast.BitOr)):
            return longest([self.size(source.left, file), self.size(source.right, file)])
        if isinstance(source, ast.BoolOp):
            return longest([self.size(item, file) for item in source.values])
        if isinstance(source, ast.IfExp):
            return longest([self.size(source.body, file), self.size(source.orelse, file)])
        if isinstance(source, ast.Subscript) and isinstance(source.slice, ast.Slice) and source.slice.upper is None:
            return self.size(source.value, file)
        if isinstance(source, ast.Name):
            return self.size_of_name(source, file)
        if not isinstance(source, ast.Call):
            return None
        name = last_name(source.func)
        if isinstance(source.func, ast.Name) and name in PASS_ON and source.args:
            return longest([self.size(item, file) for item in source.args])
        if isinstance(source.func, ast.Attribute) and name in ("items", "keys", "values", "copy") and not source.args:
            return self.size(source.func.value, file)
        if name in ("chain", "groupby", "tqdm") and source.args:
            return longest([self.size(item, file) for item in source.args])
        answers = []
        for function in self.model.resolve_call(source, file) or ():
            for item in own_nodes(function.node):
                if isinstance(item, ast.Return) and item.value is not None:
                    answers.append(self.size(item.value, function.file))
                elif isinstance(item, ast.YieldFrom):
                    answers.append(self.size(item.value, function.file))
                elif isinstance(item, ast.Yield):
                    answers += [self.size(over, function.file) for _loop, _target, over in self.loops(item, function.file)]
        return longest(answers)

    def size_of_name(self, name, file):
        answers = []
        for binding, frame in self.bindings_at(name, file):
            value, statement = binding.value, binding.statement
            if isinstance(statement, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and value is not None and statement.value is value \
                    and not is_unpacked(statement):
                answers.append(self.size_when_filled(frame.node, name, file) if is_new_container(value)
                               else self.size(value, file))
            elif name.id in self.model.scope(frame.node).parameters and statement in (None, frame.node):
                answers.append(self.size_of_parameter(frame.node, name.id, file))
        return longest(answers)

    def size_when_filled(self, function, name, file):
        """ids = []; for order in orders: ids.append(order.pk): as long as the loops that fill it."""
        answers = []
        for item in ast.walk(function):
            if not isinstance(item, ast.Name) or item.id != name.id or item.lineno > name.lineno:
                continue
            parent = self.parent(item, file)
            if isinstance(parent, ast.Subscript) and parent.value is item:   # by_key[order.pk] = ...; by_kind[order.kind]: a few kinds
                filled = isinstance(parent.ctx, ast.Store) and last_name(parent.slice) in ("pk", "id", "uuid")
            else:
                filled = isinstance(parent, ast.Attribute) and parent.attr in ADDS | {"extend", "update"}
                call = self.parent(parent, file) if filled else None
                if filled and parent.attr in ("extend", "update") and isinstance(call, ast.Call) and call.args:
                    answers.append(self.size(call.args[0], file))
            if isinstance(parent, ast.AugAssign) and parent.target is item:   # ids += [order.pk], ids |= found
                answers.append(self.size(parent.value, file))
                filled = True
            if filled:
                answers += [self.size(source, file) for _loop, _target, source in self.loops(item, file) if source is not None
                            and not any(part is name for part in ast.walk(source))]
        found = longest(answers)
        return found if isinstance(found, str) else None

    def size_of_parameter(self, function, name, file):
        """The size of the argument at some proven caller."""
        info = self.model.function_info(function, file)
        if info is None:
            return None
        found = longest([self.size(value, given) for value, given in self.arguments_of(info, name)])
        return found if isinstance(found, str) else None   # small at the callers that are known proves nothing

    def arguments_of(self, info, name):
        """[(value, file)] a parameter gets at the proven callers."""
        names, answers = [item.name for item in info.parameters], []
        if info.cls is not None and not info.is_static:
            names = names[1:]
        for site in self.model.callers(info)[:MANY_CALLERS]:
            call = site.node
            if not isinstance(call, ast.Call) or is_test_path(site.file) or name not in names:
                continue
            place = names.index(name)
            value = next((item.value for item in call.keywords if item.arg == name), None)
            if value is None and place < len(call.args) and not any(isinstance(item, ast.Starred) for item in call.args[:place + 1]):
                value = call.args[place]
            answers.append((value, site.file))
        return answers

    # ---------- has the step a set form ----------
    def queried_table(self, node, file):
        """The dotted name of the model whose rows a queryset call reads or writes."""
        kind = self.model.type_of(node.func.value, file) if isinstance(node.func, ast.Attribute) else None
        if kind is not None and kind.kind in ("queryset", "manager") and kind.params and kind.params[0] is not None:
            return kind.params[0].name
        return self.table_of_manager(node.func.value, file)

    def table_of_manager(self, node, file):
        """Order.objects.filter(...) with a manager class of another library: the rows are still orders."""
        while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in LAZY:
            node = node.func.value
        if not isinstance(node, ast.Attribute) or node.attr not in ("objects", "_default_manager", "_base_manager"):
            return None
        table = self.model.django.model(self.model.resolve(node.value, file)) if isinstance(node.value, (ast.Name, ast.Attribute)) else None
        return table.name if table is not None else None

    def is_upsert(self, node, file):
        """The lookup of a row and its create when it is missing, in the same pass: no set form keeps such a step."""
        loops, name = self.loops(node, file), node.func.attr
        if name in ("get_or_create", "update_or_create", "aget_or_create", "aupdate_or_create"):
            return True
        table = self.queried_table(node, file)
        if name in ("create", "acreate"):
            return self.is_made_when_missing(node, loops[0][0], table, file, None)
        return any(self.is_made_when_missing(item, loops[0][0], table, file, node) for item in ast.walk(loops[0][0])
                   if isinstance(item, ast.Call) and self.makes_row(item, table, file))

    def makes_row(self, call, table, file, is_in_helper=False):
        """Table.objects.create(...), parent.rows.create(...), Table(...) of the same table, or a function of the project that does it."""
        if table is None:
            return False
        if last_name(call.func) in ("create", "acreate") and isinstance(call.func, ast.Attribute) and self.queried_table(call, file) == table:
            return True
        found = self.model.resolve(call.func, file) if isinstance(call.func, (ast.Name, ast.Attribute)) else None
        if found is not None and found.kind == "class":
            return found.name == table
        return not is_in_helper and any(self.makes_row(item, table, function.file, True) for function in self.model.resolve_call(call, file) or ()
                                        for item in own_nodes(function.node) if isinstance(item, ast.Call))

    def is_made_when_missing(self, made, area, table, file, lookup):
        """The create runs only when a lookup of the same table in this pass (this very lookup when given) found nothing."""
        def is_lookup(item):
            return isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item is not made \
                and item.func.attr in LOOKUPS and (lookup is None or any(part is lookup for part in ast.walk(item))) \
                and (table is None or self.queried_table(item, file) == table)

        def asks(test):
            return any(isinstance(part, ast.Name) and part.id in names or is_lookup(part) for part in ast.walk(test))
        names = set()
        for item in ast.walk(area):
            if isinstance(item, (ast.Assign, ast.NamedExpr)) and any(is_lookup(part) for part in ast.walk(item.value)):
                targets = item.targets if isinstance(item, ast.Assign) else [item.target]
                names |= {target.id for target in targets if isinstance(target, ast.Name)}
        for parent, child in self.around(made, file):
            if isinstance(parent, (ast.If, ast.IfExp)) and child is not parent.test and asks(parent.test):
                return True
            if isinstance(parent, ast.BoolOp) and any(asks(value) for value in parent.values if value is not child):
                return True   # Tag.objects.filter(name=name).first() or Tag.objects.create(name=name)
            if isinstance(parent, ast.ExceptHandler) and any(
                    is_lookup(part) for statement in self.parent(parent, file).body for part in ast.walk(statement)):
                return True
            for block in (getattr(parent, "body", None), getattr(parent, "orelse", None)):
                if isinstance(block, list) and child in block and any(
                        self.is_found_and_left(earlier, asks, is_lookup) for earlier in block[:block.index(child)]):
                    return True
            if parent is area:
                return False
        return False

    @staticmethod
    def is_found_and_left(statement, asks, is_lookup):
        """if found: ...; continue   or   try: get(); continue except DoesNotExist: pass   before the create."""
        if isinstance(statement, ast.If):
            return asks(statement.test) and leaves_pass(statement.body)
        return isinstance(statement, ast.Try) and bool(statement.handlers) and leaves_pass(statement.body + statement.orelse) \
            and any(is_lookup(part) for inner in statement.body for part in ast.walk(inner))

    def is_own_transaction(self, node, file):
        """with transaction.atomic(): or a lock inside the loop, around the query: each pass is saved or fails alone."""
        loops = self.loops(node, file)
        for parent, child in self.around(node, file):
            if parent is loops[0][0]:
                return False
            if isinstance(parent, (ast.With, ast.AsyncWith)) and child in parent.body:
                names = {last_name(part).lower() for item in parent.items for part in ast.walk(item.context_expr)
                         if isinstance(part, (ast.Name, ast.Attribute))}
                if any(name == "atomic" or "lock" in name.split("_") for name in names):
                    return True
        return False

    def is_result_needed(self, node, file):
        """order = Order.objects.create(...) whose row the same pass uses again: its key is needed at once."""
        parent = self.parent(node, file)
        if isinstance(parent, ast.Await):
            parent = self.parent(parent, file)
        if isinstance(parent, (ast.Call, ast.keyword)):
            return not (isinstance(parent, ast.Call) and isinstance(parent.func, ast.Attribute) and parent.func.attr in ("append", "add")
                        and isinstance(parent.func.value, ast.Name))
        if isinstance(parent, ast.Attribute):
            return True
        if not isinstance(parent, (ast.Assign, ast.NamedExpr, ast.AnnAssign)):
            return False
        targets = parent.targets if isinstance(parent, ast.Assign) else [parent.target]
        names = {target.id for target in targets if isinstance(target, ast.Name)}
        for item in ast.walk(self.loops(node, file)[0][0]):
            if isinstance(item, ast.Name) and item.id in names and isinstance(item.ctx, ast.Load) and item.lineno >= node.lineno:
                use = self.parent(item, file)
                if not (isinstance(use, ast.Call) and isinstance(use.func, ast.Attribute) and use.func.attr in ("append", "add")
                        and isinstance(use.func.value, ast.Name)):
                    return True
        return False

    def runners(self, node, file):
        """Who runs the function of the node: request, task, signal, admin, command, migration, test, unknown."""
        info = self.model.enclosing_function(node, file)
        return sorted(contexts(self.model, info, file)) if info is not None else []

    # ---------- does the step cost more than the query ----------
    def is_heavy(self, node, file):
        """The pass also calls the network, a mail server, a program, a file or an image."""
        for loop, _target, _source in self.loops(node, file):
            for statement in loop.body if isinstance(loop, FOR_LOOPS + (ast.While,)) else [loop]:
                for item in ast.walk(statement):
                    if isinstance(item, ast.Call) and not self.in_handler(item, loop, file) and self.is_heavy_call(item, file, 0):
                        return True
        return False

    def is_foreign(self, node, file):
        """The pass calls a library that is neither Python's own nor the web framework: its cost is not known."""
        for loop, _target, _source in self.loops(node, file):
            for item in ast.walk(loop):
                if isinstance(item, ast.Call) and isinstance(item.func, (ast.Name, ast.Attribute)):
                    found = self.model.resolve(item.func, file)
                    if found is not None and found.external and found.name.split(".")[0] not in KNOWN_PACKAGES:
                        return True
        return False

    def in_handler(self, node, loop, file):
        for parent, _child in self.around(node, file):
            if parent is loop:
                return False
            if isinstance(parent, ast.ExceptHandler):
                return True
        return False

    def is_heavy_call(self, call, file, depth):
        name = last_name(call.func)
        if name == "open" and isinstance(call.func, ast.Name) or name.startswith(("send_", "notify_")) or name in ("delay", "apply_async"):
            return True   # a message or a task per row, often through a registry of plugins or channels nobody can follow
        if not name:
            return False
        if isinstance(call.func, ast.Attribute):
            if name in ("save", "delete", "open", "read", "chunks") and self.is_file_field(call.func.value, file):
                return True
            owner = self.model.type_of(call.func.value, file)
            if owner is not None and owner.name and is_heavy_name(owner.name + "." + name):
                return True
        found = self.model.resolve(call.func, file) if isinstance(call.func, (ast.Name, ast.Attribute)) else None
        if found is not None and found.external:
            return is_heavy_name(found.name)
        if depth > 3:
            return False
        for function in self.model.resolve_call(call, file) or ():
            if function.key not in self.heavy:
                self.heavy[function.key] = False   # a call of itself adds nothing
                self.heavy[function.key] = any(isinstance(item, ast.Call) and self.is_heavy_call(item, function.file, depth + 1)
                                               for item in ast.walk(function.node))
            if self.heavy[function.key]:
                return True
        return False

    def is_file_field(self, node, file):
        row = self.model.type_of(node.value, file) if isinstance(node, ast.Attribute) else None
        table = self.model.django.model(row) if row is not None and row.kind == "instance" else None
        field = table.fields.get(node.attr) if table is not None else None
        return field is not None and field.type in ("FileField", "ImageField")

    # ---------- a relation, a property, a write of the row of a loop ----------
    def row_table(self, name, file):
        """ModelInfo of the object a name holds; None when it is not known to be a model row."""
        kind = self.model.type_of(name, file)
        if kind is not None:
            return self.model.django.model(kind) if kind.kind == "instance" else None
        loop = self.loop_of_row(name, file)
        return self.table_of_rows(loop[2], file) if loop is not None and isinstance(loop[1], ast.Name) else None

    def table_of_rows(self, node, file):
        """order.lines.filter(...), Order.objects.filter(...) of a type the model does not know: the table by the names on the way."""
        source, is_query = self.queryset_behind(node, file), False
        while isinstance(source, ast.Call) and isinstance(source.func, ast.Attribute) and source.func.attr in LAZY - {"values", "values_list"}:
            source, is_query = self.queryset_behind(source.func.value, file), True
        if not is_query or not isinstance(source, ast.Attribute):
            return None
        name = self.table_of_manager(source, file)
        return self.model.django.model(name) if name else self.table_behind_relation(source, file)

    def table_behind_relation(self, node, file):
        """order.lines: the table of the lines. An order of an unknown type: the one relation to many rows of that name in the project."""
        owner = self.model.type_of(node.value, file)
        parent = self.model.django.model(owner) if owner is not None and owner.kind == "instance" else None
        relation = parent.relations.get(node.attr) if parent is not None else None
        targets = {relation.target} if relation is not None and relation.many else set()
        if not targets and (owner is None or parent is not None):
            if self.many_targets is None:
                self.many_targets = {}
                for table in self.model.django.models.values():
                    for name, relation in table.relations.items():
                        if relation.many:
                            self.many_targets.setdefault(name, set()).add(relation.target)
            targets = self.many_targets.get(node.attr, set())
        return self.model.django.model(next(iter(targets)) or "") if len(targets) == 1 else None

    def is_relation(self, node, file):
        """row.customer: True for a relation of the row's model, False for a field, a method or a plain attribute, None:
        the model is not known."""
        table = self.row_table(node.value, file)
        if table is None:
            return None
        if node.attr in table.relations:
            return True
        if node.attr in table.fields:
            is_column = self.is_column(table, node.attr)
            return None if is_column is None else not is_column
        if node.attr in table.cls.attributes and "GenericForeignKey" in ast.dump(table.cls.attributes[node.attr].value or ast.Pass()):
            return True
        return None   # a property may run a query itself

    def is_parent_of_rows(self, node, file):
        """for line in order.lines.all(): line.order: the manager sets the parent on each row, no query."""
        table = self.row_table(node.value, file)
        loop = self.loop_of_row(node.value, file)
        source = loop[2] if loop is not None else None
        while isinstance(source, ast.Call) and isinstance(source.func, ast.Attribute) and source.func.attr != "union":   # rows of other parents
            source = source.func.value
        if table is None or not isinstance(source, ast.Attribute):
            return False
        if any(isinstance(item, ast.Name) and item.id == node.value.id and isinstance(item.ctx, ast.Store)
               for part in getattr(loop[0], "body", []) for item in ast.walk(part)):
            return False   # line = line.next_line: another row, nobody set its parent
        parent = self.row_table(source.value, file)
        relation = parent.relations.get(source.attr) if parent is not None else None
        return relation is not None and relation.kind in ("reverse_fk", "reverse_o2o") and getattr(relation.field, "name", None) == node.attr

    def loop_of_row(self, name, file):
        return next((item for item in self.loops(name, file) if item[1] is not None and name.id in names_of(item[1])), None) \
            if isinstance(name, ast.Name) else None   # self.order.lines: no row of a loop

    def is_set_in_loop(self, node, file):
        """order.customer = customers[order.customer_id] in this function: the code fills the relation itself."""
        function = self.model.enclosing_function(node, file)
        return any(isinstance(item, ast.Attribute) and item.attr == node.attr and isinstance(item.ctx, ast.Store)
                   for item in ast.walk(function.node if function is not None else self.model.tree(file)))

    def row_read(self, node, file):
        """The facts of row.attribute in a loop over rows; None when the name is not the row of a loop."""
        node = self.own_node(node, file)
        if not isinstance(node, ast.Attribute) or not isinstance(node.value, ast.Name) or self.loop_of_row(node.value, file) is None:
            return None
        table = self.row_table(node.value, file)
        return Step(relation=self.is_relation(node, file), parent=self.is_parent_of_rows(node, file),
                    loaded=self.is_path_loaded(node.value, [node.attr], file, 0), by_hand=self.is_set_in_loop(node, file),
                    passes=self.passes(node, file), heavy=self.is_heavy(node, file), foreign=self.is_foreign(node, file),
                    contexts=self.runners(node, file), table=table.name if table is not None else None, plain=self.is_plain_method(table, node.attr))

    def is_plain_method(self, table, name):
        """True: the method or property of this model only reads its columns: {"id": str(self.pk), "name": self.name}. A method of that name
        on another model asks the database."""
        method = table.cls.find(name)[1] if table is not None else None
        if getattr(method, "node", None) is None or not isinstance(method.node, ast.FunctionDef):
            return False
        nodes = list(own_nodes(method.node))
        reads = [item.attr for item in nodes if isinstance(item, ast.Attribute)]
        return all(isinstance(item.value, ast.Name) and item.value.id == "self" for item in nodes if isinstance(item, ast.Attribute)) \
            and all(item in ("pk", "id") or item in table.fields and self.is_column(table, item) for item in reads) \
            and all(isinstance(item.func, ast.Name) and item.func.id in PLAIN_CALLS for item in nodes if isinstance(item, ast.Call))

    def has_own_logic(self, table, name):
        """save() or delete() of the model does more than write the row: an override, or a receiver that update() skips."""
        for cls in table.cls.mro:
            if hasattr(cls, "own_methods") and name in cls.own_methods:
                return True
        if name == "save" and self.has_receiver(table, name):   # queryset.delete() sends the signals of each row too
            return True
        is_library_base = any(not hasattr(cls, "own_methods") and not cls.name.startswith(("django.", "builtins.")) for cls in table.cls.mro)
        return None if table.unknown_base or is_library_base else False   # a tree model of a package moves other rows in save()

    def has_receiver(self, table, name):
        for signal in self.model.django.signals:
            if last_part(signal.signal) in ("pre_" + name, "post_" + name) and (
                    signal.sender == table.name or signal.sender is None and not self.chooses_sender(signal) and self.has_asked_names(signal, table)):
                return True
        return False

    def has_other_queries(self, node, file):
        """The pass around a write also reads or writes other rows: one set query for the write alone changes little."""
        loop = self.loops(node, file)[0][0]
        return any(isinstance(item, ast.Call) and item is not node and isinstance(item.func, ast.Attribute) and item.func.attr in RUNS
                   and not (isinstance(item.func.value, ast.Name) and ast.dump(item.func) == ast.dump(node.func)) and self.is_database(item, file)
                   for statement in getattr(loop, "body", None) or [loop] if isinstance(statement, ast.AST) for item in ast.walk(statement))

    def chooses_sender(self, signal):
        """The receiver has a sender the model cannot name, or looks at the class of the row itself: it is for a few models."""
        for node in all_nodes(self.model.tree(signal.file)):
            if isinstance(node, ast.Call) and node.lineno <= signal.line <= node.end_lineno and any(item.arg == "sender" for item in node.keywords):
                return True
        return signal.function is not None and any(
            isinstance(node, ast.Call) and last_name(node.func) in ("isinstance", "issubclass")
            or isinstance(node, ast.Compare) and any(isinstance(part, ast.Name) and part.id == "sender" for part in ast.walk(node))
            for node in ast.walk(signal.function.node))

    def has_asked_names(self, signal, table):
        """if not hasattr(instance, "slug"): return: the receiver works only for the models that have the name."""
        asked = [node.args[1].value for node in ast.walk(signal.function.node) if isinstance(node, ast.Call) and last_name(node.func) == "hasattr"
                 and len(node.args) == 2 and isinstance(node.args[1], ast.Constant)] if signal.function is not None else []
        return table.unknown_base or all(name in table.fields or name in table.cls.attributes or name in table.cls.methods for name in asked)

    def row_write(self, node, file):
        """The facts of row.save() or row.delete() in a loop."""
        node = self.own_node(node, file)
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or not self.loops(node, file):
            return None
        row = node.func.value
        table = self.row_table(row, file)
        return Step(row=isinstance(row, ast.Name) and self.loop_of_row(row, file) is not None, table=table.name if table is not None else None,
                    own_logic=self.has_own_logic(table, node.func.attr) if table is not None else None, passes=self.passes(node, file),
                    has_receiver=table is not None and self.has_receiver(table, node.func.attr), other_queries=self.has_other_queries(node, file),
                    transaction=self.is_own_transaction(node, file), heavy=self.is_heavy(node, file), foreign=self.is_foreign(node, file),
                    one_by_one=table is not None and node.func.attr in ("delete", "adelete") and self.protects_its_rows(table) and self.is_in_order(node, file), contexts=self.runners(node, file))

    @staticmethod
    def protects_its_rows(table):
        """parent = ForeignKey("self", on_delete=PROTECT): the queryset refuses to delete a parent together with its children, one by one from the deepest does it."""
        return any(relation.on_delete == "PROTECT" and relation.target in (table.name, *(item.name for item in table.parents)) for relation in table.relations.values() if relation.field is not None)

    def is_in_order(self, node, file):
        """for shelf in shelves.order_by("-depth"), reversed(shelves), rows = sorted(shelves): the loop takes the rows one after the other on purpose."""
        loops, info = self.loops(node, file), self.model.enclosing_function(node, file)
        if not loops or loops[0][2] is None:
            return False
        names = {part.id for part in ast.walk(loops[0][2]) if isinstance(part, ast.Name)}
        steps = [item for item in (own_nodes(info.node) if info is not None else ()) if isinstance(item, (ast.Assign, ast.Expr)) and item.lineno < loops[0][0].lineno]
        given = [item.value for item in steps if isinstance(item, ast.Assign) and any(isinstance(target, ast.Name) and target.id in names for target in item.targets)
                 or isinstance(item, ast.Expr) and isinstance(item.value, ast.Call) and isinstance(item.value.func, ast.Attribute) and getattr(item.value.func.value, "id", None) in names]
        return any(IN_ORDER.search(ast.unparse(item)) for item in (loops[0][2], *given))

    # ---------- the relations a serializer reads and its view loads ----------
    def class_at(self, name, file, line=None):
        """ClassInfo of the class of that name in the file (the one at the line, when the file has several)."""
        tree = self.model.tree(file)
        nodes = [node for node in class_nodes(tree) if node.name == name] if tree is not None else []
        near = [node for node in nodes if line is None or node.lineno - len(node.decorator_list) <= line <= node.end_lineno]
        return self.model.class_info((near or nodes)[0], file) if near or nodes else None

    def relation_of_path(self, table, path):
        """The last relation of lines__product from the table: True, False (a column, a property, no such name) or None."""
        if table is None:
            return None if path.split("__")[0] in self.relation_names() else False
        for index, name in enumerate(path.split("__")):
            if table is None:
                return None
            relation = table.relations.get(name)
            if relation is None:
                if name in table.fields:
                    is_column = self.is_column(table, name)
                    return False if is_column else True if is_column is False and index == path.count("__") else None
                if name in table.cls.methods:
                    return False   # a property: no queryset loads it
                child = next((self.child_tables()[item.name, name] for item in table.cls.mro if (item.name, name) in self.child_tables()), None)
                if child is None:
                    is_own = name in table.cls.attributes or any("add_to_class" in text and re.search(r"\b{}\b".format(re.escape(name)), text)
                                                                 for text in map(self.model.source, self.model.files))
                    return False if not table.unknown_base and not is_own and self.is_given_name(name) else None
                table = child
                continue
            table = self.model.django.model(relation.target) if relation.target else None
        return True

    @staticmethod
    def is_column(table, name):
        """False: content = GenericForeignKey("kind", "number"), an object of any model, a query for each row. None: a field class of
        a package, or one the project makes of it."""
        kind = table.fields[name].type
        return None if kind is None or table.fields[name].is_relation else kind != "GenericForeignKey"

    def child_tables(self):
        """{(table, name): child} of the one to one relation Django adds for class Express(Order): order.express."""
        if self.children is None:
            self.children = {}
            for table in self.model.django.models.values():
                for parent in table.parents if not table.abstract and not table.proxy else ():
                    if not parent.abstract:
                        self.children[parent.name, table.short_name.lower()] = table
        return self.children

    def is_given_name(self, name):
        """No field: the code gives rows this name itself, order.total_paid = ..., annotate(total_paid=...), to_attr="total_paid"."""
        if self.model.stores_of(name):
            return True
        given = re.compile(r"\b{0}\s*=[^=]|[\"']{0}[\"']".format(re.escape(name)))
        return any(("annotate" in text or "to_attr" in text or "setattr" in text or ".extra(" in text) and given.search(text)
                   for text in map(self.model.source, self.model.files))

    def relation_names(self):
        """The names of all relations of the project, both directions, and of the user table of Django."""
        if self.all_relations is None:
            self.all_relations = {"groups", "user_permissions", "user", "permissions", "content_type"}
            for table in self.model.django.models.values():
                self.all_relations.update(table.relations)
            self.all_relations.update(name for _table, name in self.child_tables())
        return self.all_relations

    def read_of_view(self, view_name, file, line, names, serializer=None):
        """{name: Step(relation, loaded)} of the relations a rule says the view does not load."""
        cls = self.class_at(view_name, file, line)
        view = self.model.django.view(cls) if cls is not None else None
        if view is None:
            return {}
        answer = view_loading(self.model, view, "list" if "list" in (view.actions or ()) else None)
        info = self.model.django.serializer(serializer) if serializer is not None else None
        table = self.model.django.model(info.model) if info is not None and info.model else None
        if table is None and view.model:
            table = self.model.django.model(view.model)
        growth = table_growth(self.model, table.name) if table is not None else None
        found, has_own_loader = {}, self.has_own_loader(cls)
        for name in names:
            path = self.path_behind_properties(table, name)
            found[name] = Step(relation=self.relation_of_path(table, path), loaded=answer.loads(path) if answer is not None else None,
                               some_way=has_own_loader and path.split("__")[0] in self.names_for_loaders() or answer is not None and path in answer.sometimes or self.is_set_by_fetch(table, path),
                               growth=growth.kind if growth is not None else None, view=view.kind, actions=sorted(view.actions or ()),
                               complete=answer.complete if answer is not None else None, table=table.name if table is not None else None)
        return found

    def read_of_rows(self, call, file, paths):
        """The same for the rows given to a serializer: OrderSerializer(rows, many=True)."""
        call = self.own_node(call, file)
        given = (call.args[0] if call.args else keyword_value(call, "instance")) if call is not None else None
        rows = self.model.type_of(given, file) if given is not None else None
        row = rows.params[0] if rows is not None and rows.params else None
        table = self.model.django.model(row) if row is not None and row.kind == "instance" else None
        if table is None:
            found = self.model.resolve(call.func, file) if call is not None else None
            info = self.model.django.serializer(found.name) if found is not None and found.name else None
            table = self.model.django.model(info.model) if info is not None and info.model else None
        if table is None:
            return {}
        answer, growth, found = loading(self.model, given, file), table_growth(self.model, table.name), {}
        for name in paths:
            path = self.path_behind_properties(table, name)
            found[name] = Step(relation=self.relation_of_path(table, path), loaded=answer.loads(path) if answer is not None else None,
                               some_way=answer is not None and path in answer.sometimes or self.is_set_by_fetch(table, path),
                               growth=growth.kind if growth is not None else None)
        return found

    def listed(self, view_name, file, line):
        """The facts of a list answer: does something on the way cut it into pages, how many rows are there, does the table grow."""
        cls = self.class_at(view_name, file, line)
        view = self.model.django.view(cls) if cls is not None else None
        if view is None:
            return None
        table = self.model.django.model(view.model) if view.model else None
        growth = table_growth(self.model, table.name) if table is not None else None
        method, sizes = cls.methods.get("get_queryset"), []
        if method is not None:
            sizes = [self.size(item.value, method.file) for item in own_nodes(method.node) if isinstance(item, ast.Return) and item.value is not None]
        return Step(pages=self.cuts_pages(cls), growth="grows" if table is not None and self.is_account(table) else growth.kind if growth is not None else None,
                    sizes=[named_size(size) for size in sizes], table=table.name if table is not None else None)

    def cuts_pages(self, cls):
        """True: the class or a base of the project cuts the list itself. None: a base outside the project may do it."""
        attribute = cls.attributes.get("pagination_class")
        if attribute is not None:
            return not (isinstance(attribute.value, ast.Constant) and attribute.value.value is None)
        if {"paginator", "paginate_queryset", "pagination_class"} & set(cls.methods):
            return True
        for name in ("list", "get"):
            method = cls.methods.get(name)
            if method is not None and any(isinstance(item, ast.Slice) and item.upper is not None or isinstance(item, ast.Call)
                                          and "paginat" in (last_name(item.func) or "").lower() for item in ast.walk(method.node)):
                return True
        return None if cls.unknown_base else False

    def has_own_loader(self, cls):
        """rows.polymorphic_select_related(**by_model) in a get_queryset(): a loader of the project takes names that are computed."""
        methods = [item.own_methods["get_queryset"] for item in cls.mro if "get_queryset" in (getattr(item, "own_methods", None) or {})]
        for method in methods:
            for call in own_nodes(method.node):
                name = call.func.attr if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) else ""
                is_computed = isinstance(call, ast.Call) and (any(isinstance(item, ast.Starred) for item in call.args)
                                                              or any(item.arg is None for item in call.keywords))
                if is_computed and name.endswith(("select_related", "prefetch_related")) and name not in ("select_related", "prefetch_related"):
                    return True
        return False

    def names_for_loaders(self):
        """The names in lists the project keeps for its own loaders: select_related = ["customer__city"] in the body of a view."""
        if self.kept_names is None:
            self.kept_names = set()
            for file in self.model.files:
                if "_related" in self.model.source(file) and not is_test_path(file):
                    for node in ast.walk(self.model.tree(file) or ast.Module(body=[], type_ignores=[])):
                        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and node.value is not None:
                            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                            if any((last_name(target) or "").endswith(("select_related", "prefetch_related")) for target in targets):
                                self.kept_names.update(part for item in ast.walk(node.value) if isinstance(item, ast.Constant)
                                                       and isinstance(item.value, str) for part in item.value.split("__"))
        return self.kept_names

    def is_set_by_fetch(self, table, path):
        """The queryset class of the table fills the rows itself when it reads them, and code next to the table sets this name on rows:
        for order in rows: order._last_line = lines[order.pk]."""
        *before, name = path.split("__")
        for step in before:
            relation = table.relations.get(step) if table is not None else None
            table = self.model.django.model(relation.target) if relation is not None and relation.target else None
        if table is None:
            return False
        for method, cls in self.fetch_methods(table):
            for reached in walk(self, [Reached(method, cls, False)]):
                if reached is None:
                    break
                if any(self.is_filled_row(store[0], store[-1], reached) for store in self.model.stores_of(name) if store[-1] == reached.function.file):
                    return True
        return False

    def is_filled_row(self, row, file, reached):
        """for order in self._result_cache: order.customer = ..., for order in rows of a helper; not for note in self.notes(), and not
        under a switch of the queryset: if self._with_customers."""
        if not reached.function.node.lineno <= row.lineno <= reached.function.node.end_lineno:
            return False
        for parent, _child in self.around(row, file):
            if isinstance(parent, ast.If):
                of_django = [item.value for item in ast.walk(parent.test) if isinstance(item, ast.Attribute) and item.attr in DJANGO_STATE]
                if any(last_name(item) == "self" and item not in of_django for item in ast.walk(parent.test) if isinstance(item, ast.Name)):
                    return False
        loop = next((item for item in self.loops(row, file) if item[1] is not None and row.id in names_of(item[1])), None) \
            if isinstance(row, ast.Name) else None
        if loop is None:
            return reached.is_repeated and isinstance(row, ast.Name)
        source = self.queryset_behind(loop[2], file)
        return isinstance(source, ast.Name) or last_name(source) == "_result_cache" or isinstance(source, ast.Call) and last_name(source.func) in FETCH_METHODS

    def manager_classes(self, table):
        return [cls for item in [table] + table.parents for classes in self.model.django.own_managers(item.cls).values() for cls in classes
                if getattr(cls, "file", None) is not None]

    def fetch_methods(self, table):
        """[(method, class)] that read the rows of the table in place of Django: of its managers and of the queryset classes these name
        (_queryset_class = OrderRows, return OrderRows(self.model))."""
        if table.name not in self.own_fetch:
            found = self.own_fetch[table.name] = []
            for cls in self.manager_classes(table):
                own = [item for item in getattr(cls, "mro", ()) if getattr(item, "own_methods", None) is not None]
                classes = [cls]
                for item in own:
                    for node in ast.walk(item.node):
                        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                            named = self.model.resolve(node, item.file)
                            info = self.model.class_info(named) if named is not None and named.kind == "class" else None
                            if info is not None and getattr(info, "methods", None) is not None:
                                classes.append(info)
                for item in classes:
                    found += [(item.methods[name], item) for name in sorted(FETCH_METHODS) if getattr(item.methods.get(name), "node", None) is not None]
            if found:   # get_queryset() of the manager gives the queryset the functions its fetch runs: .transform(Order.fill)
                found += [(cls.methods["get_queryset"], cls) for cls in self.manager_classes(table) if getattr(cls.methods.get("get_queryset"), "node", None) is not None]
        return self.own_fetch[table.name]

    def path_behind_properties(self, table, path):
        """latest -> _latest for a property of the model that only returns self._latest."""
        parts = []
        for name in path.split("__") if not path.startswith("_") else [path]:
            if table is not None and name not in table.relations and name not in table.fields and name in table.cls.methods:
                body = [item for item in table.cls.methods[name].node.body
                        if not (isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant))]
                value = body[0].value if len(body) == 1 and isinstance(body[0], ast.Return) else None
                if isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name) and value.value.id == "self":
                    name = value.attr
            parts.append(name)
            relation = table.relations.get(name) if table is not None else None
            table = self.model.django.model(relation.target) if relation is not None and relation.target else None
        return "__".join(parts)

    # ---------- a query in a method of a serializer or of an admin column ----------
    def list_uses(self, cls, prefix="", depth=0, function=None):
        """([(many, Loading, path of the serialized row below the rows of the use)], complete) of a serializer class, its
        subclasses and the serializers that have it as a field. function: only of the classes that run this method of the class."""
        found, complete = [], depth < 5
        for item in [cls] + (self.model.subclasses(cls) if depth < 5 else []):
            answer = serializer_uses(self.model, item) if depth < 5 else None
            if answer is None:
                complete = False
                continue
            complete = complete and answer.complete
            for use in answer.uses:
                if function is not None and use.serializer is not None and runs_method(self.model, self.model.class_info(use.serializer) or item, function) is False:
                    continue
                if use.how != "nested":
                    found.append((use.many, use.loading, prefix))
                    continue
                source = keyword_text(use.node, "source") or use.field or "?"
                above, whole = self.list_uses(use.parent, source.replace(".", "__") + "__" + prefix, depth + 1)
                found += [(True if use.many else many, answer, path) for many, answer, path in above]
                complete = complete and whole
        return found, complete

    def is_row_method(self, cls, name, seen=()):
        """Runs for every row: to_representation(), the method of a SerializerMethodField, what these call. False: a helper of create(),
        of validation, of the caller. None: a field class or a mixin may call it by its name."""
        if name == "to_representation":
            return True
        if name in WRITE_METHODS:
            return False   # data.update(...) in another method is not a call of it
        family = [cls] + list(self.model.subclasses(cls))
        if not self.model.is_subclass(cls, SERIALIZER) or any(item.unknown_base for item in family):
            return None
        for item in family:
            for attribute in item.attributes.values():
                call = attribute.value if isinstance(attribute.value, ast.Call) else None
                if call is None:
                    continue
                named = {part.value for part in call.args + [keyword.value for keyword in call.keywords] if isinstance(part, ast.Constant)}
                if name in named or name == "get_" + attribute.name:
                    return True
            for method in item.methods.values():
                body = getattr(method, "node", None)
                if body is None or method.name == name or not any(isinstance(part, ast.Attribute) and part.attr == name for part in ast.walk(body)):
                    continue
                if method.name in seen or self.is_row_method(cls, method.name, (*seen, name)) is not False:
                    return True
            if any("MethodField" in ast.dump(method.node) for method in item.methods.values() if getattr(method, "node", None) is not None):
                return None   # self.fields["total"] = SerializerMethodField() in __init__
        return False

    def is_reached_by_list(self, node, function, file):
        """False: only an answer with one object comes here, if view.action == "retrieve": ..., if view.action == "list": return None."""
        child = node
        while child is not function:
            parent = self.parent(child, file)
            if parent is None:
                return True
            if isinstance(parent, (ast.If, ast.IfExp)) and child is not parent.test:
                holds = holds_for_list(parent.test)
                is_body = child in parent.body if isinstance(parent, ast.If) else child is parent.body
                if holds is not None and holds is not is_body:
                    return False
            block = next((part for part in (getattr(parent, name, None) for name in ("body", "orelse", "finalbody")) if isinstance(part, list) and child in part), [])
            for earlier in block[:block.index(child)] if block else ():
                if isinstance(earlier, ast.If) and holds_for_list(earlier.test) and isinstance(earlier.body[-1], (ast.Return, ast.Raise)):
                    return False
            child = parent
        return True

    def serialized(self, node, file):
        """The facts of a query in a serializer method: does a view answer with a list of such rows, is the relation loaded."""
        node = self.own_node(node, file)
        function = self.model.enclosing_function(node, file) if node is not None else None
        while function is not None and function.cls is None and function.outer is not None:
            function = function.outer
        if function is None or function.cls is None:
            return None
        self.returned_is_read = True
        runs = self.runs(node, file)
        self.returned_is_read = False
        admin = self.model.is_subclass(function.cls, "django.contrib.admin.ModelAdmin")
        if admin:
            columns = function.cls.attributes.get("list_display")
            shown = columns.value if columns is not None else None
            names = {item.value for item in ast.walk(shown) if isinstance(item, ast.Constant)} if shown is not None else set()
            return Step(kind="admin", many=function.name in names or None, runs=runs, loaded=None, heavy=False, upsert=False, growth=None)
        uses, complete = self.list_uses(function.cls, function=function)
        many = True if any(item[0] for item in uses) else False if uses and complete and all(item[0] is False for item in uses) else None
        receiver = node.func.value
        if isinstance(receiver, ast.Call) and last_name(receiver.func) == "all" and isinstance(receiver.func, ast.Attribute):
            receiver = receiver.func.value
        path, row = attribute_path(receiver)
        loaded = None
        if path and row is not None and node.func.attr in CACHED_READS:
            answers = [answer.loads(prefix + "__".join(path)) if answer is not None else None for many_rows, answer, prefix in uses if many_rows]
            loaded = True if answers and all(answers) and complete else False if False in answers else None
        info = self.model.django.serializer(function.cls)
        growth = table_growth(self.model, info.model) if info is not None and info.model else None
        if self.is_row_method(function.cls, function.name) is False or not self.is_reached_by_list(node, function.node, file):
            many = False
        return Step(kind="serializer", many=many, complete=complete, runs=runs, loaded=loaded, uses=len(uses),
                    growth=growth.kind if growth is not None else None)

    # ---------- rows that Python counts or sums ----------
    def rows_of(self, node, file):
        """The facts of the rows in len(rows) and sum(row.total for row in rows); None when the model does not have the node."""
        given = node = self.own_node(node, file)
        if node is None:
            return None
        for _ in range(4):   # prices = [row.price for row in rows]; min(prices): the rows
            value = self.assigned_value(node, file) if isinstance(node, ast.Name) else node
            if isinstance(value, (ast.ListComp, ast.GeneratorExp, ast.SetComp)):
                node = value.generators[0].iter
            elif isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id in PASS_ON and value.args:
                node = value.args[0]
            else:
                break
        inner, loaded = self.queryset_behind(node, file), None
        kind = self.model.type_of(inner, file) or self.model.type_of(node, file)
        path, row = attribute_path(inner)
        if path and row is not None and not (path[0] == "objects" or path[-1] == "objects"):
            loaded = self.is_path_loaded(row, path, file, 0)
            if loaded is None and not self.is_loaded_somewhere("", path[-1]):
                loaded = False   # sum(line.total for line in self.lines.all()), and no code of the project loads "lines"
        is_plain = kind is not None and kind.kind not in ("queryset", "manager", "external") and (
            kind.kind != "instance" or (kind.name or "").split(".")[0] in ("builtins", "typing", "collections"))
        is_query = kind is not None and kind.kind in ("queryset", "manager")
        return Step(database=True if is_query else False if is_plain else self.is_manager_name(inner) or None, loaded=loaded,
                    used=longest_use(self.is_used_again(given, file), self.is_used_again(node, file)), passes=named_size(self.size(node, file)),
                    contexts=self.runners(node, file), kind=kind.kind if kind is not None else None, of_row=bool(path) and row is not None)

    def is_used_again(self, node, file):
        """True: another place of the function walks the same rows, so they are loaded anyway. None: another place gets them and
        may walk them. False: only counted and summed here."""
        function = self.model.enclosing_function(node, file)
        if not isinstance(node, ast.Name) or function is None:
            return False
        answers = [False]
        for item in ast.walk(function.node):
            if not isinstance(item, ast.Name) or item.id != node.id or item is node or not isinstance(item.ctx, ast.Load):
                continue
            parent = self.parent(item, file)
            if isinstance(parent, FOR_LOOPS + (ast.comprehension,)) and parent.iter is item:
                whole = self.parent(parent, file) if isinstance(parent, ast.comprehension) else None
                call = self.parent(whole, file) if whole is not None else None
                answers.append(not (isinstance(call, ast.Call) and last_name(call.func) in COUNTS))   # a second sum() needs no rows either
            elif isinstance(parent, ast.Call) and item in parent.args and last_name(parent.func) not in COUNTS | {"bool"}:
                answers.append(True if isinstance(parent.func, ast.Name) and parent.func.id in PASS_ON else None)
            elif isinstance(parent, (ast.Return, ast.Dict, ast.keyword, ast.List, ast.Tuple, ast.Subscript, ast.Starred)):
                answers.append(None)
        return longest_use(*answers)

    # ---------- a count that asks for zero ----------
    def counted(self, node, file):
        """The facts of orders.count() == 0: how many rows can match, does the place run once per row, are the rows read anyway."""
        rows, function = node.func.value, self.model.enclosing_function(node, file)
        size, around = self.size(rows, file), self.size_around_calls(node, file)
        served = self.serialized(node, file)
        ways = contexts(self.model, function, file) if function is not None else set()
        is_by_hand = function is None or COMMANDS in "/" + file or bool(ways) and ways <= RARE
        return Step(size=named_size(size), per_row=self.passes(node, file) in WALKED or around in WALKED or served is not None and served.many is True,
                    once=is_by_hand, read=self.is_read_too(node, file),
                    in_assert=any(isinstance(parent, ast.Assert) for parent, _child in self.around(node, file)),
                    exists=not self.has_distinct_columns(rows, file))

    def is_read_too(self, node, file):
        """The function walks the counted rows or hands them on: the rows are loaded either way."""
        function, given = self.model.enclosing_function(node, file), ast.dump(self.queryset_behind(node.func.value, file))
        body, names = list(own_nodes(function.node)) if function is not None else [], texts_of(node.func.value)
        stores = [item.lineno for item in body if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store) and item.id in names and item.lineno > node.lineno]
        for item in body:
            if getattr(item, "lineno", getattr(getattr(item, "iter", None), "lineno", 0)) > min(stores, default=1 << 30):
                continue   # rows = rows.filter(...) after the count: other rows
            values = [item.iter] if isinstance(item, FOR_LOOPS + (ast.comprehension,)) else item.args if isinstance(item, ast.Call) else ()
            if isinstance(item, ast.Call) and last_name(item.func) in ("bool", "Exists", "type", "isinstance", "hasattr", "id"):
                continue   # no row is read
            if any(isinstance(value, (ast.Name, ast.Attribute, ast.Call)) and ast.dump(self.queryset_behind(value, file)) == given for value in values):
                return True
        return False

    def has_distinct_columns(self, rows, file):
        """distinct("customer"): exists() of such a queryset is an error of the database, count() is not."""
        for _ in range(12):
            rows = self.queryset_behind(rows, file)
            if isinstance(rows, ast.Call) and isinstance(rows.func, ast.Attribute):
                if rows.func.attr == "distinct" and rows.args:
                    return True
                rows = rows.func.value
        return False

    # ---------- a filter by a column without an index ----------
    def filtered(self, node, file):
        """The facts of Order.objects.filter(total=0): does the table grow, who runs the query, how the columns narrow it."""
        node = self.own_node(node, file)
        if node is None or not isinstance(node.func, ast.Attribute):
            return None
        table = self.model.django.model(self.queried_table(node, file) or "")
        if table is None:
            return None
        growth, columns, call = table_growth(self.model, table.name), {}, node
        while isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute):
            if call.func.attr in ("filter", "get", "aget", "exclude"):
                lookups = [item for part in call.args for item in ast.walk(part) if isinstance(item, ast.keyword)] + call.keywords
                for item in lookups:
                    if item.arg:
                        kind, index, lookup = self.column(table, item.arg)
                        is_empty = isinstance(item.value, ast.Constant) and item.value.value in (None, "")   # wiped_at=None: most rows
                        columns[item.arg] = kind, index, "isnull" if is_empty else lookup, call.func.attr == "exclude"
            call = call.func.value
        grows = "grows" if self.is_account(table) else growth.kind if growth is not None else None
        return Step(table=table.name, growth=grows, contexts=self.runners(node, file), columns=columns,
                    looped=bool(self.loops(node, file)))

    def is_account(self, table):
        """The table of the users: it grows wherever its rows are made."""
        return any(getattr(cls, "name", "") in ACCOUNT_CLASSES for cls in table.cls.mro)

    def column(self, table, lookup):
        """(field type, "unique" | "index" | "key" | None, lookup word) of customer__email__in, through the relations."""
        parts = lookup.split("__")
        for position, name in enumerate(parts):
            if name == "pk":
                return "AutoField", "unique", "__".join(parts[position + 1:])
            relation, field = table.relations.get(name), table.fields.get(name) or table.fields.get(name.removesuffix("_id"))
            rest = parts[position + 1:]
            target = self.model.django.model(relation.target) if relation is not None and relation.target else None
            if target is not None and rest and (rest[0] == "pk" or rest[0] in target.fields or rest[0] in target.relations):
                table = target
                continue
            if relation is not None:
                return relation.kind, "key", "__".join(rest)
            if field is None:
                break
            kind = "unique" if field.unique or field.primary_key else "index" if field.db_index else None
            is_yes_no = name.startswith(("is_", "has_"))   # is_deleted = IntegerField(): a yes or a no as well
            return "choices" if field.choices or is_yes_no else field.type, kind, "__".join(rest)
        return None, None, ""

    # ---------- all facts of one call ----------
    def is_shortcut(self, node, file):
        found = self.model.resolve(node.func, file) if last_name(node.func) == "get_object_or_404" else None
        return found is not None and found.name.startswith("django.shortcuts.")

    def asks_for_one(self, node, file):
        """A call that runs one query and gives one answer: order.lines.latest(), get_object_or_404(Order, pk=key)."""
        node = self.own_node(node, file)
        if not isinstance(node, ast.Call) or self.is_shortcut(node, file):
            return node is not None and isinstance(node, ast.Call)
        if not isinstance(node.func, ast.Attribute) or node.func.attr not in ASKS_ONE:
            return False
        return self.is_query(node.func.value, file)

    def step(self, node, file):
        """None when the node is no method call in a loop."""
        node = self.own_node(node, file)
        if not isinstance(node, ast.Call) or not self.loops(node, file):
            return None
        if self.is_shortcut(node, file):
            return Step(runs=True, database=True, loaded=False, of_row=False, own_logic=False, passes=self.passes(node, file), upsert=False,
                        transaction=self.is_own_transaction(node, file), needed=False, heavy=self.is_heavy(node, file),
                        foreign=self.is_foreign(node, file), contexts=self.runners(node, file), table=None)
        if not isinstance(node.func, ast.Attribute):
            return None
        table = self.queried_table(node, file)
        written = self.model.django.model(table) if table and node.func.attr in ("create", "acreate") else None
        return Step(runs=self.runs(node, file), database=self.is_database(node, file), loaded=self.loaded(node, file),
                    of_row=self.is_relation_of_row(node, file), own_logic=written is not None and self.has_own_logic(written, "save"),
                    passes=self.passes(node, file), upsert=self.is_upsert(node, file), transaction=self.is_own_transaction(node, file),
                    needed=node.func.attr in ("create", "acreate") and self.is_result_needed(node, file),
                    heavy=self.is_heavy(node, file), foreign=self.is_foreign(node, file),
                    contexts=self.runners(node, file), table=table)


def is_heavy_name(name):
    return name.startswith(HEAVY_PREFIXES) and name not in LIGHT_NAMES and "exceptions" not in name


def last_part(name):
    return (name or "").rsplit(".", 1)[-1]


def last_name(node):
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def keyword_text(call, name):
    """The text of a keyword of a call, "" when it has none."""
    return next((item.value.value for item in call.keywords if item.arg == name and isinstance(item.value, ast.Constant)
                 and isinstance(item.value.value, str)), "") if isinstance(call, ast.Call) else ""


def names_of(target):
    return {item.id for item in ast.walk(target) if isinstance(item, ast.Name)}


def texts_of(node):
    """The names and dotted names in an expression: orders and page.orders in [page.orders[0], orders]."""
    return {ast.unparse(item) for item in ast.walk(node) if isinstance(item, (ast.Name, ast.Attribute)) and ast.unparse(item) != "self"}


def attribute_path(node):
    """order.customer.orders: (["customer", "orders"], the name node order); the name is None for another start."""
    path = []
    while isinstance(node, ast.Attribute):
        path.insert(0, node.attr)
        node = node.value
    return path, node if isinstance(node, ast.Name) else None


def longest(sizes):
    """The size of the longest one; a number only when every size is a number."""
    for size in ("grows", "rows", "parent", "input", "values"):
        if size in sizes:
            return size
    return max(sizes) if sizes and all(isinstance(item, int) for item in sizes) else None


def is_unpacked(statement):
    targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
    return any(isinstance(target, (ast.Tuple, ast.List)) for target in targets)


def is_new_container(value):
    """[], {}, set(), defaultdict(list): the code fills it below."""
    if isinstance(value, (ast.List, ast.Set, ast.Dict)):
        return not (value.keys if isinstance(value, ast.Dict) else value.elts)
    return isinstance(value, ast.Call) and last_name(value.func) in ("list", "dict", "set", "defaultdict", "OrderedDict", "Counter", "deque") \
        and not any(not isinstance(item, (ast.Name, ast.Lambda)) for item in value.args)


def holds_for_list(test):
    """The answer of a test in the list action of a view: view.action != "retrieve" True, self.context["view"].detail False, else None."""
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        inner = holds_for_list(test.operand)
        return None if inner is None else not inner
    if isinstance(test, ast.BoolOp):
        answers = [holds_for_list(item) for item in test.values]
        decides = isinstance(test.op, ast.Or)
        return decides if decides in answers else None if None in answers else not decides
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and list_value(test.left) is not None:
        right, value, operator = test.comparators[0], list_value(test.left), test.ops[0]
        if isinstance(operator, (ast.Eq, ast.NotEq)) and isinstance(right, ast.Constant):
            return (right.value == value) is isinstance(operator, ast.Eq)
        if isinstance(operator, (ast.In, ast.NotIn)) and last_name(right) == "SAFE_METHODS":
            return isinstance(operator, ast.In)
        if isinstance(operator, (ast.In, ast.NotIn)) and isinstance(right, (ast.Tuple, ast.List, ast.Set)) \
                and all(isinstance(item, ast.Constant) for item in right.elts):
            return (value in [item.value for item in right.elts]) is isinstance(operator, ast.In)
    if isinstance(test, ast.Name) and test.id == "view":
        return True
    return False if isinstance(test, ast.Attribute) and test.attr == "detail" and last_name(test.value) == "view" else None


def list_value(node):
    """What the expression is while a view answers with a list: "list" for self.action, "GET" for request.method, else None."""
    if reads_action(node):
        return "list"
    return "GET" if isinstance(node, ast.Attribute) and node.attr == "method" and last_name(node.value) == "request" else None


def attribute_of(node, name):
    """order.customer, getattr(order, "customer", None): the attribute read of that name, else None."""
    if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and isinstance(node.value, ast.Name) and node.value.id == name:
        return node.attr
    if isinstance(node, ast.Call) and last_name(node.func) == "getattr" and len(node.args) > 1 and isinstance(node.args[0], ast.Name) \
            and node.args[0].id == name and isinstance(node.args[1], ast.Constant):
        return node.args[1].value
    return None


def is_comma(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.strip() == ","


def reads_action(node):
    """view.action, getattr(view, "action", None)"""
    if isinstance(node, ast.Call) and last_name(node.func) == "getattr" and len(node.args) > 1:
        return isinstance(node.args[1], ast.Constant) and node.args[1].value == "action"
    return isinstance(node, ast.Attribute) and node.attr == "action"


def longest_use(*answers):
    return True if True in answers else None if None in answers else False


def named_size(size):
    """"small" for a small number of rows, None for another number (not proven to grow), else the size itself."""
    return size if isinstance(size, str) else "small" if size is not None and size <= 2 * SMALL else None


def is_test_path(path):
    """The test files the model knows, and tests_mail.py next to the code."""
    return model_test_path(path) or path.rpartition("/")[2].startswith("tests_")


def leaves_pass(body):
    return bool(body) and isinstance(body[-1], (ast.Continue, ast.Return, ast.Raise, ast.Break))
