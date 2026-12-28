"""Tries the rules of raccode without labels: the same code written differently, repaired, or in a harmless place.

    python ci/rule_forms_check.py [CODE ...]     the rules (default: every Python rule), exit code 1 on a new hole, 2 when a review failed
    python ci/rule_forms_check.py CODE --show    with the code of every hole
    python ci/rule_forms_check.py CODE --update  writes the holes of these rules into the list of known ones
    python ci/rule_forms_check.py CODE/sub-rule --findings FILE    true findings of real projects instead of the forms
CODE/sub-rule: only this sub-rule. Options: --workers N (4), --json FILE (all results), --source FOLDER (src
of another version). FILE has JSON lines {"project": folder with git, "path": file, "line": number, "text": the finding}:
only findings that people called true, the tool cannot tell.

1. Same meaning: every FLAGGED form of ci/unit/review_forms/<code>.py and the defect of ci/rule_forms/pairs/ go through the
   transformations of ci/rule_forms/same_meaning.py: the finding has to stay. A lost one is a hole, when the code before
   and after leaves the same trace (ci/rule_forms/trace.py). "other CODE": only a neighbour rule reports the place.
2. Repaired: the repairs of ci/rule_forms/pairs/: the finding has to go.
   ci/rule_forms/repairs.py repairs the code of a form or of a real finding by itself; the repaired code goes through the
   transformations too: no finding on any of them.
3. Harmless: the same construct in a test, a script, a generated file and so on: no finding.
What an answer says: "ok" = the finding stands on the rewritten line (same meaning), or there is none (repaired, harmless).
"hole" = it does not. "unproven" (real findings only) = the answer changed, but the code cannot be run.
Same meaning = 18 runs with stand-ins for everything outside leave the same trace: strong evidence, no proof. The answer is
about these texts only: it says nothing about how often the rule is right in a project.
ci/rule_forms/known_holes.json holds the holes that are known; a new rule starts with none."""
import argparse
import ast
import importlib.util
import json
import sys
import time
import warnings
from collections import Counter, namedtuple
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ci"))
sys.path.insert(0, str(ROOT / "ci" / "unit"))
from rule_forms import pairs, real, repairs, run, shell, trace  # noqa: E402
from rule_forms.case import Case  # noqa: E402
from rule_forms.same_meaning import TRANSFORMATIONS  # noqa: E402
from rule_forms.source import NotApplicable  # noqa: E402

KNOWN = ROOT / "ci" / "rule_forms" / "known_holes.json"
FORMS = ROOT / "ci" / "unit" / "review_forms"
# Rules about files, other languages and migrations have no Python code to rewrite; name one to run it all the same
OTHER_RULES = ("PS_", "SH_", "ANSIBLE_", "MIGRATION_", "PROJECT_RULE", "TOKEN_IN_STORAGE", "NO_CSRF_TOKEN",
               "XSS", "SECRET_LITERAL")   # these two are worked on last, by their own order
