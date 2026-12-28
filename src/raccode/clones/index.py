"""Functions of a project with their features, kept between runs, and the search of candidate pairs (a module of
clones/api.py)."""
import array
import collections
import functools
import itertools
import json
import math
import os
import subprocess
import sys

from raccode.runtime import source_hash
from raccode.clones.graph import ValueGraph, depth_of, graph_features
from raccode.clones.shape import LEAST_NODES, shape_of, words_of_heads
from raccode.clones.tree import flat_heads, tree_numbers

CACHE_FORMAT = 5
FILES_READ_AGAIN = 12   # up to so many changed files are read again by each run: that is faster than to write the cache of a big project
KEPT_FILES = 48   # files whose functions stay as they were read, each with its syntax tree
KEPT_NODES = 1_500_000   # of the statement trees that stay in memory: a candidate is compared with many others
FEW_PROBES = 0.1   # up to this share of the functions every feature of a probe is looked up, above it the rare ones
DEEP = 2   # from this depth a feature is an expression, not a name with what it is read from
ALMOST = 1 - 1e-9   # sums of the same numbers in another order: Pair.is_candidate decides
FIRST_FEATURES = 16   # so many features of a function are weighed before all of them
RARE_FUNCTIONS = 25   # a feature so many functions have or fewer says that two of them share a piece of work
NAMED, BARE = 0, 1   # features with names and values, features of the bare shape
SHAPES, WORDS = 2, 3   # what only clones/worth.py asks: statements without literals, names and constants


FILES_FOR_READERS = 400   # so many files to read are worth the start of further processes
MOST_READERS = 4
READER_START = "import sys; sys.path[:] = {!r}; from raccode.clones.api import read_part; read_part()"


def read_by_many(paths, language_name, cache_path):
    """The features of many files, read by several processes: each writes a part in the format of the cache. A part that did
    not come is read by this process. Started as programs: a process of the review may have no workers, and Windows has no fork."""
    count, readers, found = min(MOST_READERS, os.cpu_count() or 1), [], {}
    if count < 2:
        return found
    try:
        for number in range(count):
            part = "{}.{}.part{}".format(cache_path, os.getpid(), number)
            readers.append((part, subprocess.Popen([sys.executable, "-c", READER_START.format([place for place in sys.path if place]), language_name, part],
                                                   stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)))
            readers[-1][1].stdin.write(json.dumps(paths[number::count]).encode("utf-8"))
            readers[-1][1].stdin.close()
        for part, reader in readers:
            reader.wait()
            found.update(Index.read_cache(part)[0])
    except OSError:   # no processes here (sandbox)
        pass
    finally:
        for part, reader in readers:
            if reader.poll() is None:
                reader.kill()
                reader.wait()
            if os.path.exists(part):
                os.remove(part)
    return found


def first_of_each(entries, keys=None):
    """Key -> the first of the functions with the same statements; keys: only of these."""
    found = {}
    for entry in entries:
        if entry.key not in found and (keys is None or entry.key in keys):
            found[entry.key] = entry
    return found


class Entry:
    """What is kept of a function (or of the fields of a class, kind "class") between runs."""
    __slots__ = ("file", "name", "line", "end_line", "kind", "owner", "is_nested", "marks", "nodes", "steps", "key",
                 "features", "weights", "tree")
    KEPT = ("name", "line", "end_line", "kind", "owner", "is_nested", "marks", "nodes", "steps", "key")

    def __init__(self, file, values, features):
        self.file, self.features, self.weights = file, features, None
        self.tree = None   # the statements of a version that is not in the files
        for name, value in zip(self.KEPT, values):
            setattr(self, name, value)

    def kept_values(self):
        return [getattr(self, name) for name in self.KEPT]

    @property
    def short_name(self):
        return self.name.rsplit(".", 1)[-1]


def entry_of(unit):
    nodes, steps, key = tree_numbers(unit.steps)
    features = [array.array("q", numbers) for numbers in graph_features(ValueGraph(unit.parameters, unit.steps))]
    features.extend(array.array("q", numbers) for numbers in told_of_project(unit.steps, nodes))
    return Entry(unit.file, (unit.name, unit.line, unit.end_line, unit.kind, unit.owner, unit.is_nested,
                             sorted(unit.marks), nodes, steps, key), features)


