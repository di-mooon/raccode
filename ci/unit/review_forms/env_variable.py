"""Forms of ENV_VARIABLE sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged).
The forms of TypeScript need the packages tree-sitter (environment of raccode): without them they are left out."""
import importlib.util
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path other_files", defaults=("shop/settings.py", None))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
BASE = "import os\n\nDB_HOST = os.environ[\"SHOP_DB_HOST\"]\nDB_NAME = os.environ[\"SHOP_DB_NAME\"]\nMAIL_HOST = os.environ[\"SHOP_MAIL_HOST\"]\nMAIL_PORT = os.getenv(\"SHOP_MAIL_PORT\", \"25\")\n"
EXAMPLE = "SHOP_DB_HOST=\nSHOP_DB_NAME=\nSHOP_MAIL_HOST=\nSHOP_MAIL_PORT=\nGOOGLE_CLIENT_ID=\n"
WEB = "export const google = { clientId: process.env.GOOGLE_CLIENT_ID };\n"
SUPPORT_FILES = {".env.example": EXAMPLE, "shop/limits.py": "import os\n\nMOST_BYTES = int(os.getenv(\"SHOP_UPLOAD_LIMIT\", 50)) * 1024\n", "shop/__init__.py": "", "shop/settings.py": BASE, "web/login.ts": WEB}
LOGIN = "web/login.ts"
UPLOAD = BASE + "from shop import limits\nLIMIT = int(os.getenv(\"SHOP_UPLOAD_LIMIT\", \"10\"))  # <-\n"
LIMITS = {"shop/limits.py": "import os\n\nMOST_BYTES = int(os.getenv(\"SHOP_UPLOAD_LIMIT\", 50)) * 1024\n"}

SETTINGS = "from pydantic_settings import BaseSettings\n\n\nclass Settings(BaseSettings):\n    order_limit: int = 5\n    upload_mb: int = 20{}\n\n\nsettings = Settings()\nprint(settings.order_limit)\n"
CONFIG = "shop/config.py"

