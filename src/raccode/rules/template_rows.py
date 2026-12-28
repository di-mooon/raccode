"""template_rows.py - N_PLUS_ONE in a Django template: {% for order in orders %}{{ order.customer.name }}.

check_template_rows(file, changed lines, repository index, findings): a relation of the row is read for each row, the view that renders the
template does not load it, the rows can become many (query_size). Told only when all three are proven."""
import ast
import re

from raccode.core import CHECK, read_text, sub_rule_of
from raccode.model.api import FunctionInfo
from raccode.model.loading import filter_classes, loading, queryset_loading
from raccode.rules.query_certain import chain_of, asks_for_one_row, is_manager, names_a_loader, sets_relation, takes_one_row
from raccode.rules.query_facts import QueryFacts
from raccode.rules.query_proofs import facts_of_project
from raccode.rules.query_size import can_be_many, narrows, view_has_many
from raccode.shared import project_model

LIST_VIEWS = {"django.views.generic.ListView", "django.views.generic.list.ListView", "django.views.generic.list.MultipleObjectMixin"}
PIECE = re.compile(r"{%-?\s*(.*?)\s*-?%}|{{-?\s*(.*?)\s*-?}}", re.DOTALL)
LOOP = re.compile(r"for\s+(\w+)\s+in\s+([\w.]+)\s*$")
HIDDEN = re.compile(r"{#.*?#}|{%-?\s*(comment|verbatim)\b.*?{%-?\s*end\1\b.*?%}", re.DOTALL)
ENDS = re.compile(r"{%-?\s*end(\w+)")
ALWAYS_SHOWN = {"with", "spaceless", "autoescape", "block"}   # what is inside is printed in every pass
PATH = re.compile(r"[A-Za-z_]\w*(?:\.\w+)+")
ASKS = {"all", "count", "first", "last", "exists"}
RENDERS = {"render", "TemplateResponse", "render_to_string"}


def check_template_rows(file_path, changed_lines, repository_index, findings):
    text = read_text(file_path)
    name = file_path.replace("\\", "/").rpartition("templates/")[2]
    if "templates/" not in file_path.replace("\\", "/") or "{% for" not in text and "{%for" not in text:
        return
    reads = [read for read in rows_read(text) if read[0] in changed_lines]
    if not reads:
        return
    facts, told = facts_of_project(repository_index) if repository_index is not None else QueryFacts(project_model()), set()   # None: no Python file changed
    sources = sources_of(facts, name)
    for line, loop_line, rows_name, path in reads:
        for source in sources:
            relation = relation_of_rows(facts, source, rows_name, path)
            if relation and (rows_name, relation) not in told:
                told.add((rows_name, relation))
                findings.add(CHECK, file_path, line, "N_PLUS_ONE",
                             "{{{{ {} }}}} for each row of {} (line {}): {} ({}:{}) does not load {}: one query per row.".format(
                                 path, rows_name, loop_line, source["who"], source["file"], source["line"], relation),
                             "add {} to select_related/prefetch_related of the rows in the view".format(repr(relation)),
                             sub_rule=sub_rule_of("N_PLUS_ONE", "template"))


def rows_read(text):
    """[(line, line of the loop, name of the rows, path)]: order.customer.name printed in every pass of an outermost loop."""
    text = HIDDEN.sub(lambda match: re.sub(r"[^\n]", " ", match.group(0)), text)
    found, stack, opens = [], [], set(ENDS.findall(text))
    for match in PIECE.finditer(text):
        line = text.count("\n", 0, match.start()) + 1
        tag, printed = match.group(1), match.group(2)
        if tag is not None:
            loop, word = LOOP.match(tag), (tag.split(None, 1) or [""])[0]
            if word.startswith("end"):
                if stack:
                    stack.pop()
            elif word in ("else", "elif", "empty"):
                if stack:
                    stack[-1] = ("branch",)
            elif word in opens:
                stack.append(("loop", loop.group(1), loop.group(2), line) if loop else (word,))
            continue
        row = next((item for item in stack if item[0] == "loop"), None)
        if row is None or any(item[0] in ("for", "cache") for item in stack) or any(item[0] not in ALWAYS_SHOWN for item in stack[stack.index(row) + 1:]):
            continue
        found += [(line, row[3], row[2], path.group(0)) for path in PATH.finditer(re.sub(r"\"[^\"]*\"|'[^']*'", "", printed)) if path.group(0).startswith(row[1] + ".")]
    return found


