"""Which code of the repository is kept by somebody else: a folder with the licence of another holder, a folder or a file of which a
document of the project says that it is vendored, copied from another project or written by a program, a file whose head says so.

Nobody joins copies in such code or deletes what is unused in it: the next version from outside undoes that. The files are reviewed all
the same; only what tidies code up is left out (CODES_OF_TIDYING). A statement counts only when it names the folder or the file
itself: that a guide speaks of another project somewhere says nothing.
"""
import functools
import os
import posixpath
import re

from raccode import core, outside_callers, surely_unused

CODES_OF_TIDYING = {"UNUSED_NEW_CODE", "DUPLICATE_FUNCTION", "DUPLICATE_BLOCK", "DUPLICATE_CLASS", "DUPLICATE_CONSTANT", "SIMILAR_QUERY", "OPTION_NEVER_PASSED",
                    "ARGUMENT_LOST", "WRAPPER_FUNCTION", "USE_EXISTING_CONSTANT"}
SURE_COPIES = {"possible-copy", "function-copy", "method-copy", "whole-copy", "existing-helper", "class-copy", "module-copy"}   # own code that repeats foreign code can call it
DOCUMENT_PATTERN = re.compile(r"(^|/)[^/]*\.(md|mdx|rst|adoc)$|(^|/)(readme|notice|third[-_ ]?party|licen[cs]e|copying|contributing)[^/]*$", re.IGNORECASE)
HISTORY_PATTERN = re.compile(r"(^|/)(change[-_]?log|changes|history|news|releases?|todo|plans?|specs?|archive)([./_-]|$)", re.IGNORECASE)   # they tell what once was
LICENCE_PATTERN = re.compile(r"(^|/)(licen[cs]e|copying)(\.(md|txt|rst))?$", re.IGNORECASE)
OUTSIDE_FOLDER_PATTERN = re.compile(r"(^|/)(vendors?|vendored|third[-_]?party|extern(al)?)(/|$)", re.IGNORECASE)   # without a licence vendor/ may be an app about suppliers
VENDOR_LICENCE_PATTERN = re.compile(r"(^|/)(licen[cs]e|copying)([-._](mit|apache|bsd|[al]?gpl|mpl|isc|psf)[\w.-]*)?(\.(md|txt|rst))?$", re.IGNORECASE)   # LICENSE-MODEL.md is of weights
LICENCE_OF_PATTERN = re.compile(r"^(?:([\w-]+)[-._]licen[cs]e|licen[cs]e[-._]([\w-]+))(?:\.(?:md|txt|rst))?$", re.IGNORECASE)   # tool.LICENSE, LICENSE-tool.txt
PACKAGE_DATA_PATTERN = re.compile(r"/[^/]+\.(dist|egg)-info$")
MAXIMUM_DOCUMENT_SIZE = 200_000
LONGEST_SENTENCE = 600
FENCE_PATTERN = re.compile(r"^[ \t]*(```|~~~).*?^[ \t]*\1[^\n]*$", re.DOTALL | re.MULTILINE)
SENTENCE_END_PATTERN = re.compile(r"(?<=[.!?])\s+|\n(?:[ \t]*\n)+|\n(?=[ \t]*(?:[-*+|#>]|\d+\.)\s*)")
STATEMENT_WORDS = r"vendored|copied|taken|imported|borrowed|forked|fork|copy|snapshot|mirror|generated"
# what is only thought of, was once so, or is not so; a template is where the project itself began
NOT_SO_PATTERN = re.compile(r"\b(?:no|not|nothing|none|never|without|if|when|whether|unless|until|once|should|must(?! not be (?:edited|changed|modified))|could|would|might|instead|formerly|previously|removed?|no longer|used to|"
                            r"several|some|many|most|parts? of|avoid|stopp?(?:ed|s)?|mistake|idea|we wrote|neither|nor|nobody|plan(?:s|ned)? to|by (?:hand|(?:the |our |its |their )?(?:tests?|users?|customers?|developers))|run ?time|(?:data|output|results?|logs?) in|"
                            r"rewritten|rewrote|diverged|maintain(?:ed)? (?:it )?here|our own|cookiecutter|copier|templates?|scaffold\w*)\b|n't\b|\?$|~~|<!--|\[ \]", re.IGNORECASE)
