"""Two constants of one value that state one fact: changing one of them alone is a mistake. Part of the search for repeated constants (slots/api.py).

Equal values are mostly chance or two knobs tuned apart (PROBE_TIMEOUT = 5 of ffmpeg and of ffprobe). One fact is proven by what the names or the value say: two words
of the subject (RECEIPT_PRINTER_TIMEOUT), or one word of it and a value nothing else has ("billing:run_lock"); and both files are delivered together."""
import os
import re

from raccode.facts import SCRIPT_FOLDER_PATTERN
from raccode.model.base import last_part
from raccode.outside_callers import tracked_files
from raccode.slots.names import STANDARD_TEXTS, is_specific, words_of
from raccode.slots.vocabulary import is_ansible_module, is_frozen

# How much, how long, which attempt, what kind: said of anything
KNOB_WORDS = frozenset("""max min maximum minimum limit count size length len num number total default def timeout second sec s ms minute hour day time ttl interval delay backoff retry
    attempt batch chunk page per item byte kb mb char value key name url uri path dir file folder version api request response entry task job prefix suffix cache lifetime enabled
    threshold window rate level id type mode format base the of in for to is at on by and or a an str string text label tag after before until since from with status state kind role
    code source category event action stage field weight score async sync worker verified updated created date color colour other host port user algorithm encoding top k n every line progress step""".split())
KNOBS = frozenset(("max", "min", "maximum", "minimum", "timeout", "retry", "ttl", "delay", "interval", "size", "count"))
OWN_FILES = re.compile(r"(?:^|/)(?:Dockerfile[^/]*|[^/]*\.Dockerfile|pyproject\.toml|setup\.(?:py|cfg)|requirements[^/]*\.txt|metadata\.txt|package\.json|Pipfile)$")   # a folder that is built or installed alone
SETTINGS = re.compile(r"(?:^|/)(?:settings|configs?|conf)(?:/|\.py$)|(?:settings|config|conf|defaults|formats)[^/]*\.py$")   # read by a deployer or a framework, each name for itself
NOT_THE_PRODUCT = re.compile(r"(?:^|/)(?:demos?|examples?|samples?|docs?|templates?|benchmark(?:s|ing)?|notebooks?|experiments?|exercices?|exemples|tutorials?)(?:/|\.py$)|mock|fixture")
MAIN = re.compile(r"^if __name__ == ['\"]__main__['\"]", re.MULTILINE)
PINNED = frozenset(("version", "hash", "sha256", "sha", "digest", "checksum", "revision", "schema", "contract"))   # goes up in one part alone
CAPS = frozenset(("max", "min", "maximum", "minimum", "limit", "sample", "budget"))   # each part has a ceiling of its own
RULES_OF_TEXT = frozenset(("pattern", "regex", "re", "regexp"))   # what a name may look like: a rule for each kind of object, alike by chance
AGENT = re.compile(r"Mozilla/\d")
STANDARD_ADDRESS = re.compile(r"urn:|https?://(?:www\.)?(?:w3\.org|schemas\.\w+\.org|purl\.org|xmlns\.)")
TELLING_DIGITS = 4   # 6371.0 and 111320 are said of one thing, 0.125 of anything
MINIMUM_SUBJECT = 2
MINIMUM_TEXT = 8


def subject_of(name):
    return {word for word in words_of(last_part(name)) if word not in KNOB_WORDS and not word.isdigit()}


def knob_of(name):
    """What is set for the subject: DEFAULT_PROBE_TIMEOUT and PROBE_TIMEOUT are one knob, PROBE_RETRIES another."""
    return KNOBS.intersection(words_of(last_part(name)))


def is_telling_value(key):
    """A text only one thing is called; no number: 86400 and 1024 are everywhere."""
    return key[0] == "str" and len(key[1]) >= MINIMUM_TEXT and is_specific(key[1]) and key[1] not in STANDARD_TEXTS


