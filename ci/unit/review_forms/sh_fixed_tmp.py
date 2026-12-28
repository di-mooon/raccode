"""Forms of SH_FIXED_TMP sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is
flagged); a whole new file is checked. SUPPORT_FILES: other files of the repository (a CI workflow)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

HEAD = "#!/bin/bash\nset -euo pipefail\n"
SUPPORT_FILES = {".github/workflows/sync.yml": "jobs:\n  sync:\n    steps:\n      - run: bash backend/scripts/make_mirror.sh\n"}

FORMS = [
    # fixed-file
    Form("SH_FIXED_TMP/fixed-file", "naming: curl -o /tmp/name", FLAGGED,
         HEAD + "curl -fsS -o /tmp/release.json \"$url\"  # <-\n", "installer/get.sh"),
    Form("SH_FIXED_TMP/fixed-file", "arguments: redirect >", FLAGGED,
         HEAD + "echo \"$config\" > /tmp/app.conf  # <-\n", "installer/conf.sh"),
    Form("SH_FIXED_TMP/fixed-file", "arguments: tee", FLAGGED,
         HEAD + "make 2>&1 | tee /tmp/build.log  # <-\n", "installer/build.sh"),
    Form("SH_FIXED_TMP/fixed-file", "binding: assigned to a variable", FLAGGED,
         HEAD + "prices_file=\"/tmp/app-prices.xml\"  # <-\necho \"<PRICES/>\" > \"$prices_file\"\n", "installer/prices.sh"),
    Form("SH_FIXED_TMP/fixed-file", "wrapping: sudo, target of cp", FLAGGED,
         HEAD + "sudo cp app.deb /tmp/app.deb  # <-\nsudo dpkg -i /tmp/app.deb\n", "installer/app.sh"),
    Form("SH_FIXED_TMP/fixed-file", "binding: mktemp in the file", NOT_FLAGGED,
         HEAD + "work=$(mktemp -d)\ncurl -fsS -o /tmp/release.json \"$url\"\n", "installer/get.sh"),
    Form("SH_FIXED_TMP/fixed-file", "strings: $$ in the name", NOT_FLAGGED,
         HEAD + "curl -fsS -o /tmp/release.$$ \"$url\"\n", "installer/get.sh"),
    Form("SH_FIXED_TMP/fixed-file", "wrapping: a container entrypoint", NOT_FLAGGED,
         HEAD + "echo \"$$\" > /tmp/app.pid\nexec app\n", "docker-entrypoint.sh"),
    Form("SH_FIXED_TMP/fixed-file", "wrapping: a container script (docker/)", NOT_FLAGGED,
         HEAD + "cat > /tmp/policy.json <<EOF\n{}\nEOF\n", "docker/minio-init.sh"),
    Form("SH_FIXED_TMP/fixed-file", "wrapping: a CI script (ci/)", NOT_FLAGGED,
         HEAD + "pnpm run start > /tmp/start.log 2>&1 &\n", "scripts/ci/e2e.sh"),
    Form("SH_FIXED_TMP/fixed-file", "wrapping: a script a CI workflow calls", NOT_FLAGGED,
         HEAD + "cat > /tmp/license.txt <<'EOF'\nMIT\nEOF\n", "backend/scripts/make_mirror.sh"),
    Form("SH_FIXED_TMP/fixed-file", "wrapping: a test script", NOT_FLAGGED,
         HEAD + "echo x > /tmp/app-test.out\n", "scripts/setup_test_env.sh"),
    Form("SH_FIXED_TMP/fixed-file", "binding: a marker file (touch and -f only)", NOT_FLAGGED,
         HEAD + "depschecked=/tmp/c-i.dependencieschecked\n[ -f \"$depschecked\" ] || ./tools/read-deps\ntouch \"$depschecked\"\n",
         "tools/build-on-bsd"),
    Form("SH_FIXED_TMP/fixed-file", "naming: a cache variable", NOT_FLAGGED,
         HEAD + "NODE_COMPILE_CACHE=/tmp/node-compile-cache npx vitest run\n", "scripts/test-run.sh"),
    Form("SH_FIXED_TMP/fixed-file", "receiver: a path only read", NOT_FLAGGED,
         HEAD + "cat /tmp/report.txt\n", "scripts/show.sh"),
    # fixed-folder
    Form("SH_FIXED_TMP/fixed-folder", "naming: mkdir -p /tmp/name", FLAGGED,
         HEAD + "mkdir -p /tmp/qemu-build/DEBIAN  # <-\n", "installer/kvm.sh"),
    Form("SH_FIXED_TMP/fixed-folder", "arguments: DESTDIR=", FLAGGED,
         HEAD + "make -j\"$(nproc)\" install DESTDIR=/tmp/libvmi_built  # <-\n", "installer/kvm.sh"),
    Form("SH_FIXED_TMP/fixed-folder", "strings: a variable glued after the fixed part", FLAGGED,
         HEAD + "echo \"Package: qemu\" > /tmp/qemu-\"$version\"_built/DEBIAN/control  # <-\n", "installer/kvm.sh"),
    Form("SH_FIXED_TMP/fixed-folder", "wrapping: a tmpfs mounted on /tmp", NOT_FLAGGED,
         HEAD + "mount -t tmpfs -o size=1m tmpfs /tmp\nmkdir -p /tmp/sc /tmp/nr\n", "kit/fc-init"),
    Form("SH_FIXED_TMP/fixed-folder", "wrapping: a container script still reports a folder", FLAGGED,
         HEAD + "WORK_DIR=\"/tmp/tb-deploy\"  # <-\ncp -r \"${SRC_DIR}\" \"${WORK_DIR}\"\ncd \"${WORK_DIR}\"\n",
         "dev/docker/scripts/tb-setup.sh"),
    Form("SH_FIXED_TMP/fixed-folder", "wrapping: a test script", NOT_FLAGGED,
         HEAD + "mkdir -p /tmp/app/logs /tmp/app/data\n", "scripts/setup_test_env.sh"),
]

AXES = {
    "SH_FIXED_TMP/fixed-file": {
        "iteration": "n/a: a loop does not change the name",
        "async": "n/a: a background writer writes the same name (wrapping: a CI script ends with &)",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
    "SH_FIXED_TMP/fixed-folder": {
        "receiver": "n/a: the write forms are the fixed-file ones",
        "binding": "n/a: the variable forms are the fixed-file ones",
        "iteration": "n/a: a loop does not change the name",
        "async": "n/a: a background writer writes the same name",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
}
