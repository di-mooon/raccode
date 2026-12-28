"""Templates and JavaScript patterns."""
import functools
import os
import re

from raccode.core import BLOCKING, CHECK, is_test_file, read_text, run_git, source_lines_of, split_rule_id
from raccode.syntax import (
    NESTED_SCOPE_NODES, ast, attribute_chain, build_parent_map, called_name, is_literal_text, keyword_value,
    node_source, walk_same_scope,
)
from raccode.index import parsed_repository_file
from raccode.facts import BROWSER_TEST_FOLDER_PATTERN

SCRIPT_PATTERNS = [
    # 'dangerouslySetInnerHTML' as a text (a Set of prop names not forwarded) is a name, not the attribute
    (BLOCKING, re.compile(r"(?<!['\"`])dangerouslySetInnerHTML(?!['\"`])"), "XSS", "dangerouslySetInnerHTML renders raw HTML.",
     "render text, or sanitize with the project's sanitizer", "XSS/react-dangerous-html"),
    # el.innerHTML = '' or a fixed text without ${...} clears or writes markup of the code, not data
    (BLOCKING, re.compile(r"\.(innerHTML|outerHTML)\s*=(?!=)(?!\s*(?:'[^'$]*'|\"[^\"$]*\"|`[^`$]*`)\s*;?\s*(?://.*)?$)"), "XSS",
     "innerHTML set from code.",
     "use textContent or React", "XSS/inner-html"),
    (CHECK, re.compile(r"(local|session)Storage\.setItem\([^)]*(token|password|secret)", re.IGNORECASE),
     "TOKEN_IN_STORAGE", "a token in browser storage can be read by any script on the page.", "use an httpOnly cookie",
     "TOKEN_IN_STORAGE/storage-set-item"),
]

# {{ x|bleach|safe }}, {{ x|linebreaks|safe }}: a filter before |safe that escapes or cleans the HTML itself
TEMPLATE_CLEANING_FILTER = re.compile(r"(?i)\|\s*\w*(?:escape|bleach|sanitiz|clean_html|linebreaks|urlize|striptags|"
                                      r"pygment|highlight)\w*(?::[^|}]*)?\s*\|\s*safe\b")
# {{ field.help_text|safe }}: the text of a field, written by the developer in the code
TEMPLATE_DEVELOPER_TEXT = re.compile(r"\.(?:help_text|label|verbose_name(?:_plural)?)\s*\|\s*safe\b")
# link_end='</a>'|safe, {% with link='<a href="mailto:%(email)s">%(email)s</a>'|safe|format(email=x) %}: |safe of a
# text literal of the template itself (Jinja format() of Markup escapes its arguments). Not '<b>'|add:value|add:'</b>'|safe
# (the literal after add: is a part of a joined value) and not default:""|safe (the literal is an argument)
TEMPLATE_LITERAL_SAFE = re.compile(r"""(?:^|(?<=[\s=(,{]))(?:'[^'{}]*'|"[^"{}]*")\s*\|\s*safe\b""")
# wagtail/test/testapp/templates/..., app/tests/templates/...: fixtures of a test application, escaping tested on purpose
TEST_APP_TEMPLATE_PATTERN = re.compile(r"(?:^|/)(?:tests?|testapp|test_app|testproject)/(?:[^/]+/)*templates/")
# no HTML: escaping is moot; emails/report-body-text.html is the text part of an email next to report-body-html.html
TEXT_TEMPLATE_PATTERN = re.compile(r"(?i)\.(?:txt|text|md)$|(?:^|[/_.-])(?:sms|subject)[^/]*$"
                                   r"|(?:^|/)e?mails?/(?:[^/]+/)*[^/]*[-_]text\.html$")
# {{ x|tojson|safe }}: Jinja tojson escapes < > & ' itself; {{ settings.NAME|safe }}, {{ CSRF_COOKIE_NAME|safe }},
# {{ user.pk|json|safe }}: a value of the settings, a constant or a number, never text of a user;
# {{ form.as_p|safe }}, {{ metatag.as_html|safe }}: an as_* render method builds escaped HTML in code (Django forms)
TEMPLATE_SAFE_VALUE = re.compile(r"\|\s*tojson\s*\|\s*safe\b|{{-?\s*(?:settings\.\w+|[A-Z][A-Z0-9_]+|[\w.]+\.(?:pk|id)"
                                 r"|[\w.]+\.as_[a-z]+)"
                                 r"\s*(?:\|\s*\w+(?::[^|}]*)?\s*)*\|\s*safe\s*-?}}")
TEMPLATE_CAPTURE_PATTERN = re.compile(r"{%-?\s*(?:capture\b[^%]*?\bas\s+(\w+)|set\s+(\w+)\s*-?%})")
# {% cycle '' '</tr><tr>' as trtr silent %}: every value of the cycle is a text of the template
TEMPLATE_FIXED_CYCLE_PATTERN = re.compile(r"""{%-?\s*cycle\s+(?:(?:'[^']*'|"[^"]*")\s+)+as\s+(\w+)""")


def captured_template_names(source_lines):
    """Names a template fills with a rendered block of itself: {% capture as name %}...{% endcapture %} (Django) or
    {% set name %}...{% endset %} (Jinja). The block is rendered with autoescape, so name|safe prints escaped HTML."""
    return {name for line in source_lines for match in TEMPLATE_CAPTURE_PATTERN.finditer(line)
            for name in match.groups() if name} | {
        match.group(1) for line in source_lines for match in TEMPLATE_FIXED_CYCLE_PATTERN.finditer(line)}


def is_plain_text_template(source_text):
    """A template with no HTML markup at all (no <tag> outside {{ }}, {% %} and {# #}) that holds prose of its own and
    extends nothing: the text of a push message, a chat title or an SMS, never parsed as HTML (|safe only keeps & as &)."""
    outside = TEMPLATE_SPAN_PATTERN.sub(" ", source_text)
    return not re.search(r"<[A-Za-z!/]", outside) and not re.search(r"{%-?\s*extends\b", source_text) \
        and bool(re.search(r"[A-Za-z]{2,}", outside))


TEMPLATE_SPAN_PATTERN = re.compile(r"{{.*?}}|{%.*?%}|{#.*?#}", re.DOTALL)


def safe_uses_of_captured(line, captured):
    return sum(1 for match in re.finditer(r"(?:{{-?\s*|=)(\w+)\s*\|\s*safe\b", line) if match.group(1) in captured)