def told_of_project(steps, nodes):
    """(shapes of the statements, names and constants) of a function, nothing for one that is too small to count."""
    if nodes < LEAST_NODES:
        return (), ()
    heads = flat_heads(steps)
    return sorted({shape_of(head.node) for head in heads}), sorted(words_of_heads(heads))


def reason_of(error):
    """Why a file was not read, in a few words."""
    if isinstance(error, SyntaxError):
        return "line {}: {}".format(error.lineno or 1, error.msg)
    if isinstance(error, RecursionError):
        return "too deeply nested"
    return getattr(error, "strerror", None) or str(error) or type(error).__name__


class Index:
    """The functions of the files of one language: the rare words of another one say nothing here.
    language.read(path): (units, classes) of a file, classes: [[name, line, end line, names of the bases], ...]; it raises
    an error for a file it cannot read. failures: such a file -> why; its functions are not compared."""

    def __init__(self, files, language, cache_path=None, maximum_read=None, is_part=False):
        """maximum_read: with more files than that to read anew the index stays empty (is_unread). is_part: only to write the
        features of these files (read_by_many)."""
        self.files, self.language, self.kept_units = files, language, collections.OrderedDict()
        self.kept_steps, self.kept_nodes = collections.OrderedDict(), 0   # id of an entry -> (entry, its statements), the last asked at the end
        self.unit_places = {}   # path -> {(line, name, kind): unit} of the kept files
        self.entries_by_file, self.classes_by_file, self.failures, self.cache_path = {}, {}, {}, cache_path
        self.changed = {}   # base commit -> functions changed since then
        self.spent, self.uncompared = collections.Counter(), collections.Counter()   # clones/api.py, is_affordable
        cached, counted = self.read_cache(cache_path)
        stamps = self.load(cached, cache_path, maximum_read, is_part)
        self.is_unread, self.frequency = stamps is None, None
        self.entries = [entry for path in files for entry in self.entries_by_file.get(path, ())]
        if is_part:
            self.write_cache(cache_path, stamps, None)
            return
        if self.is_unread:
            return
        read_again = {path for path in {*cached, *self.entries_by_file} if path not in cached or path not in self.entries_by_file
                      or cached[path][1] is not self.entries_by_file[path]}
        functions, self.frequency = (counted and self.counted_again(cached, counted, read_again)) or self.counted_anew()
        if cache_path and (counted is None or len(read_again) > FILES_READ_AGAIN):
            self.write_cache(cache_path, stamps, functions)
        self.rarities = [math.log((functions + 1) / (count + 1)) + 0.01 for count in range(functions + 1)]
        self.pair_rarity = self.rarities[min(2, functions)]   # of a feature two functions have
        self.weak = []   # likely copies clones/worth.py leaves out: Finding of clones/api.py
        self.doubted = []   # copies the report only counts, --weak lists them: seldom worth one function (is_hardly_worth_joining of clones/proven.py)
        self.counts = {}   # SHAPES, WORDS or "names" -> how many functions have it, "entries by name" -> them; made when somebody asks

    # ---- how many functions have a feature ----
    def counted_anew(self):
        """(number of different functions, (counts of the named features, of the bare ones))"""
        once = first_of_each(self.entries)   # twenty literal copies are one function: their words are not common for that
        return len(once), tuple(collections.Counter(itertools.chain.from_iterable(
            [entry.features[kind] for entry in once.values()])) for kind in (NAMED, BARE))

    def counted_again(self, cached, counted, read_again):
        """The same from the counts of the cache: only functions of files that changed since then are taken out and put in.
        None when that is most of the project."""
        functions, *counts = counted
        old = [entry for path in read_again if path in cached for entry in cached[path][1]]
        new = [entry for path in read_again for entry in self.entries_by_file.get(path, ())]
        if (len(old) + len(new)) * 4 > len(self.entries):
            return None
        frequency = []
        for features, times in counts:
            frequency.append(collections.Counter())
            dict.update(frequency[-1], zip(features, times))
        keys = {entry.key for entry in (*old, *new)}
        before = first_of_each((entry for _, entries, *_ in cached.values() for entry in entries), keys) if keys else {}
        after = first_of_each(self.entries, keys) if keys else {}
        for kind, numbers in zip((NAMED, BARE), frequency):
            for entry in before.values():
                numbers.subtract(entry.features[kind])
            for entry in after.values():
                numbers.update(entry.features[kind])
        return functions + len(after) - len(before), tuple(frequency)

    # ---- features of every file, kept between runs ----
    def load(self, cached, cache_path, maximum_read, is_part):
        """Path -> [size, time] of the files, None when more of them are to be read than allowed. What the cache does not have is read."""
        stamps, read = {}, 0
        unread = [path for path in self.files if path not in cached] if cache_path and maximum_read is None and not is_part else []
        if len(unread) >= FILES_FOR_READERS:
            cached = {**cached, **read_by_many(unread, self.language.name, cache_path)}
        for path in self.files:
            try:
                status = os.stat(path)
            except OSError as error:
                self.failures[path] = reason_of(error)
                continue
            stamps[path] = [status.st_size, status.st_mtime_ns]
            if path in cached and cached[path][0] == stamps[path]:
                self.entries_by_file[path], self.classes_by_file[path], failure = cached[path][1:]
                self.failures.update({path: failure} if failure else {})
                continue
            read += 1
            if maximum_read is not None and read > maximum_read:
                return None
            units, classes = self.units(path)
            self.entries_by_file[path], self.classes_by_file[path] = [entry_of(unit) for unit in units], classes
        return stamps

    @staticmethod
    def cache_key():
        """Features made by another version of these modules or of Python are never read. clones.api: the readers of the
        languages, which it hands in, and all they call."""
        return [CACHE_FORMAT, sys.version_info[0], sys.version_info[1], sys.hash_info.width, sys.byteorder,
                source_hash("clones.api")]

    @classmethod
    def read_cache(cls, cache_path):
        """(path -> (stamp, functions, classes, failure), (number of functions, (features, their counts) of the named ones, of
        the bare ones) or None). The first line is JSON (key, files, counts), then come the features of all functions one after
        another, then the counts."""
        cached, numbers, counted = {}, array.array("q"), None
        try:
            with open(cache_path, "rb") as cache_file:
                head = json.loads(cache_file.readline())
                if head["key"] != cls.cache_key():
                    return {}, None
                numbers.frombytes(cache_file.read(head["features"] * numbers.itemsize))
                if head["counts"]:
                    functions, *lengths = head["counts"]
                    counted = [functions]
                    for length in lengths:
                        counted.append((array.array("q"), array.array("I")))
                        for part in counted[-1]:
                            part.fromfile(cache_file, length)
        except (OSError, TypeError, ValueError, KeyError, EOFError):
            return {}, None
        position = 0
        for path, stamp, kept, classes, failure in head["files"]:
            entries = []
            for *values, lengths in kept:
                features = []
                for length in lengths:
                    features.append(numbers[position:position + length])
                    position += length
                entries.append(Entry(path, values, features))
            cached[path] = (stamp, entries, classes, failure)
        return (cached, counted) if position == len(numbers) else ({}, None)

    def write_cache(self, cache_path, stamps, functions):
        """functions: how many different ones are counted in self.frequency, None: nothing is counted."""
        counts = [] if functions is None else [{feature: count for feature, count in numbers.items() if count} for numbers in self.frequency]
        head = {"key": self.cache_key(), "features": sum(len(numbers) for entry in self.entries for numbers in entry.features),
                "counts": counts and [functions, *map(len, counts)], "files": [
            [path, stamps[path], [[*entry.kept_values(), [*map(len, entry.features)]] for entry in entries],
             self.classes_by_file[path], self.failures.get(path)] for path, entries in self.entries_by_file.items()]}
        temporary_path = "{}.{}.tmp".format(cache_path, os.getpid())
        try:
            with open(temporary_path, "wb") as cache_file:
                cache_file.write(json.dumps(head, separators=(",", ":")).encode("utf-8") + b"\n")
                for entries in self.entries_by_file.values():
                    for entry in entries:
                        for numbers in entry.features:
                            cache_file.write(numbers.tobytes())
                for numbers in counts:
                    array.array("q", numbers.keys()).tofile(cache_file)
                    array.array("I", numbers.values()).tofile(cache_file)
            os.replace(temporary_path, cache_path)
        except OSError:
            if os.path.exists(temporary_path):
                os.remove(temporary_path)

    # ---- statement trees ----
    def units(self, path):
        kept = self.kept_units.get(path)
        if kept is None:
            try:
                kept = self.language.read(path)
            except (OSError, SyntaxError, ValueError, RecursionError) as error:
                kept, self.failures[path] = ([], []), reason_of(error)
            self.kept_units[path] = kept
            if len(self.kept_units) > KEPT_FILES:
                self.unit_places.pop(self.kept_units.popitem(last=False)[0], None)
        return kept

    def steps(self, entry):
        if entry.tree is not None:
            return entry.tree
        kept = self.kept_steps.get(id(entry))
        if kept is not None:
            self.kept_steps.move_to_end(id(entry))
            return kept[1]
        unit = self.unit(entry)
        steps = unit.steps if unit is not None else []
        self.kept_steps[id(entry)] = entry, steps
        self.kept_nodes += entry.nodes
        while self.kept_nodes > KEPT_NODES and len(self.kept_steps) > 1:
            self.kept_nodes -= self.kept_steps.popitem(last=False)[1][0].nodes
        return steps

    def unit(self, entry):
        units = self.units(entry.file)[0]
        places = self.unit_places.get(entry.file)
        if places is None:
            places = self.unit_places[entry.file] = {}
            for unit in units:
                places.setdefault((unit.line, unit.name, unit.kind), unit)
        return places.get((entry.line, entry.name, entry.kind))

    # ---- what is common in the project ----
    def functions(self):
        return [entry for entry in self.entries if entry.kind != "class" and entry.nodes >= LEAST_NODES]

    @functools.cached_property
    def function_count(self):
        return len(self.functions())

    def count_of(self, kind, number):
        """How many functions have this shape or word; at least one: somebody asks because of a function that has it."""
        if kind not in self.counts:
            self.counts[kind] = collections.Counter(
                number for entry in self.functions() for number in entry.features[kind])
        return self.counts[kind][number] or 1

    def name_count(self, name):
        """How many functions and methods are called so."""
        if "names" not in self.counts:
            self.counts["names"] = collections.Counter(entry.short_name for entry in self.functions())
        return self.counts["names"][name]

    def functions_named(self, name):
        """The functions and methods with that name, small ones too."""
        if "entries by name" not in self.counts:
            named = self.counts["entries by name"] = collections.defaultdict(list)
            for entry in self.entries:
                if entry.kind != "class":
                    named[entry.short_name].append(entry)
        return self.counts["entries by name"].get(name, ())

    # ---- weights ----
    def weight_of(self, kind, features):
        """A feature few functions have says more: the logarithm of the share of the functions with it."""
        frequency, rarities = self.frequency[kind], self.rarities
        return sum(map(rarities.__getitem__, map(frequency.__getitem__, features)))

    @functools.cached_property
    def least_weights(self):
        """What the named features of each function weigh at least: a few of them say for nearly every pair that the function
        weighs too much to stand inside the other one."""
        return [self.weight_of(NAMED, entry.features[NAMED][:FIRST_FEATURES]) * ALMOST for entry in self.entries]

    def weights(self, entry):
        if entry.weights is None:
            entry.weights = tuple(self.weight_of(kind, entry.features[kind]) for kind in (NAMED, BARE))
        return entry.weights