FORMS = [
    Form("ENV_VARIABLE/needed-not-set", "receiver: os.environ[...]", FLAGGED, BASE + "TOKEN = os.environ[\"SHOP_BILLING_TOKEN\"]  # <-\n"),
    Form("ENV_VARIABLE/needed-not-set", "binding: names imported from os", FLAGGED, BASE + "from os import environ, getenv\nTOKEN = environ[\"SHOP_BILLING_TOKEN\"]  # <-\n"),
    Form("ENV_VARIABLE/needed-not-set", "binding: os under another name", FLAGGED, BASE.replace("import os\n", "import os as system\n").replace("os.", "system.") + "TOKEN = system.environ[\"SHOP_BILLING_TOKEN\"]  # <-\n"),
    Form("ENV_VARIABLE/needed-not-set", "strings: the name on a line of its own", FLAGGED, BASE + "TOKEN = os.environ[  # <-\n    \"SHOP_BILLING_TOKEN\"\n]\n"),
    Form("ENV_VARIABLE/needed-not-set", "naming: the program sets it", NOT_FLAGGED, BASE + "os.environ[\"SHOP_BILLING_TOKEN\"] = \"1\"\nTOKEN = os.environ[\"SHOP_BILLING_TOKEN\"]\n"),
    Form("ENV_VARIABLE/needed-not-set", "wrapping: getenv inside int()", FLAGGED, BASE + "LIMIT = int(os.getenv(\"SHOP_ORDER_LIMIT\"))  # <-\n"),
    Form("ENV_VARIABLE/needed-not-set", "receiver: django-environ", FLAGGED, "import environ\n\nenv = environ.Env()\nDB = env(\"SHOP_DB_HOST\")\nDB2 = env(\"SHOP_DB_NAME\")\nTOKEN = env.str(\"SHOP_BILLING_TOKEN\")  # <-\n"),
    Form("ENV_VARIABLE/needed-not-set", "binding: a field of pydantic settings", FLAGGED,
         "from pydantic_settings import BaseSettings\n\n\nclass Settings(BaseSettings):\n    shop_db_host: str\n    shop_db_name: str\n    shop_billing_token: str  # <-\n    shop_limit: int = 5\n",
         "shop/config.py"),
    Form("ENV_VARIABLE/needed-not-set", "js: a template text of TypeScript", FLAGGED, WEB + "export const url = `https://${process.env.SHOP_SEARCH_HOST}/find`; // <-\n", LOGIN),
    Form("ENV_VARIABLE/needed-not-set", "js: said to be there", FLAGGED, WEB + "export const key = process.env.SHOP_SEARCH_KEY!; // <-\nexport const url = import.meta.env.VITE_SHOP_URL as string;\n", LOGIN),
    Form("ENV_VARIABLE/needed-not-set", "arguments: a default", NOT_FLAGGED, BASE + "A = os.getenv(\"SHOP_A\", \"1\")\nB = os.environ.get(\"SHOP_B\") or \"2\"\n"),
    Form("ENV_VARIABLE/needed-not-set", "wrapping: a condition, try and a test of the name", NOT_FLAGGED, BASE +
         "if \"SHOP_A\" in os.environ:\n    A = os.environ[\"SHOP_A\"]\ntry:\n    B = os.environ[\"SHOP_B\"]\nexcept KeyError:\n    B = \"\"\n"),
    Form("ENV_VARIABLE/needed-not-set", "wrapping: only on the machine of a developer", NOT_FLAGGED, BASE + "if os.getenv(\"SHOP_MAIL_PORT\") and LOCAL_DEV:\n    A = os.environ[\"SHOP_A\"]\n"),
    Form("ENV_VARIABLE/needed-not-set", "js: converters with a default", NOT_FLAGGED, WEB +
         "export const a = Number(process.env.SHOP_A) || 5;\nexport const b = parseInt(process.env.SHOP_B, 10) || 0;\nexport const c = intOf(process.env.SHOP_C, 7);\n", LOGIN),
    Form("ENV_VARIABLE/needed-not-set", "naming: the system, the CI and the hosting set it", NOT_FLAGGED, BASE + "HOME = os.environ[\"HOME\"]\nSHA = os.environ[\"GITHUB_SHA\"]\nREGION = os.environ[\"AWS_REGION\"]\n"),
    Form("ENV_VARIABLE/needed-not-set", "naming: a document explains it", NOT_FLAGGED, BASE + "TOKEN = os.environ[\"SHOP_BILLING_TOKEN\"]\n", "shop/settings.py", {"README.md": "Set SHOP_BILLING_TOKEN.\n"}),
    Form("ENV_VARIABLE/needed-not-set", "naming: the base read it already", NOT_FLAGGED, BASE + "TOKEN = os.environ[\"SHOP_BILLING_TOKEN\"]\n", "shop/settings.py",
         {"shop/old.py": "import os\n\nTOKEN = os.environ[\"SHOP_BILLING_TOKEN\"]\n"}),
    Form("ENV_VARIABLE/needed-not-set", "naming: a tool of the developers, by its folder", NOT_FLAGGED, BASE + "TOKEN = os.environ[\"SHOP_BILLING_TOKEN\"]\n", "scripts/load.py"),

    Form("ENV_VARIABLE/read-not-told", "js: the twin is written down", FLAGGED, WEB + "export const linkedin = { clientId: process.env.LINKEDIN_CLIENT_ID }; // <-\n", LOGIN),
    Form("ENV_VARIABLE/read-not-told", "naming: no twin", NOT_FLAGGED, WEB + "export const x = { colour: process.env.SHOP_COLOUR };\n", LOGIN),
    Form("ENV_VARIABLE/read-not-told", "wrapping: a flag", NOT_FLAGGED, WEB + "export const x = isEnabled(process.env.GOOGLE_CLIENT_DEBUG);\n", LOGIN),

    Form("ENV_VARIABLE/renamed-one-side", "naming: the program alone", FLAGGED, BASE.replace("os.environ[\"SHOP_MAIL_HOST\"]", "os.environ[\"SHOP_SMTP_HOST\"]  # <-")),
    Form("ENV_VARIABLE/renamed-one-side", "naming: a default hides it", FLAGGED, BASE.replace("os.getenv(\"SHOP_MAIL_PORT\", \"25\")", "os.getenv(\"SHOP_SMTP_PORT\", \"25\")  # <-")),
    Form("ENV_VARIABLE/renamed-one-side", "naming: the example alone", FLAGGED, EXAMPLE.replace("SHOP_MAIL_HOST=", "SHOP_SMTP_HOST=  # <-"), ".env.example"),
    Form("ENV_VARIABLE/renamed-one-side", "naming: another variable, not a new name", NOT_FLAGGED, BASE.replace("os.environ[\"SHOP_MAIL_HOST\"]", "os.environ[\"X_API_KEY\"]")),
    Form("ENV_VARIABLE/renamed-one-side", "naming: both sides", NOT_FLAGGED,
         {".env.example": EXAMPLE.replace("SHOP_MAIL_HOST", "SHOP_SMTP_HOST"), "shop/settings.py": BASE.replace("SHOP_MAIL_HOST", "SHOP_SMTP_HOST")}),
    Form("ENV_VARIABLE/renamed-one-side", "naming: the old name is a fallback", NOT_FLAGGED,
         BASE.replace("os.environ[\"SHOP_MAIL_HOST\"]", "os.getenv(\"SHOP_SMTP_HOST\") or os.environ[\"SHOP_MAIL_HOST\"]")),
    Form("ENV_VARIABLE/renamed-one-side", "naming: an unused line taken away", NOT_FLAGGED, EXAMPLE.replace("GOOGLE_CLIENT_ID=\n", ""), ".env.example", {"web/login.ts": "export {};\n"}),

    Form("ENV_VARIABLE/two-defaults", "receiver: another module of the program", FLAGGED, UPLOAD),
    Form("ENV_VARIABLE/two-defaults", "wrapping: the value after or", FLAGGED, UPLOAD.replace("os.getenv(\"SHOP_UPLOAD_LIMIT\", \"10\")", "os.getenv(\"SHOP_UPLOAD_LIMIT\") or 10")),
    Form("ENV_VARIABLE/two-defaults", "binding: a third module imports both", FLAGGED, UPLOAD.replace("from shop import limits\n", ""), "shop/settings.py",
         {**LIMITS, "shop/main.py": "from shop import limits, settings\n"}),
    Form("ENV_VARIABLE/two-defaults", "wrapping: a condition that speaks of something else", FLAGGED,
         UPLOAD.replace("LIMIT = int(os.getenv(\"SHOP_UPLOAD_LIMIT\", \"10\"))  # <-", "if DB_NAME:\n    LIMIT = int(os.getenv(\"SHOP_UPLOAD_LIMIT\", \"10\"))  # <-")),
    Form("ENV_VARIABLE/two-defaults", "strings: 50.0, \"50\" and 50 are one value", NOT_FLAGGED, UPLOAD.replace("\"10\"", "50.0").replace("  # <-", "")),
    Form("ENV_VARIABLE/two-defaults", "strings: an empty value and a text for people", NOT_FLAGGED,
         UPLOAD.replace("\"10\"", "\"\"").replace("  # <-", "") + "SHOWN = os.getenv(\"SHOP_UPLOAD_LIMIT\", \"not configured\")\n"),
    Form("ENV_VARIABLE/two-defaults", "naming: two programs", NOT_FLAGGED, UPLOAD.replace("from shop import limits\n", "").replace("  # <-", "")),
    Form("ENV_VARIABLE/two-defaults", "naming: a variable that decides nothing", NOT_FLAGGED, UPLOAD.replace("UPLOAD_LIMIT", "GREETING").replace("  # <-", ""), "shop/settings.py",
         {"shop/limits.py": LIMITS["shop/limits.py"].replace("UPLOAD_LIMIT", "GREETING")}),
    Form("ENV_VARIABLE/two-defaults", "naming: a script beside the program", NOT_FLAGGED, UPLOAD.replace("  # <-", ""), "scripts/load.py"),
    Form("ENV_VARIABLE/two-defaults", "naming: a command started by hand", NOT_FLAGGED, UPLOAD.replace("  # <-", ""), "shop/cli.py"),
    Form("ENV_VARIABLE/two-defaults", "wrapping: two ways of one function", NOT_FLAGGED,
         BASE + "def limit(kind):\n    if kind == \"photo\":\n        return os.getenv(\"SHOP_PHOTO_LIMIT\", \"5\")\n    return os.getenv(\"SHOP_PHOTO_LIMIT\", \"9\")\n"),
    Form("ENV_VARIABLE/two-defaults", "wrapping: only in development", NOT_FLAGGED, UPLOAD.replace("LIMIT = int(", "if DEBUG:\n    LIMIT = int(").replace("  # <-", "")),
    Form("ENV_VARIABLE/two-defaults", "wrapping: a line of the log", NOT_FLAGGED, UPLOAD.replace("LIMIT = int(", "print(").replace("  # <-", "")),
    Form("ENV_VARIABLE/never-read", "naming: nobody has the name", FLAGGED, SETTINGS.format("  # <-"), CONFIG),
    Form("ENV_VARIABLE/never-read", "receiver: another module reads it", NOT_FLAGGED, SETTINGS.format(""), CONFIG, {"shop/upload.py": "from shop.config import settings\n\nprint(settings.upload_mb)\n"}),
    Form("ENV_VARIABLE/never-read", "wrapping: all settings are written out", NOT_FLAGGED, SETTINGS.format("") + "print(settings.model_dump())\n", CONFIG),
    Form("ENV_VARIABLE/never-read", "strings: a compose file reads the variable itself", NOT_FLAGGED, SETTINGS.format(""), CONFIG, {"compose.yml": "services:\n  web:\n    command: serve --limit ${UPLOAD_MB}\n"}),
    Form("ENV_VARIABLE/never-read", "receiver: nobody reads any field", NOT_FLAGGED, SETTINGS.format("").replace("print(settings.order_limit)\n", ""), CONFIG),
    Form("ENV_VARIABLE/never-read", "receiver: no settings class", NOT_FLAGGED, SETTINGS.format("").replace("pydantic_settings import BaseSettings", "pydantic import BaseModel as BaseSettings"), CONFIG),
]

