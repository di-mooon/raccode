"""Rules of files/api.py about dependencies and versions: manifest against lock file, image, CI and code.
Python 3.10+, needs PyYAML."""
import re

from raccode.files import versions
from raccode.files.docker import expand, ignore_pattern
from raccode.files.facts import expand_compose
from raccode.files.manifests import parse_requirement
from raccode.files.ports import image_name
from raccode.files.project import SKIPPED_PATH, Finding, join
from raccode.files.rules_docker import final_stages

CODE = "DEPS"
DEPENDENCY_SECTIONS = ("dependencies", "devDependencies", "optionalDependencies")
NODE_LOCKS = {"package-lock.json": "npm", "npm-shrinkwrap.json": "npm", "yarn.lock": "yarn", "pnpm-lock.yaml": "pnpm",
              "bun.lock": "bun", "bun.lockb": "bun"}
PYTHON_LOCKS = ("uv.lock", "poetry.lock", "pdm.lock", "Pipfile.lock")
NOT_PRODUCTION = re.compile(r"(?:^|[/._-])(?:tests?|testing|e2e|ci|dev|devel|develop|development|local|examples?|samples?|demos?|docs?"
                            r"|benchmarks?|playground|sandbox|fixtures?|legacy|upgrade|devcontainer|integration)(?=[/._-]|\Z)",
                            re.IGNORECASE)
ONLY_SHOWS = re.compile(r"(?:^|/)(?:_*stories_*|_*tests?_*|_*mocks_*|e2e|examples?|showcase|fixtures?|demos?|benchmarks?)/"
                        r"|\.(?:stories|test|spec|bench|cy)\.\w+\Z", re.IGNORECASE)
JS_FILES = ("*.js", "*.jsx", "*.ts", "*.tsx", "*.mjs", "*.cjs", "*.vue", "*.svelte")
# libraries that do the same job, so one of a group is enough; only packages with the same purpose as a whole
NODE_GROUPS = (
    ("dates", ("moment", "moment-timezone", "dayjs", "date-fns", "luxon")),
    ("HTTP requests", ("axios", "got", "superagent", "node-fetch", "ky", "request")),
    ("class names", ("classnames", "clsx")),
    ("drag and drop", ("react-beautiful-dnd", "@hello-pangea/dnd", "react-dnd", "@dnd-kit/core", "vuedraggable", "vue-draggable-plus",
                       "react-sortable-hoc")),
    ("charts", ("recharts", "chart.js", "echarts", "apexcharts", "highcharts", "victory", "@nivo/core")),
    ("date pickers", ("react-datepicker", "react-day-picker", "flatpickr", "react-dates")),
    ("toasts", ("react-toastify", "react-hot-toast", "sonner", "notistack")),
    ("forms", ("formik", "react-hook-form", "react-final-form", "redux-form")),
    ("utilities", ("lodash", "lodash-es", "underscore", "ramda")),
    ("reading of Markdown", ("marked", "markdown-it", "showdown")),
    ("Markdown in React", ("react-markdown", "markdown-to-jsx")),
    ("server state", ("swr", "@tanstack/react-query", "react-query")),
    ("CSS in JS", ("styled-components", "@emotion/styled", "@stitches/react")),
    ("DOM for tests", ("jsdom", "happy-dom")),
)


def rules():
    return (check_lock_of_npm, check_lock_of_pnpm, check_two_locks, check_types_version, check_same_purpose, check_vcs_reference,
            check_unpinned_line, check_runtime_versions, check_untested_version, check_end_of_support, check_linter_target)


def dependencies(manifest, sections=DEPENDENCY_SECTIONS):
    """{name: (version text, line, section)} of a package.json; of a name in two sections the first one."""
    found = {}
    for section in sections:
        node = manifest.get(section)
        for key, value in node.pairs() if node is not None and node.is_mapping else ():
            if value.is_scalar:
                found.setdefault(key.text, (value.text, key.line, section))
    return found


def names_in_two_sections(manifest):
    """Names npm finds in two sections: which text counts depends on the sections, so nothing is said about them."""
    seen, twice = set(), set()
    for section in DEPENDENCY_SECTIONS:
        names = set(dependencies(manifest, (section,)))
        twice |= seen & names
        seen |= names
    return twice