class Pair:
    """Two functions and how much of their features they share: score, bare_score (weighted Jaccard, 0-1), own_part and
    other_part (share of the weight of each side), rare (what they share and few functions have, counted in features no
    third function has: the same number in a small and in a large project), deep (the part of it that is whole
    expressions, not single names)."""
    __slots__ = ("own", "other", "score", "bare_score", "own_part", "other_part", "rare", "deep", "match", "is_alone", "level",
                 "is_rewritten", "is_short")   # the last four: clones/api.py, find_copies

    def __init__(self, own, other, shared, rare, deep, own_weights, other_weights):
        self.own, self.other, self.match, self.rare, self.deep, self.is_alone, self.level = own, other, None, rare, deep, True, 0
        self.is_rewritten = self.is_short = False
        self.score, self.bare_score = (
            shared[kind] / ((own_weights[kind] + other_weights[kind] - shared[kind]) or 1) for kind in (NAMED, BARE))
        self.own_part = shared[NAMED] / (own_weights[NAMED] or 1)
        self.other_part = shared[NAMED] / (other_weights[NAMED] or 1)

    def is_candidate(self, limits):
        """Close as a whole, close in shape, one inside the other, or with a rare piece in common. Two long functions
        share rare names by chance, the more the longer they are, but not rare expressions."""
        return self.score >= limits["candidate_score"] or self.bare_score >= limits["candidate_bare_score"] \
            or max(self.own_part, self.other_part) >= limits["candidate_part"] \
            or self.rare >= limits["candidate_rare"] and self.deep >= min(
                self.own.nodes * self.other.nodes / limits["chance_nodes"], limits["candidate_deep"])


