"""What do the views give to a page? {% if tickets %} in a page whose only view gives it {"form": form} is never true.

    PageNames(model, in_use).lacks(template, name): True when every way the page is shown is read, and none gives the name."""
import ast
import re

from raccode.model.base import FUNCTION_NODES, ExternalClass, constant_value, dotted_text, is_test_path, keyword_value, last_part

SHOWS = {"render": 2, "TemplateResponse": 2, "render_to_string": 1}   # the place of the context among the arguments
SHOWN_FROM = re.compile(r"(?:(?:django\.)?shortcuts\.|(?:django\.)?(?:template\.)?(?:loader|response)\.)?(\w+)$")   # not self.render()
PROCESSORS = re.compile(r"context_processors$", re.I)
QUIET_PROCESSORS = ("django.", "social_django.", "sekizai.", "constance.")   # what they give is known: GIVEN of the dead branches
TEMPLATE_PLACE = re.compile(r"(?:^|/)(?:templates|jinja2)/(.+)$")
TAKES = re.compile(r"{%[-+]?\s*(?P<word>include|extends)\s+[\"'](?P<page>[^\"']+)[\"'](?P<rest>[^%]*)%}")
OTHER_TAKES = re.compile(r"{%[-+]?\s*(?:include|extends)\s+[^\"'\s]")   # {% extends base %}
BINDS = re.compile(r"\b(\w+)\s*=(?!=)|\bas\s+(\w+(?:\s*,\s*\w+)*)|{%[-+]?\s*for\s+([\w\s,]+?)\s+in\s|{%[-+]?\s*(?:set|macro|call|import|from)\b([^%]*)%}")
GENERIC = ("django.views.", "django.contrib.auth.views.", "django.contrib.auth.mixins.", "django.contrib.messages.views.", "builtins.", "abc.", "typing.")   # a form, a widget, a view of an API has names of its own
METHODS = {"get", "post", "setup", "dispatch", "as_view", "render_to_response", "get_context_data", "get_context_object_name"}
WRITES_CONTEXT = re.compile(r"context_processor|templatetags|middleware|jinja")   # folders and files whose code gives names to every page
SAYS_IT_WRITES = re.compile(r"\btakes_context\b|\.globals\b|\bLibrary\(\)|\bprocess_template_response\b")
STEPS = 4


