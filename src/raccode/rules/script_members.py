"""A method of an object or a class of JavaScript or TypeScript whose name stands nowhere else. The compiler and the linters are silent about a public
member, the search for unused exports sees the object and not what is in it."""
import collections
import functools
import posixpath
import re

from raccode.clones import script
from raccode.clones.api import ScriptFiles
from raccode.clones.script import SCRIPT_ENDINGS, field, inner_nodes, is_made_by_a_tool, key_text, line_of, missing_packages, text_of, unwrapped
from raccode.clones.script_code import TYPES_ONLY, code_of
from raccode.core import CHECK, PLAIN_GREP, is_excluded, is_script_code_file, is_silent_rule, is_skipped_path, is_test_file, read_text, run_process
from raccode.facts import TEST_HELP_PATTERN, is_published_package_export
from raccode.rules.unused import DEMO_PROJECT_PATTERN, PROMPT_PATH_PATTERN, PROSE_FILE_PATTERN, UNUSED_NAMES_PER_GREP, is_offered_by_text
from raccode.script_conventions import is_loaded_by_framework
from raccode.script_loaders import is_read_by_place
from raccode.script_modules import ENTRY_PATTERN, is_below, read_loose_json, script_modules
from raccode.script_unused import export_doubt, is_one_of_set
from raccode.surely_unused import KEPT_ON_PURPOSE_PATTERN, are_halves

UNUSED_MEMBER = "UNUSED_NEW_CODE/unused-script-member"
# the language, the browser or a build tool calls them by these names
TAKES_BY_NAME = {"constructor", "toJSON", "toString", "valueOf", "then", "catch", "finally", "next", "return", "throw", "handleEvent", "inspect", "apply", "render", "install",
                  "connectedCallback", "disconnectedCallback", "attributeChangedCallback", "adoptedCallback", "formAssociatedCallback", "transform", "flush"}
ANGULAR_HOOK_PATTERN = re.compile(r"ng(OnInit|OnDestroy|OnChanges|DoCheck|After(Content|View)(Init|Checked))$")
OPEN_DECORATORS = {"Component", "Injectable", "Directive"}   # the framework makes the object, it calls no method but its hooks
REQUIRED_PATTERN = re.compile(r"""\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:await\s+)?(?:require|import)\(\s*['"]([^'"\n]+)['"]\s*\)(\s*\.)?""")
NAME_FORM = re.compile(r"[A-Za-z_$][\w$]*")
STARTED_FOR_WORK = {"start", "dev", "serve", "start:dev", "develop"}
WHOLE_CLIENT = {"get", "post", "put", "patch", "delete", "del", "head", "options"}   # whoever writes a client writes them all
METHOD_PATTERN = re.compile(r"""^[ \t]+(?:(?:public|static|async|readonly)\s+)*\*?['"]?([A-Za-z_$][\w$]*)['"]?\s*(?:<[^>\n]*>\s*)?"""
                            r"(?:\((?![^\n]*;[ \t]*\r?$)|[:=]\s*(?:async\b|function\b|\(|<|[A-Za-z_$][\w$]*\s*=>))", re.MULTILINE)
DEFAULT_LIST_PATTERN = re.compile(r"^export default \{([^{}]*)\}", re.MULTILINE)
WORDS_PATTERN = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
DOING = {"add", "register", "create", "set", "open", "start", "subscribe", "on", "attach", "connect", "enable", "show", "watch", "listen", "init", "mount", "push", "begin", "put", "save", "lock"}
UNDOING = {"remove", "unregister", "deregister", "delete", "unset", "clear", "reset", "close", "stop", "unsubscribe", "off", "detach", "disconnect", "disable", "hide", "unwatch", "destroy",
           "dispose", "unmount", "pop", "end", "drop", "unlock"}
LINKING_WORDS = {"to", "from", "on", "off", "of", "for", "all", "by", "id"}
UPSTREAM_FILES = (":(icase)*/upstream.json", ":(icase)*/upstream.md", ":(icase)*/upstream.txt", ":(icase)*/source.json", ":(icase)*/vendored.md", ":(icase)*/vendor.json")
FIRST_CODE_PATTERN = re.compile(r"^(?:export|class|const|let|var|function|async|enum|interface|type|abstract)\b", re.MULTILINE)
LEAST_ELEMENTS, LETTERS_OF_HEAD = 4, 1500
LICENCE_WORDS, LICENCES_OF_OTHERS = r"permission is hereby granted|redistribution and use in source|licensed under the", .3
COPIED_HEAD_PATTERN = re.compile(r"(?i)\b(modified|adapted|copied|ported|forked|taken|derived|borrowed|based)\b[^\n]{0,40}\bhttps?://|^\W*(?:source|original|from|credits?)\b\W{1,3}https?://", re.MULTILINE)
SEEN_THROUGH = ("as_expression", "satisfies_expression", "parenthesized_expression", "non_null_expression")
Member = collections.namedtuple("Member", "file line name holder form own_mentions")   # form: "object", "class", "default" (a function the module lists in export default {...})


