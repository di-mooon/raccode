"""Forms of SH_HTTP_DOWNLOAD sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is
flagged); a whole new file is checked."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

HEAD = "#!/bin/bash\nset -euo pipefail\n"

FORMS = [
    Form("SH_HTTP_DOWNLOAD/plain-http", "naming: wget http://", FLAGGED,
         HEAD + "wget -q http://www.shop-tools.net/client/linux/label-tool-linux.tar.gz  # <-\ntar xf label-tool-linux.tar.gz\n",
         "installer/labels.sh"),
    Form("SH_HTTP_DOWNLOAD/plain-http", "naming: curl -o http://", FLAGGED,
         HEAD + "curl -fsSL -o lib.deb http://archive.example.org/pool/lib.deb  # <-\nsudo dpkg -i lib.deb\n",
         "installer/lib.sh"),
    Form("SH_HTTP_DOWNLOAD/plain-http", "strings: HTTP:// in capitals", FLAGGED,
         HEAD + "wget HTTP://archive.example.org/pool/lib.deb -O lib.deb  # <-\n", "installer/lib.sh"),
    Form("SH_HTTP_DOWNLOAD/plain-http", "wrapping: sudo wget", FLAGGED,
         HEAD + "sudo wget -q http://archive.example.org/lib.deb -O /opt/lib.deb  # <-\n", "installer/lib.sh"),
    Form("SH_HTTP_DOWNLOAD/plain-http", "receiver: localhost", NOT_FLAGGED,
         HEAD + "curl -fsS -o out.json http://localhost:8080/api\n", "scripts/get.sh"),
    Form("SH_HTTP_DOWNLOAD/plain-http", "receiver: 127.0.0.1", NOT_FLAGGED,
         HEAD + "curl -fsS -o out.json http://127.0.0.1:8080/api\n", "scripts/get.sh"),
    Form("SH_HTTP_DOWNLOAD/plain-http", "binding: gpg --verify after the download", NOT_FLAGGED,
         HEAD + "wget http://nginx.org/download/nginx.tar.gz\nwget http://nginx.org/download/nginx.tar.gz.asc\n"
         "gpg --verify nginx.tar.gz.asc nginx.tar.gz\n", "installer/nginx.sh"),
    Form("SH_HTTP_DOWNLOAD/plain-http", "strings: the URL only printed by echo", NOT_FLAGGED,
         HEAD + "echo \"get it with: wget http://archive.example.org/lib.deb\"\n", "scripts/help.sh"),
    Form("SH_HTTP_DOWNLOAD/plain-http", "naming: https", NOT_FLAGGED,
         HEAD + "wget -q https://archive.example.org/lib.deb -O lib.deb\n", "installer/lib.sh"),
]

AXES = {
    "SH_HTTP_DOWNLOAD/plain-http": {
        "arguments": "n/a: the URL decides, the options do not",
        "iteration": "n/a: a loop does not change the URL",
        "async": "n/a: a background download is the same download",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
}
