"""A text written out in JavaScript or TypeScript where the place takes the names of an enum or of an object of constants. An equal
text proves nothing; the place does: it is declared with the enum, or the very same place gets the constant elsewhere."""
import collections
import functools
import re

from raccode.core import CHECK, is_excluded, is_silent_rule, is_test_file, read_text, run_process
from raccode.rules.constants import SCRIPT_TEST_NAME_PATTERN
from raccode.script_modules import script_modules
from raccode.slots.names import is_specific

DECLARED_SCRIPT_PLACE, SAME_SCRIPT_PLACE = "USE_EXISTING_CONSTANT/declared-script-place", "USE_EXISTING_CONSTANT/same-script-place"
WRITTEN_BY_NAME = "USE_EXISTING_CONSTANT/script-written-by-name"
SAMPLE_CODE_PATTERN = re.compile(r"(?:^|/)(?:examples?|demos?|samples?|templates?|fixtures?|docs?|seeds?)/|\.stories\.")   # it shows what a user would write
# The default is another meaning than the value
DEFAULT_NAME_PATTERN = re.compile(r"^(?:default|fallback|initial|empty)|_(?:DEFAULT|FALLBACK|INITIAL)(?:_|$)", re.IGNORECASE)
MOST_FILES_OF_PLACE = 120   # that name one constant beside one place
SHOWN_LINES = 5
NO_USE_PATTERN = re.compile(r"\s*(?:import\b|export\s*(?:\*|\{)|//|/?\*|\}\s*from\b)")   # a line that uses nothing
KnownConstant = collections.namedtuple("KnownConstant", "rule vocabulary member seen")   # seen: file:line where the same place gets a constant, or how often each is written


def is_read_script(path):
    from raccode.clones.api import ScriptFiles
    return not is_test_file(path) and not is_excluded(path) and not SCRIPT_TEST_NAME_PATTERN.search(path) and not SAMPLE_CODE_PATTERN.search(path) and not ScriptFiles.leaves_out(path)


def script_facts(path):
    from raccode.slots.script_places import file_facts   # needs the packages of tree-sitter
    return file_facts(path)


@functools.lru_cache(maxsize=1)
def files_by_text(repository_index):
    """Text -> {file} with a member of an enum or an object of this text, one member on a line."""
    found = collections.defaultdict(set)
    for path, entry in repository_index.entries_by_file.items():
        if not path.endswith(".py"):
            for name, _, value in entry.get("constants", ()):
                if "." in name and isinstance(value, str):
                    found[value].add(path)
    return found


@functools.lru_cache(maxsize=4096)
def script_files_with(*words):
    """Script files that have every one of the words."""
    exit_code, output, _ = run_process(["git", "-c", "core.quotepath=off", "grep", "-l", "-z", "-I", "-w", "-F", "--untracked", "--all-match",
                                        *(part for word in words for part in ("-e", word)), "--", "*.ts", "*.tsx", "*.js", "*.jsx", "*.mts", "*.mjs"])
    return [path for path in output.split("\0") if path in script_modules().files and is_read_script(path)] if exit_code == 0 else []


@functools.lru_cache(maxsize=None)
def places_by_slot(path):
    """Slot -> the places of the file that are this one, in their order."""
    found = collections.defaultdict(list)
    for place in script_facts(path).places:
        for slot in dict.fromkeys(map(with_own_name, place.slots)):
            found[slot].append(place)
    return dict(found)


# ---- places ----
def with_own_name(slot):
    """A function or component the module exports as default has the name it is declared with."""
    if slot[0] not in ("text", "state") and slot[2].split(".")[0] == "default" and slot[1] in script_modules().files:
        name = script_facts(slot[1]).default_name
        return (slot[0], slot[1], name + slot[2][len("default"):], *slot[3:]) if name else slot
    return slot


def declared_with(slot):
    """(file, name) of the type the place is declared with, None when nothing says it."""
    files = script_modules().files
    if slot[0] == "type":
        return slot[1:3] if slot[3] == "" else script_facts(slot[1]).declared.get((slot[2], slot[3])) if slot[1] in files else None
    if slot[0] not in ("arg", "jsx") or slot[1] not in files:
        return None
    position, path = (slot[3], slot[4]) if slot[0] == "arg" else (0, "." + slot[3])
    declared = script_facts(slot[1]).declared
    if (slot[2], position, path) in declared:
        return declared[slot[2], position, path]
    owner = declared.get((slot[2], position, "")) if path else None
    return script_facts(owner[0]).declared.get((owner[1], path)) if owner and owner[0] in files else None