def frozen(node):
    """The object of const api = Object.freeze({...}) as const"""
    node = unwrapped(node)
    if node.type == "call_expression" and text_of(field(node, "function")) == "Object.freeze" and inner_nodes(field(node, "arguments")):
        return unwrapped(inner_nodes(field(node, "arguments"))[0])
    return node


def holders_of(path):
    """[(name of the object or class, form, its node)] at the top of a module"""
    found = []
    for name, (origin, node, *_) in code_of(path).names.items():
        if origin != "own":
            continue
        if node.type == "variable_declarator" and field(node, "value") is not None:
            value = frozen(field(node, "value"))
            if value.type == "object":
                found.append((name, "object", value))
        elif node.type in ("class_declaration", "abstract_class_declaration"):
            found.append((name, "class", node))
    return found


def methods_of(form, node):
    """[(line, name)] of the methods a caller outside may name"""
    if form == "object":
        for item in inner_nodes(node):
            key = field(item, "name") if item.type == "method_definition" else \
                field(item, "key") if item.type == "pair" and unwrapped(field(item, "value")).type in script.FUNCTIONS else None
            if key is not None and key.type in ("property_identifier", "string"):
                yield line_of(key), key_text(key)
        return
    decorated = False
    for item in inner_nodes(field(node, "body")):
        if item.type == "decorator":
            decorated = True
            continue
        key = field(item, "name") or field(item, "property")
        is_method = item.type == "method_definition" or item.type in ("public_field_definition", "field_definition") \
            and field(item, "value") is not None and unwrapped(field(item, "value")).type in script.FUNCTIONS
        # a private one is for the compiler and the linter
        is_open = not decorated and not any(
            kid.type in ("decorator", "override_modifier", "get", "set", "abstract") or kid.type == "accessibility_modifier" and text_of(kid) != "public" for kid in item.children)
        decorated = False
        if is_method and is_open and key is not None and key.type == "property_identifier":
            yield line_of(key), text_of(key)


def is_closed_class(node):
    """Whoever extends or decorates a class lets another program call its methods: extends Plugin, implements a type of a library, @Controller."""
    if any(kid.type == "class_heritage" for kid in node.children):
        return True
    around = [*node.children, *(node.parent.children if node.parent.type == "export_statement" else ())]
    return any(kid.type == "decorator" and re.sub(r"\W.*", "", text_of(kid)[1:], flags=re.DOTALL) not in OPEN_DECORATORS for kid in around)


def script_members_of(path):
    """[Member] of a module"""
    found = []
    for holder, form, node in holders_of(path):
        if form == "class" and is_closed_class(node):
            continue
        for line, name in methods_of(form, node):
            if NAME_FORM.fullmatch(name) and name not in TAKES_BY_NAME and not ANGULAR_HOOK_PATTERN.match(name):
                found.append(Member(path, line, name, holder, form, 1))
    code = code_of(path)
    for statement in code.root.named_children:
        value = field(statement, "value") if statement.type == "export_statement" else None
        value = unwrapped(value) if value is not None else None
        for item in inner_nodes(value) if value is not None and value.type == "object" else ():
            origin = code.names.get(text_of(item)) if item.type == "shorthand_property_identifier" else None
            if origin is not None and origin[0] == "own" and is_function(origin[1]):
                found.append(Member(path, line_of(origin[1]), text_of(item), "", "default", 2))
    return found


def is_function(node):
    return node.type in ("function_declaration", "generator_function_declaration") or node.type == "variable_declarator" \
        and field(node, "value") is not None and unwrapped(field(node, "value")).type in script.FUNCTIONS


# ---- where a name stands ----
def places_of_names(names):
    """{name: Counter of the files that have the word}"""
    found, names = collections.defaultdict(collections.Counter), sorted(names)
    for start in range(0, len(names), UNUSED_NAMES_PER_GREP):
        one_of = "|".join(name.replace("$", r"\$") for name in names[start:start + UNUSED_NAMES_PER_GREP])
        _, output, _ = run_process([*PLAIN_GREP, "--untracked", "-w", "-o", "-e", "({})".format(one_of)])
        for row in output.split("\n"):
            path, _, name = row.partition("\0")
            if name and not (PROSE_FILE_PATTERN.search(path) and not PROMPT_PATH_PATTERN.search(path) and not is_offered_by_text(path, name)):
                found[name][path] += 1
    return found