SIGNAL_DEFINITION_PATTERN = re.compile(r"^([A-Za-z_]\w*)\s*=\s*[\w.]*Signal\(")


@functools.lru_cache(maxsize=None)
def project_signal_names():
    """Names of the project's Django signals (html_head = EventPluginSignal()): a context value of that name is the
    joined HTML that the receivers of installed plugins return, markup of code, not data of a user."""
    output = run_git(["grep", "-h", "-E", r"^[A-Za-z_][A-Za-z0-9_]* *= *[A-Za-z_.]*Signal\(", "--", "*.py"]) or ""
    return frozenset(match.group(1) for match in map(SIGNAL_DEFINITION_PATTERN.match, output.splitlines()) if match)


def safe_uses_of_signal_html(line):
    names = [match.group(1) for match in re.finditer(r"{{-?\s*(\w+)\s*\|\s*safe\s*-?}}", line)]
    return sum(1 for name in names if name in project_signal_names()) if names else 0


# {% include 'alert.html' with message=config.BANNER_MAINTENANCE|safe %}: a setting the administrator writes
# (django-constance config, settings), not text of a user
TEMPLATE_OPERATOR_VALUE = re.compile(r"\b(?:settings|config)\.[A-Z][A-Z0-9_]*\s*(?:\|\s*\w+(?::[^|}]*)?\s*)*\|\s*safe\b")
TEMPLATE_TAG_SPAN = re.compile(r"{{.*?}}|{%.*?%}", re.DOTALL)
ESCAPING_FILTER_CALLS = {"escape", "conditional_escape", "format_html", "highlight", "escape_html", "html_escape",
                         "sanitize_html", "strip_tags", "linebreaks", "urlize"}   # every one escapes or cleans its text


def operator_value_safe_uses(line):
    """config.NAME|safe or settings.NAME|safe not at the start of {{ ... }} (TEMPLATE_SAFE_VALUE counts those)."""
    return sum(1 for match in TEMPLATE_OPERATOR_VALUE.finditer(line)
               if not (match.group(0).startswith("settings") and re.search(r"{{-?\s*$", line[:match.start()])))


def prose_safe_counts(source_text):
    """{line: count} of |safe outside {{ ... }} and {% ... %}: prose of an HTML comment ("The |safe filter marks ...")
    or {# ... #}, which the template engine never applies."""
    inside = set()
    for match in TEMPLATE_TAG_SPAN.finditer(source_text):
        inside.update(range(match.start(), match.end()))
    counts = {}
    for match in re.finditer(r"\|\s*safe\b", source_text):
        if match.start() not in inside:
            line_number = source_text.count("\n", 0, match.start()) + 1
            counts[line_number] = counts.get(line_number, 0) + 1
    return counts


def is_escaping_expression(node, parameters, module=None, depth=0):
    """A value a template filter returns that is escaped HTML: escape(...), highlight(...) (pygments HtmlFormatter
    escapes the code), bleach.clean(...), mark_safe of one of these; a constant; the parameter itself under
    if value is None (nothing to print); a call of a function of the project whose every return is one of these
    (to_markdown(content) -> sanitizer.clean(html) -> bleach.clean(...)), followed PROJECT_ESCAPER_DEPTH calls deep."""
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.Call):
        name = called_name(node)
        if name in ESCAPING_FILTER_CALLS or attribute_chain(node.func)[-2:] == ["bleach", "clean"]:
            return True
        if name in ("mark_safe", "SafeString", "SafeText") and len(node.args) == 1:
            return is_escaping_expression(node.args[0], (), module, depth)
        if module is not None and depth < PROJECT_ESCAPER_DEPTH:
            target = project_function_of(node, *module)
            return target is not None and returns_only_escaped(target[0], target[1:], depth + 1)
    return False


PROJECT_ESCAPER_DEPTH = 3


def module_file_candidates(file_path, module_name, level):
    """Files of the repository a module name may be: bookwyrm.utils.sanitizer -> bookwyrm/utils/sanitizer.py or
    .../__init__.py, at the root or under a folder of the importing file (a src/ layout); relative to the file for
    from . import x."""
    parts = [part for part in (module_name or "").split(".") if part]
    if level:
        bases = ["/".join(file_path.split("/")[:-level])]
    else:
        folders = file_path.split("/")[:-1]
        bases = [""] + ["/".join(folders[:index]) for index in range(1, len(folders) + 1)]
    for base in bases:
        stem = "/".join(([base] if base else []) + parts)
        for candidate in (stem + ".py", stem + "/__init__.py"):
            if candidate and os.path.isfile(candidate):
                yield candidate


def project_function_of(call, file_path, syntax_tree):
    """(definition, its file, its tree) of the project function a call names: a def of this module, a name imported
    from a module of the repository (from bookwyrm.views.status import to_markdown) or module.function of an imported
    module (from bookwyrm.utils import sanitizer; sanitizer.clean(...)). None when it is not found."""
    def definition_in(path, tree, name):
        for statement in tree.body if tree is not None else ():
            if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef)) and statement.name == name:
                return statement, path, tree
        return None
    func = call.func
    if isinstance(func, ast.Name):
        own = definition_in(file_path, syntax_tree, func.id)
        if own:
            return own
        for statement in syntax_tree.body:
            if isinstance(statement, ast.ImportFrom):
                for alias in statement.names:
                    if (alias.asname or alias.name) == func.id:
                        for candidate in module_file_candidates(file_path, statement.module, statement.level):
                            found = definition_in(candidate, parsed_repository_file(candidate), alias.name)
                            if found:
                                return found
        return None
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        for statement in syntax_tree.body:
            names = []
            if isinstance(statement, ast.ImportFrom):
                names = [((statement.module or "") + "." + alias.name, statement.level) for alias in statement.names
                         if (alias.asname or alias.name) == func.value.id]
            elif isinstance(statement, ast.Import):
                names = [(alias.name, 0) for alias in statement.names
                         if (alias.asname or alias.name.split(".")[0]) == func.value.id and (alias.asname or "." not in alias.name)]
            for module_name, level in names:
                for candidate in module_file_candidates(file_path, module_name, level):
                    found = definition_in(candidate, parsed_repository_file(candidate), func.attr)
                    if found:
                        return found
    return None


def returns_only_escaped(function_node, module, depth):
    """Every return of a function of the project gives escaped HTML (a constant or None counts), and at least one
    return is not a constant."""
    returns = [node for node in walk_same_scope(function_node.body, NESTED_SCOPE_NODES) if isinstance(node, ast.Return)]
    values = [node.value for node in returns if node.value is not None]
    return bool(values) and any(not isinstance(value, ast.Constant) for value in values) and all(
        is_escaping_expression(value, (), module, depth) for value in values)