def vocabulary_of(home):
    """The enum, or the object of type Status = (typeof STATUS)[keyof typeof STATUS]."""
    if home is None or home[0] not in script_modules().files or is_excluded(home[0]):
        return None
    facts = script_facts(home[0])
    found = facts.vocabularies.get(facts.alias_of.get(home[1], home[1]))
    return found if found is not None and found.kind != "text" else None


def is_checked_union(home):
    """'a' | 'b': the compiler knows every text of the place, and the constant is only another way to write one."""
    return home == ("", "union") or home is not None and home[0] in script_modules().files and home[1] in script_facts(home[0]).unions


def is_declared_by_project(slot):
    return slot[1] in script_modules().files and slot[2].split(".")[0].split("@")[0] in script_facts(slot[1]).top


def word_of(slot):
    """What a file must have to write into this place."""
    path = slot[-1].replace("[]", "").rsplit(".", 1)[-1] if isinstance(slot[-1], str) else ""
    return path or slot[2].split("@")[0].rsplit(".", 1)[-1]


def names_values(vocabulary):
    """STATUS = {PAID: 'paid'}, no table from one thing to another."""
    if vocabulary.kind == "enum":
        return True
    if re.search(r"(?:_|[a-z])(?:BY|By|TO|To)(?:_|[A-Z])", vocabulary.name):   # SCOPE_BY_TARGET
        return False
    plain = [[re.sub(r"[^a-z0-9]", "", text.lower()) for text in pair] for pair in vocabulary.members.items()]
    return sum(name == text or len(text) > 2 and (name in text or text in name) for name, text in plain) * 2 >= len(plain)


# ---- the constant of a text ----
def known_constant(path, place, candidates):
    for slot in map(with_own_name, place.slots):
        home = declared_with(slot)
        vocabulary = vocabulary_of(home)
        if vocabulary is not None:
            member = member_with(vocabulary, place.value)
            if not member or not is_offered_constant(path, vocabulary, member) or not is_importable_constant(path, vocabulary):
                return None
            # The compiler checks a text against the type of an object: there it is the habit of the project that counts
            is_habit = vocabulary.kind == "enum" or same_place_with(path, slot, vocabulary, place, is_only_equal=False)
            return KnownConstant(DECLARED_SCRIPT_PLACE, vocabulary, member, None) if is_habit else None
        is_stored = slot[0] == "arg" and slot[1] == "" and slot[2] in ("localStorage", "sessionStorage")
        if slot[0] == "jsx" or is_checked_union(home) or "[]" in str(slot[-1]) \
                or not is_stored and slot[0] not in ("text", "state") and not is_declared_by_project(slot):
            continue
        is_only_equal = home == ("", "string") or slot[0] == "arg" and not is_stored
        found = []
        for vocabulary in candidates(place.value):
            member = member_with(vocabulary, place.value)
            if member and names_values(vocabulary) and is_offered_constant(path, vocabulary, member):
                seen = same_place_with(path, slot, vocabulary, place, is_only_equal)
                if seen:
                    found.append(KnownConstant(SAME_SCRIPT_PLACE, vocabulary, member, seen))
        if len(found) == 1 and is_importable_constant(path, found[0].vocabulary):   # it reads the imports of the whole project: last
            return found[0]
        if found:
            return None   # query({status: ...}) of many things: the place has no vocabulary of its own
    return None


def member_with(vocabulary, text):
    return next((name for name, value in vocabulary.members.items() if value == text), None)


def is_at_hand(path, vocabulary):
    return vocabulary.file == path or vocabulary.name in script_facts(path).imported


def is_offered_constant(path, vocabulary, member):
    return not DEFAULT_NAME_PATTERN.search(vocabulary.name) and not DEFAULT_NAME_PATTERN.search(member) \
        and (is_at_hand(path, vocabulary) or vocabulary.name in script_facts(vocabulary.file).exported)


def is_importable_constant(path, vocabulary):
    modules = script_modules()
    if is_at_hand(path, vocabulary) or vocabulary.file in modules.imports(path):
        return True
    folders = [modules.package_folder(one) for one in (path, vocabulary.file)]
    return (folders[0] == folders[1] or modules.imported_between(*(folder or "" for folder in folders)) > 0) and modules.may_import(path, vocabulary.file)