def folder_of(path):
    return path.rpartition("/")[0]


# -- lock files --------------------------------------------------------------------------------------------------------

def lock_difference(path, manifest, recorded, lock_path, commands, resolved=None):
    """The first dependency of a package.json the lock file does not fit.

    pnpm compares the texts. npm compares the version in the lock file with the range: resolved gives that version.
    """
    wrong = []
    skipped = names_in_two_sections(manifest)
    for name, (text, line, _section) in dependencies(manifest).items():
        known = recorded.get(name)
        if name in skipped or known == text:
            continue
        if known is None:
            wrong.append((line, name, "is not in the lock file"))
        elif resolved is None:
            wrong.append((line, name, f"is {text} here and {known} in the lock file"))
        else:
            version = resolved(name)
            allowed = versions.npm_range(text)
            if allowed and re.fullmatch(r"\d+\.\d+\.\d+", version) and not versions.overlap([versions.interval(version)], allowed):
                wrong.append((line, name, f"is {text} here and {version} in the lock file"))
    if wrong:
        line, name, what = min(wrong)
        others = f" ({len(wrong)} such packages)" if len(wrong) > 1 else ""
        yield Finding(CODE, "lock-out-of-date", path, line,
                      f"{name} {what} {lock_path}{others}: {commands[1]} stops with an error",
                      f"run {commands[0]} and commit the lock file", [(lock_path, 1)])


def check_lock_of_npm(facts):
    project = facts.project
    for lock_path in project.files:
        if not lock_path.endswith(("package-lock.json", "npm-shrinkwrap.json")) or SKIPPED_PATH.search(lock_path):
            continue
        lock = project.json(lock_path)
        packages = lock.get("packages") if lock is not None else None
        if packages is None:
            continue   # the first format does not keep the texts of the manifest
        for key, node in packages.pairs():
            path = join(folder_of(lock_path), key.text, "package.json")
            if "node_modules/" in key.text or path is None or not project.is_file(path):
                continue
            manifest = project.json(path)
            if manifest is None or not node.is_mapping:
                continue
            recorded = {name: text for name, (text, _line, _section) in dependencies(node).items()}
            overrides = manifest.get("overrides")
            if overrides is not None and overrides.is_mapping:
                continue   # they replace the ranges of the manifest

            def resolved(name, folder=key.text):
                node = (packages.get(f"{folder}/node_modules/{name}") if folder else None) or packages.get(f"node_modules/{name}")
                return node.scalar("version") if node is not None and node.is_mapping else ""
            yield from lock_difference(path, manifest, recorded, lock_path, ("npm install", "npm ci"), resolved)


def check_lock_of_pnpm(facts):
    project = facts.project
    for lock_path in project.files:
        if lock_path.rpartition("/")[2] != "pnpm-lock.yaml" or SKIPPED_PATH.search(lock_path):
            continue
        documents = project.yaml(lock_path) or ()
        # a first document can hold only the packages of the manager itself; the project is in the last one
        importers = next((document.get("importers") for document in reversed(documents)
                          if document.is_mapping and document.get("importers") is not None), None)
        for key, node in importers.pairs() if importers is not None else ():
            path = join(folder_of(lock_path), key.text, "package.json")
            if path is None or not project.is_file(path) or not node.is_mapping:
                continue
            manifest = project.json(path)
            recorded = {}
            for section in DEPENDENCY_SECTIONS:
                part = node.get(section)
                for name, value in part.pairs() if part is not None else ():
                    recorded[name.text] = value.scalar("specifier") if value.is_mapping else value.text
            texts = node.get("specifiers")   # before version 6 of the format: the sections hold the resolved versions
            if texts is not None and texts.is_mapping:
                recorded = {name.text: value.text for name, value in texts.pairs()}
            # overrides replace the text of the manifest in the lock file
            replaced = {name for name, text in recorded.items() if text != dependencies(manifest or node).get(name, (text,))[0]
                        } if manifest is not None and has_overrides(project, lock_path, documents) else set()
            if manifest is not None:
                recorded.update({name: dependencies(manifest)[name][0] for name in replaced if name in dependencies(manifest)})
                yield from lock_difference(path, manifest, recorded, lock_path, ("pnpm install", "pnpm install --frozen-lockfile"))


