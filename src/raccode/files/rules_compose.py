"""Rules of files/api.py about compose files: names, ports, paths and variables against the other files of the project.
Python 3.10+, needs PyYAML."""
import difflib
import posixpath
import re

from raccode.files.facts import COMPOSE_VARIABLE, expand_compose
from raccode.files.made import DOCUMENTS, is_told_in_documents
from raccode.files.ports import (
    IMAGE_VARIABLES, ONE_PORT_IMAGES, SERVER_PORT_NAMES, WAITING_SERVICES, full_name, image_name, image_ports, is_official,
    listening_port,
)
from raccode.files.project import Finding, join
from raccode.files.shell import read_shell

CODE = "COMPOSE"
HOST_VARIABLE = re.compile(r"(?:_|\A)(?:HOST|HOSTNAME|HOST_NAME|SERVER|ADDR|ADDRESS)\Z")
SERVICE_URL = re.compile(r"\A(?:https?|wss?|rediss?|(?:postgres(?:ql)?|postgis|mysql|mariadb)(?:\+\w+)?|(?:py)?amqps?|mongodb"
                         r"|grpcs?|tcp|nats|smtps?|ldaps?|elasticsearch|clickhouse|memcached?)://(?:[^@/\s]*@)?([A-Za-z][A-Za-z0-9_-]*)(?::(\d+))?(?:[/?#,]|\Z)")
SINGLE_NAME = re.compile(r"\A([a-z][a-z0-9_-]*)(?::(\d+))?\Z")
NOT_A_HOST = frozenset(("localhost", "true", "false", "none", "null", "smtp", "changeme", "example", "host", "hostname",
                        "yes", "no", "on", "off", "default", "production", "development", "local", "docker"))
WAITS = re.compile(r"wait|until\b|pg_isready|mysqladmin|dockerize|\bnc\b|netcat|/dev/tcp|retry|sleep|while\b|healthcheck",
                   re.IGNORECASE)
NAME_KINDS = (("networks", "network"), ("volumes", "volume"), ("secrets", "secret"), ("configs", "config"))


def rules():
    return (check_undefined_names, check_mounted_files, check_health_conditions, check_published_ports,
            check_service_hosts, check_probe_without_fail, check_image_variables,
            check_required_variables, check_proxy_targets)


def merged_services(facts, service):
    """The parts of this service in all compose files of the repository: an override completes the base file."""
    return [service, *facts.other_parts(service)]


def merged_value(facts, service, key):
    """The value node of a key of the service, from its own file first."""
    own = service.node.get(key)
    if own is not None:
        return own
    parts = sorted(merged_services(facts, service), key=lambda one: one.folder != service.folder)
    return next((part.node.get(key) for part in parts if part.node.get(key) is not None), None)


def dependency_names(service):
    """[(name, condition, line)] of depends_on, both forms."""
    node = service.node.get("depends_on")
    if node is None:
        return []
    if node.is_mapping:   # required: false, compose starts without the other service
        return [(key.text, value.scalar("condition"), key.line) for key, value in node.pairs()
                if not (value.get("required") is not None and value.get("required").is_false)]
    return [(item.text, "", item.line) for item in node.items if item.is_scalar]


def has_outside_parts(facts, path):
    """The file takes services from somewhere else: include, extends."""
    document = facts.project.yaml_document(path)
    if document.get("include") is not None:
        return True
    return any(service.path == path and service.node.get("extends") is not None for service in facts.services())


# -- names -------------------------------------------------------------------------------------------------------------

def check_undefined_names(facts):
    """A service, volume, network, secret or config a service uses and no compose file of the project defines."""
    defined = {kind: set() for kind, _word in NAME_KINDS}
    for path in facts.project.of_kind("compose"):
        document = facts.project.yaml_document(path)
        for kind, _word in NAME_KINDS:
            node = document.get(kind)
            defined[kind].update(node.keys() if node is not None else ())
    services = {service.name for service in facts.services()}
    for service in facts.services():
        if has_outside_parts(facts, service.path) or re.search(r"overrid", service.path, re.IGNORECASE):
            continue   # an override completes a base file, that one can be made from a template
        for name, _condition, line in dependency_names(service):
            if name not in services and "$" not in name:
                yield Finding(CODE, "name-undefined", service.path, line,
                              f"{service.name} depends on the service {name}, no compose file defines it",
                              "name a service that exists")
        for kind, word in NAME_KINDS:
            for name, line in used_names(service, kind):
                if name not in defined[kind] and name != "default":
                    yield Finding(CODE, "name-undefined", service.path, line,
                                  f"{service.name} uses the {word} {name}, no compose file defines it",
                                  f"add it to {kind}: at the top level")


