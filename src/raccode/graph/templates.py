"""What a template of Django or Jinja says: tags, filters, attributes of the objects it shows, other templates, names of routes.

A template is a file like any other: one definition (the template itself) and places, joined without the type engine."""
import re

from raccode.graph.record import STRING, TEMPLATE

SUFFIXES = (".html", ".htm", ".txt", ".xml", ".mjml", ".jinja", ".jinja2", ".j2", ".md", ".svg", ".js", ".csv")
FOLDERS = ("templates", "jinja2", "jinja")
MARK = re.compile(r"\{%-?\s*(\w+)(.*?)-?%\}|\{\{-?(.*?)-?\}\}|\{#.*?#\}", re.S)
TEXT = re.compile(r"\"([^\"]*)\"|'([^']*)'")
FILTER = re.compile(r"\|\s*(\w+)")
NAME = re.compile(r"(?<![\w.])([A-Za-z_]\w*)((?:\.\w+)*)(\s*\()?")
ADDRESS = re.compile(r"\b(?:action|href|src|hx-(?:get|post|put|patch|delete)|data-[\w-]*url)=\"(/[^\"\s]*)\"")
BUILT_IN = frozenset("""autoescape block blocktrans blocktranslate comment csrf_token cycle debug else elif empty endautoescape endblock endblocktrans
endblocktranslate endcomment endfilter endfor endif endifchanged endspaceless endverbatim endwith extends filter firstof for from get_current_language
get_media_prefix get_static_prefix if ifchanged import include language load lorem macro endmacro call endcall set endset now regroup resetcycle spaceless
static templatetag trans translate url verbatim widthratio with plural raw endraw break continue do querystring partial partialdef endpartialdef
and or not in is as True False None true false none loop forloop super self""".split())


def is_template(path):
    return path.endswith(SUFFIXES) and any(folder in FOLDERS for folder in path.split("/")[:-1])


def template_name(path):
    """The name the code uses: what comes after the last folder templates/."""
    parts = path.split("/")
    position = max(index for index, part in enumerate(parts[:-1]) if part in FOLDERS)
    return "/".join(parts[position + 1:])


class TemplateReader:
    """The same result as facts.Reader gives for a Python file. Names of tags and filters: note "tag"; attributes: note None."""

    def __init__(self, path, text):
        self.general = {}
        self.definitions = [["template", template_name(path) if path else "", "", 1, 0, text.count("\n") + 1, -1, {}]]
        self.places, self.imports, self.dynamic, self.decorations, self.shapes, self.addresses = [], [], [], [], [], []
        self.composed = []
        self.text, self.line, self.position, self.start = text, 1, 0, 0
        for match in MARK.finditer(text):
            tag, body, shown = match.groups()
            if tag:
                self.tag(tag, body, match)
            elif shown:
                self.expression(shown, match.start(3))
        for match in ADDRESS.finditer(text):
            if "{" not in match.group(1):
                line, column = self.where(match.start(1))
                self.addresses.append((match.group(1).partition("?")[0], line, column, 0))

    def where(self, position):
        """(line, column); the positions come in growing order nearly always."""
        if position < self.position:
            self.line, self.position, self.start = 1, 0, 0
        ends = self.text.count("\n", self.position, position)
        if ends:
            self.line += ends
            self.start = self.text.rfind("\n", 0, position) + 1
        self.position = position
        return self.line, position - self.start

    def add(self, name, kind, position, note=None):
        line, column = self.where(position)
        self.places.append((name, kind, line, column, 0, None, None, None, note))

    def tag(self, tag, body, match):
        start = match.start(2)
        if tag in ("comment", "load", "verbatim"):
            return
        if tag not in BUILT_IN:
            self.add(tag, TEMPLATE, match.start(1), "tag")
        if tag in ("extends", "include", "import", "from", "url"):
            for text in TEXT.finditer(body):
                name = text.group(1) or text.group(2)
                if name:
                    self.add(name.rpartition(":")[2] if tag == "url" else name, STRING, start + text.start())
                if tag == "url":   # what follows are its arguments
                    break
        self.expression(body, start)

    def expression(self, body, start):
        for match in FILTER.finditer(body):
            self.add(match.group(1), TEMPLATE, start + match.start(1), "tag")
        plain = TEXT.sub(lambda match: " " * len(match.group()), body)
        for match in NAME.finditer(plain):
            first, rest, called = match.groups()
            position = start + match.end(1)
            for part in rest.split(".")[1:]:
                if not part.isdigit():
                    self.add(part, TEMPLATE, position + 1)
                position += len(part) + 1
            if called and not rest and first not in BUILT_IN:   # Jinja: a function of the context
                self.add(first, TEMPLATE, start + match.start(1), "tag")