# The rewriting is the repair itself, or it makes another defect than the one the rule is about
OTHER_MEANING = {
    "USE_EXISTING_CONSTANT": {"literal-to-constant"},
    "DUPLICATE_CONSTANT": {"literal-to-constant"},
    "UNUSED_NEW_CODE": {"function-to-staticmethod", "decorator-to-call"},
    "DUPLICATE_BLOCK": {"helper-same-module", "helper-same-class", "helper-other-module", "helper-loop-body"},
    "DUPLICATE_FUNCTION": {"helper-same-module", "helper-same-class", "helper-other-module", "helper-loop-body"},
    "SIMILAR_FUNCTION": {"helper-same-module", "helper-same-class", "helper-other-module", "helper-loop-body"},
}
# The defect may come back under the name of a neighbour: the reader is told all the same, only less exactly
NEIGHBOURS = (
    ("DUPLICATE_FUNCTION", "SIMILAR_FUNCTION", "DUPLICATE_BLOCK", "SIMILAR_QUERY"),
    ("DUPLICATE_CONSTANT", "USE_EXISTING_CONSTANT"),
    ("QUERY_IN_LOOP", "N_PLUS_ONE", "DRF_N_PLUS_ONE", "SERIALIZER_QUERY", "QUERY_IN_PROPERTY", "SAVE_IN_LOOP", "HTTP_IN_LOOP"),
    ("NO_TRANSACTION", "COUNTER_RACE", "STALE_SAVE", "SPLIT_COMMITS"),
    ("TASK_BEFORE_COMMIT", "EXTERNAL_IN_TRANSACTION"),
    ("OBJECT_NOT_FILTERED", "QUERYSET_NOT_FILTERED"),
    ("ALL_FIELDS", "MASS_ASSIGNMENT", "WRITABLE_OWNER"),
    ("COUNT_FOR_EXISTS", "LEN_OF_QUERYSET", "AGGREGATE_IN_PYTHON"),
    ("ERROR_LOST_CAUSE", "SWALLOWED_ERROR"),
)
WHOLE_PROJECT = {"DUPLICATE_CONSTANT", "USE_EXISTING_CONSTANT", "TEST_SKIPPED"}   # they compare the lines with the whole project
NOT_RUN = "cannot be run: "
VIEW_CHANGES = ("class-view-to-function", "function-view-to-class")   # another kind of entry: the trace cannot follow it
Try = namedtuple("Try", "code kind name title job places before after path rule functions rewritten", defaults=("", None, False))