def has_overrides(project, lock_path, documents):
    return any(document.is_mapping and (document.get("overrides") is not None or document.get("pnpmfileChecksum") is not None)
               for document in documents)


def check_two_locks(facts):
    """Two lock files of different package managers for one package.json: only one of them is up to date."""
    project = facts.project
    for path in project.of_kind("package"):
        folder = folder_of(path)
        locks = [name for name in NODE_LOCKS if project.is_file(join(folder, name))]
        managers = {NODE_LOCKS[name] for name in locks}
        if len(managers) > 1:
            shown = " and ".join(locks)
            yield Finding(CODE, "two-lock-files", path, 1,
                          f"{shown} lock the same package.json: two managers choose the versions separately, so two people or CI "
                          "and the image can get different ones", "keep the lock file of the manager that CI and the image use",
                          [(join(folder, name), 1) for name in locks])


# -- package.json ------------------------------------------------------------------------------------------------------

def major(text):
    """The only major version a range allows, None for a range over several or an unknown text."""
    found = versions.npm_range(text.rpartition("npm:")[2].rpartition("@")[2] if text.startswith("npm:") else text)
    if not found or text.strip() in ("*", "", "latest"):
        return None
    majors = set()
    for first, after in found:
        if after == versions.TOP:
            return None
        last = after[0] - 1 if len(after) == 1 or not any(after[1:]) else after[0]
        majors.update(range(first[0], last + 1))
    return majors.pop() if len(majors) == 1 else None


def check_types_version(facts):
    """@types/x of another major version than x: the code is checked against an API it does not run with."""
    for path in facts.project.of_kind("package"):
        manifest = facts.project.json(path)
        if manifest is None or not manifest.is_mapping:
            continue
        found = dependencies(manifest)
        peers = dependencies(manifest, ("peerDependencies",))
        for name, (text, line, _section) in found.items():
            if not name.startswith("@types/") or name == "@types/node":
                continue
            target = name.removeprefix("@types/")
            if "__" in target:
                target = "@" + target.replace("__", "/", 1)
            if target not in found or target in peers:
                continue
            types_major, library_major = major(text), major(found[target][0])
            if types_major is None or library_major is None or types_major >= library_major or library_major == 0:
                continue
            if not library_needs_types(target):
                continue
            yield Finding(CODE, "types-of-other-version", path, line,
                          f"{name} is version {types_major}, {target} is version {library_major} (line {found[target][1]}): the "
                          "types describe another API", f"install {name}@{library_major}", [(path, found[target][1])])


def library_needs_types(name):
    """@types has a version for each major version of these; for others the newest types can be older than the library, or
    the library has its own types."""
    return name in ("react", "react-dom", "express", "jest", "d3", "bootstrap", "ws")


def imported_in(facts, folder, name):
    """How many source files below the folder import the npm package; tests and stories that only show it do not count."""
    escaped = name.replace(".", r"\.")
    pattern = rf"(from|require\(|import\(|import) *['\"]{escaped}(/[^'\"]*)?['\"]"
    masks = [f"{folder}/{mask}" if folder else mask for mask in JS_FILES]
    found = facts.project.git("grep", "-lE", "--untracked", "-e", pattern, "--", *masks).splitlines()
    return sum(1 for path in found if not ONLY_SHOWS.search(path[len(folder):]))


def check_same_purpose(facts):
    """Two libraries for one job, and the code of the package imports both."""
    for path in facts.project.of_kind("package"):
        manifest = facts.project.json(path)
        if manifest is None or not manifest.is_mapping:
            continue
        found = dependencies(manifest)
        for purpose, group in NODE_GROUPS:
            names = [name for name in group if name in found]
            if "moment" in names and "moment-timezone" in names:
                names.remove("moment-timezone")
            if len(names) < 2:
                continue
            used = [(imported_in(facts, folder_of(path), name), name) for name in names]
            used = sorted((count, name) for count, name in used if count)
            if len(used) < 2:
                continue
            count, least = used[0]
            others = ", ".join(f"{name} ({number} files)" for number, name in reversed(used[1:]))
            yield Finding(CODE, "two-libraries-one-job", path, found[least][1],
                          f"{least} ({count} files) does the same job as {others}: {purpose}",
                          f"move the {count} files to {used[-1][1]} and remove {least}", [(path, found[used[-1][1]][1])])


