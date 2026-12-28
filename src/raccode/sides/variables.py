"""Environment variables the code needs and nothing sets, or a branch renames on one side only: ENV_VARIABLE.

The other side is every text of the repository: an example of .env, compose, Dockerfile, CI, Ansible, Helm, documents, tests.
A name any of them has is known to people and the rule is silent. Only names are read and printed, never a value."""
import collections
import difflib
import posixpath
import re

from raccode.core import (
    CHECK, is_script_code_file, is_silent_rule, is_skipped_path, is_test_file, is_whole_project, read_base_version, read_text, run_git,
)
from raccode.files.kinds import COMPOSE_FILE, DOCKERFILE, ENV_FILE, GITLAB_FILE, WORKFLOW
from raccode.shared import project_model
from raccode.sides.variable_defaults import TwoDefaults, effect_of, one_place, shown_value
from raccode.sides.variable_reads import BREAKS, CHECKED, DEFAULT, QUIET, READ_WORDS, STOPS, reads_of

READ_LINES = READ_WORDS + r"|\benv(\.[a-z_]+)?\(|\bconfig\("
# set by the system, the shell, the runner, the platform or the tool that starts the program
PLATFORM = re.compile(
    r"(?:CI|PATH|HOME|USER|USERNAME|LOGNAME|PWD|OLDPWD|SHELL|SHLVL|LANG|LANGUAGE|TERM|TZ|TMP|TEMP|TMPDIR|HOSTNAME|DISPLAY|EDITOR|VISUAL|PAGER|PORT|DYNO|"
    r"NODE_ENV|NODE_OPTIONS|MODE|DEV|PROD|SSR|BASE_URL|LEGACY|INIT_CWD|APPDATA|LOCALAPPDATA|SYSTEMROOT|SYSTEMDRIVE|WINDIR|USERPROFILE|COMSPEC|PATHEXT|OS|CODESPACES|CODESPACE_NAME|COLUMNS|"
    r"LINES|COLORTERM|NO_COLOR|FORCE_COLOR|VIRTUAL_ENV|DJANGO_SETTINGS_MODULE|RUN_MAIN|INVOCATION_ID|NOTIFY_SOCKET|MAINPID|KRB5CCNAME|PUBLIC_URL|"
    r"CC|CXX|CFLAGS|CXXFLAGS|CPPFLAGS|LDFLAGS|DESTDIR|K_SERVICE|K_REVISION|GCP_PROJECT|GOOGLE_CLOUD_PROJECT|GOOGLE_APPLICATION_CREDENTIALS|"
    r"DATABASE_URL|REDIS_URL|CLOUDAMQP_\w+|CELLAR_ADDON_\w+|\w+_ADDON_\w+|"
    r"(?:CI|GITHUB|GITLAB|RUNNER|BUILDKITE|CIRCLE|TRAVIS|JENKINS|APPVEYOR|BITBUCKET|DRONE|TEAMCITY|KUBERNETES|VERCEL|NEXT_PUBLIC_VERCEL|NEXT|NETLIFY|CF|RENDER|RAILWAY|"
    r"FLY|GITPOD|CODESPACES|HEROKU|READTHEDOCS|AWS|AZURE|LAMBDA|ECS|FUNCTIONS|WEBSITE|npm|NPM|PNPM|YARN|XDG|LC|DBUS|SSH|SUDO|SYSTEMD|LISTEN|LD|DYLD|CONDA|PYTHON|PYTEST|"
    r"JEST|VITEST|PLAYWRIGHT|CYPRESS|TOX|NOX|COVERAGE|MESON|CMAKE|CARGO|GEM|JAVA|WERKZEUG|FLASK|GUNICORN|UVICORN|ELECTRON|PORTABLE_EXECUTABLE|"
    r"SLURM|OMP|MKL|CUDA|NVIDIA|SNAP|FLATPAK|APPIMAGE|GTK|QT|WAYLAND|DOCKER|COMPOSE|PROGRAMFILES|ALEMBIC|LOCAL_RANK|WORLD_SIZE|RANK|MASTER)_\w+|"
    r"SCRIPT_NAME|PATH_INFO|QUERY_STRING|REQUEST_\w+|REMOTE_\w+|SERVER_\w+|HTTP_\w+|HTTPS?|\w*PROXY|ProgramFiles\w*)\Z")