def compare(index, own, other, own_sets=None):
    own_sets = own_sets or [set(features) for features in own.features]
    named, bare = (own_sets[kind].intersection(other.features[kind]) for kind in (NAMED, BARE))
    frequency = index.frequency[NAMED]
    rare = [feature for feature in named if frequency[feature] <= RARE_FUNCTIONS]
    return Pair(own, other, (index.weight_of(NAMED, named), index.weight_of(BARE, bare)),
                index.weight_of(NAMED, rare) / index.pair_rarity,
                index.weight_of(NAMED, [feature for feature in rare if depth_of(feature) >= DEEP]) / index.pair_rarity,
                index.weights(own), index.weights(other))


def candidate_pairs(index, probes, limits, least_nodes=0):
    """Pairs of a probe with any function of the project that are worth a common template (Pair.is_candidate). Two
    probes make one pair. A probe may be a function that is not in the index: an older version. least_nodes: a smaller
    function is no partner; "return self" is a part of thousands."""
    positions = {id(entry): position for position, entry in enumerate(index.entries)}
    probe_positions = {positions[id(entry)] for entry in probes if id(entry) in positions}
    probes = sorted(probes, key=lambda entry: positions.get(id(entry), len(positions)))
    if len(probes) <= FEW_PROBES * len(index.entries):
        found_near = pairs_by_all_features(index, probes, limits, least_nodes)
    else:
        found_near = pairs_by_rare_features(index, probes, limits, least_nodes)
    for own, near in found_near:
        own_position = positions.get(id(own), len(positions))
        for other_position, pair_with in near:
            if other_position != own_position and not (other_position in probe_positions and other_position > own_position):
                pair = pair_with(other_position)
                if pair.is_candidate(limits):
                    yield pair