KEPT_OUT_PATTERN = re.compile(r"\b(?:do|must|should) not (?:be )?(?:edit|change|modify|touch)\w*(?: by hand)?|\b(?:don't|never) (?:edit|change|modify|touch)\w*(?: \w+)?(?: by hand)?", re.IGNORECASE)   # these words speak for it
CALLED_A_FOLDER_PATTERN = re.compile(r"\b(?:contents? of|folder|directory|package|module)(?: the)? $", re.IGNORECASE)
STATEMENT_WORDS_PATTERN = re.compile(r"\b(?:" + STATEMENT_WORDS + r")\b", re.IGNORECASE)
PLACE = r"[`*\"']{0,3}(?P<a>[\w@.+-]+(?:/[\w@.+*-]+)*/?)[`*\"')]{0,3}"
ADDRESS = r"[^.]{0,40}?(?:https?://|git@|\b[\w-]+/[\w.-]+@)"
OUTSIDE = r"(?:{}|(?:the )?upstream\b|(?:the )?[\w.-]+(?: [\w.-]+)? (?:project|library|repository|repo|package)\b)".format(ADDRESS)
STATEMENTS = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    # `gsplat/` is vendored; the files in ext/ are vendored from
    r"(?<![\w/.-])" + PLACE + r" (?:is|are|has been|have been)(?: \w+ly)? (?:a )?vendored\b",
    # vendored under `gsplat/`, vendored and pinned in lib/; into: the folder gets a part, the rest of it is its own
    r"\bvendored(?: \w[\w-]*){0,3} (?:under|in|inside) " + PLACE,
    # The contents of wpt_server are copied from: https://...
    r"(?<![\w/.-])" + PLACE + r" (?:is|are|was|were|has been|have been)(?: \w+ly)? (?:copied|taken|imported|borrowed|forked)(?: \w+ly)?(?: verbatim)? from:? " + OUTSIDE,
    # `ext/lib` is a verbatim copy of https://...
    r"(?<![\w/.-])" + PLACE + r" is an? (?:[\w-]+ ){0,2}(?:copy|fork|snapshot|mirror) of:? " + OUTSIDE,
    # `client/v4/` is generated from the specs; generated code lives in `client/`
    r"(?<![\w/.-])" + PLACE + r" (?:is|are)(?: \w+ly)? (?:auto-?)?generated (?:from\b|(?:by|with):? (?=(?-i:[`\"*'A-Z])|(?:the |an? )?[\w-]+[-./_]\w))",
    r"\bgenerated (?:code|client|sources?|files?) (?:lives?|is|are|goes|go|stands?)(?: \w+)? (?:in|under|at) " + PLACE))
HEAD_PATTERN = re.compile(   # said of the whole file: "some of it is taken from" and "the fibres were taken from" say less
    r"\W*(?:note:? )?(?:(?:all )?(?:of )?(?:this|the) (?:file|module|code|script|class|package) (?:(?:is|was|has been)(?: \w+ly)? )?|(?:source )?code )?"
    r"(?:vendored|(?:copied|taken|borrowed)(?: \w+ly)?(?: verbatim)?) from:? " + OUTSIDE, re.IGNORECASE)
LINES_OF_THE_HEAD = 12
PARTS_OF_A_CLIENT = ("def _get_kwargs(", "def sync_detailed(", "async def asyncio_detailed(")
CLIENT_MODULE_PATTERN = re.compile(r"^(?P<package>(?:[^/]+/)+)api/(?:[^/]+/)?[^/]+\.py$")


