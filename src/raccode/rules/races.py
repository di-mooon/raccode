"""Two requests at once that both pass the same question to the database: a thing claimed twice, a limit passed, a second row that
breaks the next read, a balance that loses a change. Facts: the project model (types of the rows, unique rules, who calls) and the
flow of the function (which questions hold where the row is written)."""
import re

from raccode.core import CHECK, MIGRATION_FILE_PATTERN, is_silent_rule, is_test_file, sub_rule_of
from raccode.facts import refuses_by_number
from raccode.flow import api as flow_module
from raccode.model import base
from raccode.model.reach import contexts, reach_of
from raccode.model.unique_columns import unique_in_migrations, unique_in_scripts
from raccode.checked_rows import row_of_checked
from raccode.rules.early_tasks import EarlyTasks
from raccode.shared import project_model
from raccode.syntax import ast

SAVES = {"save", "asave"}
MAKES_ROW = {"create", "acreate"}
MAKES_ONE = {"get_or_create", "aget_or_create", "update_or_create", "aupdate_or_create"}
CHANGES = {"update", "aupdate"}
COUNTS_ROWS = {"count", "acount"}
READS_ONE_ROW = {"get", "aget", "first", "afirst", "last", "alast", "latest", "earliest"}
RANGE_LOOKUPS = {"lt", "lte", "gt", "gte", "range", "overlap", "contained_by"}
NUMBERS = {"DecimalField", "MoneyField", "IntegerField", "BigIntegerField", "FloatField", "SmallIntegerField"}
KEPT_ABOVE_ZERO = {"PositiveIntegerField", "PositiveBigIntegerField", "PositiveSmallIntegerField"}
# signs of a lock or of one worker, whatever library it comes from
NAMES_OF_A_WRITE = re.compile(r"\ba?(?:save|create|update|get_or_create|update_or_create)\b|\bdef (?:validate|clean)")   # no finding without one of them: the text tells it before the tree is read
STEPS_TO_LOCK = 3
STEPS_TO_REQUEST = 12
HELD, FREE, UNSEEN = "held", "free", "unseen"
LOCKED_TABLES = "tables locked on the way"   # a key beside those of the functions seen
NEEDS_VALUE = {"DateField", "DateTimeField", "TimeField", "DurationField", "IntegerField", "PositiveIntegerField", "FloatField", "DecimalField", "BooleanField"}   # no empty text for them
ASKED_TO_LOCK = {"lock", "with_lock", "for_update", "select_for_update"}   # get_match(pk, lock=True)
QUESTIONS = {"filter", "exclude", "get", "Q", "create", "update", "get_or_create", "update_or_create", "get_object_or_404"}   # lock=True is a field there
BY_EVERY_WAY = {"second-row-breaks-get", "balance-race"}   # kinds that ask each way of a request for a lock
LOCKING_PLACES = {"create", "perform_create", "update", "perform_update", "partial_update", "post", "put", "patch", "form_valid", "dispatch", "save"}
LOCKED = re.compile(r"select_for_update|advisory|(?<![A-Za-z])[Ll]ock\(|[a-z]Lock\(|\.lock\b|_lock\b|\block_|\bcache\.add\(|\bnx=True|setnx|IntegrityError|SERIALIZABLE|\bLOCK TABLE\b|[Mm]utex|\.acquire\(|(?<![a-z])lock(?:ed|ing)?_?\w*\(")
NOT_THE_SAME_TWICE = re.compile(r"uuid|random|token|secret|\bnow\b(?!\(\)\.date\()|\bdatetime\.today\b|\btime\b|nanoid|ulid|cuid|generate", re.I)
ONE_OFF_FILES = re.compile(r"(^|/)(management/commands|scripts?|fixtures?|seeds?|migrations|factories)/|(^|/)(seed|populate|fixtures?|factories|demo|manage)\w*\.py$")
# a place in a sequence: two requests that both go from page 3 to page 4 leave the same row as one
PLACE_IN_ORDER = re.compile(r"^(?:current_|next_|last_|active_)?(?:page|step|pick|question|slide|chapter|cursor|pointer|index|idx)(?:_(?:index|idx|number|no|position))?$")
STEPS = 4
RACE_FIXES = {
    "claimed-twice": "change the state in the database and ask what it answers: if not Model.objects.filter(pk=..., {0}=<old>).update({0}=<new>): return; "
                     "or read the row with select_for_update() inside transaction.atomic()",
    "limit-passed": "lock the row the limit belongs to with select_for_update() inside transaction.atomic(), then ask and write",
    "second-row-breaks-get": "add a UniqueConstraint over these fields (and its migration); when other code writes several such rows on purpose, lock the row they belong to first{0}",
    "balance-race": "update({0}=F('{0}') +/- n) in the database, or read the row with select_for_update() inside transaction.atomic()"}


def check_race_shapes(file_path, changed_lines, findings):
    """NO_TRANSACTION: see RACE_FIXES for its kinds."""
    if is_silent_rule("NO_TRANSACTION/claimed-twice", "NO_TRANSACTION/limit-passed", "NO_TRANSACTION/second-row-breaks-get", "NO_TRANSACTION/balance-race") or is_test_file(file_path) or MIGRATION_FILE_PATTERN.search(file_path) or ONE_OFF_FILES.search(file_path):
        return
    model = project_model()
    if not model.django.used or model.tree(file_path) is None or not NAMES_OF_A_WRITE.search(model.source(file_path)):
        return
    for line, sub_rule, message, field, info in Races(model, file_path).find(changed_lines):
        opened = EarlyTasks(model, file_path).transaction_at(info, line)
        if opened:
            message += " It does run in {}, but a transaction alone does not lock what it reads.".format(opened)
        findings.add(CHECK, file_path, line, "NO_TRANSACTION", message, RACE_FIXES[sub_rule].format(field), sub_rule=sub_rule_of("NO_TRANSACTION", sub_rule))


def is_run_by_hand(file_path, function):
    """Nobody but a command run by hand calls the function: no second request. function: a node of any parse of the file."""
    model = project_model()
    tree = model.tree(file_path)
    own = next((node for node in base.all_nodes(tree) if isinstance(node, base.FUNCTION_NODES) and (node.lineno, node.name) == (function.lineno, function.name)), None) if tree is not None else None
    info = model.function_info(own, file_path) if own is not None else None
    return info is not None and contexts(model, info, file_path) == {"command"}


def takes_lock(node):
    """LOCKED in the code of a function. Kept on the node: a function is asked for each of those it calls."""
    if not hasattr(node, "takes_lock"):
        node.takes_lock = bool(LOCKED.search(ast.unparse(node)))
    return node.takes_lock