# -- requirements ------------------------------------------------------------------------------------------------------

def python_requirements(facts):
    """(path, Requirement) of the requirements files and of pyproject.toml."""
    project = facts.project
    for path in project.of_kind("requirements"):
        if path.endswith(".in") and project.is_file(path[:-3] + ".txt"):
            continue   # the compiled file keeps the versions and the commits
        parsed = project.requirements(path)
        for requirement in parsed.requirements if parsed is not None else ():
            yield path, requirement
    for path in project.of_kind("pyproject"):
        document = project.toml(path)
        if document is None:
            continue
        lists = [document.path("project", "dependencies")]
        for table in (document.path("project", "optional-dependencies"), document.get("dependency-groups")):
            lists.extend(value for _key, value in table.pairs()) if table is not None and table.is_mapping else None
        for node in lists:
            for item in node.items if node is not None and node.is_sequence else ():
                requirement = parse_requirement(item.text, item.line) if item.is_scalar else None
                if requirement is not None:
                    yield path, requirement


def has_python_lock(facts, path):
    return any(facts.project.is_file(join(folder, name)) for folder in facts.parent_folders(folder_of(path)) for name in PYTHON_LOCKS)


MOVING = re.compile(r"\A(?:main|master|devel|develop|dev|trunk|HEAD|latest|next|staging)\Z", re.IGNORECASE)


def check_vcs_reference(facts):
    """A dependency from a repository without a commit or a tag, and no lock file keeps the commit."""
    project = facts.project
    for path, requirement in python_requirements(facts):
        url = requirement.url
        match = re.match(r"git\+(?:https?|ssh|git)://[^\s#]+", url or "")
        if not match or has_python_lock(facts, path) or "$" in url:
            continue
        place = match.group().split("://", 1)[1]
        reference = place.partition("/")[2].partition("@")[2]
        if not reference or MOVING.match(reference):
            yield vcs_finding(path, requirement.line, requirement.name or place, reference)
    for path in project.of_kind("package"):
        manifest = project.json(path)
        if manifest is None or not manifest.is_mapping or any(
                project.is_file(join(folder, name)) for folder in facts.parent_folders(folder_of(path)) for name in NODE_LOCKS):
            continue
        for name, (text, line, _section) in dependencies(manifest).items():
            if not re.match(r"(?:git\+|git://|github:|gitlab:|bitbucket:)|https?://(?:github|gitlab)\.com/[\w.-]+/[\w.-]+(?:#|\Z)"
                            r"|[\w-]+/[\w.-]+(?:#[^/]*)?\Z", text):
                continue
            reference = text.partition("#")[2]
            if not reference or MOVING.match(reference):
                yield vcs_finding(path, line, name, reference)


def vcs_finding(path, line, name, reference):
    what = f"follows the branch {reference}" if reference else "has no commit or tag"
    return Finding(CODE, "vcs-without-revision", path, line,
                   f"{name} {what} and no lock file keeps its commit: each install takes the newest code of that repository",
                   "add the commit or a tag to the address")


def check_unpinned_line(facts):
    """One line without == in a requirements file where nearly all others have it."""
    project = facts.project
    for path in project.of_kind("requirements"):
        parsed = project.requirements(path)
        if parsed is None or path.endswith(".in") or project.is_file(re.sub(r"\.txt\Z", ".in", path)):
            continue
        if re.search(r"^\s*(?:-c|--constraint)\b", project.text(path), re.MULTILINE):
            continue   # the versions are in the constraints file
        listed = [requirement for requirement in parsed.requirements if requirement.name and not requirement.url]
        fixed = {requirement.name for requirement in listed if requirement.pinned()}
        loose = [requirement for requirement in listed if requirement.name not in fixed]
        if len(listed) < 6 or not loose or len(loose) * 10 > len(listed) or has_python_lock(facts, path):
            continue
        names = ", ".join(requirement.name for requirement in loose[:5])
        yield Finding(CODE, "one-version-not-pinned", path, loose[0].line,
                      f"{names}: no exact version, the other {len(listed) - len(loose)} lines of this file have one: an install "
                      "takes the newest release", "pin it with == like the others")