# ---- who holds the object ----
@functools.lru_cache(maxsize=None)
def is_library(folder):
    """Is the package made for other programs? "main" alone says little, npm init writes it into every program: a program has a script that starts it."""
    settings = read_loose_json(posixpath.join(folder, "package.json")) if folder is not None else {}
    scripts = settings.get("scripts") if isinstance(settings.get("scripts"), dict) else {}
    return settings.get("private") is not True and (any(settings.get(key) for key in ("publishConfig", "files", "exports", "module", "types", "typings", "peerDependencies"))
                                                    or bool(settings.get("main")) and not STARTED_FOR_WORK.intersection(scripts))


def names_there(importer, path, name):
    """The names under which a file has what the module exports as this name, or the module as a whole."""
    modules, found = script_modules(), set()
    for local, meant in code_of(importer).names.items():
        if meant[0] == "import":
            home, exported = modules.home_of(importer, *meant[1:])
            if home == path and exported in (name, "default", "*"):
                found.add(local)
    for local, module, is_part in REQUIRED_PATTERN.findall(read_text(importer) or ""):
        if not is_part and modules.resolved(posixpath.dirname(importer), module) == path:
            found.add(local)
    return found


def is_only_read_by_member(path, name):
    """Is every mention of a name in this file name.member, a declaration or an export? Else a caller gets it whole, or a key of the run reads it."""
    pending = [code_of(path).root]
    while pending:
        node = pending.pop()
        if node.type in TYPES_ONLY or node.type in ("import_statement", "export_clause"):
            continue
        pending.extend(node.named_children)
        if node.type not in ("identifier", "shorthand_property_identifier") or text_of(node) != name:
            continue
        place = node.parent
        while place.type in SEEN_THROUGH:
            place = place.parent
        if place.type in ("member_expression", "export_statement"):
            continue
        if place.type == "variable_declarator":
            pattern = field(place, "name")
            if pattern == node or pattern.type == "object_pattern" and not any(kid.type == "rest_pattern" for kid in inner_nodes(pattern)):
                continue
        if place.type == "assignment_expression" and text_of(field(place, "left")) in ("module.exports", "exports.default", "exports." + name):
            continue
        return False
    return True


@functools.lru_cache(maxsize=None)
def is_kept_together(path, holder):
    """Does nobody get the object as a whole?"""
    if holder and not is_only_read_by_member(path, holder):
        return False
    return all(is_only_read_by_member(importer, local) for importer in script_modules().all_importers(path) if importer.endswith(SCRIPT_ENDINGS)
               for local in names_there(importer, path, holder or "default"))


@functools.lru_cache(maxsize=1)
def files_with_a_licence():
    """The scripts with the text of a licence at the head, when most scripts of the project have none: they came with it."""
    _, output, _ = run_process([*PLAIN_GREP, "--untracked", "-l", "-i", "-e", LICENCE_WORDS, "--", *("*" + ending for ending in SCRIPT_ENDINGS)])
    found = {path for path in output.split("\0") if path and re.search(LICENCE_WORDS, (read_text(path) or "")[:LETTERS_OF_HEAD], re.IGNORECASE)}
    return found if len(found) < LICENCES_OF_OTHERS * len(script_modules().files) else set()


@functools.lru_cache(maxsize=1)
def folders_from_elsewhere():
    """Folders below the root that say from which project their code is taken."""
    _, output, _ = run_process(["git", "-c", "core.quotepath=off", "ls-files", "-z", "-co", "--exclude-standard", "--", *UPSTREAM_FILES])
    return {posixpath.dirname(path) for path in output.split("\0") if "/" in path}


@functools.lru_cache(maxsize=None)
def is_not_written_here(path):
    """Code of another project, or the bundle a build has made."""
    return path in files_with_a_licence() or any(is_below(path, folder) for folder in folders_from_elsewhere()) or is_made_by_a_tool((read_text(path) or "").encode())


def is_product_file(path):
    if not is_script_code_file(path) or path.endswith(".d.ts") or is_test_file(path) or any(pattern.search(path) for pattern in (TEST_HELP_PATTERN, ENTRY_PATTERN, KEPT_ON_PURPOSE_PATTERN)):
        return False
    if is_excluded(path) or is_skipped_path(path) or ScriptFiles.leaves_out(path) or DEMO_PROJECT_PATTERN.match(path):
        return False
    head = FIRST_CODE_PATTERN.split((read_text(path) or "")[:LETTERS_OF_HEAD], maxsplit=1)[0]
    return not COPIED_HEAD_PATTERN.search(head) and not is_published_package_export(path) and not is_not_written_here(path)