class PageNames:
    def __init__(self, model, in_use):
        self.model, self.in_use, self._pages, self._wide, self._common, self._texts, self._indexes, self._late = model, in_use, {}, None, (), {}, {}, None

    def lacks(self, template, name):
        place = TEMPLATE_PLACE.search(template)
        if place is None or self._is_given_everywhere(name):
            return False
        given = self.of_page(place.group(1), STEPS)
        return given is not None and name not in given

    def of_page(self, page, steps):
        """Names the page may have, None when one of its ways cannot be read."""
        if page not in self._pages:
            self._pages[page] = None   # a page that includes itself
            self._pages[page] = self._read(page, steps)
        return self._pages[page]

    def _read(self, page, steps):
        if steps == 0 or self.in_use.is_named_otherwise(page):
            return None
        found, ways = self._bound_in(page, STEPS), 0
        if found is None:
            return None
        for file, line in self.in_use.places_of(page):
            if is_test_path(file):
                continue
            given = self._of_code(file, line, page) if file.endswith(".py") else self._of_other_page(file, line, page, steps)
            if given is None:
                return None
            found, ways = found | given, ways + 1
        return found if ways else None

    # ---------- pages ----------
    def _bound_in(self, page, steps):
        """Names the page itself and those it extends give: with, for, a tag with "as"."""
        text = self._text(page)
        if text is None or steps == 0:
            return None
        found = {name for match in BINDS.finditer(text) for part in match.groups() if part for name in re.findall(r"\w+", part)}
        if OTHER_TAKES.search(text):
            return None
        for match in TAKES.finditer(text):
            if match.group("word") == "extends":
                above = self._bound_in(match.group("page"), steps - 1)
                if above is None:
                    return None
                found |= above
        return found

    def _text(self, page):
        """The page as every folder of templates has it; None for one of a library."""
        if page not in self._texts:
            texts = [self.model.source(file) for file in self.in_use.files_of(page)]
            self._texts[page] = "\n".join(texts) if texts else None
        return self._texts[page]

    def _of_other_page(self, file, line, page, steps):
        """{% extends "page" %} and {% include "page" with x=y %}: all the names of the page around it, and what stands in the tag."""
        place = TEMPLATE_PLACE.search(file)
        rows = self.model.source(file).split("\n")
        if place is None or line > len(rows) or not any(match.group("page") == page for match in TAKES.finditer("\n".join(rows[max(0, line - 4):line + 3]))):
            return None
        return self.of_page(place.group(1), steps - 1)   # its own bindings hold the names of "with" too

    # ---------- code ----------
    def _of_code(self, file, line, page):
        index = self._index(file)
        texts = [node for node in index.texts.get(page, ()) if node.lineno <= line <= node.end_lineno] if index is not None else ()
        parts = [self._of_text(index, node, file) for node in texts]
        return set().union(*parts) if parts and None not in parts else None

    def _of_text(self, index, text, file):
        user = index.above.get(id(text))
        if isinstance(user, ast.keyword):
            user = index.above.get(id(user))
        if isinstance(user, ast.Call):
            return self._of_call(user, file)
        if isinstance(user, ast.Assign) and any(getattr(target, "id", None) == "template_name" for target in user.targets) and isinstance(index.above.get(id(user)), ast.ClassDef):
            return self._of_class(index.above[id(user)], file)
        return None

    def _index(self, file):
        tree = self.model.tree(file)
        kept = self._indexes.get(file)
        if tree is not None and (kept is None or kept.tree is not tree):
            while len(self._indexes) > 8:   # each one keeps the tree of its file
                self._indexes.pop(next(iter(self._indexes)))
            kept = self._indexes[file] = Index(tree)
        return kept if tree is not None else None

    def _of_call(self, call, file):
        short = self._shows(call, file)
        if short is None or short == "TemplateResponse" and self._is_changed_later() or any(isinstance(item, ast.Starred) for item in call.args) or any(word.arg is None for word in call.keywords):
            return None
        position = SHOWS[short]
        context = keyword_value(call, "context") or (call.args[position] if len(call.args) > position else None)
        return set() if context is None else self._of_value(context, file, STEPS)

    def _shows(self, call, file):
        """render, TemplateResponse, render_to_string when the name is imported from Django; one of a library may add names."""
        name = dotted_text(call.func) or ""
        shown = SHOWN_FROM.match(name)
        if shown is None or shown.group(1) not in SHOWS or self.model.resolve_call(call, file):
            return None
        modules = [module for module, given in self._index(file).imports if given == name.split(".")[0]]
        if any(isinstance(item, ast.Name) and isinstance(item.ctx, ast.Store) and item.id == name.split(".")[0] for item in self._index(file).nodes):   # render = with_flags(render)
            return None
        return shown.group(1) if modules and all(module.startswith("django.") or module == "django" for module in modules) else None

    def _is_changed_later(self):
        """response.context_data["total"] = 1 in a view, a decorator, a middleware."""
        if self._late is None:
            self._late = any(re.search(r"\.context_data\b", self.model.source(file)) for file in self.model.files_with("context_data") if not is_test_path(file))
        return self._late

    def _of_value(self, node, file, steps):
        """Keys of a dictionary, None when one of them is not known."""
        if steps == 0:
            return None
        if isinstance(node, ast.Constant) and node.value is None:
            return set()
        if isinstance(node, ast.Dict):
            found = set()
            for key, value in zip(node.keys, node.values):
                part = self._of_value(value, file, steps - 1) if key is None else {key.value} if isinstance(key, ast.Constant) and isinstance(key.value, str) else None
                if part is None:
                    return None
                found |= part
            return found
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            left, right = self._of_value(node.left, file, steps - 1), self._of_value(node.right, file, steps - 1)
            return left | right if left is not None and right is not None else None
        if isinstance(node, ast.Call):
            return self._of_made(node, file, steps)
        if isinstance(node, ast.Name):
            return self._of_name(node, file, steps)
        return None

    def _of_made(self, call, file, steps):
        """dict(a=1), super().get_context_data(**kwargs), a function of the project that returns a dictionary."""
        name = dotted_text(call.func) or ""
        if name == "dict":
            parts = [self._of_value(item, file, steps - 1) for item in [*call.args, *(word.value for word in call.keywords if word.arg is None)]]
            return None if any(part is None for part in parts) else set().union(*parts, {word.arg for word in call.keywords if word.arg})
        if is_handed_up(call):   # the classes above are read by themselves
            parts = [self._of_value(word.value, file, steps - 1) for word in call.keywords if word.arg is None and (self._rest_of(call, file) is None or dotted_text(word.value) != self._rest_of(call, file))]
            return None if call.args or any(part is None for part in parts) else set().union(*parts, {word.arg for word in call.keywords if word.arg})
        targets = [target for target in self.model.resolve_call(call, file) if getattr(target, "node", None) is not None]
        if len(targets) != 1 or not isinstance(targets[0].node, ast.FunctionDef) or targets[0].node.decorator_list:
            return None
        return self._of_returns(targets[0].node, targets[0].file, steps - 1)

    def _rest_of(self, node, file):
        """kwargs of def get_context_data(self, **kwargs) around the node."""
        function = self._function_around(node, file)
        return function.args.kwarg.arg if function is not None and function.args.kwarg is not None else None

    def _of_returns(self, function, file, steps):
        found = set()
        returned = [item for item in own_nodes(function) if isinstance(item, ast.Return)]
        if not returned or any(isinstance(item, (ast.Yield, ast.YieldFrom)) for item in own_nodes(function)):
            return None
        for item in returned:
            part = self._of_value(item.value, file, steps) if item.value is not None else set()
            if part is None:
                return None
            found |= part
        return found

    def _of_name(self, node, file, steps):
        """context = {...}; context["total"] = 1; context.update(more). Any other use may change it."""
        function = self._function_around(node, file)
        if function is None or any(part.arg == node.id for part in [*function.args.args, *function.args.kwonlyargs, *function.args.posonlyargs, function.args.vararg, function.args.kwarg] if part is not None):
            return None
        found, made, known = set(), 0, set()
        for item in own_nodes(function):
            part = set()
            if isinstance(item, (ast.Assign, ast.AnnAssign)) and item.value is not None:
                for target in item.targets if isinstance(item, ast.Assign) else [item.target]:
                    if isinstance(target, ast.Name) and target.id == node.id:
                        part, made = self._of_value(item.value, file, steps - 1), made + 1
                        known.add(id(target))
                    elif isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name) and target.value.id == node.id:
                        part = {constant_value(target.slice)} if isinstance(constant_value(target.slice), str) else None
                        known.add(id(target.value))
                    if part is None:
                        return None
                    found |= part
            elif isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and isinstance(item.func.value, ast.Name) and item.func.value.id == node.id:
                if item.func.attr in ("update", "setdefault"):
                    parts = [{constant_value(item.args[0])}] if item.func.attr == "setdefault" and item.args and isinstance(constant_value(item.args[0]), str) else \
                        [self._of_value(value, file, steps - 1) for value in [*item.args, *(word.value for word in item.keywords if word.arg is None)]] if item.func.attr == "update" else [None]
                    if any(part is None for part in parts):
                        return None
                    found |= set().union(*parts, {word.arg for word in item.keywords if word.arg})
                elif item.func.attr not in ("get", "pop", "keys", "items", "values", "copy"):
                    return None
                known.add(id(item.func.value))
            elif isinstance(item, ast.Subscript) and isinstance(item.ctx, (ast.Load, ast.Del)) and isinstance(item.value, ast.Name) and item.value.id == node.id:
                known.add(id(item.value))
            elif isinstance(item, ast.Return) and isinstance(item.value, ast.Name) and item.value.id == node.id:
                known.add(id(item.value))
            elif isinstance(item, ast.Call) and (dotted_text(item.func) in ("HttpResponse", "JsonResponse", "dict") or self._shows(item, file)):
                known.update(id(part) for part in [*item.args, *(word.value for word in item.keywords)] if isinstance(part, ast.Name))
        others = [item for item in ast.walk(function) if isinstance(item, ast.Name) and item.id == node.id and id(item) not in known and item is not node]
        return found if made and not others else None

    def _function_around(self, node, file):
        index = self._index(file)
        return index.functions.get(id(node)) if index is not None else None

    # ---------- classes ----------
    def _of_class(self, node, file):
        """A generic view: what Django gives, and what get_context_data() and extra_context of the project add."""
        info = self.model.class_info(node, file)
        if info is None or info.unknown_base or any(isinstance(item, ExternalClass) and not item.name.startswith(GENERIC) for item in info.mro) \
                or not any(isinstance(item, ExternalClass) and item.name.startswith("django.") for item in info.mro) or self._is_changed_later():
            return None
        found = {"object", "object_list", "view", "form", "page_obj", "paginator", "is_paginated"}
        if self._is_used_otherwise(node.name):   # a view made of this one may give more
            return None
        for owner in info.mro:
            if getattr(owner, "node", None) is None:
                continue
            for item in owner.node.body:
                part = set()
                if isinstance(item, FUNCTION_NODES):
                    if item.name == "get_context_data":
                        part = self._of_context_data(item, owner.file)
                    elif item.name in ("render_to_response", "get_context_object_name") or any(isinstance(call, ast.Call) and last_part(dotted_text(call.func) or "") in ("render", "TemplateResponse", "setattr") for call in ast.walk(item)):
                        return None
                    else:
                        part = self._of_other_method(item)
                        part = part | self._of_address(item) if part is not None and self._of_address(item) is not None else None
                elif isinstance(item, (ast.Assign, ast.AnnAssign)) and item.value is not None:
                    targets = {getattr(target, "id", None) for target in (item.targets if isinstance(item, ast.Assign) else [item.target])}
                    if targets & METHODS:   # get_context_data = with_totals
                        part = None
                    elif "context_object_name" in targets:
                        part = {constant_value(item.value)} if isinstance(constant_value(item.value), str) else None
                    elif "extra_context" in targets:
                        part = self._of_value(item.value, owner.file, STEPS)
                elif not isinstance(item, (ast.Expr, ast.Pass, ast.ClassDef, ast.AnnAssign)):   # if settings.NEW: def get_context_data
                    part = None
                if part is None:
                    return None
                found |= part
            words = {name.lower() for item in ast.walk(owner.node) for name in [getattr(item, "id", None) or getattr(item, "attr", None) or getattr(item, "value", None)] if isinstance(name, str) and name.isidentifier()}
            words |= {name[:-1] for name in words if name.endswith("s")}   # model = Tag of a library: tag, tag_list
            found |= words | {name + "_list" for name in words}
        return found | self._rows() | self._parts_of_routes()

    @staticmethod
    def _of_address(method):
        """kwargs["total"] = 1, super().get(request, total=1): a TemplateView gives the page the arguments of get(). None when they cannot be read."""
        rest = method.args.kwarg.arg if method.args.kwarg is not None else None
        calls = [item for item in ast.walk(method) if isinstance(item, ast.Call)]
        fine = {id(word.value) for call in calls for word in call.keywords if word.arg is None}
        fine |= {id(call.func.value) for call in calls if isinstance(call.func, ast.Attribute) and call.func.attr in ("get", "pop", "keys", "items", "values")}
        fine |= {id(item.value) for item in ast.walk(method) if isinstance(item, ast.Subscript) and isinstance(item.ctx, ast.Load)}
        if any(isinstance(item, ast.Name) and item.id == rest and id(item) not in fine for item in ast.walk(method)):
            return None
        up = [call for call in calls if isinstance(call.func, ast.Attribute) and call.func.attr in METHODS]
        if any(word.arg is None and dotted_text(word.value) not in (rest, "self.kwargs") for call in up for word in call.keywords):
            return None
        return {word.arg for call in up for word in call.keywords if word.arg}

    @staticmethod
    def _of_other_method(method):
        """return self.render_to_response(self.get_context_data(form=form)): the names in the call; None when the method changes the names in another way."""
        calls = [call for call in ast.walk(method) if isinstance(call, ast.Call) and last_part(dotted_text(call.func) or "") == "get_context_data"]
        direct = {id(part) for call in ast.walk(method) if isinstance(call, ast.Call) and last_part(dotted_text(call.func) or "") == "render_to_response" for part in call.args[:1]}
        shown = sum(1 for call in ast.walk(method) if isinstance(call, ast.Attribute) and call.attr == "render_to_response")
        names = {word.arg for call in calls for word in call.keywords}
        if shown != len(calls) or any(id(call) not in direct or call.args for call in calls) or None in names \
                or any(isinstance(item, ast.Attribute) and item.attr in ("extra_context", "context_object_name", "context_data") for item in ast.walk(method)):
            return None
        return names

    def _of_context_data(self, function, file):
        """The dictionary it returns. Its **kwargs may only go to the class above."""
        if function.decorator_list or not isinstance(function, ast.FunctionDef):
            return None
        kwargs = function.args.kwarg.arg if function.args.kwarg is not None else None
        handed = {id(word.value) for call in ast.walk(function) if isinstance(call, ast.Call) and is_handed_up(call) for word in call.keywords if word.arg is None}
        if any(isinstance(item, ast.Name) and item.id == kwargs and id(item) not in handed for item in ast.walk(function)):
            return None
        return self._of_returns(function, file, STEPS)

    def _is_used_otherwise(self, short):
        """An heir, another name, a helper that gets the class, an attribute set from outside, type("New", (Page,), {}), Page.as_view(extra_context={...}), path("", Page.as_view(), {"total": 1})."""
        use = re.compile(r"class\s+\w+\s*\([^)]*\b{0}\b|\b{0}\s+as\s+\w|=\s*(?:\w+\.)*{0}\s*$|\btype\([^)]*\b{0}\b|\b{0}\.\w+\s*=(?!=)|\bsetattr\(\s*(?:\w+\.)*{0}\b|"
                         r"=\s*{0}\.as_view\(|(?<!super)\(\s*{0}\s*[,)]|\b{0}\.as_view\((?:\s*[^)\s]|\s*\)[\s)]*,\s*(?!name\s*=)[^\s)])".format(re.escape(short)), re.M)
        return any(use.search(self.model.source(file)) for file in self.model.files_with(short) if not is_test_path(file)) \
            or any(re.search(r"\binclude\([^()]*\)\s*,\s*(?:\{|dict\()", self.model.source(file)) for file in self.model.files_with("include") if not is_test_path(file))   # its names go to every view inside

    def _rows(self):
        names = {info.name.rpartition(".")[2].lower() for info in self.model.django.by_key.values()}
        return names | {name + "_list" for name in names}

    def _parts_of_routes(self):
        """path("<slug:shop>/"): a TemplateView gives the page what the address has."""
        if self._wide is None:
            self._wide = {name for word in ("path", "re_path", "url") for file in self.model.files_with(word) for name in re.findall(r"<(?:\w+:)?(\w+)>", self.model.source(file))}
        return self._wide

    def _is_given_everywhere(self, name):
        """A context processor gives it, or a tag, a middleware or an environment of the project speaks of it."""
        if self._common == ():
            self._common = self._of_processors()
        users = self.model.files_with(name)
        return self._common is None or name in self._common[0] or any(file in self._common[1] for file in users) or any(WRITES_CONTEXT.search(file) or SAYS_IT_WRITES.search(self.model.source(file)) for file in users if not is_test_path(file)) \
            or any(not is_test_path(file) for word in ("process_template_response", "template_rendered") for file in self.model.files_with(word))

    def _of_processors(self):
        """(names the context processors return, files that have the names of the others as words); None when one may give any name: of a library,
        names from rows of the database, a list in a variable."""
        django, found, files = self.model.django, {"backends", "csp_nonce", "config"}, set()   # those of the quiet ones
        listed = self._listed_processors()
        if listed is None or not listed and (django.settings_elsewhere or not django.settings_files):
            return None
        for text in listed:
            if text.startswith(QUIET_PROCESSORS):
                continue
            module, _, short = text.rpartition(".")
            place = "/" + module.replace(".", "/")
            file = next((file for file in self.model.files if ("/" + file).endswith((place + ".py", place + "/__init__.py"))), None)
            index = self._index(file) if file is not None else None
            function = next((item for item in index.tree.body if isinstance(item, ast.FunctionDef) and item.name == short), None) if index is not None else None
            part = self._of_returns(function, file, STEPS) if function is not None and not function.decorator_list else None
            if part is not None:
                found |= part
                continue
            more = self._files_of_names(file, short) if file is not None else None
            if more is None:
                return None
            files |= more
        return found, files

    def _files_of_names(self, file, short, steps=STEPS):
        """The module of the function and those it imports, when each name in what it returns stands in one of them as a word."""
        index = self._index(file)
        function = next((item for item in index.tree.body if isinstance(item, ast.FunctionDef) and item.name == short), None) if index is not None else None
        if function is None:   # from .impl import flags
            taken = [self._files_of_import(module, name, file) for module, name in index.imports if name == short] if index is not None and steps else []
            return self._files_of_names(taken[0][0], short, steps - 1) if len(taken) == 1 and taken[0] else None
        read = set()
        if not self._is_from_project(function, file, read, STEPS):
            return None
        found, waiting = set(), [file, *read]
        while waiting:
            path = waiting.pop()
            index = self._index(path) if path not in found else None
            if path in found:
                continue
            if index is None or len(found) > 40:
                return None
            found.add(path)
            waiting += [item for module, name in index.imports for item in self._files_of_import(module, name, path) if item not in found]
        return found

    def _files_of_import(self, module, name, file):
        """from shop import impl: shop/__init__.py and shop/impl.py, also where the project lies in a folder of the repository."""
        level = len(module) - len(module.lstrip("."))
        place, near = module.lstrip(".").replace(".", "/"), file.split("/")[:-1]
        starts = ["/".join(near[:len(near) - level + 1])] if level else ["/".join(near[:count]) for count in range(len(near) + 1)]
        found = []
        for start in starts:
            base = "/".join(part for part in (start, place) if part)
            found += [item for item in (base + ".py", base + "/__init__.py", base + "/" + name + ".py") if item in self.model.files]
        return found

    def _is_from_project(self, function, file, read, steps):
        """Each thing it returns is a dictionary with written keys, or comes from such a function of the project. read: files of those functions."""
        info = self.model.function_info(function, file)
        nodes = list(own_nodes(function))
        if steps == 0 or info is None or any(name is None or not name.startswith(("django.", "functools.")) for name in info.decorators) or any(self._is_computed_key(item) for item in nodes):
            return False
        read.add(file)
        calls = [item for item in nodes if isinstance(item, ast.Call)]
        waiting, seen = [item.value for item in nodes if isinstance(item, ast.Return)], set()
        while waiting:
            node = waiting.pop()
            if node is None or isinstance(node, ast.Constant):
                continue
            if isinstance(node, ast.IfExp):
                waiting += [node.body, node.orelse]
            elif isinstance(node, ast.BoolOp):
                waiting += node.values
            elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
                waiting += [node.left, node.right]
            elif isinstance(node, ast.Dict):
                waiting += [value for key, value in zip(node.keys, node.values) if key is None]
            elif isinstance(node, ast.Name):
                if node.id in seen:
                    continue
                seen.add(node.id)
                given = [item.value for item in nodes if isinstance(item, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and any(getattr(target, "id", None) == node.id for target in (item.targets if isinstance(item, ast.Assign) else [item.target]))]
                given += [part for item in calls if dotted_text(item.func) == node.id + ".update" for part in [*item.args, *(word.value for word in item.keywords if word.arg is None)]]
                handed = [item for item in calls if any(isinstance(part, ast.Name) and part.id == node.id for part in [*item.args, *(word.value for word in item.keywords)])]
                if not given or not all(re.search(r"cache\w*\.\w+$|^(?:len|bool|dict)$|\.update$", dotted_text(item.func) or "", re.I) or self._are_from_project(item, file, read, steps) for item in handed):
                    return False
                waiting += given
            elif isinstance(node, ast.Call) and dotted_text(node.func) == "dict":
                waiting += [*node.args, *(word.value for word in node.keywords if word.arg is None)]
            elif not isinstance(node, ast.Call) or not (re.search(r"cache\w*\.get$", dotted_text(node.func) or "", re.I) and any(re.search(r"cache\w*\.set$", dotted_text(item.func) or "", re.I) for item in calls)
                                                        or self._are_from_project(node, file, read, steps)):
                return False
        return True

    def _are_from_project(self, call, file, read, steps):
        targets = self.model.resolve_call(call, file)
        return bool(targets) and all(isinstance(getattr(target, "node", None), ast.FunctionDef) and self._is_from_project(target.node, target.file, read, steps - 1) for target in targets)

    @staticmethod
    def _is_computed_key(node):
        """{row.key: row.value for row in rows}, data[row.key] = row.value, data.setdefault(row.key, 1), setattr(data, name, 1)"""
        if isinstance(node, ast.DictComp):
            return not isinstance(node.key, ast.Constant)
        if isinstance(node, ast.Subscript):
            return isinstance(node.ctx, ast.Store) and not isinstance(node.slice, ast.Constant)
        if isinstance(node, ast.Dict):
            return any(key is not None and not isinstance(key, ast.Constant) for key in node.keys)
        if isinstance(node, ast.Call):
            return dotted_text(node.func) == "setattr" or isinstance(node.func, ast.Attribute) and node.func.attr in ("setdefault", "__setitem__") and not (node.args and isinstance(node.args[0], ast.Constant))
        return False

    def _listed_processors(self):
        """"context_processors": [...], TEMPLATE_CONTEXT_PROCESSORS = (...), TEMPLATES[0]["OPTIONS"]["context_processors"] += [...]"""
        found = set()
        for file in {*self.model.files_with("context_processors"), *self.model.files_with("TEMPLATE_CONTEXT_PROCESSORS")}:
            index = self._index(file) if not is_test_path(file) else None
            for node in index.nodes if index is not None else ():
                word = node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else node.id if isinstance(node, ast.Name) else node.arg if isinstance(node, ast.keyword) and node.arg else ""
                if not PROCESSORS.search(word) or "." in word:
                    continue
                above = index.above.get(id(node))
                while isinstance(above, (ast.Subscript, ast.Attribute)):
                    above = index.above.get(id(above))
                if isinstance(node, ast.keyword):   # dict(context_processors=[...])
                    values = [node.value]
                elif isinstance(above, ast.Dict):
                    values = [value for key, value in zip(above.keys, above.values) if key is node]
                elif isinstance(above, (ast.Assign, ast.AugAssign)):
                    values = [above.value]
                elif isinstance(above, ast.Call) and isinstance(above.func, ast.Attribute) and above.func.attr in ("append", "extend"):
                    values = above.args
                else:
                    values = [None]
                for value in values:
                    texts = [value] if isinstance(value, ast.Constant) else value.elts if isinstance(value, (ast.List, ast.Tuple)) else [None]
                    if not all(isinstance(text, ast.Constant) and isinstance(text.value, str) for text in texts):
                        return None
                    found |= {text.value for text in texts}
        return found


class Index:
    """One walk through a module: what stands above each node, the function whose own node it is, the texts, the imports."""
    def __init__(self, tree):
        self.tree, self.above, self.functions, self.texts, self.imports, self.nodes = tree, {}, {}, {}, [], []
        waiting = [(tree, None)]
        while waiting:
            node, function = waiting.pop()
            self.nodes.append(node)
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                self.texts.setdefault(node.value, []).append(node)
            elif isinstance(node, ast.ImportFrom):
                self.imports += [("." * node.level + (node.module or ""), alias.asname or alias.name) for alias in node.names]
            elif isinstance(node, ast.Import):
                self.imports += [(alias.name, alias.asname or alias.name.split(".")[0]) for alias in node.names]
            inside = node if isinstance(node, FUNCTION_NODES) else None if isinstance(node, (ast.ClassDef, ast.Lambda)) else function
            for child in ast.iter_child_nodes(node):
                self.above[id(child)] = node
                if inside is not None:
                    self.functions[id(child)] = inside
                waiting.append((child, inside))


def is_handed_up(call):
    """super().get_context_data(...)"""
    return isinstance(call.func, ast.Attribute) and call.func.attr == "get_context_data" and isinstance(call.func.value, ast.Call) and dotted_text(call.func.value.func) == "super"


def own_nodes(function):
    """Nodes of the function without those of functions inside it."""
    waiting = list(ast.iter_child_nodes(function))
    while waiting:
        node = waiting.pop()
        yield node
        if not isinstance(node, (*FUNCTION_NODES, ast.ClassDef, ast.Lambda)):
            waiting.extend(ast.iter_child_nodes(node))


__all__ = ["PageNames"]