def used_names(service, kind):
    node = service.node.get(kind)
    found = []
    if node is None:
        return found
    for key, _value in node.pairs():
        found.append((key.text, key.line))
    for item in node.items:
        if item.is_mapping:
            if kind == "volumes" and item.scalar("type") != "volume":
                continue
            text = item.scalar("source")
        elif kind == "volumes":
            is_drive = re.match(r"[A-Za-z]:[\\/]", item.text)   # C:/data:/data is a folder of Windows
            text = item.text.split(":")[0] if ":" in item.text and not is_drive else ""
        else:
            text = item.text
        if text and re.fullmatch(r"[A-Za-z0-9][\w.-]*", text):
            found.append((text, item.line))
    return found


# -- files on the host -------------------------------------------------------------------------------------------------

DATA_FOLDER = re.compile(r"\.(?:d|data|dir|db|storage|volume)\Z", re.IGNORECASE)
EXAMPLE_WORDS = frozenset(("example", "examples", "sample", "template", "tmpl", "tpl", "dist", "default", "defaults", "txt"))


def is_near(path, wanted):
    """Both files lie in one folder, or in a folder and one above it. Only a name like .env needs this, every service has one."""
    folders = sorted((path.rpartition("/")[0], (wanted or "").rpartition("/")[0]), key=len)
    return not folders[0] or (folders[1] + "/").startswith(folders[0] + "/") \
        or re.search(r"example|sample|template", path.rpartition("/")[0], re.IGNORECASE) is not None


def has_example(project, name, wanted):
    """env.example for .env, web.example.env for web.env: the same words without the one that says it is an example."""
    words = set(re.split(r"[._-]+", name)) - {""}
    for path in project.files:
        if "env" in path and (words != {"env"} or is_near(path, wanted)):
            other = set(re.split(r"[._-]+", posixpath.basename(path).lower())) - {""}
            if other & EXAMPLE_WORDS and other - EXAMPLE_WORDS == words:
                return True
    return False


def check_mounted_files(facts):
    """A file mounted from the repository that does not exist: Docker makes an empty folder with its name."""
    project = facts.project
    for service in facts.services():
        node = service.node.get("volumes")
        for item in node.items if node is not None else ():
            source = item.scalar("source") if item.is_mapping else item.text.split(":")[0] if ":" in item.text else ""
            source = expand_compose(source) or ""
            if not source.startswith(("./", "../")) or not re.search(r"\.[A-Za-z][A-Za-z0-9]{0,9}\Z", source):
                continue
            target = (item.scalar("target") if item.is_mapping else expand_compose(item.text) or "").removeprefix(source + ":").split(":")[0]
            if DATA_FOLDER.search(source) and "." not in posixpath.basename(target):
                continue   # ./postgres.data:/var/lib/postgresql/data, Docker makes the folder and that is right
            if missing_everywhere(facts, service.folder, source) and not is_told_in_documents(facts, source):
                create = item.path("bind", "create_host_path") if item.is_mapping else None
                effect = "compose stops with an error" if create is not None and create.is_false else \
                    "Docker makes an empty folder in its place"
                yield Finding(CODE, "mount-missing", service.path, item.line,
                              f"{source} is mounted into {service.name}, the repository has no such file: {effect}",
                              "name the file that exists, or add it")
        node = service.node.get("env_file")
        entries = node.items if node is not None and node.is_sequence else [node] if node is not None else []
        for item in entries:
            if item.is_mapping and item.get("required") is not None and item.get("required").is_false:
                continue
            written = expand_compose(item.scalar("path") if item.is_mapping else item.text) or ""
            if not written or written.startswith(("/", "~")) or not missing_everywhere(facts, service.folder, written):
                continue
            name = posixpath.basename(written)
            wanted = join(service.folder, written)
            if any((name in posixpath.basename(path) or posixpath.basename(path) in name) and (name != ".env" or is_near(path, wanted))
                   for path in project.of_kind("env")) or has_example(project, name, wanted):
                continue   # an example of it is there to be copied
            if project.git("grep", "-lwF", "--untracked", "-e", name, "--", *DOCUMENTS).strip():
                continue   # a document explains it
            yield Finding(CODE, "env-file-missing", service.path, item.line,
                          f"env_file {written} of {service.name} is not in the repository and nothing says how to make it: "
                          "compose stops at the start", "add an example of the file, or remove the entry")


