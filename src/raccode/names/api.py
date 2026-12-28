"""All checks of names over one project model: NameChecks(model).find(file) gives the hits of a file."""
import ast
import functools
import re

from raccode.model.base import all_nodes, dotted_text, is_test_path
from raccode.names.actions import ActionNames
from raccode.names.attributes import AttributeNames
from raccode.names.budget import Budget, OutOfSteps
from raccode.names.call_arguments import CallArguments
from raccode.names.closed import ClosedNames
from raccode.names.first_stop import FirstStop
from raccode.names.imported_names import AS_SCRIPT, AT_LOAD, IN_FUNCTION, ImportedNames
from raccode.names.in_use import InUse
from raccode.names.links import LinkNames
from raccode.names.local_names import LocalNames
from raccode.names.object_attributes import ObjectAttributes
from raccode.names.options import OptionNames
from raccode.names.own_attributes import OwnAttributes
from raccode.names.queries import QueryNames
from raccode.names.page_names import PageNames
from raccode.names.reached import REACHED, UNDECIDED, Ways
from raccode.names.routes import RouteNames
from raccode.names.runs import Runs
from raccode.names.template_files import TemplateFiles
from raccode.names.texts import Texts


ROUTE_RULES = {"route-name", "route-arguments", "route-text", "route-method", "route-address", "viewset-action"}

OBJECT_RULES = {"object-attribute", "method-attribute", "builtin-attribute"}
STOPS_WHEN_RUN = OBJECT_RULES | {"call-arguments", "project-import", "local-name"}   # said only of code that somebody runs


class NameChecks:
    def __init__(self, model, only=()):
        self.model, self.only, self._found = model, set(only), {}
        self._asks_for = None
        self.budget, self.not_checked = Budget(), set()   # not_checked: files with more work than one may take
        self.in_use, self.runs, self.ways = InUse(model), Runs(model), Ways(model)
        self.offers, self.texts = ClosedNames(model, self.budget), Texts(model, self.budget)
        self.parts = [QueryNames(self.offers, self.texts), OptionNames(self.offers, self.texts), AttributeNames(self.offers, self.texts), OwnAttributes(self.offers)]
        self.parts.append(ObjectAttributes(self.offers, self.parts[-1]))
        self.parts[-1].is_made = self.ways.is_made
        self.parts.append(CallArguments(self.offers, self.parts[-1]))
        self.ways.stops = FirstStop(model, self.budget, self.parts[-2:])
        self.parts.append(TemplateFiles(self.offers))
        self.parts.append(ImportedNames(model))
        self.parts.append(LocalNames(self.offers))
        self.template_parts = []
        self._add_routes()
        self.finds_of = dict(zip(self.parts, ({"query-name"}, None, {"attribute-text", "key-as-attribute"}, {"own-attribute"}, OBJECT_RULES, {"call-arguments"}, {"template-file"}, {"project-import"}, {"local-name"})))   # None: it looks at self.only itself

    def look_for(self, sub_rules):
        """Only these sub-rules are looked for from now on; an empty set: all."""
        if set(sub_rules) != self.only:
            self.only = set(sub_rules)
            self._found.clear()

    def learn(self):
        """What the search for names of queries reads of the whole project: done before a fork, the workers share it."""
        if self.model.django.used and (not self.only or "query-name" in self.only):
            self.parts[0].learn()

    def field_of_hook(self, info, method):
        """The field a method like clean_phone is meant for, None when nobody can tell."""
        self.budget.start()
        try:
            return self.parts[1].field_of_hook(info, method)
        except OutOfSteps:
            return None

    def _add_routes(self):
        routes = RouteNames(self.offers, self.texts, PageNames(self.model, self.in_use))
        links = LinkNames(self.offers, routes.table)
        self.parts += [routes, links, ActionNames(self.offers)]
        self.template_parts = [routes, links]
        self.in_use.is_unread_urls = self.runs.is_unread_urls = self.ways.is_unread_urls = lambda file: "urlpatterns" in self.model.source(file) and not routes.table.is_read(file)

    def find(self, file):
        """Hits of a Python file."""
        left_out = "/migrations/" in "/" + file or is_test_path(file) or "migrations.Migration)" in self.model.source(file)
        return self._kept_hits(file, () if left_out else (functools.partial(part.find, file) for part in self._wanted_parts()))

    def _wanted_parts(self):
        self.parts[1].only = self.only
        for part in self.parts:
            finds = self.finds_of.get(part, ROUTE_RULES)
            if not self.only or finds is None or finds & self.only:
                yield part

    def find_in_template(self, path, text):
        return self._kept_hits(path, () if is_test_path(path) else (functools.partial(part.find_in_template, path, text) for part in self.template_parts))

    def _kept_hits(self, file, searches):
        """Several rules ask for one file: it is searched once, as far as the budget goes."""
        if file not in self._found:
            self._found[file] = []
            self.budget.start()
            self.ways.forget()   # the answers for a file are the same whatever this process has read before
            self.offers.file = file
            try:
                for hit in self._shown(hit for search in searches for hit in search()):
                    if file.endswith(".py") and self._is_asked_before(file, hit):
                        continue
                    if hit.sub_rule in STOPS_WHEN_RUN and not self._is_run(file, hit):
                        continue
                    if hit.sub_rule == "template-file" and not self.runs.is_view_used(file, hit.line):
                        continue
                    if self.in_use.has_user(file, hit.line) if file.endswith(".py") else self.in_use.is_shown(file):
                        self._found[file].append(hit)
            except OutOfSteps:
                self.not_checked.add(file)
        return self._found[file]

    def _is_run(self, file, hit):
        verdict = self.ways.to(file, hit.line, is_strict=hit.sub_rule in ("project-import", "local-name")).verdict
        return verdict == REACHED or verdict == UNDECIDED and hit.sub_rule == "local-name"

    def _is_asked_before(self, file, hit):
        """if hasattr(Order, "total"): the code knows that the name may be missing in this model."""
        if hit.sub_rule == "key-as-attribute":   # hasattr() of a dict is the mistake itself
            return False
        if self._asks_for is None or self._asks_for[0] != file:
            self._asks_for = file, list(self._questions(file)) if "hasattr" in self.model.source(file) else []
        words, owner = set(hit.name.split("__")) | {getattr(hit.answer, "part", None)}, getattr(hit.answer, "owner", None)
        return any(start <= hit.line <= end and name in words and self._is_the_owner(asked, owner, file) for start, end, name, asked in self._asks_for[1])

    def _questions(self, file):
        """(first line, last line, name, the object) of the code that runs only when hasattr(object, name) holds."""
        for node in all_nodes(self.model.tree(file)):
            if isinstance(node, (ast.If, ast.IfExp)):
                test, body = node.test, node.body if isinstance(node.body, list) else [node.body]
            elif isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
                test, body = node.values[0], node.values[1:]
            else:
                continue
            for item in test.values if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And) else [test]:
                if isinstance(item, ast.Call) and isinstance(item.func, ast.Name) and item.func.id == "hasattr" and len(item.args) == 2 and isinstance(item.args[1], ast.Constant):
                    yield body[0].lineno, body[-1].end_lineno, item.args[1].value, item.args[0]

    def _is_the_owner(self, node, owner, file):
        last = (dotted_text(node) or "").rpartition(".")[2]
        if last in (owner, "model"):
            return True
        found = self.model.type_of(node, file)
        return found is not None and str(found.name).rpartition(".")[2] == owner

    def _may_be_unread(self, hit):
        """A file that does not parse speaks of the name: it may declare it, in a child of the form, a relation, a route."""
        part = getattr(hit.answer, "part", None) or hit.name
        return isinstance(part, str) and self.offers.unread.mentions(re.findall(r"\w+", part)[-1] if re.search(r"\w", part) else part)

    def _shown(self, hits):
        seen = set()
        for hit in hits:
            key = (hit.sub_rule, hit.line, hit.name)
            if key in seen or self.only and hit.sub_rule not in self.only or self._may_be_unread(hit):
                continue
            seen.add(key)
            hit.message = hit.message or message_of(hit)
            yield hit