def is_foreign(file_path):
    """Kept by somebody else."""
    return file_path.endswith(".py") and is_kept_outside(os.getcwd(), file_path)


@functools.lru_cache(maxsize=None)
def is_kept_outside(root, file_path):
    told = foreign_places(root)
    parts = file_path.split("/")
    return any("/".join(parts[:count]) in told for count in range(1, len(parts) + 1)) or says_it_itself(file_path)


def says_it_itself(file_path):
    source_text = core.read_text(file_path) or ""
    head = [line.strip() for line in source_text.split("\n")[:LINES_OF_THE_HEAD]]
    above = next((place for place, line in enumerate(head) if re.match(r"(def|class|async|import|from \S+ import)\b|@", line)), len(head))   # what stands above a function is said of it
    if above < len(head) and re.match(r"(def|class|async)\b|@", head[above]):   # the comment right above the first function is about this one
        while above and head[above - 1].startswith("#"):
            above -= 1
    said = [line.lstrip("# ") for line in head[:above]]
    return any(HEAD_PATTERN.match(" ".join(pair)) and not NOT_SO_PATTERN.search(" ".join(pair)) for pair in zip(said, [*said[1:], ""])) or is_client_call(file_path)


def is_client_call(file_path):
    """openapi-python-client writes these three into the module of each address and signs none."""
    source_text = core.read_text(file_path) or ""
    return all(part in source_text for part in PARTS_OF_A_CLIENT)


def client_folder(file_path):
    """The generated package around api/orders/get_order.py: api/ and models/ stand in it beside client.py. "" when it is the whole project."""
    return CLIENT_MODULE_PATTERN.search(file_path).group("package").rstrip("/")


@functools.lru_cache(maxsize=2)
def foreign_places(root):
    """The folders and files of which the licences and the documents of the project say it."""
    files = outside_callers.tracked_files(root)
    python_files = {path for path in files if path.endswith(".py")}
    if not python_files:
        return frozenset()
    folders = {folder for path in python_files for folder in folders_above(path)}
    licensed = {posixpath.dirname(path) for path in files if LICENCE_PATTERN.search(path) and posixpath.dirname(path) in folders and is_licence_of_another(root, path)}
    places = {place for place in licensed if not is_most_of(place, python_files)}
    places |= {place for path in files if OUTSIDE_FOLDER_PATTERN.search(posixpath.dirname(path)) and not is_own_licence(root, path) for place in vendored_with(path)}
    documents = (core.run_git(["grep", "-z", "-l", "-I", "-i", "-w", "-E", STATEMENT_WORDS]) or "").split("\0")
    for path in documents:
        if DOCUMENT_PATTERN.search(path) and not HISTORY_PATTERN.search(path):
            for place in places_named_in(path):
                if place in python_files or place in folders and not (is_root_of_code(place) and is_most_of(place, python_files)):
                    places.add(place)
    return frozenset(places | ({client_folder(path) for path in python_files if CLIENT_MODULE_PATTERN.search(path) and is_client_call(path)} & folders_of_clients(files)))


def vendored_with(licence):
    """What the licence in a vendor folder is of: its own folder, or what it is named after (tool.LICENSE beside tool/ or tool.py)."""
    folder, name = posixpath.split(licence)
    if VENDOR_LICENCE_PATTERN.search(licence):
        yield PACKAGE_DATA_PATTERN.sub("", folder)
    elif named := LICENCE_OF_PATTERN.search(name):
        place = posixpath.join(folder, named.group(1) or named.group(2))
        yield from (place, place + ".py")


def is_own_licence(root, path):
    """The holder of the licence is one of the holders the project itself names: a second package of the same authors."""
    names = {word.lower() for holder in surely_unused.HEAD_HOLDER_PATTERN.findall(core.read_text(path) or "") for word in re.findall(r"[^\W\d_]{3,}", holder)}
    return not surely_unused.own_holder_words(root).isdisjoint(names - surely_unused.WORDS_OF_COPYRIGHT)


