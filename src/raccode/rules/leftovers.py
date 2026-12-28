"""Code a change makes or leaves without a use: ALREADY_CHECKED, ALREADY_HANDLED, LEFT_BEHIND.

One model of the project and one flow engine answer for all changed files; the proofs are in already_there, validated, handled,
left_behind and never_read, this module chooses what the branch is told and writes the messages."""
import ast as plain_ast
import functools
import re

from raccode.core import CHECK, MIGRATION_FILE_PATTERN, Finding, finding_rule_id, is_at_paths, is_silent_rule, is_test_file, read_text, run_git, sub_rule_of
from raccode.flow.project import Engine
from raccode.index import parsed_repository_file
from raccode.model.base import ExternalClass
from raccode.rules.already_there import AlreadyThere, is_access_test
from raccode.rules.decided import STEPS_OF_A_REVIEW, Decided
from raccode.rules.handled import COMPARE, Handled
from raccode.rules.left_behind import Version, changed_spans, closed_branches, left_behind
from raccode.rules.never_read import filled_never_read, is_held_by_a_comment, is_read_by_a_comment, may_fill
from raccode.rules.needless_guard import NeedlessGuards
from raccode.rules.since_change import DecidedSince
from raccode.rules.tests_only import only_for_tests
from raccode.rules.unneeded import Unneeded, arguments_given, calls_of, lost_of, touched
from raccode.rules.unraised import Unraised
from raccode.rules.validated import Validated
from raccode.shared import project_model

MAXIMUM_TEXT = 70
# What a review of the whole project follows at most: a project of about two thousand functions is read to its end, of a giant one the rest is named in the report.
# Steps of Decided; lines of functions that ask something; files read to find the callers of a function with a handler; characters of the tests
STEPS_OF_A_PROJECT, LINES_OF_A_PROJECT, FILES_OF_A_PROJECT, TESTS_OF_A_PROJECT = 800_000, 60_000, 8_000, 5_000_000
SHARE_OF_A_PROJECT = 4      # the functions are read in the order of their worth: with less each file of a giant project is parsed three times
COMMITS_OF_LATE = 500       # whose files are read first when a project does not fit
NAME_OF_DEFINITION = re.compile(r"\b(?:def|class) +(\w+)")
# {what the report calls it: its sub-rules}: searches of this file that do not run when all of these are off
LOST_USES = ("LEFT_BEHIND/lost-its-last-use", "LEFT_BEHIND/only-tests-use-it")
CLOSED_BRANCHES = ("LEFT_BEHIND/closed-by-a-constant",)
PLACES_OF_ONE_SWITCH = 3
SWITCH_TEXT = re.compile(r"((?:not )?(\w+)) is always (?:True|False) here: \2 is still (True|False) from line \d+\.\Z")   # what report_closed says of `if verbose`
DECIDED_AROUND = ("decided-before-the-function", "decided-by-the-field")
DECIDED_ELSEWHERE = tuple("ALREADY_CHECKED/" + one for one in ("decided-by-the-callers", "asked-by-called-function",
                                                               "two-ifs-in-row", "asked-twice-hint", "asked-by-the-guard", "asked-by-the-caller"))
DECIDED_KINDS = {"asked": "every-caller-asks-it", "callers": "no-caller-takes-it", "callers-hint": "caller-decides-it-hint", "callee": "callee-never-gives-it", "one-value": "one-value-parameter", "before": "decided-on-the-way", "together": "decided-on-the-way"}
OF_A_BRANCH_ONLY = {"one-value"}      # an old parameter that every call leaves alone is mostly an offer: a switch for debugging, a function for other programs
NEVER_REACHED = "ALREADY_HANDLED/no-raise-reaches-it"
HANDLED_ELSEWHERE = tuple("ALREADY_HANDLED/" + one for one in ("same-handler-outside", "error-never-raised", "same-handler-hint"))
RESULTS = ("RESULT_NOT_READ/no-caller-reads-it", "RESULT_NOT_READ/failure-not-read")
PARTS_OF_LEFTOVERS = {
    "a part of LEFT_BEHIND": LOST_USES + CLOSED_BRANCHES,
    "a part of ALREADY_CHECKED": DECIDED_ELSEWHERE + tuple("ALREADY_CHECKED/" + one for one in DECIDED_AROUND) + ("ALREADY_CHECKED/loop-in-an-if", "ALREADY_CHECKED/" + DECIDED_KINDS["callers"], "ALREADY_CHECKED/" + DECIDED_KINDS["callers-hint"]),
    "a part of ALREADY_HANDLED": HANDLED_ELSEWHERE,
    "RESULT_NOT_READ": RESULTS,
}


