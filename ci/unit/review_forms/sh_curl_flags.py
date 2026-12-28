"""Forms of SH_CURL_FLAGS sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is
flagged); a whole new file is checked."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

HEAD = "#!/bin/bash\nset -euo pipefail\n"
POLL = "for _ in $(seq 1 60); do\n  {}\n  sleep 1\ndone\n"

FORMS = [
    # no-fail
    Form("SH_CURL_FLAGS/no-fail", "purpose: a condition that asks only whether anything answers", NOT_FLAGGED,
         HEAD + "if curl --connect-timeout 5 \"$url\" >/dev/null 2>&1; then\n  echo \"the network is open\"\n  exit 1\nfi\n"
         "if ! curl -s -o /dev/null --max-time 2 \"$url\"; then\n  echo \"nothing answers\"\nfi\n", "scripts/net.sh"),
    Form("SH_CURL_FLAGS/no-fail", "binding: -f in an array of options", NOT_FLAGGED,
         HEAD + "args=(-fsSL)\ncurl \"${args[@]}\" -o \"$out\" \"$url\"\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-fail", "binding: the array of options has no -f", FLAGGED,
         HEAD + "args=(-sSL)\ncurl \"${args[@]}\" -o \"$out\" \"$url\"  # <-\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-fail", "binding: body taken by $(...)", FLAGGED,
         HEAD + "version=$(curl -s https://exiftool.org/ver.txt)  # <-\necho \"$version\"\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-fail", "arguments: -o file", FLAGGED,
         HEAD + "curl -o agent.py \"$AGENT_URL\"  # <-\npython agent.py\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-fail", "arguments: -LO combined flags", FLAGGED,
         HEAD + "curl -LO https://releases.example.org/tool.zip  # <-\nunzip tool.zip\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-fail", "arguments: -sSo combined with the value letter last", FLAGGED,
         HEAD + "curl -sSo tool.tgz https://releases.example.org/tool.tgz  # <-\ntar xf tool.tgz\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-fail", "strings: body piped to a filter, no empty check", FLAGGED,
         HEAD + "tag=$(curl -s https://api.github.com/repos/o/r/releases/latest | grep tag_name | cut -d '\"' -f 4)  # <-\n"
         "wget \"https://example.org/$tag.tgz\"\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-fail", "wrapping: sudo curl -SL -o", FLAGGED,
         HEAD + "sudo curl -SL \"https://github.com/docker/compose/releases/latest/download/x\" -o /usr/local/bin/x  # <-\n",
         "initialize.sh"),
    Form("SH_CURL_FLAGS/no-fail", "wrapping: in a subshell after cd", FLAGGED,
         HEAD + "(cd \"$dir\" && curl --location --output \"${tarball}\" \"${url}\")  # <-\ntar xf \"${tarball}\"\n",
         "ci-install"),
    Form("SH_CURL_FLAGS/no-fail", "arguments: -fsSL", NOT_FLAGGED,
         HEAD + "curl -fsSL -o tool.tgz https://releases.example.org/tool.tgz\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-fail", "arguments: --fail-with-body", NOT_FLAGGED,
         HEAD + "body=$(curl --fail-with-body -sS https://api.example.org/x)\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-fail", "arguments: -w '%{http_code}' after a process substitution", NOT_FLAGGED,
         HEAD + "http_code=\"$(curl -sS --max-time 10 \\\n  -H @<(printf 'Authorization: Bearer %s\\n' \"${TOKEN}\") \\\n"
         "  -o \"${out}\" -w '%{http_code}' \"${url}\")\"\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-fail", "strings: > inside a quoted -d value", NOT_FLAGGED,
         HEAD + "curl -XPOST -d '<?xml version=\"1.0\"?><methodCall></methodCall>' http://localhost:25151/\n",
         "scripts/show.sh"),
    Form("SH_CURL_FLAGS/no-fail", "binding: $? read on the next line (0 for an HTTP error)", FLAGGED,
         HEAD + "curl -s -X POST -d @body.json https://idp.example.org/token > scoped.txt  # <-\n"
         "if [ \"$?\" != \"0\" ] || grep -q 401 scoped.txt; then exit 1; fi\n", "scripts/login.sh"),
    Form("SH_CURL_FLAGS/no-fail", "binding: body in a variable checked with jq -e, then exit", NOT_FLAGGED,
         HEAD + "ranges=$(curl -s https://api.github.com/meta)\nif [ -z \"$ranges\" ]; then\n  exit 1\nfi\n\n"
         "if ! echo \"$ranges\" | jq -e '.web and .api' >/dev/null; then\n  exit 1\nfi\n", "init-firewall.sh"),
    Form("SH_CURL_FLAGS/no-fail", "binding: the -v headers file checked for the header it needs", NOT_FLAGGED,
         HEAD + "curl -v -s -X GET -b cookies.txt \"$LOGIN_URL\" >/dev/null 2>unscoped.txt\n"
         "if [ \"$?\" != \"0\" ] || ! grep -q X-Subject-Token unscoped.txt; then\n  exit 1\nfi\n", "scripts/login.sh"),
    Form("SH_CURL_FLAGS/no-fail", "binding: saved file compared with cmp, then exit 1", NOT_FLAGGED,
         HEAD + "curl http://localhost:8080/openapi.json > openapi.json\nif cmp -s openapi.json docs/openapi.json; then\n"
         "  echo ok\nelse\n  exit 1\nfi\n", "scripts/docs_validate.sh"),
    Form("SH_CURL_FLAGS/no-fail", "binding: saved file only searched for an error word", FLAGGED,
         HEAD + "curl -s -X POST -d @token.json \"$IDP\" > assertion.xml  # <-\n"
         "if [ \"$?\" != \"0\" ] || grep -q error assertion.xml; then\n  exit 1\nfi\n", "scripts/login.sh"),
    Form("SH_CURL_FLAGS/no-fail", "binding: field kept by grep then [ -z ]", NOT_FLAGGED,
         HEAD + "latest=$(curl -sSL https://api.github.com/repos/o/r/releases/latest | grep -o '\"tag_name\": *\"[^\"]*\"')\n"
         "if [ -z \"$latest\" ]; then exit 1; fi\n", "install.sh"),
    Form("SH_CURL_FLAGS/no-fail", "arguments: -i with the status line read", NOT_FLAGGED,
         HEAD + "status=$(curl -s -i -X POST \"$url\" | head -n1 | awk '{print $2}')\n", "scripts/callback.sh"),
    Form("SH_CURL_FLAGS/no-fail", "receiver: body read by python", NOT_FLAGGED,
         HEAD + "token=$(curl -s \"$api/tokens\" | python3 -c 'import sys,json; print(json.load(sys.stdin)[\"t\"])')\n",
         "scripts/token.sh"),
    Form("SH_CURL_FLAGS/no-fail", "strings: the word curl in a package list", NOT_FLAGGED,
         HEAD + "apt-get install -y \\\n    curl \\\n    git\n", "scripts/deps.sh"),
    # no-max-time
    Form("SH_CURL_FLAGS/no-max-time", "iteration: polling loop that sleeps", FLAGGED,
         HEAD + POLL.format("curl -fsS -o /dev/null \"$url\" && break  # <-"), "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "arguments: --retry without a time limit", FLAGGED,
         HEAD + "curl -fsSL --retry 3 --retry-delay 2 -o \"$out\" \"$url\"  # <-\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "iteration: while true with a counter", FLAGGED,
         HEAD + "while true; do\n  tok=$(curl -sf \"$api/tokens\" | python3 -c 'print(1)') && break  # <-\n  sleep 2\ndone\n",
         "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "arguments: --max-time", NOT_FLAGGED,
         HEAD + POLL.format("curl -fsS --max-time 5 -o /dev/null \"$url\" && break"), "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "arguments: -m10 glued", NOT_FLAGGED,
         HEAD + POLL.format("curl -fsS -m10 -o /dev/null \"$url\" && break"), "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "arguments: -sSm 10 combined", NOT_FLAGGED,
         HEAD + POLL.format("curl -fsSm 10 -o /dev/null \"$url\" && break"), "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "arguments: --retry-max-time only (a hung attempt goes on)", FLAGGED,
         HEAD + "curl --fail --location --retry 8 --retry-max-time 180 --output \"$out\" \"$url\"  # <-\n",
         "scripts/ci/get.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "binding: the loop checks the server process (kill -0)", NOT_FLAGGED,
         HEAD + "is_running() { kill -0 \"$(cat \"$1.pid\")\" 2>/dev/null; }\nfor _ in $(seq 1 60); do\n"
         "  curl -fsS -o /dev/null \"$url\" && break\n  is_running web || exit 1\n  sleep 1\ndone\n", "bin/start"),
    Form("SH_CURL_FLAGS/no-max-time", "iteration: a loop over files without sleep", NOT_FLAGGED,
         HEAD + "for f in *.json; do\n  curl -fsS -T \"$f\" \"$url/$f\"\ndone\n", "scripts/upload.sh"),
    # the loop in each of its spellings
    Form("SH_CURL_FLAGS/no-max-time", "wrapping: until curl, on one line and with do below", FLAGGED,
         HEAD + "until curl -fsS \"$url\"; do sleep 1; done  # <-\nuntil curl -fsS \"$url\"  # <-\ndo\n  sleep 1\ndone\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "wrapping: until curl --max-time, until timeout 5 curl", NOT_FLAGGED,
         HEAD + "until curl -fsS --max-time 5 \"$url\"; do sleep 1; done\nuntil timeout 5 curl -fsS \"$url\"; do sleep 1; done\n",
         "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "wrapping: while ! curl", FLAGGED,
         HEAD + "while ! curl -fsS \"$url\"; do  # <-\n  sleep 1\ndone\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "wrapping: while ! curl -m, the whole loop inside timeout", NOT_FLAGGED,
         HEAD + "while ! curl -fsSm5 \"$url\"; do\n  sleep 1\ndone\ntimeout 60 bash -c 'while ! curl -fsS \"$url\"; do sleep 1; done'\n",
         "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "wrapping: if curl inside a for", FLAGGED,
         HEAD + "for _ in 1 2 3; do\n  if curl -fsS \"$url\"; then  # <-\n    break\n  fi\n  sleep 1\ndone\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "wrapping: if curl with a limit, if curl outside a loop", NOT_FLAGGED,
         HEAD + "for _ in 1 2 3; do\n  if curl -fsS -m 5 \"$url\"; then\n    break\n  fi\n  sleep 1\ndone\nif curl -fsS \"$url\"; then echo ok; fi\n",
         "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "binding: the loop calls a function with curl, also through another one", FLAGGED,
         HEAD + "get() {\n  curl -fsS \"$url$1\"  # <-\n}\nis_up() {\n  get /health\n}\nuntil is_up; do\n  sleep 1\ndone\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "binding: a function with a limit, a function no loop calls", NOT_FLAGGED,
         HEAD + "is_up() {\n  curl -fsS --max-time 3 \"$url\"\n}\nuntil is_up; do\n  sleep 1\ndone\nget() {\n  curl -fsS \"$url\"\n}\nget\n",
         "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "arguments: --connect-timeout only (it does not limit the transfer)", FLAGGED,
         HEAD + "until curl -fsS --connect-timeout 5 \"$url\"; do sleep 1; done  # <-\nCURL_OPTS=\"-fsS --connect-timeout 3\"\n"
         "until curl $CURL_OPTS \"$url\"; do sleep 1; done  # <-\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "naming: TARGET is no name of options, a suffix that starts with - is no option", FLAGGED,
         HEAD + "SUFFIX=\"-amd64\"\ncurl -fsSL --retry 3 \"https://$TARGET_HOST/app$SUFFIX.tgz\" -o a.tgz  # <-\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "wrapping: the second curl of the line has no limit", FLAGGED,
         HEAD + POLL.format("if curl -fsSm2 \"$a\"; then curl -fsS \"$b\"; fi  # <-"), "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "wrapping: timeout stands before another command", FLAGGED,
         HEAD + "timeout 60 bash -c \"./migrate.sh\"\n" + POLL.format("timeout 5 curl -fsS \"$a\" && curl -fsS \"$b\" && break  # <-"), "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "wrapping: a function with its own loop, called from a loop that watches the process", FLAGGED,
         HEAD + "ready() {\n  for _ in 1 2 3; do\n    curl -fsS \"$url\" && return  # <-\n    sleep 1\n  done\n}\n"
         "while kill -0 \"$pid\"; do ready; sleep 5; done\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "wrapping: the function is called in a substitution", FLAGGED,
         HEAD + "code() {\n  curl -fsS \"$url\"  # <-\n}\nwhile true; do\n  st=$(code)\n  sleep 1\ndone\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "wrapping: inside the default of a variable", FLAGGED,
         HEAD + "version=${VERSION:-$(curl -fsS --retry 3 \"$url\" | grep tag)}  # <-\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "arguments: a variable is the value of the option before it", FLAGGED,
         HEAD + "curl -fsSL -o \"$out\" --retry 3 \"$url\"  # <-\ncurl -fsSL -H \"$AUTH\" --retry 3 \"$url\" -o f  # <-\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "arguments: a variable is the value of the option before the limit", NOT_FLAGGED,
         HEAD + "curl -fsSL -o \"$out\" --max-time 60 --retry 3 \"$url\"\n"
         + POLL.format("curl -sf -H \"$AUTH\" -m 5 \"$url\" && break; curl -sf -u \"$USER_DATA\" --max-time 5 \"$url\" && break"), "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "wrapping: inside a container, in a script for another shell, through a function that repeats", FLAGGED,
         HEAD + "until docker compose exec -T web curl -sf http://localhost/; do sleep 1; done  # <-\n"
         "bash -euo pipefail -c 'until curl -sf \"$url\"; do sleep 1; done'  # <-\nsu - app -c 'until curl -sf \"$url\"; do sleep 1; done'  # <-\n"
         "retry() {\n  until \"$@\"; do sleep 1; done\n}\nretry curl -sf \"$url\"  # <-\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "wrapping: a manifest with a script, no shell text", FLAGGED,
         HEAD + "kubectl apply -f - <<EOF\nnote: don't stop\nargs:\n  - |\n    for i in 1 2 3; do\n      curl -sf \"$url\" && break  # <-\n"
         "      sleep 1\n    done\nEOF\n", "scripts/apply.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "naming: a loop variable arg is an address", FLAGGED,
         HEAD + "for arg in \"$@\"; do curl -sf \"$arg\"; sleep 1; done  # <-\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "binding: one of two callers gives no limit", FLAGGED,
         HEAD + "get() { curl -fsSL --retry 3 \"$@\"; }  # <-\nget --max-time 60 \"$url\" -o f\nget \"$url\" -o g\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "binding: every caller gives the limit", NOT_FLAGGED,
         HEAD + "get() { curl -fsSL --retry 3 \"$@\"; }\nget --max-time 60 \"$url\" -o f\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "purpose: it asks for the program, runs once, does not try again", NOT_FLAGGED,
         HEAD + "until command -v curl; do sleep 1; done\nfor tag in $(curl -sf \"$url/tags\"); do echo \"$tag\"; sleep 1; done\n"
         "curl -fsS --retry 0 \"$url\" -o f\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "nesting: a command inside the array is no option of curl", FLAGGED,
         HEAD + "args=(-sf -A \"setup/$(uname -m)\")\n" + POLL.format("curl \"${args[@]}\" \"$url\" && break  # <-"), "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "nesting: a command inside the array that has the limit", NOT_FLAGGED,
         HEAD + "args=(--max-time 5 -sf -H \"X-Id: $(id -u)\")\nuntil curl \"${args[@]}\" \"$url\"; do sleep 1; done\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "naming: the value of a long option and an address are no options", FLAGGED,
         HEAD + "curl -fsSL --retry 3 --output \"$OUT_ARG\" \"$url\"  # <-\ncurl -fsSL --retry 3 \"$url_param\" -o f  # <-\n"
         + POLL.format("curl -sf --data $QUERY_PARAMS \"$url\" && break  # <-"), "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "binding: the limit is in the quoted default of a parameter", NOT_FLAGGED,
         HEAD + "opts=${2:-\"--max-time 5 -sf\"}\nuntil curl $opts \"$url\"; do sleep 1; done\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "wrapping: the words of ssh and eval are one command", NOT_FLAGGED,
         HEAD + "until ssh -o ConnectTimeout=5 \"$host\" curl -sf -m 3 http://localhost/; do sleep 1; done\n"
         "until eval curl -sf -m 5 \"$url\"; do sleep 1; done\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "strings: a printed sentence with until curl", NOT_FLAGGED,
         HEAD + POLL.format("echo \"waiting until curl can reach $url\""), "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "binding: the caller gives the limit to the function", NOT_FLAGGED,
         HEAD + "api() { curl -fsS \"$@\"; }\nuntil api --max-time 5 \"$url\"; do sleep 1; done\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "binding: parentheses, quotes and other options before the limit", NOT_FLAGGED,
         HEAD + "o=(-fsS -A \"kit (linux)\" --max-time 5)\nuntil curl \"$url/$app-$ver.tgz\" \"${o[@]}\"; do sleep 1; done\n"
         "base=\"-fsS --max-time 5\"\nmore=\"$base -L\"\nuntil curl $more \"$url\"; do sleep 1; done\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "wrapping: timeout runs the loop, as a string or a here-document", NOT_FLAGGED,
         HEAD + "timeout 60 \\\n  bash -c 'until curl -fsS \"$url\"; do sleep 1; done'\n"
         "timeout 60 bash <<'EOS'\nuntil curl -fsS \"$url\"; do sleep 1; done\nEOS\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "purpose: an open quote, the script is read line by line", FLAGGED,
         HEAD + POLL.format("curl -fsS -o /dev/null \"$url\" && break  # <-") + "echo \"open\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "binding: --retry in an array over several lines, no limit", FLAGGED,
         HEAD + "args=(\n  -fsSL\n  --retry 5\n  -H \"X-Id: $(id -u)\"\n)\ncurl \"${args[@]}\" -o \"$out\" \"$url\"  # <-\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "binding: --retry and the limit in an array over several lines", NOT_FLAGGED,
         HEAD + "args=(\n  -fsSL\n  --retry 5\n  \"--max-time\" 60\n)\ncurl \"${args[@]}\" -o \"$out\" \"$url\"\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "binding: --retry in the call, the limit in a variable", NOT_FLAGGED,
         HEAD + "FLAGS=\"-fsS -m 5\"\ncurl $FLAGS --retry 3 -o \"$out\" \"$url\"\n", "scripts/get.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "binding: the limit is in a variable, in an array, or the options come from outside", NOT_FLAGGED,
         HEAD + "CURL_OPTS=\"-fsS --max-time 5\"\nuntil curl $CURL_OPTS \"$url\"; do sleep 1; done\nargs=(-fsS)\nargs+=(-m 5)\n"
         "until curl \"${args[@]}\" \"$url\"; do sleep 1; done\nuntil curl ${EXTRA_ARGS} \"$url\"; do sleep 1; done\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "binding: the script writes the limit to ~/.curlrc", NOT_FLAGGED,
         HEAD + "echo 'max-time = 10' >> ~/.curlrc\nuntil curl -fsS \"$url\"; do sleep 1; done\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "binding: a function curl() adds the limit", NOT_FLAGGED,
         HEAD + "curl() {\n  command curl --max-time 5 \"$@\"\n}\nuntil curl -fsS \"$url\"; do sleep 1; done\n", "scripts/wait.sh"),
    Form("SH_CURL_FLAGS/no-max-time", "binding: the loop checks that its container runs", NOT_FLAGGED,
         HEAD + "for _ in $(seq 1 60); do\n  if curl -fsS \"$url\"; then break; fi\n"
         "  if [ \"$(docker inspect -f '{{.State.Running}}' web)\" != true ]; then exit 1; fi\n  sleep 1\ndone\n", "scripts/wait.sh"),
]

AXES = {
    "SH_CURL_FLAGS/no-fail": {
        "naming": "n/a: only curl has --fail; wget fails on HTTP errors by itself",
        "iteration": "n/a: a loop does not change whether the status is checked",
        "async": "n/a: curl ... & keeps the same options",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
    "SH_CURL_FLAGS/no-max-time": {
        "naming": "n/a: only curl; wget has its own --timeout and is not checked",
        "receiver": "n/a: the target does not matter, a hung request hangs the loop",
        "strings": "n/a: quoting of the options is the same helper as no-fail (mask_shell_quotes)",
        "async": "n/a: curl ... & keeps the same options",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
}