def is_escaping_filter(function_node, module=None):
    """Every return of the filter function is escaped HTML (is_escaping_expression), or the parameter returned as it is
    under if <parameter> is None, and at least one return escapes."""
    parameters = {argument.arg for argument in function_node.args.args}
    parents = build_parent_map(function_node)
    returns = [node for node in ast.walk(function_node) if isinstance(node, ast.Return)]
    escaping = 0
    for node in returns:
        if node.value is not None and is_escaping_expression(node.value, parameters, module):
            escaping += not isinstance(node.value, ast.Constant)
            continue
        if node.value is None or isinstance(node.value, ast.Name) and node.value.id in parameters:
            ancestor = parents.get(node)
            while ancestor is not None and not isinstance(ancestor, ast.If):
                ancestor = parents.get(ancestor)
            test = ancestor.test if ancestor is not None else None
            if isinstance(test, ast.Compare) and isinstance(test.ops[0], ast.Is) and \
                    isinstance(test.comparators[0], ast.Constant) and test.comparators[0].value is None or \
                    isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
                continue
        return False
    return escaping > 0


def filter_names_of(function_node):
    """Names a Django template filter function is registered under: @register.filter, @register.filter("name"),
    @register.filter(name="name"), @register.filter(is_safe=True)."""
    names = []
    for decorator in function_node.decorator_list:
        call = decorator if isinstance(decorator, ast.Call) else None
        chain = attribute_chain(call.func if call else decorator)
        if chain[-1:] != ["filter"]:
            continue
        given = (keyword_value(call, "name") if call else None) or (call.args[0] if call and call.args else None)
        names.append(given.value if is_literal_text(given) else function_node.name)
    return names


@functools.lru_cache(maxsize=None)
def project_escaping_filters():
    """Names of the project's template filters that return escaped HTML: {{ record.value|format_data|safe }} with
    format_data returning pygments highlight(...) prints escaped code. Registered by Django (@register.filter) or by
    django-jinja and jingo (@registry.filter, @library.filter)."""
    output = run_git(["grep", "-l", "-E", r"(register|registry|library)\.filter", "--", "*.py"]) or ""
    names = set()
    for file_path in output.splitlines():
        syntax_tree = parsed_repository_file(file_path.strip())
        for node in ast.walk(syntax_tree) if syntax_tree is not None else ():
            if isinstance(node, ast.FunctionDef) and is_escaping_filter(node, (file_path.strip(), syntax_tree)):
                names.update(filter_names_of(node))
    return frozenset(names)


def safe_uses_after_project_filter(line):
    """|safe right after a project filter that escapes: {{ value|format_data|safe }}."""
    names = [match.group(1) for match in re.finditer(r"\|\s*(\w+)(?::[^|}]*)?\s*\|\s*safe\b", line)]
    return sum(1 for name in names if name in project_escaping_filters()) if names else 0


FORM_INCLUDE_PATTERN = re.compile(r"""{%-?\s*include\s+['"]([^'"]+)['"]""")
# {% crispy form %} renders the form with its csrf_token; <input>, {{ form }}, {% render_field %}: the form sends data
FORM_RENDERS_TOKEN_PATTERN = re.compile(r"{%-?\s*crispy\b")
FORM_FIELD_PATTERN = re.compile(r"(?i)<(?:input|button|select|textarea)\b|{{(?!-?\s*block\.super\s*-?}})|"
                                r"{%-?\s*(?:include|render_field|bootstrap_\w+|form|for)\b")
FORM_ACTION_URL_PATTERN = re.compile(r"""\baction=["']?\s*{%-?\s*\w*url\b[^%]*?['"](?:[\w-]+:)?([\w.-]+)['"]""")
FORM_EMPTY_ACTION_PATTERN = re.compile(r"""\baction=(?:""|''|["']\.?["'])|^(?!.*\baction=)""")
FORM_LINES_LIMIT = 300


def form_body(source_lines, line_number):
    """The text of the form that opens on this line, up to its </form> (or FORM_LINES_LIMIT lines)."""
    lines = []
    for line in source_lines[line_number - 1:line_number - 1 + FORM_LINES_LIMIT]:
        lines.append(line)
        if re.search(r"(?i)</form\s*>", line):
            break
    return "\n".join(lines)


@functools.lru_cache(maxsize=None)
def repository_template_paths():
    """Template name (the path after templates/) -> files of the repository: groups/form.html -> bookwyrm/templates/..."""
    paths = {}
    for file_path in (run_git(["ls-files", "--", "*templates/*"]) or "").splitlines():
        if "templates/" in file_path:
            paths.setdefault(file_path.split("templates/", 1)[1], []).append(file_path)
    return paths


TEMPLATE_TAG_NAME_PATTERN = re.compile(r"{%-?\s*(\w+)")


@functools.lru_cache(maxsize=None)
def inclusion_tag_templates():
    """Tag name -> template of the project's inclusion tags: @register.inclusion_tag("wiki/includes/form.html") def
    wiki_form, inclusion_tag(filename=...), name="other_name", register.inclusion_tag("x.html")(function)."""
    tags = {}
    for file_path in (run_git(["grep", "-l", "-I", "-F", "inclusion_tag", "--", "*.py"]) or "").splitlines():
        syntax_tree = parsed_repository_file(file_path)
        for node in ast.walk(syntax_tree) if syntax_tree else ():
            pairs = []
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                pairs = [(decorator, node.name) for decorator in node.decorator_list]
            elif isinstance(node, ast.Call) and len(node.args) == 1 and isinstance(node.args[0], ast.Name):
                pairs = [(node.func, node.args[0].id)]
            for call, function_name in pairs:
                if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                        and call.func.attr == "inclusion_tag"):
                    continue
                keywords = {keyword.arg: keyword.value for keyword in call.keywords}
                template = call.args[0] if call.args else keywords.get("filename")
                name = keywords.get("name")
                if isinstance(template, ast.Constant) and isinstance(template.value, str):
                    tag = name.value if isinstance(name, ast.Constant) and isinstance(name.value, str) else function_name
                    tags[tag] = template.value
    return tags


def rendered_templates(text):
    """Templates this template text renders in place: {% include "x.html" %} and the project's inclusion tags."""
    tags = inclusion_tag_templates()
    return FORM_INCLUDE_PATTERN.findall(text) + [tags[name] for name in TEMPLATE_TAG_NAME_PATTERN.findall(text)
                                                 if name in tags]