def pairs_by_all_features(index, probes, limits, least_nodes):
    """Everything each probe shares with every function, summed feature by feature: exact and fast for few probes. Nearly
    every function shares something with a probe, so the limits are asked of the plain sums before a Pair is made."""
    entries, postings = index.entries, []
    least_rare, part = limits["candidate_rare"] * index.pair_rarity * ALMOST, limits["candidate_part"] * ALMOST
    # shared / (own + other - shared) >= limit
    scores = [limit / (1 + limit) * ALMOST for limit in (limits["candidate_score"], limits["candidate_bare_score"])]
    for kind in (NAMED, BARE):
        wanted = set().union(*[probe.features[kind] for probe in probes])
        places = collections.defaultdict(list)
        for position, entry in enumerate(entries):
            if entry.nodes >= least_nodes:
                for feature in wanted.intersection(entry.features[kind]):
                    places[feature].append(position)
        postings.append(places)
    for own in probes:
        sums, rare, deep = [], collections.defaultdict(float), collections.defaultdict(float)
        for kind in (NAMED, BARE):
            shared, frequency = collections.defaultdict(float), index.frequency[kind]
            for feature in own.features[kind]:
                weight = index.rarities[frequency[feature]]
                is_rare = kind == NAMED and frequency[feature] <= RARE_FUNCTIONS
                is_deep = is_rare and depth_of(feature) >= DEEP
                for position in postings[kind].get(feature, ()):
                    shared[position] += weight
                    if is_rare:
                        rare[position] += weight
                    if is_deep:
                        deep[position] += weight
            sums.append(shared)

        def pair_with(position, own=own, sums=sums, rare=rare, deep=deep):
            return Pair(own, entries[position], (sums[NAMED].get(position, 0), sums[BARE].get(position, 0)),
                        rare.get(position, 0) / index.pair_rarity, deep.get(position, 0) / index.pair_rarity,
                        index.weights(own), index.weights(entries[position]))
        near = {position for position, weight in rare.items() if weight >= least_rare}
        for kind in (NAMED, BARE):
            # what a function shares is no more than it weighs: most are out before their own weight is asked
            mine, score = index.weights(own)[kind], scores[kind]
            near.update([position for position, weight in sums[kind].items() if weight >= score * (mine + weight * ALMOST)
                         and weight >= score * (mine + index.weights(entries[position])[kind])])
            if kind == NAMED:
                least = index.least_weights
                near.update([position for position, weight in sums[kind].items() if weight >= part * mine
                             or weight >= part * least[position] and weight >= part * index.weights(entries[position])[kind]])
        yield own, [(position, pair_with) for position in sorted(near)]


