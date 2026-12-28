"""many_rows.py - do the rows a place goes over become many while the program is in use, followed back to the query that gives them.

ManyRows(facts).rows(source, file) -> RowsFound(kind, table, why): MANY_ROWS: some way to the place gives the rows of a table that visitors fill, and
nothing on that way leaves a few of them; HANDFUL: every way gives a handful: one parent, chosen rows, a list kept by hand, a small slice;
ROWS_NOT_KNOWN: the code does not tell. A page of a long table counts as many: 50 or 100 rows. QueryFacts.size answers by the type
of the rows; this module asks what the queries on the way leave of the table."""
import ast
import collections
import re

from raccode.model.growth import table_growth
from raccode.model.reach import contexts
from raccode.rules.query_certain import chain_of, is_manager, takes_one_row
from raccode.rules.query_facts import ADDS, COMPREHENSIONS, PASS_ON, RARE, is_new_container, is_test_path, is_unpacked, last_name
from raccode.rules.query_size import MADE_BY, TEXTS, WORDS, can_be_many, chooses_few, is_tenant, narrows, nodes_of_every_answer
from raccode.syntax import own_nodes

MANY_ROWS, HANDFUL, ROWS_NOT_KNOWN = "many", "few", "open"
WAITING = "the waiting part"   # RowsFound.why of MANY_ROWS that a state or a time leaves of a table
MAX_WAY_BACK = 25   # names, calls and functions on the way from a place to its query
MAX_CALLERS = 12
HANDS_ROWS_ON = {"filter_queryset", "paginate_queryset", "tqdm", "track", "aiter", "sync_to_async", "chain", "from_iterable", "islice", "batched"}
PARTS = ("batch", "chunk", "grouper", "paginat")   # a function of such a name gives the rows in portions
PEOPLE = {"user", "customer", "client", "person", "member", "subscriber", "visitor", "guest", "patient", "student", "applicant", "contact", "profile"}
OWNERS = {"user", "owner", "profile", "customer", "member"}   # a relation of these names: the object is the private thing of one person
STAFF_WORDS = {"staff", "admin", "administrator", "moderator", "operator", "employee", "coordinator", "manager"}   # the few people who run the place
WORKS_AT = STAFF_WORDS | {"assigned", "assignee", "responsible", "officer", "technician", "handler", "reviewer", "approver", "supervisor", "agent"}
ASKER = re.compile(r"(?:(?:(?:self|cls|view|info|context)\.)*_?request|.*\[['\"]request['\"]\]|info\.context)\.user(?:\.\w+)?|(?:.*\.)?current_user(?:\.\w+)?")   # the whole expression
MAKES = {"create", "acreate", "get_or_create", "aget_or_create", "update_or_create", "aupdate_or_create", "save", "asave"}
DONE = {"done", "sent", "processed", "completed", "complete", "finished", "handled", "paid", "read", "closed", "resolved", "notified", "synced", "delivered"}
OF_DICT = {"items", "keys", "values", "copy"}


RowsFound = collections.namedtuple("RowsFound", "kind table why parent", defaults=(None,))   # kind: MANY_ROWS, HANDFUL or ROWS_NOT_KNOWN; table, parent: ModelInfo or None; why: the step that decided


def together(answers):
    """Several ways lead here: one of them with many rows is enough, a handful needs all of them."""
    answers = [item for item in answers if item is not None]
    whole = next((item for item in answers if item.kind == MANY_ROWS and item.why != WAITING), None)
    if whole is not None:
        return whole
    for kind in (MANY_ROWS, ROWS_NOT_KNOWN, HANDFUL):
        found = next((item for item in answers if item.kind == kind), None)
        if found is not None:
            return found
    return RowsFound(ROWS_NOT_KNOWN, None, "nothing seen")


def names_a_person(name):
    """"shop.models.Customer", "users.UserProfile": a table of people, also without an account or in a library."""
    words = WORDS.findall(name.rpartition(".")[2])
    return bool(words) and words[-1].lower() in PEOPLE and not is_of_staff(name)