def folders_above(path):
    while "/" in path:
        path = path.rpartition("/")[0]
        yield path


def folders_of_clients(files):
    """The generator writes client.py and types.py beside api/."""
    return {posixpath.dirname(path) for path in files if path.endswith("/client.py") and posixpath.dirname(path) + "/types.py" in files}


def is_root_of_code(place):
    return "/" not in place.removeprefix("src/")


def is_most_of(place, python_files):
    """The project speaks of itself."""
    inside = sum(path.startswith(place + "/") for path in python_files)
    return inside * 2 > len(python_files)


def places_named_in(document):
    """The places of its statements, seen from the folder of the document and from the root."""
    text = core.read_text(document) or ""
    folder = posixpath.dirname(document)
    if len(text) > MAXIMUM_DOCUMENT_SIZE:
        return
    for sentence in SENTENCE_END_PATTERN.split(FENCE_PATTERN.sub("\n\n", text.replace("\r\n", "\n"))):
        sentence = " ".join(sentence.split())
        if len(sentence) > LONGEST_SENTENCE or not STATEMENT_WORDS_PATTERN.search(sentence) or NOT_SO_PATTERN.search(KEPT_OUT_PATTERN.sub(" ", sentence)):
            continue
        for match in (match for pattern in STATEMENTS for match in pattern.finditer(sentence)):
            name, is_marked = match.group("a").rstrip(".,"), sentence[max(match.start("a") - 1, 0):match.start("a")] in ("`", "*", "\"", "'")
            if not (is_marked or re.search(r"[/_]", name) or CALLED_A_FOLDER_PATTERN.search(sentence[:match.start("a")])):   # "tests are generated with": a word, not the folder
                continue
            name = name.replace("/**", "").replace("/*", "").strip("/")
            for place in (posixpath.join(folder, name), name) if name.strip("./") and "*" not in name else ():
                if not (folder + "/").startswith(posixpath.normpath(place) + "/"):   # a note inside the package says where a part of it went
                    yield posixpath.normpath(place)


def is_licence_of_another(root, path):
    """The licence of a folder names a holder whom no licence and no description of the project at the root names."""
    folder = posixpath.basename(posixpath.dirname(path))
    if any(re.search(r"(?<![\w-])" + re.escape(folder) + r"/", core.read_text(licence) or "") for licence in outside_callers.tracked_files(root) if "/" not in licence and LICENCE_PATTERN.search(licence)):
        return False   # the licence of the project speaks of the folder: a part of it under other terms
    own = surely_unused.own_holder_words(root)
    is_owner_known = bool(own - set(re.findall(r"[^\W\d_]+", os.path.basename(root).lower())))
    holders = surely_unused.HEAD_HOLDER_PATTERN.findall(core.read_text(path) or "")
    names = {word.lower() for holder in holders for word in re.findall(r"[^\W\d_]{3,}", holder)} - surely_unused.WORDS_OF_COPYRIGHT
    return bool(is_owner_known and names) and names.isdisjoint(own) and not any("free software foundation" in holder.lower() for holder in holders)


def is_tidying_of_foreign_code(finding):
    """finding: a finding of the report. Copies between own and foreign code stay when the text is the same."""
    if finding[3] not in CODES_OF_TIDYING:
        return False
    others = [path for path in (finding.copied or ((),))[-1] if path != finding[1]]
    if not others:
        return is_foreign(finding[1])
    sides = [is_foreign(path) for path in (finding[1], *others)]
    return all(sides) or any(sides) and finding.sub_rule not in SURE_COPIES


def leave_out_foreign(findings, notes):
    kept = [finding for finding in findings.findings if not is_tidying_of_foreign_code(finding)]
    count = len(findings.findings) - len(kept)
    if count:
        notes.append("{} finding{} about copies and unused code left out: the project says that the code is written by a program or kept by another project".format(
            count, "" if count == 1 else "s"))
    findings.findings = kept
