"""Links and forms of templates, and redirects, that go to an address no route has or to a view that does not answer their method."""
import ast
import re

from raccode.model.base import all_nodes, constant_value, dotted_text, keyword_value
from raccode.model.index import run_git
from raccode.names.closed import HAS, MISSING, Answer
from raccode.names.queries import Hit
from raccode.names.routes import COMMENT, LITERAL, REVERSE, ROUTE_NAME, URL_TAG, without

# each sign can be read in one way only, so that a page with a quote too many costs no time
BRACES = r"{%(?:[^%]|%(?!}))*%}|{{(?:[^}]|}(?!}))*}}|{(?![%{])"
INSIDE = r"(?:" + BRACES + r"|\"[^\"]*\"|'[^']*'|[^>\"'{])*"
TAG = re.compile(r"<(a|form|button|input|area|div|span|tr|td|li|section|select)\b(" + INSIDE + ")>", re.S)
ATTRIBUTE = re.compile(r"([\w:@.-]+)\s*=\s*(\"(?:" + BRACES + r"|[^\"{])*\"|'(?:" + BRACES + r"|[^'{])*'|[^\s\"'>]+)", re.S)
SELECTORS = re.compile(r"[\"'`][^\"'`\n]*[\"'`]")
SCRIPT = re.compile(r"<(script|style)\b.*?</\1\s*>", re.S | re.I)
REDIRECTS = {"django.shortcuts.redirect", "django.http.HttpResponseRedirect", "django.http.response.HttpResponseRedirect"}
REQUESTS = {"hx-get": "get", "hx-post": "post", "hx-put": "put", "hx-patch": "patch", "hx-delete": "delete"}
MAX_SCRIPT = 300_000
VALUE = re.compile(r"{{.*?}}", re.S)
FILE_NAME = re.compile(r"\.\w{2,5}$")