# not the program that people deploy: examples, tools of the developers, documents, tests under other names
ASIDE = re.compile(
    r"(?:^|/)(?:examples?|samples?|demos?|docs?|documentation|website|cookbook|notebooks?|benchmarks?|e2e|cypress|playwright|testing|tests?|__tests__|mocks?|__mocks__|"
    r"fixtures?|stories|storybook|\.storybook|scripts?|tools?|bin|hack|dev|devtools|ci|\.github|\.gitlab|templates?|boilerplates?|starters?|migrations|versions|recipes|playground)/|"
    r"(?:^|/)[^/]*\.(?:config|setup|stories|spec|test|e2e)\.[cm]?[jt]sx?\Z|(?:^|/)(?:conftest|mocks?|seeds?|noxfile|fabfile|tasks|setup|gulpfile|Gruntfile)\.(?:py|js|ts)\Z", re.IGNORECASE)
SETTING_FILE = re.compile(r"\.(?:ya?ml|toml|ini|cfg|conf|properties|tf|tfvars|hcl|json|sh|bash|service|md|mdx|rst|txt|adoc|tpl|j2)\Z|(?:^|/)Procfile\Z|(?:^|/)[^/]*[Dd]ockerfile[^/]*\Z")
PARTS_OF_ENVIRONMENT = {"a part of ENV_VARIABLE": tuple("ENV_VARIABLE/" + form for form in ("needed-not-set", "read-not-told", "renamed-one-side", "two-defaults"))}
NOT_SEARCHED = (":!*.lock", ":!*.map", ":!*.min.js", ":!*-lock.json", ":!*-lock.yaml", ":!*/node_modules/*", ":!*.svg", ":!*.ipynb", ":!CHANGELOG*", ":!*/CHANGELOG*")
MOST_NAMES = 60        # of a git call
MOST_WANTED = 300      # names of one report: a branch that needs more brings a program of its own
MOST_SHOWN = 6
LEAST_SIBLINGS = 3
NEAR_NAME = 0.6          # MAIL_HOST and EMAIL_HOST, not MAIL_HOST and REDIS_URL
ASSIGNED = re.compile(r"^\s*(?:#\s*)?(?:-\s*)?(?:export\s+|ENV\s+|ARG\s+)?[\"']?([A-Za-z]\w{2,})[\"']?\s*[=:]")

LEAST_SHARED_WORDS, MOST_OTHER_WORDS = 2, 2   # GOOGLE_CLIENT_ID and LINKEDIN_CLIENT_ID; POSTGRES_DB is no twin of REDIS_DB

Place = collections.namedtuple("Place", "path line name how")


def is_deployment_file(path):
    return bool(ENV_FILE.search(path) or COMPOSE_FILE.search(path) or DOCKERFILE.search(path) or WORKFLOW.search(path) or GITLAB_FILE.search(path))


def is_home(path):
    """A file that lists the variables of the program for the people who run it; CI and tests set only what they need."""
    if WORKFLOW.search(path) or GITLAB_FILE.search(path) or path.startswith(".") and "/" in path and not ENV_FILE.search(path) or re.search(r"(?:^|/)(?:tests?|examples?|fixtures?|e2e)/|\btest", path):
        return False
    return is_deployment_file(path) or bool(re.search(r"\.(?:mdx?|rst|adoc)\Z|(?:^|/)values[^/]*\.ya?ml\Z", path))


def is_program(path):
    return (path.endswith(".py") or is_script_code_file(path)) and not ASIDE.search(path) and not is_test_file(path)