def short(node):
    text = " ".join(plain_ast.unparse(node).split())
    return text if len(text) <= MAXIMUM_TEXT else text[:MAXIMUM_TEXT - 3] + "..."


def place(path, line):
    return "{}:{}".format(path, line) if path else ""


def rows(first, last):
    return "line {}".format(first) if last <= first else "lines {}-{}".format(first, last)


def check_leftover_code(changed_lines_by_file, base_commit, findings, notes=None, paths=()):
    """paths: the folders and files the report is about, () for everything. With a tree as the base (the code as it is, not a branch) nothing was changed,
    so nothing was left behind by a change; what the code itself shows is told all the same."""
    if not base_commit:
        return
    if (run_git(["cat-file", "-t", base_commit]) or "").strip() == "tree":
        check_code_as_it_is(changed_lines_by_file, findings, notes, paths)
        return
    python_files = {path: lines for path, lines in changed_lines_by_file.items() if path.endswith(".py")}
    model = project_model()
    base, head = Version(base_commit), Version(parse=parsed_repository_file, is_another=lambda *place: belongs_to_another(model, *place),
                                              is_another_class=lambda *place: is_class_apart(model, *place), is_hook=lambda one: may_library_call(model, one))
    if not is_silent_rule(*LOST_USES):
        report_left_behind(base, head, findings)
    if not is_silent_rule("UNUSED_NEW_CODE/new-only-in-tests"):
        report_only_for_tests(base, head, python_files, findings)
    program = {path: lines for path, lines in python_files.items() if not MIGRATION_FILE_PATTERN.search(path)}
    if not program and not any(path and path.endswith(".py") for path in changed_spans(base)[0].values()):
        return                              # a branch that only takes lines away has no new line, and can still leave a parameter behind
    known = AlreadyThere(model, Engine(model))
    report_decided(Decided(known), base, program, findings, notes)      # first: of two findings on a line the first one is shown, and these say more
    report_by_file(known, program, findings)
    unneeded = Unneeded(known)
    report_unneeded(unneeded, base, program, findings)
    if not is_silent_rule("WRAPPER_FUNCTION/one-known-caller", "WRAPPER_FUNCTION/second-name"):
        report_layers(unneeded, program, findings)


