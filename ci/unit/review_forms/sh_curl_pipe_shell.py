"""Forms of SH_CURL_PIPE_SHELL sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is
flagged); a whole new file is checked. A remote installer without a hash check is flagged (rustup, nvm, uv)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

HEAD = "#!/bin/bash\nset -euo pipefail\n"

FORMS = [
    # pipe-to-shell
    Form("SH_CURL_PIPE_SHELL/pipe-to-shell", "naming: curl | sh", FLAGGED,
         HEAD + "curl -LsSf https://astral.sh/uv/install.sh | sh  # <-\n", "dev/setup.sh"),
    Form("SH_CURL_PIPE_SHELL/pipe-to-shell", "naming: wget -O- | sh -", FLAGGED,
         HEAD + "wget ${script} -O - | sh -  # <-\n", "images/init.sh"),
    Form("SH_CURL_PIPE_SHELL/pipe-to-shell", "arguments: sh -s -- -y after the pipe", FLAGGED,
         HEAD + "curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y  # <-\n", "installer/rust.sh"),
    Form("SH_CURL_PIPE_SHELL/pipe-to-shell", "wrapping: sudo -E bash -", FLAGGED,
         HEAD + "curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -  # <-\n", "installer/node.sh"),
    Form("SH_CURL_PIPE_SHELL/pipe-to-shell", "wrapping: inside bash -c '...'", FLAGGED,
         HEAD + "sudo -Hu \"${USER}\" bash -c 'curl https://sh.rustup.rs -sSf | sh -s -- -y'  # <-\n", "installer/rust.sh"),
    Form("SH_CURL_PIPE_SHELL/pipe-to-shell", "iteration: through tee", FLAGGED,
         HEAD + "curl -fsSL https://get.example.org/i.sh 2>&1 | tee install.log | bash  # <-\n", "installer/i.sh"),
    Form("SH_CURL_PIPE_SHELL/pipe-to-shell", "binding: version pinned in the URL, still no hash", FLAGGED,
         HEAD + "curl -o- https://raw.githubusercontent.com/creationix/nvm/v0.33.1/install.sh | bash  # <-\n",
         "deploy/install_npm.sh"),
    Form("SH_CURL_PIPE_SHELL/pipe-to-shell", "strings: echo of an install line", NOT_FLAGGED,
         HEAD + "if ! command -v uv &> /dev/null; then\n    echo \"   curl -LsSf https://astral.sh/uv/install.sh | sh\"\n"
         "    exit 1\nfi\n", "scripts/verify-uv-setup.sh"),
    Form("SH_CURL_PIPE_SHELL/pipe-to-shell", "strings: cat <<EOF usage text", NOT_FLAGGED,
         HEAD + "cat <<EOF\nInstall uv first:\n  curl -LsSf https://astral.sh/uv/install.sh | sh\nEOF\n", "scripts/help.sh"),
    Form("SH_CURL_PIPE_SHELL/pipe-to-shell", "naming: downloaded to a file and checked", NOT_FLAGGED,
         HEAD + "curl -fsSLo install.sh https://astral.sh/uv/install.sh\necho \"$SHA  install.sh\" | sha256sum -c\n"
         "sh install.sh\n", "dev/setup.sh"),
    Form("SH_CURL_PIPE_SHELL/pipe-to-shell", "receiver: piped into jq, not a shell", NOT_FLAGGED,
         HEAD + "curl -fsS https://api.example.org/x | jq -r .tag; ssh host true\n", "scripts/tag.sh"),
    # shell-reads-download
    Form("SH_CURL_PIPE_SHELL/shell-reads-download", "naming: bash <(curl ...)", FLAGGED,
         HEAD + "bash <(curl -fsSL https://get.example.org/install.sh)  # <-\n", "installer/i.sh"),
    Form("SH_CURL_PIPE_SHELL/shell-reads-download", "binding: sh -c \"$(curl ...)\"", FLAGGED,
         HEAD + "sh -c \"$(curl -fsSL https://raw.githubusercontent.com/ohmyzsh/ohmyzsh/master/tools/install.sh)\"  # <-\n",
         "installer/zsh.sh"),
    Form("SH_CURL_PIPE_SHELL/shell-reads-download", "naming: eval \"$(wget -qO- ...)\"", FLAGGED,
         HEAD + "eval \"$(wget -qO- https://get.example.org/env.sh)\"  # <-\n", "installer/env.sh"),
    Form("SH_CURL_PIPE_SHELL/shell-reads-download", "naming: source <(curl ...)", FLAGGED,
         HEAD + "source <(curl -fsSL https://get.example.org/env.sh)  # <-\n", "installer/env.sh"),
    Form("SH_CURL_PIPE_SHELL/shell-reads-download", "binding: body into a variable only", NOT_FLAGGED,
         HEAD + "tag=$(curl -fsS https://api.example.org/tag)\necho \"$tag\"\n", "scripts/tag.sh"),
    Form("SH_CURL_PIPE_SHELL/shell-reads-download", "strings: printed with printf", NOT_FLAGGED,
         HEAD + "printf 'run: bash <(curl -fsSL https://get.example.org/install.sh)\\n'\n", "scripts/help.sh"),
]

AXES = {
    "SH_CURL_PIPE_SHELL/pipe-to-shell": {
        "async": "n/a: curl ... | sh & runs the same download",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
    "SH_CURL_PIPE_SHELL/shell-reads-download": {
        "receiver": "n/a: the shell is the receiver in every form (bash, sh, eval, source)",
        "arguments": "n/a: curl options do not change the form",
        "iteration": "n/a: a loop does not change the form",
        "wrapping": "n/a: sudo before curl is in the pattern; bash -c is the pipe-to-shell form",
        "async": "n/a: background runs the same download",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
}