def sources_of(facts, template):
    """The views that render the template: a list view of Django by its class, a function by render(request, "orders.html", {"orders": orders})."""
    found = []
    for view in facts.model.django.views.values():
        cls = view.cls
        if view.kind != "class" or cls is None or cls.unknown_base or not LIST_VIEWS & {item.name for item in cls.mro}:
            continue
        table = facts.model.django.model(view.model) if view.model else None
        given = cls.attributes.get("template_name")
        named = given.value.value if given is not None and isinstance(given.value, ast.Constant) else None
        if table is None or named != template and (given is not None or template != "{}/{}_list.html".format(table.app_label, table.short_name.lower())) \
                or any(isinstance(cls.find(name)[1], FunctionInfo) for name in ("get_template_names", "get_context_object_name", "paginate_queryset", "render_to_response")):
            continue
        name = cls.attributes.get("context_object_name")
        names = {"object_list", "page_obj", "page_obj.object_list", table.short_name.lower() + "_list" if name is None else getattr(name.value, "value", None)}
        found.append(dict(view=view, cls=cls, table=table, names=names, who=cls.short_name, file=cls.file, line=cls.node.lineno))
    for word in RENDERS:
        for site in facts.model.calls_named(word, tests=False):
            texts = [item for item in site.node.args[:2] if isinstance(item, ast.Constant) and item.value == template]
            context = next((item for item in site.node.args if isinstance(item, ast.Dict)), None)
            function = facts.model.enclosing_function(site.node, site.file)
            if texts and context is not None and function is not None:
                found.append(dict(context=context, function=function, who=function.name.rpartition(".")[2], file=site.file, line=site.node.lineno))
    return found


def relation_of_rows(facts, source, rows_name, path):
    """The relation of the path that every row asks the database for, "" when one step is not proven."""
    if "view" in source:
        if rows_name not in source["names"] or not view_has_many(facts, source["cls"], source["table"]) or asks_for_one_row(facts, source["cls"], source["table"]):
            return ""
        relation = relation_asked(source["table"], path)
        own = [method for name in ("get", "get_context_data") for method in [source["cls"].find(name)[1]] if isinstance(method, FunctionInfo)]
        if not relation or any(names_rows(method, rows_name) for method in own) or is_set_by_hand(facts, source["table"], own, relation):
            return ""
        rows = queryset_loading(facts.model, source["view"], "list")
        return relation if rows is not None and rows.loads(relation) is False and not names_a_loader(facts, own) and not names_a_loader(
            facts, [method for info in filter_classes(facts.model, source["cls"])[0] for method in info.methods.values()]) else ""
    value = next((value for key, value in zip(source["context"].keys, source["context"].values) if isinstance(key, ast.Constant) and key.value == rows_name), None)
    start, steps = chain_of(facts, value, source["file"]) if value is not None else (None, [])
    given = facts.model.type_of(start, source["file"]) if isinstance(start, ast.Attribute) else None
    row = given.params[0] if given is not None and given.params else None
    table = facts.model.django.model(row) if row is not None and row.kind == "instance" else None
    if table is None or not is_manager(facts, start, source["file"], table) or not can_be_many(facts, table) or narrows(facts, table, steps) or takes_one_row(steps, table):
        return ""
    relation = relation_asked(table, path)
    if not relation or is_set_by_hand(facts, table, [source["function"]], relation):
        return ""
    rows = loading(facts.model, value, source["file"])
    return relation if rows is not None and rows.loads(relation) is False else ""


def names_rows(method, name):
    """context["orders"] = ..., super().get_context_data(orders=...): the template gets other rows under the name."""
    return any(isinstance(node, ast.Constant) and node.value == name or isinstance(node, ast.keyword) and node.arg == name for node in ast.walk(method.node))


def is_set_by_hand(facts, table, functions, relation):
    return isinstance(table.cls.find("from_db")[1], FunctionInfo) or sets_relation(facts, functions, [relation])


def relation_asked(table, path):
    """customer of order.customer.name, lines of order.lines.count; "" for a column, a method and order.customer.pk."""
    name, _dot, rest = path.partition(".")[2].partition(".")
    relation = table.relations.get(name)
    if relation is None or relation.kind == "generic" or not rest or not relation.many and rest in ("pk", "id") or relation.many and rest.partition(".")[0] not in ASKS:
        return ""
    return name