def included_template_has_token(template_name, depth=2):
    """An included template (or one it includes, depth levels) has {% csrf_token %}; inclusion tags count as includes."""
    for file_path in repository_template_paths().get(template_name, ()):
        text = read_text(file_path) or ""
        if "csrf_token" in text or depth > 1 and any(
                included_template_has_token(name, depth - 1) for name in rendered_templates(text)):
            return True
    return False


DJANGO_DEPENDENCY_PATTERN = re.compile(r"(?i)\bdjango\b")


@functools.lru_cache(maxsize=None)
def repository_uses_django():
    """{% csrf_token %} is a Django tag: a Flask or other Jinja project sends its token another way (CTFd:
    {{ form.nonce() }}). Django: a Python file imports django (a Django manage.py does; CTFd has a Flask manage.py),
    or django is named in a dependency file (requirements*.txt/.in, requirements/*.txt, pyproject.toml, setup.py,
    setup.cfg, Pipfile). No Python import and no dependency file at all: unknown, counted as Django."""
    if run_git(["grep", "-q", "-I", "-E", r"^\s*(from|import)\s+django\b", "--", "*.py"]) is not None:
        return True
    files = (run_git(["ls-files", "--", "requirements*.txt", "*/requirements*.txt", "requirements*.in",
                      "*/requirements*.in", "requirements/*.txt", "*/requirements/*.txt", "pyproject.toml",
                      "*/pyproject.toml", "setup.py", "*/setup.py", "setup.cfg", "*/setup.cfg", "Pipfile",
                      "*/Pipfile"]) or "").splitlines()
    if not files:
        return True
    return any(DJANGO_DEPENDENCY_PATTERN.search(read_text(file_path) or "") for file_path in files)


def is_csrf_exempt_definition(node):
    """@csrf_exempt def view, @method_decorator(csrf_exempt, name="dispatch") class, a dispatch() of the class with
    @method_decorator(csrf_exempt) or @csrf_exempt, csrf_exempt = True in the class."""
    def exempt(decorators):
        return any("csrf_exempt" in node_source(decorator) for decorator in decorators)
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return exempt(node.decorator_list)
    if isinstance(node, ast.ClassDef):
        return exempt(node.decorator_list) or any(
            isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == "dispatch" and exempt(
                item.decorator_list) or isinstance(item, ast.Assign) and "csrf_exempt" in node_source(item.targets[0])
            and isinstance(item.value, ast.Constant) and item.value.value is True for item in node.body)
    return False


def views_named(name):
    """Definitions (def or class) of this name in the Python files of the repository."""
    output = run_git(["grep", "-l", "-E", r"(def|class) {}\b".format(re.escape(name)), "--", "*.py"]) or ""
    found = []
    for file_path in output.splitlines():
        syntax_tree = parsed_repository_file(file_path.strip())
        found.extend(node for node in ast.walk(syntax_tree) if syntax_tree is not None and isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name)
    return found


def views_rendering(template_name):
    """Definitions whose code names the template: render(request, "accounts/x.html"), template_name = "..."."""
    output = run_git(["grep", "-l", "-F", template_name, "--", "*.py"]) or ""
    found = []
    for file_path in output.splitlines():
        syntax_tree = parsed_repository_file(file_path.strip())
        if syntax_tree is None:
            continue
        for node in syntax_tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and any(
                    is_literal_text(item) and item.value.endswith(template_name) for item in ast.walk(node)):
                found.append(node)
    return found


def views_of_url_name(url_name):
    """Views of the URL patterns named url_name: path("x/", views.thing, name="x"), Thing.as_view()."""
    output = run_git(["grep", "-h", "-E", r"""name *= *['"]{}['"]""".format(re.escape(url_name)), "--", "*.py"]) or ""
    names = set()
    for line in output.splitlines():
        view_match = re.search(r"([A-Za-z_]\w*)\.as_view\(", line) or re.search(
            r"""(?:path|re_path|url)\(\s*r?['"][^'"]*['"]\s*,\s*(?:[\w]+\.)*([A-Za-z_]\w*)\s*[,)]""", line)
        if view_match:
            names.add(view_match.group(1))
    return [node for name in sorted(names) for node in views_named(name)]


def form_posts_to_exempt_view(file_path, body):
    """The view the form posts to is csrf_exempt: the URL name of its action, or (an empty action) every view that
    renders this template. The view checks its own token (a signed link, a session key from another domain)."""
    action_match = FORM_ACTION_URL_PATTERN.search(body.split(">", 1)[0])
    if action_match:
        views = views_of_url_name(action_match.group(1))
    elif FORM_EMPTY_ACTION_PATTERN.search(body.split(">", 1)[0]) and "templates/" in file_path:
        views = views_rendering(file_path.split("templates/", 1)[1])
    else:
        return False
    return bool(views) and all(is_csrf_exempt_definition(view) for view in views)


def form_needs_no_token(file_path, source_lines, line_number):
    """A POST form without {% csrf_token %} in its file that still sends one or sends nothing: an included template or
    an inclusion tag of the project ({% wiki_form form %}) has the token, {% crispy form %} renders it, the form has no
    fields or buttons, the view it posts to is csrf_exempt."""
    body = form_body(source_lines, line_number)
    if FORM_RENDERS_TOKEN_PATTERN.search(body):
        return True
    if any(included_template_has_token(name) for name in rendered_templates(body)):
        return True
    if not FORM_FIELD_PATTERN.search(body.split(">", 1)[1] if ">" in body else ""):
        return True
    return form_posts_to_exempt_view(file_path, body)


# templates/bootstrap5/layout/fieldset.html: the project's copy of a crispy-forms template pack; {{ fields|safe }} there
# is the HTML the library already rendered from the form (escaped at that stage), as in the upstream template
FORM_PACK_TEMPLATE_PATTERN = re.compile(r"(?:^|/)templates/(?:bootstrap[345]?|tailwind|uni_form)/")


