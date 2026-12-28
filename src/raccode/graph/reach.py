"""What reaches a definition through any number of steps: which tests run it, how one definition leads to another.

A step goes from a definition to those that use it. Besides calls these are the ways of a framework: a request to the address of a
view, a setting that names a middleware, a signal, a task, a tag of a template, a fixture."""
import json
import re
from collections import Counter, deque

from raccode.graph.query import CERTAIN, FUNCTION_KINDS, MODELS, POSSIBLE, WHY_BELOW, WHY_GIVEN, WHY_TEXT, is_test
from raccode.graph.record import CALL, IMPORT, PARAMETER, STRING, TEMPLATE, identity

LIKELY = "likely"    # one of the classes below, whoever got the function, the library that calls it back
ORDER = {CERTAIN: 0, LIKELY: 1, POSSIBLE: 2}

LIMIT = 2500         # definitions looked at before the answer is «too many ways»
CLIENTS = tuple(identity(name) for name in (
    "django.test.client.Client", "django.test.client.AsyncClient", "rest_framework.test.APIClient", "starlette.testclient.TestClient",
    "fastapi.testclient.TestClient", "flask.testing.FlaskClient", "httpx.Client", "httpx.AsyncClient", "httpx._client.Client", "httpx._client.AsyncClient"))
MODEL_SIGNALS = {"pre_init", "post_init", "pre_save", "post_save", "pre_delete", "post_delete", "m2m_changed"}
REQUESTS = ("get", "post", "put", "patch", "delete", "head", "options", "generic", "request")
SETUP = {"setUp", "setUpClass", "setUpTestData", "asyncSetUp", "tearDown", "tearDownClass", "asyncTearDown", "setup_method", "teardown_method",
         "setup_class", "teardown_class", "setup_module", "_callTestMethod", "run"}
MODULE_SETUP = {"setUpModule", "tearDownModule", "setup_module", "teardown_module", "setup_function", "teardown_function"}   # of a file of tests
VIEW_TEMPLATE = re.compile(r"/([a-z0-9]+)(?:_(?:list|detail|form|confirm_delete|create_form|update_form)|_archive\w*)\.html$")
PART = re.compile(r"<[^>]*>|\(\?P<\w+>[^()]*(?:\([^()]*\)[^()]*)*\)|\([^()]*\)|\{[^}]*\}")


def segments_of(route):
    """Parts of the address of a route: a text, or None for one with a parameter; "**" for a parameter that takes slashes too."""
    text = re.sub(r"<path:[^>]*>|\{\w+:path\}|\(\?P<\w+>\.[*+]\)", "**", route)
    if "(" in text or "^" in text or "\\" in text:   # a regular expression
        text = PART.sub("<>", text.replace("^", "").replace("$", "")).replace("/?", "/").replace("\\", "")
    parts = [part for part in text.split("/") if part]
    return ["**" if "**" in part else None if PART.search(part) else part for part in parts]


def leads_to(route, asked, deeper=False):
    """Does the path of a request lead to a route? {} in it stands for any part. deeper: a router adds its own endings.
    A path that starts with {}/ has an unknown beginning: its end is compared with the end of the route."""
    parts = [part for part in asked.split("/") if part]
    if asked.startswith("{}/"):
        parts = parts[1:]
        if deeper:
            return bool(route) and route[-1] in parts and route[-1] is not None
        route = route[-len(parts):]
        if not any(part in parts for part in route if part and part != "**"):
            return False
    for index, part in enumerate(route):
        if part == "**":
            return True
        if index >= len(parts):
            return False
        given = parts[index]
        if part is not None and part != given and not ("{}" in given and re.fullmatch(".*".join(map(re.escape, given.split("{}"))), part)):
            return False
    return len(parts) == len(route) or deeper