class LinkNames:
    def __init__(self, offers, table):
        self.model, self.table = offers.model, table
        self._selected = None

    def find(self, file):
        """redirect("shop:close", 1), HttpResponseRedirect("/shop/"): the browser asks for the address with GET."""
        source = self.model.source(file)
        if not self.model.django.used or "edirect" not in source or self.model.tree(file) is None:
            return
        for node in all_nodes(self.model.tree(file)):
            if not (isinstance(node, ast.Call) and node.args and dotted_text(node.func)):
                continue
            first = node.args[0]
            if isinstance(first, ast.Call) and first.args and dotted_text(first.func) and self._name_of(first.func, file) in REVERSE:
                first = first.args[0]
            text = constant_value(first)
            if not isinstance(text, str) or self._name_of(node.func, file) not in REDIRECTS or keyword_value(node, "preserve_request") is not None:
                continue
            yield from self._check("{% url '" + text + "' %}" if ROUTE_NAME.match(text) and not text.startswith("/") else text, "get", node.lineno, file)

    def _name_of(self, node, file):
        definition = self.model.resolve(node, file)
        return definition.name if definition is not None else None

    def find_in_template(self, path, text):
        if not self.model.django.used or self.model.web.routes:   # another framework may answer the address
            return
        text = without(text, COMMENT, LITERAL, SCRIPT)
        for tag in TAG.finditer(text):
            attributes = {match.group(1).lower(): (match.group(2).strip("\"'"), match.start(2)) for match in ATTRIBUTE.finditer(tag.group(2))}
            for method, name in requests_of(tag.group(1).lower(), attributes):
                if (name == "href" or name == "action") and self._has_script(tag.group(2), attributes):
                    continue
                if name == "action" and method == "get" and not self._is_submitted(text, tag):
                    continue
                target, offset = attributes[name]
                line = text.count("\n", 0, tag.start(2) + offset) + 1
                yield from self._check(target.strip(), method, line, path)

    @staticmethod
    def _is_submitted(text, tag):
        """<form method="get"> without a button of its own: a script sends it, and says how."""
        end = text.find("</form", tag.end())
        return re.search(r"<button\b(?![^>]*type=.(?:button|reset))|<input\b[^>]*type=.?(?:submit|image)|\{\{\s*\w*(?:form|button)|\{%\s*(?:include|crispy|bootstrap)", text[tag.end():end if end > 0 else len(text)]) is not None

    def _has_script(self, inside, attributes):
        """A script may send another request when the link is pressed: @click, data-confirm, a class or an id that a script selects."""
        if re.search(r"(^|\s)(@|v-on:|x-on:|on|hx-|up-|data-(?!bs-|toggle|placement|original-title|title|content|tooltip)|:|x-|ng-)[\w.:-]*\s*(=|\s|$)", inside):
            return True
        words = set(attributes.get("class", ("", 0))[0].split()) | {attributes.get("id", ("", 0))[0]}
        return any(word.startswith("js-") or word in self._selected_words() for word in words if word)

    def _selected_words(self):
        """Classes and ids in the texts of all scripts of the project: $(".like").click(...), getElementById("close")."""
        if self._selected is None:
            self._selected = set()
            listed = run_git(self.model.root, ["ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "*.html", "*.jinja", "*.js", "*.ts"]) or ""
            for path in listed.split("\0"):
                text = self.model.source(path) if path and ".min." not in path else ""
                if not text or len(text) > MAX_SCRIPT:
                    continue
                for script in [text] if path.endswith((".js", ".ts")) else [match.group() for match in SCRIPT.finditer(text)]:
                    for quoted in SELECTORS.findall(script):
                        self._selected.update(re.findall(r"[.#]([A-Za-z_][\w-]*)", quoted))
                    self._selected.update(re.findall(r"getElement(?:ById|sByClassName)\(\s*[\"']([\w-]+)", script))
        return self._selected

    def _check(self, target, method, line, file):
        named = URL_TAG.fullmatch(target)
        if named is not None:
            found = self.table.find(named.group("name")[1:-1])
            routes = found.routes if found.state == HAS else []
        else:
            if "{%" in target or not target.startswith("/") or target.startswith("//"):
                return
            address = re.split(r"[?#]", target)[0]
            answers = [self.table.at_address(VALUE.sub(value, address)) for value in (("1", "a", "a@a.a") if "{{" in address else ("",))]
            if all(state == MISSING for state, _route in answers) and self.table.owns(address) and not FILE_NAME.search(address) and "{{" not in address.split("/")[1] \
                    and not ("{{" in address and self.table.may_be_at(address, VALUE)):
                yield Hit(sub_rule="route-address", file=file, line=line, name=target, answer=Answer(state=MISSING, part=address), target="address",
                          message="`{}`: no route of the project has this address".format(target))
            routes = [route for state, route in answers if state == HAS]
        allowed = [self.table.methods_of(route) for route in routes]
        if not allowed or any(methods is None or method in methods for methods in allowed):
            return
        target = named.group("name")[1:-1] if named is not None else target
        yield Hit(sub_rule="route-method", file=file, line=line, name=target, answer=Answer(state=MISSING, part=method), target=routes[0],
                  message="`{}` gets a {} request here, its view in {} answers only {}: 405".format(
                      target, method.upper(), routes[0].file, ", ".join(sorted(set(allowed[0]) - {"head", "options"})).upper() or "nothing"))


def requests_of(tag, attributes):
    """[(method, name of the attribute with the address)]"""
    found = [(method, name) for name, method in REQUESTS.items() if name in attributes]
    if tag in ("a", "area") and "href" in attributes and not found and not any(name in attributes for name in ("data-method", "onclick", "role")):
        found.append(("get", "href"))
    if tag == "form" and "action" in attributes and not found:
        method = attributes.get("method", ("get", 0))[0].lower()
        if method in ("get", "post"):
            found.append((method, "action"))
    return found
