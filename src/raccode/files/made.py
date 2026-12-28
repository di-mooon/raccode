"""What the repository makes itself: the files its commands write, its programs name and its documents tell to create.
Python 3.10+, standard library only.

A path that is missing is no problem when something makes it before it is needed. Only making counts: a command, a program
or a document that reads the file is one more place that breaks without it.
"""
import fnmatch
import posixpath
import re

from raccode.files.shell import read_shell

COPYING_COMMANDS = frozenset(("cp", "mv", "install", "ln", "rsync", "scp"))
NAMING_COMMANDS = frozenset(("tee", "touch", "mkdir"))   # each of their words is made
WRITING_COMMANDS = COPYING_COMMANDS | NAMING_COMMANDS | {"tar", "zip"}
CONTAINER_TOOLS = ("docker", "podman", "buildah", "nerdctl")
SHELLS = frozenset(("sh", "bash", "ash", "dash", "zsh"))
INTERPRETERS = re.compile(r"(?:python|pypy|node|deno|bun|ruby|perl|php)[\d.]*")
# -o, --output, --outDir, -out and -keyout of openssl, of= of dd
OUTPUT_OPTION = re.compile(r"-[a-zA-Z]*[oO]|--?(?:key)?out[\w-]*|--dest[a-z-]*|--path|of")
# commands that write a file they do not name
LOCK_COMMANDS = (
    (re.compile(r"\bpoetry (?:\S+ )*lock\b"), "poetry.lock"), (re.compile(r"\buv (?:\S+ )*lock\b"), "uv.lock"),
    (re.compile(r"\bpipenv (?:\S+ )*lock\b"), "Pipfile.lock"), (re.compile(r"\bpdm (?:\S+ )*lock\b"), "pdm.lock"),
    (re.compile(r"\bnpm .*--package-lock-only\b"), "package-lock.json"), (re.compile(r"\bcargo generate-lockfile\b"), "Cargo.lock"),
    (re.compile(r"\bpnpm .*--lockfile-only\b"), "pnpm-lock.yaml"), (re.compile(r"\bbundle lock\b"), "Gemfile.lock"))
SYSTEM_FOLDER = re.compile(r"/(?:etc|usr|opt|var|tmp|root|lib\d*|s?bin|dev|run|srv|proc|sys|boot|mnt|media)(?:/|\Z)")
REMOTE_PLACE = re.compile(r"(?:[\w.-]+@)?[\w.${}\[\]-]+:(?!\\)")   # deploy@host:/srv, web:/app of docker cp

QUOTED_TEXT = re.compile(r"([\"'`])((?:(?!\1)[^\\]|\\.)*)\1")
COMMENT_LINE = re.compile(r"\s*(?:#|//|/?\*)")
WRITING_WORD = re.compile(r"[\"'][wax]b?\+?[\"']|writ|dump|sav[ei]|creat|generat|mk_?dir|copy|touch|output|renam|render|\bmak(?:e|ing)|download|export",
                          re.IGNORECASE)
READING_WORD = re.compile(r"\bopen\(|\bread|\bload|\bpars(?:e|ing)|\bexists|is_?file|is_?dir|\brequire\(|\bimport\b|\bfrom\b|\bstat\(|\bassert"
                          r"|(?:[\"'](?:python[\d.]*|node|bash|sh|ruby)[\"']|sys\.executable)\s*,", re.IGNORECASE)

DOCUMENTS = ("*.md", "*.mdx", "*.rst", "*.txt", "*.adoc", ":(glob)**/README*", ":(glob)**/INSTALL*",
             ":(exclude,icase,glob)**/CHANGE*", ":(exclude,icase,glob)**/HISTORY*", ":(exclude,icase,glob)**/NEWS*")
MAXIMUM_DEPTH = 100
MAKING_VERB = r"(?:creat|generat|writ|put|plac|download|add|sav|provid|set(?:ting)? up|prepar)\w*"