class Variables:
    """The two sides of one repository, read as far as somebody asks."""

    def __init__(self):
        self._reads, self._rows = {}, {}

    def reads(self, path):
        if path not in self._reads:
            self._reads[path] = [read for read in reads_of(path, read_text(path) or "")]
        return self._reads[path]

    def rows(self, names):
        """{name: [(path, line, text)]}: every line of the repository with the name as a whole word."""
        new = [name for name in dict.fromkeys(names) if name not in self._rows]
        for start in range(0, len(new), MOST_NAMES):
            part = new[start:start + MOST_NAMES]
            self._rows.update((name, []) for name in part)
            pattern = re.compile(r"\b(?:" + "|".join(sorted(map(re.escape, part), key=len, reverse=True)) + r")\b")
            output = run_git(["grep", "-IwnF", "--untracked", "--null", *(word for name in part for word in ("-e", name)), "--", ".", *NOT_SEARCHED]) or ""
            for row in output.split("\n"):
                path, _mark, rest = row.partition("\0")
                number, _mark, text = rest.partition("\0") if "\0" in rest else rest.partition(":")
                for name in set(pattern.findall(text)):
                    self._rows[name].append((path, int(number) if number.isdigit() else 0, text[:2000]))
        return {name: self._rows[name] for name in names}

    def told_at(self, name):
        """(path, line) of the first text that knows the name; a deployment file first. None: there are only reads that need it."""
        found = [(path, line) for path, line, text in self.rows([name])[name] if not is_only_read(path, name, text) and not self._is_argument(path, name, line, text)]
        return min(found, key=lambda place: (not is_deployment_file(place[0]), not SETTING_FILE.search(place[0]), place)) if found else None

    def _is_argument(self, path, name, number, text):
        """The name alone on its line, below the call that reads it."""
        return is_code(path) and re.fullmatch(r"\s*[\"']" + re.escape(name) + r"[\"'][\s,)\]]*", text) is not None \
            and any(read.name == name and read.how in (STOPS, BREAKS, QUIET) and 0 < number - read.line <= 2 for read in self.reads(path))

    def set_at(self, name):
        """(path, line) in a deployment file that gives the variable a value for the program."""
        found = [(path, line) for path, line, text in self.rows([name])[name] if is_deployment_file(path) and (match := ASSIGNED.match(text)) and match.group(1) == name]
        return min(found, key=lambda place: (not ENV_FILE.search(place[0]), place)) if found else None

    def siblings(self, path, own):
        """Other variables the program reads: those of the file, then those of its folder and of the folders above, up to enough of them."""
        found = {read.name for read in self.reads(path)}
        folder = posixpath.dirname(path)
        while len(found - own) < LEAST_SIBLINGS * 2:
            output = run_git(["grep", "-hoE", r"(environ(\.get)?[[(]|getenv\(|\benv(\.[a-z_]+)?\(|(process|import\.meta)\.env\.)[\"']?[A-Z][A-Z0-9_]+", "--", folder or "."]) or ""
            found.update(re.findall(r"[A-Z][A-Z0-9_]+\Z", line)[0] for line in output.splitlines()[:2000] if re.search(r"[A-Z][A-Z0-9_]+\Z", line))
            if not folder:
                break
            folder = posixpath.dirname(folder)
        return sorted(name for name in found - own if not PLATFORM.match(name))[:MOST_NAMES]

    def home_of(self, path, own):
        """(file, how many) where the project writes down the variables that stand beside these; None when it does not do so for most of them."""
        names = self.siblings(path, own)
        self.rows(names)
        told = [name for name in names if self.told_at(name)]
        files = collections.Counter()
        for name in told:
            files.update({row[0] for row in self.rows([name])[name] if is_home(row[0])})
        if not files or len(told) * 2 < len(names):
            return None
        best, count = max(files.items(), key=lambda item: (item[1] * (2 if ENV_FILE.search(item[0]) else 1), item[0]))
        return (best, count) if count >= (LEAST_SIBLINGS if is_deployment_file(best) else LEAST_SIBLINGS * 2) else None