AXES = {
    "ENV_VARIABLE/never-read": {
        "arguments": "n/a: no argument decides",
        "iteration": "n/a: stands outside of loops",
        "binding": "n/a: the project model finds the object",
        "async": "n/a: an async function is read like any other",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "ENV_VARIABLE/needed-not-set": {
        "iteration": "n/a: a variable is read by its literal name, no loop",
        "async": "n/a: a read has no async form",
        "py2": "n/a: the syntax tree of Python 3 only",
    },
    "ENV_VARIABLE/read-not-told": {
        "receiver": "n/a: the reads are those of needed-not-set",
        "arguments": "n/a: the reads are those of needed-not-set",
        "iteration": "n/a: a variable is read by its literal name, no loop",
        "binding": "n/a: the reads are those of needed-not-set",
        "strings": "n/a: the reads are those of needed-not-set",
        "async": "n/a: a read has no async form",
        "py2": "n/a: the syntax tree of Python 3 only",
    },
    "ENV_VARIABLE/two-defaults": {
        "arguments": "n/a: a default is the second argument, the keyword or the value after or",
        "iteration": "n/a: a variable is read by its literal name, no loop",
        "async": "n/a: a read has no async form",
        "py2": "n/a: the syntax tree of Python 3 only",
        "js": "n/a: Python only",
    },
    "ENV_VARIABLE/renamed-one-side": {
        "receiver": "n/a: the reads are those of needed-not-set",
        "arguments": "n/a: the reads are those of needed-not-set",
        "iteration": "n/a: a variable is read by its literal name, no loop",
        "binding": "n/a: the reads are those of needed-not-set",
        "strings": "n/a: the reads are those of needed-not-set",
        "wrapping": "n/a: the reads are those of needed-not-set",
        "async": "n/a: a read has no async form",
        "py2": "n/a: the syntax tree of Python 3 only",
        "js": "n/a: the reads are those of needed-not-set",
    },
}
if not all(importlib.util.find_spec(name) for name in ("tree_sitter", "tree_sitter_javascript", "tree_sitter_typescript")):
    FORMS = [form for form in FORMS if form.path != LOGIN]
