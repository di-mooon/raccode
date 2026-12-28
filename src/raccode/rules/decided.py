"""Lines that never run because the callers or the called function have decided the condition: the proofs of ALREADY_CHECKED/never-runs-for-any-caller
and its neighbours.

    decided = Decided(known)                            # rules.already_there.AlreadyThere: model, engine, wrappers, callers
    for one in decided.checks("app/views.py", lines):   # Decision(path, line, function, test, answer, kind, by, dead, places)
        ...

The function is read on every way (flow/ways.py) three times: with nothing known, with what the called functions give and make sure of, with what
all callers give and have asked. A condition that has two answers in the first reading and one in a later one is decided outside of the function. It
is told only when code never runs because of it: `x if y else z` or one part of a condition with one answer is true and not worth a change."""
import re
from collections import namedtuple

from raccode.copied_code import is_copied_code
from raccode.core import MIGRATION_FILE_PATTERN, is_test_file, read_text, run_git
from raccode.facts import TEACHING_PATH_PATTERN
from raccode.surely_unused import COPIED_PATTERN
from raccode.rules.handled import is_log
from raccode.flow.api import dotted
from raccode.flow.possible import (
    ANYTHING, IMPOSSIBLE, NOTHING_BUT_NONE, NOT_NONE, YES_OR_NO, Possible, both, either, made_of, number_from,
)
from raccode.flow.project import KEPT_MODULE_TEXT, own_node
from raccode.flow.ways import (
    ANY_ATTRIBUTE, CONTAINER_CHANGES, CONTAINERS, PLAIN_TYPES, LOCKED_CONTEXT, READING_METHODS, SAFE_FUNCTIONS, WHOLE_OBJECT_CHANGES, Body, Known, TooManySteps, Ways, end_of, on_either_way,
    name_of_function, parts_of, start_of, with_any_content,
)
from raccode.model.base import ExternalClass
from raccode.model.reach import reach_of
from raccode.rules.already_there import is_access_test
from raccode.syntax import ast

# kind: "callers", "one-value" (a parameter with one value), "callee" (what a called function gives), "before" (an earlier call; what a decorator has asked is told by already_there), "together"
Decision = namedtuple("Decision", "path line function test answer kind by dead places")

DEPTH_OF_CALLERS = 2
DEPTH_OF_RESULTS = 4
MOST_CALLS_READ = 40
MOST_LINES = 10 ** 6             # of a module, which has no end
MOST_DEFINITIONS_READ = 8
MOST_BODIES_BELOW = 40            # functions below a call that are asked what they change
STEPS_OF_A_REVIEW = 250_000        # statements and expressions read for one change, some ten seconds; what is left is named in the report
# Classes of libraries whose objects count as true
ALWAYS_TRUE = {"object", "BaseException", "Exception", "ABC", "Generic", "Protocol", "Enum", "Model", "BaseModel", "TestCase", "Thread", "Form", "ModelForm", "Serializer", "ModelSerializer", "View"}
MAY_BE_EMPTY = re.compile(r"IntEnum|StrEnum|Flag|List|Dict|Mapping|Sequence|Set|Collection|Counter|String|Decimal|^(deque|dict|list|set|tuple|int|str|float|bytes|timedelta)$|Response")
OWN_BODY_DECORATORS = {"staticmethod", "classmethod", "wraps", "abstractmethod", "override", "final", "atomic", "sync_to_async"}
KEPT_RESULT_DECORATORS = OWN_BODY_DECORATORS | {"cache", "lru_cache", "cached_property", "property"}
PROPERTY_PATTERN = re.compile(r"@property\s+(?:@[^\n]*\n\s*)*(?:async\s+)?def\s+(\w+)")
LESSON = re.compile(r"(?:^|/)(?:day|lesson|chapter|week|lecture|homework)[-_]?\d+[^/]*/", re.IGNORECASE)
TELLING_WORD = 5   # "company" of company_id; "now" and "text" are in any sentence
MAY_BE_NONE = re.compile(r"Optional|\bNone\b")
MEMBERS_BY_COMPUTED_NAME = re.compile(r"setattr\((?:self|cls)\s*,\s*[^\"'\s]|\b(?:self|cls)\.__dict__\.update|\b(?:self|cls)\.__dict__\[[^\"']|vars\((?:self|cls)\)\.update|__setattr__\((?:self|cls)\s*,\s*[^\"'\s]|def __getattribute__")
COMPUTED_NAME = re.compile(r"getattr\(\s*([\w.]+)\s*,\s*[^\"'\s]")
COPY_OF_A_LIBRARY = re.compile(r"(^|/)\w[\w.-]*-\d+(\.\d+)+/")          # ext/pysaml2-7.3.1/src/saml2/validate.py
BUILD_SWITCH = re.compile(r"\bDEBUG\b|TYPE_CHECKING")
TYPE_QUESTIONS = {"isinstance", "callable", "hasattr", "issubclass"}
ADDRESSES = {"path", "re_path", "url", "add_url_rule", "add_api_route"}
PURE_MODULES = ("os.path.", "math.", "re.", "json.dumps", "logging.", "hashlib.", "decimal.", "datetime.", "uuid.", "operator.", "string.", "django.utils.timezone.", "django.utils.translation.")
DOCUMENTS = ("*.md", "*.mdx", "*.rst", "*.html", "*.ipynb")
TOLD_OF_NOTHING = re.compile(r"\b(?:none|empty|missing|unknown|not found)\b", re.IGNORECASE)
OUTSIDE_MODULES = {"requests", "httpx", "aiohttp", "subprocess", "shutil"}
OUTSIDE_WORK = {"execute", "executemany", "fetchall", "fetchone", "fetch", "scalars", "save", "bulk_create", "bulk_update", "delete", "unlink", "rmtree", "commit", "urlopen", "send", "publish"}
QUERY_METHODS = {"filter", "exclude", "all", "order_by", "select_related", "prefetch_related", "distinct", "annotate", "only", "defer", "values", "values_list",
                 "select_for_update", "using"}
NEVER_RETURN = {"sys.exit", "os._exit", "os.abort", "builtins.exit", "builtins.quit", "flask.abort", "bottle.abort", "werkzeug.exceptions.abort", "pytest.fail", "pytest.skip"}
ANY_TEXT, ANY_LIST = made_of("str", false=True), made_of("list", false=True)
LIBRARY_RESULTS = {
    **{"builtins." + name: made_of(name, false=True) for name in ("int", "float", "str", "list", "dict", "set", "tuple", "frozenset", "range", "bytes")},
    **{"builtins." + name: YES_OR_NO for name in ("bool", "isinstance", "issubclass", "callable", "hasattr", "any", "all")},
    **{"builtins." + name: made_of(name) for name in ("enumerate", "zip", "super", "type")},
    **{name: made_of("datetime") for name in ("datetime.datetime.now", "datetime.datetime.utcnow", "django.utils.timezone.now")},
    **{name: ANY_TEXT for name in ("builtins.repr", "os.path.join", "os.path.basename", "os.path.dirname")},
    **{name: YES_OR_NO for name in ("os.path.exists", "os.path.isfile", "os.path.isdir")},
    **{"collections." + name: made_of("dict", false=True) for name in ("defaultdict", "OrderedDict", "Counter")},
    "builtins.len": number_from(0), "builtins.sorted": ANY_LIST, "builtins.open": made_of("file"), "builtins.round": NOT_NONE,
    "django.shortcuts.get_object_or_404": made_of("row"), "django.shortcuts.get_list_or_404": made_of("list"), "datetime.date.today": made_of("date"),
    "decimal.Decimal": made_of("Decimal", false=True), "datetime.timedelta": made_of("timedelta", false=True), "pathlib.Path": made_of("Path"), "re.compile": made_of("Pattern"),
    "uuid.uuid4": made_of("UUID"), "os.listdir": ANY_LIST, "os.getcwd": made_of("str"), "os.path.abspath": made_of("str"), "logging.getLogger": made_of("Logger"),
    "time.time": made_of("float"), "json.dumps": made_of("str"),
}
TEXT_RESULTS = {**{name: ANY_TEXT for name in ("strip", "lower", "upper", "replace", "join", "format", "title", "rstrip", "lstrip")}, "split": made_of("list"),
                "splitlines": ANY_LIST, "startswith": YES_OR_NO, "endswith": YES_OR_NO, "encode": made_of("bytes", false=True)}
# What a reading may use. SINGLE: also the parameters that have one value in the whole program
RESULT, AFTER, WRAPPERS, CALLERS, SINGLE = "result", "after", "wrappers", "callers", "single"
FROM_CALLED = frozenset((RESULT, AFTER))