# -- versions of the runtime -------------------------------------------------------------------------------------------

def declared_range(facts, folder, runtime):
    """(interval list, text, path, line) the manifest of this folder allows; None without one."""
    project = facts.project
    if runtime == "python":
        path = join(folder, "pyproject.toml")
        document = project.toml(path) if project.is_file(path) else None
        places = (("project", "requires-python"), ("tool", "poetry", "dependencies", "python"))
        read = versions.python_range
    else:
        path = join(folder, "package.json")
        document = project.json(path) if project.is_file(path) else None
        places = (("engines", "node"),)
        read = versions.npm_range
    for keys in places if document is not None else ():
        node = document.path(*keys)
        if node is not None and node.is_scalar:
            found = read(node.text)
            return (found, node.text, path, node.line) if found else None
    return None


def used_versions(facts, runtime):
    """(path, line, version text, folder the version is for, what) of images, CI and version files."""
    project = facts.project
    for path in project.of_kind("dockerfile"):
        dockerfile = project.dockerfile(path)
        if dockerfile is None:
            continue
        contexts = {build.context for build in facts.builds_of(path) if build.context is not None} or {folder_of(path)}
        for stage in dockerfile.stages:
            name, version = versions.image_release(dockerfile.base_image(stage)[0])
            is_first = dockerfile.base_stage(stage) is None
            if name == runtime and is_first and len(contexts) == 1 and runs_manifest(dockerfile, stage, runtime):
                yield path, stage.line, version, next(iter(contexts)), "the image"
    names = {"python": (".python-version",), "node": (".nvmrc", ".node-version")}[runtime]
    for path in project.files:
        if path.rpartition("/")[2] in names:
            text = (project.text(path) or "").strip()
            if versions.interval(text):
                yield path, 1, text, folder_of(path), "the version file"
    action, key = {"python": ("actions/setup-python@", "python-version"), "node": ("actions/setup-node@", "node-version")}[runtime]
    for job in facts.jobs():
        for step in job.steps:
            given = step.node.get("with")
            node = given.get(key) if given is not None and step.uses.startswith(action) else None
            if node is None or not node.is_scalar:
                continue
            for text, line in matrix_values(job, node):
                if versions.interval(text):
                    yield job.path, line, text, None, "CI"


def matrix_values(job, node):
    """The values of ${{ matrix.name }}, or the text itself: [(text, line)]."""
    match = re.fullmatch(r"\$\{\{\s*matrix\.([\w-]+)\s*\}\}", node.text.strip())
    if not match:
        return [(line.strip(), number) for number, line in node.text_lines or [(node.line, node.text)]]
    matrix = job.node.path("strategy", "matrix")
    if matrix is None or not matrix.is_mapping:
        return []
    values = matrix.get(match.group(1))
    found = [(item.text, item.line) for item in values.items if item.is_scalar] if values is not None and values.is_sequence else []
    include = matrix.get("include")
    for item in include.items if include is not None and include.is_sequence else ():
        value = item.get(match.group(1)) if item.is_mapping else None
        if value is not None and value.is_scalar:
            found.append((value.text, value.line))
    return found


INSTALLS = {"python": re.compile(r"\bpip3? install (?:[^&|;]*\s)?(?:\.|-r|-e)|\buv (?:sync|pip)|\bpoetry (?:install|sync)|\bpdm "),
            "node": re.compile(r"\bnpm (?:ci|install|i)\b|\byarn\b|\bpnpm\b|\bbun (?:i|install)\b")}


MANIFESTS = {"python": ("pyproject.toml", "requirements.txt", "setup.py", "uv.lock", "poetry.lock"), "node": ("package.json",)}