def parts_of(path):
    """The folders and the name of a path; what stands before a variable is not known, so only the part after it stays."""
    clean = path.strip().replace("\\", "/")
    if "$" in clean or "{" in clean:
        clean = re.split(r"[$}>)`]", clean)[-1]
    return [part for part in clean.split("/") if part not in ("", ".", "..", "**")]


def agree(made, wanted):
    """Both can be the same place: the shorter one is the end of the longer one, a command can run in any folder."""
    if not made or not wanted:
        return False
    return all(fnmatch.fnmatchcase(one, other) for one, other in zip(reversed(made), reversed(wanted)))


# -- commands ----------------------------------------------------------------------------------------------------------

def written_paths(command, is_folder):
    """The paths the command writes, as they stand in the text. is_folder(path): the repository has this folder."""
    texts = command.texts()
    found = [word.text for operator, word in command.redirects if ">" in operator]
    found.extend(paths_of_options(texts))
    line = " ".join(texts)
    found.extend(name for pattern, name in LOCK_COMMANDS if pattern.search(line))
    if re.search(r"\bpip-compile\b|\buv pip compile\b", line):
        found.extend(re.sub(r"\.in\Z", ".txt", text) for text in texts if text.endswith(".in"))
    name = posixpath.basename(command.name)
    if name in CONTAINER_TOOLS:
        # docker cp web:/app/x x, docker run image cp /x /out/x, docker compose exec web sh -c "..."
        start = next((position for position, text in enumerate(texts) if posixpath.basename(text) in WRITING_COMMANDS | SHELLS), None)
        texts = texts[start:] if start is not None and "build" not in texts[1:4] else []
        name = posixpath.basename(texts[0]) if texts else ""
    if name in SHELLS and "-c" in texts[:-1]:
        for inner in read_shell(texts[texts.index("-c") + 1]).commands:
            found.extend(written_paths(inner, is_folder))
    if name in WRITING_COMMANDS:
        found.extend(paths_of_command(name, texts[1:], is_folder))
    if INTERPRETERS.fullmatch(name):   # python -c "open('a.txt', 'w')" and python - <<EOF
        programs = [line for heredoc in command.heredocs for line in heredoc.lines]
        programs += [texts[position + 1] for position, text in enumerate(texts[:-1]) if text in ("-c", "-e")]
        found.extend(path for program in programs for path in paths_of_program(program))
    if name == "wget" or name == "git" and "clone" in texts[1:3]:   # the name is the end of the address
        found.extend(text.removesuffix(".git") for text in texts[1:] if "://" in text)
        found.extend(texts[-1:] if name == "git" else ())
    return [posixpath.basename(path.rstrip("/")) if "://" in path else path for path in found if path and not SYSTEM_FOLDER.match(path)]


def paths_of_options(texts):
    for position, text in enumerate(texts):
        option, equals, value = text.partition("=")
        if OUTPUT_OPTION.fullmatch(option) and (equals or option != "of"):
            yield value if equals else "".join(texts[position + 1:position + 2])


def paths_of_command(name, arguments, is_folder):
    """What cp, tee, tar and their like write. A source is not written: it has to be there."""
    plain = [text for text in arguments if not text.startswith("-")]
    if name in NAMING_COMMANDS:
        return plain
    if name == "zip":
        return plain[:1]
    if name == "tar":
        packs = "--create" in arguments or bool(arguments) and re.match(r"-?[a-zA-Z]*c", arguments[0]) is not None
        if not packs:
            return plain
        return plain[:1] if not arguments or arguments[0].startswith("-") else plain[1:2]
    given = next((arguments[position + 1] for position, text in enumerate(arguments[:-1]) if text in ("-t", "--target-directory")), None)
    sources = [text for text in plain if text != given]
    target = given if given is not None else sources.pop() if len(sources) > 1 else ""
    if not target or REMOTE_PLACE.match(target):
        return []
    names = [posixpath.join(target, posixpath.basename(source.rstrip("/"))) for source in sources]
    if given is not None or len(sources) > 1 or target.endswith(("/", ".")) or is_folder(target.removeprefix("./")):
        return names
    has_name = "." in posixpath.basename(target) and "$" not in posixpath.basename(target)
    return [target] if has_name else [target, *names]