def forms_module():
    spec = importlib.util.spec_from_file_location("rule_forms_unit", str(ROOT / "ci" / "unit" / "test_review_checks__forms.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def code_of(rule_id):
    return rule_id.split("/")[0]


def is_python_rule(code):
    return not code.startswith(OTHER_RULES)


def pairs_of(rule):
    """The pairs of a code and of its sub-rules; for a sub-rule its own pair, or the one of the code."""
    if "/" in rule:
        return [pairs.RULES[key] for key in (rule, code_of(rule)) if key in pairs.RULES][:1]
    return [pair for key, pair in pairs.RULES.items() if code_of(key) == rule]


def starting_points(rule, forms):
    """[(title, base files, branch files, whole, environment, path, line)] of the flagged Python lines of a rule."""
    points = []
    for name in forms.form_names():
        module = forms.load_forms_module(name)
        for index, form in enumerate(module.FORMS):
            if rule not in (form.rule_id, code_of(form.rule_id)) or (getattr(form, "expected", None) or getattr(form, "kind", "")) != "FLAGGED":
                continue
            base, branch, whole = forms.form_layout(name, module, index, form)
            environment = tuple(getattr(module, "ENVIRONMENT", {}).items())
            clean = {path: forms.strip_markers(text) for path, text in branch}
            files = {path: text for path, (text, _) in clean.items()}
            title = "{} | {}".format(form.rule_id, getattr(form, "axis_variant", None) or getattr(form, "axis", ""))
            for path, (_, lines) in clean.items():
                points += [(title, dict(base), files, whole, environment, path, line) for line in lines if is_known_language(path)]
    for pair in pairs_of(rule):
        files, path, line = pair.marked()
        if is_known_language(path):
            points.append(("pairs | defect", dict(pair.base), files, pair.whole, (), path, line))
    return points


def is_shell(path):
    return path.endswith((".sh", ".bash"))


def is_known_language(path):
    return path.endswith(".py") or is_shell(path)


def changes_for(rule, path):
    """(kind of case, transformations, repairs) of the language of a file."""
    if is_shell(path):
        return shell.ShellCase, shell.SAME, shell.REPAIRS.get(rule, {})
    return Case, TRANSFORMATIONS, repairs.REPAIRS.get(rule, repairs.REPAIRS.get(code_of(rule), {}))


def rewritten(rule, title, job, files, path, line, kind="same", trail=""):
    """Tries of every transformation that fits the place. trail: the repair the code went through before."""
    tries, branch = [], dict(job.branch)
    kind_of_case, transformations, _ = changes_for(rule, path)
    for name, change in transformations.items():
        if name in OTHER_MEANING.get(job.code, ()):
            continue
        try:
            variants = change(kind_of_case(files, path, line))
        except (NotApplicable, RecursionError):
            continue
        except SyntaxError as error:   # a mistake of the transformation, never of the rule
            tries.append(Try(job.code, kind, trail + name, title, None, {}, files, files, "no valid code: {}".format(error), rule))
            continue
        for variant in variants if isinstance(variants, list) else [variants]:
            changed = dict(branch, **variant.files)
            tries.append(Try(job.code, kind, trail + variant.name, title, job._replace(branch=tuple(changed.items())), variant.places,
                             files, dict(files, **variant.files), path, rule))
    return tries


def repaired_tries(rule, title, job, files, path, line, said=""):
    """The repairs that a program can write, plain and rewritten. said: the text of the finding."""
    tries, branch = [], dict(job.branch)
    kind_of_case, _, own_repairs = changes_for(rule, path)
    for change in own_repairs.values():
        try:
            case = kind_of_case(files, path, line)
            case.said = said
            variant = change(case)
        except (NotApplicable, SyntaxError, RecursionError):
            continue
        after = dict(files, **variant.files)
        fixed = job._replace(branch=tuple(dict(branch, **variant.files).items()))
        tries.append(Try(job.code, "repaired", variant.name, title, fixed, variant.places, files, after, path, rule))
        for place in sorted(variant.places.get(path) or ())[:1]:
            tries += [item._replace(rewritten=True) for item in rewritten(rule, title, fixed, after, path, place, "repaired", variant.name + ", ")]
    return tries


def same_meaning_tries(rule, forms):
    tries, code = [], code_of(rule)
    for title, base, branch, whole, environment, path, line in starting_points(rule, forms):
        job = run.Job(code, tuple(base.items()), tuple(branch.items()), whole, environment)
        files = dict(base, **branch)
        tries.append(Try(code, "start", "", title, job, {path: {line}}, files, files, path, rule))
        tries += rewritten(rule, title, job, files, path, line) + repaired_tries(rule, title, job, files, path, line)
    return tries


def pair_tries(rule):
    tries, code = [], code_of(rule)
    for pair in pairs_of(rule):
        files, path, line = pair.marked()
        tries.append(Try(code, "defect", "", "pairs | defect", run.Job(code, tuple(pair.base.items()), tuple(files.items()), pair.whole),
                         {path: {line}}, files, files, path, rule))
        for kind, name, changed, base in pair.changed():
            tries.append(Try(code, kind, name, "pairs | " + name, run.Job(code, tuple(base.items()), tuple(changed.items()), pair.whole),
                             {item: None for item in changed}, files, changed, path, rule))
    return tries


def real_tries(rule, places, workers):
    """(tries, [(place, why it was not run)]) of the true findings."""
    tries, left_out, projects, code = [], [], {}, code_of(rule)
    for place in places:
        project = projects.setdefault(place.root, None) or real.Project(place.root)
        projects[place.root] = project
        title = "{} | {}:{}".format(Path(place.root).name, place.path, place.line)
        reason = "the file cannot be read"
        for files in project.slices(place):
            branch = {place.path: files[place.path]}
            job = run.Job(code, tuple((path, text) for path, text in files.items() if path != place.path), tuple(branch.items()), code in WHOLE_PROJECT)
            start = Try(code, "start", "", title, job, {place.path: {place.line}}, branch, branch, place.path, rule)
            findings, error = run.run_jobs([job], workers)[run.key_of(job)]
            if is_found(start, findings):
                found = [start]
                if is_known_language(place.path):
                    found += rewritten(rule, title, job, files, place.path, place.line)
                    said = " ".join(item.text for item in findings if is_found(start, [item]))
                    found += repaired_tries(rule, title, job, files, place.path, place.line, said)
                    entry = own_function(files, place.path, place.line) if place.path.endswith(".py") else None
                    found = [item._replace(functions=entry) for item in found]
                tries += found
                break
            reason = error[-200:] or "not in the slice"
        else:
            left_out.append((title, reason))
    return tries, left_out


def is_of(item, attempt):
    """The finding belongs to the rule: to its sub-rule when one was asked for."""
    return item.code == attempt.code and ("/" not in attempt.rule or item.rule == attempt.rule)


def is_found(attempt, findings):
    """A finding of the rule on a line where it may stand after the change."""
    return any(is_of(item, attempt) and item.file in attempt.places
               and (attempt.places[item.file] is None or item.line in attempt.places[item.file]) for item in findings)


def state_of_lost(attempt, state):
    """The state of a lost or staying finding after a transformation: it counts only when the meaning is the same."""
    other = another_meaning(attempt)
    if other.startswith(NOT_RUN):
        return "unproven: " + other[len(NOT_RUN):]
    return "broken: another meaning, " + other if other else state


def another_meaning(attempt):
    """"" when the code before and after does the same."""
    if not attempt.path.endswith(".py") or attempt.name.split(", ")[-1] in VIEW_CHANGES:
        return ""
    if attempt.functions == ():
        return NOT_RUN + "it does not stand in a function or method of the module"
    if attempt.functions is None:
        return trace.difference(attempt.before, attempt.after, attempt.path)
    changed = {path: text for path, text in attempt.after.items() if attempt.before.get(path) != text}
    try:   # the rest of a real project is left out: everything imported is a stand-in
        return trace.difference({attempt.path: attempt.before[attempt.path]}, dict({attempt.path: attempt.before[attempt.path]}, **changed),
                                attempt.path, list(attempt.functions))
    except (Exception, SystemExit) as error:   # code of a project may do anything when it is run
        return NOT_RUN + "{}: {}".format(type(error).__name__, str(error)[:200])


def own_function(files, path, line):
    """((class or "", function),) of a finding, the entry the trace runs; () when it stands somewhere else."""
    case = Case(files, path, line)
    function, parents = case.function, case.text.parents
    if function is None:
        return ()
    owner = parents.get(function)
    if isinstance(owner, ast.ClassDef) and isinstance(parents.get(owner), ast.Module):
        return ((owner.name, function.name),)
    return (("", function.name),) if isinstance(owner, ast.Module) else ()


def neighbours_of(code):
    return next((family for family in NEIGHBOURS if code in family), (code,))


def ask_neighbours(attempts, workers):
    """{attempt: findings} of the whole family of a rule."""
    if not attempts:
        return {}
    jobs = {id(item): item.job._replace(code=",".join(neighbours_of(item.code))) for item in attempts}
    results = run.run_jobs(list(jobs.values()), workers)
    return {key: results[run.key_of(job)][0] for key, job in jobs.items()}


def judge(attempts, results, workers=1):
    """[(attempt, state)]; state: ok, hole, "other CODE" (a neighbour reports the place), "unproven: ..." (the code cannot
    be run, so nobody knows whether the meaning stayed), "broken: ..." (the try itself is wrong)."""
    judged, lost, starts, numbers, quiet = [], [], {}, {}, []
    defects = [item for item in attempts if item.kind == "defect" and item.job is not None]
    # the defect of the pair has the name of a neighbour: its repairs are looked at under the names of the whole family
    by_family = any(not results[run.key_of(item.job)][1] and not is_found(item, results[run.key_of(item.job)][0]) for item in defects)
    for attempt in attempts:
        if attempt.kind == "start":
            findings = results[run.key_of(attempt.job)][0]
            starts[attempt.title, attempt.path] = is_found(attempt, findings)
            numbers[attempt.title, attempt.path] = sum(is_of(item, attempt) for item in findings)
    for attempt in attempts:
        if attempt.job is None:
            judged.append((attempt, "broken: " + attempt.path))
            continue
        findings, error = results[run.key_of(attempt.job)]
        if error:
            judged.append((attempt, "broken: " + error))
        elif attempt.kind == "start":
            judged.append((attempt, "ok" if is_found(attempt, findings) else "broken: the form itself is not reported"))
        elif attempt.kind != "start" and not starts.get((attempt.title, attempt.path), True):
            continue
        elif attempt.kind in ("same", "defect", "also"):
            is_there = any(is_of(item, attempt) for item in findings) if attempt.kind == "also" else is_found(attempt, findings)
            (judged if is_there else lost).append((attempt, "ok") if is_there else attempt)
        elif (attempt.title, attempt.path) in starts:   # a repair by a program: other findings of the file stay
            number = sum(is_of(item, attempt) for item in findings)
            is_there = is_found(attempt, findings) or number >= numbers[attempt.title, attempt.path]
            judged.append((attempt, "ok" if not is_there else state_of_lost(attempt, "hole") if attempt.rewritten else "hole"))
        elif by_family:
            quiet.append(attempt)
        else:
            judged.append((attempt, "hole" if any(item.code == attempt.code for item in findings) else "ok"))
    wider = ask_neighbours(lost + quiet, workers)
    for attempt in lost:
        near = [item.rule for item in wider.get(id(attempt), ()) if is_found(attempt._replace(code=item.code, rule=""), [item])
                or attempt.kind == "defect" and item.file in attempt.places]   # a neighbour may name another line of it
        silent = "broken: the form itself is not reported" if attempt.kind == "defect" else "hole"
        state = "other " + near[0] if near else silent
        judged.append((attempt, state_of_lost(attempt, state) if attempt.kind == "same" else state))
    judged += [(attempt, "hole" if wider.get(id(attempt)) else "ok") for attempt in quiet]
    return judged


def key_of_hole(attempt):
    return "{} | {} | {}".format(attempt.kind, attempt.name, attempt.title)


def share(judged, *kinds):
    states = [state for attempt, state in judged if attempt.kind in kinds and not state.startswith(("broken", "unproven"))]
    return "{}/{}".format(len(states) - states.count("hole"), len(states)) if states else "-"


def report(code, judged, known, is_shown):
    holes = [attempt for attempt, state in judged if state == "hole"]
    new = [attempt for attempt in holes if key_of_hole(attempt) not in known]
    gone = sorted(set(known) - {key_of_hole(attempt) for attempt in holes})
    print("{:<28} same meaning {:>9}  repaired {:>5}  harmless {:>5}  holes {} (new {})".format(
        code, share(judged, "same", "also"), share(judged, "repaired"), share(judged, "harmless"), len(holes), len(new)))
    total = Counter(attempt.name for attempt, state in judged if attempt.kind == "same" and not state.startswith(("broken", "unproven")))
    lost = Counter(attempt.name for attempt in holes if attempt.kind == "same")
    for name, number in lost.most_common():
        print("    lost after {}: {} of {}".format(name, number, total[name]))
    others = Counter((attempt.name, state) for attempt, state in judged if state.startswith("other"))
    for (name, state), number in others.most_common():
        print("    after {} only {}: {}".format(name, state[6:], number))
    for attempt in holes:
        if attempt.kind != "same":
            print("    {} {}: {}".format("silent though the defect is there," if attempt.kind == "also" else "reported although", attempt.kind, attempt.name))
    for attempt, state in judged:
        if state.startswith("broken") and (is_shown or attempt.kind != "same" or attempt.job is None):
            print("    not judged: {} {}: {}".format(attempt.name, attempt.title, state[8:308]))
    unproven = Counter(state[10:] for _, state in judged if state.startswith("unproven"))
    for reason, number in unproven.most_common(5):
        print("    changed answer, not judged, the code cannot be run: {} x {}".format(number, reason))
    if is_shown:
        for attempt in holes:
            print("\n--- {} [{}] {}".format(code, attempt.name, attempt.title))
            for path, text in attempt.after.items():
                if attempt.before.get(path) != text:
                    print("# {}\n{}".format(path, text.rstrip()))
    if gone:
        print("    no hole any more: {} (--update takes them out of the list)".format(len(gone)))
    return new


def tell_failed(results):
    """A review that did not run finds nothing, which looks like a rule without holes."""
    failed = Counter(error for _, error in results.values() if error)
    if failed:
        print("NOT CHECKED: the review failed on {} of {} sets of files, most often: {}".format(
            sum(failed.values()), len(results), failed.most_common(1)[0][0][:300]))
    return bool(failed)


def rows_of(judged):
    return [{"kind": item.kind, "name": item.name, "title": item.title, "state": state, "path": item.path,
             "code": {path: text for path, text in item.after.items() if item.before.get(path) != text} if state == "hole" else {}}
            for item, state in judged]


def check_findings(arguments):
    """The true findings of one rule in real projects."""
    started, places = time.time(), real.places_from(arguments.findings)
    if len(arguments.codes) != 1:
        print("--findings needs one CODE or CODE/sub-rule")
        return 2
    rule, judged, left_out = arguments.codes[0], [], []
    for place in places:
        tries, missing = real_tries(rule, [place], arguments.workers)
        left_out += missing
        judged += judge(tries, run.run_jobs([item.job for item in tries if item.job], arguments.workers), arguments.workers)
        if arguments.json:   # after each finding: a stopped run keeps what it has
            Path(arguments.json).write_text(json.dumps({"judged": rows_of(judged), "not_run": left_out}, ensure_ascii=False), encoding="utf-8")
    report(rule, judged, [], arguments.show)
    for title, reason in left_out:
        print("    not run: {}: {}".format(title, reason))
    print("{} findings, {} not run, {:.0f} s".format(len(places), len(left_out), time.time() - started))
    return 1 if any(state == "hole" for _, state in judged) else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("codes", nargs="*", metavar="CODE")
    parser.add_argument("--show", action="store_true")
    parser.add_argument("--update", action="store_true")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--json")
    parser.add_argument("--findings")
    parser.add_argument("--source", default=str(ROOT / "src"))
    arguments = parser.parse_args()
    warnings.simplefilter("ignore")
    started = time.time()
    forms = forms_module()
    run.load_package(arguments.source)
    if arguments.findings:
        return check_findings(arguments)
    codes = arguments.codes or sorted({code_of(form.rule_id) for name in forms.form_names() for form in forms.load_forms_module(name).FORMS} | set(map(code_of, pairs.RULES)))
    codes = [code for code in codes if arguments.codes or is_python_rule(code)]
    known = json.loads(KNOWN.read_text(encoding="utf-8")) if KNOWN.exists() else {}
    attempts = {rule: same_meaning_tries(rule, forms) + pair_tries(rule) for rule in codes}
    for code, items in attempts.items():
        if not items:
            print("{}: no form with a marked Python or shell line and no pair in ci/rule_forms/pairs".format(code))
    results = run.run_jobs([item.job for items in attempts.values() for item in items if item.job], arguments.workers)
    new, saved = [], {}
    for code, items in attempts.items():
        judged = judge(items, results, arguments.workers)
        new += report(code, judged, known.get(code, []), arguments.show)
        saved[code] = rows_of(judged)
        if arguments.update:
            known[code] = sorted({key_of_hole(item) for item, state in judged if state == "hole"})
    if arguments.update:
        text = json.dumps({code: holes for code, holes in sorted(known.items()) if holes}, indent=1, ensure_ascii=False)
        KNOWN.write_text(text + "\n", encoding="utf-8", newline="\n")
    if arguments.json:
        Path(arguments.json).write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
    print("{} rules, {} sets of files, {} new holes, {:.0f} s".format(len(codes), len(results), len(new), time.time() - started))
    return 2 if tell_failed(results) else 1 if new and not arguments.update else 0


if __name__ == "__main__":
    sys.exit(main())
