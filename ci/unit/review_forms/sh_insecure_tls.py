"""Forms of SH_INSECURE_TLS sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is
flagged); a whole new file is checked."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

HEAD = "#!/bin/bash\nset -euo pipefail\n"

FORMS = [
    # curl-insecure
    Form("SH_INSECURE_TLS/curl-insecure", "arguments: -k", FLAGGED,
         HEAD + "curl -k https://internal.example/api  # <-\n", "scripts/api.sh"),
    Form("SH_INSECURE_TLS/curl-insecure", "arguments: -fsSk combined", FLAGGED,
         HEAD + "curl -fsSk https://internal.example/api -o out.json  # <-\n", "scripts/api.sh"),
    Form("SH_INSECURE_TLS/curl-insecure", "naming: --insecure", FLAGGED,
         HEAD + "curl --silent --insecure --max-time 20 https://${HOST}/api  # <-\n", "scripts/api.sh"),
    Form("SH_INSECURE_TLS/curl-insecure", "receiver: 127.0.0.1", NOT_FLAGGED,
         HEAD + "curl -fsk \"${PROTO}://127.0.0.1:${PORT}/api/app/about\" > /dev/null\n", "docker/healthcheck.sh"),
    Form("SH_INSECURE_TLS/curl-insecure", "receiver: --resolve to 127.0.0.1", NOT_FLAGGED,
         HEAD + "curl --silent --insecure --resolve \"${DOMAIN}:443:127.0.0.1\" \"https://${DOMAIN}/\"\n",
         "docker/traefik-check.sh"),
    Form("SH_INSECURE_TLS/curl-insecure", "wrapping: a test script under tests/", NOT_FLAGGED,
         HEAD + "curl -k --include --fail -X POST $login_url > $output_path\n", "tests/test-skyline.sh"),
    Form("SH_INSECURE_TLS/curl-insecure", "strings: -k inside a quoted header", NOT_FLAGGED,
         HEAD + "curl -fsS -H 'X-Mode: -k' https://internal.example/api\n", "scripts/api.sh"),
    # wget-no-check
    Form("SH_INSECURE_TLS/wget-no-check", "naming: --no-check-certificate", FLAGGED,
         HEAD + "wget --no-check-certificate https://internal.example/file.tgz  # <-\n", "scripts/get.sh"),
    Form("SH_INSECURE_TLS/wget-no-check", "receiver: localhost", NOT_FLAGGED,
         HEAD + "wget -q --no-check-certificate -O- https://localhost:8443/health\n", "scripts/health.sh"),
    # git-no-verify
    Form("SH_INSECURE_TLS/git-no-verify", "naming: GIT_SSL_NO_VERIFY=1", FLAGGED,
         HEAD + "export GIT_SSL_NO_VERIFY=1  # <-\ngit clone https://git.example/repo.git\n", "scripts/clone.sh"),
    Form("SH_INSECURE_TLS/git-no-verify", "arguments: git config http.sslVerify false", FLAGGED,
         HEAD + "git config --global http.sslVerify false  # <-\n", "scripts/clone.sh"),
    Form("SH_INSECURE_TLS/git-no-verify", "arguments: git -c http.sslVerify=false", FLAGGED,
         HEAD + "git -c http.sslVerify=false clone https://git.example/repo.git  # <-\n", "scripts/clone.sh"),
    Form("SH_INSECURE_TLS/git-no-verify", "arguments: http.sslVerify true", NOT_FLAGGED,
         HEAD + "git config --global http.sslVerify true\n", "scripts/clone.sh"),
    # runtime-no-verify
    Form("SH_INSECURE_TLS/runtime-no-verify", "naming: NODE_TLS_REJECT_UNAUTHORIZED=0", FLAGGED,
         HEAD + "export NODE_TLS_REJECT_UNAUTHORIZED=0  # <-\nnode app.js\n", "scripts/run.sh"),
    Form("SH_INSECURE_TLS/runtime-no-verify", "strings: quoted \"0\"", FLAGGED,
         HEAD + "export NODE_TLS_REJECT_UNAUTHORIZED=\"0\"  # <-\nnode app.js\n", "scripts/run.sh"),
    Form("SH_INSECURE_TLS/runtime-no-verify", "naming: PYTHONHTTPSVERIFY=0 before a command", FLAGGED,
         HEAD + "PYTHONHTTPSVERIFY=0 python3 sync.py  # <-\n", "scripts/run.sh"),
    Form("SH_INSECURE_TLS/runtime-no-verify", "naming: npm config set strict-ssl false", FLAGGED,
         HEAD + "npm config set strict-ssl false  # <-\nnpm ci\n", "scripts/build.sh"),
    Form("SH_INSECURE_TLS/runtime-no-verify", "arguments: NODE_TLS_REJECT_UNAUTHORIZED=1", NOT_FLAGGED,
         HEAD + "export NODE_TLS_REJECT_UNAUTHORIZED=1\nnode app.js\n", "scripts/run.sh"),
]

AXES = {
    "SH_INSECURE_TLS/curl-insecure": {
        "iteration": "n/a: a loop does not change the option",
        "binding": "n/a: the option is written on the line, no value is bound",
        "async": "n/a: a background command keeps the same options",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
    "SH_INSECURE_TLS/wget-no-check": {
        "arguments": "n/a: one spelling of the option",
        "iteration": "n/a: a loop does not change the option",
        "binding": "n/a: no value is bound",
        "strings": "n/a: the quoting helper is the curl-insecure one",
        "wrapping": "n/a: the test-path and loopback exemptions are the curl-insecure ones",
        "async": "n/a: a background command keeps the same options",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
    "SH_INSECURE_TLS/git-no-verify": {
        "receiver": "n/a: the setting is not tied to a target",
        "iteration": "n/a: a loop does not change the setting",
        "binding": "n/a: the setting is written on the line",
        "strings": "n/a: quoted and unquoted values are one pattern",
        "wrapping": "n/a: the test-path exemption is the curl-insecure one",
        "async": "n/a: a background command keeps the same setting",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
    "SH_INSECURE_TLS/runtime-no-verify": {
        "receiver": "n/a: the setting is not tied to a target",
        "iteration": "n/a: a loop does not change the setting",
        "binding": "n/a: the setting is written on the line",
        "wrapping": "n/a: the test-path exemption is the curl-insecure one",
        "async": "n/a: a background command keeps the same setting",
        "py2": "n/a: a shell script",
        "js": "n/a: the shell line is checked, not the JavaScript it runs",
    },
}