class Decided:
    """Answers for the functions of one project. unread: functions left out because they are too large or the steps of the review were spent."""

    def __init__(self, known, steps=STEPS_OF_A_REVIEW):
        self.known, self.model, self.engine = known, known.model, known.engine
        self.allowed, self.steps_left, self.unread = frozenset(), steps, []
        self._answers, self._at_work, self._behind = {}, set(), None

    def kept(self, make, *mark):
        """The answer to a question that was asked before."""
        mark = (make.__qualname__, *mark)      # with the function around it: two questions may have one short name
        if mark not in self._answers:
            self._answers[mark] = make()
        return self._answers[mark]

    # ---- findings

    def checks(self, path, lines=None, kinds=("asked", "callers", "callee")):
        """[Decision] for the conditions on these lines."""
        module = self.engine.module(path)
        if module is None or is_test_file(path) or MIGRATION_FILE_PATTERN.search(path) or COPY_OF_A_LIBRARY.search(path):
            return []
        found = []
        for function in module.functions:
            tests = [node for node in module.scope_nodes(function, ast.If) if lines is None or any(line in lines for line in range(node.lineno, node.test.end_lineno + 1))]
            if tests:
                found += self.of_function(Body(module, function), tests, kinds)
        return sorted(found, key=lambda one: one.line)

    def worth_reading(self, path, kinds):
        """[(worth, path, place of the function in its module)]: the functions of a file that one of the kinds may decide, told by their text alone."""
        module = self.engine.module(path)
        if module is None or is_test_file(path) or MIGRATION_FILE_PATTERN.search(path) or COPY_OF_A_LIBRARY.search(path):
            return []
        found = []
        for place, function in enumerate(module.functions):
            tests = module.scope_nodes(function, ast.If)
            worth = self._worth(Body(module, function), tests, kinds) if tests else None
            if worth is not None:
                found.append((worth, path, place))
        return found

    def in_order_of_worth(self, waiting, kinds, age=None):
        """[Decision] for these functions (worth_reading). The ones that most often have an answer come first: whatever the steps of the review do not reach is the less likely part. age: {path: number}, of equal ones those of a low number go first."""
        found = []
        for _worth, path, place in sorted(waiting, key=lambda one: (one[0], age.get(one[1], len(age)), *one[1:])) if age else sorted(waiting):
            self._forget_answers()
            self.engine.relax(path)
            module = self.engine.module(path)
            body = Body(module, module.functions[place])
            try:
                found += self.of_function(body, module.scope_nodes(body.node, ast.If), kinds)
            except RecursionError:
                continue                        # too deep to follow: the others keep their findings
        return sorted(found, key=lambda one: (one.path, one.line))

    def _forget_answers(self):
        """In a giant project, between two functions: the answers name modules, and with them the trees of all files would stay."""
        if self.model.project.share < 1 and self.engine.text_gone > KEPT_MODULE_TEXT:
            self._answers.clear()
            self.engine.text_gone = 0

    def _worth(self, body, tests, kinds):
        """0 for a private function that asks about what it was given, 1 for any other that a kind may decide, None when no kind can."""
        asked = self._questions(body, tests)
        if any(self._may_depend(body, leaf, "callers") and is_sure_question(body, leaf) for leaf in asked):
            return 0
        return 1 if any(self._may_depend(body, leaf, kind if kind == "callee" else "callers") for leaf in asked for kind in kinds) else None

    def _questions(self, body, tests):
        """{part of a condition: its if} where an answer that is always the same would leave dead lines."""
        asked = {}
        for node in tests:
            for leaf in leaves(node.test) if self._is_worth_asking(body, node) else ():
                if any(self.dead_lines(body, node, leaf, answer) for answer in (True, False)):
                    asked[leaf] = node
        return asked

    def of_function(self, body, tests, kinds):
        if self.steps_left <= 0:
            self.unread.append((body.module.path, body.line, body.name))
            return []
        asked = self._questions(body, tests)
        decided = self._decided_outside(body, asked, kinds) if asked else {}
        found = [self._decision(body, asked[leaf], leaf, answer, kind) for leaf, (answer, kind) in decided.items()]
        return [one for one in found if one is not None and one.kind in kinds]

    def _decided_outside(self, body, asked, kinds):
        """{leaf: (answer, kind)}."""
        found = {}
        for kind, allowed in (("callee", {RESULT}), ("before", FROM_CALLED), ("callers", FROM_CALLED | {CALLERS}),
                              ("one-value", {SINGLE}), ("together", FROM_CALLED | {CALLERS, SINGLE, WRAPPERS})):
            wanted = kind in kinds or kind == "callers" and not {"asked", "callers-hint"}.isdisjoint(kinds)
            left = [leaf for leaf in asked if leaf not in found and self._may_depend(body, leaf, kind)] if wanted else []
            if kind == "callers" and "callers-hint" not in kinds:
                left = [leaf for leaf in left if kind in kinds and is_sure_question(body, leaf) or "asked" in kinds and any(self._is_asked_by_every_caller(body, leaf, self.dead_lines(body, asked[leaf], leaf, answer)) for answer in (True, False))]
            if left and kind == "one-value":
                left = [leaf for leaf in left if not self._sources(body, leaf)[0].isdisjoint(self.constants_given(body, DEPTH_OF_CALLERS))]
            if left and kind == "callee":
                left = [leaf for leaf in left if self._has_an_answer_from_below(body, leaf)]
            if not left or CALLERS in allowed and not self.callers(body)[0]:
                continue
            behind = frozenset(id(call) for leaf in left for call in self._calls_behind(body, leaf)) if kind == "callee" else None
            answers = self._answers_with(body, frozenset(allowed), behind)
            if answers is None:              # too large: it does not get smaller with more questions
                break
            told = [leaf for leaf in left if len(answers.get(leaf, ())) == 1]
            if told:
                own = self._answers_with(body, frozenset(), behind) or {}
            found.update({leaf: (next(iter(answers[leaf])), kind) for leaf in told if len(own.get(leaf, ())) == 2})
        return found

    def _may_depend(self, body, leaf, kind):
        """Without a parameter, or without the result of a function of the project, behind the question it cannot be decided there: most
        functions are not read at all."""
        names, calls = self._sources(body, leaf)
        if kind in ("callers", "one-value"):
            return not names.isdisjoint(body.parameters + body.keyword_only)
        return kind != "callee" or any(self.files_of_definitions(name) or name in body.stored or self.is_imported(body, name) for name in calls)

    def constants_given(self, body, depth):
        """{parameter: the constant (ast) that every call of the function gives it}: written in the call, left to the default, or a parameter of the caller that
        has one value itself. Only the calls are looked at, no caller is read: what a caller has asked before is another kind."""
        def given():
            if depth <= 0 or len(self.model.files_with(body.name)) > 2 * MOST_CALLS_READ:
                return {}                    # save(): to list its calls alone reads half of the project
            found, sites = None, self.model.calls_named(body.name)
            if len(sites) > 2 * MOST_CALLS_READ or not any(isinstance(one, (tuple, ast.Constant, ast.Name, ast.UnaryOp))
                                                           for site in sites for one in (values_given_to(body, site.node) or {}).values()):
                return {}                    # no call by this name gives a constant: whose calls they are need not be asked
            for owner, call in self.callers(body)[0] if depth > 0 else ():
                values = {name: self._constant_of(owner, value, depth - 1) for name, value in (values_given_to(body, call) or {}).items()}
                values = {name: value for name, value in values.items() if value is not None}
                found = values if found is None else {name: value for name, value in found.items() if name in values and is_same_constant(value, values[name])}
                if not found:
                    return {}
            return found or {}
        return self.kept(given, body.mark, depth)

    def _constant_of(self, owner, value, depth):
        value = value[0] if isinstance(value, tuple) else value              # a tuple: the default
        if isinstance(value, ast.Name) and value.id in owner.parameters + owner.keyword_only and value.id not in owner.given_to:
            return self.constants_given(owner, depth).get(value.id)
        if isinstance(value, ast.UnaryOp) and isinstance(value.op, ast.USub) and isinstance(value.operand, ast.Constant):
            return value
        return value if isinstance(value, ast.Constant) else None

    def _has_an_answer_from_below(self, body, leaf):
        """One of the functions behind the question gives less than anything: only then the lines around the question are read."""
        before, self.allowed = self.allowed, frozenset({RESULT})
        try:
            return any(self._is_telling(body, call) for call in self._calls_behind(body, leaf))
        finally:
            self.allowed = before

    def _is_telling(self, body, call):
        target = self.target(body, call) if self.files_of_definitions(end_of(call.func)) or end_of(call.func) in body.stored or self.is_imported(body, end_of(call.func)) else None
        if not isinstance(target, Body):
            return False
        value = self._value_of_target(body, call, target)
        return value != ANYTHING and (value.constants is not None or not (value.none and value.true and value.false))

    @staticmethod
    def _calls_behind(body, leaf):
        seen, queue, found = set(), [leaf], []
        while queue:
            for part in ast.walk(queue.pop()):
                if isinstance(part, ast.Call):
                    found.append(part)
                elif isinstance(part, ast.Name) and part.id not in seen:
                    seen.add(part.id)
                    queue += body.given_to.get(part.id, ())
        return found

    @staticmethod
    def _sources(body, leaf):
        """(names, last names of the calls) that the value of the expression may come from, through every assignment of the function."""
        names, calls, queue = set(), set(), [leaf]
        while queue:
            for part in ast.walk(queue.pop()):
                if isinstance(part, ast.Call):
                    calls.add(end_of(part.func))
                elif isinstance(part, ast.Name) and part.id not in names:
                    names.add(part.id)
                    queue += body.given_to.get(part.id, ())
        return names, calls

    def _answers_with(self, body, allowed, behind=None):
        """behind: the calls whose results the questions depend on, only their functions are read; None: all."""
        mark = ("answers", body.mark, allowed, behind)
        if mark not in self._answers:
            self._answers[mark] = self._read_answers(body, allowed, behind)
        return self._answers[mark]

    def _read_answers(self, body, allowed, behind):
        before, self.allowed, self._behind = self.allowed, allowed, (body.mark, behind) if behind is not None else None
        try:
            trace = self.read(body, self.at_entry(body, DEPTH_OF_CALLERS))
        finally:
            self.allowed, self._behind = before, None
        if trace is None:
            self.unread.append((body.module.path, body.line, body.name))
            return None
        return trace.answers if not trace.is_unfinished else {}

    @staticmethod
    def _is_worth_asking(body, node):
        """Not a switch of the build, and no comment says why the question stands there."""
        if BUILD_SWITCH.search(ast.unparse(node.test)):
            return False
        lines = body.module.source.split("\n")
        above, below = lines[node.lineno - 2] if node.lineno > 1 else "", lines[node.lineno] if node.lineno < len(lines) else ""
        return not above.strip().startswith("#") and not below.strip().startswith("#") and not any("#" in line for line in lines[node.lineno - 1:node.test.end_lineno])

    @staticmethod
    def dead_lines(body, node, leaf, answer):
        """[statements] that never run when the leaf of the condition always has the answer."""
        whole = answer_of_whole(node.test, leaf, answer)
        if whole is None:
            return []
        if not whole:
            return node.body
        if node.orelse or not isinstance(node.body[-1], (ast.Return, ast.Raise, ast.Continue, ast.Break)):
            return node.orelse
        above = body.module.parent.get(id(node))            # the way after an if that always leaves
        block = next((part for part in (getattr(above, name, None) for name in ("body", "orelse", "finalbody")) if isinstance(part, list) and node in part), [])
        return block[block.index(node) + 1:] if block else []

    def _decision(self, body, node, leaf, answer, kind):
        """The finding, None when the condition has another purpose than its answer."""
        roots = {part.id for part in ast.walk(leaf) if isinstance(part, ast.Name)}
        behind = self._names_behind(body, roots) - roots
        if isinstance(leaf, ast.Call) and dotted(leaf.func) in TYPE_QUESTIONS or self._is_declared_optional(body, leaf) or any(
                self._is_declared_optional(body, ast.Name(name)) for name in behind):
            return None
        roots |= behind
        by, places = "", []
        if kind in ("callers", "one-value"):
            given = roots & set(body.parameters + body.keyword_only)
            before, self.allowed = self.allowed, FROM_CALLED | {CALLERS}
            facts, sites = self.from_callers(body, DEPTH_OF_CALLERS) if kind == "callers" else {}, self.callers(body)[0]
            self.allowed = before
            if kind == "callers" and (is_access_test(leaf) or any(name in body.defaults or self._may_be_none_by_type(body, name) for name in given)):
                return None                      # a default says: it may be left out; a check of rights stays where it is, whoever has asked before
            by = "; ".join("{} is {}".format(text, value.words()) for text, value in sorted(facts.items()) if parts_of(text)[0] & roots and " " not in text)
            if kind == "one-value":
                by = "; ".join("{} is {}".format(name, ast.unparse(value)) for name, value in sorted(self.constants_given(body, DEPTH_OF_CALLERS).items()) if name in roots)
            places = [(owner.module.path, call.lineno) for owner, call in sites if not is_test_file(owner.module.path)]
            if kind == "one-value" and (any(self._is_an_offered_switch(body, name) for name in given) or is_copied_code(body.module.path) or TEACHING_PATH_PATTERN.search(body.module.path)
                                        or LESSON.search(body.module.path) or self._is_told_of(body, given)):
                return None
            if kind == "callers" and self._is_a_contract(body, node, leaf, answer):
                return None
        elif kind == "callee":
            made = self._made_by(body, leaf, roots)
            if made is None or is_place_to_override(made) or made.node.returns is not None and MAY_BE_NONE.search(ast.unparse(made.node.returns)) or self._is_replaced_in_tests(made.name):
                return None
            by, places = made.name, [(made.module.path, made.line)]
        dead = self.dead_lines(body, node, leaf, answer)
        if any(self.is_changed_from_outside(part.attr) for part in ast.walk(leaf) if isinstance(part, ast.Attribute)):
            return None
        if self._fills_itself(body, leaf, dead):
            return None
        if not dead or kind in ("callers", "one-value") and (self._is_found_by_name(body) or reach_of(self.model).is_given_away(self.model.function_info(body.node, body.module.path))):
            return None                          # asked last: it looks through the whole project
        above = body.module.parent.get(id(leaf))
        is_turned = isinstance(above, ast.UnaryOp)
        if kind == "callers" and dead and self._is_asked_by_every_caller(body, leaf, dead):
            kind = "asked"
        if kind == "callers" and not is_sure_question(body, leaf):
            if body.name.startswith("_") or TOLD_OF_NOTHING.search(ast.get_docstring(body.node) or "") or works_outside(body, dead[-1].end_lineno) or does_something(dead) \
                    or is_offered(self.model, body):
                return None                      # the last branch of a choice in a helper; an answer the text promises; a guard before a query, a request, a deletion
            kind = "callers-hint"
        return Decision(body.module.path, leaf.lineno, body.node, above if is_turned else leaf, answer != is_turned, kind, by, (dead[0].lineno, dead[-1].end_lineno), places)

    def _is_a_contract(self, body, node, leaf, answer):
        """if not customer_id: raise PaymentError(...): the function tells every later caller what it needs, before it does something. A private helper has no later callers."""
        dead = self.dead_lines(body, node, leaf, answer)
        if not dead:
            return False
        names = {part.id for part in ast.walk(leaf) if isinstance(part, ast.Name)}
        if isinstance(dead[-1], ast.Return) and isinstance(dead[-1].value, ast.Name) and dead[-1].value.id in names:
            return True                          # if not text: return text: what comes goes back, the rule of a function that changes a text
        about = ast.get_docstring(body.node) or ""
        return any(re.search(r"\bif\b[^.]{{0,20}}\b{}\b[^.]{{0,15}}\b(?:empty|none|missing)\b".format(re.escape(name)), about, re.IGNORECASE) for name in names) \
            or isinstance(dead[-1], ast.Raise) and (not body.name.startswith("_") or isinstance(leaf, ast.Compare) and isinstance(leaf.ops[0], (ast.In, ast.NotIn))) \
            or len(dead) > 1 and not body.name.startswith("_") and is_log(dead[0])     # log.warning("not a published release"); return

    def _is_told_of(self, body, names):
        """The other value is meant for later: # self._import(events, importing_courses=True) waits in a comment, the text of the function speaks of the company for
        company_id, another text of the module explains strings_only."""
        about = ast.get_docstring(body.node) or ""
        if COPIED_PATTERN.search(about) or any(re.search(r"\b{}".format(re.escape(word)), about, re.IGNORECASE) for name in names for word in re.split(r"_+", name) if len(word) >= TELLING_WORD):
            return True
        passed = {value.id: name for owner, call in self.callers(body)[0] for name, value in (values_given_to(body, call) or {}).items()
                  if name in names and isinstance(value, ast.Name) and value.id in owner.parameters + owner.keyword_only}
        texts = [row.partition("#")[2] for row in (read_text(body.module.path) or "").split("\n") if row.strip().startswith("#")]
        texts += [ast.get_docstring(function) or "" for function in body.module.functions]
        for name in sorted({*names, *passed}):
            usual = body.defaults.get(passed.get(name, name))
            given = re.compile(r"\b{}\s*=\s*([\w.'\"]+)".format(re.escape(name)))
            if any(value != (ast.unparse(usual) if isinstance(usual, ast.AST) else str(usual)) for text in texts for value in given.findall(text)):
                return True
        return False

    def _is_an_offered_switch(self, body, name):
        """The text of the function tells how to use the parameter, or a caller passes a variable it set by hand (UPLOAD = False, upload(UPLOAD)):
        somebody changes that line to get the other branch."""
        if re.search(r"\b{}\b".format(re.escape(name)), ast.get_docstring(body.node) or ""):
            return True
        for owner, call in self.callers(body)[0]:
            value = (values_given_to(body, call) or {}).get(name)
            if isinstance(value, ast.Name) and value.id not in owner.parameters + owner.keyword_only:
                return True
        return False

    def _is_asked_by_every_caller(self, body, leaf, dead):
        """if not jobs: return, and every call stands behind the same question of its caller. Only for a private helper of one file: a public function
        keeps its question for the next caller; so does the last branch of a choice, that nobody has asked about."""
        is_choice = isinstance(leaf, ast.Compare) and any(isinstance(part, ast.Constant) and part.value not in (None, "", 0) for one in leaf.comparators for part in ast.walk(one))
        if not body.name.startswith("_") or is_choice or not dead or not isinstance(dead[-1], (ast.Return, ast.Raise)):
            return False                         # before the callers are looked for: that reads the whole project
        sites = [(owner, call) for owner, call in self.callers(body)[0] if not is_test_file(owner.module.path)]
        return bool(sites) and all(owner.module.path == body.module.path and self._asks_about(body, owner, call, leaf) for owner, call in sites)

    def _asks_about(self, body, owner, call, leaf):
        """A condition of the caller above the call names what the function asks about."""
        given = values_given_to(body, call) or {}
        names = {name: ast.unparse(value) for name, value in given.items() if not isinstance(value, (tuple, ast.Constant))}
        read, seen = [leaf], set()
        for node in read:                        # pattern = self.pattern; if not pattern: the question is about self.pattern
            for name in sorted({part.id for part in ast.walk(node) if isinstance(part, ast.Name)} - seen - set(names)):
                seen.add(name)
                read += body.given_to.get(name, ())
        wanted = {renamed(text, names) for node in read for text in things_read(node) if re.split(r"\W", text)[0] in names} - {None}
        longest = {text for text in wanted if not any(other.startswith(text + ".") for other in wanted)}
        if self._can_answer_anew(body, longest):
            return False
        asked = set()
        for node in owner.module.scope_nodes(owner.node, ast.If, ast.While, ast.IfExp, ast.BoolOp, ast.comprehension):
            for test in node.ifs if isinstance(node, ast.comprehension) else node.values if isinstance(node, ast.BoolOp) else [node.test]:
                if test.lineno <= call.lineno:
                    asked |= things_read(test)
        return bool(longest) and longest <= asked

    def _can_answer_anew(self, body, texts):
        """job.late is a property that reads the clock; __bool__ counts; another thread empties self.jobs."""
        def counts():
            return any(isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) for name in ("__bool__", "__len__") for one in self.functions_named(name) for node in ast.walk(one.node))
        return any(self._is_a_property(part) for text in texts for part in re.findall(r"\.(\w+)", text)) or self.kept(counts) or any(
            text.startswith("self.") for text in texts) and re.search(r"\bthreading\b|\bThread\b|ThreadPool", body.module.source) is not None

    def _is_a_property(self, name):
        """Kept as yes or no: a usual name stands in hundreds of files, and a big project has no room for all of them as modules."""
        def among_them():
            return any("property" in decorator for one in self.functions_named(name) for decorator in one.decorators)
        return self.kept(among_them, name)

    def _is_found_by_name(self, body):
        """getattr(handlers, "on_" + kind): the module gives any of its functions."""
        def modules():
            found = set()
            for file in self.model.files:
                source = self.model.source(file) or ""
                for name in set(COMPUTED_NAME.findall(source)) if "getattr(" in source else ():
                    definition = self.model.global_name(file, name.split(".")[0])
                    if definition is not None and definition.kind == "module":
                        found.add(definition.file or definition.name)
            return found
        source = body.module.source
        return "globals()" in source or "sys.modules" in source or body.owner is None and body.module.path in self.kept(modules)

    def _is_replaced(self, name):
        """rates.load = nothing, setattr(rates, "load", nothing): the program gives the name another function."""
        def given_another():
            text = re.compile(r"""\.{0}\s*(?::[^=\n]+)?=(?!=)|setattr\w*\([^\n]*["']{0}["']""".format(re.escape(name)))
            return any(not is_test_file(file) and text.search(self.model.source(file) or "") for file in self.model.files_with(name))
        return self.kept(given_another, name)

    def has_a_lock_of_its_own(self):
        """A class of the project whose __exit__ may swallow the exception is called like a lock."""
        def found():
            return any("def __exit__" in source or "def __aexit__" in source for source in map(lambda file: self.model.source(file) or "", self.model.files) if any(
                map(LOCKED_CONTEXT.search, re.findall(r"^\s*class (\w+)", source, re.MULTILINE))))
        return self.kept(found)

    @staticmethod
    def _names_behind(body, names):
        """is_missing = rate is None: a question about is_missing is one about rate."""
        found, queue = set(names), list(names)
        assignments = body.module.scope_nodes(body.node, ast.Assign)
        while queue:
            name = queue.pop()
            for node in assignments:
                if isinstance(node.value, (ast.Compare, ast.UnaryOp, ast.BoolOp, ast.Name, ast.Attribute)) and any(isinstance(one, ast.Name) and one.id == name for one in node.targets):
                    new = {part.id for part in ast.walk(node.value) if isinstance(part, ast.Name)} - found
                    found |= new
                    queue += new
        return found

    def _fills_itself(self, body, leaf, dead):
        """if not self.is_read: self.read() - filled by the first who asks: which caller comes first is an accident."""
        asked = {part.attr for part in ast.walk(leaf) if isinstance(part, ast.Attribute)}
        for node in [part for one in dead for part in ast.walk(one)] if asked else ():
            if isinstance(node, ast.Attribute) and node.attr in asked and not isinstance(node.ctx, ast.Load):
                return True
            target = self.target(body, node) if isinstance(node, ast.Call) else None
            if isinstance(target, Body) and asked & self.changed_by(target)[0]:
                return True
        return False

    def _is_replaced_in_tests(self, name):
        """mock.patch("app.rates.load", return_value=None): a test runs the lines on purpose."""
        return self.kept(lambda: is_named_in_tests(self.model, name), name)

    @staticmethod
    def _may_be_none_by_type(body, name):
        arguments = body.node.args
        return any(one.arg == name and one.annotation is not None and MAY_BE_NONE.search(ast.unparse(one.annotation)) for one in arguments.args + arguments.posonlyargs + arguments.kwonlyargs)

    def _is_declared_optional(self, body, leaf):
        """The value is declared as possibly None: a type checker wants the question whatever the values are."""
        is_none_test = isinstance(leaf, ast.Compare) and len(leaf.ops) == 1 and isinstance(leaf.comparators[0], ast.Constant) and leaf.comparators[0].value is None
        value = leaf.left if is_none_test else leaf
        if isinstance(value, ast.Attribute):
            return self._is_optional_field(value.attr)
        if not isinstance(value, ast.Name):
            return False
        if self._may_be_none_by_type(body, value.id):
            return True
        for node in body.module.nodes_below(body.node, ast.AnnAssign, ast.Assign):
            targets = [node.target] if isinstance(node, ast.AnnAssign) else node.targets
            if not any(isinstance(one, ast.Name) and one.id == value.id for one in targets):
                continue
            if isinstance(node, ast.AnnAssign) and MAY_BE_NONE.search(ast.unparse(node.annotation)):
                return True
            source = node.value.value if isinstance(node.value, ast.Await) else node.value
            target = self.target(body, source) if isinstance(source, ast.Call) else None
            if isinstance(target, Body) and target.node.returns is not None and MAY_BE_NONE.search(ast.unparse(target.node.returns)) or isinstance(
                    source, ast.Attribute) and self._is_optional_field(source.attr):
                return True
        return False

    def _is_optional_field(self, name):
        def optional():
            word = re.compile(r"^\s*(?:self\.)?{}\s*:\s*[^=\n]*(?:Optional|\bNone\b)".format(re.escape(name)), re.MULTILINE)
            return any(word.search(self.model.source(file) or "") for file in self.model.files_with(name))
        return self.kept(optional, name)

    def _made_by(self, body, leaf, roots):
        """The function whose result decided the condition: the last call before it that names one of its values."""
        found, inside = None, {id(part) for part in ast.walk(leaf)}
        for call in body.module.nodes_below(body.node, ast.Call):
            target = self.target(body, call) if call.lineno <= leaf.lineno and (found is None or call.lineno >= found[0]) else None
            if not isinstance(target, Body):
                continue
            above = body.module.parent.get(id(call))
            while isinstance(above, ast.Await):
                above = body.module.parent.get(id(above))
            source = above if isinstance(above, (ast.Assign, ast.NamedExpr, ast.Expr, ast.AnnAssign)) else call
            if id(call) in inside or any(isinstance(part, ast.Name) and part.id in roots for part in ast.walk(source)):
                found = call.lineno, target
        return found and found[1]

    # ---- reading a function

    def read(self, body, at_entry=None, watched=()):
        """Trace of the function, None when it is too large."""
        ways = Ways(self, body, at_entry or self.of_python(body), watched)
        try:
            return ways.go()
        except (TooManySteps, RecursionError):
            return None
        finally:
            self.steps_left -= ways.steps

    @staticmethod
    def of_python(body):
        """self exists."""
        first = body.parameters[:1] if body.is_method else []
        return Known({name: made_of("type") if "classmethod" in body.decorators else NOT_NONE for name in first})

    def at_entry(self, body, depth):
        known = self.of_python(body)
        if WRAPPERS in self.allowed and body.is_function:
            ways = Ways(self, body, known)
            for fact in self.known.around(body.module, body.node):
                after = ways.ask(fact.test, known, quiet=True)[0 if fact.positive else 1]
                known = after if after is not None else known
        if SINGLE in self.allowed and CALLERS not in self.allowed:
            for name, value in self.constants_given(body, DEPTH_OF_CALLERS).items():
                known.values[name] = Ways(self, Body(body.module, body.module.tree), Known()).value(value, Known())
        if CALLERS in self.allowed and depth > 0:
            for text, value in self.from_callers(body, depth).items():
                if SINGLE not in self.allowed and is_one_value(value) and text.isidentifier():
                    continue
                known.values[text] = both(known.values[text], value) if text in known.values else value
        return known

    # ---- what flow/ways.py asks

    def is_imported_object(self, site):
        receiver = site.node.func.value
        entries = self.model.project.summary(site.file)["n"].get(receiver.id, ()) if isinstance(receiver, ast.Name) else ()
        return any(entry[0] in "ic" for entry in entries)

    def is_imported(self, body, name):
        entries = self.model.project.summary(body.module.path)["n"].get(name) if name else None
        return bool(entries) and any(entry[0] == "i" for entry in entries)

    def value_of_name(self, body, node):
        """A function, a class or a constant of the module or of a library."""
        def value():
            found = self.model.global_name(body.module.path, node.id) or self.model.builtin_definition(node.id)
            if found is None or found.ambiguous or found.external and found.kind not in ("function", "class"):
                return ANYTHING
            if found.kind in ("function", "class"):
                return made_of("function" if found.kind == "function" else "type")
            written = self.model.value_of(found) if found.kind == "constant" else None
            if isinstance(written, ast.Constant) and isinstance(written.value, str):
                return Possible(False, bool(written.value), not written.value, frozenset({"str"}))      # the text of a setting is not an answer of the code
            return NOT_NONE if isinstance(written, (ast.Dict, ast.List, ast.Set)) else ANYTHING
        return self.kept(value, body.module.path, node.id)

    def definition(self, body, node):
        """What the called expression names, None for a value."""
        def named():
            try:
                found = self.model.resolve(node, body.module.path)
            except (AttributeError, KeyError, ValueError, RecursionError):
                return None
            return None if found is None or found.ambiguous else found
        return self.kept(named, body.module.path, node.lineno, node.col_offset, node.end_lineno, node.end_col_offset) if hasattr(node, "lineno") else None

    def target(self, body, call):
        """The Body that runs, "new object" for a class without a constructor of its own, None when it is not known."""
        def runs():
            if isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name) and call.func.value.id in ("self", "cls") and body.owner is not None:
                return self._method_of_self(body, call.func) if self._is_its_own_object(body, call.func.value.id) else None
            if isinstance(call.func, ast.Attribute) and (not self.files_of_definitions(call.func.attr) or not self._is_named_in_full(body, call)):
                return None
            if isinstance(call.func, ast.Name) and call.func.id in body.names | body.captured and all(one.name != call.func.id for one in body.module.functions):
                return None                      # a value: visit(row)
            entries = self.model.project.summary(body.module.path)["n"].get(call.func.id, ()) if isinstance(call.func, ast.Name) else ()
            if sum(entry[0] in "fci" for entry in entries) > 1:
                return None                      # an import and the function that replaces it when the library is missing
            found = self.engine.targets(body.module, call, body.node if body.is_function else None)
            if len(found) == 1:
                return Body(*found[0])
            definition = self.definition(body, call.func) if not found else None
            if definition is None or definition.kind != "class" or not definition.file:
                return None
            made = self.model.class_info(definition.name, file=definition.file) if self.files_of_definitions("__post_init__") else None
            return None if made is not None and "__post_init__" in made.methods else "new object"
        return self.kept(runs, body.module.path, call.lineno, call.col_offset, call.end_lineno, call.end_col_offset) if hasattr(call, "lineno") else None

    def class_around(self, body):
        """ClassInfo of the class of a method; None for a class that is found under the name but is another one."""
        info = self.model.class_info("{}.{}".format(self.model.module_of(body.module.path), body.owner.name), file=body.module.path) if body.owner is not None else None
        return info if info is not None and info.node.lineno == body.owner.lineno else None

    @staticmethod
    def _is_its_own_object(body, name):
        """The first parameter of a method, and it gets no other value in it."""
        is_class_method = "classmethod" in body.decorators or body.name in ("__new__", "__init_subclass__", "__class_getitem__")
        return body.parameters[:1] == [name] and name not in body.stored and "staticmethod" not in body.decorators and is_class_method == (name == "cls")

    def _gets_members_later(self, info, name):
        """lookup = fast_lookup in the class, setattr(self, name, value), self.__dict__.update(...): a method may be another one than the written."""
        def later():
            return self.kept(by_computed_name, info.file) or name in info.own_attributes and bool(re.search(r"^[ \t]+{}\s*(?::[^=\n]+)?=(?!=)".format(re.escape(name)), source, re.MULTILINE))

        def by_computed_name():
            return ("setattr" in source or "__dict__" in source or "vars(" in source or "__getattribute__" in source) and bool(MEMBERS_BY_COMPUTED_NAME.search(source))
        source = self.model.source(info.file) or ""
        return self.kept(later, info.key, name)

    def _method_of_self(self, body, called):
        """self.total(): the method of the class or of the first one above it that has it; None when a class below has another. Read from the
        order of the classes: the types of the fields, which take the models of the whole project, are not needed for it."""
        info, files = self.class_around(body), set(self.files_of_definitions(called.attr))
        if info is None or not files:
            return None

        def first_with_it(one):
            return next((above for above in one.mro if called.attr in (above.own_methods if getattr(above, "file", None) in files else getattr(above, "members", None) or ())), None)
        found = first_with_it(info)
        if getattr(found, "file", None) is None or found is not info and info.unknown_base:
            return None
        below = self._classes_below(info)
        if any(getattr(first_with_it(one), "key", None) != found.key or one.mro[0] is not found and one.unknown_base for one in below):
            return None
        family = {one.key: one for start in [info, *below] for one in start.mro if getattr(one, "file", None)}
        if any(self._gets_members_later(one, called.attr) for one in family.values()) or self._may_be_a_base_elsewhere(info.short_name):
            return None
        node = found.own_methods[called.attr].node
        module = self.engine.module(found.file)
        own = next((one for one in module.functions if one.name == node.name and one.lineno == node.lineno), None) if module is not None else None
        is_only = own is not None and sum(one.name == own.name and module.class_of(one) is module.class_of(own) for one in module.functions) == 1
        return Body(module, own) if is_only else None

    def _may_be_a_base_elsewhere(self, name):
        """type("Fast", (Rates,), members), make(Rates): a class below it that nobody sees. The text answers for most classes without a tree."""
        def given():
            handed = re.compile(r"^(?!\s*(?:class|from|import)\b).*(?<![\w.\"'])(?:\w+\.)*{}\s*(?:[,)\]}}]|$)".format(re.escape(name)), re.MULTILINE)
            texts = (self.model.source(file) or "" for file in self.model.files_with(name) if not is_test_file(file))
            return any(map(handed.search, texts)) and self.known.is_class_given_away(name)
        return self.kept(given, name)

    def _classes_below(self, info):
        """The model knows them after a look at every class of the project; the text says for most classes that there are none."""
        def has_them():
            head = re.compile(r"\bclass\s+\w+\s*\([^)]*\b{0}\b|\b{0}\s+as\b".format(re.escape(info.short_name)))
            return any(head.search(self.model.source(file) or "") for file in self.model.files_with(info.short_name))
        return self.model.subclasses(info) if self.kept(has_them, info.short_name) else []

    def _is_named_in_full(self, body, call):
        """rates.load(), Rate.make(), or an object made in a module, Rates = RateTable(): the name leads to the function. The type of any other
        object is found through all models of the project: reading them costs more than all the rest, so such a call stays not understood."""
        if start_of(call.func.value) == "super":
            return True
        if not self.is_imported(body, start_of(call.func.value)):
            return False
        definition = self.definition(body, call.func)
        if definition is None and isinstance(call.func.value, ast.Name):
            definition = self.definition(body, call.func.value)
        return definition is not None and bool(definition.file) and definition.kind in ("function", "class", "constant", "attribute")

    def _is_asked(self, ways, call):
        """The result may reach a condition, a return or, for a caller, the watched call; the other called functions are not read."""
        def asked():
            nodes = [node.value for node in ways.module.scope_nodes(ways.body.node, ast.Return) if node.value is not None] if not ways.watched else list(ways.calls_watched)
            nodes += [node.test for node in ways.module.scope_nodes(ways.body.node, ast.If, ast.IfExp, ast.While)] if not ways.watched else []
            sources = [self._sources(ways.body, node) for node in nodes]
            return frozenset(name for one in sources for name in one[1]), frozenset(name for one in sources for name in one[0])
        if self._behind is not None and self._behind[0] == ways.body.mark:
            return id(call) in self._behind[1]
        if not hasattr(call, "lineno"):
            return True
        calls, names = self.kept(asked, ways.body.mark, *sorted(ways.watched))
        above = ways.module.parent.get(id(call))
        if isinstance(above, ast.Await):
            above = ways.module.parent.get(id(above))
        return end_of(call.func) in calls or isinstance(above, ast.Expr) and any(isinstance(part, ast.Name) and part.id in names for one in call.args + [word.value for word in call.keywords] for part in ast.walk(one))

    def value_of_call(self, ways, call, known):
        body, name = ways.body, end_of(call.func)
        if not self._is_asked(ways, call):
            definition = self.definition(body, call.func)
            return IMPOSSIBLE if definition is not None and definition.external and definition.name in NEVER_RETURN else ANYTHING
        definition, target = self.definition(body, call.func), self.target(body, call)
        if definition is not None and definition.kind == "class" and definition.file:
            return self._instance(definition)
        if isinstance(target, Body):
            return self._value_of_target(body, call, target) if target.name not in ("__init__", "__new__") or name == target.name else NOT_NONE      # cls(**values)
        if definition is not None and definition.external:
            if definition.name in NEVER_RETURN:
                return IMPOSSIBLE
            if definition.name in LIBRARY_RESULTS:
                return LIBRARY_RESULTS[definition.name]
        if not isinstance(call.func, ast.Attribute):
            return ANYTHING
        receiver = ways.value(call.func.value, known.copy())
        if receiver.types == {"str"} and name in TEXT_RESULTS and not receiver.none:
            return TEXT_RESULTS[name] if name != "split" or call.args and isinstance(call.args[0], ast.Constant) and call.args[0].value is not None else ANY_LIST       # "".split() is []
        is_manager = isinstance(call.func.value, ast.Attribute) and call.func.value.attr == "objects" and bool(re.search(r"^[A-Z]|(?i:model|cls|class)$", end_of(call.func.value.value)))
        if is_manager or receiver.types == {"queryset"}:
            if name in ("values", "values_list") or any(isinstance(one, ast.Attribute) and one.attr in ("values", "values_list") for one in ast.walk(call.func.value)):
                return made_of("values", false=True) if name in QUERY_METHODS else ANYTHING
            if name in QUERY_METHODS:
                return made_of("queryset", false=True)
            if name in ("get", "create"):
                return made_of("row")
            if name in ("count", "exists"):
                return number_from(0) if name == "count" else YES_OR_NO
        return ANYTHING

    def _value_of_target(self, body, call, target):
        if isinstance(target.node, ast.AsyncFunctionDef) and not isinstance(body.module.parent.get(id(call)), ast.Await):
            return made_of("coroutine")
        if target.is_generator():
            return made_of("generator") if set(target.decorators) <= OWN_BODY_DECORATORS else ANYTHING
        told = self.result_of(target) if self._has_its_own_lines(target) else None
        if told is None or told[0] == ANYTHING or RESULT not in self.allowed and not told[0].is_impossible() or self._is_replaced(target.name):
            return ANYTHING
        is_kept = {"cache", "lru_cache", "cached_property", "property"} & set(target.decorators) and told[0].types is not None and told[0].types & CONTAINERS
        return with_any_content(told[0]) if is_kept else told[0]

    def _instance(self, definition):
        """A new object is never None, and it counts as true unless its class or a class above says otherwise."""
        info = self.model.class_info(definition.name, file=definition.file)
        name = definition.name.rsplit(".", 1)[-1]
        if info is None or info.metaclass:
            return ANYTHING
        if info.unknown_base:
            return made_of(name, false=True)
        for one in info.mro:
            is_external = isinstance(one, ExternalClass)
            members = (one.members or ()) if is_external else one.own_methods
            if "__new__" in members and not is_external:
                return ANYTHING
            if "__bool__" in members or "__len__" in members or is_external and (not one.known or MAY_BE_EMPTY.search(one.name.rsplit(".", 1)[-1])) and one.name.rsplit(".", 1)[-1] not in ALWAYS_TRUE:
                return made_of(name, false=True)
        return made_of(name)

    def is_plain_object(self, body, name):
        """order: "Order", a class of the project whose objects always count as true: nobody can empty it."""
        def plain():
            arguments = body.node.args
            told = next((one.annotation for one in arguments.posonlyargs + arguments.args + arguments.kwonlyargs if one.arg == name), None)
            text = told.id if isinstance(told, ast.Name) else told.value if isinstance(told, ast.Constant) and isinstance(told.value, str) else ""
            found = self.model.global_name(body.module.path, text) if text.isidentifier() and name not in body.stored else None
            return found is not None and not found.ambiguous and found.kind == "class" and bool(found.file) and not self._instance(found).false and not any(
                self._instance(self.model.global_name(below.file, below.short_name) or found).false for below in self.model.subclasses(self.model.class_info(found.name, file=found.file)))
        return body.is_function and name in body.parameters + body.keyword_only and self.kept(plain, body.mark, name)

    def may_be_emptied(self, types):
        """A list, or an object of a class of the project with __len__ or __bool__."""
        return any(name in CONTAINERS or name not in PLAIN_TYPES and self._may_count_as_false(name) for name in types)

    def _may_count_as_false(self, name):
        def counts():
            found = [self.model.global_name(file, name) for file in self.files_of_definitions(name)]
            return any(one is not None and one.kind == "class" and self._instance(one).false for one in found)
        return self.kept(counts, name)

    def runs_as_written(self, body):
        """A call of the name runs this very body."""
        return self._has_its_own_lines(body) and not self._is_replaced(body.name)

    @staticmethod
    def _has_its_own_lines(body):
        return set(body.decorators) <= KEPT_RESULT_DECORATORS and not is_stub(body)

    def result_of(self, body):
        """(what the function gives, Known whenever it comes back, {text of RESULT: Possible}); None when it was not read."""
        mark = ("result", body.mark, self.allowed)
        if mark in self._answers:
            return self._answers[mark]
        if body.mark in self._at_work or len(self._at_work) >= DEPTH_OF_RESULTS:
            return None
        self._at_work.add(body.mark)
        try:
            trace = self.read(body)
        finally:
            self._at_work.discard(body.mark)
        found = None
        if trace is not None:
            value, results = IMPOSSIBLE, None
            for node, known in trace.returns:
                value = either(value, NOTHING_BUT_NONE if node is None else self._given_away(body, node, known, self._value_at(body, node, known)))
                facts = self._facts_of_result(node, known)
                results = facts if results is None else {text: either(one, facts[text]) for text, one in results.items() if text in facts}
            found = value, trace.end, {text: one for text, one in (results or {}).items() if one != ANYTHING}
        self._answers[mark] = found
        return found

    @staticmethod
    def _given_away(body, node, known, value):
        """return self.errors: the object keeps the list and may fill it later."""
        is_own = isinstance(node, ast.Name) and node.id in body.stored and node.id not in known.stands or not isinstance(node, (ast.Name, ast.Attribute, ast.Subscript))
        return value if is_own or value.types is None or not value.types & CONTAINERS else with_any_content(value)

    def _value_at(self, body, node, known):
        try:
            return Ways(self, body, known).value(node, known.copy())
        except (TooManySteps, RecursionError):
            return ANYTHING

    @staticmethod
    def _facts_of_result(node, known):
        """return order, where order.status is "paid": RESULT.status is "paid"."""
        text = known.stands.get(node.id, node.id) if isinstance(node, ast.Name) else None
        if text is None:
            return {}
        found = {"RESULT" + one[len(text):]: value for one, value in known.values.items() if one.startswith((text + ".", text + "["))}
        return {one: with_any_content(value) if value.types is not None and value.types & CONTAINERS else value for one, value in found.items() if parts_of(one)[0] == {"RESULT"}}

    def holds_of_result(self, ways, call):
        if AFTER not in self.allowed or not self._is_asked(ways, call):
            return {}
        target = self.target(ways.body, call)
        if not isinstance(target, Body) or not self.runs_as_written(target):
            return {}
        told = self.result_of(target)
        return told[2] if told else {}

    def holds_after(self, ways, call, known):
        """What a function that came back has made sure of: validate(x) raises for a bad x."""
        if AFTER not in self.allowed or not self._is_asked(ways, call):
            return {}
        target = self.target(ways.body, call)
        if not isinstance(target, Body) or not self.runs_as_written(target) or target.is_generator() or isinstance(
                target.node, ast.AsyncFunctionDef) and not isinstance(ways.module.parent.get(id(call)), ast.Await):
            return {}
        told, given = self.result_of(target), values_given_to(target, call)
        if told is None or told[1] is None or not given:
            return {}
        texts = {name: ways.text_of(value, known) for name, value in given.items() if not isinstance(value, tuple) and name not in target.stored}

        def is_told(name):
            if name in texts:
                return texts[name] is not None
            return name not in target.parameters and name not in target.stored and self._is_same_name(target.module, ways.module, name)
        found = {}
        for text, value in told[1].values.items():
            roots = parts_of(text)[0]
            if value != ANYTHING and roots & set(texts) and all(map(is_told, roots)):
                new = renamed(text, {name: texts[name] for name in roots if name in texts})
                if new is not None:
                    found[new] = value
        return found

    def _is_same_name(self, one, other, name):
        """The name means the same thing in both modules."""
        if one.path == other.path:
            return True
        first, second = self.model.global_name(one.path, name), self.model.global_name(other.path, name)
        return first is not None and second is not None and first.name == second.name and first.key == second.key

    # ---- what a call may change

    def changed_by(self, body):
        """(attributes, containers, whether it runs something unknown), together with all functions below it; ANY_ATTRIBUTE: the whole of what it is given."""
        def changes():
            attributes, containers, is_opaque, seen, queue = frozenset(), frozenset(), False, {body.mark}, [body]
            while queue and len(seen) <= MOST_BODIES_BELOW:
                own = self._changed_here(queue.pop())
                attributes, containers, is_opaque = attributes | own[0], containers | own[1], is_opaque or own[2]
                for one in own[3]:
                    if one.mark not in seen:
                        seen.add(one.mark)
                        queue.append(one)
            return attributes, containers, is_opaque or bool(queue)
        return self.kept(changes, body.mark)

    def _changed_here(self, body):
        """(attributes, containers, whether it calls something unknown, [functions it calls or hands on]) of the lines of the function alone."""
        def here():
            module = body.module
            attributes = {node.attr for node in module.nodes_below(body.node, ast.Attribute) if not isinstance(node.ctx, ast.Load)}
            containers = {end_of(node.value) for node in module.nodes_below(body.node, ast.Subscript) if not isinstance(node.ctx, ast.Load)}
            containers |= {end_of(node.target) for node in module.nodes_below(body.node, ast.AugAssign) if not isinstance(node.value, ast.Constant)}      # rows += more
            is_opaque, below = bool(module.nodes_below(body.node, ast.Await, ast.Yield, ast.YieldFrom, ast.With, ast.AsyncWith)), []
            for call in module.nodes_below(body.node, ast.Call):
                name, is_method = name_of_function(call, body.names), isinstance(call.func, ast.Attribute)
                if (name in SAFE_FUNCTIONS and not is_method or self.changes_nothing(body, call)) and not self.gives_a_function(body, call):
                    continue
                target = self.target(body, call)
                if target is None and (name in WHOLE_OBJECT_CHANGES or is_method and re.search(r"\.__dict__$|^vars\(", ast.unparse(call.func.value))):
                    attributes |= {ANY_ATTRIBUTE} | {one.value for one in call.args if "setattr" in name and isinstance(one, ast.Constant)}
                given = self._functions_given(body, call)
                containers |= given[0]
                below += given[1]
                if isinstance(target, Body):
                    below.append(target)
                elif target is None and is_method and name in CONTAINER_CHANGES:
                    containers.add(end_of(call.func.value))
                elif not (target == "new object" or target is None and is_method and name in READING_METHODS and not self.is_written_here(name)):
                    is_opaque = True
            return frozenset(attributes), frozenset(containers), is_opaque, below
        return self.kept(here, body.mark)

    def changed_by_given(self, body, call):
        """(attributes, containers) that the functions handed to the call may change: walk(rows, add), Thread(target=work)."""
        containers, bodies = self._functions_given(body, call)
        attributes = frozenset()
        for one in bodies:
            more = self.changed_by(one)
            attributes, containers = attributes | more[0], containers | more[1]
        return attributes, containers

    def _functions_given(self, body, call):
        """(containers a lambda changes itself, [Body of the functions with the names that are handed on])."""
        containers, found = frozenset(), []
        for value in list(call.args) + [word.value for word in call.keywords]:
            if isinstance(value, ast.Lambda):
                names = {end_of(one.func) for one in ast.walk(value.body) if isinstance(one, ast.Call)}
                containers |= {end_of(one.func.value) for one in ast.walk(value.body) if isinstance(one, ast.Call) and isinstance(one.func, ast.Attribute) and one.func.attr in CONTAINER_CHANGES}
            elif isinstance(value, ast.Name) or isinstance(value, ast.Attribute) and (start_of(value) in ("self", "cls") or self.is_imported(body, start_of(value))):
                names = {end_of(value)}
                found += [Body(body.module, node) for node in body.module.functions if node.name in names and body.module.outer.get(id(node)) is not None] if isinstance(value, ast.Name) else []
            else:
                continue
            for name in sorted(filter(None, names)):
                if self._is_a_function(name) and not (isinstance(value, ast.Name) and name in body.names) and len(self.files_of_definitions(name)) <= MOST_DEFINITIONS_READ:
                    found += self.functions_named(name)
        return containers, found

    def _is_a_function(self, name):
        def functions():
            return {name for file in self.model.files for name in self._function_names(file)}
        return name in self.kept(functions)

    def _function_names(self, file):
        summary = self.model.project.summary(file)
        return [name for name, entries in summary["n"].items() if any(entry[0] == "f" for entry in entries)] + [name for details in summary["c"].values() for name in details[4]]

    def files_of_definitions(self, name):
        """[file] once for every function or class of the project with the name; nested functions are not among them."""
        def table():
            found = {}
            for file in self.model.files:
                summary = self.model.project.summary(file)
                for one, entries in summary["n"].items():
                    found.setdefault(one, []).extend(file for entry in entries if entry[0] in "fc")
                for details in summary["c"].values():
                    for one in details[4]:
                        found.setdefault(one, []).append(file)
            return found
        return self.kept(table).get(name, ())

    def functions_named(self, name):
        found = []
        for file in dict.fromkeys(self.files_of_definitions(name)):
            module = self.engine.module(file) if not is_test_file(file) else None
            found += [Body(module, node) for node in module.functions if node.name == name] if module is not None else []
        return found

    def gives_a_function(self, body, call):
        """map(rows.append, more), sorted(rows, key=note): one that changes something, or a function of the project."""
        for value in list(call.args) + [word.value for word in call.keywords]:
            if isinstance(value, ast.Attribute) and value.attr in CONTAINER_CHANGES or isinstance(value, ast.Lambda) and any(
                    isinstance(one, ast.Call) and end_of(one.func) not in SAFE_FUNCTIONS | READING_METHODS for one in ast.walk(value.body)):
                return True
        return any(self._functions_given(body, call))

    def runs_when_read(self, body, node):
        """for row in walk(rows): the lines of a generator of the project run between the rounds; an object with its own __iter__ too."""
        def runs():
            if isinstance(node, ast.Name):
                return any(isinstance(one, ast.Call) and self.runs_when_read(body, one) for one in body.given_to.get(node.id, ()))
            target = self.target(body, node) if isinstance(node, ast.Call) else None
            return isinstance(target, Body) and target.is_generator()
        return self.kept(runs, body.module.path, node.lineno, node.col_offset, node.end_col_offset) if hasattr(node, "lineno") else False

    def is_written_here(self, name):
        """box.get(): the project has a method with the name of one that only reads, and it does change something."""
        def writes():
            return len(self.files_of_definitions(name)) > MOST_DEFINITIONS_READ or any(one.owner is not None and self._fills_something(one) for one in self.functions_named(name))
        return self.kept(writes, name)

    @staticmethod
    def _fills_something(body):
        """A line of its own puts something into a list that is not made there, or takes it out."""
        nodes = [node.func.value for node in body.module.nodes_below(body.node, ast.Call) if isinstance(node.func, ast.Attribute) and node.func.attr in CONTAINER_CHANGES]
        nodes += [node.value for node in body.module.nodes_below(body.node, ast.Subscript) if not isinstance(node.ctx, ast.Load)]
        return any(not (isinstance(node, ast.Name) and node.id in body.private) for node in nodes)

    def changes_nothing(self, body, call):
        """A line of the log, or a function of a library that is known to give an answer only."""
        if isinstance(call.func, ast.Attribute) and call.func.attr in READING_METHODS:
            return not self.files_of_definitions(call.func.attr)
        definition = self.definition(body, call.func)
        return definition is not None and bool(definition.external) and (definition.name in LIBRARY_RESULTS or definition.name.startswith(PURE_MODULES))

    def reads_one_of(self, read, changed):
        """One of the read attributes is among the changed ones or is computed from others: a property, the row behind team_id."""
        if not changed:
            return False
        if read & changed or any(one + "_id" in changed or one.endswith("_id") and one[:-3] in changed for one in read):
            return True
        return any(self.kept(self._properties).get(one) for one in read)

    def _properties(self):
        found = {}
        for file in self.model.files:
            text = self.model.source(file) or ""
            for name in PROPERTY_PATTERN.findall(text) if "@property" in text else ():
                found.setdefault(name, set()).add(file)
        return found

    def is_changed_from_outside(self, attribute):
        """A function that gives the attribute a value is handed to somebody: signal(SIGTERM, self.stop)."""
        def changed():
            for file in self.model.files_with(attribute):
                module = self.engine.module(file) if not is_test_file(file) else None
                for node in module.nodes_below(module.tree, ast.Attribute) if module is not None else ():
                    owner = module.function_of(node) if node.attr == attribute and not isinstance(node.ctx, ast.Load) else None
                    if owner is not None and self.is_handed_on(owner.name):
                        return True
            return False
        return self.kept(changed, attribute)

    def is_handed_on(self, name):
        """signal.signal(SIGALRM, stop): the function is given away and may run anywhere; not the views of a table of addresses."""
        def handed():
            for path in self.model.files_with(name):
                module = self.engine.module(path) if not is_test_file(path) else None
                for node in module.nodes_below(module.tree, ast.Name, ast.Attribute) if module is not None else ():
                    if not isinstance(node.ctx, ast.Load) or name != (node.id if isinstance(node, ast.Name) else node.attr):
                        continue
                    above = module.parent.get(id(node))
                    if not (isinstance(above, ast.Call) and (above.func is node or end_of(above.func) in ADDRESSES)) and not (isinstance(node, ast.Attribute) and isinstance(above, ast.Attribute)):
                        return True
            return False
        return self.kept(handed, name)

    def is_restless(self, attribute):
        """A property of the project that does more than read: a second reading may give another answer."""
        def restless():
            for file in self.kept(self._properties).get(attribute, ()):
                module = self.engine.module(file)
                for node in module.functions if module is not None else ():
                    if node.name == attribute and "property" in Body(module, node).decorators and any(self.changed_by(Body(module, node))):
                        return True
            return False
        return self.kept(restless, attribute)

    # ---- callers

    def callers(self, body):
        """([(Body around the call, call)], "" or why others may call it)."""
        def sites():
            info = self.model.function_info(body.node, body.module.path) if body.is_function else None
            if info is None or not body.parameters or info.outer is not None or body.name.startswith("__") or not set(body.decorators) <= OWN_BODY_DECORATORS or is_stub(body):
                return [], "somebody else runs it"
            if self.known.is_public(body.module, body.node):
                return [], "other projects may call it"
            if self.known.runs_without_a_call(info) or len(self.model.calls_named(body.name)) > 2 * MOST_CALLS_READ:
                return [], "given to other code, or called in too many places"
            if body.owner is not None and any(isinstance(site.node.func, ast.Attribute) and start_of(site.node.func.value) not in ("self", "cls", "super") and
                                              not self.is_imported_object(site) for site in self.model.calls_named(body.name)):
                return [], "a method of an object whose type is found only through all models of the project"
            found, unknown = self.known.all_callers(info)
            if unknown or not 0 < len(found) <= MOST_CALLS_READ or all(is_test_file(site.file) for site in found):
                return [], unknown or "no caller in the program, or too many"
            placed = []
            for site in found:
                module = self.engine.module(site.file)
                call = own_node(module, site.node) if module is not None else None
                if call is None:
                    return [], "a call was not found again"
                placed.append((Body(module, module.function_of(call) or module.tree), call))
            return placed, ""
        return self.kept(sites, body.mark)

    def from_callers(self, body, depth):
        """{text: Possible} that holds at every call, in the names of the function."""
        mark = ("callers", body.mark, depth, self.allowed)
        if mark in self._answers:
            return self._answers[mark]
        self._answers[mark] = {}                 # it calls itself: nothing is known
        found, by_caller = None, {}
        for owner, call in self.callers(body)[0] if depth > 0 else ():
            by_caller.setdefault(owner.mark, (owner, []))[1].append(call)
        for owner, calls in sorted(by_caller.values(), key=lambda pair: getattr(pair[0].node, "end_lineno", MOST_LINES) - pair[0].line):       # a short one may end the question
            if found is not None and all(value == ANYTHING for value in found.values()):
                return {}
            trace = self.read(owner, self.at_entry(owner, depth - 1), calls) if owner.mark != body.mark else None
            seen = [trace.at_calls.get(id(call)) for call in calls] if trace is not None else [None]
            if not all(seen):                    # in a lambda, in a place that is never reached, or not read
                return {}
            for call, states in zip(calls, seen):
                known = states[0]
                for one in states[1:]:
                    known = on_either_way(known, one)
                facts = self._at_site(body, owner, call, known)
                found = facts if found is None else {text: either(value, facts[text]) for text, value in found.items() if text in facts}
        self._answers[mark] = {text: value for text, value in (found or {}).items() if value != ANYTHING}
        return self._answers[mark]

    def _at_site(self, body, owner, call, known):
        """What one call says about the function it calls."""
        given = values_given_to(body, call)
        if given is None:
            return {}
        is_later = body.is_generator() or isinstance(body.node, ast.AsyncFunctionDef) and not isinstance(owner.module.parent.get(id(call)), ast.Await)
        ways, found, texts = Ways(self, owner, known), {}, {}
        for name, value in given.items():
            if isinstance(value, tuple):         # the default
                found[name] = Ways(self, Body(body.module, body.module.tree), Known()).value(value[0], Known())
                continue
            found[name], text = ways.value(value, known.copy()), ways.text_of(value, known)
            if text is not None and re.fullmatch(r"[A-Za-z_][\w.\[\]'\"]*", text) and not isinstance(value, ast.Constant):
                texts.setdefault(text, name)
        if is_later:                             # it runs when somebody asks for its rows: only what the names stand for is sure
            return {name: with_any_content(value) if value.types is None or value.types & CONTAINERS else value for name, value in found.items()}
        for text, value in known.values.items():
            roots, attributes, containers, calls = parts_of(text)
            if not roots or not (attributes or containers or calls or " " in text) or not text.startswith("request.") and any(map(self.is_restless, attributes)):
                continue
            new = text
            for own, name in sorted(texts.items(), key=lambda pair: -len(pair[0])):
                new = re.sub(r"(?<![\w.'\"\0])" + re.escape(own) + r"(?![\w'\"(\0])", "\0{}\0".format(name), new)
            left = parts_of(re.sub(r"\0\w+\0", "ZZ", new))[0] - {"ZZ"}
            if all(name not in ways.own and self._is_same_name(owner.module, body.module, name) and name not in body.parameters for name in left):
                found[new.replace("\0", "")] = value
        return found