def is_for_the_work(name):
    """drone.assigned_officer: the person looks after the row, nobody adds a row of his own with it."""
    return any(word in WORKS_AT for word in name.lower().split("_"))


def names_given_to_asker(functions, table):
    """Vote.objects.create(user=request.user), serializer.save(user=self.request.user), vote.user = user after user = request.user: {"user"}."""
    found = set()
    for function in functions:
        nodes = list(own_nodes(function))
        given = collections.defaultdict(list)
        for item in nodes:
            for target in item.targets if isinstance(item, ast.Assign) else ():
                if isinstance(target, ast.Name):
                    given[target.id].append(item.value)
        askers = {name for name, values in given.items() if all(is_asker(value, ()) for value in values)}
        others = {name for name, values in given.items() if any(isinstance(value, ast.Call) and makes_another(value, table) for value in values)}   # entry = Log(...)
        found |= {keyword.arg for item in nodes if isinstance(item, ast.Call) and (last_name(item.func) in MAKES or last_name(item.func) == short_name(table)) and not makes_another(item, table)
                  for keyword in item.keywords if keyword.arg and is_asker(keyword.value, askers)}
        found |= {target.attr for item in nodes if isinstance(item, ast.Assign) and is_asker(item.value, askers) for target in item.targets
                  if isinstance(target, ast.Attribute) and not (isinstance(target.value, ast.Name) and target.value.id in others)}
    return {name if name in table.relations else name.removesuffix("_id") for name in found} & set(table.relations)


def short_name(table):
    return table.name.rpartition(".")[2]


def makes_another(call, table):
    """Log.objects.create(...), models.Log(...) next to the creation of a vote."""
    names = [word for word in ast.unparse(call.func).split(".") if word[:1].isupper()]
    return bool(names) and short_name(table) not in names and not names[-1].endswith(("Form", "Serializer"))


def is_asker(value, names):
    if isinstance(value, ast.Name) and value.id in names:
        return True
    return isinstance(value, (ast.Name, ast.Attribute)) and ASKER.fullmatch(ast.unparse(value)) is not None


def is_of_staff(name):
    """StaffAccount, ModeratorProfile."""
    return any(word.lower() in STAFF_WORDS for word in WORDS.findall(name.rpartition(".")[2]))


def asks_for_a_role(steps):
    """filter(role__name="host"): the few people of an event who have that role."""
    return any("__" in (item.arg or "") and isinstance(item.value, ast.Constant) and isinstance(item.value.value, str)
               for call in steps if isinstance(call, ast.Call) and last_name(call.func) == "filter" for item in call.keywords)


def asks_for_one_moment(table, steps):
    """filter(date=today), filter(start=now + notice): the rows of one day or of one minute."""
    return any(item.arg in table.fields and table.fields[item.arg].type in ("DateField", "DateTimeField")
               or (item.arg or "").endswith("__date") for call in steps if isinstance(call, ast.Call) and last_name(call.func) == "filter" for item in call.keywords
               if not isinstance(item.value, ast.Constant))


def conditions(steps):
    """Keywords that every row of the list meets: of filter() and of a Q in it, not of ~Q, Q | Q, or of the filter inside annotate() and Prefetch()."""
    calls = [item for item in steps if isinstance(item, ast.Call)]
    inside = {id(node) for call in calls for part in [*call.args, *call.keywords] for node in ast.walk(part)}
    found = []
    for call in calls:
        if last_name(call.func) != "filter" or id(call) in inside:
            continue
        found += call.keywords
        parts = list(call.args)
        while parts:
            part = parts.pop()
            if isinstance(part, ast.BinOp) and isinstance(part.op, ast.BitAnd):
                parts += [part.left, part.right]
            elif isinstance(part, ast.Call) and last_name(part.func) == "Q":
                found += part.keywords
                parts += part.args
    return found