def check_code_as_it_is(lines_by_file, findings, notes, paths):
    """The questions that need no version before. A parameter that nobody passes is asked about where a branch adds it: an old one is an offer that somebody made on purpose.
    Each file is read once for what its own text shows; then the functions where an answer is likely are followed, as far as the steps reach."""
    model = project_model()
    program = {path: lines for path, lines in lines_by_file.items() if path.endswith(".py") and not MIGRATION_FILE_PATTERN.search(path) and (not paths or is_at_paths(path, paths))}
    if not program:
        return
    if not is_silent_rule("UNUSED_NEW_CODE/only-tests-use-it"):
        report_only_for_tests(None, Version(parse=parsed_repository_file, is_another=lambda *place: belongs_to_another(model, *place)), program, findings)
    known = AlreadyThere(model, Engine(model, share=SHARE_OF_A_PROJECT))
    decided, kinds = Decided(known, STEPS_OF_A_REVIEW if paths else STEPS_OF_A_PROJECT * model.project.share), tuple(kind for kind in decided_kinds() if kind not in OF_A_BRANCH_ONLY)
    unraised = Unraised(decided) if not is_silent_rule(NEVER_REACHED) else None
    by_file, closed = ByFile(known, None if paths else FILES_OF_A_PROJECT, with_settings=False), {}
    tests_left, tests_unread = float("inf") if paths else TESTS_OF_A_PROJECT, 0
    unneeded = Unneeded(known) if not is_silent_rule("WRAPPER_FUNCTION/one-known-caller", "WRAPPER_FUNCTION/second-name") else None
    told_before, waiting, asking = len(findings.findings), [], []
    for path, lines in program.items():
        if is_test_file(path):
            text = model.source(path) or ""
            if not may_fill(text):
                continue
            tests_left -= len(text)
            if tests_left < 0:
                tests_unread += 1
                continue
        known.engine.relax(path)
        module = known.engine.module(path)
        if module is None:
            continue
        report_never_read(module, lines, findings)
        if is_test_file(path):
            known.engine.drop(path)
            continue
        for one in found_by(unraised.handlers, path, lines) if unraised is not None else ():
            report_unreached(one, findings)
        by_file.report_the_rest(path, lines, set(), findings)
        if not is_silent_rule(*CLOSED_BRANCHES):
            closed[path] = closed_branches(module, lines)
        waiting += found_by(lambda path, _lines: decided.worth_reading(path, kinds), path, lines) if kinds else []
        asking += asked_in(module, len(asking))
        if unneeded is not None:
            report_layers(unneeded, {path: lines}, findings)
    by_text = findings.findings[told_before:]           # of two findings on a line the first one is shown: the proofs say more, they go before these
    del findings.findings[told_before:]
    told, left = {}, float("inf") if paths else LINES_OF_A_PROJECT * model.project.share   # less in a giant one: a part that is told is worth more than all that is cut off
    age = age_of_files() if sum(length for *_, length, _place in asking) > left else {}       # not all will be read: the files people work on go first
    for one in decided.in_order_of_worth(waiting, kinds, age):
        report_decision(one, None, findings)
    for _worth, _number, path, tests, length, place in sorted(asking, key=lambda one: (one[0], age.get(one[2], len(age)), one[1])):
        if left <= 0:
            decided.unread.append(place)
            continue
        left -= length
        known.engine.relax(path)
        told.setdefault(path, set()).update(by_file.report_the_first(path, tests, findings))
    findings.findings += by_text
    for path, found in closed.items():
        report_closed(found, told.get(path, ()), findings)
    decided.unread += by_file.handled.unread
    note_unread(decided, notes, "" if paths else " For one folder: --path FOLDER.")
    if tests_unread and notes is not None:
        notes.append("{} test files not read for collections that nothing reads (LEFT_BEHIND), too much code for one review. For one folder: --path FOLDER.".format(tests_unread))


def age_of_files():
    """{path: number}, 0 for the file changed last; only of the last commits."""
    names = (run_git(["log", "--no-merges", "--no-renames", "--format=", "--name-only", "-n", str(COMMITS_OF_LATE)]) or "").split("\n")
    return {path: number for number, path in enumerate(dict.fromkeys(name for name in names if name.endswith(".py")))}


def asked_in(module, number):
    """[(0 or 1, number, path, first lines of its conditions, its length, (path, line, name))] of the functions that ask something. 0: two of the conditions name the same thing."""
    found = []
    for function in module.functions:
        tests = module.scope_nodes(function, plain_ast.If, plain_ast.IfExp)
        if tests:
            names = [{plain_ast.unparse(part) for part in plain_ast.walk(node.test) if isinstance(part, (plain_ast.Name, plain_ast.Attribute))} for node in tests]
            is_repeated = sum(map(len, names)) > len(set().union(*names))
            found.append((0 if is_repeated else 1, number + len(found), module.path, frozenset(node.lineno for node in tests), function.end_lineno - function.lineno + 1,
                          (module.path, function.lineno, function.name)))
    return found


