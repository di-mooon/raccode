"""Forms of SH_SECRET_LITERAL sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is
flagged); a whole new file is checked."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

HEAD = "#!/bin/bash\nset -euo pipefail\n"

FORMS = [
    # assigned-value
    Form("SH_SECRET_LITERAL/assigned-value", "naming: DB_PASSWORD=", FLAGGED,
         HEAD + "DB_PASSWORD=\"Xk3!q9zP\"  # <-\n", "deploy/env.sh"),
    Form("SH_SECRET_LITERAL/assigned-value", "naming: export API_KEY", FLAGGED,
         HEAD + "export STRIPE_API_KEY=sk_live_4eC39HqLyjWDarjtT1zdp7dc  # <-\n", "deploy/env.sh"),
    Form("SH_SECRET_LITERAL/assigned-value", "binding: local / declare -x", FLAGGED,
         HEAD + "run() {\n  local token='ghp_A1b2C3d4E5f6G7h8'  # <-\n  gh auth login --with-token <<< \"$token\"\n}\nrun\n",
         "deploy/gh.sh"),
    Form("SH_SECRET_LITERAL/assigned-value", "wrapping: before a command after &&", FLAGGED,
         HEAD + "cd /srv && MYSQL_PASSWORD=Xk3q9zP mysql -h db.internal app < dump.sql  # <-\n", "deploy/restore.sh"),
    Form("SH_SECRET_LITERAL/assigned-value", "arguments: docker run -e TOKEN=", FLAGGED,
         HEAD + "docker run -e AUTH_TOKEN=Xk3q9zPw7 app:latest  # <-\n", "deploy/run.sh"),
    Form("SH_SECRET_LITERAL/assigned-value", "binding: from a variable or a command", NOT_FLAGGED,
         HEAD + "DB_PASSWORD=\"$DB_PASSWORD_FROM_VAULT\"\nOPENSEARCH_PASSWORD=\"Aa1!$(openssl rand -hex 12)\"\n",
         "deploy/env.sh"),
    Form("SH_SECRET_LITERAL/assigned-value", "strings: a command in the value", NOT_FLAGGED,
         HEAD + "SECRETS_COMMAND=\"openssl rand -hex 50\"\n", "bw-dev"),
    Form("SH_SECRET_LITERAL/assigned-value", "strings: a path", NOT_FLAGGED,
         HEAD + "jo secret=\"/tmp/secret\" tcpwrappers__deny_all=false\n", "lib/jane"),
    Form("SH_SECRET_LITERAL/assigned-value", "naming: the name of a variable", NOT_FLAGGED,
         HEAD + "SECRET_KEY_VAR=\"LANGFUSE_${REGION}_SECRET_KEY\"\n", "scripts/sync.sh"),
    Form("SH_SECRET_LITERAL/assigned-value", "receiver: a local development database", NOT_FLAGGED,
         HEAD + "host=\"localhost\"\nuser=\"polar\"\npassword=\"polar\"\n", "dev/create-test-db"),
    Form("SH_SECRET_LITERAL/assigned-value", "strings: a well-known default", NOT_FLAGGED,
         HEAD + "PGPASSWORD=postgres psql -h db -U postgres -c 'SELECT 1'\n", "scripts/dev.sh"),
    Form("SH_SECRET_LITERAL/assigned-value", "strings: a sample word and a typed sequence", NOT_FLAGGED,
         HEAD + "HUB_API_KEY=authzed-smoke-hub-key\nINIT_SECRET_KEY=\"sk-lf-1234567890\"\n"
         "AUTHZED_TOKEN=\"0000000000000000000000000000000000000001\"\nDEFAULT_HUB_API_KEY=\"build-time-placeholder\"\n",
         "scripts/run.sh"),
    Form("SH_SECRET_LITERAL/assigned-value", "wrapping: a test script", NOT_FLAGGED,
         HEAD + "admin_password=\"admin-pw-7\"\n", "charts/app/tests/bootstrap-runtime.sh"),
    Form("SH_SECRET_LITERAL/assigned-value", "strings: Python code in a here-document", NOT_FLAGGED,
         HEAD + "python3 - <<'EOF'\nclient = make(\n    aws_secret_access_key=os.environ[\"AWS_SECRET\"],\n)\nEOF\n",
         "dev/startup.sh"),
    # option-value
    Form("SH_SECRET_LITERAL/option-value", "naming: --password=", FLAGGED,
         HEAD + "app-cli login --user admin --password=Xk3q9zPw7  # <-\n", "deploy/login.sh"),
    Form("SH_SECRET_LITERAL/option-value", "arguments: --token with a space", FLAGGED,
         HEAD + "gitlab-runner register --registration-token GR1348941xYz7Qw  # <-\n", "deploy/runner.sh"),
    Form("SH_SECRET_LITERAL/option-value", "naming: sshpass -p", FLAGGED,
         HEAD + "sshpass -p 'Xk3q9zPw7' ssh admin@host true  # <-\n", "deploy/ssh.sh"),
    Form("SH_SECRET_LITERAL/option-value", "naming: mysql -p glued", FLAGGED,
         HEAD + "mysql -uroot -pXk3q9zPw7 app < dump.sql  # <-\n", "deploy/restore.sh"),
    Form("SH_SECRET_LITERAL/option-value", "binding: --password \"$PASS\"", NOT_FLAGGED,
         HEAD + "app-cli login --user admin --password \"$PASS\"\n", "deploy/login.sh"),
    Form("SH_SECRET_LITERAL/option-value", "naming: --password-file", NOT_FLAGGED,
         HEAD + "app-cli login --password-file /run/secrets/pw\n", "deploy/login.sh"),
]

AXES = {
    "SH_SECRET_LITERAL/assigned-value": {
        "iteration": "n/a: a loop does not change the value",
        "async": "n/a: a background command keeps the same value",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
    "SH_SECRET_LITERAL/option-value": {
        "receiver": "n/a: the option decides, the program does not",
        "iteration": "n/a: a loop does not change the value",
        "strings": "n/a: the value filters are the assigned-value ones",
        "wrapping": "n/a: the test-path exemption is the assigned-value one",
        "async": "n/a: a background command keeps the same value",
        "py2": "n/a: a shell script",
        "js": "n/a: a shell script",
    },
}