def is_waiting_part(table, steps):
    """filter(state="ask"), filter(sent=False), filter(due__lte=now + day): what waits or is open at this moment. The table grows, this part of it does not."""
    for item in conditions(steps):
        name, _sep, lookup = (item.arg or "").partition("__")
        field, value = table.fields.get(name), item.value.value if isinstance(item.value, ast.Constant) else None
        if field is None:
            continue
        is_state = bool(field.choices) or field.type in TEXTS and (isinstance(value, str) or isinstance(item.value, ast.Attribute) or lookup == "in")
        if is_state and lookup in ("", "exact", "in"):
            return True
        if (value is False and lookup == "" or value is True and lookup == "isnull") and not DONE.isdisjoint(name.split("_")):
            return True
        if field.type in ("DateField", "DateTimeField") and lookup.rpartition("__")[2] in ("lt", "lte", "gt", "gte", "range"):
            return True
    return False


def returned_values(function):
    """What the function gives back in every call: rows = self.filter(page=page); return rows."""
    return values_behind([item.value for item in nodes_of_every_answer(function) if isinstance(item, ast.Return) and item.value is not None], function)


def values_behind(values, function):
    """The values, and what the names their chains start with were given: rows.order_by("id") after rows = Order.objects.filter(...). Not under a
    condition the request sets: if who: rows = rows.filter(customer=who)."""
    found, names, given = list(values), set(), [item for item in nodes_of_every_answer(function) if isinstance(item, ast.Assign)]
    for value in found:   # grows while it is walked
        root = value
        while isinstance(root, (ast.Call, ast.Attribute, ast.Subscript)):
            root = root.func if isinstance(root, ast.Call) else root.value
        if isinstance(root, ast.Name) and root.id not in names:
            names.add(root.id)
            found += [item.value for item in given if any(isinstance(target, ast.Name) and target.id == root.id for target in item.targets)]
    return found


