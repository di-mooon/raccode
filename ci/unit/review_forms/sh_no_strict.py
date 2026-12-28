"""Forms of SH_NO_STRICT sub-rules: data for ci/unit/test_review_checks__forms.py. The finding is on line 1 (the
shebang line carries # <-); a whole new file is checked."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

STEPS = "buildah run \"$build\" -- dnf install -y gcc\nbuildah commit \"$build\" ara-api\necho done\n"

FORMS = [
    Form("SH_NO_STRICT/no-errexit", "naming: no set at all", FLAGGED,
         "#!/bin/bash  # <-\nbuild=$(buildah from fedora)\n" + STEPS, "contrib/build-image.sh"),
    Form("SH_NO_STRICT/no-errexit", "naming: set -x only in the shebang", FLAGGED,
         "#!/bin/bash -x  # <-\nbuild=$(buildah from fedora)\n" + STEPS, "contrib/build-image.sh"),
    Form("SH_NO_STRICT/no-errexit", "arguments: set -u without -e and without pipefail", FLAGGED,
         "#!/usr/bin/env bash  # <-\nset -u\nbuild=$(buildah from fedora)\n" + STEPS, "contrib/build-image.sh"),
    Form("SH_NO_STRICT/no-errexit", "wrapping: set -ex commented out", FLAGGED,
         "#!/bin/bash  # <-\n# set -ex\nbuild=$(buildah from fedora)\n" + STEPS, "installer/install.sh"),
    Form("SH_NO_STRICT/no-errexit", "naming: set -e", NOT_FLAGGED,
         "#!/bin/bash\nset -e\nbuild=$(buildah from fedora)\n" + STEPS, "contrib/build-image.sh"),
    Form("SH_NO_STRICT/no-errexit", "naming: set -o errexit", NOT_FLAGGED,
         "#!/bin/bash\nset -o xtrace\nset -o errexit\nbuild=$(buildah from fedora)\n" + STEPS, "tests/test-octavia.sh"),
    Form("SH_NO_STRICT/no-errexit", "arguments: set -eu without pipefail", NOT_FLAGGED,
         "#!/bin/bash\nset -eu\nbuild=$(buildah from fedora)\n" + STEPS, "contrib/build-image.sh"),
    Form("SH_NO_STRICT/no-errexit", "arguments: set -Eeuo pipefail", NOT_FLAGGED,
         "#!/bin/bash\nset -Eeuo pipefail\nbuild=$(buildah from fedora)\n" + STEPS, "contrib/build-image.sh"),
    Form("SH_NO_STRICT/no-errexit", "wrapping: -e in the shebang", NOT_FLAGGED,
         "#!/bin/bash -e\nbuild=$(buildah from fedora)\n" + STEPS, "contrib/build-image.sh"),
    Form("SH_NO_STRICT/no-errexit", "wrapping: set -e after ; on one line", NOT_FLAGGED,
         "#!/bin/bash\ncd \"$(dirname \"$0\")\"; set -e\nbuild=$(buildah from fedora)\n" + STEPS, "contrib/build-image.sh"),
    Form("SH_NO_STRICT/no-errexit", "naming: shopt -so errexit", NOT_FLAGGED,
         "#!/bin/bash\nshopt -so errexit\nbuild=$(buildah from fedora)\n" + STEPS, "contrib/build-image.sh"),
    Form("SH_NO_STRICT/no-errexit", "arguments: set -uo pipefail leaves -e out on purpose", NOT_FLAGGED,
         "#!/bin/bash\nset -uo pipefail\nbuild=$(buildah from fedora)\n" + STEPS, "contrib/build-image.sh"),
    Form("SH_NO_STRICT/no-errexit", "binding: each exit status read on the next line", NOT_FLAGGED,
         "#!/bin/bash\nfunction run {\n    ansible-rulebook --rulebook \"./${1}\" &>/dev/null\n"
         "    if [[ $? -ne 0 ]]; then\n        echo \"PROBLEM with $1\"\n    fi\n}\n"
         "for file in examples/*.yml; do\n    run \"$file\"\ndone\n", "tests/run_examples.sh"),
    Form("SH_NO_STRICT/no-errexit", "strings: one psql with a here-document", NOT_FLAGGED,
         "#!/bin/bash\nDB_NAME=\"${DB_NAME:-events}\"\npsql -U postgres -v db_name=\"${DB_NAME}\" <<-'EOSQL'\n"
         "    CREATE DATABASE events;\n    SELECT 1;\nEOSQL\n", "tools/docker/postgres/initdb.d/create_db.sh"),
    Form("SH_NO_STRICT/no-errexit", "wrapping: service init script", NOT_FLAGGED,
         "#!/bin/bash\n# chkconfig: 345 99 28\n# description: Starts/Stops Tomcat\ncase \"$1\" in\n"
         "  start)\n    touch /var/lock/tomcat\n    su tomcat -c start.sh\n    ;;\n  stop)\n"
         "    su tomcat -c stop.sh\n    rm -f /var/lock/tomcat\n    ;;\nesac\n", "roles/tomcat/files/tomcat-initscript.sh"),
    Form("SH_NO_STRICT/no-errexit", "iteration: up to 3 independent commands", NOT_FLAGGED,
         "#!/bin/bash\ndocker exec app python3 manage.py makemigrations\ndocker exec app python3 manage.py migrate\n",
         "docker/scripts/initdb.sh"),
    Form("SH_NO_STRICT/no-errexit", "wrapping: a mock of a command in tests/", NOT_FLAGGED,
         "#!/usr/bin/env bash\n# Shell script to mock proxmox pct behaviour\ncd \"$tmp_dir\"\neval \"${cmd}\"\ncd \"$pwd\"\n",
         "tests/integration/targets/pct_remote/files/pct"),
    Form("SH_NO_STRICT/no-errexit", "binding: own functions and case patterns are not commands", NOT_FLAGGED,
         "#!/bin/bash\nusage() { echo \"usage: make-iso [-o out] file\"; }\nerror() { echo \"$@\" 1>&2; }\nfail() { [ $# -eq 0 ] || error \"$@\"; exit 1; }\n"
         "while [ $# -ne 0 ]; do\n  case \"$1\" in\n    -h|--help) usage; exit 0;;\n    --) shift; break;;\n  esac\n"
         "  shift\ndone\nmkdir \"$out\" || fail \"no folder\"\n", "doc/make-iso"),
    Form("SH_NO_STRICT/no-errexit", "binding: errors handled by the script, 2 unchecked steps", NOT_FLAGGED,
         "#!/usr/bin/env bash\n[ -r \"$conf\" ] || exit 1\ntty -s || exit 2\ncd \"$dir\" || exit 3\n"
         "echo \"$$\" > \"$pidfile\"\nsleep 1\necho \"$$\" > \"$pidfile\"\nsleep 1\n", "sbin/scheduler"),
    Form("SH_NO_STRICT/no-errexit", "iteration: 2 unchecked build steps, no own error handling", FLAGGED,
         "#!/bin/bash  # <-\nbuild=$(buildah from fedora)\nbuildah run \"${build}\" -- dnf install -y gcc\n"
         "buildah commit \"$build\" ci-image\n", "contrib/ci-image.sh"),
    Form("SH_NO_STRICT/no-errexit", "naming: POSIX sh script", NOT_FLAGGED,
         "#!/bin/sh\nbuild=$(buildah from fedora)\n" + STEPS, "contrib/build-image.sh"),
    Form("SH_NO_STRICT/no-errexit", "arguments: set -o pipefail alone leaves -e out on purpose", NOT_FLAGGED,
         "#!/bin/bash\nset -o pipefail\nbuild=$(buildah from fedora)\n" + STEPS, "deploy/entrypoint.sh"),
    Form("SH_NO_STRICT/no-errexit", "arguments: set +o errexit turns -e off on purpose", NOT_FLAGGED,
         "#!/bin/bash\nset +o errexit\nbuild=$(buildah from fedora)\n" + STEPS, "tests/get_logs.sh"),
    Form("SH_NO_STRICT/no-errexit", "strings: set +x is not set +e", FLAGGED,
         "#!/bin/bash  # <-\nset +x\nbuild=$(buildah from fedora)\n" + STEPS, "contrib/build-image.sh"),
    Form("SH_NO_STRICT/no-errexit", "wrapping: a husky hook (husky runs it with sh -e)", NOT_FLAGGED,
         "#!/usr/bin/env sh\n. \"$(dirname -- \"$0\")/_/husky.sh\"\npnpm install --frozen-lockfile\n"
         "pnpm exec turbo run build-api\ngit add packages/*/api-report.api.md\npnpm exec lint-staged\n", ".husky/pre-commit"),
    Form("SH_NO_STRICT/no-errexit", "wrapping: an ifup script that sources /etc/init.d/functions", NOT_FLAGGED,
         "#!/bin/bash\n. /etc/init.d/functions\ncd /etc/sysconfig/network-scripts\n. ./network-functions\n"
         "need_config \"$1\"\nsource_config\n${OTHERSCRIPT} ${CONFIG}\nip link del ${DEVICE} type macvlan\n", "files/ifdown-macvlan"),
    Form("SH_NO_STRICT/no-errexit", "strings: a quoted text over several lines is one command", NOT_FLAGGED,
         "#!/bin/bash\necho \"\n    User uid: $PUID\n    User gid: $PGID\n    Home: $HOME\n    Shell: $SHELL\n\"\n"
         "exec mealie\n", "docker/entry.sh"),
    Form("SH_NO_STRICT/no-errexit", "binding: an array written over several lines", NOT_FLAGGED,
         "#!/bin/bash\nargs=(\n    --bind 0.0.0.0:3001\n    --workers 2\n    --threads 2\n    --timeout 900\n)\n"
         ".venv/bin/gunicorn \"${args[@]}\" app:app\n", "platform-service/entrypoint.sh"),
    Form("SH_NO_STRICT/no-errexit", "async: services started in the background, then wait", NOT_FLAGGED,
         "#!/bin/bash\n/render/tailscaled --tun=userspace-networking &\nPID=$!\n"
         "until /render/tailscale up --authkey=\"$KEY\"; do\n  sleep 0.1\ndone\nip=$(/render/tailscale ip)\n"
         "echo \"up at ${ip}\"\ndnsmasq --no-daemon --port=53 &\nwait ${PID}\n", "infra/run-tailscale.sh"),
    Form("SH_NO_STRICT/no-errexit", "binding: cd in a subshell and git reads change nothing", NOT_FLAGGED,
         "#!/bin/bash\nDIR=\"$(cd \"$(dirname \"$0\")\" && pwd)\"\nSHA=\"$(git rev-parse HEAD)\"\n"
         "VERSION=\"$(git describe --tags)\"\necho \"$SHA $VERSION\"\n"
         "docker buildx build -t \"app:$SHA\" --push \"$DIR\"\n", "docker/buildx-and-push.sh"),
    Form("SH_NO_STRICT/no-errexit", "binding: cd into the folder of the script", NOT_FLAGGED,
         "#!/bin/bash\ncd \"$(dirname \"$0\")/../docs\"\nif [[ ! -f mint.json ]]; then\n  exit 1\nfi\n"
         "for f in *.mdx; do\n  grep -q \"$f\" mint.json || echo \"$f\"\ndone\n", "scripts/validate.sh"),
    Form("SH_NO_STRICT/no-errexit", "iteration: a cleanup script that only deletes", NOT_FLAGGED,
         "#!/bin/bash\nrm -rf ./target\nfind . -name node_modules -type d -prune -exec rm -rf '{}' \\;\n"
         "find . -name dist -type d -prune -exec rm -rf '{}' \\;\nfind . -name .next -type d -prune -exec rm -rf '{}' \\;\n"
         "pnpm store prune\n", "scripts/nuke.sh"),
    Form("SH_NO_STRICT/no-errexit", "binding: failures kept in a flag, exit 1 at the end", NOT_FLAGGED,
         "#!/bin/bash\nfailed=false\ncheck() {\n  if [[ \"$2\" != \"$3\" ]]; then\n    failed=true\n  fi\n}\n"
         "start-regtest\ncheck height 219 $(lncli getinfo | jq -r .block_height)\ncheck utxos 3 $(lncli listunspent | jq length)\n"
         "if [[ \"$failed\" == \"true\" ]]; then\n  echo FAILED\n  exit 1\nfi\n", "docker/regtest/start-regtest"),
    Form("SH_NO_STRICT/no-errexit", "binding: a flag that is not a failure (SUPPORTED=true)", FLAGGED,
         "#!/bin/bash  # <-\nSUPPORTED=true\nif [[ $SUPPORTED != \"true\" ]]; then\n  exit 1\nfi\n"
         "sudo apt-get update\nsudo curl -fsSL \"$KEY_URL\" -o /usr/share/keyrings/app.gpg\n"
         "sudo apt-get install app -y\necho done\n", "contrib/installer/install.sh"),
    Form("SH_NO_STRICT/no-errexit", "binding: status saved and handed on with exit $status", NOT_FLAGGED,
         "#!/usr/bin/env bash\npytest\npytest --last-failed --last-failed-no-failures none\nstatus=$?\n"
         "if [ \"$status\" -eq 5 ]; then\n  exit 0\nelse\n  exit $status\nfi\n", "run_pytest.sh"),
    Form("SH_NO_STRICT/no-errexit", "wrapping: a migrate in an if branch before the exec of the server", FLAGGED,
         "#!/bin/bash  # <-\ncd /app/src\nif [ \"$AUTOMIGRATE\" != \"skip\" ]; then\n  python3 -m app migrate --noinput\nfi\n"
         "if [ \"$1\" == \"web\" ]; then\n  exec supervisord -n\nfi\nexec python3 -m app \"$@\"\n", "deployment/docker/app.bash"),
    Form("SH_NO_STRICT/no-errexit", "wrapping: an entrypoint whose cd and user setup come before exec", NOT_FLAGGED,
         "#!/bin/bash\nadd_user() {\n    groupmod -o -g \"$PGID\" abc\n    usermod -o -u \"$PUID\" abc\n}\nadd_user\n"
         "chown -R abc /app\ncd /app\nexec gosu abc mealie\n", "docker/entry.sh"),
    Form("SH_NO_STRICT/no-errexit", "binding: statuses summed with ret+=$?, exit 1 when the sum is not 0", NOT_FLAGGED,
         "#!/bin/bash\nret=0\npushd \"$ROOT\"\ntox -e linters --notest\nblack --check src\nret+=$?\n"
         "flake8 src\nret+=$?\npython3 gen.py\ncp out.json saved.json\nrm -f tmp.json\npopd\n"
         "if [ $ret -gt 0 ]\nthen\n  echo failed\n  exit 1\nfi\n", "tests/linters.sh"),
    Form("SH_NO_STRICT/no-errexit", "binding: a sum of statuses that is never tested", FLAGGED,
         "#!/bin/bash  # <-\nret=0\npushd \"$ROOT\"\ntox -e linters --notest\nblack --check src\nret+=$?\n"
         "python3 gen.py\ncp out.json saved.json\nrm -f tmp.json\npopd\necho done\n", "tests/linters.sh"),
    Form("SH_NO_STRICT/no-errexit", "binding: rc=$? of the build tested with exit 1, 2 unchecked steps", NOT_FLAGGED,
         "#!/bin/bash\nfunction build {\n    sudo make clean\n    sudo ./autogen.sh --system && sudo make\n    rc=$?\n"
         "    if [[ $rc != 0 ]]; then\n        echo \"Exiting...\"\n        exit 1\n    fi\n}\nbuild\n"
         "for plugin in $(ls -d plugins/*/); do\n    cd $plugin\n    build\n    cd ../..\ndone\n", "build-all.sh"),
    Form("SH_NO_STRICT/no-errexit", "binding: rc=$? tested with exit 1 but 3 steps unchecked", FLAGGED,
         "#!/bin/bash  # <-\nsudo make clean\nsudo cp build/app /usr/local/bin/app\nsudo systemctl restart app\n"
         "sudo make\nrc=$?\nif [[ $rc != 0 ]]; then\n    exit 1\nfi\necho done\n", "build-all.sh"),
    Form("SH_NO_STRICT/no-errexit", "binding: steps checked by a test of the file they make, exit 1", NOT_FLAGGED,
         "#!/bin/bash\naclocal\nautomake --add-missing\nautoreconf\nif [ ! -f \"configure\" ]; then\n"
         "    echo \"Failed to generate configure script.\"\n    exit 1\nfi\n"
         "if [ \"x$1\" == \"x--system\" ]; then\n    ./configure --prefix=/usr\nelse\n    ./configure --prefix=/usr/local\nfi\n",
         "autogen.sh"),
    Form("SH_NO_STRICT/no-errexit", "binding: a file test that only warns (no exit)", FLAGGED,
         "#!/bin/bash  # <-\naclocal\nautomake --add-missing\nautoreconf\nif [ ! -f \"configure\" ]; then\n"
         "    echo \"no configure\"\nfi\n./configure --prefix=/usr/local\nmake\n", "autogen.sh"),
    Form("SH_NO_STRICT/no-errexit", "naming: a changelog generator that only reads git tags and prints", NOT_FLAGGED,
         "#!/bin/bash\necho CHANGELOG\n"
         "git for-each-ref --sort='*authordate' --format='%(tag)' refs/tags | tac | grep -v '^$' | while read TAG ; do\n"
         "    git log --pretty=format:' * %s' $TAG..$NEXT\n    NEXT=$TAG\ndone\n"
         "for tag in $(git tag -l --sort=creatordate | egrep -v rc | tac); do\n"
         "    length=$(git tag -n9001 $tag | tail -n +3 | wc -l)\n    echo $length\ndone\n", "doc/changelog.sh"),
    Form("SH_NO_STRICT/no-errexit", "naming: git tag that creates a tag", FLAGGED,
         "#!/bin/bash  # <-\nfor version in $(git tag -l | tac); do\n    git tag \"release-$version\" \"$version\"\n"
         "    git push origin \"release-$version\"\n    echo $version\ndone\n", "scripts/retag.sh"),
    Form("SH_NO_STRICT/no-errexit", "naming: a busybox init of a test image", NOT_FLAGGED,
         "#!/bin/busybox sh\nmkdir proc\nmount -t proc none /proc\nudhcpc -qf -i eth0\nreboot -nf\n", "images/initramfs/init"),
    Form("SH_NO_STRICT/no-errexit", "binding: a snippet that starts with local is read inside a function", NOT_FLAGGED,
         "# plugin of the stack\nlocal xtrace=$(set +o | grep xtrace)\ninstall_package mdevctl\nrestart_service libvirtd\n"
         "echo done\n", "devstack/plugin.sh"),
    Form("SH_NO_STRICT/no-errexit", "binding: the same steps in a file that nobody reads into a function", FLAGGED,
         "# plugin of the stack  # <-\nxtrace=$(set +o | grep xtrace)\ninstall_package mdevctl\nrestart_service libvirtd\n"
         "cp libvirtd.conf /etc/libvirt/libvirtd.conf\necho done\n", "devstack/plugin.sh"),
    Form("SH_NO_STRICT/no-errexit", "naming: cd to a folder of the project can fail", FLAGGED,
         "#!/bin/bash  # <-\nclear\ncd /srv/app\npython3 agent.py > agent.log\nmv agent.log /var/log/agent.log\n"
         "systemctl reload agent\n", "agent/start.sh"),
    Form("SH_NO_STRICT/no-errexit", "naming: clear, ulimit and cd /tmp cannot fail", NOT_FLAGGED,
         "#!/bin/bash\nclear\nulimit -Sn 10000\ncd /tmp/\npython3 \"$HERE/agent.py\" > agent.log\n", "agent/start.sh"),
    Form("SH_NO_STRICT/no-errexit", "arguments: branches of a case on one line that only set a variable", NOT_FLAGGED,
         "#!/bin/bash\ncase \"$1\" in\ncentos | fedora) manager=yum ;;\ndebian | ubuntu) manager=apt ;;\n"
         "alpine | wolfi) manager=apk ;;\nesac\necho \"$manager\"\n", "tools/manager.sh"),
    Form("SH_NO_STRICT/no-errexit", "arguments: branches of a case on one line that install", FLAGGED,
         "#!/bin/bash  # <-\ncase \"$1\" in\ncentos | fedora) yum install -y git ;;\ndebian | ubuntu) apt-get install -y git ;;\n"
         "esac\ngit clone \"$URL\" app\ncp app/config.ini /etc/app.ini\nsystemctl restart app\necho done\n", "tools/install.sh"),
]

AXES = {
    "SH_NO_STRICT/no-errexit": {
        "receiver": "n/a: the finding is about the whole file, there is no receiver",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
}