def missing_everywhere(facts, folder, written):
    """No folder a compose file may count from has the path, git does not ignore it and no script makes it."""
    project = facts.project
    paths = [join(base, written) for base in facts.parent_folders(folder)]
    if not any(paths) or None in paths[:1]:
        return False
    return not any(project.may_exist(path) for path in paths if path) and not facts.may_be_made(written)


# -- the start order ---------------------------------------------------------------------------------------------------

def image_of(facts, service):
    """The image the service runs, or the one its Dockerfile starts from; "" when it is not known."""
    node = merged_value(facts, service, "image")
    build = next((b for b in facts.builds() if b.source == "compose" and b.path == service.path
                  and service.node.get("build") is not None and b.line == service.node.get("build").line), None)
    if build is not None:
        dockerfile = facts.project.dockerfile(build.dockerfile) if facts.project.is_file(build.dockerfile or "") else None
        if dockerfile is None:
            return ""
        stage = dockerfile.stage(build.target) if build.target else dockerfile.stages[-1]
        return dockerfile.base_image(stage)[0] if stage is not None else ""
    return (expand_compose(node.text) or "") if node is not None and node.is_scalar else ""


def built_stage(facts, service):
    """(path, Dockerfile, stage) the service is built from, None without a build that is known."""
    node = service.node.get("build")
    for build in facts.builds() if node is not None else ():
        if build.source == "compose" and build.path == service.path and build.line == node.line:
            dockerfile = facts.project.dockerfile(build.dockerfile) if facts.project.is_file(build.dockerfile or "") else None
            if dockerfile is None:
                return None
            stage = dockerfile.stage(build.target) if build.target else dockerfile.stages[-1]
            return (build.dockerfile, dockerfile, stage) if stage is not None else None
    return None


def are_used_together(service, other):
    """compose.yml and deploy/compose.prod.yml, both with an image: -f can give both, or the second one alone."""
    folders = sorted((service.folder, other.folder), key=len)
    return other.name == service.name and other.path != service.path and other.folder != service.folder and (
        not folders[0] or folders[1].startswith(folders[0] + "/"))


def possible_parts(facts, service):
    """The service in every file that can be given with this one: what one of them has is not missing for sure."""
    return [*merged_services(facts, service), *(other for other in facts.services() if are_used_together(service, other))]


def check_health_conditions(facts):
    """depends_on waits only for the start of a database, or waits for a health check that does not exist."""
    by_name = {}
    for service in facts.services():
        by_name.setdefault(service.name, []).append(service)
    for service in facts.services():
        if "/.devcontainer/" in "/" + service.path:
            continue   # the container waits for the developer, nothing starts by itself
        for name, condition, line in dependency_names(service):
            parts = [part for part in by_name.get(name, ()) if part.folder == service.folder] or by_name.get(name, ())
            if not parts:
                continue
            target = next((part for part in parts if part.path == service.path), parts[0])
            has_check = any(part.node.get("healthcheck") is not None for one in parts for part in possible_parts(facts, one))
            if condition == "service_healthy":
                if not has_check and not any(part.node.get("extends") is not None for part in parts):
                    yield from missing_check(facts, service, target, name, line)
                continue
            if condition or not has_known_wait(facts, target):
                continue
            if waits_itself(facts, service) or any(part.node.get("restart") is not None for part in possible_parts(facts, service)):
                continue
            policy = merged_value(facts, service, "deploy")
            if policy is not None and policy.get("restart_policy") is not None:
                continue
            yield Finding(CODE, "starts-too-early", service.path, line,
                          f"{service.name} runs its migrations as soon as the container {name} exists, not when "
                          f"{image_name(image_of(facts, target))} accepts connections; {service.name} has no restart and does "
                          "not wait", f"add a healthcheck to {name} and condition: service_healthy here",
                          [(target.path, target.line)])


def missing_check(facts, service, target, name, line):
    built = built_stage(facts, target)
    if built is not None:
        path, dockerfile, stage = built
        if any(part.of("HEALTHCHECK") for part in dockerfile.chain(stage)):
            return
        if not is_official(dockerfile.base_image(stage)[0]):
            return
        related = [(path, stage.line)]
    else:
        image = image_of(facts, target)
        if not image or not is_official(image):
            return
        related = [(target.path, target.line)]
    yield Finding(CODE, "healthcheck-missing", service.path, line,
                  f"{service.name} waits until {name} is healthy, {name} has no healthcheck: compose stops with an error",
                  f"add a healthcheck to {name}", related)


