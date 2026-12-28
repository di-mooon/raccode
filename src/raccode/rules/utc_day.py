"""UTC_DAY/now-date: timezone.now().date() of Django in a project that lives in another zone.

    today = timezone.now().date()            # TIME_ZONE = "Asia/Tokyo": until nine in the morning this is yesterday
    Visit.objects.filter(day=today)          timezone.localdate() is the day of the people

timezone.now() is always in UTC, whatever TIME_ZONE says. Told only where the settings prove the zone: written as a text, one for the whole project, not UTC
and not equal to it all the year, with USE_TZ on. Silent where one day more or less changes little: the border lies weeks away, only
the month is taken, or both days are counted in UTC."""
import re

from raccode.core import CHECK, is_silent_rule, is_skipped_path, is_test_file, sub_rule_of
from raccode.model import base
from raccode.shared import project_model
from raccode.syntax import ast

NOW = "django.utils.timezone.now"
# no offset and no summer time in the whole year; a list, because Windows has no time zone data
SAME_AS_UTC = {"UTC", "GMT", "UCT", "Zulu", "Universal", "Greenwich", "GMT0", "GMT+0", "GMT-0", "Iceland", "America/Danmarkshavn", "Atlantic/Reykjavik", "Atlantic/St_Helena"} | {
    "Etc/" + name for name in ("UTC", "GMT", "UCT", "Zulu", "Universal", "Greenwich", "GMT0", "GMT+0", "GMT-0")} | {
    "Africa/" + name for name in ("Abidjan", "Accra", "Bamako", "Banjul", "Bissau", "Conakry", "Dakar", "Freetown", "Lome", "Monrovia", "Nouakchott", "Ouagadougou",
                                  "Sao_Tome", "Timbuktu")}
ZONE = re.compile(r"[A-Z][A-Za-z_]+(?:/[A-Za-z0-9_+-]+)+|[A-Z]{3}(?:\d[A-Z]{3})?|[A-Z][a-z]+")
ALSO_TIMEZONE = re.compile(r"\btimezone\s+as\s+(\w+)")
IMPORTS_SETTER = re.compile(r"django\.utils\.timezone\s+import\s*(?:\([^)]*|[^\n]*)\b(?:activate|override)\b")
MADE_UP = re.compile(r"(?i)(?:^|/)(?:\w*[_-])?(?:seed\w*|demo\w*|fake\w*|samples?|examples?|mocks?|fixtures?|dummy|populate\w*|docs?)(?:[_-]\w*)?(?:/|\.py$|data)")
FAR = 28   # days: at a border this far a day more or less is not seen
IN_DAYS = {"days": 1, "weeks": 7, "months": 30, "years": 365}
FILE_NAME = re.compile(r"(?i)\.(?:csv|xlsx?|pdf|json|zip|txt|log|sql|xml)\b|filename|attachment")
LOGS = {"debug", "info", "warning", "error", "exception", "critical", "log"}
SHOWS_DAY = {"isoformat", "strftime", "replace", "days", "day", "weekday", "isoweekday", "isocalendar", "total_seconds", "toordinal"}
LOCAL = re.compile(r"local|astimezone|strptime|parse|today|combine")
DEFS_AROUND = (ast.FunctionDef, ast.AsyncFunctionDef)


def check_utc_day(changed_lines_by_file, findings):
    if is_silent_rule("UTC_DAY/now-date"):
        return
    files = [file for file in changed_lines_by_file if file.endswith(".py") and not is_test_file(file) and not is_skipped_path(file) and not MADE_UP.search(file)]
    model = project_model() if files else None
    if model is None or not model.django.used:
        return
    days = UtcDays(model)
    for file in files:
        found = [node for node in days.find(file) if node.lineno in changed_lines_by_file[file]] if ".date()" in (model.source(file) or "") else []
        if found and days.zone is not None:
            lines = sorted({node.lineno for node in found})
            also = "; the same in line{} {}".format("s" if len(lines) > 2 else "", ", ".join(map(str, lines[1:9]))) if len(lines) > 1 else ""
            name, place = days.zone
            findings.add(CHECK, file, lines[0], "UTC_DAY", "`{}` is the day in UTC, and the project lives in {} (`{}:{}`): for some hours of every day the two are different days{}.".format(
                ast.unparse(found[0]), name, place.file, place.line, also), "timezone.localdate(); for a moment of the database timezone.localdate(value)",
                         sub_rule=sub_rule_of("UTC_DAY", "now-date"))


