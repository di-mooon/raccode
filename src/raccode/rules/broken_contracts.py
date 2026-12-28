"""broken_contracts.py - CONTRACT_BROKEN: code that the framework or Python calls in another way than its author thought, so it fails or never runs.

- signal-receiver: Django calls receiver(signal=..., sender=..., **named): a parameter of another name is missing, one without **kwargs is refused;
- shadowed-route: an earlier route with a parameter answers every address of this one;
- two-actions-one-path: two @action of one view set with one url_path are two routes, only the first one is asked, the methods of the other get 405;
- queryset-of-class: self.queryset of a view is evaluated: the rows are kept in the class until the process ends (a generic view raises RuntimeError);
- formset-without-management: a template writes the forms of a formset one by one and no management_form: the formset is never valid;
- name-in-class-body: `total = total` in the body of a class inside a function does not see the variable of the function: NameError."""
import re

from raccode.core import CHECK, is_test_file, read_text, sub_rule_of
from raccode.model.base import ExternalClass, all_nodes, dotted_text, constant_value as model_constant, keyword_value as model_keyword, last_part as model_last_part
from raccode.shared import files_with, project_model
from raccode.syntax import ast

# what the signals of Django send beside signal and sender
SENT = {"pre_save": "instance raw using update_fields", "post_save": "instance created raw using update_fields", "pre_delete": "instance using origin", "post_delete": "instance using origin",
        "pre_init": "args kwargs", "post_init": "instance", "m2m_changed": "instance action reverse model pk_set using", "class_prepared": "",
        "pre_migrate": "app_config verbosity interactive stdout using plan apps", "post_migrate": "app_config verbosity interactive stdout using plan apps",
        "request_started": "environ scope", "request_finished": "", "got_request_exception": "request", "setting_changed": "setting value enter", "connection_created": "connection",
        "user_logged_in": "request user", "user_logged_out": "request user", "user_login_failed": "credentials request"}