def has_known_wait(facts, target):
    """The service is a database or a broker that needs seconds before it accepts connections."""
    return image_name(image_of(facts, target)) in WAITING_SERVICES


# these need the database at once and stop without it; what another program does at its start is not known
NEEDS_DATABASE = re.compile(r"manage\.py migrate\b|\balembic upgrade\b|\bflask db upgrade\b|\bprisma (?:migrate deploy|db push)\b"
                            r"|\brails db:(?:migrate|prepare)\b|\bknex migrate:latest\b|\btypeorm migration:run\b")


def waits_itself(facts, service):
    """The start waits or tries again, or nothing says that it needs the database at once."""
    texts = []
    for key in ("command", "entrypoint"):
        node = merged_value(facts, service, key)
        if node is not None:
            texts.append(" ".join(node.strings()))
    built = built_stage(facts, service)
    image_node = merged_value(facts, service, "image")
    if built is None and (image_node is not None or service.node.get("build") is not None):
        return True   # an outside image: how it starts is not known
    if built is not None:
        _path, dockerfile, stage = built
        for part in dockerfile.chain(stage):
            texts.extend(" ".join(i.arguments or [i.text]) for i in part.of("ENTRYPOINT", "CMD"))
    names = {posixpath.basename(word) for text in texts for word in re.split(r"[\s;&|]+", text) if word}
    for path in facts.project.of_kind("shell"):
        if posixpath.basename(path) in names:
            texts.append(facts.project.text(path) or "")
    for path in facts.project.files:   # an entrypoint without an extension
        name = posixpath.basename(path)
        if name in names and "." not in name and re.search(r"entry|start|run|boot|wait", name):
            texts.append(facts.project.text(path) or "")
    return any(WAITS.search(text) for text in texts) or not any(NEEDS_DATABASE.search(text) for text in texts)


# -- ports -------------------------------------------------------------------------------------------------------------

def port_pairs(service):
    """[(port of the container, line, text)] of ports:, single tcp ports only."""
    node = service.node.get("ports")
    found = []
    for item in node.items if node is not None else ():
        if item.is_mapping:
            text = expand_compose(item.scalar("target")) or ""
        else:
            text = expand_compose(item.text) or ""
            if text.endswith("/udp"):
                continue
            text = text.removesuffix("/tcp").rpartition(":")[2]
        if text.isdigit():
            found.append((int(text), item.line, item.text if item.is_scalar else text))
    return found


def is_other_host(facts, clients, target):
    """For these services the name of the target leads somewhere else than to its container."""
    for client in clients:
        for part in merged_services(facts, client):
            hosts, links = part.node.get("extra_hosts"), [part.node.get(key) for key in ("links", "external_links")]
            if part.node.get("network_mode") is not None or hosts is not None and any(
                    re.split(r"[:=]", name)[0] == target.name for name in hosts.strings() or hosts.keys()):
                return True
            for link in (text for node in links if node is not None for text in node.strings()):
                source, _colon, alias = link.partition(":")
                if (alias or source) == target.name and source != target.name:
                    return True   # pgbouncer:db
    for other in facts.services():
        if other.folder != target.folder or other.name == target.name:
            continue
        networks = other.node.get("networks")
        aliases = [network.get("aliases") for _name, network in networks.pairs()] if networks is not None and networks.is_mapping else []
        if target.name in [expand_compose(other.node.scalar(key)) for key in ("hostname", "container_name")] or any(
                target.name in node.strings() for node in aliases if node is not None):
            return True
    return False


def refused_port(facts, clients, service, port):
    """(reason, port to use, related place) when the service does not listen on the port the clients connect to, else None."""
    ports, reason, related = listening_ports(facts, service)
    if not ports or port in ports or is_other_host(facts, clients, service):
        return None
    return reason, ports[0], related