class OneFact:
    def __init__(self, slots):
        self.slots = slots
        self._apart = None

    def of(self, one, others):
        """The definitions of `others` that state the same fact as the definition `one`."""
        if one.kind not in ("text", "number") or "." in one.name or not self._may_be_shared(one.file):
            return []
        return [other for other in others if "." not in other.name and other.file != one.file and self._says_the_same(one, other) and self._may_be_shared(other.file)
                and (is_telling_value(one.key) or not self._has_own_settings(one, other)) and self.go_together(one.file, other.file) and self._is_used(one) and self._is_used(other)]

    def _says_the_same(self, one, other):
        ours, theirs = subject_of(one.name), subject_of(other.name)
        shared = ours & theirs
        words = set(words_of(last_part(one.name))) | set(words_of(last_part(other.name)))
        if words & PINNED:
            return False
        if is_telling_value(one.key):
            if AGENT.match(one.key[1]) or STANDARD_ADDRESS.match(one.key[1]):
                return False                # each reader of a site has a disguise of its own; a namespace a standard has fixed never changes
            return bool(shared) and (words.isdisjoint(RULES_OF_TEXT) or ours <= theirs or theirs <= ours)
        if one.kind == "number" and len(str(one.key[-1]).strip("0.").replace(".", "")) < TELLING_DIGITS and not self._knows(one, other):
            return False                    # 50 results of one source and of another: each is tuned alone
        if words & CAPS and os.path.dirname(one.file) != os.path.dirname(other.file):
            return False
        return len(shared) >= MINIMUM_SUBJECT and (ours <= theirs or theirs <= ours) and knob_of(one.name) == knob_of(other.name)

    def _knows(self, one, other):
        """One of the two modules takes names from the other: they are parts of one work."""
        return other.file in self.slots.imported_files(one.file) or one.file in self.slots.imported_files(other.file)

    def _has_own_settings(self, one, other):
        """Both files set the same knobs of the subject, and at least one of them differs (LOCK_NAMESPACE next to LOCK_WAIT): two parts built alike."""
        theirs = {item.name: item.key for item in self.slots.index.defined(other.file)}
        return any(item.name in theirs and theirs[item.name] != item.key and subject_of(item.name) & subject_of(one.name) for item in self.slots.index.defined(one.file))

    def _may_be_shared(self, file):
        """A module other modules import: no program of its own, no settings, no sample."""
        source = self.slots.model.source(file)
        return not (SETTINGS.search(file) or NOT_THE_PRODUCT.search(file) or SCRIPT_FOLDER_PATTERN.search(file) or source.startswith("#!") or MAIN.search(source)
                    or is_frozen(self.slots.model, file) or is_ansible_module(source))

    def go_together(self, one, other):
        """Nothing between the two files and their common folder is built or installed alone, and one of them can import the other."""
        if self._apart is None:
            self._apart = {os.path.dirname(path) for path in tracked_files(os.getcwd()) if OWN_FILES.search(path)}
        if NOT_THE_PRODUCT.search(one) or NOT_THE_PRODUCT.search(other):
            return False
        common = os.path.commonpath([os.path.dirname(one) or ".", os.path.dirname(other) or "."]) if os.path.dirname(one) and os.path.dirname(other) else ""
        for file in (one, other):
            folder = os.path.dirname(file)
            while folder != common and folder:
                if folder in self._apart:
                    return False
                folder = os.path.dirname(folder)
        return any(self.slots.import_possible(*pair).possible for pair in ((one, other), (other, one)))

    def _is_used(self, item):
        """Read somewhere: a copy nobody reads is dead code, not a second source of the fact."""
        word = re.compile(r"\b{}\b".format(re.escape(item.name)))
        return len(word.findall(self.slots.model.source(item.file))) > 1 or any(
            file != item.file and all(other.name != item.name for other in self.slots.index.defined(file)) for file in self.slots.model.files_with(item.name))