WHEN_LOADED = {AT_LOAD: "ImportError as soon as this module is loaded", AS_SCRIPT: "ImportError when the file is started", IN_FUNCTION: "ImportError when the function runs"}


def message_of(hit):
    answer = hit.answer
    if hit.sub_rule == "own-attribute":
        near = answer.close_to(0.85)
        return "`{}`: no code of the project gives {} the attribute `{}`, the line stops with AttributeError{}".format(
            hit.name, answer.owner, answer.part, ", the closest name is `{}`".format(near) if near else "")
    if hit.sub_rule == "template-file":
        near = answer.close_to(0.8)
        return "`{}`: the project has no template of this name, TemplateDoesNotExist{}".format(hit.name, ", the closest name is `{}`".format(near) if near else "")
    if hit.sub_rule == "project-import":
        near = answer.close_to(0.8) if answer.kind == "name" else None
        return "`{}`: {} has no {}, {}{}".format(hit.name, answer.owner, "`{}`".format(answer.part) if answer.kind == "name" or "`" in answer.part else answer.part, WHEN_LOADED[hit.target], ", the closest name is `{}`".format(near) if near else "")
    if hit.sub_rule == "local-name":
        return "`{}` has no value here: every line of {} that gives it one lies on another way, UnboundLocalError".format(hit.name, answer.owner)
    if hit.sub_rule in OBJECT_RULES:
        near = answer.close_to(0.8)
        return "`{}`: {} has no attribute `{}`, the line stops with AttributeError{}".format(
            hit.name, answer.owner, answer.part, ", the closest name is `{}`".format(near) if near else "")
    near = answer.close_to()
    return "`{}`: {} has no {} `{}`{}".format(hit.name, answer.owner, answer.kind, answer.part, ", the closest name is `{}`".format(near) if near else "")


@functools.lru_cache(maxsize=1)   # goes with the other caches (shared.forget_half_learned): it holds the whole model
def name_checks(model):
    """The checks over a model, made once: what they read of the project is kept."""
    return NameChecks(model)