def listening_ports(facts, service):
    """(ports, what says it, related place) the container of the service listens on; ((), "", None) when unknown."""
    if service.node.get("network_mode") is not None or any(
            other.node.scalar("network_mode") == f"service:{service.name}" for other in facts.services()
            if other.folder == service.folder or not other.is_whole()):
        return (), "", None   # another container listens in the same network
    command = merged_value(facts, service, "command")
    entrypoint = merged_value(facts, service, "entrypoint")
    words, line = service.command_words("command")
    if service.node.get("command") is None and command is not None:
        return (), "", None
    if entrypoint is not None:
        return (), "", None
    if words:
        port = port_of_words(words)
        if port is not None:
            return (port,), f"its command listens on {port}", (service.path, line)
        if service.node.get("build") is not None:
            return (), "", None
    built = built_stage(facts, service)
    if built is not None and not words:
        path, dockerfile, stage = built
        instructions = [i for part in reversed(dockerfile.chain(stage)) for i in part.of("ENTRYPOINT", "CMD")]
        if any(i.name == "ENTRYPOINT" for i in instructions) or not instructions:
            return (), "", None
        words = instructions[-1].arguments
        if words is None:
            script = instructions[-1].script()
            words = script.commands[-1].texts() if script is not None and script.commands else []
        port = port_of_words(words)
        if port is None:
            return (), "", None
        return (port,), f"the CMD of {path} listens on {port}", (path, instructions[-1].line)
    if service.node.get("build") is not None or merged_value(facts, service, "configs") is not None:
        return (), "", None
    image = image_of(facts, service)
    parts = merged_services(facts, service)
    volumes = [part.node.get("volumes") for part in parts if part.node.get("volumes") is not None]
    mounts = [node.text for one in volumes for node in one.walk() if node.is_scalar]
    names = {name for part in parts for name in part.environment()}
    if any(part.node.get("env_file") is not None for part in parts):
        texts = [facts.project.text(path) or "" for path in facts.project.of_kind("env")]
        names |= {name for name in SERVER_PORT_NAMES if any(re.search(rf"^\s*(?:export\s+)?{name}=", text, re.MULTILINE) for text in texts)}
    ports = image_ports(image, words, names, mounts)
    return (ports, f"{image_name(image)} listens on {ports[0]}", (service.path, service.line)) if ports else ((), "", None)


# commands before a server that do not listen themselves
PREPARATIONS = frozenset(("cd", "export", "echo", "sleep", "set", "mkdir", "chown", "chmod", "alembic", "exec", "wait-for-it.sh", "wait-for"))


def port_of_words(words):
    """The port of a command, also of sh -c "a && server"."""
    if len(words) >= 3 and posixpath.basename(words[0]) in ("sh", "bash") and words[1].startswith("-") and "c" in words[1]:
        ports = set()
        for command in read_shell(words[2]).commands:
            texts = command.texts()
            port = listening_port(texts)
            if port is not None:
                ports.add(port)
            elif texts and posixpath.basename(texts[0]) not in PREPARATIONS and not re.search(
                    r"manage\.py (?:migrate|collectstatic|compilemessages|check)\b", " ".join(texts[:4])):
                return None   # another program, it can listen too
        return ports.pop() if len(ports) == 1 else None
    return listening_port(words)


def check_published_ports(facts):
    """ports: maps a container port nothing listens on."""
    for service in facts.services():
        pairs = port_pairs(service)
        if not pairs:
            continue
        ports, reason, related = listening_ports(facts, service)
        dead = [pair for pair in pairs if pair[0] not in ports]
        is_one = image_of(facts, service) and full_name(image_of(facts, service)) in ONE_PORT_IMAGES
        if not ports or not dead or len(dead) < len(pairs) and not is_one:
            continue
        port, line, text = dead[0]
        if any(port in (listening_ports(facts, other)[0] or (port,)) for other in facts.services() if are_used_together(service, other)):
            continue   # the command of the other file can listen there
        yield Finding(CODE, "port-not-listened", service.path, line,
                      f"{service.name} publishes the container port {port} ({text}), {reason}: the published port answers "
                      "nothing", f"map to {ports[0]}", [related])


# -- hosts -------------------------------------------------------------------------------------------------------------

def known_hosts(facts, paths):
    """Names another container can use as a host in these compose files."""
    found = set()
    for service in facts.services():
        if service.path not in paths:
            continue
        found.add(service.name)
        for key in ("container_name", "hostname"):
            found.add(expand_compose(service.node.scalar(key)) or "")
        for key in ("extra_hosts", "links", "external_links"):
            node = service.node.get(key)
            for name in (node.strings() or node.keys()) if node is not None else ():
                found.update(re.split(r"[:=]", name))
        networks = service.node.get("networks")
        for _name, network in networks.pairs() if networks is not None else ():
            aliases = network.get("aliases")
            found.update(aliases.strings() if aliases is not None else ())
    return found


