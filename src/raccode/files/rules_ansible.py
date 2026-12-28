"""Rules of files/api.py about Ansible: handlers and files a task names against what the repository has.
Python 3.10+, needs PyYAML."""
import difflib
import posixpath
import re

from raccode.files.project import Finding, join

CODE = "ANSIBLE"
JINJA_COMMENT = re.compile(r"\{#.*?#\}", re.DOTALL)
JINJA = re.compile(r"\{\{(.*?)\}\}|\{%(.*?)%\}", re.DOTALL)
JINJA_STRING = re.compile(r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"")
# names a template makes itself: set, for, macro and its parameters, call(...)
JINJA_LOCAL = re.compile(r"\{%-?\+?\s*(?:set|for|macro|call|import|from|with|block)\b(.*?)%\}", re.DOTALL)
JINJA_RAW = re.compile(r"\{%-?\s*raw\s*-?%\}.*?\{%-?\s*endraw\s*-?%\}", re.DOTALL)
# a test or a default at any place of the repository: the name can be missing on purpose
GUARDED = r"\b{name}\b[\w.\[\]'\"]*\s+is\s+(?:not\s+)?(?:un)?defined\b|\b{name}\b[^|}}]*\|\s*(?:default|d)\b"
YAML_COMMENT = re.compile(r"^[ \t]*#.*$", re.MULTILINE)
# ansible-test reads the variables of these roles from integration_config.yml, a file outside the repository:
# https://docs.ansible.com/ansible/latest/dev_guide/testing_integration.html
TEST_TARGET = re.compile(r"(?:^|/)tests/integration/targets/")
# a name that is read: not an attribute, not a function, not a filter or a test, not the name of an argument
READ_NAME = re.compile(r"(?<![\w.])([a-z_][a-z0-9_]*)\b(?!\s*\(|\s*=[^=])")
EXPLAINING_FILES = (".md", ".rst", ".txt", ".adoc", ".py", ".sh", ".rb", ".json", ".toml", ".cfg", ".ini")
EXPRESSION_KEYS = ("when", "until", "changed_when", "failed_when", "that")
DEFINITION = r"(?:^|[\s{{,\"'\-])[\"']?{name}[\"']?\s*[:=](?!=)|(?:register|name|\w+_var):\s*[\"']?{name}\b|(?:set|for|macro|call)\b[^%]*\b{name}\b"
DEFINITION += r"|(?:fail_msg|success_msg|msg|description):[^{{]*\b{name}\b"   # a message tells the user to set it
# a key with a computed part: "{{ service }}_changed": sets every variable with this end
COMPUTED_KEY = re.compile(r"^\s*(?:-\s+)?[\"'](\w*)\{\{.*\}\}(\w*)[\"']\s*:")
COMPUTED_KEY_GREP = r"^[[:space:]]*(-[[:space:]]+)?[\"'][A-Za-z0-9_]*\{\{.*\}\}[A-Za-z0-9_]*[\"'][[:space:]]*:"
# https://docs.ansible.com/ansible/latest/reference_appendices/special_variables.html and the globals of Jinja
# getent_<database> is what the module getent sets
SPECIAL_NAME = re.compile(r"(?:ansible|getent|inventory|group|play|role|omit|hostvars|playbook|environment|item|loop|caller|varargs|kwargs|self|super|vars|true"
                          r"|false|none|and|or|not|in|is|if|else|elif|endif|for|endfor|set|endset|macro|endmacro|recursive|include|import|from|as|with|without"
                          r"|context|block|endblock|extends|filter|endfilter|call|endcall|do|raw|endraw|ignore|missing|lookup|query|q|range|dict|namespace"
                          r"|defined|undefined|now)(?:_\w*)?\Z")
TASK_FILE = re.compile(r"(?:^|/)(?:tasks|handlers)/[\w./-]+\.ya?ml\Z")
ROLE_FILE = re.compile(r"\A(?P<role>(?:.*/)?(?:roles/)?(?P<name>[\w.-]+))/(?:tasks|handlers|templates|defaults|vars|meta)/")
SOURCE_MODULES = {"template": "templates", "copy": "files", "script": "files", "unarchive": "files", "win_template": "templates",
                  "win_copy": "files"}