# -- programs ----------------------------------------------------------------------------------------------------------

def paths_of_program(line):
    """The paths a line of a program can make: text in quotes, when the line does not only read it."""
    if COMMENT_LINE.match(line) or READING_WORD.search(line) and not WRITING_WORD.search(line):
        return []
    return [text for _quote, text in QUOTED_TEXT.findall(line) if text and not re.search(r"\s", text)]


def is_made_in_program(line, name, wanted, sizes):
    for text in paths_of_program(line):
        made = parts_of(text)
        # the wanted path can be a folder above the one that is made: data/x.json makes data
        if any(count in sizes and agree(made[:count], wanted) for count in range(1, len(made) + 1)):
            return True
    # subprocess.run("cp a.example a", shell=True)
    return not COMMENT_LINE.match(line) and 1 in sizes and any(
        re.search(r"\s", text) and tells_to_make(text, name) for _quote, text in QUOTED_TEXT.findall(line))


# -- documents ---------------------------------------------------------------------------------------------------------

def tells_to_make(text, name):
    """The line says how the file gets there: as the target of a command, or in a sentence (create a `name`)."""
    place = rf"[`'\"(<*]*(?:[\w.${{}}~-]*/)*{re.escape(name)}(?![\w-]|\.\w)"
    return any(re.search(pattern, text, re.IGNORECASE) for pattern in (
        rf"[\w`'\")}}]\s*(?<![-=])>{{1,2}}\s*{place}",
        rf"\b(?:cp|mv|ln|rsync)\s[^|;&]*\s{place}\s*(?:[`'\"|;&)]|\Z)",
        rf"\b(?:touch|tee|mkcert|nano|vim?|mkdir)\s[^|;&]*?{place}",
        rf"\s(?:--?(?:key)?out[\w-]*|-[a-zA-Z]*[oO])[ =]{place}",
        rf"\b(?:cop(?:y|ied)|renam\w*|mov(?:e|ed)|symlink\w*)\b.*\b(?:to|as|into)\W+(?:\w+\W+){{0,2}}?{place}",
        rf"\b{MAKING_VERB}\b(?:[^\w.;]+[\w-]+){{0,6}}?[^\w.;]+{place}",
        rf"{place}[^\w.;]+(?:[\w-]+[^\w.;]+){{0,4}}?(?:created|generated|written|downloaded|copied|made)\b"))


# -- the whole repository ----------------------------------------------------------------------------------------------

def made_by_commands(facts):
    """[parts of a path] some shell text of the repository writes, with the folders above it."""
    found = {}
    for _path, script, _folder in facts.shell_texts():
        for command in script.commands:
            for path in written_paths(command, facts.project.is_folder):
                parts = parts_of(path)
                for count in range(1, len(parts) + 1):
                    found[tuple(parts[:count])] = None
    return list(found)


def is_made(facts, path, least=1, from_root=False):
    """A command writes a path that can be this one, or a program names it. least: so many parts of the path must be named,
    for a folder whose own name is an ordinary word. from_root: the path starts at the root of the repository, dist/a is not a."""
    wanted = parts_of(path)
    if not wanted:
        return False
    sizes = range(min(least, len(wanted)), len(wanted) + 1 if from_root and "**" not in path else MAXIMUM_DEPTH)
    if any(len(parts) in sizes and agree(parts, wanted) for parts in facts.once("made_by_commands", lambda: made_by_commands(facts))):
        return True
    name = wanted[-1]
    if re.search(r"[*?\[]", name):
        return False
    return any(is_made_in_program(line, name, wanted, sizes) for line in facts.project.program_lines(name))


def is_told_in_documents(facts, path):
    """A document of the repository says how to make the file."""
    name = parts_of(path)[-1]
    found = facts.project.git("grep", "-hwF", "--untracked", "-e", name, "--", *DOCUMENTS)
    return any(tells_to_make(line, name) for line in found.splitlines())
