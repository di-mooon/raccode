"""Forms of SH_RM_RF_VARIABLE sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is
flagged); a whole new file is checked. The scripts have no set -u: set -u is a guard of its own (a form below)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

HEAD = "#!/bin/bash\nset -e\n"

FORMS = [
    # root-path
    Form("SH_RM_RF_VARIABLE/root-path", "naming: rm -rf /", FLAGGED, HEAD + "rm -rf /  # <-\n", "scripts/clean.sh"),
    Form("SH_RM_RF_VARIABLE/root-path", "arguments: rm -fr --no-preserve-root /*", FLAGGED,
         HEAD + "sudo rm -fr /*  # <-\n", "scripts/clean.sh"),
    Form("SH_RM_RF_VARIABLE/root-path", "strings: quoted \"/\"", FLAGGED, HEAD + "rm -r \"/\"  # <-\n", "scripts/clean.sh"),
    Form("SH_RM_RF_VARIABLE/root-path", "receiver: a folder under the root", NOT_FLAGGED,
         HEAD + "rm -rf /opt/app\n", "scripts/clean.sh"),
    # empty-variable
    Form("SH_RM_RF_VARIABLE/empty-variable", "naming: $dir/", FLAGGED,
         HEAD + "rm -rf \"$build_dir/\"  # <-\n", "scripts/clean.sh"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "naming: ${dir}/ unquoted", FLAGGED,
         HEAD + "rm -rfv ${repos_directory}/  # <-\n", "tools/cleanup-host"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "naming: a fixed folder before the variable", FLAGGED,
         HEAD + "rm -rf /opt/app/$release  # <-\n", "scripts/clean.sh"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "naming: a lone variable (empty: rm deletes nothing)", NOT_FLAGGED,
         HEAD + "rm -rfv \"${kolla_dev_repos_directory}\"\nrm -rf $old\n", "tools/cleanup-host"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "arguments: -R and a glob after the variable", FLAGGED,
         HEAD + "rm -R \"$target\"/*  # <-\n", "scripts/clean.sh"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "binding: a function parameter called with a variable", FLAGGED,
         HEAD + "wipe() {\n  rm -rf \"$1\"/*  # <-\n}\nwipe \"$TARGET\"\n", "scripts/clean.sh"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "binding: two unknown parts", FLAGGED,
         HEAD + "rm -rf \"$root/$name\"  # <-\n", "scripts/clean.sh"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "wrapping: sudo, after &&", FLAGGED,
         HEAD + "cd /srv && sudo rm -rf \"$OLD/\"  # <-\n", "scripts/clean.sh"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "iteration: loop over a command output", FLAGGED,
         HEAD + "for d in $(ls); do\n  rm -rf \"$base/$d\"  # <-\ndone\n", "scripts/clean.sh"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "arguments: ${x:?}", NOT_FLAGGED,
         HEAD + "rm -rf \"${build_dir:?}/\"\n", "scripts/clean.sh"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "wrapping: set -u", NOT_FLAGGED,
         "#!/bin/bash\nset -euo pipefail\nrm -rf \"$RUN_DIR\"\n", "scripts/clean.sh"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "binding: [[ a && -d \"$x\" ]] before", NOT_FLAGGED,
         HEAD + "if [[ \"$vol\" != \"glance\" && -d \"$vol\" ]]; then\n    rm -rfv  $vol\nfi\n", "tools/cleanup-host"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "binding: if ! x=$(mktemp -d ...)", NOT_FLAGGED,
         HEAD + "if ! probe=$(mktemp -d \"$DATA_DIR/probe.XXXXXX\"); then\n  exit 1\nfi\nrm -rf \"$probe\"\n",
         "scripts/check.sh"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "binding: python tempfile.mkdtemp", NOT_FLAGGED,
         HEAD + "_tmp=$(python -c \"import tempfile; print(tempfile.mkdtemp(suffix='.req'))\")\nrm -rf \"${_tmp}\"\n",
         "requirements/updater.sh"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "binding: a fixed part in the value", NOT_FLAGGED,
         HEAD + "tree=\"${work}/kit-tree\"\nrm -rf \"${tree}\"\n", "microvm/check.sh"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "binding: $(dirname ...)", NOT_FLAGGED,
         HEAD + "hook_dir=\"$(dirname \"${hook}\")\"\nrm -rf \"hooks/${hook_dir}\"\n", "git-shell-commands/init"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "iteration: loop over literal words", NOT_FLAGGED,
         HEAD + "for item in .config .cache .local; do\n  rm -rf \"${ACTIVE_HOME:?}/$item\"\ndone\n", "init-dev-user.sh"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "iteration: glob under a literal folder", NOT_FLAGGED,
         HEAD + "FOLDER_PATH=\"/etc/kolla\"\nfor dir in $FOLDER_PATH/*; do\n  rm -rfv $dir\ndone\n", "tools/cleanup-host"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "binding: function parameter every call passes as a literal", NOT_FLAGGED,
         HEAD + "goodbye() {\n  rm -rf */$1\n}\ngoodbye node_modules\ngoodbye .turbo\n", "internal/scripts/clean.sh"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "binding: local from a literal parameter", NOT_FLAGGED,
         HEAD + "backup() {\n  local SERVICE_FOLDER=$2\n  rm -rf \"$SERVICE_FOLDER/\"\n}\nbackup \"$DIR\" plane-db\n",
         "install.sh"),
    Form("SH_RM_RF_VARIABLE/empty-variable", "strings: glued to a fixed part", NOT_FLAGGED,
         HEAD + "rm -rf \"${f}.sig\" \"libvirt-python-$v\"\n", "scripts/clean.sh"),
]

AXES = {
    "SH_RM_RF_VARIABLE/root-path": {
        "binding": "n/a: the path is written literally",
        "iteration": "n/a: a loop does not change a literal path",
        "wrapping": "n/a: sudo is the same form (arguments: sudo rm -fr /*)",
        "async": "n/a: a background rm is the same rm",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
    "SH_RM_RF_VARIABLE/empty-variable": {
        "receiver": "n/a: rm is the only command checked; the path is the argument axis",
        "async": "n/a: a background rm is the same rm",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
}