def rules():
    return (check_handlers, check_sources, check_variables)


def task_files(facts):
    """[(path, document)] of the files with tasks of roles and playbooks."""
    def read():
        found = []
        for path in facts.project.files:
            if path.endswith((".yml", ".yaml")) and is_ansible_path(path):
                documents = facts.project.yaml(path)
                for document in documents or ():
                    if document.is_sequence:
                        found.append((path, document))
        return found
    return facts.once("task_files", read)


def is_ansible_path(path):
    return TASK_FILE.search(path) is not None or not re.search(
        r"(?:^|/)(?:\.github|\.gitlab|docs?|examples?|templates|node_modules|defaults|vars|group_vars|host_vars|meta|files|tests?/(?:unit|fixtures))/", path)


def tasks_of(document):
    """Every task mapping of a file: also inside blocks and plays."""
    waiting = list(document.items)
    while waiting:
        node = waiting.pop(0)
        if not node.is_mapping:
            continue
        yield node
        for key in ("block", "rescue", "always", "tasks", "pre_tasks", "post_tasks", "handlers"):
            inner = node.get(key)
            if inner is not None and inner.is_sequence:
                waiting.extend(inner.items)


# -- handlers ----------------------------------------------------------------------------------------------------------

def handler_names(facts):
    """(names and topics of all handlers of the repository, True when some of them have a variable in the name)."""
    names = set()
    is_open = False
    for path, document in task_files(facts):
        in_folder = "/handlers/" in "/" + path
        for task in tasks_of(document):
            if in_folder:
                sources = [task]
            else:
                inner = task.get("handlers")
                sources = [node for node in inner.items if node.is_mapping] if inner is not None and inner.is_sequence else []
            for node in sources:
                for one in [node, *(item for key in ("block",) if node.get(key) is not None for item in node.get(key).items)]:
                    if not one.is_mapping:
                        continue
                    for key in ("name", "listen"):
                        value = one.get(key)
                        for text in value.strings() if value is not None else ():
                            names.add(text)
                            is_open = is_open or "{{" in text
                    for key, value in one.pairs():
                        if key.text.rpartition(".")[2] not in ("import_tasks", "include_tasks", "include", "include_role", "import_role"):
                            continue
                        text = value.text if value.is_scalar else value.scalar("file")
                        # a handler of a role includes from the folder tasks of the role too
                        places = [path.rpartition("/")[0], (role_folder(path) or path.rpartition("/")[0]) + "/tasks"]
                        read = [names_of_tasks(facts, join(place, text)) for place in places] if text and "{{" not in text else []
                        inner_names = next((found for found in read if found is not None), None)
                        is_open = is_open or inner_names is None
                        names |= inner_names or set()
    return names, is_open


def names_of_tasks(facts, path):
    """The names and topics of the tasks in a file, None when it cannot be read."""
    documents = facts.project.yaml(path) if path and facts.project.is_file(path) else None
    if not documents:
        return None
    return {text for document in documents if document.is_sequence for task in tasks_of(document) for key in ("name", "listen")
            if task.get(key) is not None for text in task.get(key).strings()}


def check_handlers(facts):
    """notify of a name no handler of the repository has: the play stops with an error when the task changes something."""
    files = task_files(facts)
    names, is_open = handler_names(facts)
    if not names or is_open:
        return
    for path, document in files:
        if gets_outside_handlers(facts, path):
            continue
        for task in tasks_of(document):
            value = task.get("notify")
            if value is None:
                continue
            for item in value.items if value.is_sequence else [value]:
                text = item.text
                if not text or "{{" in text or text in names or text.rpartition(" : ")[2] in names:
                    continue
                close = difflib.get_close_matches(text.lower(), [name.lower() for name in names], 1, 0.8)
                hint = f"the nearest one is {next(name for name in names if name.lower() == close[0])}" if close else \
                    "add the handler or name one that exists"
                yield Finding(CODE, "handler-unknown", path, item.line,
                              f"no handler of the repository is named {text}: the play stops when this task changes something", hint)