def check_template_file(file_path, changed_lines, findings):
    source_text = read_text(file_path)
    source_lines = source_lines_of(source_text)
    has_csrf_token = "csrf_token" in "\n".join(source_lines)
    prose_counts = prose_safe_counts(source_text)
    is_text_template = bool(TEXT_TEMPLATE_PATTERN.search(file_path) or TEST_APP_TEMPLATE_PATTERN.search(file_path)) \
        or is_plain_text_template(source_text)
    captured = captured_template_names(source_lines)
    for line_number in sorted(changed_lines):
        if line_number > len(source_lines):
            continue
        line = source_lines[line_number - 1]
        safe_uses = len(re.findall(r"\|\s*safe\b", line))
        unsafe_uses = safe_uses - len(TEMPLATE_CLEANING_FILTER.findall(line)) - len(TEMPLATE_DEVELOPER_TEXT.findall(line)) \
            - len(TEMPLATE_LITERAL_SAFE.findall(line)) \
            - len(TEMPLATE_SAFE_VALUE.findall(line)) - safe_uses_of_captured(line, captured) - safe_uses_of_signal_html(line) \
            - operator_value_safe_uses(line) - prose_counts.get(line_number, 0)
        if unsafe_uses > 0:
            unsafe_uses -= safe_uses_after_project_filter(line)
        if unsafe_uses > 0 and not is_text_template and not FORM_PACK_TEMPLATE_PATTERN.search(file_path):
            findings.add(BLOCKING, file_path, line_number, "XSS", "|safe turns off escaping.",
                         "escape the value; for data in JavaScript use json_script", sub_rule="template-safe")
        if re.search(r"{%\s*autoescape\s+off", line) and not is_text_template:
            findings.add(BLOCKING, file_path, line_number, "XSS", "autoescape off.", "keep autoescape on",
                         sub_rule="autoescape-off")
        if re.search(r"<form[^>]*method=[\"']?post", line, re.IGNORECASE) and not has_csrf_token \
                and repository_uses_django() and not form_needs_no_token(file_path, source_lines, line_number):
            findings.add(BLOCKING, file_path, line_number, "NO_CSRF_TOKEN", "POST form without {% csrf_token %}.",
                         "add {% csrf_token %} inside the form", sub_rule="post-form")


# Calls that return escaped or sanitized HTML: (call, its root name, the package that name must be imported from).
# Syntax highlighters escape every text token, sanitizers strip markup. Only the plain form is recognized: the
# __html value (on the line or going on over the next lines) is one call of a name imported from that package. A
# sanitizer call is not reported; a highlighter call is a CHECK. Anything else (a variable, a sum) stays BLOCKING;
# the reviewer allows a checked case with review-check: allow XSS.
SAFE_HTML_PRODUCERS = (
    (r"DOMPurify\.sanitize", "DOMPurify", r"dompurify|isomorphic-dompurify"),
    (r"sanitizeHtml", "sanitizeHtml", r"sanitize-html"),
    (r"codeToHtml", "codeToHtml", r"shiki"),
    (r"hljs\.highlight(?:Auto)?", "hljs", r"highlight\.js(?:/lib/core)?"),
    (r"Prism\.highlight", "Prism", r"prismjs"),
    (r"katex\.renderToString", "katex", r"katex"),
)
HTML_KEY_PATTERN = re.compile(r"__html\s*:\s*")


def html_value(line):
    """The expression after __html: when it ends on this line (at a , or } outside brackets); None otherwise."""
    key_match = HTML_KEY_PATTERN.search(line)
    if not key_match:
        return None
    depth, quote = 0, ""
    for index in range(key_match.end(), len(line)):
        char = line[index]
        if quote:
            quote = "" if char == quote and line[index - 1] != "\\" else quote
        elif char in "'\"`":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            if depth == 0:
                return line[key_match.end():index].strip()
            depth -= 1
        elif char == "," and depth == 0:
            return line[key_match.end():index].strip()
    return None


def imported_producers(source_lines):
    """Producer calls whose root name an import statement of the file brings from the producer's package:
    import DOMPurify from 'dompurify', import { codeToHtml } from 'shiki', const hljs = require('highlight.js')."""
    producers = []
    for call, name, package in SAFE_HTML_PRODUCERS:
        import_pattern = re.compile(
            r"""^\s*(?:import\s+(?:{0}\b|\{{[^}}]*\b{0}\b[^}}]*\}})(?:\s*,\s*\{{[^}}]*\}})?\s+from|"""
            r"""(?:const|let|var)\s+{0}\s*=\s*require\()\s*['"](?:{1})['"]""".format(re.escape(name), package))
        if any(import_pattern.match(line) for line in source_lines):
            producers.append(call)
    return producers


def whole_producer_call(value, producers):
    """Name of the producer when the value is exactly one call of it (optionally .value of the result), with
    nothing added: sanitize(code) + comment is raw HTML again."""
    for call in producers:
        call_match = re.match(r"^({})\s*\(".format(call), value)
        if not call_match:
            continue
        depth, index = 0, call_match.end() - 1
        for index in range(call_match.end() - 1, len(value)):
            depth += {"(": 1, ")": -1}.get(value[index], 0)
            if depth == 0:
                break
        rest = value[index + 1:].strip()
        if depth == 0 and rest in ("", ".value"):
            return call_match.group(1)
    return None


SANITIZER_PRODUCER_CALLS = {r"DOMPurify\.sanitize", r"sanitizeHtml"}
# import purify from 'dompurify', import * as DOMPurify from ..., const clean = require('sanitize-html'): a sanitizer
# package under any name of the file
SANITIZER_ALIAS_PACKAGES = ((r"dompurify|isomorphic-dompurify", r"{}\.sanitize"), (r"sanitize-html", r"{}"))
HTML_VALUE_LOOKAHEAD_LINES = 6   # dangerouslySetInnerHTML={{\n __html: purify.sanitize(\n value,\n options) }}
SANITIZED = "sanitized"


def sanitizer_alias_calls(source_lines):
    calls = []
    for package, call in SANITIZER_ALIAS_PACKAGES:
        pattern = re.compile(r"""^\s*(?:import\s+(?:\*\s+as\s+)?(\w+)\s+from|(?:const|let|var)\s+(\w+)\s*=\s*require\()"""
                             r"""\s*['"](?:{})['"]""".format(package))
        for line in source_lines:
            alias_match = pattern.match(line)
            if alias_match:
                calls.append(call.format(re.escape(alias_match.group(1) or alias_match.group(2))))
    return calls