def runs_manifest(dockerfile, stage, runtime):
    """The stage, or one built on it, installs the project of the build context: it copies the manifest from its top folder."""
    for other in dockerfile.stages:
        chain = dockerfile.chain(other)
        if stage in chain and any(INSTALLS[runtime].search(instruction.text) for instruction in other.of("RUN")):
            return any(copies_from_top(instruction, MANIFESTS[runtime]) for one in chain for instruction in one.of("COPY", "ADD"))
    return False


def copies_from_top(instruction, names):
    if instruction.flag("from"):
        return False
    sources = [re.sub(r"\A(?:\./|/)+", "", text) for _line, text, _raw in instruction.words()[:-1]]
    return any(source in ("", ".") or "/" not in source and any(re.fullmatch(ignore_pattern(source), name) for name in names)
               for source in sources)


def check_runtime_versions(facts):
    """The image, CI or .nvmrc uses a version that requires-python or engines does not allow."""
    for runtime in ("python", "node"):
        seen = set()
        for path, line, text, folder, what in used_versions(facts, runtime):
            if folder is None:
                continue   # CI may check another package of the repository
            allowed = declared_range(facts, folder, runtime)
            if allowed is None or versions.overlap([versions.interval(text)], allowed[0]) or (path, text) in seen:
                continue
            seen.add((path, text))
            _found, written, manifest_path, manifest_line = allowed
            key = "requires-python" if runtime == "python" else "engines.node"
            yield Finding(CODE, "runtime-not-allowed", path, line,
                          f"{what} uses {runtime} {text}, {manifest_path} (line {manifest_line}) allows {written}: the install stops "
                          "or the code runs on a version it is not written for", f"use a version {key} allows, or change {key}",
                          [(manifest_path, manifest_line)])


TESTS = {"python": re.compile(r"\bpytest\b|\btox\b|\bnox\b|manage\.py test|runtests|-m unittest"),
         "node": re.compile(r"\b(?:npm|yarn|pnpm|bun) (?:run )?test|\bvitest\b|\bjest\b")}
SETUP_ACTIONS = {"python": (("actions/setup-python@", "astral-sh/setup-uv@"), "python-version"),
                 "node": (("actions/setup-node@",), "node-version")}


def tested_versions(facts, runtime):
    """[(path, line, version)] of the jobs that run tests; None when one of these jobs does not show its version."""
    project = facts.project
    actions, key = SETUP_ACTIONS[runtime]
    found = []
    for job in facts.jobs():
        if not any(step.script is not None and TESTS[runtime].search(step.script.text) for step in job.steps):
            continue
        own = []
        for step in job.steps:
            given = step.node.get("with") if step.uses.startswith(actions) else None
            node = given.get(key) if given is not None else None
            if node is not None and node.is_scalar:
                own += [(job.path, line, text) for text, line in matrix_values(job, node)]
            name = given.scalar(key + "-file") if given is not None else ""
            if name:
                own.append((job.path, step.line, (project.text(join(name) or name) or "").strip()))
        if not own or any(versions.interval(text) is None for _path, _line, text in own):
            return None
        found += own
    return found


def check_untested_version(facts):
    """CI tests other versions of the runtime than the one the image runs."""
    for runtime in ("python", "node"):
        used = list(used_versions(facts, runtime))
        ci = tested_versions(facts, runtime)
        if not ci:
            continue
        for path, line, text, folder, what in used:
            if what != "the image" or folder != "" or NOT_PRODUCTION.search(path):
                continue
            own = versions.interval(text)
            wanted = 2 if runtime == "python" else 1
            if own is None or len(own[0]) < wanted:
                continue
            short = own[0][:wanted]
            if any(versions.overlap([(short, (*short[:-1], short[-1] + 1))], [versions.interval(other)]) for _p, _l, other in ci):
                continue
            names = ", ".join(sorted({other for _path, _line, other in ci}))
            yield Finding(CODE, "image-version-not-tested", path, line,
                          f"the image uses {runtime} {'.'.join(map(str, short))}, the tests in CI run on {names} only",
                          "add the version of the image to CI, or build the image on a tested one", [(ci[0][0], ci[0][1])])


SYSTEM_FOLDERS = frozenset(("", "/usr", "/lib", "/lib64", "/bin", "/sbin", "/etc"))
SYSTEM_IMAGES = frozenset(("alpine", "debian", "ubuntu", "fedora", "centos", "rockylinux", "almalinux", "amazonlinux", "busybox"))