def is_one_value(value):
    return value is not None and (value == NOTHING_BUT_NONE or value.constants is not None and len(value.constants) == 1 and not value.none)


def leaves(test):
    """The questions of a condition: a and not b -> a, b."""
    if isinstance(test, ast.BoolOp):
        return [leaf for part in test.values for leaf in leaves(part)]
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return leaves(test.operand)
    return [] if isinstance(test, ast.Constant) else [test]


def answer_of_whole(test, leaf, answer):
    """The answer of the whole condition when one leaf has one answer; None when the others still decide."""
    if test is leaf:
        return answer
    if isinstance(test, ast.UnaryOp):
        found = answer_of_whole(test.operand, leaf, answer)
        return None if found is None else not found
    if isinstance(test, ast.BoolOp):
        found = next((told for told in (answer_of_whole(part, leaf, answer) for part in test.values) if told is not None), None)
        return found if found is not None and found is not isinstance(test.op, ast.And) else None
    return None


def statements_of(body):
    """Without the docstring."""
    return [one for one in body.node.body if not (isinstance(one, ast.Expr) and isinstance(one.value, ast.Constant))]


def is_stub(body):
    """abstract, a protocol, raise NotImplementedError, only a docstring: another body will run."""
    left = statements_of(body)
    return bool({"abstractmethod", "overload"} & set(body.decorators)) or not left or len(left) == 1 and (
        isinstance(left[0], ast.Pass) or isinstance(left[0], ast.Raise) and "NotImplemented" in ast.dump(left[0]))