def named_roles(facts):
    """(path, name) of the roles that plays, tasks and meta/main.yml use."""
    def name_of(node):
        return node.text if node.is_scalar else node.scalar("role") or node.scalar("name") if node.is_mapping else ""
    for path, document in task_files(facts):
        for task in tasks_of(document):
            roles = task.get("roles")
            for node in roles.items if roles is not None and roles.is_sequence else ():
                yield path, name_of(node)
            for key, value in task.pairs():
                if key.text.rpartition(".")[2] in ("include_role", "import_role") and value.is_mapping:
                    yield path, value.scalar("name")
    for path in facts.project.files:
        document = facts.project.yaml_document(path) if re.search(r"/meta/main\.ya?ml\Z", path) else None
        needed = document.get("dependencies") if document is not None else None
        for node in needed.items if needed is not None and needed.is_sequence else ():
            yield path, name_of(node)


def roles_by_file(facts):
    """{path: names of the roles it uses, without the collection}."""
    def read():
        found = {}
        for path, name in named_roles(facts):
            if name:
                found.setdefault(path, set()).add(name.rpartition("/")[2].rpartition(".")[2] if "{{" not in name else name)
        return found
    return facts.once("roles_by_file", read)


def gets_outside_handlers(facts, path):
    """A role that is not in the repository runs in the same play as the task and can bring the handler.

    For a role these are the roles of every play that reaches it, over any number of dependencies and include_role; a name
    with {{ }} can be any role. For a file of tasks no play names, these are all plays.
    """
    used, by_role = roles_by_file(facts), roles_by_role(facts)
    plays = facts.once("roles_of_plays", lambda: {play: reached_roles(by_role, set().union(*(
        used.get(part, ()) for part in files_of_play(facts, play)))) for play in playbooks(facts)})
    folder = role_folder(path)
    name = folder.rpartition("/")[2] if folder is not None else ""
    if path in plays:
        reached = [plays[path]]
    elif name in by_role:
        reached = [names for names in plays.values() if name in names or any("{{" in other for other in names)]
        reached.append(reached_roles(by_role, by_role[name]))
    else:
        reached = plays.values()
    return any(other not in by_role for names in reached for other in names)


def roles_by_role(facts):
    """{name of a role of the repository: names of the roles its files use}."""
    def read():
        found = {role.rpartition("/")[2]: set() for role in roles_of(facts)}
        for path, names in roles_by_file(facts).items():
            folder = role_folder(path)
            if folder is not None and folder.rpartition("/")[2] in found:
                found[folder.rpartition("/")[2]] |= names
        return found
    return facts.once("roles_by_role", read)


def files_of_play(facts, play):
    """The playbook and the task files outside of roles that it names, and the ones they name."""
    loose = [path for path in roles_by_file(facts) if role_folder(path) is None and path not in playbooks(facts)]
    found = [play]
    for path in found:
        text = facts.project.text(path) or ""
        found.extend(other for other in loose if other not in found and posixpath.basename(other) in text)
    return found


def reached_roles(by_role, names):
    """These roles, the roles they use, and so on."""
    waiting = list(names)
    found = set()
    while waiting:
        name = waiting.pop()
        if name not in found:
            found.add(name)
            waiting.extend(by_role.get(name, ()))
    return found


def playbooks(facts):
    """The files with a play, so with hosts:."""
    return facts.once("playbooks", lambda: {path for path, document in task_files(facts) if document.is_sequence and any(
        node.is_mapping and node.get("hosts") is not None for node in document.items)})


# -- files of a task ---------------------------------------------------------------------------------------------------

def role_folder(path):
    match = ROLE_FILE.match(path)
    return match.group("role") if match else None


def playbook_folders(facts):
    return facts.once("playbook_folders", lambda: sorted({path.rpartition("/")[0] for path in playbooks(facts)}))


# the task runs on the machine of the playbook, so its file can be a source of a later task
OWN_MACHINE = re.compile(r"\{\{\s*(?:role_path|playbook_dir|inventory_dir)\b")


def made_by_tasks(facts):
    """Names of the files a task makes on the machine of the playbook: dest of copy, get_url and fetch, -out of a command."""
    return facts.once("made_by_tasks", lambda: {name for _path, document in task_files(facts) for task in tasks_of(document)
                                                for name in names_a_task_makes(task)})


