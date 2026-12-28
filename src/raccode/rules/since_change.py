"""Old conditions that a branch made useless: DecidedSince finds them, a condition that was decided before the branch as well is left alone.

    since = DecidedSince(decided, base, *changed_spans(base))
    for one, reason in since.checks(changed_lines, ("callers", "callee")):   # decided.Decision, (path, line) of the change

A changed function may ask before it calls another one (all callers check now), may no longer give what its callers ask about, or may ask itself what
it did not need to ask any more. All are looked for from the changed functions only; the version before the branch is read when there is something to say."""
from raccode.core import MIGRATION_FILE_PATTERN, is_test_file
from raccode.flow.api import FUNCTIONS as FUNCTION_KINDS
from raccode.flow.project import Engine
from raccode.flow.ways import Body, end_of
from raccode.model.before import model_before
from raccode.rules.already_there import AlreadyThere
from raccode.rules.decided import MOST_DEFINITIONS_READ, Decided
from raccode.rules.unraised import Unraised
from raccode.syntax import ast

MOST_NEIGHBOURS = 1000       # functions that a branch may have decided; the steps of the review end it earlier when they are large
STEPS_FOR_THE_OLD = 100_000


class DecidedSince:
    """files: {path now: path before}; before, after: {path: [(first, last)]} of left_behind.changed_spans."""

    def __init__(self, decided, base, files, before, after):
        self.decided, self.engine, self.base = decided, decided.engine, base
        self.files, self.before, self.after = {path: old for path, old in files.items() if path and path.endswith(".py")}, before, after
        self._old = None

    @property
    def old(self):
        """The same questions to the version before the branch."""
        if self._old is None:
            model = model_before(self.decided.model, self.files, self.base.text)
            self._old = Decided(AlreadyThere(model, Engine(model)), STEPS_FOR_THE_OLD)
        return self._old

    def checks(self, lines_by_file, kinds):
        """[(Decision, (path, line) of the changed function that decided it)]; the changed lines themselves are told by Decided.checks."""
        found = []
        for body, asked, reason in self._neighbours(kinds):
            for one in self.decided.of_function(body, self._tests(body), asked):
                if one.line not in lines_by_file.get(one.path, ()) and not self._was_decided(body, one):
                    found.append((one, reason))
        return found

    @staticmethod
    def _tests(body):
        return body.module.scope_nodes(body.node, ast.If)

    def _changed_functions(self):
        for path in self.files:
            module = self.engine.module(path) if self.after.get(path) and not is_test_file(path) and not MIGRATION_FILE_PATTERN.search(path) else None
            for function in module.functions if module is not None else ():
                first = next((max(start, function.lineno) for start, end in self.after[path] if start <= function.end_lineno and max(start, end) >= function.lineno), None)
                if first is not None:
                    yield Body(module, function), first

    def handlers(self, found, lines):
        """The handlers (unraised.Unreached) that the branch wrote, or left without a call that raises their error."""
        return [one for one in found if one.line in lines or not self._was_unreached(one)]

    def _was_unreached(self, one):
        body = next((body for body in map(lambda node: Body(self.engine.module(one.path), node), self.engine.module(one.path).functions) if body.name == one.function), None)
        before = self._old_body(body) if body is not None else None
        if before is None:
            return True
        old = Unraised(self.old).handlers(before.module.path)
        return self._is_too_much(body) or any(other.function == one.function and other.error == one.error for other in old)

    def _neighbours(self, kinds):
        """[(Body, kinds, place of the change)]: changed itself, called by a changed function, or calling one that gives something else now."""
        found, only_private = {}, "callers-hint" not in kinds    # the other kinds tell of private functions, or need not read old public ones around the change
        with_callers = bool(set(kinds) - {"callee"})
        for body, line in list(self._changed_functions()):
            place = body.module.path, line
            if self._tests(body):
                found[body.mark, "itself"] = body, kinds, place
            for call in body.module.nodes_below(body.node, ast.Call):
                target = self.decided.target(body, call) if with_callers and (end_of(call.func).startswith("_") or not only_private) and self._may_ask(end_of(call.func)) else None
                if isinstance(target, Body) and self._asks_about_parameters(target):
                    found.setdefault((target.mark, "callers"), (target, tuple(one for one in kinds if one != "callee"), place))
            if "callee" in kinds and self._gives_something_else(body):
                for owner, _call in self.decided.callers(body)[0]:
                    if owner.is_function and self._tests(owner) and not is_test_file(owner.module.path):
                        found.setdefault((owner.mark, "callee"), (owner, ("callee",), place))
        found = list(found.values())
        self.decided.unread += [(body.module.path, body.line, body.name) for body, _kinds, _place in found[MOST_NEIGHBOURS:]]
        return found[:MOST_NEIGHBOURS]

    def _may_ask(self, name):
        """Some function of the project with the name asks about its parameters."""
        def asks():
            return len(self.decided.files_of_definitions(name)) <= MOST_DEFINITIONS_READ and any(map(self._asks_about_parameters, self.decided.functions_named(name)))
        return self.decided.kept(asks, name)

    def _asks_about_parameters(self, body):
        names = set(body.parameters) | set(body.keyword_only)
        return any(isinstance(node, ast.Name) and node.id in names for test in self._tests(body) for node in ast.walk(test.test))

    def _gives_something_else(self, body):
        """It returned None somewhere before the branch and does not any more; what it gives now is read with its callers."""
        path = self.files.get(body.module.path)
        tree = self.base.tree(path) if path and not may_give_none(body.node) else None
        if tree is None:
            return False
        return any(isinstance(node, FUNCTION_KINDS) and node.name == body.name and may_give_none(node) for node in ast.walk(tree))

    def _old_body(self, body):
        """The function under the same name in the version before."""
        path = self.files.get(body.module.path, body.module.path)
        module = self.old.engine.module(path) if path else None
        for node in module.functions if module is not None else ():
            other = Body(module, node)
            if other.name == body.name and getattr(other.owner, "name", "") == getattr(body.owner, "name", ""):
                return other
        return None

    def _was_decided(self, body, decision):
        before = self._old_body(body)
        if before is None:
            return True                     # moved or renamed: nothing says what the change did
        text = ast.unparse(decision.test)
        tests = [node for node in self._tests(before) if any(ast.unparse(part) == text for part in ast.walk(node.test) if isinstance(part, ast.expr))]
        old = self.old.of_function(before, tests, (decision.kind,))
        return not tests or self._is_too_much(body) or any(ast.unparse(one.test) == text for one in old)

    def _is_too_much(self, body):
        """The version before could not be read to the end: nothing says whether the branch decided it, so it is named as not examined."""
        if not self.old.unread and self.old.steps_left > 0:
            return False
        self.decided.unread.append((body.module.path, body.line, body.name))
        return True


def may_give_none(function):
    """By its text: a return without a value, return None, or an end that is no return."""
    returns, queue = [], list(function.body)
    while queue:
        node = queue.pop()
        if isinstance(node, ast.Return):
            returns.append(node.value)
        elif not isinstance(node, FUNCTION_KINDS + (ast.Lambda, ast.ClassDef)):
            queue += ast.iter_child_nodes(node)
    is_open = isinstance(function.body[-1], (ast.Assign, ast.Expr, ast.AugAssign, ast.For, ast.Pass)) or isinstance(function.body[-1], ast.If) and not function.body[-1].orelse
    return is_open or any(value is None or isinstance(value, ast.Constant) and value.value is None for value in returns)