def selects_for_update(node):
    if not hasattr(node, "selects_for_update"):
        node.selects_for_update = "select_for_update" in ast.unparse(node)
    return node.selects_for_update


class Races:
    def __init__(self, model, file):
        self.model, self.django, self.file, self.source, self._changed = model, model.django, file, model.source(file), {}
        self.module, self.lines = flow_module.Module(model.tree(file), file, self.source), self.source.split("\n")

    def find(self, changed_lines=None):
        for function in self.module.functions:
            lines = set(range(function.lineno, function.end_lineno + 1))
            if changed_lines is not None and not lines & changed_lines or not self._may_matter(function):
                continue
            info = self.model.function_info(function, self.file)
            if info is None:
                continue
            try:
                found = list(self._shapes(info, function, self.module.flow(function)))
            except flow_module.FlowTooLarge:
                continue
            for finding in found if found and not self._is_locked(info) else ():        # who holds a lock is the dearest question here
                if changed_lines is None or finding[0] in changed_lines:
                    if self._is_run_by_visitors(info) and not (finding[1] in BY_EVERY_WAY and not is_silent_rule("NO_TRANSACTION/" + finding[1]) and self._has_lock_on_its_way(info, function, finding)):
                        yield *finding, info

    def _has_lock_on_its_way(self, info, function, finding):
        """Every way of a request takes the lock. For a balance one way that locks this very table is enough: the project knows about the race, and why another
        way goes without the lock (a new game, a load of the staff) is not seen in the code."""
        seen = {}
        return self._way_to(info, seen, STEPS_TO_REQUEST, self._is_of_own_row(function, finding[0])) == HELD or finding[1] == "balance-race" and self._changed.get(finding[0]) in seen.get(LOCKED_TABLES, ())

    # ---------- which functions ----------
    def _may_matter(self, function):
        return NAMES_OF_A_WRITE.search(self._text_of(function)) is not None and any(isinstance(node, (ast.If, ast.AugAssign, ast.BinOp, ast.ExceptHandler)) or isinstance(node, ast.Call) and flow_module.last_name(node.func) in MAKES_ONE
                   for node in base.own_nodes(function))

    def _text_of(self, function):
        return "\n".join(self.lines[function.lineno - 1 - len(function.decorator_list):function.end_lineno])

    def _is_locked(self, info):
        """The function or one of those that call it takes a lock, or catches the error of the database for a second row."""
        if LOCKED.search(self._text_of(info.node)):
            return True
        if any(selects_for_update(target.node) for node in base.own_nodes(info.node) if isinstance(node, ast.Call)
               for target in self.model.resolve_call(node, self.file) if getattr(target, "node", None) is not None):
            return True
        around = {site.function.key: site.function for site in self.model.callers(info, tests=False) if site.function is not None and site.function.node is not None}
        free = [item for item in around.values() if not self._locks_above(item, STEPS_TO_LOCK)]
        if len(free) < len(around) and not any("request" in contexts(self.model, item, item.file) for item in free):   # every way of a request here has the lock
            return True
        return self._isolation()

    def _locks_above(self, info, steps):
        """The function takes the lock, or everything that calls it does."""
        if takes_lock(info.node):
            return True
        above = {site.function.key: site.function for site in self.model.callers(info, tests=False)
                 if site.function is not None and site.function.node is not None and not self._is_on_new_row(site)} if steps else {}
        above.pop(info.key, None)   # it calls itself
        name = info.name.rpartition(".")[2]
        if any("url" in file for file in self.model.files_with(name)):   # a view of its own: a request comes here without those above
            return False
        return bool(above) and all(self._locks_above(item, steps - 1) for item in above.values())

    def _way_to(self, info, seen, steps, is_of_row=False):
        """How requests come to the function: HELD when each of them has taken a lock on its way, FREE when one has not, UNSEEN when a way
        is not known, None when no request comes here. is_of_row: a method that touches its own row, one made just before the call has no rival."""
        if info.key in seen:
            return seen[info.key]
        seen[info.key] = None   # it calls itself
        seen[info.key] = found = self._find_way(info, seen, steps, is_of_row)
        return found

    def _find_way(self, info, seen, steps, is_of_row):
        entry = reach_of(self.model).direct(info)
        name = info.name.rpartition(".")[2]
        if entry in ("request", "task") or any("url" in file for file in self.model.files_with(name)):   # a view: a request comes here without those above
            return FREE
        if entry is not None:
            return UNSEEN if entry == "signal" else None
        if steps == 0:
            return UNSEEN
        sites = self.model.callers(info, tests=False) or [site for site in self.model.possible_callers(info, tests=False)]   # action.execute(), action is one of a list
        if not sites:
            return UNSEEN
        ways = {HELD if site.function is not None and is_of_row and self._is_on_new_row(site) else self._way_of_call(site, seen, steps) for site in sites}
        return next((way for way in (FREE, UNSEEN, HELD) if way in ways), None)

    def _way_of_call(self, site, seen, steps):
        if site.function is None or site.function.node is None:
            return UNSEEN
        if self._is_locked_above(site.function.node, site.node.lineno):
            if "request" in contexts(self.model, site.function, site.file):
                seen.setdefault(LOCKED_TABLES, set()).update(self._tables_locked_at(site.function, site.node.lineno))
            return HELD
        return self._way_to(site.function, seen, steps - 1)

    def _tables_locked_at(self, info, line):
        """Order.objects.select_for_update().get(pk=pk): Order, when the lock is still held at the line: not of a transaction that has ended or of a branch that returned."""
        nodes = list(base.own_nodes(info.node))
        left = [item for item in nodes if isinstance(item, (ast.With, ast.AsyncWith)) and item.end_lineno < line]
        left += [block[0] if len(block) == 1 else ast.Module(block, []) for item in nodes if isinstance(item, ast.If) for block in (item.body, item.orelse)
                 if block and block[-1].end_lineno < line and isinstance(block[-1], (ast.Return, ast.Raise, ast.Continue, ast.Break))]
        gone = {id(part) for item in left for part in ast.walk(item)}
        for node in nodes:
            if isinstance(node, ast.Attribute) and node.attr == "select_for_update" and node.lineno <= line and id(node) not in gone:
                found = self.model.type_of(node.value, info.file)
                row = self.django.model(found) if found is not None else None
                if row is not None:
                    yield row.name

    @staticmethod
    def _is_locked_above(function, line):
        """A decorator or an earlier call takes the lock; the block of a with has not ended yet."""
        ended = {id(call) for item in base.own_nodes(function) if isinstance(item, (ast.With, ast.AsyncWith)) and item.end_lineno < line for part in item.items for call in ast.walk(part.context_expr)}
        calls = [node for node in base.own_nodes(function) if isinstance(node, ast.Call) and node.lineno <= line and id(node) not in ended]
        caught = [handler.type for item in base.own_nodes(function) if isinstance(item, ast.Try) and item.handlers and item.lineno <= line <= item.handlers[0].lineno for handler in item.handlers if handler.type is not None]   # except IntegrityError around the call
        return any(LOCKED.search(ast.unparse(node)) for node in [*function.decorator_list, *calls, *caught]) or any(
            word.arg in ASKED_TO_LOCK and isinstance(word.value, ast.Constant) and word.value.value is True for call in calls if flow_module.last_name(call.func) not in QUESTIONS for word in call.keywords)

    def _is_on_new_row(self, site):
        """board = Board.objects.create(...), board.fill(): no other request has this row."""
        called = site.node.func
        name = called.value.id if isinstance(called, ast.Attribute) and isinstance(called.value, ast.Name) else None
        given = [node.value for node in base.own_nodes(site.function.node) if isinstance(node, ast.Assign) and any(getattr(target, "id", None) == name for target in node.targets)] if name else []
        return bool(given) and all(isinstance(value, ast.Call) and (
            flow_module.last_name(value.func) in ("create", "acreate") or self._makes_model(value.func, site.function.file)) for value in given)

    def _makes_model(self, node, file):
        found = self.model.type_of(node, file) if base.dotted_text(node) else None
        return found is not None and found.kind == "class" and self.django.model(found) is not None

    def _isolation(self):
        kept = self.model.__dict__.setdefault("_facts", {})
        if "strict isolation" not in kept:
            kept["strict isolation"] = any("SERIALIZABLE" in self.model.source(file).upper() for file in self.model.files_with("isolation_level"))
        return kept["strict isolation"]

    def _is_run_by_visitors(self, info):
        """Two of them can run at once: a request that is not only for the staff of the admin site."""
        return "request" in contexts(self.model, info, self.file)

    # ---------- facts of expressions ----------
    def row(self, node):
        """ModelInfo of one row."""
        found = self.model.type_of(node, self.file)
        if found is None:
            return (self._row_of_callers(node) if isinstance(node, ast.Name) else None) or row_of_checked(self.model, node, self.file)
        return self.django.model(found) if found.kind == "instance" else None

    def _row_of_callers(self, node):
        """A parameter without an annotation: every call of the project gives a row of one model."""
        info = self.model.enclosing_function(node, self.file)
        names = [item.name for item in base.parameters_of(info.node)] if info is not None and isinstance(info.node, base.FUNCTION_NODES) else []
        if node.id not in names:
            return None
        kept = self.model.__dict__.setdefault("_facts", {}).setdefault("rows of callers", {})
        mark = (info.key, node.id)
        if mark not in kept:
            kept[mark] = None   # a function that calls itself
            place = names.index(node.id) - (1 if info.cls is not None and not info.is_static else 0)
            rows = set()
            for site in self.model.callers(info, tests=False):
                given = base.keyword_value(site.node, node.id) or (site.node.args[place] if 0 <= place < len(site.node.args) else None)
                found = self.model.type_of(given, site.file) if given is not None else None
                rows.add(self.django.model(found) if found is not None and found.kind == "instance" else None)
            kept[mark] = rows.pop() if len(rows) == 1 else None
        return kept[mark]

    def table(self, node):
        """ModelInfo of a queryset, a manager or a model class."""
        found = self.model.type_of(node, self.file)
        return self.django.model(found) if found is not None and found.kind in ("queryset", "manager", "class") else None

    def field(self, node):
        """(ModelInfo, FieldInfo) of row.field."""
        if not isinstance(node, ast.Attribute):
            return None
        row = self.row(node.value)
        found = row.fields.get(node.attr) if row is not None else None
        return (row, found) if found is not None else None

    def parts(self, flow, node, depth=0):
        """The expression with everything its names stand for."""
        yield node
        for item in flow_module.walk(node):
            if item is not node:
                yield item
            if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Load) and depth < STEPS:
                for definition in flow.definitions(item):
                    if definition.kind in ("assign", "walrus", "aug", "unpack") and definition.value is not None:
                        yield from self.parts(flow, definition.value, depth + 1)

    # ---------- the shapes ----------
    def _shapes(self, info, function, flow):
        writes = list(self._writes(function, flow))
        told = set()
        for finding in [*self._claimed_twice(function, flow, writes), *self._limit_passed(info, function, flow, writes),
                        *self._second_row(info, function, flow, writes), *self._balance(function, flow, writes)]:
            if finding[0] not in told and finding[1] not in told:   # one of a kind for a function: the lock repairs them all
                told |= {finding[0], finding[1]}
                yield finding

    def _writes(self, function, flow):
        """(kind, node, ModelInfo, field name or None, value or the given keywords, key of the row): kind is make, set, step."""
        saved = {}
        for node in base.own_nodes(function):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in SAVES:
                saved.setdefault(flow_module.key(node.func.value), []).append(node)
        for node in base.own_nodes(function):
            if isinstance(node, (ast.Assign, ast.AugAssign)):
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    found = self.field(target)
                    if found is None or not any(self._saves(call, target.attr) and call.lineno >= node.lineno
                                                for call in saved.get(flow_module.key(target.value), ())):
                        continue
                    step = isinstance(node, ast.AugAssign) and isinstance(node.op, (ast.Add, ast.Sub)) or isinstance(node, ast.Assign) and self._is_step(node.value, target)
                    yield "step" if step else "set", node, found[0], target.attr, node.value, target.value
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                name = node.func.attr
                if name in MAKES_ROW | MAKES_ONE | CHANGES:
                    row = self.table(node.func.value)
                    if row is None:
                        continue
                    if name in CHANGES:
                        for keyword in node.keywords:
                            if keyword.arg in row.fields:
                                yield "step" if self._is_f_step(keyword.value, keyword.arg) else "set", node, row, keyword.arg, keyword.value, None
                    else:
                        yield "one" if name in MAKES_ONE else "make", node, row, None, self._given(node, row), None
                elif name in SAVES:
                    made = self._made_row(node.func.value, flow)
                    if made is not None:
                        yield made[0], node, made[1], None, made[2], None

    @staticmethod
    def _saves(call, field):
        named = base.keyword_value(call, "update_fields")
        texts = base.string_elements(named) if named is not None else None
        return texts is None or field in texts

    @staticmethod
    def _is_step(value, target):
        """x.n = x.n - 1, x.n = F("n") - 1"""
        return isinstance(value, ast.BinOp) and isinstance(value.op, (ast.Add, ast.Sub)) and (
            flow_module.key(value.left) == flow_module.key(target) or flow_module.key(value.right) == flow_module.key(target) or Races._is_f_step(value, target.attr))

    @staticmethod
    def _is_f_step(value, field):
        return isinstance(value, ast.BinOp) and any(isinstance(side, ast.Call) and flow_module.last_name(side.func) == "F" and side.args and base.constant_value(side.args[0]) == field
                                                    for side in (value.left, value.right))

    def _given(self, call, row):
        """{field: value} of create(...); a related manager gives its own side."""
        given = {keyword.arg: keyword.value for keyword in call.keywords if keyword.arg not in (None, "defaults", "create_defaults")}
        if any(keyword.arg is None for keyword in call.keywords):
            given[None] = None
        owner = call.func.value
        if isinstance(owner, ast.Attribute):
            other = self.row(owner.value)
            for name, relation in (other.relations.items() if other is not None else ()):
                if name == owner.attr and not relation.forward and getattr(relation, "field", None) is not None:
                    given[getattr(relation.field, "name", relation.field)] = owner.value
        return given

    def _made_row(self, node, flow):
        """(kind, ModelInfo, given) of the row that save() writes for the first time: Order(...), a serializer or a form of a model."""
        for value in flow.possible_values(node):
            if isinstance(value.node, ast.Call):
                kind = self.model.type_of(value.node.func, self.file) if base.dotted_text(value.node.func) else None
                row = self.django.model(kind) if kind is not None and kind.kind == "class" else None
                if row is not None:
                    return "make", row, {keyword.arg: keyword.value for keyword in value.node.keywords}
                if "serializer" in (flow_module.last_name(value.node.func) or "").lower() or "form" in (flow_module.last_name(value.node.func) or "").lower():
                    if value.node.args and "erializer" in flow_module.last_name(value.node.func) or base.keyword_value(value.node, "instance") is not None:
                        return None
                    row = self._row_of_form(value.node)
                    if row is not None:
                        return "form", row, {None: None}
        return None

    def _row_of_form(self, call):
        made = self.model.type_of(call, self.file)
        info = self.model.class_info(made) if made is not None and made.kind == "instance" else None
        return self.row_of_class(info) if info is not None else None

    def row_of_class(self, info):
        """ModelInfo a serializer or a form writes, by its Meta.model."""
        meta = self.django.meta_class(info)
        attribute = meta.attributes.get("model") if meta is not None else None
        return self.django.model_named(attribute.value, attribute.file) if attribute is not None and attribute.value is not None else None

    # ---- a thing claimed twice
    def _claimed_twice(self, function, flow, writes):
        """if coupon.used: refuse; ...; coupon.used = True; coupon.save(), and between them something a second run does again."""
        for kind, node, row, field, value, owner in writes:
            if kind != "set" or owner is None or field is None or row.fields[field].is_relation or not self._is_loaded(owner, flow):
                continue
            asked = next((guard for guard in flow.guards(node, strict=False) if self._asks(guard, owner, field, row)), None)
            if asked is None or self._keeps_answer(asked, value, owner, field):
                continue
            again = next((effect for effect in writes if self._is_done_again(effect, row, owner, flow, asked, node)), None)
            if again is None or any(write[0] == "make" and write[1].lineno < again[1].lineno and self._second_is_refused(write[2], write[4]) for write in writes):
                continue   # the second request stops at the row that is there already
            yield (node.lineno, "claimed-twice", "{}.{} is asked at line {} and changed only here, the row is not locked: two requests at once both get past the "
                   "question, and {} twice (line {}).".format(flow_module.key(owner), field, asked.test.lineno, self._told(again), again[1].lineno), field)

    def _is_loaded(self, owner, flow):
        """The row was read from the database by somebody who did not make it here."""
        root = flow_module.path_root(owner)
        if root is None:
            return False
        for definition in flow.definitions(root):
            if definition.kind in ("assign", "unpack", "walrus") and isinstance(definition.value, ast.Call):
                name = flow_module.last_name(definition.value.func)
                if name in MAKES_ROW or definition.kind == "unpack" and name in MAKES_ONE or name[:1].isupper():
                    return False
        return True

    def _asks(self, guard, owner, field, row):
        wanted = flow_module.key(owner) + "." + field
        for side in (guard.left, guard.right):
            for item in flow_module.walk(side) if side is not None else ():
                if isinstance(item, ast.Attribute):
                    if flow_module.key(item) == wanted:
                        return True
                    if flow_module.key(item.value) == flow_module.key(owner) and self._reads(row, item.attr, field):   # coupon.is_valid reads self.used
                        return True
        return False

    @staticmethod
    def _reads(row, name, field):
        found = row.cls.find(name)[1]
        node = getattr(found, "node", None)
        return isinstance(node, base.FUNCTION_NODES) and any(isinstance(item, ast.Attribute) and item.attr == field and isinstance(item.value, ast.Name) and item.value.id == "self"
                                                        for item in base.own_nodes(node))

    @staticmethod
    def _keeps_answer(guard, value, owner, field):
        """The question would let the next one in all the same: if order.status == "paid": order.status = "paid"."""
        return guard.op == "==" and guard.positive and guard.right is not None and flow_module.key(guard.right) == flow_module.key(value)

    def _is_done_again(self, write, row, owner, flow, asked, change):
        kind, node, other, field, value, target = write
        if not any(guard.test is asked.test for guard in flow.guards(node, strict=False)) and not self._runs_after(change, node, flow):
            return False
        if kind in ("make", "form"):
            return other is not row and self._is_of_worth(other) and not self._second_is_refused(other, value)
        return kind == "step" and not (target is not None and flow_module.key(target) == flow_module.key(owner))

    @staticmethod
    def _is_of_worth(row):
        """A row with a sum in it: a payment, an invoice, an offer. A second notice, token or job harms nobody for long."""
        return any(field is not None and field.type in ("DecimalField", "MoneyField") for field in row.fields.values())

    @staticmethod
    def _runs_after(change, node, flow):
        """The node stands behind the change in the same block: what was asked before the change was asked for it too."""
        return node.lineno > change.lineno and flow_module.inside(node, flow.parent.get(id(change)), flow.parent)

    def _second_is_refused(self, row, given):
        """A unique rule of the table covers what both requests write."""
        names = {name for name, value in given.items() if name is not None and not self._is_made_anew(value)}
        if None not in given:   # defaults=data may hold any field
            names |= {name for name, field in row.fields.items() if name not in given and name + "_id" not in given and self._is_filled_alike(row, field)}
        return any(set(fields) <= names or {name + "_id" for name in fields} <= names for fields in self.unique_rules(row, conditional=False))

    def _is_filled_alike(self, row, field):
        """A field nobody gives gets the same default or empty text in both rows; two NULLs do not clash."""
        if field is None or field.type is None or field.auto or field.null or field.is_relation or field.type.startswith("Auto") or field.primary_key:
            return False
        options = {word.arg: word.value for word in field.node.keywords} if isinstance(field.node, ast.Call) else {}
        if "db_default" in options:
            return False
        if "default" not in options:   # a text field is stored as "", unless save() of the project fills it
            if any("save" in getattr(item, "own_methods", ()) for item in row.cls.mro if getattr(item, "node", None) is not None):
                return False
            return field.type in ("CharField", "TextField", "SlugField", "EmailField", "URLField")
        return not self._is_made_anew(ast.Call(options["default"], [], [])) and not NOT_THE_SAME_TWICE.search(ast.unparse(options["default"]))

    def unique_rules(self, row, conditional=True):
        """Unique sets, those with a condition when they are asked for; the generated key left out."""
        found = [fields for fields in row.unique_sets if not (len(fields) == 1 and getattr(row.fields.get(fields[0]), "auto", False) and row.fields[fields[0]].type not in ("DateField", "DateTimeField", "TimeField"))]
        found += [(name,) for name, field in row.fields.items() if field is not None and field.type == "OneToOneField"]
        for node in row.constraints:
            if isinstance(node, ast.Call) and base.last_part(base.dotted_text(node.func) or "") == "UniqueConstraint" and (conditional or base.keyword_value(node, "condition") is None):
                names = row.names_in_rule(node)
                if names:
                    found.append(names)
                elif node.args:   # expressions: Lower("email")
                    found.append(tuple(row.field_called(item.value) for item in flow_module.walk(node) if isinstance(item, ast.Constant) and isinstance(item.value, str)
                                       and row.field_called(item.value) in row.fields))
        found += [fields for fields, condition in unique_in_migrations(self.model, row) if conditional or not condition]
        return [fields for fields in found + unique_in_scripts(self.model, row) if fields]

    def _told(self, write):
        kind, _node, row, field, _value, _target = write
        return "a {} row is written".format(row.short_name) if kind in ("make", "form") else "{}.{} is changed".format(row.short_name, field)

    # ---- a limit passed
    def _limit_passed(self, info, function, flow, writes):
        for kind, node, row, field, value, owner in writes:
            if kind == "step" and self._is_open_step(kind, node, row, field, value, owner):
                asked = next((guard for guard in flow.guards(node, strict=False) if guard.op in ("<", "<=", ">", ">=") and self._compares_field(guard, row, field, flow)), None)
                if asked is not None:
                    yield (node.lineno, "limit-passed", "{}.{} is compared with a limit at line {} and changed here, the row is not locked: two requests at once "
                           "both pass the question and together go beyond the limit.".format(row.short_name, field, asked.test.lineno), field)
            elif kind in ("make", "form"):
                asked, words = self._counted(flow.guards(node, strict=False), row, flow, value)
                if asked is not None:
                    yield (node.lineno, "limit-passed", "{} at line {}, then one more {} is written here without a lock: two requests at once both pass the "
                           "question.".format(words, asked.test.lineno, row.short_name), "")
        yield from self._limit_in_validation(info, function, flow)

    @staticmethod
    def _is_open_step(kind, node, row, field, value, owner):
        """A step in the database: F("stock") - n. The one in Python is told as a lost change. update() that asks again in its filter is right."""
        if row.fields[field].type in KEPT_ABOVE_ZERO or any("Check" in ast.unparse(item.func) and field in ast.unparse(item) for item in row.constraints if isinstance(item, ast.Call)):
            return False
        if owner is None:
            return field + "__" not in ast.unparse(node.func)
        return Races._is_f_step(value, field)

    def _compares_field(self, guard, row, field, flow):
        for side in (guard.left, guard.right):
            for item in self.parts(flow, side) if side is not None else ():
                if isinstance(item, ast.Attribute) and item.attr == field:
                    found = self.field(item)
                    if found is not None and found[0] is row:
                        return True
        return False

    def _counted(self, guards, row, flow, given=None):
        """(guard, words) of a question about how many rows of the table there are, or whether one stands in the same span of time."""
        for guard in guards:
            sides = [side for side in (guard.left, guard.right) if side is not None]
            for side in sides:
                for item in self.parts(flow, side):
                    if not isinstance(item, ast.Call) or not isinstance(item.func, ast.Attribute):
                        continue
                    name = item.func.attr
                    if self._counts_others(item, given or {}, flow, row):
                        continue
                    if guard.op in ("<", "<=", ">", ">=") and (name in COUNTS_ROWS or name in ("aggregate", "aaggregate")) and self.table(item.func.value) is row \
                            and not self._is_zero(guard):
                        return guard, "the {} rows are counted against a limit".format(row.short_name)
                    if name in ("exists", "aexists", "first", "count") and self._asks_for_span(item.func.value) and self.table(item.func.value) is row \
                            and "Exclusion" not in "".join(ast.unparse(one) for one in row.constraints):
                        return guard, "it is asked whether a {} overlaps".format(row.short_name)
        return None, ""

    @staticmethod
    def _counts_others(call, given, flow, row):
        """filter(kind="failed").count(), then create(kind="passed"): the new row is not one of those that are counted."""
        asked, node = [], call
        while isinstance(node, (ast.Call, ast.Attribute)):   # the questions of this chain, not those of a query inside it
            if isinstance(node, ast.Call) and flow_module.last_name(node.func) == "filter":
                asked += [word for word in node.keywords if not re.search(r"\.%s\s*=(?!=)" % re.escape(str(word.arg)), ast.unparse(flow.node))]   # ticket.kind = "paid" later
            node = node.func if isinstance(node, ast.Call) else node.value
        if any(str(word.arg).endswith("__isnull") and base.constant_value(word.value) is False and given and None not in given
               and not {str(word.arg)[:-8], str(word.arg)[:-8] + "_id"} & given.keys() and not getattr(row.fields.get(str(word.arg)[:-8]), "has_default", True) for word in asked):
            return True   # filter(confirmed__isnull=False).count(), and the new row is not confirmed
        return any(isinstance(keyword.value, (ast.Constant, ast.Attribute)) and type(given.get(keyword.arg)) is type(keyword.value) and flow_module.key(given[keyword.arg]) != flow_module.key(keyword.value)
                   and (isinstance(keyword.value, ast.Constant) or keyword.value.attr.isupper() and given[keyword.arg].attr.isupper()) for keyword in asked)

    def _is_locked_by_view(self, cls):
        """Every view that uses the serializer or the form takes the lock before it asks it."""
        locked = False
        for file in self.model.files_with(cls.short_name):
            if base.is_test_path(file) or self.model.tree(file) is None:
                continue
            for node in self.model.tree(file).body:
                if isinstance(node, (ast.ClassDef, *base.FUNCTION_NODES)) and node.name != cls.short_name:
                    text = ast.unparse(node)
                    if re.search(r"\b" + re.escape(cls.short_name) + r"(?:\(|\s*$)", text, re.M):
                        if isinstance(node, ast.ClassDef):   # a lock of another action of the view does not help here
                            text = "\n".join(ast.unparse(item) for item in node.body if isinstance(item, base.FUNCTION_NODES) and (
                                item.name in LOCKING_PLACES or re.search(r"\b(?:get_serializer|get_form|" + re.escape(cls.short_name) + r")\(", ast.unparse(item))))
                        if not LOCKED.search(text):
                            return False
                        locked = True
        return locked

    @staticmethod
    def _is_zero(guard):
        return any(base.constant_value(side, "") in (0, 1) and not isinstance(base.constant_value(side), bool) for side in (guard.left, guard.right) if side is not None)

    @staticmethod
    def _asks_for_span(node):
        """filter(room=room, start__lt=end, end__gt=start): two sides of a span. No unique rule can say it."""
        names = [keyword.arg.rsplit("__", 1) for call in ast.walk(node) if isinstance(call, ast.Call) for keyword in call.keywords if keyword.arg and "__" in keyword.arg]
        found = {name[0]: name[1] for name in names if name[1] in RANGE_LOOKUPS}
        low, high = {"lt", "lte"} & set(found.values()), {"gt", "gte"} & set(found.values())
        return len(found) > 1 and bool(low) and bool(high)

    def _limit_in_validation(self, info, function, flow):
        """validate() of a ModelSerializer, clean() of a ModelForm: the row is written after it by the framework."""
        if info.cls is None or not (function.name.startswith(("validate", "clean"))):
            return
        row = self.row_of_class(info.cls)
        if row is None or any(LOCKED.search(ast.unparse(method.node)) for item in info.cls.mro if not isinstance(item, base.ExternalClass) for method in item.own_methods.values()):
            return
        for node in base.own_nodes(function):
            if isinstance(node, ast.Raise):
                asked, words = self._counted(flow.guards(node, strict=False), row, flow)
                if asked is not None and not self._is_locked_by_view(info.cls):
                    yield (asked.test.lineno, "limit-passed", "{} here, the row is written after the check without a lock: two requests at once both pass "
                           "the question.".format(words), "")
                    return

    # ---- a second row that breaks the next get()
    def _second_row(self, info, function, flow, writes):
        for kind, node, row, _field, given, _owner in writes:
            if kind == "one":
                names = self._plain(given)
                if all(isinstance(value, ast.Constant) for value in given.values()):   # one row for all, made once in the life of the database
                    continue
                if names and self._is_of_new_row(info, function, given):
                    continue
                if names and not self._is_covered(row, names) and not self._second_is_refused(row, self._all_given(node, given)) and not self._changes_each_time(given) \
                        and not self._is_stopped_before(function, node, [given.get(name) for name in names], writes) and self._may_be_twice(row, names, node) \
                        and not self._is_covered_by_save(row, self._all_given(node, given)) and not self._lacks_a_field(row, self._all_given(node, given)):
                    yield (node.lineno, "second-row-breaks-get", "{}() of {} by ({}): no unique rule of the table covers these fields, two requests at once write two rows, "
                           "and from then on this call fails with MultipleObjectsReturned.".format(node.func.attr, row.short_name, ", ".join(sorted(names))), self._condition(given) + ", keep this call")
            elif kind == "make":
                asked = self._asked_for_one(node, row, flow)
                if asked is None or self._is_covered(row, asked[1]) or self._is_of_new_row(info, function, given) \
                        or self._second_is_refused(row, {**dict.fromkeys(asked[1]), **given}) or not self._may_be_twice(row, asked[1], node):
                    continue
                place = self._read_by_get(row, asked[1])
                if place is not None and not self._is_stopped_before(function, node, [given.get(name) for name in asked[1]], writes) and not self._may_be_covered(row, asked[1], given) \
                        and not self._is_covered_by_save(row, {**dict.fromkeys(asked[1]), **given}):
                    yield (node.lineno, "second-row-breaks-get", "it is asked at line {} whether a {} with ({}) exists, then one is written; no unique rule covers these fields: two "
                           "requests at once write two rows, and get() at {}:{} fails with MultipleObjectsReturned.".format(
                               asked[0], row.short_name, ", ".join(sorted(asked[1])), place[0], place[1]), " and catch IntegrityError or use get_or_create()")

    @staticmethod
    def _all_given(call, given):
        """The fields of the question and those of defaults={...}: the second row has the same, a unique rule over more of them refuses it."""
        found = dict(given)
        for word in call.keywords:
            if word.arg in ("defaults", "create_defaults") and not (isinstance(word.value, ast.Dict) and None not in word.value.keys):
                found[None] = word.value
            elif word.arg in ("defaults", "create_defaults"):
                found.update({base.constant_value(name): value for name, value in zip(word.value.keys, word.value.values) if name is not None})
        return found

    def _is_of_new_row(self, info, function, given):
        """order=order after order = Order.objects.create(): no other request knows the row yet."""
        values = {}
        for node in base.own_nodes(function):
            for target in node.targets if isinstance(node, ast.Assign) else ():
                values.setdefault(flow_module.key(target), []).append(node.value)
        made = {key for key, found in values.items() if key and all(isinstance(value, ast.Call) and (
            flow_module.last_name(value.func) in MAKES_ROW | {"create_user"} or self._is_model(value.func) or flow_module.last_name(value.func) == "save" and self._saves_new(info, value.func, values)) for value in found)}
        if self._is_in_create_view(info) and "self.object" not in values:
            made.add("self.object")
        keys = [flow_module.key(value) for value in given.values() if isinstance(value, (ast.Name, ast.Attribute))]
        return any(key in (item, item + ".pk", item + ".id") for key in keys for item in made)

    @staticmethod
    def _is_in_create_view(info):
        return info.cls is not None and any(re.search(r"CreateView$", base.dotted_text(parent) or "") for parent in info.cls.node.bases)

    def _saves_new(self, info, save, values):
        """order = form.save() of form = OrderForm(request.POST): without instance= it is a new row; the form that a CreateView gives to form_valid() as well."""
        forms = values.get(flow_module.key(getattr(save, "value", save)), [])
        if not forms and info.name.endswith("form_valid"):
            if getattr(getattr(save, "value", save), "id", None) not in {item.name for item in base.parameters_of(info.node)}:
                return False
            return self._is_in_create_view(info)
        return bool(forms) and all(isinstance(form, ast.Call) and not any(word.arg in ("instance", None) for word in form.keywords)
                                   and not (form.args and base.keyword_value(form, "data") is not None) for form in forms)   # OrderSerializer(order, data=...)

    def _is_model(self, node):
        found = self.model.type_of(node, self.file) if base.dotted_text(node) else None
        return found is not None and found.kind == "class" and self.django.model(found) is not None

    @staticmethod
    def _condition(given):
        """active=True: many closed rows are right, only one open row may be there."""
        flags = ["{}={}".format(name, value.value) for name, value in given.items() if isinstance(value, ast.Constant) and isinstance(value.value, bool)]
        return ", with condition=Q({})".format(", ".join(flags)) if flags else ""

    def _may_be_twice(self, row, names, call):
        """Both requests can write the row, and the project means one row, not several."""
        if getattr(row, "abstract", False) or any(name not in row.fields and not (name.endswith("_id") and name[:-3] in row.fields) for name in names):
            return False
        words = [*call.keywords]
        for word in call.keywords:
            if word.arg in ("defaults", "create_defaults"):
                words += [ast.keyword(arg=base.constant_value(name), value=value) for name, value in zip(word.value.keys, word.value.values)] if isinstance(word.value, ast.Dict) else []
        given = {word.arg: word.value for word in words}
        for name, field in row.fields.items():
            if field is None or not (field.unique or field.type == "OneToOneField") or field.auto or field.primary_key:
                continue
            if name in given or name + "_id" in given:
                value = given.get(name) or given.get(name + "_id")
                if not NOT_THE_SAME_TWICE.search(ast.unparse(value)):
                    return False   # the second row has the same unique value
            elif not field.has_default and not field.null and field.type not in ("AutoSlugField", "SlugField"):
                return False       # both rows get the empty text in a unique column
        return not self._is_asked_with_more(row, names) and not self._is_made_freely(row, call)

    def _is_asked_with_more(self, row, names):
        """get_or_create(kind=kind, port=port) in another place: several rows with one kind are right."""
        for name in ("get_or_create", "update_or_create"):
            for site in self.model.calls_named(name, tests=False):
                asked = {keyword.arg for keyword in site.node.keywords if keyword.arg not in ("defaults", "create_defaults")}
                if None in asked or not set(names) < asked or not isinstance(site.node.func, ast.Attribute) or ONE_OFF_FILES.search(site.file):
                    continue
                found = self.model.type_of(site.node.func.value, site.file)
                if found is not None and found.kind in ("queryset", "manager") and self.django.model(found) is row:
                    return True
        return False

    def _is_made_freely(self, row, call):
        """Another place adds such rows without a question: an open form of the API, an import. Several rows are meant."""
        rows = re.compile(r"class \w+\([^)]*(?:ModelViewSet|CreateAPIView|CreateModelMixin|CreateView)[^)]*\):(?:\n(?:[ \t].*)?)*?\n[ \t]+(?:queryset|model) *= *" + re.escape(row.short_name) + r"\b")
        if any(rows.search(self.model.source(file)) for file in self.model.files_with(row.short_name) if not base.is_test_path(file)):
            return True
        for name in ("create", "bulk_create"):
            for site in self.model.calls_named(name, tests=False):
                if site.node is call or base.is_test_path(site.file) or ONE_OFF_FILES.search(site.file) or not isinstance(site.node.func, ast.Attribute) or site.function is None:
                    continue
                found = self.model.type_of(site.node.func.value, site.file)
                if found is not None and found.kind in ("queryset", "manager") and self.django.model(found) is row and site.function.node is not None \
                        and not re.search(r"\b(?:exists|first|get|filter|get_or_create)\(", ast.unparse(site.function.node)):
                    return True
        return False

    @staticmethod
    def _plain(given):
        """Names of the fields asked with equality; None: not all of them are known."""
        return None if None in given or any("__" in name for name in given) else set(given)

    @staticmethod
    def _is_made_anew(value):
        """uuid4(), get_random_string(8): two requests never have the same; token=request.POST["token"] is the same when it is sent twice."""
        return value is not None and any(isinstance(item, ast.Call) and NOT_THE_SAME_TWICE.search(ast.unparse(item.func)) for item in ast.walk(value))

    @staticmethod
    def _changes_each_time(given):
        """The text of a key does not count: request.POST["token"]."""
        return any(NOT_THE_SAME_TWICE.search(re.sub(r"'[^']*'", "", ast.unparse(value))) for value in given.values() if value is not None)

    @staticmethod
    def _is_of_own_row(function, line):
        """self.sum -= 1, Item.objects.get_or_create(order=self): the statement is about the row of the method and no other."""
        found = [node for node in base.own_nodes(function) if getattr(node, "lineno", None) == line and isinstance(node, (ast.Assign, ast.AugAssign, ast.Call))]
        for node in found:
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute) and any(isinstance(word.value, ast.Name) and word.value.id == "self" for word in node.keywords):
                    return True
                continue
            target = node.target if isinstance(node, ast.AugAssign) else node.targets[0]
            if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "self":
                return True
        return False

    def _is_stopped_before(self, function, node, keys, writes):
        """An earlier line that always runs writes a row with a unique rule over the same key: the second request does not get past it."""
        keys = {ast.unparse(value) for value in keys if value is not None}
        for kind, made, row, _, given, *_ in writes:
            if kind != "make" or made.lineno >= node.lineno or not any(made in ast.walk(item) for item in function.body if isinstance(item, (ast.Assign, ast.AnnAssign, ast.Expr))):
                continue
            tied = {name for name, value in given.items() if name is not None and value is not None and ast.unparse(value) in keys}
            if any(set(fields) <= tied or {name + "_id" for name in fields} <= tied for fields in self.unique_rules(row, conditional=False)):
                return True
        return False

    def _lacks_a_field(self, row, given):
        """A date without a default that nobody gives: the row is never written, neither once nor twice."""
        if None in given:
            return False
        lacking = [name for name, field in row.fields.items() if field is not None and name not in given and field.type in NEEDS_VALUE and field.null is False and not field.has_default and not field.auto
                   and isinstance(field.node, ast.Call) and flow_module.last_name(field.node.func) in NEEDS_VALUE and not any(word.arg in (None, "auto_now", "auto_now_add", "db_default", "null") for word in field.node.keywords)]
        return bool(lacking) and not self._is_filled_elsewhere(row)

    def _is_filled_elsewhere(self, row):
        """save(), __init__(), a manager of its own or a signal may give the value."""
        own = [item for item in row.cls.mro if getattr(item, "node", None) is not None]
        if any(isinstance(part, base.FUNCTION_NODES) and part.name in ("save", "__init__", "save_base") or isinstance(part, (ast.Assign, ast.AnnAssign)) and isinstance(part.value, ast.Call)
               and re.search(r"Manager|QuerySet|manager|queryset", ast.unparse(part.value.func)) for item in own for part in item.node.body):
            return True
        return any(not base.is_test_path(file) for signal in ("pre_save", "post_init", "pre_init") for file in self.model.files_with(signal))

    def _may_be_covered(self, row, names, given):
        """CheckQuery(key=key, **data): the rest of a unique rule with the asked field may come in data."""
        return None in given and any(set(names) & set(fields) and any(name not in given and name + "_id" not in given for name in fields) for fields in self.unique_rules(row, conditional=False))

    def _always_run(self, body, known):
        """Statements that run alike in both requests: if self.name asks only for the given fields, if not self.name for one that is still empty."""
        for item in body:
            yield item
            if isinstance(item, ast.If):
                asked = {part.attr for part in ast.walk(item.test) if isinstance(part, ast.Attribute) and getattr(part.value, "id", None) == "self"}
                is_empty = isinstance(item.test, ast.UnaryOp) and isinstance(item.test.op, ast.Not) and isinstance(item.test.operand, ast.Attribute)
                if asked and (is_empty or asked <= known):
                    yield from self._always_run(item.body, known)

    def _is_covered_by_save(self, row, given):
        """save() of the model makes a unique field out of the given ones: self.username = "osm_" + self.osm_id."""
        method = next((item.own_methods["save"] for item in row.cls.mro if "save" in getattr(item, "own_methods", ())), None)
        made = set()
        for node in self._always_run(method.node.body, set(given)) if method is not None else ():
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Attribute) and getattr(node.targets[0].value, "id", None) == "self":
                read = {item.attr for item in ast.walk(node.value) if isinstance(item, ast.Attribute) and getattr(item.value, "id", None) == "self"}
                names = {item.id for item in ast.walk(node.value) if isinstance(item, ast.Name)}   # a local name or a helper may add something random
                if read and read <= set(given) and names <= {"self", "str", "int", "slugify", "hashlib", "md5", "sha1", "sha256"}:
                    made.add(node.targets[0].attr)
        if "username" in made and any(getattr(item, "name", "").startswith("django.contrib.auth.models.Abstract") for item in row.cls.mro):   # unique in the class of Django
            return True
        return any(set(fields) <= made | set(given) and set(fields) & made for fields in self.unique_rules(row, conditional=False))

    def _is_covered(self, row, names):
        return "pk" in names or row.unknown_base or row.has_unread_rules or any(set(fields) <= {name[:-3] if name.endswith("_id") and name not in row.fields else name for name in names}
                                                        for fields in self.unique_rules(row) + [("id",)])

    def _asked_for_one(self, node, row, flow):
        """(line, fields) of the question whether the row is there, that came before the row is made."""
        for guard in flow.guards(node, strict=False):
            for item in self.parts(flow, guard.left):
                if isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item.func.attr in {"exists", "aexists", "count"} | READS_ONE_ROW and self.table(item.func.value) is row:
                    names = self._filtered(item)
                    if names:
                        return item.lineno, names
        around = flow.parent.get(id(node))
        while around is not None and not isinstance(around, base.FUNCTION_NODES):
            if isinstance(around, ast.ExceptHandler) and around.type is not None and "DoesNotExist" in ast.unparse(around.type):
                tried = flow.parent.get(id(around))
                for item in ast.walk(ast.Module(tried.body, [])) if isinstance(tried, ast.Try) else ():
                    if isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item.func.attr in ("get", "aget") and self.table(item.func.value) is row:
                        names = self._filtered(item)
                        if names:
                            return item.lineno, names
            around = flow.parent.get(id(around))
        return None

    def _filtered(self, call):
        """Names of the plain fields a chain of filter() and get() asks for; empty when there is anything else in it."""
        names, node = set(), call
        while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.args and node.func.attr in ("filter", "get", "aget", "exclude") or node.func.attr == "exclude":
                return set()
            for keyword in node.keywords:
                if keyword.arg is None or "__" in keyword.arg or NOT_THE_SAME_TWICE.search(ast.unparse(keyword.value)):
                    return set()
                names.add(keyword.arg)
            node = node.func.value
        return names

    def _read_by_get(self, row, names):
        """(file, line) of a get() for one row by no more than these fields."""
        for name in ("get", "aget", "get_object_or_404", "get_or_create", "update_or_create"):
            for site in self.model.calls_named(name, tests=False):
                if base.is_test_path(site.file) or ONE_OFF_FILES.search(site.file):
                    continue
                call = site.node
                asked = {keyword.arg for keyword in call.keywords if keyword.arg not in ("defaults", "create_defaults")}
                if not asked or None in asked or not {item[:-3] if item.endswith("_id") else item for item in asked} <= {item[:-3] if item.endswith("_id") else item for item in names}:
                    continue
                rows = call.args[0] if name == "get_object_or_404" and call.args else call.func.value if isinstance(call.func, ast.Attribute) else None
                found = self.model.type_of(rows, site.file) if rows is not None else None
                if found is not None and found.kind in ("queryset", "manager", "class") and self.django.model(found) is row:
                    return site.file, call.lineno
        return None

    # ---- a balance that loses a change
    def _balance(self, function, flow, writes):
        """self.account.balance -= amount; self.account.save(): a sum of money, or a number the project refuses by. A row the function reads itself is
        told by lost-update."""
        for kind, node, row, field, value, owner in writes:
            if kind != "step" or owner is None or self._is_f_step(value, field) or not self._is_loaded(owner, flow) or not self._is_given(owner, flow):
                continue
            if self._is_stopped_before(function, node, [owner], writes) or PLACE_IN_ORDER.search(field) and row.fields[field].type not in ("DecimalField", "MoneyField") and self._is_next_step(node):
                continue
            if row.fields[field].type in ("DecimalField", "MoneyField") or self._is_asked(row, field):
                self._changed[node.lineno] = row.name
                yield (node.lineno, "balance-race", "{}.{} is read, changed in Python and saved without a row lock: two requests at once read the same value "
                       "and one change is lost.".format(flow_module.key(owner), field), field)

    def _is_given(self, owner, flow):
        """A parameter, or the row a form or a serializer has found: product = form.cleaned_data["product"]."""
        root = flow_module.path_root(owner)
        return root is not None and all(definition.kind == "param" or definition.kind == "assign" and row_of_checked(self.model, definition.value, self.file) is not None
                                        for definition in flow.definitions(root))

    @staticmethod
    def _is_next_step(node):
        value, way = (node.value, node.op) if isinstance(node, ast.AugAssign) else (node.value.right, node.value.op) if isinstance(node.value, ast.BinOp) else (None, None)
        return isinstance(way, ast.Add) and isinstance(value, ast.Constant) and value.value == 1

    def _is_asked(self, row, field):
        return refuses_by_number(self.model, row.name, field)