def safe_html_producer(source_lines, line_number):
    """SANITIZED when the __html of dangerouslySetInnerHTML on this line (its value may go on over the next lines) is
    one call of an imported sanitizer; the name of an imported highlighter when it is one call of that; None in every
    other case."""
    line = source_lines[line_number - 1]
    if "dangerouslySetInnerHTML" not in line:
        return None
    text = " ".join(item.strip() for item in
                    [line[line.index("dangerouslySetInnerHTML"):]] + source_lines[line_number:line_number - 1 + HTML_VALUE_LOOKAHEAD_LINES])
    value = html_value(text)
    if not value:
        return None
    producers = imported_producers(source_lines)
    sanitizers = [call for call in producers if call in SANITIZER_PRODUCER_CALLS] + sanitizer_alias_calls(source_lines)
    if whole_producer_call(value, sanitizers):
        return SANITIZED
    return whole_producer_call(value, [call for call in producers if call not in SANITIZER_PRODUCER_CALLS])


SANITIZER_NAME_PATTERN = re.compile(r"(?i)sanitiz|purif")
LITERAL_TEXT_PATTERN = r"""(?:''|""|``|'[^'$]*'|"[^"$]*"|null|undefined)"""


INNER_HTML_VALUE_PATTERN = re.compile(r"\.(?:innerHTML|outerHTML)\s*=(?!=)\s*(.*?)\s*;?\s*(?://.*)?$")
CONSTANT_TEXT_PATTERN = re.compile(r"""^(?:'[^'$]*'|"[^"$]*"|`[^`$]*`)$""")


def inner_html_value(source_lines, line_number):
    """The expression of el.innerHTML = <value>; on this line, or on the next line when this one ends at the =."""
    value_match = INNER_HTML_VALUE_PATTERN.search(source_lines[line_number - 1])
    if not value_match:
        return None
    if value_match.group(1) or line_number >= len(source_lines):
        return value_match.group(1)
    return source_lines[line_number].strip().rstrip(";").strip()


def has_only_text_assignments(source_lines, name):
    """Every assignment of the name in the file (name = ..., a default of a parameter, an option key name: ...) is a
    fixed text, and there is at least one: handleInnerHTML = '⋮⋮' in the options of a plugin."""
    assignment = re.compile(r"""(?<![\w$.])(?:{0}\s*=(?![=>])|{0}\s*:(?!:))\s*('[^']*'|"[^"]*"|`[^`]*`|[^,;}})]*)""".format(
        re.escape(name)))
    values = []
    for index, line in enumerate(source_lines):
        for assignment_match in assignment.finditer(line):
            value = assignment_match.group(1).strip().rstrip(",;").strip()
            rest = line[assignment_match.end(1):].lstrip()
            if rest and rest[0] not in ",;})]" and not rest.startswith("//"):
                value += " " + rest   # a = '<b>' + x: the fixed text is only the start of the value
            if value.startswith("`") and value.count("`") == 1:   # const addSvg = `<svg ...` closed lines below
                value = fixed_template_literal(value, source_lines[index + 1:index + 1 + TEMPLATE_LINES_LIMIT])
            values.append(value)
    return bool(values) and all(CONSTANT_TEXT_PATTERN.match(value) for value in values)


def fixed_template_literal(opening, next_lines):
    """`<svg ...>` when a template literal that opens with this text closes on a later line with no ${...}; "" else."""
    if "${" in opening:
        return ""
    for next_line in next_lines:
        text = next_line.split("`", 1)[0]
        if "${" in text:
            return ""
        if "`" in next_line:
            return "`fixed`"
    return ""


def is_safe_inner_html(source_lines, line_number):
    """el.innerHTML = '<svg ...>' on the next line, = a name the file only gives fixed texts, or = a name the file
    assigns from a sanitizer call: markup of the code or sanitized HTML, not raw data."""
    value = inner_html_value(source_lines, line_number)
    if not value:
        return False
    if CONSTANT_TEXT_PATTERN.match(value):
        return True
    if not re.match(r"^[A-Za-z_$][\w$]*$", value):
        return False
    if has_only_text_assignments(source_lines, value):
        return True
    # the nearest declaration above (const html = DOMPurify.sanitize(...)), with no other assignment until this line:
    # another function of the file may declare its own html
    declaration = re.compile(r"^\s*(?:const|let|var)\s+{}\b".format(re.escape(value)))
    assignment = re.compile(r"(?<![\w$.]){}\s*=(?![=>])".format(re.escape(value)))
    declared = [index for index in range(line_number - 1) if declaration.match(source_lines[index])]
    if not declared or any(assignment.search(line) for line in source_lines[declared[-1] + 1:line_number - 1]):
        return False
    return is_sanitized_html_name(source_lines[declared[-1]:], line_number - declared[-1], value)


def is_sanitized_html_name(source_lines, line_number, value=None):
    """The __html of this line is a name the file assigns from one sanitizer call of the project:
    const safeHtml = isHtml ? sanitizeSurveyHtml(text) : "";  ...  dangerouslySetInnerHTML={{ __html: safeHtml }}"""
    value = value or html_value(source_lines[line_number - 1])
    if not value or not re.match(r"^[A-Za-z_$][\w$]*$", value):
        return False
    call = r"([A-Za-z_$][\w$.]*)\s*\([^;]*\)"
    assignment = re.compile(r"^\s*(?:const|let)\s+{}\s*(?::[^=]+)?=\s*(?:[^?;]+\?\s*{}\s*:\s*{}|{}|[^?;]+\?\s*{}\s*:\s*{})"
                            r"\s*;?\s*$".format(re.escape(value), call, LITERAL_TEXT_PATTERN, call, LITERAL_TEXT_PATTERN, call))
    for line in source_lines[:line_number - 1]:
        assignment_match = assignment.match(line)
        if assignment_match:
            name = next(group for group in assignment_match.groups() if group)
            return bool(SANITIZER_NAME_PATTERN.search(name.rsplit(".", 1)[-1]))
    return False


def add_safe_html_finding(file_path, line_number, producer, findings):
    findings.add(CHECK, file_path, line_number, "XSS", "dangerouslySetInnerHTML with HTML from {}.".format(producer),
                 "confirm {} escapes or sanitizes this input (a highlighter escapes code text)".format(producer),
                 sub_rule="react-html-from-helper")


TEMPLATE_LINES_LIMIT = 200


def is_fixed_template_markup(source_lines, line_number):
    """el.innerHTML = `<div ...>` opening a template literal that closes on a later line with no ${...} in it: markup
    of the code, not data."""
    line = source_lines[line_number - 1]
    opening = re.search(r"\.(?:innerHTML|outerHTML)\s*=\s*`([^`]*)$", line)
    if not opening or "${" in opening.group(1):
        return False
    for next_line in source_lines[line_number:line_number + TEMPLATE_LINES_LIMIT]:
        text = next_line.split("`", 1)[0]
        if "${" in text:
            return False
        if "`" in next_line:
            return True
    return False