class ByFile:
    """The searches of one file after another."""

    def __init__(self, known, files_left=None, with_settings=True):
        self.known, self.handled, self.validated = known, Handled(known, files_left), Validated(known)
        self.guards = NeedlessGuards(self.validated, with_settings)
        self.with_wrappers, self.with_fields = (not is_silent_rule("ALREADY_CHECKED/" + one) for one in DECIDED_AROUND)
        self.here_only, self.with_loops = is_silent_rule(*DECIDED_ELSEWHERE), not is_silent_rule("ALREADY_CHECKED/loop-in-an-if")
        self.with_callers = not is_silent_rule(*("ALREADY_CHECKED/" + one for one in ("decided-by-the-callers", "asked-by-the-caller", "asked-twice-hint")))

    def report_the_first(self, path, wanted, findings):
        """Conditions that something before them has decided; returns their lines."""
        told = report_checks(found_by(lambda *place: self.known.checks(*place, here_only=self.here_only, with_callers=self.with_callers), path, wanted), findings)
        if self.here_only and self.with_wrappers:
            told |= report_checks([one for one in found_by(self.known.decided_around, path, wanted) if one.line not in told], findings)
        return told

    def report_the_rest(self, path, wanted, told, findings):
        if not self.here_only or self.with_fields:
            report_checks([one for one in found_by(self.validated.checks, path, wanted) if one.line not in told], findings)
        report_checks(found_by(lambda *place: self.guards.checks(*place, with_loops=self.with_loops), path, wanted), findings)
        if not is_silent_rule(*HANDLED_ELSEWHERE):
            report_handlers(found_by(self.handled.handlers, path, wanted), findings)


def report_by_file(known, program, findings):
    engine, by_file = known.engine, ByFile(known)
    for path, lines in program.items():
        engine.relax(path)
        module = engine.module(path)
        if module is None:
            continue
        report_never_read(module, lines, findings)
        if is_test_file(path):
            continue
        wanted = lines_of_touched_heads(module, lines)
        told = by_file.report_the_first(path, wanted, findings)
        by_file.report_the_rest(path, wanted, told, findings)
        if not is_silent_rule(*CLOSED_BRANCHES):
            report_closed(closed_branches(module, lines), told, findings)


def found_by(check, path, lines):
    """Nothing for a file with a function too deep to follow (hundreds of ifs that set one name): the other files keep their findings."""
    try:
        return check(path, lines)
    except RecursionError:
        return []


def belongs_to_another(model, definition, path, node):
    """x.name where the class of x is known and has nothing to do with the class of the definition."""
    try:
        kind = model.type_of(node.value, path)
    except (AttributeError, KeyError, ValueError, RecursionError):
        return False
    if kind is None or kind.kind not in ("instance", "class"):
        return False
    owner, other = model.class_info(definition.owner, file=definition.path), model.class_info(kind.name)
    if owner is None:
        return False
    if other is None:
        return "." in kind.name and model.lookup(kind.name) is not None and not any(getattr(one, "name", "") == kind.name for one in owner.mro)
    return are_apart(model, owner, other)


def is_class_apart(model, definition, path, name):
    """The class of the file has nothing to do with the class of the definition."""
    tree = parsed_repository_file(path)
    node = next((one for one in plain_ast.walk(tree) if isinstance(one, plain_ast.ClassDef) and one.name == name), None) if tree is not None else None
    owner, other = model.class_info(definition.owner, file=definition.path), model.class_info(node, file=path) if node is not None else None
    return owner is not None and other is not None and are_apart(model, owner, other)


def may_library_call(model, definition):
    """A library class above the class of the definition has a member of this name; of a class nobody can read here every public name can be one."""
    info = model.class_info(definition.owner, file=definition.path)
    above = [one for one in info.mro if isinstance(one, ExternalClass)] if info is not None else []
    return any(definition.name in one.members for one in above) or info is not None and info.unknown_base and not definition.name.startswith("_") \
        and definition.kind == "method"


def are_apart(model, owner, other):
    return not other.unknown_base and not model.is_subclass(other, owner.name) and not model.is_subclass(owner, other.name) and not any(
        model.is_subclass(one, owner.name) for one in model.subclasses(other))


def lines_of_touched_heads(module, lines):
    """The changed lines, and the whole function when its decorators or its head changed: a new @staff_only makes the old check useless."""
    wanted = set(lines)
    for function in module.functions:
        first = min([one.lineno for one in function.decorator_list] + [function.lineno])
        if not wanted.isdisjoint(range(first, function.lineno + 1)):
            wanted.update(range(function.lineno, function.end_lineno + 1))
    return wanted