def lonely_names(paths):
    """{path: names of what may be a method there} that stand in none of these files a second time: read by rows, a tree of every file costs too much."""
    found, words = {}, collections.Counter()
    for path in paths:
        text = read_text(path) or ""
        words.update(NAME_FORM.findall(text))
        listed = {name for part in DEFAULT_LIST_PATTERN.findall(text) for name in NAME_FORM.findall(part)}
        found[path] = [(name, 2 if name in listed else 1) for name in {*METHOD_PATTERN.findall(text), *listed} - TAKES_BY_NAME]
    return {path: lonely for path, names in found.items() if (lonely := {name for name, expected in names if words[name] <= expected})}


def is_in_use(path, holder):
    """Does the program take the object or class at all? If not, the search for unused exports tells of it as a whole."""
    names = {holder} if holder else set()
    if names and re.search(r"(?<![\w$]){0}\s*(?:\?\.|\.(?!\.))|\bnew\s+{0}(?![\w$])".format(re.escape(holder)), read_text(path) or ""):
        return True
    return any(not importer.endswith(SCRIPT_ENDINGS) or names_there(importer, path, holder or "default") for importer in script_modules().all_importers(path)
               if not is_test_file(importer) and not TEST_HELP_PATTERN.search(importer))


def check_script_members(paths, changed_lines_by_file, findings):
    """Methods the branch wrote in these files. The name of each is searched in the whole project, as a word."""
    if is_silent_rule(UNUSED_MEMBER) or missing_packages():
        return
    lonely = lonely_names([path for path in paths if is_product_file(path)])
    places = places_of_names(set().union(*lonely.values()))
    unused, holders = [], collections.defaultdict(set)
    for path, names in lonely.items():
        if any(len(places[name]) == 1 for name in names):
            members = script_members_of(path)
            for member in members:
                holders[path, member.holder].add(member.name)
            unused += [member for member in members if member.name in names and set(places[member.name]) == {path} and places[member.name][path] <= member.own_mentions
                       and member.line in changed_lines_by_file.get(path, ())]
    others = places_of_names({name for member in unused for name in holders[member.file, member.holder]})
    for member in unused:
        names = holders[member.file, member.holder]
        # nobody names a method of it: somebody outside has it
        if any(len(others[name]) > 1 or others[name][member.file] > member.own_mentions for name in names) \
                and is_in_use(member.file, member.holder) and not is_doubted(member, names):
            report_member(member, findings)


def is_other_half(name, other):
    """registerAdapter and removeAdapter, subscribeToBlocks and unsubscribeFromBlocks, an event and its listeners: whoever offers one offers the other."""
    if are_halves(name, other):
        return True
    (verb, *words), (other_verb, *other_words) = ([word.lower() for word in WORDS_PATTERN.findall(one)] or [""] for one in (name, other))
    if ["on", verb, *words] == [other_verb, *other_words] or [verb, *words] == ["on", other_verb, *other_words]:   # toastShow tells those that onToastShow has added
        return True
    return [word for word in words if word not in LINKING_WORDS] == [word for word in other_words if word not in LINKING_WORDS] \
        and (verb in DOING and other_verb in UNDOING or verb in UNDOING and other_verb in DOING)


def is_whole_set(member, names):
    """One of the elements of a page (H1, H2, Table) or of the methods of a protocol: whoever writes them writes all."""
    return member.name.lower() in WHOLE_CLIENT and len(WHOLE_CLIENT.intersection(map(str.lower, names))) > 2 \
        or member.name[:1].isupper() and sum(name[:1].isupper() for name in names) >= LEAST_ELEMENTS


def is_doubted(member, names):
    return any(is_other_half(member.name, other) for other in names if other != member.name) or is_whole_set(member, names) \
        or script_modules().is_offered(member.file) or is_library(script_modules().package_folder(member.file)) \
        or member.form != "class" and not is_kept_together(member.file, member.holder) \
        or is_loaded_by_framework(member.file) or is_read_by_place(member.file) or bool(export_doubt(member.file, member.line, member.name)) \
        or is_one_of_set(member.file, member.name)


def report_member(member, findings):
    message = "nobody calls {}: besides its definition only the export default of its module names it.".format(member.name) if member.form == "default" else \
        "nobody calls the method {} of {}: its name is in no other place of the project (git grep).".format(member.name, member.holder)
    findings.add(CHECK, member.file, member.line, "UNUSED_NEW_CODE", message, "delete it, or call it where the task needs it", sub_rule="unused-script-member")
