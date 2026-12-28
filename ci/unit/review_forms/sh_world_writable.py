"""Forms of SH_WORLD_WRITABLE sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is
flagged); a whole new file is checked."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

HEAD = "#!/bin/bash\nset -euo pipefail\n"

FORMS = [
    # chmod-mode
    Form("SH_WORLD_WRITABLE/chmod-mode", "naming: chmod 777", FLAGGED, HEAD + "chmod 777 /opt/app  # <-\n", "scripts/setup.sh"),
    Form("SH_WORLD_WRITABLE/chmod-mode", "arguments: -R 0777", FLAGGED, HEAD + "chmod -R 0777 state  # <-\n", "start.sh"),
    Form("SH_WORLD_WRITABLE/chmod-mode", "arguments: long option before the mode", FLAGGED,
         HEAD + "chmod --recursive 666 /srv/data  # <-\n", "scripts/setup.sh"),
    Form("SH_WORLD_WRITABLE/chmod-mode", "arguments: a+w", FLAGGED, HEAD + "chmod a+w /srv/data  # <-\n", "scripts/setup.sh"),
    Form("SH_WORLD_WRITABLE/chmod-mode", "arguments: u+x,o+w list", FLAGGED,
         HEAD + "chmod u+x,o+w /srv/run.sh  # <-\n", "scripts/setup.sh"),
    Form("SH_WORLD_WRITABLE/chmod-mode", "strings: quoted mode", FLAGGED, HEAD + "chmod '0777' /srv/data  # <-\n",
         "scripts/setup.sh"),
    Form("SH_WORLD_WRITABLE/chmod-mode", "wrapping: sudo, after ||", FLAGGED,
         HEAD + "chown -R 999:999 state || sudo chmod -R 777 state  # <-\n", "start.sh"),
    Form("SH_WORLD_WRITABLE/chmod-mode", "arguments: 1777 sticky", NOT_FLAGGED, HEAD + "chmod 1777 /srv/tmp\n", "scripts/setup.sh"),
    Form("SH_WORLD_WRITABLE/chmod-mode", "arguments: 775 and u+w", NOT_FLAGGED,
         HEAD + "chmod 775 /srv/data\nchmod u+w /srv/run.sh\n", "scripts/setup.sh"),
    Form("SH_WORLD_WRITABLE/chmod-mode", "wrapping: CI log folder in tests/", NOT_FLAGGED,
         HEAD + "chmod -R 777 ${LOG_DIR}\n", "tests/read_logs.sh"),
    Form("SH_WORLD_WRITABLE/chmod-mode", "strings: only printed", NOT_FLAGGED,
         HEAD + "echo \"if it fails, run: chmod -R 777 state\"\n", "start.sh"),
    # mode-option
    Form("SH_WORLD_WRITABLE/mode-option", "naming: mkdir -m 777", FLAGGED, HEAD + "mkdir -p -m 777 /srv/drop  # <-\n",
         "scripts/setup.sh"),
    Form("SH_WORLD_WRITABLE/mode-option", "naming: install -m 0777", FLAGGED,
         HEAD + "install -m 0777 app.sh /usr/local/bin/app  # <-\n", "scripts/setup.sh"),
    Form("SH_WORLD_WRITABLE/mode-option", "arguments: --mode=a+w", FLAGGED,
         HEAD + "mkdir --mode=a+w /srv/drop  # <-\n", "scripts/setup.sh"),
    Form("SH_WORLD_WRITABLE/mode-option", "arguments: -m 755", NOT_FLAGGED, HEAD + "install -m 755 app.sh /usr/local/bin/app\n",
         "scripts/setup.sh"),
    # umask-open
    Form("SH_WORLD_WRITABLE/umask-open", "naming: umask 000", FLAGGED, HEAD + "umask 000  # <-\n", "scripts/setup.sh"),
    Form("SH_WORLD_WRITABLE/umask-open", "arguments: umask 0", FLAGGED, HEAD + "umask 0  # <-\nmkdir /srv/x\n", "scripts/setup.sh"),
    Form("SH_WORLD_WRITABLE/umask-open", "arguments: umask 022 and 002", NOT_FLAGGED,
         HEAD + "umask 022\numask 002\n", "scripts/setup.sh"),
]

AXES = {
    "SH_WORLD_WRITABLE/chmod-mode": {
        "receiver": "n/a: the mode decides, not the path",
        "iteration": "n/a: a loop does not change the mode",
        "binding": "n/a: a mode in a variable ($MODE) is not read",
        "async": "n/a: a background chmod is the same chmod",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
    "SH_WORLD_WRITABLE/mode-option": {
        "receiver": "n/a: the mode decides, not the path",
        "iteration": "n/a: a loop does not change the mode",
        "binding": "n/a: a mode in a variable is not read",
        "strings": "n/a: the mode pattern is the chmod-mode one (quoted mode)",
        "wrapping": "n/a: sudo and the test-path exemption are the chmod-mode ones",
        "async": "n/a: a background command is the same command",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
    "SH_WORLD_WRITABLE/umask-open": {
        "receiver": "n/a: umask has no path",
        "iteration": "n/a: a loop does not change the mask",
        "binding": "n/a: a mask in a variable is not read",
        "strings": "n/a: umask takes a bare number",
        "wrapping": "n/a: the test-path exemption is the chmod-mode one",
        "async": "n/a: umask changes the shell itself",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
}