def report_checks(found, findings):
    told = set()
    for one in found:
        fact, test = one.facts[0], short(one.test)
        where = " ({})".format(place(fact.file, fact.line)) if fact.file else ""
        told.add(one.line)
        if one.kind == "callee":
            findings.add(CHECK, one.path, one.line, "ALREADY_CHECKED",
                         "{} is asked here and again by {}, which returns at once without it{}.".format(test, fact.source, where),
                         "call it without this if", sub_rule=sub_rule_of("ALREADY_CHECKED", "callee"))
        elif one.kind == "loop":
            findings.add(CHECK, one.path, one.line, "ALREADY_CHECKED", "the loop over {} does nothing for an empty one, and it is never None.".format(test),
                         "keep the loop without the if", sub_rule=sub_rule_of("ALREADY_CHECKED", "loop"))
        elif one.kind == "default":
            asks = isinstance(one.test.func, plain_ast.Name) and one.test.func.id == "hasattr"
            findings.add(CHECK, one.path, one.line, "ALREADY_CHECKED", ("{} is always True: {} always has it{}." if asks else "the default of {} is never used: {} always has it{}.").format(
                test, fact.source, where), "delete the question" if asks else "read it without a default", sub_rule=sub_rule_of("ALREADY_CHECKED", "default"))
        elif one.kind == "row":
            findings.add(CHECK, one.path, one.line, "ALREADY_CHECKED", "{} is asked twice in a row (line {}), nothing changes it in between.".format(test, fact.line),
                         "put both bodies under one if", sub_rule=sub_rule_of("ALREADY_CHECKED", "row"))
        elif one.proof != "full":
            findings.add(CHECK, one.path, one.line, "ALREADY_CHECKED", "{} is also checked by {}{}: is this one needed?".format(test, fact.source, where),
                         "keep one place that decides; before removing this one, read the way from there to here", sub_rule=sub_rule_of("ALREADY_CHECKED", asked_by(one)))
        else:
            form = "caller" if "caller" in fact.source else "field" if fact.source == "is_valid()" or fact.source.count(".") == 1 and fact.source[0].isupper() else "line" if fact.source.startswith("line ") else "decorator"
            findings.add(CHECK, one.path, one.line, "ALREADY_CHECKED",
                         "{} is always {} here: {} has decided it already{}.".format(test, one.answer, fact.source, where), advice(one), sub_rule=sub_rule_of("ALREADY_CHECKED", form))
    return told


def asked_by(one):
    """A guard around every way in (a permission class, a mixin that asks for a login) has settled the question; so has the only caller, when no test calls the function by
    itself and the question is not about rights: those stay where they are, whoever has asked before."""
    source = one.facts[0].source
    if source.startswith("the only caller") and "tests" not in source:
        return "hint" if is_access_test(one.test) else "only-caller"
    return "guard" if "()" not in source and "caller" not in source else "hint"


def advice(one):
    node = one.node
    if one.test is not node.test:
        return "drop this part of the condition"
    if one.answer is False:
        return "delete {}".format(rows(one.line, node.body[-1].end_lineno)) if isinstance(node, plain_ast.If) else "keep the other value only"
    return "keep the body without the if" + (", delete the else" if getattr(node, "orelse", None) else "") if isinstance(node, plain_ast.If) else "keep the first value only"


def decided_kinds():
    return tuple(kind for kind, sub_rule in DECIDED_KINDS.items() if not is_silent_rule("ALREADY_CHECKED/" + sub_rule))


def report_decided(decided, base, lines_by_file, findings, notes):
    """Lines that never run because of the callers or of a called function, and handlers of errors that nothing raises: on the changed lines, and the
    old ones that the branch made so."""
    kinds = decided_kinds()
    with_handlers = not is_silent_rule(NEVER_REACHED)
    if not kinds and not with_handlers:
        return
    since = DecidedSince(decided, base, *changed_spans(base))
    found = []
    for path, lines in lines_by_file.items():
        decided.engine.relax(path)
        if kinds:
            found += [(one, None) for one in found_by(functools.partial(decided.checks, kinds=kinds), path, lines)]
        for one in since.handlers(found_by(Unraised(decided).handlers, path, lines), lines) if with_handlers else ():
            report_unreached(one, findings)
    for one, reason in found + (since.checks(lines_by_file, kinds) if kinds else []):
        report_decision(one, reason, findings)
    note_unread(decided, notes)


