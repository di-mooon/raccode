"""render(request, "shop/list.html") where no template of the project has this name: TemplateDoesNotExist when the page is asked for.

Only names below a folder that an application of the project has among its templates: those of a library stand nowhere in the project."""
import ast
import os
import re

from raccode.model.base import ExternalClass, all_nodes, constant_value, is_test_path
from raccode.model.index import run_git
from raccode.names.closed import MISSING, Answer
from raccode.names.queries import Hit

PLACES = {"django.shortcuts.render": 1, "django.template.response.TemplateResponse": 1, "django.template.response.SimpleTemplateResponse": 0, "django.template.loader.render_to_string": 0,
          "django.template.loader.get_template": 0, "flask.render_template": 0, "flask.templating.render_template": 0}   # function: position of the name
KEYWORDS = {"template_name", "template", "template_name_or_list"}
FOLDER = re.compile(r"(?:^|/)(?:templates|jinja2)/")
A_PAGE = re.compile(r"[\w.-]+(?:/[\w.-]+)+\.(?:html?|txt|xml|jinja2?|j2)$")


def is_page(node):
    name = constant_value(node)
    return isinstance(name, str) and A_PAGE.fullmatch(name) is not None


class TemplateFiles:
    def __init__(self, offers):
        self.model = offers.model
        self._names = None

    def find(self, file):
        source, tree = self.model.source(file) or "", self.model.tree(file)
        if tree is None or is_test_path(file) or "TemplateDoesNotExist" in source or not ("render" in source or "emplate" in source):
            return
        for node in all_nodes(tree):
            if isinstance(node, ast.Call):
                if any(is_page(value) for value in (*node.args[:2], *(item.value for item in node.keywords))):   # what the call stands for is dear to find out
                    yield from self._missing(self._name_in(node, file), file)
            elif isinstance(node, ast.ClassDef):
                yield from self._missing(self._name_of(node, file), file)

    def _name_in(self, call, file):
        definition = self.model.resolve(call.func, file) if isinstance(call.func, (ast.Name, ast.Attribute)) else None
        place = PLACES.get(definition.name) if definition is not None else None
        if place is None:
            return None
        return call.args[place] if len(call.args) > place else next((item.value for item in call.keywords if item.arg in KEYWORDS), None)

    def _name_of(self, cls, file):
        """template_name of a view, when the view itself or a view below it uses it."""
        value = next((item.value for item in cls.body if isinstance(item, ast.Assign) and any(isinstance(target, ast.Name) and target.id == "template_name" for target in item.targets)), None)
        info = self.model.class_info(cls, file) if value is not None else None
        if info is None or not any(isinstance(item, ExternalClass) and item.name.startswith("django.") for item in info.mro):
            return None
        below = self.model.subclasses(info)
        return None if "get_template_names" in info.methods or below and all("template_name" in item.own_attributes or "get_template_names" in item.own_methods for item in below) else value

    def _missing(self, node, file):
        if node is None or not is_page(node):
            return
        name = constant_value(node)
        folder = name.split("/")[0]
        tails, places, packages = self._read_names()
        if name in tails or folder not in places or folder not in packages or any(self._is_there(place, name) for place in places[folder]):
            return
        known = {item for item in tails if item.startswith(folder + "/")}
        yield Hit(sub_rule="template-file", file=file, line=node.lineno, name=name, answer=Answer(state=MISSING, part=name, owner="the project", kind="template", known=known))

    def _read_names(self):
        """Names of the templates, {first folder: folders with templates that have it}, names of the packages."""
        if self._names is None:
            listed = (run_git(self.model.root, ["ls-files", "-z", "--cached", "--others", "--exclude-standard"]) or "").split("\0")
            tails, places = set(), {}
            for path in listed:
                parts = path.split("/")
                tails.update("/".join(parts[place:]) for place in range(len(parts) - 1) if len(parts) - place <= 7)
                for match in FOLDER.finditer(path):
                    inner = path[match.end():]
                    if "/" in inner:
                        places.setdefault(inner.split("/")[0], set()).add(path[:match.end()])
            packages = {part for path in self.model.files if not FOLDER.search(path) for part in path.split("/")[:-1]}
            self._names = tails, places, packages
        return self._names

    def _is_there(self, place, name):
        """Built or written on this computer, and git does not know it: node_modules, dist, .gitignore."""
        return os.path.exists(os.path.join(self.model.root, place, name)) or bool(run_git(self.model.root, ["check-ignore", "--no-index", place + name]))