def port_of_pair(service, name, line):
    """(name, port, line) of DB_PORT next to DB_HOST in the same environment; the port is None without one.

    Only with a prefix: a bare PORT next to HOST is the port the program itself listens on.
    """
    other = HOST_VARIABLE.sub(lambda match: "_PORT" if match.start() else match.group(), name)
    value, port_line = service.environment().get(other, ("", line))
    text = expand_compose(value) if value else ""
    return (other, text, port_line) if other != name and text and text.isdigit() else (name, None, line)


def check_service_hosts(facts):
    """A variable names a host that is no service of the project, or a port the service does not listen on."""
    all_paths = set(facts.project.of_kind("compose"))
    hosts = known_hosts(facts, all_paths)
    for service in facts.services():
        document = facts.project.yaml_document(service.path)
        networks = document.get("networks")
        if has_outside_parts(facts, service.path) or any(
                value.get("external") is not None for _key, value in (networks.pairs() if networks is not None else ())):
            continue
        neighbours = [other for other in facts.services() if other.path == service.path]
        if len(neighbours) < 2 or service.node.scalar("network_mode"):
            continue
        for name, (value, line) in service.environment().items():
            text = expand_compose(value) if value else None
            if not text:
                continue
            match = SERVICE_URL.match(text) or (SINGLE_NAME.match(text) if HOST_VARIABLE.search(name) else None)
            if not match or match.group(1).lower() in NOT_A_HOST:
                continue
            host, port = match.group(1), match.group(2)
            if host not in hosts:
                if re.fullmatch(rf".+[-_](?:{'|'.join(re.escape(other.name) for other in neighbours)})[-_]\d+", host):
                    continue   # shop-db-1: the name compose gives to the container
                if HOST_VARIABLE.search(name) and "://" not in text and not re.search(
                        r"(?:DB|DATABASE|POSTGRES\w*|PG|MYSQL|REDIS|RABBIT\w*|BROKER|CACHE|MONGO\w*|ELASTIC\w*|SMTP|MAIL|EMAIL|API"
                        r"|CELERY|QUEUE|S3|MINIO|KAFKA|SEARCH)", name):
                    continue
                yield Finding(CODE, "host-not-a-service", service.path, line,
                              f"{name} of {service.name} points to the host {host}, no compose service has this name",
                              "use the name of a service: " + ", ".join(sorted({n.name for n in neighbours})[:8]))
                continue
            target = next((other for other in neighbours if other.name == host), None)
            is_pair = port is None
            if is_pair:
                name, port, line = port_of_pair(service, name, line)
            if port is None or target is None:
                continue
            refused = refused_port(facts, [service], target, int(port))
            if refused is not None:
                reason, right, related = refused
                yield Finding(CODE, "service-port-differs", service.path, line,
                              f"{name} of {service.name} connects to {host}:{port}, {reason}; a host port of ports: is not "
                              "seen inside the network", f"use {right}" if is_pair else f"use {host}:{right}", [related])


PASS_DIRECTIVES = frozenset(("proxy_pass", "uwsgi_pass", "fastcgi_pass", "grpc_pass", "scgi_pass"))
PROXY_TARGET = re.compile(r"\A(?:(?:https?|grpcs?|uwsgi|fastcgi)://)?([A-Za-z][A-Za-z0-9_-]*)(?::(\d+))?(?:/.*)?\Z")


def nginx_users(facts):
    """{path of an nginx config: services that mount it or copy it into their image}."""
    configs = set(facts.project.of_kind("nginx"))
    found = {}
    for service in facts.services():
        node = service.node.get("volumes")
        for item in node.items if node is not None and node.is_sequence else ():
            source = item.scalar("source") if item.is_mapping else (expand_compose(item.text) or "").partition(":")[0]
            for base in facts.parent_folders(service.folder) if source.startswith(".") else ():
                path = join(base, source)
                for config in configs if path is not None else ():
                    if config == path or path and config.startswith(path + "/"):
                        found.setdefault(config, set()).add(service)
        built = built_stage(facts, service)
        contexts = {build.context for build in facts.builds_of(built[0]) if build.context is not None} if built is not None else ()
        for instruction in built[1].instructions if built is not None else ():
            if instruction.name in ("COPY", "ADD") and not instruction.flag("from"):
                words = [text for _line, text, _raw in instruction.words()][:-1]
                sources = [join(context, re.sub(r"\A/+", "", word)) for context in contexts for word in words]
                for config in configs:
                    if any(source and (config == source or config.startswith(source + "/")) for source in sources):
                        found.setdefault(config, set()).add(service)
    return found