SIGNAL_MODULES = ("django.db.models.signals.", "django.core.signals.", "django.contrib.auth.signals.", "django.db.backends.signals.", "django.test.signals.")
ROUTE_METHODS = ("get", "post", "put", "patch", "delete", "head", "options")
FASTAPI_ROUTERS = ("fastapi.FastAPI", "fastapi.applications.FastAPI", "fastapi.APIRouter", "fastapi.routing.APIRouter")
CONVERTERS = {"str": "[^/]+", "int": "[0-9]+", "slug": "[-a-zA-Z0-9_]+", "uuid": "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "path": ".+", "float": r"[0-9]+(?:\.[0-9]+)?"}
SAMPLES = {"str": "q~w", "int": "7", "slug": "q-w", "uuid": "0a0a0a0a-0a0a-4a0a-8a0a-0a0a0a0a0a0a", "path": "q~w/e~r", "float": "7.5"}
FORMSET_LOOP = re.compile(r"\{%-?\s*for\s+\w+(?:\s*,\s*\w+)*\s+in\s+(\w*formset)(?:\.forms)?\s*-?%\}")


def check_broken_contracts(file_path, changed_lines, findings):
    if is_test_file(file_path):
        return
    for find in (broken_receivers, shadowed_routes, actions_of_one_path, evaluated_class_queryset, names_in_class_body):
        for form, line, message, fix in find(project_model(), file_path):
            if line in changed_lines:
                findings.add(CHECK, file_path, line, "CONTRACT_BROKEN", message, fix, sub_rule=sub_rule_of("CONTRACT_BROKEN", form))


def check_formset_template(file_path, changed_lines, findings):
    for form, line, message, fix in formsets_without_management(project_model(), file_path):
        if line in changed_lines:
            findings.add(CHECK, file_path, line, "CONTRACT_BROKEN", message, fix, sub_rule=sub_rule_of("CONTRACT_BROKEN", form))


# ---- signals of Django

def broken_receivers(model, file_path):
    source = model.source(file_path)
    if "django" not in source and "signals" not in source or "receiver(" not in source and ".connect(" not in source:
        return
    tree = model.tree(file_path) or ast.Module([], [])
    bound = [node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))] + [
        name.id for node in tree.body if isinstance(node, ast.Assign) for name in node.targets if isinstance(name, ast.Name)]
    functions = {node.name: node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and bound.count(node.name) == 1}
    for function in functions.values():
        received = [sent_names(model, item.args[0], file_path) if is_receiver(model, item, file_path) and is_sent_by_django(model, item, file_path) else None
                    for item in function.decorator_list]
        if received and None not in received:
            yield from refused_call(function, set.intersection(*received))
    for node in all_nodes(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "connect" and node.args and isinstance(node.args[0], ast.Name):
            function, sent = functions.get(node.args[0].id), sent_names(model, node.func.value, file_path) if is_sent_by_django(model, node, file_path) else None
            if function is not None and not function.decorator_list and sent is not None:
                yield from refused_call(function, sent)


def is_receiver(model, decorator, file_path):
    return isinstance(decorator, ast.Call) and bool(decorator.args) and model.decorator_name(decorator, file_path) == "django.dispatch.receiver" or (
        isinstance(decorator, ast.Call) and bool(decorator.args) and model.decorator_name(decorator, file_path) == "django.dispatch.dispatcher.receiver")


def is_sent_by_django(model, call, file_path):
    """sender=PriceImport, a plain class of the project: only the project itself sends the signal for it, with names of its own."""
    sender = model_keyword(call, "sender")
    info = model.class_info(model.resolve(sender, file_path)) if sender is not None and dotted_text(sender) else None
    return info is None or info.unknown_base or model.is_subclass(info, "django.db.models.Model") or model.is_subclass(info, "django.db.models.base.Model")


def sent_names(model, node, file_path):
    """The names that come with every one of the signals; None: not all of them are signals of Django."""
    found = []
    for item in node.elts if isinstance(node, (ast.List, ast.Tuple)) else [node]:
        definition = model.resolve(item, file_path) if dotted_text(item) else None
        name = definition.name if definition is not None else ""
        if not name.startswith(SIGNAL_MODULES) or model_last_part(name) not in SENT:
            return None
        found.append({"signal", "sender", *SENT[model_last_part(name)].split()})
    return set.intersection(*found) if found else None


def refused_call(function, sent):
    given = function.args
    plain = given.args + given.kwonlyargs
    optional = {item.arg for item in given.args[len(given.args) - len(given.defaults):]} | {item.arg for item, value in zip(given.kwonlyargs, given.kw_defaults) if value is not None}
    missing = [item.arg for item in given.posonlyargs + plain if item.arg not in optional and (item.arg not in sent or item in given.posonlyargs)]
    if missing:
        yield ("signal-receiver", function.lineno, "Django calls {}(signal=..., sender=..., ...) with names only and never gives `{}`: every signal ends in TypeError.".format(function.name, missing[0]),
               "name the parameters as they are sent: def {}(sender, **kwargs)".format(function.name))
    elif given.kwarg is None and not sent <= {item.arg for item in plain}:   # with every name taken it works while DEBUG is off
        yield ("signal-receiver", function.lineno, "{}() takes no **kwargs: Django refuses the receiver with DEBUG on, and calls it with names it does not take.".format(function.name),
               "add **kwargs to the parameters")


# ---- routes

def shadowed_routes(model, file_path):
    source = model.source(file_path)
    if "fastapi" in source:
        yield from shadowed_fastapi_routes(model, file_path)
    if "urlpatterns" in source:
        found = list(shadowed_url_patterns(model, file_path))
        if found and is_included_list(model, file_path):
            yield from found


def is_included_list(model, file_path):
    """Another module includes this list of addresses, or the settings name it as ROOT_URLCONF: else no address of it exists."""
    *folders, name = file_path[:-3].removesuffix("/__init__").split("/")
    above = re.escape(folders[-1]) if folders else ""
    text = re.compile(r"[\"'](?:[\w.]+\.)?{}[\"']".format(above + r"\." + re.escape(name) if above else re.escape(name)))
    taken = re.compile(r"(?:\bfrom\s+[\w.]+\s+)?\bimport\b[^#\n]*(?<![\w.])(?:[\w.]*\b{0}\.)?{1}\b|\bfrom\s+[\w.]*\b{1}\s+import\b[^#\n]*\burl".format(above, re.escape(name)))
    for file in model.files_with(name):
        source = model.source(file)
        if text.search(source) or file != file_path and "include" in source and any(is_of_folder(match[0], above) for match in taken.finditer(source)):
            return True
    return False


def is_of_folder(line, above):
    """`from .orders import urls`, `import shop.orders.urls`: the module of this folder, not models of another package."""
    return not above or "from ." in line or re.search(r"\b{}\b".format(above), line) is not None


def is_mounted(model, node, file_path):
    """The router is the application itself, or another module or include_router() takes it."""
    key = model.resolve(node, file_path).key
    router = model.web.routers.get(key)
    if router is None or router.is_app or router.parents:
        return True
    name = file_path[:-3].split("/")[-1] if not file_path.endswith("/__init__.py") else file_path.split("/")[-2]
    word = re.compile(r"\b{}\b".format(re.escape(name)))
    return any(word.search(model.source(file)) for file in model.files_with(name) if file != file_path)


def shadowed_fastapi_routes(model, file_path):
    earlier = {}
    for node in (model.tree(file_path) or ast.Module([], [])).body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in reversed(node.decorator_list):
            called = decorator.func if isinstance(decorator, ast.Call) else None
            if not isinstance(called, ast.Attribute) or called.attr not in ROUTE_METHODS or not is_router(model, called.value, file_path):
                continue
            path = model_constant(decorator.args[0] if decorator.args else model_keyword(decorator, "path"))
            if not isinstance(path, str):
                continue
            known = earlier.setdefault((ast.unparse(called.value), called.attr), [])
            first = catching_route(path, [route for route in known if route[2] is not node], r"\{(\w+)(?::(\w+))?\}")
            if first is not None and is_mounted(model, called.value, file_path):
                yield ("shadowed-route", decorator.lineno, "`{}` of line {} answers every {} of `{}`: {}() never runs.".format(first[0], first[1], called.attr.upper(), path, node.name),
                       "declare this route before the one with the parameter")
            known.append((path, decorator.lineno, node))   # several addresses of one function: whichever answers, it runs


def is_router(model, node, file_path):
    definition = model.resolve(node, file_path) if dotted_text(node) else None
    value = model.value_of(definition) if definition is not None else None
    if not isinstance(value, ast.Call):
        return False
    made = model.type_of(value, definition.file)
    return made is not None and made.kind == "instance" and any(made.name == name or model.is_subclass(made, name) for name in FASTAPI_ROUTERS)


def catching_route(path, earlier, parameter):
    """The first earlier route whose pattern takes every address of the path. parameter: groups (name, converter)."""
    kinds = [match[2] or "str" for match in re.finditer(parameter, path)]
    if any(kind not in SAMPLES for kind in kinds):
        return None
    address = re.sub(parameter, lambda match: SAMPLES[match[2] or "str"], path)
    for route in earlier:
        parts = re.split(parameter, route[0])   # text, name, converter, text ...
        kinds_there = [parts[at] or "str" for at in range(2, len(parts), 3)]
        if not kinds_there or any(kind not in CONVERTERS for kind in kinds_there) or re.sub(parameter, r"\2", route[0]) == re.sub(parameter, r"\2", path):
            continue
        pattern = "".join(re.escape(part) if at % 3 == 0 else CONVERTERS[part or "str"] if at % 3 == 2 else "" for at, part in enumerate(parts))
        if re.fullmatch(pattern, address):
            return route
    return None


def shadowed_url_patterns(model, file_path):
    for node in (model.tree(file_path) or ast.Module([], [])).body:
        if not isinstance(node, ast.Assign) or not any(isinstance(item, ast.Name) and item.id == "urlpatterns" for item in node.targets) or not isinstance(node.value, ast.List):
            continue
        earlier = []
        for call in node.value.elts:
            if not isinstance(call, ast.Call) or len(call.args) < 2 or model.decorator_name(call, file_path) not in ("django.urls.path", "django.urls.conf.path"):
                continue
            path, view = model_constant(call.args[0]), call.args[1]
            if not isinstance(path, str) or isinstance(view, ast.Call) and model_last_part(dotted_text(view.func) or "") == "include":
                continue
            turned = re.sub(r"<(?:(\w+):)?(\w+)>", lambda match: "{%s:%s}" % (match[2], match[1] or "str"), path)
            first = catching_route(turned, [item for item in earlier if item[2] != ast.unparse(view)], r"\{(\w+)(?::(\w+))?\}")
            if first is not None:
                yield ("shadowed-route", call.lineno, "the route of line {} takes every address of `{}`: this view is never called.".format(first[1], path), "move this route before the one with the parameter")
            earlier.append((turned, call.lineno, ast.unparse(view)))


# ---- Django REST framework

def actions_of_one_path(model, file_path):
    source = model.source(file_path)
    if source.count("url_path") < 1 or "action" not in source:
        return
    for node in all_nodes(model.tree(file_path) or ast.Module([], [])):
        if not isinstance(node, ast.ClassDef):
            continue
        earlier = {}
        for function in node.body:
            for decorator in getattr(function, "decorator_list", ()):
                if not isinstance(decorator, ast.Call) or model.decorator_name(decorator, file_path) != "rest_framework.decorators.action":
                    continue
                path = model_keyword(decorator, "url_path")
                path = function.name if path is None or isinstance(path, ast.Constant) and path.value is None else model_constant(path)
                detail = model_constant(model_keyword(decorator, "detail"))
                if not isinstance(path, str) or not isinstance(detail, bool):
                    continue
                first = earlier.setdefault((path.strip("/"), detail), function)
                if first is not function and first.name != function.name and is_routed_by_the_framework(model, node, file_path):
                    asked, lost = sorted((first.name, function.name))   # the router takes the actions in the order of their names
                    yield ("two-actions-one-path", decorator.lineno, "{}() and {}() have the same address `{}`: the router gives it to {}() alone, {}() is never called.".format(first.name, function.name, path, asked, lost),
                           "write @{}.mapping.<method> above {}() in place of @action".format(first.name, function.name))


def is_routed_by_the_framework(model, class_node, file_path):
    """register() of a router of the framework itself takes the view set, and nobody binds its methods by hand with as_view({...})."""
    info = model.class_info(class_node, file_path)
    if info is None or info.unknown_base:
        return False
    names = {info.name} | {item.name for item in model.subclasses(info)}
    routed = False
    for name in {model_last_part(name) for name in names}:
        for file in model.files_with(name):
            source = model.source(file)
            if re.search(r"\b{}\.as_view\(".format(re.escape(name)), source):
                return False
            for call in all_nodes(model.tree(file) or ast.Module([], [])) if ".register(" in source else ():
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "register" and len(call.args) > 1 and model_last_part(dotted_text(call.args[1]) or "") == name:
                    router = model.type_of(call.func.value, file)
                    if router is None or not router.name.startswith("rest_framework.routers."):
                        return False
                    routed = True
    return routed


def evaluated_class_queryset(model, file_path):
    if "self.queryset" not in model.source(file_path):
        return
    for node in all_nodes(model.tree(file_path) or ast.Module([], [])):
        info = model.class_info(node, file_path) if isinstance(node, ast.ClassDef) else None
        if info is None or info.unknown_base or not model.is_subclass(info, "rest_framework.generics.GenericAPIView") or not is_kept_in_class(model, info):
            continue
        is_set = model.is_subclass(info, "rest_framework.viewsets.ViewSetMixin")
        for item in ast.walk(node):
            if takes_rows(item):
                yield ("queryset-of-class", item.lineno, "self.queryset is read here itself: {}.".format(
                    "its rows are kept in the class, so every later request gets the old ones" if is_set else "Django REST framework raises RuntimeError"),
                       "call self.get_queryset()")


def is_kept_in_class(model, info):
    """queryset = Order.objects.filter(...) in the class, and no line of the project puts another one on the object."""
    given = info.attributes.get("queryset")
    value = getattr(given, "value", None)
    if not isinstance(value, ast.Call) or not re.search(r"\bobjects\.\w+\(", ast.unparse(value)):   # not a manager, a property or a tuple
        return False
    family = [item for item in info.mro if not isinstance(item, ExternalClass)]
    return not any("queryset" in item.methods or re.search(r"\.queryset\s*=(?!=)|setattr\(\s*self", model.source(item.file)) for item in family)


def takes_rows(node):
    """The place reads the rows of self.queryset itself, not of a copy made by .all() or .filter()."""
    def is_it(item):
        return isinstance(item, ast.Attribute) and ast.unparse(item) == "self.queryset"
    if isinstance(node, (ast.For, ast.comprehension)):
        return False if isinstance(node, ast.comprehension) else is_it(node.iter)
    if not isinstance(node, ast.Call) or not node.args or not is_it(node.args[0]):
        return False
    if isinstance(node.func, ast.Name) and node.func.id in ("len", "list", "bool", "sorted", "tuple", "set"):
        return True
    return model_constant(model_keyword(node, "many")) is True


# ---- templates

def formsets_without_management(model, file_path):
    text = read_text(file_path) or ""
    found = list(FORMSET_LOOP.finditer(text))
    if not found or "<form" not in text and "{% extends" not in text or re.search(r"management_form|TOTAL_FORMS", text):
        return
    beside = [name for name in re.findall(r"\{%-?\s*(?:include|extends)\s+[\"']([^\"']+)", text)]
    around = [path for path in files_with(file_path.rpartition("/")[2], "*.html") if path != file_path]
    for path in files_with("management_form", "*.html", "*.js", "*.py") + files_with("TOTAL_FORMS", "*.html", "*.js", "*.ts", "*.py"):
        if path in around or any(path.endswith(name) for name in beside) or path.endswith((".js", ".ts", ".py")):
            return
    for match in found[:1]:
        if not is_bound_formset(model, match[1]) or has_a_form_in_each_row(text, match):
            continue
        if not re.search(r"\{\{-?\s*" + match[1] + r"(?:\s*\||\s*-?\}\}|\.as_)|\{%\s*crispy\s+" + match[1], text):
            yield ("formset-without-management", text.count("\n", 0, match.start()) + 1, "the forms of `{0}` are written one by one and {0}.management_form is not: the formset is never valid when it is sent.".format(match[1]),
                   "write {{{{ {}.management_form }}}} inside the form".format(match[1]))


def is_bound_formset(model, name):
    """A view gives the page OrderFormSet(request.POST): it is a formset, and what the page sends is read by it."""
    given = re.compile(r"(?:\b{0}|[\"']{0}[\"']\]?)\s*[=:]\s*(\w+)\(\s*(?:data\s*=\s*)?(?:self\.)?request\.POST".format(re.escape(name)))
    for file in model.files_with(name):
        for match in given.finditer(model.source(file)) if file.endswith(".py") else ():
            definition = model.resolve(ast.Name(match[1], ast.Load()), file)
            value = model.value_of(definition) if definition is not None else None
            if isinstance(value, ast.Call) and model_last_part(dotted_text(value.func) or "").endswith("formset_factory"):
                return True
    return False


def has_a_form_in_each_row(text, loop):
    """{% for form in formset %}<form ...>: each row is sent alone, no formset reads it."""
    inside = text[loop.end():]
    end = re.search(r"\{%-?\s*endfor", inside)
    return "<form" in (inside[:end.start()] if end else inside)


# ---- Python

def names_in_class_body(model, file_path):
    tree = model.tree(file_path)
    if tree is None or "    class " not in model.source(file_path):
        return
    outside = {name.id for name in ast.walk(tree) if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store) and model.enclosing_function(name, file_path) is None}
    for function in all_nodes(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        given = {item.arg for item in [*function.args.posonlyargs, *function.args.args, *function.args.kwonlyargs]}
        for inner in function.body:
            for class_node in [inner] if isinstance(inner, ast.ClassDef) else ():
                known = set()
                for item in class_node.body:
                    value = getattr(item, "value", None)
                    targets = item.targets if isinstance(item, ast.Assign) else [item.target] if isinstance(item, ast.AnnAssign) else []
                    names = {target.id for target in targets if isinstance(target, ast.Name)}
                    if value is not None:
                        read = {name.id for name in ast.walk(value) if isinstance(name, ast.Name)} if not isinstance(value, ast.Lambda) else set()
                        stored = {name.id for line in class_node.body for name in ast.walk(line) if isinstance(line, (ast.Assign, ast.AnnAssign)) and isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store)}
                        for name in sorted(read & given & stored - known - outside - set(dir(__import__("builtins")))):
                            yield ("name-in-class-body", item.lineno, "the body of class {} assigns `{}` itself, so it does not see the parameter of {}(): NameError.".format(class_node.name, name, function.name),
                                   "give the parameter another name")
                    known |= names
