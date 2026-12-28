"""python -m raccode.names <project> [--sub <sub-rule>] [--file <path>]: findings of the whole project, one JSON line each."""
import argparse
import json
import os
import sys

from raccode.runtime import stay_offline
from raccode.model.api import ProjectModel
from raccode.model.index import run_git
from raccode.names.api import NameChecks


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("project")
    parser.add_argument("--sub", default="")
    parser.add_argument("--file", action="append", default=[])
    options = parser.parse_args()
    model = ProjectModel(options.project)
    checks = NameChecks(model, set(filter(None, options.sub.split(","))))
    listed = run_git(model.root, ["ls-files", "-z", "--", "*.html", "*.txt", "*.xml", "*.jinja", "*.jinja2"]) or ""
    templates = [path for path in listed.split("\0") if path.endswith((".html", ".jinja", ".jinja2")) or "templates/" in path]
    for file in options.file or model.files + templates:
        python = file.endswith(".py")
        text = "" if python else open(os.path.join(model.root, file), encoding="utf-8", errors="replace").read()
        for hit in checks.find(file) if python else checks.find_in_template(file, text):
            sys.stdout.write(json.dumps({"rule": hit.sub_rule, "file": hit.file, "line": hit.line, "name": hit.name, "text": hit.message}) + "\n")
    for file in sorted(checks.not_checked):
        sys.stderr.write("too much work for one file: {}\n".format(file))


stay_offline()
main()