def check_proxy_targets(facts):
    """proxy_pass or upstream of an nginx config that a compose service runs: a host that is no service, another port."""
    # nginx reads all its files as one text: an upstream of one file is known in the others
    all_upstreams = {one.arguments[0] for path in facts.project.of_kind("nginx") for top in facts.project.nginx(path) or ()
                     for one in top.walk() if one.name == "upstream" and one.arguments}
    for path, users in sorted(nginx_users(facts).items()):
        compose_paths = {service.path for service in users}
        directives = facts.project.nginx(path)
        if directives is None or any(has_outside_parts(facts, one) for one in compose_paths):
            continue
        every = [one for top in directives for one in top.walk()]
        hosts = known_hosts(facts, set(facts.project.of_kind("compose")))
        services = [service for service in facts.services() if service.path in compose_paths]
        for one in every:
            is_server = one.name == "server" and one.parent is not None and one.parent.name == "upstream"
            if not one.arguments or not (is_server or one.name in PASS_DIRECTIVES):
                continue
            match = PROXY_TARGET.match(one.arguments[0])
            if not match or match.group(1) in all_upstreams or match.group(1).lower() in NOT_A_HOST | {"unix"}:
                continue
            host, port = match.groups()
            if host not in hosts:
                yield Finding(CODE, "proxy-target-unknown", path, one.line,
                              f"{one.name} sends to the host {host}, no compose service has this name: nginx does not start",
                              "use the name of a service: " + ", ".join(sorted({service.name for service in services})[:8]),
                              [(compose, 1) for compose in sorted(compose_paths)])
                continue
            target = next((service for service in services if service.name == host), None)
            refused = refused_port(facts, users, target, int(port)) if target is not None and port else None
            if refused is not None:
                reason, right, related = refused
                yield Finding(CODE, "proxy-port-differs", path, one.line,
                              f"{one.name} sends to {host}:{port}, {reason}", f"use {host}:{right}", [related])


# -- probes ------------------------------------------------------------------------------------------------------------

def check_probe_without_fail(facts):
    """A health check with curl and without --fail: HTTP 500 gives exit code 0, a broken service is healthy."""
    for service in facts.services():
        node = service.node.path("healthcheck", "test")
        if node is None:
            continue
        words = node.strings() if node.is_sequence else []
        text = " ".join(words[1:]) if words[:1] == ["CMD-SHELL"] else node.text if node.is_scalar else ""
        commands = [words[1:]] if words[:1] == ["CMD"] else [c.texts() for c in checked_commands(text, node.line)]
        yield from probe_findings(service.path, node.line, commands, text)
    for path in facts.project.of_kind("dockerfile"):
        dockerfile = facts.project.dockerfile(path)
        for instruction in dockerfile.instructions if dockerfile is not None else ():
            if instruction.name != "HEALTHCHECK":
                continue
            text = re.sub(r"\ACMD\s+", "", instruction.text)
            commands = ([instruction.arguments] if instruction.arguments is not None
                        else [c.texts() for c in checked_commands(text, instruction.line)])
            yield from probe_findings(path, instruction.line, commands, text)


def checked_commands(text, line):
    """The commands whose status is the status of the check: not those before a pipe."""
    script = read_shell(text, line)
    return [command for command in script.commands if command.after not in ("|", "|&") and not command.blocks]


def probe_findings(path, line, commands, text):
    for texts in commands:
        if len(texts) >= 3 and posixpath.basename(texts[0]) in ("sh", "bash") and texts[1] == "-c":
            inner = checked_commands(texts[2], line)
            if len(inner) > 1 and re.search(r"\b(?:grep|jq|test|awk)\b|\[", texts[2]):
                continue   # the body of the answer is checked
            yield from probe_findings(path, line, [c.texts() for c in inner], texts[2])
            continue
        if re.search(r"(?:\||&&)\s*(?:!\s*)?(?:e?grep|jq|test|awk|\[)", text):
            continue
        if not texts or posixpath.basename(texts[0]) != "curl":
            continue
        options = [word for word in texts[1:] if word.startswith("-")]
        if any(re.fullmatch(r"-[a-zA-Z]*f[a-zA-Z]*|--fail(?:-with-body|-early)?", word) for word in options):
            continue
        address = next((word for word in texts[1:] if re.match(r"(?:https?://)?[\w.${}:-]+(?:/|\Z)", word)
                        and not word.startswith("-")), "")
        if any(word in ("-w", "--write-out") for word in options) or not re.match(r"https?://|[\w.-]+[:/]", address):
            continue
        yield Finding(CODE, "probe-without-fail", path, line,
                      "the health check runs curl without --fail: an answer 500 gives exit code 0, the broken service is "
                      "reported healthy", "add -f to curl")
        return