def is_code(path):
    return path.endswith(".py") or is_script_code_file(path) or bool(re.search(r"\.(?:vue|svelte|astro)\Z", path))


def is_only_read(path, name, text):
    """The line reads the variable without a default and says nothing else about it."""
    if not is_code(path):
        return False
    word = re.escape(name)
    rest = re.sub(r"(?:\benviron\w*\s*\[|\benviron\w*\.get\(|\bgetenv\w*\(|\benv(?:\.\w+)?\(|\bconfig\()\s*[\"']" + word + r"[\"']\s*[\])](?!\s*=[^=])"
                  r"|(?:process|import\.meta)\.env(?:\." + word + r"\b|\[[\"']" + word + r"[\"']\])(?!\s*(?:\|\||\?\?|&&|\?|[!=]==?|=))", "", text)
    return not re.search(r"\b" + word + r"\b", rest)


def paths_with_reads(base_commit, changed_lines_by_file):
    """Changed programs with a changed line that may read a variable: one question to git, whatever the size of the branch."""
    if is_whole_project(base_commit) or not base_commit:
        output = run_git(["grep", "-lzE", READ_WORDS]) or ""
    else:
        output = run_git(["diff", "--name-only", "--no-renames", "--no-ext-diff", "-z", "-G", READ_LINES + r"|^\s+\w+\s*:\s*\w", base_commit, "--", "*.py"]) or ""
        output += "\0" + (run_git(["diff", "--name-only", "--no-renames", "--no-ext-diff", "-z", "-G", READ_WORDS, base_commit, "--", ":!*.py"]) or "")
    found = [path for path in dict.fromkeys(output.split("\0")) if path in changed_lines_by_file and is_program(path)]
    return found + [path for path in changed_lines_by_file if path not in found and is_program(path) and is_new(path, base_commit)
                    and re.search(READ_WORDS, read_text(path) or "")]


def is_new(path, base_commit):
    return bool(base_commit) and not is_whole_project(base_commit) and read_base_version(base_commit, path) is None


def check_environment(changed_lines_by_file, base_commit, findings, notes):
    """ENV_VARIABLE of a branch, or of the whole project."""
    if is_silent_rule(*PARTS_OF_ENVIRONMENT["a part of ENV_VARIABLE"]):   # never-read has a check of its own
        return
    paths = paths_with_reads(base_commit, changed_lines_by_file)
    both = Variables()
    wanted = {}
    for path in paths:
        for read in both.reads(path):
            if read.how in (STOPS, BREAKS, QUIET) and read.line in changed_lines_by_file[path] and not PLATFORM.match(read.name) and read.name.isupper() and not is_skipped_path(path):
                wanted.setdefault(read.name, []).append(Place(path, read.line, read.name, read.how))
    if len(wanted) > MOST_WANTED:
        notes.append("environment variables: {} are new here, the first {} were looked up in the project".format(len(wanted), MOST_WANTED))
        wanted = dict(list(wanted.items())[:MOST_WANTED])
    both.rows(list(wanted))
    missing = {name: places for name, places in wanted.items() if not both.told_at(name) and not is_optional_elsewhere(both, name)}
    if base_commit and not is_whole_project(base_commit):
        renamed = report_renamed(both, paths, changed_lines_by_file, base_commit, findings)
        missing = {name: places for name, places in missing.items() if name not in renamed}
        report_taken_away(both, changed_lines_by_file, base_commit, findings)
    report_missing(both, missing, base_commit, findings)
    report_two_defaults(both, paths, changed_lines_by_file, findings)