def check_end_of_support(facts):
    """An image of a release that gets no security fixes any more."""
    project = facts.project
    places = []
    for path in project.of_kind("dockerfile"):
        dockerfile = project.dockerfile(path)
        # an argument every build gives has another value than its default
        builds = facts.builds_of(path)
        replaced = set.intersection(*(set(build.arguments) for build in builds)) if builds else set()
        stages = dockerfile.stages if dockerfile is not None else ()
        shipped = {part.index for stage in (final_stages(facts, path, dockerfile) if stages else ()) for part in dockerfile.chain(stage)}
        for part in stages:   # COPY --from=root / / takes the system of the other stage
            for instruction in part.of("COPY") if part.index in shipped else ():
                source = dockerfile.stage(instruction.flag("from") or "")
                if source is not None and any(line_word[1].rstrip("/") in SYSTEM_FOLDERS for line_word in instruction.words()[:-1]):
                    shipped |= {one.index for one in dockerfile.chain(source)}
        for stage in stages:
            if stage.index not in shipped and image_name(dockerfile.base_image(stage)[0]) in SYSTEM_IMAGES:
                continue   # it only fetches files for the image, nothing of the system gets there
            if dockerfile.base_stage(stage) is not None:
                continue
            default = next((name for name in replaced if re.search(rf"\$\{{?{re.escape(name)}\b", stage.base)), "")
            if not default:
                places.append((path, stage.line, dockerfile.base_image(stage)[0]))
            elif default in dockerfile.global_arguments:   # the project passes another version, a build by hand takes this one
                places.append((path, dockerfile.global_arguments[default][0], dockerfile.base_image(stage)[0], default))
            for build in builds:
                name = next((name for name in build.values if re.search(rf"\$\{{?{re.escape(name)}\b", stage.base)), "")
                if name and build.values[name]:
                    defaults = {key: default for key, (_line, default) in dockerfile.global_arguments.items() if default is not None}
                    places.append((build.path, build.arguments[name], expand(stage.base, {**defaults, **build.values})))
    for service in facts.services():
        node = service.node.get("image")
        if node is not None and node.is_scalar and service.node.get("build") is None:
            places.append((service.path, node.line, expand_compose(node.text) or ""))
    for path, line, image, *default in places:
        if NOT_PRODUCTION.search(path):
            continue
        product, version = versions.image_release(image)
        ended = versions.end_of_support(product, version) if product else None
        if ended:
            release, day = ended
            yield Finding(CODE, "end-of-support", path, line,
                          (f"without --build-arg {default[0]} the base is " if default else "")
                          + f"{image}: {product} {release} gets no fixes since {day}, known holes stay open",
                          f"move to a supported release of {product}")


def check_linter_target(facts):
    """ruff, mypy or pyright set to another Python than the lowest one requires-python allows."""
    places = (("ruff", ("tool", "ruff", "target-version")), ("mypy", ("tool", "mypy", "python_version")),
              ("pyright", ("tool", "pyright", "pythonVersion")))
    for path in facts.project.of_kind("pyproject"):
        document = facts.project.toml(path)
        required = document.path("project", "requires-python") if document is not None else None
        allowed = versions.python_range(required.text) if required is not None and required.is_scalar else None
        if not allowed or len(allowed[0][0]) < 2:
            continue
        lowest = allowed[0][0][:2]
        for tool, keys in places:
            node = document.path(*keys)
            if node is None or not node.is_scalar:
                continue
            match = re.fullmatch(r"py(\d)(\d+)|(\d)\.(\d+)", node.text)
            if not match:
                continue
            target = tuple(int(part) for part in match.groups() if part)
            if target == lowest:
                continue
            effect = "accepts and suggests code the lowest version cannot run" if target > lowest else \
                "checks the code for a version the project does not support"
            yield Finding(CODE, "tool-version-differs", path, node.line,
                          f"{tool} is set to Python {'.'.join(map(str, target))}, requires-python (line {required.line}) starts at "
                          f"{'.'.join(map(str, lowest))}: {tool} {effect}", "set both to the same version", [(path, required.line)])