def same_place_with(path, slot, vocabulary, place, is_only_equal):
    """Where the very same place gets a name of the vocabulary: of this text, or of another one when is_only_equal is False. None when the
    project writes texts there more often than names: that is its habit."""
    is_local = slot[0] in ("text", "state")
    files = [path] if is_local else script_files_with(vocabulary.name, word_of(slot))
    if len(files) > MOST_FILES_OF_PLACE:
        return None
    equal, other = [], []
    for file in files:
        for one in places_by_slot(file).get(slot, ()):
            if one.constant is not None and one.constant[:2] == (vocabulary.file, vocabulary.name) and one.constant[2] in vocabulary.members \
                    and (file, one.line) != (path, place.line):
                (equal if vocabulary.members[one.constant[2]] == place.value else other).append("{}:{}".format(file, one.line))
    uses = equal if is_only_equal else equal + other
    if not uses:
        return None
    files = [path] if is_local else sorted({*files, *script_files_with(place.value, word_of(slot))})
    if len(files) > MOST_FILES_OF_PLACE:
        return None
    texts = set(vocabulary.members.values())
    written = {(file, one.line) for file in files for one in places_by_slot(file).get(slot, ()) if one.constant is None and one.value in texts}
    return uses[0] if len(equal + other) >= len(written) else None


# ---- the habit of the project ----
@functools.lru_cache(maxsize=1)
def files_by_single_text(repository_index):
    """Text -> {file} with a constant that is this text alone. Only texts of their own: several words, or a sign that no plain word has."""
    found = collections.defaultdict(set)
    for path, entry in repository_index.entries_by_file.items():
        if not path.endswith(".py"):
            for name, _, value in entry.get("constants", ()):
                if "." not in name and isinstance(value, str) and is_specific(value):
                    found[value].add(path)
    return found


@functools.lru_cache(maxsize=None)
def counts_of(vocabulary_file, name):
    """({(file, line)} where the project writes the names of the vocabulary, the same with its texts), None when it is too much to read."""
    vocabulary = script_facts(vocabulary_file).vocabularies[name]
    named_pattern = re.compile(r"(?<![\w$.]){}{}".format(re.escape(name), r"(?![\w$])" if vocabulary.kind == "text" else r"(?:\.\w|\[['\"])"))
    files = script_files_with(name)
    if len(files) > MOST_FILES_OF_PLACE:
        return None
    named, plain = set(), set()
    for file in files:
        if file == vocabulary_file or name in script_facts(file).imported:
            named |= rows_that_hold(file, named_pattern, vocabulary)
    for text in set(vocabulary.members.values()):
        files = script_files_with(text) if text.strip() else []
        if len(files) > MOST_FILES_OF_PLACE:
            return None
        written = re.compile(r"""(['"`]){}\1""".format(re.escape(text)))
        for file in files:
            plain |= rows_that_hold(file, written, vocabulary)
    return named, plain


def rows_that_hold(file, pattern, vocabulary):
    """The lines of code with the pattern: not those of the definition, no imports, exports and comments."""
    own = range(vocabulary.line, vocabulary.end_line + 1) if file == vocabulary.file else ()
    return {(file, number) for number, row in enumerate((read_text(file) or "").split("\n"), 1)
            if number not in own and pattern.search(row) and not NO_USE_PATTERN.match(row)}


def is_habit(path, vocabulary):
    """(places with a name, with a text) when the names are the rule, and not only in the module of the constant: nobody has decided to share that one."""
    counts = counts_of(vocabulary.file, vocabulary.name)
    if counts is None or len(counts[0]) <= len(counts[1]) or path != vocabulary.file and all(file == vocabulary.file for file, _ in counts[0]):
        return None
    return len(counts[0]), len(counts[1])