def note_unread(decided, notes, advice=""):
    if decided.unread and notes is not None:
        places = ["{} {}()".format(place(path, line), name) for path, line, name in sorted(set(decided.unread))]
        notes.append("not fully examined for lines that never run (ALREADY_CHECKED, ALREADY_HANDLED), too much code for one review: {} functions: {}{}{}".format(
            len(places), ", ".join(places[:5]), ", ..." if len(places) > 5 else "", "." + advice if advice else ""))


def report_decision(one, reason, findings):
    where = ", ".join(place(*site) for site in one.places[:3]) + (" and {} more".format(len(one.places) - 3) if len(one.places) > 3 else "")
    because = {"asked": "every caller has asked it{} ({})".format(": " + one.by if one.by else "", where), "callers": "every caller has decided it{} ({})".format(": " + one.by if one.by else "", where),
               "one-value": "all callers give one value{} ({})".format(": " + one.by if one.by else "", where),
               "callee": "{}() never gives anything else ({})".format(one.by, where),
               "before": "the code before it has decided it", "together": "the callers and the code before it have decided it"}[one.kind.partition("-hint")[0]]
    now = " since the change at {}".format(place(*reason)) if reason else ""
    findings.add(CHECK, one.path, one.line, "ALREADY_CHECKED", "{} is always {}{}: {}. {} never {}.".format(
        short(one.test), one.answer, now, because, rows(*one.dead).capitalize(), "runs" if one.dead[0] == one.dead[1] else "run"),
        "delete what never runs together with the condition; if another value is still expected, make {} give it".format("the function" if one.kind == "callee" else "a caller"),
        sub_rule=sub_rule_of("ALREADY_CHECKED", {"before": "together", "callee": "result"}.get(one.kind, one.kind)))


def report_unreached(one, findings):
    raisers = ", ".join("{}() ({})".format(name, place(path, line)) for name, path, line in one.raisers[:3])
    why = "only {} raise{} it, and the try block does not call {}".format(raisers, "s" if len(one.raisers) == 1 else "", "it" if len(one.raisers) == 1 else "them") if raisers else "nothing in the project raises it"
    findings.add(CHECK, one.path, one.line, "ALREADY_HANDLED", "except {} never runs: {} (the class: {}). The answer in {} is never given.".format(one.error, why, place(*one.defined), rows(*one.answer)),
                 "check which it is: a call of the try block has to raise {} and no longer does (then raise it there, this answer is lost now), or nobody needs the handler (then delete it)".format(one.error),
                 sub_rule=sub_rule_of("ALREADY_HANDLED", "unreached"))


def report_handlers(found, findings):
    for one in found:
        errors = ", ".join(name.rsplit(".", 1)[-1] if name.count(".") > 1 else name for name in one.errors)
        if one.kind == "never":
            findings.add(CHECK, one.path, one.line, "ALREADY_HANDLED", "except {} can never run: {}.".format(errors, one.by), "delete the handler, or use the call that raises it",
                         sub_rule=sub_rule_of("ALREADY_HANDLED", "never"))
            continue
        where = " ({})".format(place(one.file, one.by_line)) if one.file else ""
        if one.proof == "full" or one.proof.startswith(COMPARE):
            unread = "" if one.proof == "full" else one.proof.removeprefix(COMPARE)
            findings.add(CHECK, one.path, one.line, "ALREADY_HANDLED", "{} is already handled the same way by {}{}{}.".format(errors, one.by, where, "; each module has its own {}".format(unread) if unread else ""),
                         ("compare {} first; when equal, ".format(unread) if unread else "") + "delete {} of the handler; a try without another handler goes too".format(rows(one.line, one.end_line)), sub_rule=sub_rule_of("ALREADY_HANDLED", "repeated"))
        else:
            findings.add(CHECK, one.path, one.line, "ALREADY_HANDLED", "{} is also handled by {}{}: is this handler needed?".format(errors, one.by, where),
                         "keep one of the two", sub_rule=sub_rule_of("ALREADY_HANDLED", "hint"))