# -- variables ---------------------------------------------------------------------------------------------------------

def is_read_elsewhere(facts, name):
    """A script or a program of the repository knows the variable: a start script mounted into the image can read it."""
    own = set(facts.project.of_kind("compose")) | set(facts.project.of_kind("env"))
    return any(path not in own for path in facts.project.git("grep", "-lwF", "--untracked", "-e", name).splitlines())


def check_image_variables(facts):
    """A misspelled variable of an official image: the image does not read it."""
    for service in facts.services():
        image = image_of(facts, service)
        name = image_name(image)
        if name not in IMAGE_VARIABLES or not is_official(image) or service.node.get("build") is not None:
            continue
        prefix, known = IMAGE_VARIABLES[name]
        full = {prefix + word for word in known} | {prefix + word + "_FILE" for word in known}
        for variable, (_value, line) in service.environment().items():
            if variable in full:
                continue
            close = difflib.get_close_matches(variable, full, 1, 0.88)
            if close and close[0] not in service.environment() and not is_read_elsewhere(facts, variable):
                yield Finding(CODE, "image-variable-unknown", service.path, line,
                              f"the image {name} does not read {variable}, it knows {close[0]}", f"rename it to {close[0]}")


# -- variables the user must set ---------------------------------------------------------------------------------------

# variables the shell, compose or git bash sets itself
AMBIENT_VARIABLES = frozenset(("HOME", "USER", "PWD", "UID", "GID", "PATH", "HOSTNAME", "SHELL", "DISPLAY", "LANG", "TERM", "TMPDIR",
                               "SSH_AUTH_SOCK", "XDG_RUNTIME_DIR", "XAUTHORITY", "WAYLAND_DISPLAY", "LOGNAME"))


def required_variables(facts, path):
    """{name: line} of the variables of a compose file that have no default at any place of the file."""
    found = {}
    optional = set()
    document = facts.project.yaml_document(path)
    values = [one for one in document.walk() if one.is_scalar and one.text] if document is not None else []
    for number, line in [place for one in values for place in one.text_lines or [(one.line, one.text)]]:
        for match in COMPOSE_VARIABLE.finditer(line):
            name = match.group(1) or match.group(2)
            if not name:
                continue
            if (match.group(3) or "").lstrip(":")[:1] in ("-", "+", "?"):   # ? stops with a message
                optional.add(name)
            else:
                found.setdefault(name, number)
    return {name: line for name, line in found.items() if name not in optional and name not in AMBIENT_VARIABLES
            and not name.startswith("COMPOSE_")}


def check_required_variables(facts):
    """${NAME} without a default that no other file of the repository sets or explains."""
    project = facts.project
    waiting = {}
    for path in project.of_kind("compose"):
        for name, line in required_variables(facts, path).items():
            waiting.setdefault(name, []).append((path, line))
    if not waiting:
        return
    named = names_set_or_told(project, sorted(waiting), set(project.of_kind("compose")))
    by_file = {}
    for name, places in waiting.items():
        path, line = places[0]
        if name not in named:
            by_file.setdefault(path, []).append((line, name))
    for path, missing in sorted(by_file.items()):
        missing.sort()
        names = ", ".join(name for _line, name in missing[:6])
        what = "it: an install without it gets" if len(missing) == 1 else "them: an install without them gets"
        yield Finding(CODE, "variable-not-documented", path, missing[0][0],
                      f"{names}: no default here, nothing in the repository sets or explains {what} an empty value",
                      "add it to the example .env or give it a default")


def names_set_or_told(project, names, compose_files):
    """The names some other file of the repository has: a script or CI sets it, a document explains it."""
    found = set()
    for path, line, inside in project.lines_with(names):
        if path not in compose_files:
            found.update(inside)
        else:   # environment: NAME: value in another service does not set the variable of compose itself
            found.update(name for name in inside if line.lstrip().startswith("#"))
    return found