# {/* biome-ignore lint/security/noDangerouslySetInnerHtml: ... */}, // eslint-disable-next-line react/no-danger: the
# project's own linter rule for this very attribute is switched off at this line on purpose
DANGER_RULE_SWITCH_PATTERN = re.compile(
    r"biome-ignore\s+lint/security/noDangerouslySetInnerHtml\b|eslint-disable-next-line\b[^\n]*\breact/no-danger\b")


def is_danger_rule_switched_off(source_lines, line_number):
    line = source_lines[line_number - 1]
    previous = source_lines[line_number - 2] if line_number > 1 else ""
    return "dangerouslySetInnerHTML" in line and bool(
        re.search(r"eslint-disable-line\b[^\n]*\breact/no-danger\b", line) or DANGER_RULE_SWITCH_PATTERN.search(previous))


# sessionStorage.setItem('umami.partial-token', response.partialToken): the token of the first step of a two-factor
# sign-in, it opens only the code form and the tab drops it
PARTIAL_TOKEN_PATTERN = re.compile(r"sessionStorage\.setItem\([^)]*\b(?:partial|mfa|two_?factor|2fa)[-_.]?token",
                                   re.IGNORECASE)


# documentation/tutorial/.../sandpack.tsx, examples/app-crm-minimal/src/providers/auth.ts: code of the docs and of the
# example apps a reader copies, not the code the project ships
DOCUMENTATION_PATH_PATTERN = re.compile(r"(?:^|/)(?:documentation|docs?|examples?|tutorials?|samples?|demos?)/")
# tableCopy.clienttest.ts, api.e2etest.ts: a test file of the project's own runner
SCRIPT_XSS_TEST_NAME_PATTERN = re.compile(r"[.-]\w*tests?\.[cm]?[jt]sx?$")
MINIFIED_LINE_LENGTH = 1000   # a line of a vendored minified bundle (swagger-ui-bundle.js), not code of the project
# readonly dangerouslySetInnerHTML?: { __html: string }: a prop declared in a type, nothing is rendered
DANGER_TYPE_DECLARATION_PATTERN = re.compile(
    r"\breadonly\s+dangerouslySetInnerHTML\b|\bdangerouslySetInnerHTML\s*\?\s*:|"
    r"\bdangerouslySetInnerHTML\s*:\s*{\s*__html\s*:\s*(?:string|TrustedHTML)\b")
# node.innerHTML = svg.outerHTML: markup another DOM node already serialized (its texts are escaped by the browser)
DOM_MARKUP_VALUE_PATTERN = re.compile(r"^[A-Za-z_$][\w$.]*\.(?:outerHTML|innerHTML)$")
# `${numReferences} references`: a part that is a count, a length or an index prints digits only
NUMERIC_PART_PATTERN = re.compile(
    r"^(?:[\w$.]+\.length|(?:num|count|total|index|n)[A-Z_]\w*|\w*(?:Count|Total|Length|Index|Number))$")


def is_script_test_file(file_path):
    return is_test_file(file_path) or bool(BROWSER_TEST_FOLDER_PATTERN.search(file_path)
                                           or SCRIPT_XSS_TEST_NAME_PATTERN.search(file_path))


def is_block_comment_line(line):
    """A line of a /* ... */ or /** JSDoc */ comment: it starts with * or /*."""
    return line.lstrip().startswith(("/*", "*")) and not line.lstrip().startswith("**")


def is_fixed_or_numeric_text(value):
    """A fixed text, or a ternary or template literal whose every ${...} is a count: no markup from data."""
    value = value.strip()
    ternary = re.match(r"^[^?`'\"]+\?(.+?):(.+)$", value)
    if ternary:
        return is_fixed_or_numeric_text(ternary.group(1)) and is_fixed_or_numeric_text(ternary.group(2))
    if CONSTANT_TEXT_PATTERN.match(value):
        return True
    template = re.match(r"^`([^`]*)`$", value)
    return bool(template) and "${" in template.group(1) and all(
        NUMERIC_PART_PATTERN.match(part.strip()) for part in re.findall(r"\$\{([^}]*)\}", template.group(1)))


def is_moot_script_xss(file_path, source_lines, line_number):
    """XSS forms that render no data of a user: a test file, a minified bundle, a type declaration of the prop,
    markup copied from another DOM node, a fixed text or a count."""
    line = source_lines[line_number - 1]
    if is_script_test_file(file_path) or len(line) > MINIFIED_LINE_LENGTH:
        return True
    if DANGER_TYPE_DECLARATION_PATTERN.search(line):
        return True
    if SCRIPT_FIXTURE_PATH_PATTERN.search(file_path) or DOCUMENTATION_PATH_PATTERN.search(file_path):
        return True
    if "dangerouslySetInnerHTML" in line and (not renders_danger_prop(source_lines, line_number)
                                              or is_inert_html_value(source_lines, line_number)):
        return True
    value = inner_html_value(source_lines, line_number)
    return bool(value) and (bool(DOM_MARKUP_VALUE_PATTERN.match(value)) or is_fixed_or_numeric_text(value))


# codemods/__testfixtures__/x.output.tsx, src/storybook/FakeBrowser.tsx, Button.stories.tsx: inputs of a codemod test
# and pages of the component catalogue, never served to a user
SCRIPT_FIXTURE_PATH_PATTERN = re.compile(r"(?:^|/)(?:__testfixtures__|__fixtures__|fixtures?|storybook|\.storybook)/"
                                         r"|\.stories\.[cm]?[jt]sx?$")
# dangerouslySetInnerHTML={...} or dangerouslySetInnerHTML: value (a props object): the prop is set here
DANGER_PROP_SET_PATTERN = re.compile(r"(?<![.\w$])dangerouslySetInnerHTML\s*(?:=\s*\{|:\s*[\w$({`'\"\[])"
                                     r"|\.dangerouslySetInnerHTML\s*=(?![=>])")   # props.dangerouslySetInnerHTML = {...}
DANGER_PROP_EMPTY_PATTERN = re.compile(r"(?<![.\w$])dangerouslySetInnerHTML\s*=\s*\{\s*(?:undefined|null)\s*\}")
DANGER_PROP_PASSED_PATTERN = re.compile(
    r"(?<![.\w$])dangerouslySetInnerHTML\s*=\s*\{\s*(?:props\.)?dangerouslySetInnerHTML\s*\}")