class ManyRows:
    def __init__(self, facts):
        self.facts, self.kept, self.way, self.added = facts, {}, [], {}

    # ---------- the rows of one expression ----------
    def rows(self, source, file):
        if source is None:
            return RowsFound(ROWS_NOT_KNOWN, None, "while")
        if id(source) not in self.kept:
            self.kept[id(source)] = RowsFound(ROWS_NOT_KNOWN, None, "the name leads back to itself")
            self.way.append(source)
            answer = self.read(source, file) if len(self.way) < MAX_WAY_BACK else RowsFound(ROWS_NOT_KNOWN, None, "a long way")
            self.way.pop()
            self.kept[id(source)] = answer
        return self.kept[id(source)]

    def read(self, source, file):
        size = self.facts.size(source, file)
        if isinstance(size, int):
            return RowsFound(HANDFUL, None, "at most {}".format(size))
        if size == "values":
            return RowsFound(ROWS_NOT_KNOWN, None, "different values of a column")
        start, steps = chain_of(self.facts, source, file)
        if start is None:
            start, steps = source, []
        if isinstance(start, ast.Attribute) and self.is_root(start, file):
            return self.of_query(start, steps, file)
        if steps:
            table = self.table(source, file) or self.table(start, file)
            if table is not None and not self.parents_asked(table, steps) and (chooses_few(self.facts, table, steps) or takes_one_row(steps, table)):
                return RowsFound(HANDFUL, table, "chosen rows")
            before = self.behind(start, file) if start is not source else RowsFound(ROWS_NOT_KNOWN, table, "steps of an unknown start")
            if before.kind == MANY_ROWS and (table is None or narrows(self.facts, table, steps)):
                return RowsFound(ROWS_NOT_KNOWN, before.table, "a filter on the way")
            if before.kind == MANY_ROWS and table is not None and is_waiting_part(table, steps):
                return before._replace(why=WAITING)
            return before
        return self.behind(start, file)

    def is_root(self, node, file):
        """Order.objects or customer.orders: a manager, not an attribute that keeps rows."""
        rows = self.facts.model.type_of(node, file)
        return node.attr in ("objects", "_default_manager", "_base_manager") or rows is not None and rows.kind == "manager" \
            or self.facts.table_behind_relation(node, file) is not None

    def table(self, node, file):
        rows = self.facts.model.type_of(node, file) if node is not None else None
        row = rows.params[0] if rows is not None and rows.params else None
        return self.facts.model.django.model(row) if row is not None and row.kind == "instance" else None

    def of_query(self, start, steps, file):
        """Order.objects.filter(...), customer.orders.filter(...)"""
        facts = self.facts
        table = self.table(start, file) or facts.model.django.model(facts.table_of_manager(start, file) or "") or facts.table_behind_relation(start, file)
        if table is None:
            return RowsFound(ROWS_NOT_KNOWN, None, "the table is not known")
        many = can_be_many(facts, table)
        if many is False:
            return RowsFound(HANDFUL, table, "a list kept by hand")
        if not is_manager(facts, start, file, table):
            owner = facts.model.type_of(start.value, file)
            parent = facts.model.django.model(owner) if owner is not None and owner.kind == "instance" else None
            if parent is None or not is_tenant(facts, parent):
                return self.of_parent(table, parent, steps, None)
        if takes_one_row(steps, table):
            return RowsFound(HANDFUL, table, "chosen rows")
        relations = self.parents_asked(table, steps)
        if relations:
            return self.of_parent(table, facts.model.django.model(relations[0].target) if relations[0].target else None, steps, relations[0])
        if chooses_few(facts, table, steps):
            return RowsFound(HANDFUL, table, "chosen rows")
        if narrows(facts, table, steps) or asks_for_one_moment(table, steps):
            return RowsFound(ROWS_NOT_KNOWN, table, "a filter that is not understood")
        return RowsFound(MANY_ROWS, table, WAITING if is_waiting_part(table, steps) else "the whole table") if many else RowsFound(ROWS_NOT_KNOWN, table, "no sign that the table grows")

    def parents_asked(self, table, steps):
        """The relations of filter(topic=topic, author=author): foreign keys that are asked for one value; an organisation leaves many rows."""
        found = []
        for call in steps:
            for item in call.keywords if isinstance(call, ast.Call) and last_name(call.func) in ("filter", "Q") else ():
                name = (item.arg or "").removesuffix("__exact").removesuffix("__pk").removesuffix("__id")
                relation = table.relations.get(name) or table.relations.get(name.removesuffix("_id"))
                target = self.facts.model.django.model(relation.target) if relation is not None and relation.target else None
                if relation is not None and relation.kind in ("fk", "o2o") and not (target is not None and is_tenant(self.facts, target)):
                    found.append(relation)
        return found

    def of_parent(self, table, parent, steps, relation):
        """The rows of one object: a crowd when each person can add one (votes of a poll, members of a group, posts of a topic), else a handful."""
        others = [item for item in self.parents_asked(table, steps) if item is not relation]
        is_crowd = not others and not asks_for_a_role(steps) and not asks_for_one_moment(table, steps) and self.is_crowd(table, parent, relation)
        return RowsFound(ROWS_NOT_KNOWN, table, "a crowd", parent) if is_crowd else RowsFound(HANDFUL, table, "rows of one object", parent)

    def adds_own_row(self, table):
        """The relations a visitor fills with himself: Vote.objects.create(poll=poll, user=request.user), serializer.save(user=self.request.user). The rows
        of one object grow with the visitors then. The members of a case, whom an editor picks, stay a handful."""
        if table.name not in self.added:
            growth, functions = table_growth(self.facts.model, table.name), []
            for place in growth.places if growth is not None else ():
                if not place.bounded and "request" in place.contexts and not place.limited:
                    functions += [place.function.node] if place.function is not None else self.methods_that_save(place)
            self.added[table.name] = names_given_to_asker(functions, table)
        return self.added[table.name]

    def methods_that_save(self, place):
        """perform_create() and form_valid() of the view whose serializer or form makes the row."""
        tree = self.facts.model.tree(place.file)
        near = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.lineno - len(node.decorator_list) <= place.line <= node.end_lineno] if tree is not None else []
        cls = self.facts.model.class_info(near[0], place.file) if near else None
        methods = [cls.methods.get(name) for name in ("perform_create", "form_valid", "create", "post")] if cls is not None else []
        return [method.node for method in methods if getattr(method, "node", None) is not None]

    def is_person(self, table):
        return self.has_account(table) or names_a_person(table.name)

    def has_account(self, table):
        """The user model, or a profile with one row for each user."""
        owners = [self.facts.model.django.model(relation.target) for relation in table.relations.values() if relation.kind == "o2o" and relation.target]
        return self.facts.is_account(table) or not is_of_staff(table.name) and any(owner is not None and self.facts.is_account(owner) for owner in owners)

    def is_crowd(self, table, parent, asked):
        if parent is None or self.is_person(parent) or can_be_many(self.facts, table) is False or not OWNERS.isdisjoint(parent.relations):
            return False   # the sessions of a routine a user keeps
        if self.has_account(table):
            return True   # group.members: accounts; the contacts of a case are written down by somebody
        own = self.adds_own_row(table)
        for name, relation in table.relations.items():
            target = self.facts.model.django.model(relation.target) if relation.target else None
            if name in own and relation.kind == "fk" and relation is not asked and not MADE_BY.search(name) and (
                    target is not None and self.is_person(target) or names_a_person(relation.target or name)):
                return True
        return False

    def behind(self, node, file):
        """The rows of an expression that is no query itself."""
        if isinstance(node, COMPREHENSIONS):
            found = together([self.rows(item.iter, file) for item in node.generators])
            is_filtered = found.kind == MANY_ROWS and any(item.ifs for item in node.generators)
            return RowsFound(ROWS_NOT_KNOWN, found.table, "a filter on the way") if is_filtered else found
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.BitOr)):
            return together([self.rows(node.left, file), self.rows(node.right, file)])
        if isinstance(node, ast.BoolOp):
            return together([self.rows(item, file) for item in node.values])
        if isinstance(node, ast.IfExp):
            return together([self.rows(node.body, file), self.rows(node.orelse, file)])
        if isinstance(node, ast.Await):
            return self.rows(node.value, file)
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):   # rows[start:start + 100] of a loop over the portions
            return self.rows(node.value, file) if node.slice.lower is not None else RowsFound(ROWS_NOT_KNOWN, None, "a slice")
        if isinstance(node, ast.Name):
            return self.of_name(node, file)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in ("self", "cls"):
            found = self.facts.kept_values(node, file)
            return together([self.rows(value, place) for value, place in found]) if found else RowsFound(ROWS_NOT_KNOWN, None, "an attribute")
        if isinstance(node, ast.Call):
            return self.of_call(node, file)
        return RowsFound(ROWS_NOT_KNOWN, None, type(node).__name__)

    def of_call(self, call, file):
        name = last_name(call.func) or ""
        if name == "islice" and len(call.args) == 2 and isinstance(call.args[1], ast.Constant):
            return RowsFound(HANDFUL, None, "the first rows")
        if isinstance(call.func, ast.Name) and name in PASS_ON or name in HANDS_ROWS_ON or any(part in name.lower() for part in PARTS):
            return together([self.rows(item, file) for item in call.args if not isinstance(item, (ast.Constant, ast.Lambda))])
        if isinstance(call.func, ast.Attribute) and (name in OF_DICT and not call.args or name in ("page", "get_page")):
            return self.rows(call.func.value, file)
        own = self.of_own_step(call, file)
        if own is not None:
            return own
        answers = []
        for function in self.facts.model.resolve_call(call, file) or ():
            for item in own_nodes(function.node):
                if isinstance(item, (ast.Return, ast.YieldFrom)) and item.value is not None and not is_new_container(item.value):
                    answers.append(self.rows(item.value, function.file))
                elif isinstance(item, ast.Yield):
                    answers += [self.rows(over, function.file) for _loop, _target, over in self.facts.loops(item, function.file) if over is not None]
        if not answers and name == "get_queryset":
            cls = self.facts.model.enclosing_class(call, file)
            kept = cls.attributes.get("queryset") if cls is not None else None
            if kept is not None and kept.value is not None:
                return self.rows(kept.value, kept.file)
        return together(answers) if answers else RowsFound(ROWS_NOT_KNOWN, None, "a call")

    def of_own_step(self, call, file):
        """Order.objects.open_since(day), customer.orders.unpaid(): a step of the project over the rows before it. None: no such step."""
        rows = self.facts.model.type_of(call.func.value, file) if isinstance(call.func, ast.Attribute) else None
        is_step = rows is not None and rows.kind in ("queryset", "manager") or isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Attribute) \
            and self.is_root(call.func.value, file)
        if not is_step:
            return None
        before = self.rows(call.func.value, file)
        if before.kind != MANY_ROWS:
            return before
        steps = [item for function in self.facts.model.resolve_call(call, file) or () for value in returned_values(function.node) for item in ast.walk(value)]
        given = call.args or call.keywords   # valid_for(user)
        if not steps or narrows(self.facts, before.table, steps) or given and any(name in ast.unparse(item).lower() for item in [*call.args, *call.keywords] for name in ("user", "owner", "account", "self")):
            return RowsFound(ROWS_NOT_KNOWN, before.table, "a step of the project")
        if is_waiting_part(before.table, steps):
            return before._replace(why=WAITING)
        return before

    def of_name(self, name, file):
        answers = []
        for binding, frame in self.facts.bindings_at(name, file):
            value, statement = binding.value, binding.statement
            if isinstance(statement, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and value is not None and statement.value is value and not is_unpacked(statement):
                answers.append(self.filled(frame.node, name, file) if is_new_container(value) else self.rows(value, file))
            elif name.id in self.facts.model.scope(frame.node).parameters and statement in (None, frame.node):
                answers.append(self.of_parameter(frame.node, name.id, file))
            elif isinstance(statement, (ast.For, ast.AsyncFor)) and isinstance(statement.target, ast.Name) and any(part in name.id.lower() for part in PARTS):
                answers.append(self.rows(statement.iter, file))   # for batch in batches(rows, 100): for row in batch
            else:
                answers.append(RowsFound(ROWS_NOT_KNOWN, None, "a name"))
        return together(answers) if answers else RowsFound(ROWS_NOT_KNOWN, None, "a name of the module")

    def filled(self, function, name, file):
        """ids = []; for order in orders: ids.append(order.pk)"""
        answers = []
        for item in ast.walk(function):
            if not isinstance(item, ast.Name) or item.id != name.id or item.lineno > name.lineno:
                continue
            parent = self.facts.parent(item, file)
            call = self.facts.parent(parent, file) if isinstance(parent, ast.Attribute) else None
            if isinstance(parent, ast.Subscript) and parent.value is item:
                is_filled = isinstance(parent.ctx, ast.Store) and last_name(parent.slice) in ("pk", "id", "uuid")
            else:
                is_filled = isinstance(parent, ast.Attribute) and parent.attr in ADDS
                if isinstance(parent, ast.Attribute) and parent.attr in ("extend", "update") and isinstance(call, ast.Call) and call.args:
                    answers.append(self.rows(call.args[0], file))
            if isinstance(parent, ast.AugAssign) and parent.target is item:
                answers.append(self.rows(parent.value, file))
            if is_filled:
                answers += [self.rows(over, file) for _loop, _target, over in self.facts.loops(item, file)
                            if over is not None and not any(part is name for part in ast.walk(over))]
        return together(answers) if answers else RowsFound(ROWS_NOT_KNOWN, None, "a container")

    def of_parameter(self, function, name, file):
        info = self.facts.model.function_info(function, file)
        given = self.facts.arguments_of(info, name) if info is not None else []
        answers = [self.rows(value, place) for value, place in given[:MAX_CALLERS] if value is not None and self.is_in_use(value, place)]
        found = together(answers) if answers else None
        return found if found is not None and found.kind == MANY_ROWS else RowsFound(ROWS_NOT_KNOWN, None, "a parameter")

    def is_in_use(self, node, file):
        """Not only a test, a migration or a command somebody runs by hand comes here."""
        function = self.facts.model.enclosing_function(node, file)
        return not is_test_path(file) and function is not None and not contexts(self.facts.model, function, file) <= RARE