def pairs_by_rare_features(index, probes, limits, least_nodes):
    """For many probes: only pairs that can be candidates are compared.

    Prefix filter: a pair that shares this part of the weight of the other side shares one of its rarest features, taken
    until less than that part is left."""
    entries = index.entries
    postings = [prefix_postings(index, NAMED, limits["candidate_score"], least_nodes),
                prefix_postings(index, BARE, limits["candidate_bare_score"], least_nodes)]
    # what a pair shares of the features few functions have is summed, of the others it shares no more than the shorter side has
    places, common = [collections.defaultdict(list) for _ in postings], [[], []]
    for kind in (NAMED, BARE):
        frequency = index.frequency[kind]
        for position, entry in enumerate(entries):
            few = [feature for feature in entry.features[kind] if frequency[feature] <= RARE_FUNCTIONS]
            common[kind].append(index.weights(entry)[kind] - index.weight_of(kind, few))
            for feature in few if entry.nodes >= least_nodes else ():
                places[kind][feature].append(position)
    common_named, common_bare = common
    named_weights, bare_weights = ([index.weights(entry)[kind] for entry in entries] for kind in (NAMED, BARE))
    holders = holders_of_first_features(index, probes, limits["candidate_part"], least_nodes)
    least = limits["candidate_rare"] * index.pair_rarity
    scores, part = [limits["candidate_score"] * ALMOST, limits["candidate_bare_score"] * ALMOST], limits["candidate_part"] * ALMOST
    for own in probes:
        found, few = set(), [collections.defaultdict(float), collections.defaultdict(float)]
        own_sets = [set(features) for features in own.features]
        own_common = [0.0, 0.0]
        for feature in first_features(index, own, NAMED, limits["candidate_part"]):   # all of this one can stand in a far longer one
            found.update(holders[feature])
        for kind in (NAMED, BARE):
            frequency = index.frequency[kind]
            for feature in own.features[kind]:
                found.update(postings[kind].get(feature, ()))
                weight = index.rarities[frequency[feature]]
                if frequency[feature] > RARE_FUNCTIONS:
                    own_common[kind] += weight
                for position in places[kind].get(feature, ()):
                    few[kind][position] += weight
        rare, few_bare = few
        found.update(position for position, weight in rare.items() if weight >= least)
        own_named, own_bare = index.weights(own)
        near = []
        for position in sorted(found):   # millions of them: no for a pair that is no candidate even if it shares all it can
            shared = rare.get(position, 0)
            if shared >= least * ALMOST:
                near.append(position)
                continue
            most, weight = common_named[position], named_weights[position]
            shared += own_common[NAMED] if own_common[NAMED] < most else most
            if shared >= scores[NAMED] * (own_named + weight - shared) or shared >= part * (own_named if own_named < weight else weight):
                near.append(position)
                continue
            most = common_bare[position]
            shared = few_bare.get(position, 0) + (own_common[BARE] if own_common[BARE] < most else most)
            if shared >= scores[BARE] * (own_bare + bare_weights[position] - shared):
                near.append(position)

        def pair_with(position, own=own, own_sets=own_sets):
            return compare(index, own, entries[position], own_sets)
        yield own, [(position, pair_with) for position in near]


def first_features(index, entry, kind, minimum):
    """The rarest features of a function: one that shares this part of its weight shares at least one of them."""
    frequency, rarities = index.frequency[kind], index.rarities
    rest = index.weights(entry)[kind]
    limit, first = rest * minimum * ALMOST, []
    for feature in sorted(entry.features[kind], key=frequency.__getitem__):
        first.append(feature)
        rest -= rarities[frequency[feature]]
        if rest < limit:
            break
    return first


def holders_of_first_features(index, probes, minimum, least_nodes):
    """Feature -> positions of all functions that have it, of the first features of the probes."""
    holders = {feature: [] for own in probes for feature in first_features(index, own, NAMED, minimum)}
    for position, entry in enumerate(index.entries):
        if entry.nodes >= least_nodes:
            for feature in holders.keys() & set(entry.features[NAMED]):
                holders[feature].append(position)
    return holders


def prefix_postings(index, kind, minimum, least_nodes):
    postings = collections.defaultdict(list)
    for position, entry in enumerate(index.entries):
        for feature in first_features(index, entry, kind, minimum) if entry.nodes >= least_nodes else ():
            postings[feature].append(position)
    return postings