def constant_by_habit(path, place, candidates, singles):
    """The text stands where the project puts a name of the vocabulary, or it is the text of one constant alone and of nothing else."""
    if place.is_key:
        return None
    found = []
    for vocabulary in candidates(place.value):
        member = member_with(vocabulary, place.value)
        if member and names_values(vocabulary) and is_offered_constant(path, vocabulary, member) and any(
                slot[0] != "jsx" and not is_checked_union(declared_with(slot)) and same_place_with(path, slot, vocabulary, place, is_only_equal=False)
                for slot in map(with_own_name, place.slots)):
            found.append((vocabulary, member))
    if not found and not candidates(place.value):
        found = [(vocabulary, "") for vocabulary in singles(place.value) if is_offered_constant(path, vocabulary, vocabulary.name)]
    if len(found) != 1:
        return None
    vocabulary, member = found[0]
    counts = is_habit(path, vocabulary)
    return KnownConstant(WRITTEN_BY_NAME, vocabulary, member, counts) if counts and is_importable_constant(path, vocabulary) else None


# ---- findings ----
def constants_in(path, lines, repository_index):
    """[(line, text, KnownConstant)] of the lines of a file."""
    by_text = files_by_text(repository_index)

    @functools.lru_cache(maxsize=None)
    def candidates(text):
        return [vocabulary for file in sorted(by_text.get(text, ())) if file in script_modules().files and is_read_script(file)
                for vocabulary in script_facts(file).vocabularies.values() if vocabulary.kind != "text" and text in vocabulary.members.values()]

    by_single_text = files_by_single_text(repository_index)

    @functools.lru_cache(maxsize=None)
    def singles(text):
        return [vocabulary for file in sorted(by_single_text.get(text, ())) if file in script_modules().files and is_read_script(file)
                for vocabulary in script_facts(file).vocabularies.values() if vocabulary.kind == "text" and vocabulary.members[""] == text]

    found, looks_for_habit = [], not is_silent_rule(WRITTEN_BY_NAME)
    for place in script_facts(path).places:
        if place.value is None or len(place.value) < 2 or place.line not in lines:
            continue
        known = constant_by_habit(path, place, candidates, singles) if looks_for_habit else None
        known = known or place.slots and known_constant(path, place, candidates)
        if known and not is_silent_rule(known.rule) and not is_definition(path, place, known.vocabulary):
            found.append((place.line, place.value, known))
    return found


def is_definition(path, place, vocabulary):
    return vocabulary.file == path and vocabulary.line <= place.line <= vocabulary.end_line


def check_script_places(file_path, source_text, changed_lines, repository_index, findings):
    if is_silent_rule(DECLARED_SCRIPT_PLACE, SAME_SCRIPT_PLACE, WRITTEN_BY_NAME) or not is_read_script(file_path) or file_path not in script_modules().files:
        return
    from raccode.clones.script import missing_packages
    if missing_packages():
        return   # the search for copies says so
    by_vocabulary = collections.defaultdict(list)
    for line, text, known in constants_in(file_path, changed_lines, repository_index):
        by_vocabulary[known.rule, known.vocabulary.file, known.vocabulary.name].append((line, text, known))
    for (rule, file, name), rows in by_vocabulary.items():
        line, _, first = rows[0]
        written = "; ".join(dict.fromkeys("'{}' (line {}) is {}".format(text, at, written_name(known)) for at, text, known in rows[:SHOWN_LINES]))
        more = "" if len(rows) <= SHOWN_LINES else " and {} more".format(len(rows) - SHOWN_LINES)
        fix = "write the name of the constant{}".format("" if is_at_hand(file_path, first.vocabulary) else ", import {} from {}".format(name, file))
        message = "{}{} of {}:{}".format(written, more, file, first.vocabulary.line)
        if rule == WRITTEN_BY_NAME:
            findings.add(CHECK, file_path, line, "USE_EXISTING_CONSTANT",
                         "{}: the project writes the name in {} places and the text in {}.".format(message, *first.seen), fix, sub_rule="script-written-by-name")
        elif rule == DECLARED_SCRIPT_PLACE:
            findings.add(CHECK, file_path, line, "USE_EXISTING_CONSTANT", message + ": the place is declared with it.", fix, sub_rule="declared-script-place")
        else:
            findings.add(CHECK, file_path, line, "USE_EXISTING_CONSTANT", "{}: the same place gets {} at {}.".format(message, name, first.seen), fix,
                         sub_rule="same-script-place")


def written_name(known):
    member = known.member
    if not member:
        return known.vocabulary.name
    is_name = re.fullmatch(r"[\w$]+", member) and not member[0].isdigit()
    return ("{}.{}" if is_name else "{}['{}']").format(known.vocabulary.name, member)
