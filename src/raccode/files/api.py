"""Checks of Dockerfiles, compose files, CI, dependency manifests and scripts against the whole project.
Python 3.10+, needs PyYAML.

    python -m raccode.files [folder of the repository] [--rule <code or sub-rule>] [--unread] [--counts]

Every rule compares two places of the repository: a name one file uses and no file defines, a path that does not exist,
two values that must be equal. What a linter of one of these file types already reports is not here.

    result = check(root, files=None)      # .findings, .unread, .failed
A finding has related places: a change in any of them can cause it. files/review.py: which findings belong to a branch.
"""
import argparse
import collections
import os
import re

from raccode.files import rules_ansible as files_rules_ansible
from raccode.files import rules_ci as files_rules_ci
from raccode.files import rules_compose as files_rules_compose
from raccode.files import rules_deps as files_rules_deps
from raccode.files import rules_docker as files_rules_docker
from raccode.files import rules_shell as files_rules_shell
from raccode.files.facts import Facts
from raccode.files.project import ProjectFiles
from raccode.runtime import ops_areas

RULE_MODULES = (files_rules_docker, files_rules_compose, files_rules_ci, files_rules_deps,
                files_rules_shell)
OPS_MODULES = (files_rules_ansible,)


class Result:
    def __init__(self, findings, unread, failed):
        self.findings = findings
        self.unread = unread    # [(path, line, reason)]: files no rule could look at
        self.failed = failed    # [(rule, error)]


def check(root, files=None, only="", project=None):
    """All findings for the repository, in the order of the paths; each place and message once. project: its files, for a caller
    that goes on with what the rules have read."""
    project = project or ProjectFiles(root, files)
    try:
        return check_project(project, only)
    finally:
        project.close()


def check_project(project, only=""):
    facts = Facts(project)
    found = {}
    failed = []
    for module in RULE_MODULES + OPS_MODULES if ops_areas() else RULE_MODULES:
        for rule in module.rules():
            try:
                for finding in rule(facts):
                    if not only or only in (finding.code, finding.sub_rule, f"{finding.code}/{finding.sub_rule}"):
                        found.setdefault(finding.key(), finding)
            except (AttributeError, IndexError, KeyError, TypeError, ValueError, RecursionError, re.error) as error:
                failed.append((rule.__name__, repr(error)))   # one broken rule does not hide the others
    unread = sorted(set(facts.project.unread))
    return Result([found[key] for key in sorted(found) if not is_repeated(facts.project, found[key], found)], unread, failed)


def is_repeated(project, finding, found):
    """The file is a link to another file of the repository, and the finding is reported there."""
    full = os.path.join(project.root, finding.path)
    if not os.path.islink(full):
        return False
    target = os.path.relpath(os.path.realpath(full), os.path.realpath(project.root)).replace(os.sep, "/")
    return any(other.path == target and other.line == finding.line and other.sub_rule == finding.sub_rule for other in found.values())


def main(arguments=None):
    about = __doc__.split("\n", maxsplit=1)[0]
    parser = argparse.ArgumentParser(description=about.replace(" and scripts", ", scripts and Ansible roles") if ops_areas() else about)
    parser.add_argument("root", nargs="?", default=".")
    parser.add_argument("--rule", default="", help="only this code or sub-rule")
    parser.add_argument("--unread", action="store_true", help="list the files that could not be read")
    parser.add_argument("--counts", action="store_true", help="only the number of findings of each rule")
    options = parser.parse_args(arguments)
    result = check(options.root, only=options.rule)
    counts = collections.Counter(f"{finding.code}/{finding.sub_rule}" for finding in result.findings)
    for finding in () if options.counts else result.findings:
        print(f"{finding.path}:{finding.line}: {finding.code}/{finding.sub_rule}: {finding.message}. Fix: {finding.fix}")
    for name, count in counts.most_common():
        print(f"{count:4} {name}")
    if options.unread:
        for path, line, reason in result.unread:
            print(f"not read: {path}:{line}: {reason}")
    elif result.unread:
        print(f"not read: {len(result.unread)} files (--unread lists them)")
    for name, error in result.failed:
        print(f"the rule {name} failed: {error}")
    return 0