class UtcDays:
    def __init__(self, model):
        self.model = model
        self._zone = False

    @property
    def zone(self):
        """(name, where it is written) when the settings prove one zone that is not UTC; None otherwise."""
        if self._zone is False:
            self._zone = self._read_zone()
        return self._zone

    def _read_zone(self):
        django = self.model.django
        zones, uses = ([item for item in django.setting(name) if not is_test_file(item.file)] for name in ("TIME_ZONE", "USE_TZ"))
        if not zones or not uses or any(base.constant_value(item.node) is not True for item in uses):
            return None
        names = {base.constant_value(item.node) for item in zones}   # TIME_ZONE = os.getenv("TZ", "Asia/Tokyo") proves nothing
        name = names.pop() if len(names) == 1 else None
        if not isinstance(name, str) or name in SAME_AS_UTC or not ZONE.fullmatch(name) or django.setting_unknown("TIME_ZONE") or django.setting_unknown("USE_TZ"):
            return None
        if any(sets_zone(self.model.source(file)) for word in ("activate", "override") for file in self.model.files_with(word) if not is_test_file(file)):
            return None
        return name, zones[0]

    def find(self, file):
        """timezone.now().date() and now.date() after now = timezone.now(), where the day matters."""
        tree = self.model.tree(file)
        if tree is None or "timezone" not in self.model.source(file):
            return
        calls = [node for node in base.all_nodes(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "date" and not node.args and not node.keywords]
        if not calls:
            return
        parents = {child: node for node in base.all_nodes(tree) for child in ast.iter_child_nodes(node)}
        for call in calls:
            if self._is_now(call.func.value, file, parents) and self._matters(call, parents, file):
                yield call

    def _is_now(self, node, file, parents):
        if isinstance(node, ast.Call) and not node.args and not node.keywords:
            dotted = base.dotted_text(node.func)
            return bool(dotted) and not is_parameter(dotted.split(".")[0], node, parents) and NOW == (
                imported_inside(dotted, node, parents) or self.model.resolved_name(dotted, file))
        value = only_value(node, parents)
        return isinstance(value, ast.Call) and self._is_now(value, file, parents)

    def _matters(self, node, parents, file, depth=0):
        """Follows the day to the place that uses it. False: there one day more or less is not seen."""
        while True:
            outer = parents.get(node)
            if isinstance(outer, (ast.IfExp, ast.BoolOp, ast.NamedExpr, ast.Tuple, ast.List, ast.FormattedValue, ast.Starred)):
                node = outer
            elif isinstance(outer, ast.Attribute) and (outer.attr in ("year", "month") or outer.attr == "replace" and is_of_month(parents.get(outer))):
                return False   # another month for some hours once a month
            elif isinstance(outer, ast.Attribute) and outer.attr in SHOWS_DAY:
                node = outer
            elif isinstance(outer, ast.Call) and outer.func is node:
                node = outer
            elif isinstance(outer, ast.BinOp) and names_a_file(outer.left):   # "visits-%s.csv" % day
                return False
            elif isinstance(outer, ast.BinOp):
                other = outer.right if outer.left is node else outer.left
                if isinstance(outer.op, (ast.Add, ast.Sub)):
                    if is_far(other, parents) or is_day_in_utc(other, parents):
                        return False
                elif isinstance(outer.op, (ast.FloorDiv, ast.Div)) and is_big(other):   # // 365: an age
                    return False
                node = outer
            elif isinstance(outer, ast.Compare):
                return not any(is_day_in_utc(side, parents) or is_big(side) for side in [outer.left, *outer.comparators] if side is not node)
            elif isinstance(outer, ast.JoinedStr):
                if FILE_NAME.search("".join(part.value for part in outer.values if isinstance(part, ast.Constant) and isinstance(part.value, str))):
                    return False
                node = outer
            elif isinstance(outer, ast.Call):
                name = outer.func.attr if isinstance(outer.func, ast.Attribute) else getattr(outer.func, "id", "")
                if name in ("str", "int", "max", "min", "abs"):
                    node = outer
                else:
                    return name not in LOGS and name != "print" and not (name == "format" and names_a_file(outer.func.value))
            elif isinstance(outer, (ast.Assign, ast.AnnAssign)) and depth < 3:
                target = outer.targets[0] if isinstance(outer, ast.Assign) and len(outer.targets) == 1 else getattr(outer, "target", None)
                function = holder_of(outer, parents, DEFS_AROUND)
                if not isinstance(target, ast.Name) or function is None:
                    return True   # a field of an object, a setting: it is kept
                uses = [item for item in ast.walk(function) if isinstance(item, ast.Name) and item.id == target.id and isinstance(item.ctx, ast.Load)]
                return any(self._matters(use, parents, file, depth + 1) for use in uses)
            else:
                return not isinstance(outer, ast.Expr)


def holder_of(node, parents, kinds):
    while node is not None and not isinstance(node, kinds):
        node = parents.get(node)
    return node


def is_big(node):
    value = base.constant_value(node)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):   # 12 * 365
        return is_big(node.left) or is_big(node.right)
    return isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) >= FAR


