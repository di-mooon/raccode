"""Forms of SHELL sub-rules: data for ci/unit/test_review_checks__forms.py."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code files", defaults=({},))   # files: the base commit
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
LIBRARY = "DIR=\"$(cd \"$(dirname \"$0\")\" && pwd)\"\nsource \"$DIR/lib.sh\"{}\n"

FORMS = [
    Form("SHELL/failure-not-seen", "naming: migrate, then the server", FLAGGED,
         {"start.sh": "#!/bin/sh\npython manage.py migrate  # <-\nexec gunicorn app\n"}),
    Form("SHELL/failure-not-seen", "wrapping: all the work in main", FLAGGED,
         {"build.sh": "#!/bin/bash\nmain() {\n  npm ci  # <-\n  npm run build\n}\nmain \"$@\"\n"}),
    Form("SHELL/failure-not-seen", "strings: a message of success after the failed step", FLAGGED,
         {"backup.sh": "#!/bin/sh\npg_dump db > a.sql  # <-\necho \"backup is done\"\n"}),
    Form("SHELL/failure-not-seen", "naming: set -e", NOT_FLAGGED,
         {"start.sh": "#!/bin/sh\nset -e\npython manage.py migrate\nexec gunicorn app\n"}),
    Form("SHELL/failure-not-seen", "wrapping: &&, ||, $? on the next line", NOT_FLAGGED,
         {"a.sh": "#!/bin/sh\nnpm ci && npm run build\n", "b.sh": "#!/bin/sh\nnpm ci || exit 1\nnpm run build\n",
          "c.sh": "#!/bin/sh\nnpm ci\nif [ $? -ne 0 ]; then exit 1; fi\nnpm run build\n"}),
    Form("SHELL/failure-not-seen", "binding: set -e of a file it reads", NOT_FLAGGED,
         {"a.sh": "source \"$(dirname \"$0\")/lib/common.sh\"\nnpm ci\nnpm run build\n"}, {"lib/common.sh": "set -euo pipefail\n"}),
    Form("SHELL/failure-not-seen", "binding: set -e of a library without .sh, shopt", NOT_FLAGGED,
         {"a.sh": ". ./common\nnpm ci\nnpm run build\n", "b.sh": "#!/bin/bash\nshopt -so errexit\nnpm ci\nnpm run build\n"}, {"common": "set -e\n"}),
    Form("SHELL/script-file-missing", "strings: a test with other quotes, braces or a variable before it", NOT_FLAGGED,
         {"ci/a.sh": "DIR=\"$(cd \"$(dirname \"$0\")\" && pwd)\"\n[[ -f ${DIR}/lib.sh ]] || exit 0\nsource \"$DIR/lib.sh\"\n",
          "ci/b.sh": "DIR=\"$(cd \"$(dirname \"$0\")\" && pwd)\"\nL=\"$DIR/lib.sh\"\n[ -f \"$L\" ] || exit 0\nsource \"$DIR/lib.sh\"\n"}),
    Form("SHELL/script-file-missing", "naming: the library has another name", FLAGGED, {"ci/a.sh": LIBRARY.format("  # <-")}, {"ci/common.sh": ""}),
    Form("SHELL/script-file-missing", "naming: it is there", NOT_FLAGGED, {"ci/a.sh": LIBRARY.format("")}, {"ci/lib.sh": "a=1\n"}),
    Form("SHELL/error-exits-with-zero", "strings: a message of an error, exit without a number", FLAGGED,
         {"a.sh": "if [ -z \"$1\" ]; then\n  echo \"error: no name\"\n  exit  # <-\nfi\n"}),
    Form("SHELL/error-exits-with-zero", "strings: exit 1; a message that is no error", NOT_FLAGGED,
         {"a.sh": "if [ -z \"$1\" ]; then\n  echo \"error: no name\"\n  exit 1\nfi\n", "b.sh": "if [ -z \"$1\" ]; then\n  echo \"nothing to do\"\n  exit\nfi\n"}),
    Form("SHELL/empty-test-never-runs", "binding: grep without a match stops the script first", FLAGGED,
         {"a.sh": "set -e\nx=$(grep a b)\nif [ -z \"$x\" ]; then  # <-\n  echo none\nfi\n"}),
    Form("SHELL/empty-test-never-runs", "binding: || true", NOT_FLAGGED,
         {"a.sh": "set -e\nx=$(grep a b || true)\nif [ -z \"$x\" ]; then\n  echo none\nfi\n"}),
    Form("SHELL/counter-stops-script", "binding: a counter that starts at 0", FLAGGED, {"a.sh": "set -e\nn=0\n((n++))  # <-\n"}),
    Form("SHELL/counter-stops-script", "binding: a counter that starts at 1", NOT_FLAGGED, {"a.sh": "set -e\nn=1\n((n++))\n"}),
    Form("SHELL/poll-without-pause", "iteration: only a message in the loop", FLAGGED,
         {"a.sh": "until curl -f http://a/; do  # <-\n  echo waiting\ndone\n"}),
    Form("SHELL/poll-without-pause", "iteration: sleep; the command waits itself", NOT_FLAGGED,
         {"a.sh": "until curl -f http://a/; do\n  sleep 1\ndone\n", "b.sh": "until kubectl wait --timeout=30s pod/a; do\n  echo waiting\ndone\n"}),

    Form("SHELL/failure-not-seen", "binding: set -e of another machine, of a library in another folder", FLAGGED,
         {"a.sh": "npm run build  # <-\nrsync -a dist/ a@b:/srv/\nssh a@b 'set -e; systemctl reload nginx'\n",
          "b.sh": ". ./common\nnpm run build  # <-\nrsync -a dist/ a@b:/srv/\n", "common": "A=1\n", "other/common": "set -e\n"}),
    Form("SHELL/script-file-missing", "strings: a test that stops the script, bash -x", FLAGGED,
         {"ci/a.sh": "DIR=\"$(cd \"$(dirname \"$0\")\" && pwd)\"\n[ -f \"$DIR/lib.sh\" ] || { echo no; exit 1; }\nsource \"$DIR/lib.sh\"  # <-\n",
          "ci/b.sh": "DIR=\"$(cd \"$(dirname \"$0\")\" && pwd)\"\nif [ -n \"$D\" ]; then bash -x \"$DIR/run.sh\"; fi\nbash \"$DIR/run.sh\"  # <-\n"}),
]

# the axes are ways to write one thing in a program; the files here are configuration and shell commands
NO_PROGRAM = {
    "naming": "n/a: the rule compares values, not names", "receiver": "n/a: no objects and methods",
    "arguments": "n/a: the rule reads no options", "iteration": "n/a: nothing is repeated",
    "binding": "n/a: one place gives the value", "strings": "n/a: a value is written in one way only",
    "wrapping": "n/a: no functions around it", "async": "n/a: no async", "py2": "n/a: not Python", "js": "n/a: not JavaScript",
}
AXES = {
    "SHELL/failure-not-seen": NO_PROGRAM,
    "SHELL/script-file-missing": NO_PROGRAM,
    "SHELL/error-exits-with-zero": NO_PROGRAM,
    "SHELL/empty-test-never-runs": NO_PROGRAM,
    "SHELL/counter-stops-script": NO_PROGRAM,
    "SHELL/poll-without-pause": NO_PROGRAM,
}