def report_closed(found, told, findings):
    for one in found:
        if one.line in told:
            continue
        is_statement = isinstance(one.node, plain_ast.If)
        idle = "the if around the body" if one.answer else "the value that is never taken" if not is_statement else rows(one.line, one.node.body[-1].end_lineno) + (
            "" if not one.node.orelse else " and turn the elif after them into an if" if is_elif(one.node) else " and the else: around its lines")
        findings.add(CHECK, one.path, one.line, "LEFT_BEHIND", "{} is always {} here: {} is still {!r} from line {}{}.".format(
            short(one.test), one.answer, one.name, one.value, one.set_at, ", what sets it in line {} never comes here".format(", ".join(map(str, one.others[:3]))) if one.others else ""),
                     "delete {}; the name goes too when nothing else reads it".format(idle),
                     sub_rule=sub_rule_of("LEFT_BEHIND", "closed-branch"))


def join_switches(findings):
    """verbose = True in many functions, each with `if verbose`: one line with all the places, where the first one stood. Runs on the finished
    list: what another finding or an allow comment has taken off is no longer in it, and nothing takes off the line with the places."""
    switches = {}
    for finding in findings.findings:
        said = SWITCH_TEXT.match(finding[4]) if finding_rule_id(finding) in CLOSED_BRANCHES else None
        if said:
            switches.setdefault((finding[1], said[1], said[3]), []).append(finding)
    joined = {}
    for (_path, test, value), places in switches.items():
        if len(places) >= PLACES_OF_ONE_SWITCH:
            joined.update(dict.fromkeys(map(id, places)))
            lines = ", ".join(str(line) for line in sorted(place[2] for place in places))
            joined[id(places[0])] = Finding(places[0][:4] + ("`if {}` stands in {} places of this file (lines {}), and {} is always {} there.".format(
                test, len(places), lines, test.removeprefix("not "), value),
                "one named constant of the module when it is a switch, else delete the name, its conditions and the lines that never run"), places[0].sub_rule)
    findings.findings = [one for one in (joined.get(id(finding), finding) for finding in findings.findings) if one is not None]


def is_elif(node):
    return len(node.orelse) == 1 and isinstance(node.orelse[0], plain_ast.If) and node.orelse[0].col_offset == node.col_offset


def report_never_read(module, lines, findings):
    for one in filled_never_read(module.tree, lines):
        if one.line not in lines and set(one.writes).isdisjoint(lines):
            continue
        text = (read_text(module.path) or "").splitlines()
        if not is_read_by_a_comment(one, text) and not is_held_by_a_comment(one, text):
            verb = "filled" if one.kind == "collection" else "counted"
            findings.add(CHECK, module.path, one.line, "LEFT_BEHIND", "{} is only {} (line {}), nothing reads it.".format(one.name, verb, ", ".join(map(str, one.writes[:3]))),
                         "was it meant to be returned or used? then do that (a missing return); if not, delete it and keep the calls of these lines" if one.works else
                         "was it meant to be returned or used? then do that (a missing return); if not, delete it with these lines", sub_rule=sub_rule_of("LEFT_BEHIND", "never-read"))


def report_only_for_tests(base, head, lines_by_file, findings):
    """A branch often brings a function before the code that will call it, so what is new there is a rule of its own."""
    for definition, tests, switched_off in only_for_tests(base, head, lines_by_file):
        name = "{}.{}".format(definition.owner.name, definition.name) if definition.owner is not None else definition.name
        used, fix = ", ".join(place(*where) for where in tests[:3]), "call it in the program, or delete it with its tests"
        if switched_off:
            used, fix = "{}; the call at {} is commented out".format(used, place(*switched_off)), "bring the call back, or delete both with the tests"
        if base is not None:
            findings.add(CHECK, definition.path, definition.line, "UNUSED_NEW_CODE", "only tests use the new {}: {}.".format(name, used), fix, sub_rule=sub_rule_of("UNUSED_NEW_CODE", "new-tests-only"))
        else:
            findings.add(CHECK, definition.path, definition.line, "UNUSED_NEW_CODE", "only tests use {}: {}.".format(name, used), fix, sub_rule=sub_rule_of("UNUSED_NEW_CODE", "tests-only"))


