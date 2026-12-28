"""Names written as text that nothing in the project answers to: fields in queries and options, routes, arguments of indirect calls."""
from raccode.core import CHECK, is_silent_rule, sub_rule_of
from raccode.flow.project import Engine
from raccode.names.api import name_checks
from raccode.rules.already_there import AlreadyThere
from raccode.shared import project_model
from raccode.syntax import ast

FIELD_NAME_FIXES = {
    "query-name": "use the name of a field, relation or annotation of this model, or add the annotation to the query",
    "view-option": "use a field of the model the view reads, or annotate it in get_queryset()",
    "admin-option": "use a field of the model, or a method of the admin class listed in readonly_fields",
    "filter-field": "set field_name (or the first item of the pair) to a field of the filtered model",
    "serializer-field": "set source to an attribute the model has, or add the property or annotation it reads",
    "serializer-meta": "write the name of the field as the serializer has it",
    "form-option": "write the name of a field of the form, or delete the entry",
    "form-key": "use the name of a field of the form",
    "hook-name": "rename the method to the prefix and the name of a field, else delete it: nothing calls it",
    "method-name": "write the method, or give the name of the one that exists",
    "key-as-attribute": "read the key with get() or in",
    "attribute-text": "use the name of an attribute the class has",
    "own-attribute": "assign it in __init__, or use the name the class has",
    "object-attribute": "use a name the class has, or add the attribute to the class",
    "method-attribute": "use a name the class has, or add the attribute to the class",
    "builtin-attribute": "use a method the value has, or make the value of the class the code expects",
    "template-file": "write the template, or use the name of one that exists",
    "project-import": "import a module or a name the project has, or write the missing one",
    "local-name": "give the variable a value on this way too, or read another one",
    "call-arguments": "give the arguments the function takes, or change the function together with all its callers",
}
ROUTE_NAME_FIXES = {
    "route-name": "use the name of an existing route, with its namespace, or add the route",
    "route-arguments": "give exactly the arguments the route captures",
    "route-text": "path() compares the text as it stands: write <int:pk> converters or use re_path(); start a re_path() with ^",
    "route-method": "send the method the view answers, or add this method to the view",
    "route-address": "write the address with {% url %} or reverse(), so that it follows the route",
    "viewset-action": "use the name of an action the viewset has",
}
LINKS = ("route-name", "route-arguments")
NOT_ALL_CHECKED = "names written as text were not all checked"


def _say_what_is_unchecked(checks, file_path, findings):
    if file_path in checks.not_checked:
        findings.add(CHECK, file_path, 1, "CHECKS_SKIPPED", NOT_ALL_CHECKED + " in this file: the search takes more than {} steps.".format(checks.budget.limit),
                     "compare the names of fields and routes in its texts with the models and urls.py yourself")


def _checks_of_the_run():
    """The checks of names, told to look only for what the report would show: they are most of the work."""
    checks = name_checks(project_model())
    shown = {name for code, names in (("UNKNOWN_MEMBER", FIELD_NAME_FIXES), ("ROUTE_MISMATCH", ROUTE_NAME_FIXES)) for name in names if not is_silent_rule("{}/{}".format(code, name))}
    checks.look_for(shown if shown and len(shown) < len(FIELD_NAME_FIXES) + len(ROUTE_NAME_FIXES) else ())
    return checks


def learn_names():
    """Before the workers fork."""
    if not is_silent_rule("UNKNOWN_MEMBER/query-name"):
        _checks_of_the_run().learn()


def check_unknown_names(file_path, changed_lines, findings):
    """A field, method or attribute named by a text that the class, with everything that adds to it, does not have."""
    checks = _checks_of_the_run()
    for hit in checks.find(file_path):
        if hit.is_of(changed_lines) and hit.sub_rule in FIELD_NAME_FIXES:
            findings.add(CHECK, file_path, hit.line, "UNKNOWN_MEMBER", hit.message, FIELD_NAME_FIXES[hit.sub_rule],
                         sub_rule=sub_rule_of("UNKNOWN_MEMBER", hit.sub_rule))
    _say_what_is_unchecked(checks, file_path, findings)


def _never_runs(file_path, line):
    """The line stands in a branch whose condition an earlier line, a decorator or every caller has decided the other way.
    For the first two a call in between counts only when it gets the thing itself: find(user=request.user) does not sign anybody out."""
    model = project_model()
    known = AlreadyThere(model, Engine(model))
    module = known.engine.module(file_path)
    around = [one for one in module.functions if one.lineno <= line <= one.end_lineno] if module is not None else ()
    function = max(around, key=lambda one: one.lineno, default=None)
    branches = {}       # line of the condition: the answer that leads to the line
    for node in module.scope_nodes(function, ast.If) if function is not None else ():
        for answer, block in ((True, node.body), (False, node.orelse)):
            if block and block[0].lineno <= line <= block[-1].end_lineno:
                branches[node.lineno] = answer
    return bool(branches) and any(one.test is one.node.test and one.answer is not branches[one.line] and (one.proof == "full" or not any("caller" in fact.source for fact in one.facts))
                                  for one in known.checks(file_path, set(branches)) if one.kind == "decided")


def check_route_names(file_path, changed_lines, findings, template_text=None):
    """A route name, address, method or action that no registered route or viewset answers to."""
    checks = _checks_of_the_run()
    for hit in checks.find(file_path) if template_text is None else checks.find_in_template(file_path, template_text):
        if hit.line in changed_lines and hit.sub_rule in ROUTE_NAME_FIXES and not (hit.sub_rule in LINKS and template_text is None and _never_runs(file_path, hit.line)):
            findings.add(CHECK, file_path, hit.line, "ROUTE_MISMATCH", hit.message, ROUTE_NAME_FIXES[hit.sub_rule],
                         sub_rule=sub_rule_of("ROUTE_MISMATCH", hit.sub_rule))
    if template_text is not None:   # for a Python file check_unknown_names says it
        _say_what_is_unchecked(checks, file_path, findings)