def is_place_to_override(body):
    """Only a constant comes back: somebody is meant to write another one."""
    left = statements_of(body)
    if len(left) != 1 or not isinstance(left[0], (ast.Pass, ast.Return)):
        return False
    value = getattr(left[0], "value", None)
    return value is None or isinstance(value, (ast.Constant, ast.List, ast.Dict, ast.Tuple)) and not any(isinstance(part, ast.Name) for part in ast.walk(value))


def values_given_to(body, call):
    """{parameter: the expression of the call, or (default,)}; None when * or ** hides them."""
    if any(isinstance(one, ast.Starred) for one in call.args) or any(word.arg is None for word in call.keywords):
        return None
    parameters, found = list(body.parameters), {}
    if body.is_method and parameters:
        if isinstance(call.func, ast.Attribute) and body.name != "__init__":
            found[parameters[0]] = call.func.value
        parameters = parameters[1:]
    found.update(zip(parameters, call.args))
    found.update({word.arg: word.value for word in call.keywords})
    for name in parameters + body.keyword_only:
        if name not in found and name in body.defaults:
            found[name] = (body.defaults[name],)
    return found


def is_same_constant(one, other):
    return ast.dump(one) == ast.dump(other)          # 1 is not True, 0 is not False


def works_outside(body, line):
    """Below the line the function asks a table, a file or another machine, or changes one of them: a guard there saves more than a branch."""
    for call in body.module.scope_nodes(body.node, ast.Call):
        if call.lineno > line:
            names = dotted(call.func).split(".") if dotted(call.func) else [end_of(call.func)]
            if names[-1] in OUTSIDE_WORK or names[0] in OUTSIDE_MODULES or "objects" in names or names == ["open"] or names[-1].strip("_") == "request":
                return True
    return False