class Reach:
    def __init__(self, graph):
        self.graph = graph
        self._addresses = self._requests = self._elsewhere = self._models = None
        self._owners, self._parts, self._rare = {}, {}, {}

    # ---- requests ----
    @property
    def addresses(self):
        """[(text of a path, scope, file, line)] of the requests that tests write as a text."""
        if self._addresses is None:
            rows = self.graph.connection.execute("SELECT note, src, file, line FROM link WHERE kind='address'").fetchall()
            self._addresses = [row for row in rows if row[2] not in self.graph.dead and is_test(self.graph.path_of(row[2]))]
        return self._addresses

    @property
    def requests(self):
        """Definitions that send a request with a test client."""
        if self._requests is None:
            graph, found = self.graph, {}
            for name in REQUESTS:
                for record in graph.records(name):
                    if record[3] == CALL and record[7] in CLIENTS or record[3] == CALL and not record[7] and is_test(graph.path_of(record[0])):
                        found[record[0], record[5]] = None
            self._requests = [graph.scope(file, index) for file, index in found]
        return self._requests

    @property
    def asked_elsewhere(self):
        """[(path, definition)] of the requests no route of the project answers: pages of a library, such as /admin/."""
        if self._elsewhere is None:
            graph = self.graph
            routes = []
            for source, file, note in graph.connection.execute("SELECT src, file, note FROM link WHERE kind='route'").fetchall():
                if file not in graph.dead:
                    pattern, _name, kind = json.loads(note)
                    routes += [(segments_of(prefix + (pattern or "")), kind == "viewset") for prefix in graph.prefixes(source)]
            self._elsewhere = [(text, self.owner_of_line(graph.by_id(source), file, line)) for text, source, file, line in self.addresses
                               if text[0] == "/" and not any(leads_to(route, text, deeper) for route, deeper in routes)]
        return self._elsewhere

    def asked(self, node):
        """Definitions that ask for the address of a view, by the text or by the name of the route."""
        graph = self.graph
        for address, name, kind, _place in graph.routes(node):
            route = segments_of(address)
            for text, source, file, line in self.addresses:
                if leads_to(route, text, kind == "viewset"):
                    yield self.owner_of_line(graph.by_id(source), file, line), CERTAIN if text[0] == "/" else LIKELY, "asks for " + text
            for route in self.names_of_router(node, name, address) if kind == "viewset" else (name,) if name else ():
                for scope, state, why in self.named_by_text(route, "route " + route):
                    if is_test(scope.path):   # a link in a template or a redirect does not run the view
                        yield scope, state, why

    def names_of_router(self, node, name, address):
        """order-list, order-detail, order-close: a router takes the beginning from basename, else from the model of the queryset."""
        graph = self.graph
        models = [graph.by_id(target) for _source, target, _file, _line, note in graph.links("part", "src", node.id) if note == "queryset"]
        bases = [name] if name else [address.strip("/").rpartition("/")[2]] + [model.name.lower() for model in models if model is not None]
        ends = ["list", "detail"] + [item.name.replace("_", "-") for item in self.parts(node.id, node.file)
                                     if any(word and word.rpartition(".")[2] == "action" for word in item.data.get("d", ()))]
        return ["{}-{}".format(base, end) for base in bases for end in ends]

    def named_by_text(self, text, why, state=CERTAIN):
        for record in self.graph.records(text):
            if record[3] in (STRING, TEMPLATE):
                yield self.owner_of_line(self.graph.scope(record[0], record[5]), record[0], record[1]), state, why

    # ---- one step ----
    def users(self, node):
        """[(definition, state, why)] of what uses the definition directly, and reasons that hide more."""
        graph, found, hidden = self.graph, [], []
        if node.kind == "module":
            for source, _target, _file, _line, _note in graph.links("import", "dst", node.id):
                found.append((graph.by_id(source), POSSIBLE, "imports it"))
            command = re.search(r"/management/commands/(\w+)\.py$", "/" + node.path)
            if command:
                found += self.named_by_text(command.group(1), "command")
            return found, hidden
        answer = graph.callers(node) if node.kind in FUNCTION_KINDS else graph.uses(node)
        rare = node.kind in ("method", "attribute") and self.is_rare(node.name)
        for place in answer.places:
            if place.kind != IMPORT and place.reason != "decorator":   # the decorator runs what it wraps, but the others it wraps do not lead here
                likely = place.reason == WHY_BELOW or place.kind == TEMPLATE and rare
                found += [(item, LIKELY if likely else place.state, place.reason) for item in self.both(place)]
        for reason, places in answer.hidden:
            if places and node.kind in FUNCTION_KINDS + ("class",) and reason != WHY_GIVEN:   # it names the class, not a call
                if reason == WHY_TEXT and (node.kind != "method" or answer.places):   # a common word leads everywhere
                    hidden.append((reason, places))
                    continue
                found += [(item, LIKELY, reason) for place in places if place.reason != "decorator" for item in self.both(place)]
                found += [(place.scope, LIKELY, reason) for place in places if place.scope.kind == "class"]   # default=make_code runs when an object is made
                if any(self.in_settings(place) for place in places):
                    found += [(scope, LIKELY, "every request") for scope in self.requests]
                if reason != "named by a text":
                    hidden.append((reason, places))
            else:
                hidden.append((reason, places))
        # who makes the object is known from the class, whom the runner of tests prepares from the class or the file
        known = node.name in ("__init__", "__new__", "__post_init__") or is_test(node.path) and node.name in SETUP | MODULE_SETUP
        if answer.outside and not known:
            hidden.append((answer.outside[0], []))
        if answer.limits:
            hidden.append(("a name made at run time on an object that is not known", answer.limits))
        if node.name in ("__init__", "__new__", "__post_init__") and node.parent:
            found.append((graph.by_id(node.parent), CERTAIN, "makes the object"))
        if node.kind == "class":
            around = graph.by_id(node.parent)
            if around is not None and around.kind == "class":   # class Meta
                found.append((around, LIKELY, "a class inside it"))
            if any(name and name.rpartition(".")[2] == "register" for name in node.data.get("d", ())):
                found += [(scope, LIKELY, "asks for a page of a library: " + text) for text, scope in self.asked_elsewhere]
                hidden.append(("given to a library by a decorator", []))
            for source, _target, _file, _line, note in graph.links("part", "dst", node.id):
                found.append((graph.by_id(source), CERTAIN, note))
            path = node.path
            if "/management/commands/" in "/" + path and node.name == "Command":
                found.append((graph.file_node(path), CERTAIN, "command"))
        if node.kind in FUNCTION_KINDS or node.kind == "class":
            found += self.asked(node)
        for _source, target, _file, _line, _note in graph.links("wraps", "src", node.id):
            found.append((graph.by_id(target), CERTAIN, "decorated"))
        if node.kind == "method" and node.name not in SETUP and (
                graph.library_calls(node) or not answer.places and graph.called_by_name(node) or node.name.startswith("__") and node.name.endswith("__")):
            owner = graph.by_id(node.parent)
            if owner is not None:
                found += [(item, LIKELY, "a library calls it") for item in [owner] + graph.subclasses(owner)[0]]
        elif node.kind == "attribute" and node.parent and not answer.places:   # serializer_class: read by the library
            found.append((graph.by_id(node.parent), LIKELY, "a library reads it"))
        elif node.kind == "template":
            found += self.generic_views(node)
        if node.kind == "function" and "." in node.qual:
            found.append((graph.by_id(node.parent), CERTAIN, "defined in it"))
        if any(name and name.endswith("fixture") for name in node.data.get("d", ())):
            for record in graph.records(node.name):
                if record[3] == PARAMETER:
                    found.append((graph.scope(record[0], record[5]), CERTAIN, "fixture"))
            found += self.named_by_text(node.name, "fixture", POSSIBLE)
        for _source, target, file, _line, note in graph.links("signal", "dst", node.id):
            found += self.senders(note, hidden)
        return [item for item in found if item[0] is not None], hidden

    def generic_views(self, node):
        """Views of a model take "shop/order_detail.html" without writing the name."""
        match = VIEW_TEMPLATE.search(node.name)
        if match is None:
            return
        for model in self.models:
            if model.name.lower() == match.group(1):
                for place in self.graph.uses(model).places:
                    if place.scope.kind == "class" and self.around(place).name in ("model", "queryset"):
                        yield place.scope, LIKELY, "the name of a template of its model"

    def is_rare(self, name):
        """{{ channel.is_editable }}: with a few definitions of the name in the project it is most likely one of them."""
        if name not in self._rare:
            row = self.graph.connection.execute("SELECT count(*) FROM node WHERE name=? AND kind IN ('method', 'attribute')", (name,)).fetchone()
            self._rare[name] = row[0] <= 3
        return self._rare[name]

    def in_settings(self, place):
        """A text at the level of a module that holds the settings of Django."""
        if place.scope.qual:
            return False
        return self.graph.holds_settings(place.scope.file)

    def senders(self, note, hidden):
        """What sends the signal: the places with a signal of the project; the model, or every model, with one of the ORM."""
        signal, sender = json.loads(note)
        why, name = "signal " + signal, signal.rpartition(".")[2]
        own = [(node, CERTAIN, why) for node in self.graph.nodes("name=? AND kind='constant'", (name,))]
        model = self.graph.by_id(identity(sender)) if sender and "::" in sender else None
        if model is not None:
            own.append((model, LIKELY, why))
        elif not own and name in MODEL_SIGNALS:
            own += [(model, LIKELY, why) for model in self.models]
        if not signal or "::" not in signal:
            hidden.append((why + ": a library sends it", []))
        return own

    @property
    def models(self):
        if self._models is None:
            found = {number: self.graph.by_id(number) for base in MODELS for number in self.graph.below(base)}
            self._models = [node for node in found.values() if node is not None]
        return self._models

    def around(self, place):
        """The definition a place belongs to; at the level of a module or a class the name that gets the value."""
        return self.owner_of_line(place.scope, place.scope.file, place.line)

    def both(self, place):
        """self.total = compute(): those who read the attribute depend on the call, and those who run the method run it."""
        owner = self.around(place)
        return (owner,) if owner is place.scope or place.scope is None or place.scope.kind != "method" else (owner, place.scope)

    def owner_of_line(self, scope, file, line):
        if scope is None or scope.kind not in ("module", "class", "method"):
            return scope
        key = scope.id, line
        if key not in self._owners:
            self._owners[key] = self.find_owner(scope, file, line)
        return self._owners[key]

    def find_owner(self, scope, file, line):
        if scope.kind == "method":   # self.url = "/orders/": those who read the attribute ask for it
            kept = [item for item in self.parts(scope.parent, file) if item.kind == "attribute" and item.line <= line <= item.last]
            return kept[-1] if kept else scope
        parts = self.parts(scope.id, file)
        inside = [item for item in parts if item.line <= line <= item.last]
        if inside:
            return inside[-1]
        after = next((item for item in parts if item.line > line), None)   # @register.inclusion_tag("cards/order.html")
        return after if after is not None and after.data.get("l", line + 1) <= line else scope

    def parts(self, number, file):
        """The definitions inside a module or a class."""
        if number not in self._parts:
            self._parts[number] = self.graph.nodes("file=? AND parent=?", (file, number))
        return self._parts[number]

    # ---- many steps ----
    def walk(self, node, stop=None, limit=POSSIBLE):
        """Goes outwards from the definition, the surest steps first; no step weaker than the limit. Returns
        ({id: (node, state, previous id, why)}, {reason that hides more: places})."""
        seen, hidden, waiting = {}, {}, {CERTAIN: deque([(node, None, "")]), LIKELY: deque(), POSSIBLE: deque()}
        while len(seen) <= LIMIT:
            state = next((state for state in ORDER if waiting[state]), None)
            if state is None:
                return seen, hidden
            current, before, why = waiting[state].popleft()
            if current.id in seen:
                continue
            seen[current.id] = (current, state, before, why)
            if stop is not None and stop(current):
                continue
            users, reasons = self.users(current)
            if not users and not (is_test(current.path) and current.name in SETUP | MODULE_SETUP):
                reasons.append(("no use of it is known", []))
            for reason, places in reasons:
                hidden.setdefault(reason, []).append((current, places))
            for user, how, why in users:
                now = max(state, how, key=ORDER.get)
                if user.id in seen:
                    continue
                if ORDER[now] > ORDER[limit]:
                    hidden.setdefault("weaker steps are left out: " + why, []).append((user, []))
                else:
                    waiting[now].append((user, current.id, why))
        hidden["too many ways lead to it"] = []
        return seen, hidden

    def is_test_case(self, node):
        return node.kind in FUNCTION_KINDS and node.name.startswith("test") and is_test(node.path)

    def tests(self, node, limit=LIKELY):
        """([(test, state)], hidden reasons): tests that run the definition or may run it, the surest and the nearest first."""
        found, hidden = self.ranked_tests(node, limit)
        return [(test, state) for test, state, _steps in found], hidden

    def ranked_tests(self, node, limit=LIKELY):
        """([(test, state, steps)], hidden reasons). steps: 1 for a test that uses the definition itself, 2 through one other, ..."""
        seen, hidden = self.walk(node, self.is_test_case, limit)
        found, steps = {}, {}
        for number, (item, state, before, _why) in seen.items():   # the one before stands earlier in seen
            steps[number] = steps[before] + 1 if before is not None else 0
            if self.is_test_case(item):
                tests, away = (item,), steps[number]
            elif item.kind == "method" and is_test(item.path) and item.name in SETUP:
                tests, away = self.tests_of_class(item), steps[number] + 1
            elif item.kind == "function" and is_test(item.path) and item.name in MODULE_SETUP:
                tests, away = self.tests_of_file(item.file), steps[number] + 1
            else:
                continue
            for test in tests:
                if test.id not in found or (ORDER[state], away) < (ORDER[found[test.id][1]], found[test.id][2]):
                    found[test.id] = (test, state, away)
        rows, seen = sorted(found.values(), key=lambda row: (ORDER[row[1]], row[2], row[0].path, row[0].line)), Counter()
        places = []
        for number, (test, state, away) in enumerate(rows):   # equal ones: one of each class, then the second of each; the reader takes the first few
            group = state, away, test.path, test.parent
            places.append((ORDER[state], away, seen[group], number))
            seen[group] += 1
        return [rows[place[3]] for place in sorted(places)], hidden

    def count_of_tests(self):
        """How many tests the project has."""
        graph = self.graph
        rows = graph.connection.execute("SELECT file, count(*) FROM node WHERE name>='test' AND name<'tesu' AND kind IN ('function', 'method') GROUP BY file")
        return sum(count for file, count in rows.fetchall() if file not in graph.dead and is_test(graph.path_of(file)))

    def tests_of_file(self, file):
        return [item for item in self.graph.nodes("file=? AND name>='test' AND name<'tesu'", (file,)) if self.is_test_case(item)]

    def tests_of_class(self, node):
        """Every test of the class and of the classes below it: setUp runs before each."""
        for number in self.graph.below(node.parent):
            order = self.graph.order(number)
            for owner in order[0] if order else ():
                above = self.graph.by_id(owner)   # None: a class of a library
                for item in self.parts(owner, above.file) if above is not None else ():
                    if item.kind == "method" and item.name.startswith("test"):
                        yield item

    def path(self, source, target, limit=POSSIBLE):
        """[(node, why)] from the definition that uses to the one that is used, or None."""
        seen, _hidden = self.walk(target, lambda node: node.id == source.id, limit)
        if source.id not in seen:
            return None
        steps, number = [], source.id
        while number is not None:
            node, _state, before, reason = seen[number]
            steps.append((node, reason))
            number = before
        return steps