def imported_inside(dotted, node, parents):
    """Full name of timezone.now when a function around imports timezone itself; None when none does."""
    first, _, rest = dotted.partition(".")
    function = holder_of(node, parents, DEFS_AROUND)
    while function is not None:
        for item in ast.walk(function):
            for name in item.names if isinstance(item, ast.ImportFrom) and item.module and not item.level else ():
                if (name.asname or name.name) == first:
                    return ".".join(filter(None, (item.module, name.name, rest)))
        function = holder_of(parents.get(function), parents, DEFS_AROUND)
    return None


def is_counted(node, parents):
    """for i in range(7): today - timedelta(days=i): one day after another, and each of them is asked for by itself."""
    names = {item.id for item in ast.walk(node) if isinstance(item, ast.Name)}
    outer = parents.get(node) if names else None
    while outer is not None and not isinstance(outer, DEFS_AROUND):
        for loop in [outer] if isinstance(outer, (ast.For, ast.AsyncFor)) else getattr(outer, "generators", ()):
            if isinstance(loop.target, ast.Name) and loop.target.id in names and any(isinstance(part, ast.Name) and part.id == "range" for part in ast.walk(loop.iter)):
                return True
        outer = parents.get(outer)
    return False


def is_of_month(call):
    """today.replace(day=1) is the month, today.replace(year=today.year - 18) an age."""
    given = {keyword.arg: keyword.value for keyword in call.keywords} if isinstance(call, ast.Call) else {}
    return "year" in given or "month" in given or base.constant_value(given.get("day")) == 1


def is_far(node, parents):
    """timedelta(days=90), relativedelta(years=1), timedelta(days=days): a border weeks away, or nobody can say how far it is."""
    if not isinstance(node, ast.Call) or base.last_part(base.dotted_text(node.func) or "") not in ("timedelta", "relativedelta"):
        return False
    given = [("days", value) for value in node.args[:1]] + [(keyword.arg, keyword.value) for keyword in node.keywords]
    for unit, value in given:
        amount = base.constant_value(value)
        if not isinstance(amount, (int, float)) and is_counted(value, parents):
            continue
        if not isinstance(amount, (int, float)) or unit in IN_DAYS and abs(amount) * IN_DAYS[unit] >= FAR:
            return True
    return False


def is_day_in_utc(node, parents):
    """order.created_at.date(): a moment of the database is in UTC too, so both days are counted in one way."""
    node = only_value(node, parents) or node
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "date" and not node.args and not LOCAL.search(ast.unparse(node.func.value))


def is_parameter(name, node, parents):
    """A caller gives the value, and where it comes from is not known here."""
    function = holder_of(node, parents, DEFS_AROUND)
    return function is not None and any(isinstance(item, ast.arg) and item.arg == name for item in ast.walk(function.args))


def only_value(node, parents):
    """What a name of the function was assigned, when that happens once; None otherwise."""
    function = holder_of(node, parents, DEFS_AROUND) if isinstance(node, ast.Name) and not is_parameter(node.id, node, parents) else None
    given = [item for item in ast.walk(function) if isinstance(item, ast.Name) and item.id == node.id and not isinstance(item.ctx, ast.Load)] if function is not None else []
    owner = parents.get(given[0]) if len(given) == 1 else None
    return owner.value if isinstance(owner, ast.Assign) else None


def names_a_file(node):
    text = base.constant_value(node)
    return isinstance(text, str) and bool(FILE_NAME.search(text))


def sets_zone(source):
    """timezone.activate() or override() under any name the module goes by: then each request may have a zone of its own."""
    names = "|".join(sorted({"timezone", *ALSO_TIMEZONE.findall(source)}))
    return bool(IMPORTS_SETTER.search(source) or re.search(r"\b(?:" + names + r")\s*\.\s*(?:activate|override)\s*\(", source))
