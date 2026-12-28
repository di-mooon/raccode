"""Unit tests: every kind of finding that is on by default names its place both in the check of a whole project (--all) and in the check of one folder (--path, test_review_checks__modes_folder.py).

The samples are the FLAGGED forms of ci/unit/review_forms, the settings are the default ones. A kind that speaks about a branch and is silent in one of these
modes stands in ONLY_FOR_A_BRANCH with the reason: so the silence of a new kind does not stay unnoticed."""
import json
import os
import sys
import unittest

from load_modules import REPO
from test_review_checks__forms import Job, form_names, load_forms_module, run_in_copies, run_in_workers

CATALOG = REPO / "src" / "raccode" / "data" / "review-rules-catalog.json"
EXAMPLES_OF_A_KIND = 3
NEEDS_THE_VERSION_BEFORE = "compares the code with what was there before the branch"
# {kind: why it speaks only about a branch}
ONLY_FOR_A_BRANCH = {
    "CHANGED_RETURN/callers-use-old-value": NEEDS_THE_VERSION_BEFORE,
    "DRF_N_PLUS_ONE/serializer-changed": NEEDS_THE_VERSION_BEFORE,
    "DRF_N_PLUS_ONE/serializer-changed-hint": NEEDS_THE_VERSION_BEFORE,
    "LEFT_BEHIND/lost-its-last-use": NEEDS_THE_VERSION_BEFORE,
    "TASK_CONTRACT/parameters-reordered": NEEDS_THE_VERSION_BEFORE,
    "UNKNOWN_MEMBER/lost-in-this-branch": NEEDS_THE_VERSION_BEFORE,
    "OPTION_NEVER_PASSED/every-caller-known": "a parameter is asked about where the branch adds it or removes its last use in a call",
    "ALREADY_CHECKED/one-value-parameter": "in old code a parameter that nobody passes is more often left on purpose: 20 of 33 findings are right",
    "DUPLICATE_BLOCK/block-copy": "in a whole project DUPLICATE_FUNCTION speaks about the same place",
    "DUPLICATE_BLOCK/existing-helper": "in a whole project DUPLICATE_FUNCTION speaks about the same place",
    "DUPLICATE_TEST/test-helper": "speaks about new tests beside old ones",
    "DUPLICATE_TEST/test-repeat": "speaks about new tests beside old ones",
}


class ModeJob(Job):
    """A sample that is not checked as a branch."""

    def __init__(self, mode, *place):
        super().__init__(*place)
        self.mode = mode

    def environment(self, folder):
        return {**super().environment(folder), "REVIEW_ALL_CODES": ""}

    def prepare(self, folder, empty_repository, environment):
        of_the_branch = super().prepare(folder, empty_repository, environment)
        if self.mode == "--base":
            return of_the_branch
        return ["--all", "--no-django"] if self.mode == "--all" else ["--path", os.path.dirname(min(self.marked)) or ".", "--no-django"]

    def is_told(self):
        return not self.error and self.completed.returncode == 0 and "Rule: {}.".format(self.form.rule_id) in self.completed.stdout


def switched_on():
    codes = json.loads(CATALOG.read_text(encoding="utf-8"))
    return {"{}/{}".format(code["code"], one["id"]) for code in codes if "default_off" not in code for one in code.get("sub_rules", ()) if "default_off" not in one}


def examples(kinds):
    """{kind: [(name of the module of forms, module, number, form)]}"""
    found = {}
    for name in form_names():
        module = load_forms_module(name)
        for number, form in enumerate(module.FORMS):
            is_flagged = (getattr(form, "expected", None) or getattr(form, "kind", "")) == "FLAGGED"
            if is_flagged and form.rule_id in kinds and len(found.setdefault(form.rule_id, [])) < EXAMPLES_OF_A_KIND:
                found[form.rule_id].append((name, module, number, form))
    return found


def told_by(wanted):
    """{(mode, kind)} that the check spoke about. wanted: [(mode, sample)]"""
    jobs = [ModeJob(mode, *place) for mode, place in wanted]
    (run_in_copies if sys.platform.startswith("linux") else run_in_workers)(jobs)
    return {(job.mode, job.form.rule_id) for job in jobs if job.is_told()}


def silent_kinds(mode):
    """[a kind that the check of a branch speaks about, while in this mode no sample is named]"""
    found = examples(switched_on())
    told = told_by([(mode, places[0]) for places in found.values()])
    left = [kind for kind in found if (mode, kind) not in told]       # there are few: all samples and the check of a branch for them
    told |= told_by([(one, place) for one in ("--base", mode) for kind in left for place in found[kind]])
    return sorted(kind for kind in left if ("--base", kind) in told and (mode, kind) not in told)


class TestKindsInEveryMode(unittest.TestCase):
    maxDiff = None

    def test_the_whole_project(self):
        self.assertEqual(sorted(ONLY_FOR_A_BRANCH), silent_kinds("--all"))

    def test_every_kind_has_an_example(self):
        kinds = switched_on()
        self.assertEqual([], sorted(kinds - set(examples(kinds))))


if __name__ == "__main__":
    unittest.main()