def report_unneeded(unneeded, base, lines_by_file, findings):
    files, before, after = changed_spans(base)
    files = {path: old for path, old in files.items() if path and path.endswith(".py")}
    given = [arguments_given(touched(calls_of(tree), spans[path]) for path, tree in trees if tree is not None and spans.get(path)) for trees, spans in (
        (((old, base.tree(old)) for old in files.values() if old and before.get(old)), before),
        (((path, parsed_repository_file(path)) for path in lines_by_file if after.get(path)), after))]
    lost = lost_of(*given)
    paths = dict.fromkeys(lines_by_file)
    paths.update(dict.fromkeys(files_that_define({pair[0] for pair in lost}, unneeded.model)))
    for path in paths:
        unneeded.engine.relax(path)
        old = functools.partial(base.tree, files[path]) if files.get(path) and path in lines_by_file else None if path in lines_by_file else parsed_repository_file(path)
        for one in unneeded.parameters(path, old, lost):
            function = one.owner.name if one.owner is not None and one.function.name == "__init__" else one.function.name
            findings.add(CHECK, path, one.line, "OPTION_NEVER_PASSED", "no caller of {} passes {}: it is always {} ({} known callers: {}).".format(
                function, one.name, one.value, len(one.callers), ", ".join(place(*where) for where in one.callers[:2])),
                "remove the parameter and write the value where it is read, or pass it", sub_rule=sub_rule_of("OPTION_NEVER_PASSED", "proven-" + one.kind))
        for one in unneeded.returns(path, lines_by_file[path]) if path in lines_by_file and not is_silent_rule(*RESULTS) else ():
            findings.add(CHECK, path, one.line, "RESULT_NOT_READ", "{}() returns {}, and no caller reads it{} ({}).".format(
                one.name, one.value if len(one.value) < 50 else "a value", ", only tests do" if one.tests else "", ", ".join(place(*where) for where in one.callers[:2])),
                "return nothing, or use the result", sub_rule=sub_rule_of("RESULT_NOT_READ", "failure" if one.kind == "failure" else "all"))


def files_that_define(names, model):
    """The files of the project with def name( or class name."""
    if not names:
        return []
    return [path for path in model.files if not names.isdisjoint(NAME_OF_DEFINITION.findall(model.source(path) or ""))]


def report_layers(unneeded, lines_by_file, findings):
    for path, lines in lines_by_file.items():
        for one in unneeded.layers(path, lines):
            findings.add(CHECK, path, one.line, "WRAPPER_FUNCTION", "{}() only calls {}() with its own arguments, and only {} calls it.".format(one.name, one.value, place(*one.callers[0])),
                         "call {}() there and delete this function".format(one.value), sub_rule=sub_rule_of("WRAPPER_FUNCTION", "one-caller" if one.kind == "layer" else one.kind))


def full_name(definition):
    return "{}.{}".format(definition.owner.name, definition.name) if definition.owner is not None else definition.name


def report_left_behind(base, head, findings):
    found = left_behind(base, head)
    for one in found:
        definition, (used_path, used_line) = one.definition, one.used_at
        name = full_name(definition)
        was = "its last use was {} before this branch".format(place(used_path, used_line))
        still = ", ".join(place(*where) for where in one.still[:3])
        if one.sub_rule == "file":
            text, fix, form = "nothing names this file any more: {}.".format(was), "delete the file", "definition"
        elif one.sub_rule == "not-raised":
            text, fix, form = "nothing raises {} any more ({}), but it is still caught: {}.".format(name, was, still), "delete the class and its handlers", "definition"
        elif one.sub_rule == "tests-only":
            text, fix, form = "only tests use {} now: {} ({}).".format(name, was, still), "delete it with its tests, or say why it stays", "tests-only"
        else:
            text, fix = "nothing uses {} any more: {}.".format(name, was), "delete {}".format(rows(definition.line, definition.end_line))
            if one.along:
                fix += " and what only lost code still uses: " + ", ".join(
                    "{} ({}){}".format(full_name(each), place(each.path, each.line), " when {} {} gone too".format(", ".join(others), "are" if len(others) > 1 else "is") if others else "") for each, others in one.along)
            form = "definition"
        findings.add(CHECK, definition.path, definition.line, "LEFT_BEHIND", text, fix, sub_rule=sub_rule_of("LEFT_BEHIND", form))