def does_something(statements):
    """The guard raises, writes to the log or calls another function: more than an answer."""
    return any(isinstance(node, ast.Raise) or isinstance(node, ast.Expr) and isinstance(node.value, (ast.Call, ast.Await)) for one in statements for node in ast.walk(one))


def is_offered(model, body):
    """Somebody outside the program is told of the function: a test, a document, __all__, the __init__.py of a package. What it does with an empty value is a promise."""
    name = body.name
    for file in model.files_with(name):
        if file != body.module.path and (is_test_file(file) or file.endswith("__init__.py")) and re.search(r"\b{}\b".format(re.escape(name)), model.source(file) or ""):
            return True
    return name in (model.project.summary(body.module.path)["a"] or ()) or bool(run_git(["grep", "-l", "-I", "-w", "-F", "-e", name, "--", *DOCUMENTS], model.root))


def is_named_in_tests(model, name):
    text = re.compile(r"""["'][\w.]*\b{}["']""".format(re.escape(name)))
    return any(is_test_file(file) and text.search(model.source(file) or "") for file in model.files_with(name))


def is_sure_question(body, leaf):
    """A private function answers to its own module only. A public one keeps its guard for the next caller, and the last branch of a choice between words stays for the next word."""
    return body.name.startswith("_") and not (isinstance(leaf, ast.Compare) and isinstance(leaf.ops[0], (ast.Eq, ast.NotEq, ast.In, ast.NotIn)))


def things_read(node):
    """{"order", "order.owner"}; getattr(order, "owner", None) is order.owner."""
    found = {ast.unparse(part) for part in ast.walk(node) if isinstance(part, (ast.Name, ast.Attribute))}
    return found | {"{}.{}".format(ast.unparse(part.args[0]), part.args[1].value) for part in ast.walk(node) if isinstance(part, ast.Call) and end_of(part.func) == "getattr" and len(
        part.args) > 1 and isinstance(part.args[1], ast.Constant)}


def renamed(text, names):
    """The text with other expressions in the place of its names."""
    try:
        tree, given = ast.parse(text, mode="eval").body, {name: ast.parse(one, mode="eval").body for name, one in names.items()}
    except SyntaxError:
        return None
    if isinstance(tree, ast.Name):
        return names.get(text, text)

    class Change(ast.NodeTransformer):
        def visit_Name(self, node):
            return given.get(node.id, node)
    return re.sub(r"\(([^()]*[^,()])\) (in|==|<|>)", r"\1 \2", ast.unparse(Change().visit(tree)))