READING_MODULES = frozenset(("stat", "slurp", "find", "assert", "wait_for", "include_vars", "set_fact"))
READING_COMMAND = re.compile(r"\b(?:verify|check|lint|validate|diff|cat|grep|test|head|ls|stat)\b(?![^|;&]*(?:>|\btee\b))")


def names_a_task_makes(task):
    is_local = task.scalar("delegate_to") in ("localhost", "127.0.0.1") or task.scalar("connection") == "local"
    for key, value in task.pairs():
        module = key.text.rpartition(".")[2]
        if value.is_mapping:
            for option in ("dest", "path", "creates", "cmd"):
                text = value.scalar(option)
                if (is_local or module in ("fetch", "local_action") or OWN_MACHINE.search(text)) and not (
                        module in READING_MODULES or option == "cmd" and READING_COMMAND.search(text)):
                    yield from (posixpath.basename(word.rstrip("/")) for word in text.split())
        elif value.is_scalar and (is_local and module in ("command", "shell", "raw", "script") or module == "local_action") \
                and not READING_COMMAND.search(value.text):
            yield from (posixpath.basename(word.rstrip("/;")) for word in value.text.split())


def check_sources(facts):
    """template or copy of a src that no folder Ansible looks into has."""
    project = facts.project
    for path, document in task_files(facts):
        role = role_folder(path)
        for task in tasks_of(document):
            for key, value in task.pairs():
                module = key.text.rpartition(".")[2]
                folder = SOURCE_MODULES.get(module)
                if folder is None or not value.is_mapping or "." in key.text and not key.text.startswith(("ansible.builtin.", "ansible.legacy.", "ansible.windows.")):
                    continue
                source = value.get("src")
                if source is None or not source.is_scalar or value.get("remote_src") is not None or value.get("content") is not None:
                    continue
                text = source.text
                if not text or re.search(r"\{\{|\A[/~]|://|[*]", text):
                    continue
                own = path.rpartition("/")[0]
                bases = [own, join(own, "..")] + ([role] if role else [])
                places = [place for base in bases if base is not None for place in (join(base, folder, text), join(base, text))]
                if not role:
                    places.append(join(folder, text))
                # Ansible also looks next to the playbook that uses the role
                places += [join(base, part, text) for base in playbook_folders(facts) for part in (folder, "")]
                places = [place for place in places if place is not None]
                if any(project.may_exist(place) for place in places) or not places or facts.may_be_made(text) \
                        or posixpath.basename(text) in made_by_tasks(facts):
                    continue
                shown = join(role or own, folder, text) or text
                yield Finding(CODE, "source-missing", path, source.line,
                              f"{module} reads {text}, there is no {shown} in the repository: the task fails when it runs",
                              "name the file that exists")


# -- variables ---------------------------------------------------------------------------------------------------------

def roles_of(facts):
    """The folders that are roles: they have tasks/main."""
    return {match.group(1) for path in facts.project.files for match in [re.match(r"(.+)/tasks/main\.ya?ml\Z", path)] if match}


def blanked(pattern, text):
    """The text with every match replaced by spaces: the lines and the columns stay."""
    return pattern.sub(lambda match: re.sub(r"[^\n]", " ", match.group()), text)


def read_variables(text, is_task_file):
    """{name: line} of the variables the expressions of a file read without a guard."""
    text = blanked(JINJA_RAW, blanked(JINJA_COMMENT, text))
    if is_task_file:
        text = blanked(YAML_COMMENT, text)
    local = {name for match in JINJA_LOCAL.finditer(text) for name in re.findall(r"\w+", match.group(1))}
    pieces = [(match.start(), match.group(1) or match.group(2) or "") for match in JINJA.finditer(text)]
    if is_task_file:
        for match in re.finditer(rf"^[ \t-]*(?:{'|'.join(EXPRESSION_KEYS)}):[ \t]*([^\s|>\[{{\"'].*)$", text, re.MULTILINE):
            pieces.append((match.start(1), match.group(1)))
    found = {}
    for start, expression in pieces:
        clean = blanked(JINJA_STRING, expression)
        for match in READ_NAME.finditer(clean):
            name = match.group(1)
            if name in local or name in found or "_" not in name or SPECIAL_NAME.match(name):
                continue
            if re.search(r"\|\s*\Z|\bis\s+(?:not\s+)?\Z", clean[:match.start()]):
                continue
            found[name] = text.count("\n", 0, start) + clean.count("\n", 0, match.start()) + 1
    for name in list(found):
        # a default or a test anywhere in the file says that the name can be missing on purpose
        if re.search(rf"\b{name}\b[^|}}\n]*\|\s*(?:default|d)\b|\b{name}\b[\w.\[\]'\"]*\s+is\s+(?:not\s+)?(?:un)?defined|['\"]{name}['\"]", text):
            del found[name]
    return found