def renders_danger_prop(source_lines, line_number):
    """The line sets the prop with a value. Not: props.dangerouslySetInnerHTML.__html (a read of the prop),
    dangerouslySetInnerHTML={undefined}, or the name in a destructuring of the props when the file passes it on with
    dangerouslySetInnerHTML={dangerouslySetInnerHTML} (that line is the one checked)."""
    line = source_lines[line_number - 1]
    if DANGER_PROP_EMPTY_PATTERN.search(line):
        return False
    if DANGER_PROP_SET_PATTERN.search(line):
        return True
    bare = list(re.finditer(r"(?<![.\w$])dangerouslySetInnerHTML\b", line))
    if not bare:
        return False   # only member reads: props.dangerouslySetInnerHTML
    passed_on = any(DANGER_PROP_PASSED_PATTERN.search(other) for other in source_lines)
    return not (passed_on and all(re.match(r"\s*(?:,|\}|$)", line[match.end():]) for match in bare))


SCRIPT_UPPER_CONSTANT_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]*[A-Z0-9]$")   # GOOGLE_ANALYTICS_CONSENT_SCRIPT, BASE_STYLE_RESET
# t("setup.intro.paragraph_1"), i18n.t('key', { count }): a text of the project's translation files
TRANSLATION_CALL_PATTERN = re.compile(r"""^(?:[\w$]+\.)*t\(\s*(['"])[^'"$]*\1\s*(?:,\s*\{[^{}]*\})?\s*\)$""")
# JSON.stringify(jsonLd).replace(/</g, '\\u003c'): JSON with every < escaped, it cannot close the <script>
ESCAPED_JSON_PATTERN = re.compile(r"^JSON\.stringify\(.*\)\.replace\(\s*/</g\s*,")
# <style dangerouslySetInnerHTML={{ __html: Object.entries(THEMES).map(...) }}: CSS of the theme constants (chart)
THEME_STYLE_VALUE_PATTERN = re.compile(r"^Object\.(?:entries|keys)\(\s*[A-Z][A-Z0-9_]*\s*\)")


def danger_html_value(source_lines, line_number):
    """The __html expression of dangerouslySetInnerHTML on this line; it may go on over the next lines."""
    line = source_lines[line_number - 1]
    text = " ".join(item.strip() for item in [line[line.index("dangerouslySetInnerHTML"):]]
                    + source_lines[line_number:line_number - 1 + HTML_VALUE_LOOKAHEAD_LINES])
    return html_value(text)


def whole_call_of(value, callee_pattern):
    """The callee text when the value is exactly one call whose callee (the last dotted name) matches the pattern."""
    call_match = re.match(r"^((?:this\.|[\w$]+\.)*([\w$]+))\s*\(", value)
    if not call_match or not callee_pattern.search(call_match.group(2)):
        return None
    depth, quote = 0, ""
    for index in range(call_match.end() - 1, len(value)):
        char = value[index]
        if quote:
            quote = "" if char == quote and value[index - 1] != "\\" else quote
        elif char in "'\"`":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
            if depth == 0:
                return call_match.group(1) if not value[index + 1:].strip() else None
    return None


def is_inert_html_value(source_lines, line_number):
    """The __html is markup of the code or cleaned HTML: a fixed text, a constant (UPPER_CASE), a text of the
    translation files (t("key")), one call of the project's sanitizer (sanitizeHtml(x), markdownToSanitizedHtml(x)),
    JSON with < escaped, or the CSS of a <style> element built from theme constants."""
    value = danger_html_value(source_lines, line_number)
    if not value:
        return False
    if is_fixed_or_numeric_text(value) or SCRIPT_UPPER_CONSTANT_PATTERN.match(value) or TRANSLATION_CALL_PATTERN.match(value):
        return True
    if whole_call_of(value, SANITIZER_NAME_PATTERN) or ESCAPED_JSON_PATTERN.match(value):
        return True
    opening = " ".join(source_lines[max(0, line_number - 3):line_number])
    element = re.findall(r"<([A-Za-z][\w.]*)\b", opening.rsplit("dangerouslySetInnerHTML", 1)[0])
    return bool(element) and element[-1] == "style" and bool(THEME_STYLE_VALUE_PATTERN.match(value))


def check_script_patterns(file_path, source_text, changed_lines, findings):
    source_lines = source_lines_of(source_text)
    for line_number in sorted(changed_lines):
        if line_number > len(source_lines) or source_lines[line_number - 1].lstrip().startswith("//") \
                or is_block_comment_line(source_lines[line_number - 1]):
            continue
        for severity, pattern, code, message, fix_hint, rule_id in SCRIPT_PATTERNS:
            if pattern.search(source_lines[line_number - 1]):
                if code == "XSS" and is_sanitized_html_name(source_lines, line_number):
                    break   # HTML the file has just sanitized with its own sanitizer
                if code == "XSS" and is_danger_rule_switched_off(source_lines, line_number):
                    break   # the project's linter rule for dangerouslySetInnerHTML is switched off here on purpose
                if code == "XSS" and is_safe_inner_html(source_lines, line_number):
                    break   # innerHTML of a fixed text, a name with only fixed texts, or a sanitized name
                if code == "XSS" and is_moot_script_xss(file_path, source_lines, line_number):
                    break   # a test, a minified bundle, a type of the prop, DOM markup, a fixed text or a count
                if code == "TOKEN_IN_STORAGE" and (is_test_file(file_path) or BROWSER_TEST_FOLDER_PATTERN.search(file_path)):
                    continue   # an e2e helper signs the test browser in the way the app does: not the app's storage
                if code == "TOKEN_IN_STORAGE" and DOCUMENTATION_PATH_PATTERN.search(file_path):
                    continue   # the sign-in of a documentation sandbox or an example app, not the app's storage
                if code == "TOKEN_IN_STORAGE" and PARTIAL_TOKEN_PATTERN.search(source_lines[line_number - 1]):
                    continue   # the short-lived first half of a two-factor sign-in, for this tab only: not a session
                producer = safe_html_producer(source_lines, line_number) if code == "XSS" else None
                if producer == SANITIZED or code == "XSS" and is_fixed_template_markup(source_lines, line_number):
                    break   # HTML of a sanitizer call; el.innerHTML = `...` over several lines without ${...}
                if producer:
                    add_safe_html_finding(file_path, line_number, producer, findings)
                else:
                    sub_rule = split_rule_id(rule_id)[1]
                    findings.add(severity, file_path, line_number, code, message, fix_hint, sub_rule=sub_rule)