def report_two_defaults(both, paths, changed_lines_by_file, findings):
    """A default of the branch that differs from the one another part of the same process has: with the variable unset they work with two values."""
    names = {read.name for path in paths if path.endswith(".py") and is_program(path) for read in both.reads(path)
             if read.how in (DEFAULT, CHECKED, QUIET) and read.name.isupper() and is_own_variable(read.name) and effect_of(read.name)}
    if not names:
        return
    all_defaults = TwoDefaults(project_model(), lambda path: not is_program(path))
    for name in sorted(names):
        for pair in all_defaults.find(name):
            here, there = pair if pair.here.line in changed_lines_by_file.get(pair.here.file, ()) else pair[::-1]
            if here.line not in changed_lines_by_file.get(here.file, ()):
                continue
            home = one_place(pair)
            findings.add(CHECK, here.file, here.line, "ENV_VARIABLE",
                         "{} is {} here and {} in `{}:{}` when nobody sets it: one program works with two values, and it decides about {}.".format(
                             name, shown_value(here), "another" if shown_value(there) == "one value" else shown_value(there), there.file, there.line, effect_of(name)),
                         "read it once, in `{}`, and take the value from there in the other place".format(home.file), sub_rule="two-defaults")
            break


def is_own_variable(name):
    """REDIS_URL and DATABASE_URL are set by the hosting too, but the default is of the program."""
    return not PLATFORM.match(name) or name in ("DATABASE_URL", "REDIS_URL")


def report_renamed(both, paths, changed_lines_by_file, base_commit, findings):
    """The branch reads NEW where the base read OLD, and the deployment files still set OLD: who runs the program goes on setting a name nobody
    reads. A default does not help: the value set for OLD is lost without a word. Returns the new names."""
    told = set()
    for path in paths:
        before = {read.name for read in reads_of(path, read_base_version(base_commit, path) or "")}
        now = {read.name: read for read in reversed(both.reads(path))}
        gone = [name for name in before - set(now) if name.isupper() and not PLATFORM.match(name)]
        new = [name for name in now if name not in before and name.isupper() and now[name].line in changed_lines_by_file[path] and not PLATFORM.match(name)]
        if not gone or not new:
            continue
        both.rows(gone + new)
        gone = [name for name in gone if not is_read_somewhere(both, name) and both.set_at(name)]
        new = [name for name in new if all(is_code(row[0]) for row in both.rows([name])[name]) and not was_missing_before(name, base_commit)]
        for name in new:
            old = next(iter(difflib.get_close_matches(name, gone, 1, NEAR_NAME)), None)
            if old is None:
                continue
            place = both.set_at(old)
            told.add(name)
            findings.add(CHECK, path, now[name].line, "ENV_VARIABLE",
                         "{} is read here instead of {}, and nothing in the repository sets or explains it. `{}:{}` still sets {}, which no program reads any more: "
                         "the value people give is lost.".format(name, old, *place, old),
                         "rename it in `{}` too, and in the notes for those who upgrade; or read the old name as a fallback".format(place[0]), sub_rule="renamed-one-side")
    return told


def report_taken_away(both, changed_lines_by_file, base_commit, findings):
    """The branch takes a variable out of the deployment files, or renames it there, and the program still needs it."""
    for path in changed_lines_by_file:
        if not is_deployment_file(path) or WORKFLOW.search(path) or ASIDE.search(path):
            continue
        before, now = (assigned_names(text) for text in (read_base_version(base_commit, path) or "", read_text(path) or ""))
        gone = [name for name in before if name not in now and name.isupper() and not PLATFORM.match(name)][:MOST_NAMES]
        both.rows(gone)
        for name in gone:
            if both.told_at(name) is not None:
                continue
            place = next(((file, read) for file in sorted({row[0] for row in both.rows([name])[name]}) if is_program(file) for read in both.reads(file)
                          if read.name == name and read.how in (STOPS, BREAKS, QUIET)), None)
            if place is None or is_optional_elsewhere(both, name):
                continue
            new = next(iter(difflib.get_close_matches(name, [other for other in now if other not in before], 1, NEAR_NAME)), None)
            line = now[new] if new else min(changed_lines_by_file[path], default=1)
            findings.add(CHECK, path, line, "ENV_VARIABLE", "{} is {} here, and nothing else in the repository sets it, but `{}:{}` still reads it without a default.".format(
                name, "renamed to " + new if new else "taken away", place[0], place[1].line),
                "change the program in the same branch, or keep the name", sub_rule="renamed-one-side")