def check_variables(facts):
    """A variable a role reads that nothing in the repository sets, passes, documents or guards."""
    project = facts.project
    roles = roles_of(facts)
    reads = {}
    for role in sorted(role for role in roles if not TEST_TARGET.search(role)):
        for part in ("tasks", "handlers", "templates"):
            for path in project.under(f"{role}/{part}"):
                text = project.text(path)
                if text and ("{{" in text or "{%" in text or part != "templates"):
                    for name, line in read_variables(text, part != "templates").items():
                        reads.setdefault(name, []).append((path, line))
    if not reads or any(re.search(r"(?:^|/)(?:group_vars|host_vars|vars|defaults)/", path) and re.search(r"(?:^|/)[\w.-]*(?:\.ya?ml)?\Z", path)
                        and (project.text(path) or "").startswith("$ANSIBLE_VAULT") for path in project.files):
        return   # an encrypted file can set any of them
    by_file = {}
    dynamic = has_dynamic_inventory(project)
    for name in set(reads) - named_elsewhere(project, reads):
        path, line = reads[name][0]
        role = next(role for role in roles if path.startswith(role + "/")).rpartition("/")[2]
        if dynamic and not name.startswith(re.sub(r"\W", "_", role)):
            continue   # the inventory plugin can give it; the names of a role start with the role
        by_file.setdefault(path, []).append((line, name))
    for path, found in sorted(by_file.items()):
        found.sort()
        names = ", ".join(name for _line, name in found[:6]) + (f" and {len(found) - 6} more" if len(found) > 6 else "")
        others = [place for _line, name in found for place in reads[name][1:3]]
        yield Finding(CODE, "variable-undefined", path, found[0][0],
                      f"{names}: read without a default, nothing in the repository sets or explains {'it' if len(found) == 1 else 'them'}: "
                      "a host that does not get it from outside stops with an undefined variable", "set it in the defaults of the role, or write the name that exists", others)


def has_dynamic_inventory(project):
    """An inventory plugin or script gives the hosts variables nobody sees in the repository."""
    return bool(project.git("grep", "-lE", "--untracked", "-e", r"^plugin:[[:space:]]*[a-z0-9_.]+[[:space:]]*$", "--", "*.yml", "*.yaml").strip()) or any(
        re.search(r"(?:^|/)(?:inventor(?:y|ies)|hosts)/(?:[\w.-]+/)*[\w.-]+\.py\Z", path) for path in project.files)


def named_elsewhere(project, names):
    """The names some file sets, passes or explains: each place of the repository that is not an expression."""
    found = set()
    ordered = sorted(names)
    for path, line, inside in project.lines_with(ordered):
        if not inside <= found:
            is_told = path.endswith(EXPLAINING_FILES)   # a document or a program: a word there is enough
            found.update(name for name in inside if is_told or re.search(DEFINITION.format(name=name), line)
                         or re.search(GUARDED.format(name=name), line))
    computed = set()
    for row in project.git("grep", "-IhE", "--untracked", "-e", COMPUTED_KEY_GREP, "--", "*.yml", "*.yaml").split("\n"):
        match = COMPUTED_KEY.match(row)
        if match and max(map(len, match.groups())) > 3:
            computed.add(match.groups())
    found.update(name for name in ordered for start, end in computed if name.startswith(start) and name.endswith(end))
    return found