def assigned_names(text):
    """{name: line} of the variables an example of .env, a compose file or a Dockerfile sets."""
    found = {}
    for number, line in enumerate(text.splitlines(), 1):
        match = ASSIGNED.match(line)
        if match:
            found.setdefault(match.group(1), number)
    return found


def is_read_somewhere(both, name):
    return any(read.name == name for path in {row[0] for row in both.rows([name])[name]} if is_code(path) for read in both.reads(path))


def is_optional_elsewhere(both, name):
    """Another place of the program reads it with a default or asks whether it is there."""
    return any(read.name == name and read.how in (DEFAULT, CHECKED) for path in {row[0] for row in both.rows([name])[name]}
               if is_code(path) for read in both.reads(path))


def twin_of(both, place, missing):
    """(name, path, line) of a variable the same file reads, named like this one and written down for the people: GOOGLE_CLIENT_ID beside LINKEDIN_CLIENT_ID."""
    mine = place.name.split("_")
    for other in sorted({read.name for read in both.reads(place.path)} - set(missing)):
        his = other.split("_")
        shared = sum(block.size for block in difflib.SequenceMatcher(None, mine, his, False).get_matching_blocks())
        if shared >= LEAST_SHARED_WORDS and max(len(mine), len(his)) - shared <= MOST_OTHER_WORDS and other != place.name:
            told = next(((path, line) for path, line, _text in both.rows([other])[other] if is_home(path)), None)
            if told is not None:
                return (other, *told)
    return None


def report_missing(both, missing, base_commit, findings):
    groups = {}
    for name, places in missing.items():
        if was_missing_before(name, base_commit):
            continue
        for how in (STOPS, BREAKS, QUIET):
            first = next((place for place in places if place.how == how), None)
            if first is not None:
                groups.setdefault((first.path, how), []).append(first)
                break
    for (path, how), places in sorted(groups.items()):
        if how == QUIET:
            report_forgotten_twins(both, places, missing, findings)
            continue
        home = both.home_of(path, set(missing))
        if home is None:
            continue
        places.sort(key=lambda place: place.line)
        names = ", ".join(place.name for place in places[:MOST_SHOWN]) + (", ..." if len(places) > MOST_SHOWN else "")
        end = {STOPS: "without it the program stops with an exception", BREAKS: "without it the value is None or the text \"undefined\" goes on"}[how]
        findings.add(CHECK, path, places[0].line, "ENV_VARIABLE",
                     "{}: no default here, and nothing in the repository sets or explains {}; {}. `{}` has {} other variables of this program.".format(
                         names, "it" if len(places) == 1 else "them", end, home[0], home[1]),
                     "add the name to `{}`, or give it a default".format(home[0]), sub_rule="needed-not-set")


def report_forgotten_twins(both, places, missing, findings):
    """A read that goes on with None or undefined may be meant so. It is not when its twin is written down and this one is not."""
    twins = [(place, twin) for place in places if (twin := twin_of(both, place, missing)) is not None]
    if twins:
        first, (other, path, line) = twins[0]
        names = ", ".join(place.name for place, _twin in twins[:MOST_SHOWN]) + (", ..." if len(twins) > MOST_SHOWN else "")
        findings.add(CHECK, first.path, first.line, "ENV_VARIABLE",
                     "{}: no default here, and nothing in the repository sets or explains {}, while {} of the same file is in `{}:{}`.".format(
                         names, "it" if len(twins) == 1 else "them", other, path, line),
                     "add the name to `{}`, or give it a default".format(path), sub_rule="read-not-told")


def was_missing_before(name, base_commit):
    """The base reads it too: the branch only moved the line."""
    if not base_commit or is_whole_project(base_commit):
        return False
    return bool(run_git(["grep", "-lwF", "-e", name, base_commit]))
