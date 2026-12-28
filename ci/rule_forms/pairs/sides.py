"""Rules about names two sides of a project share."""
from rule_forms.pairs import also, harmless, harmless_places, repaired, rule

EXAMPLE = "SHOP_DB_HOST=\nSHOP_DB_NAME=\nSHOP_MAIL_HOST=\n"
DATABASE = "import os\n\nHOST = os.environ[\"SHOP_DB_HOST\"]\nNAME = os.environ[\"SHOP_DB_NAME\"]\nMAIL = os.environ[\"SHOP_MAIL_HOST\"]\n"

rule("ENV_VARIABLE", "shop/billing.py", '''import os

import requests

TOKEN = os.environ["SHOP_BILLING_TOKEN"]  # <-


def pay(order):
    return requests.post("https://pay.example.com", json={"order": order.pk}, headers={"X-Token": TOKEN}, timeout=5)
''', {"shop/__init__.py": "", ".env.example": EXAMPLE, "shop/database.py": DATABASE})
also("environ under its own name", ("import os\n", "from os import environ\n"), ("os.environ", "environ"))
also("the module under another name", ("import os\n", "import os as system\n"), ("os.environ", "system.environ"))
also("read inside the function", ("TOKEN = os.environ[\"SHOP_BILLING_TOKEN\"]\n\n\n", "\n"), ("{\"X-Token\": TOKEN}", "{\"X-Token\": os.environ[\"SHOP_BILLING_TOKEN\"]}"))
also("getenv in a text", ("os.environ[\"SHOP_BILLING_TOKEN\"]", "\"Bearer \" + os.getenv(\"SHOP_BILLING_TOKEN\")"))
also("django-environ", ("import os\n\nimport requests\n", "import environ\nimport requests\n\nenv = environ.Env()\n"), ("os.environ[\"SHOP_BILLING_TOKEN\"]", "env(\"SHOP_BILLING_TOKEN\")"))
also("decouple", ("import os\n\nimport requests\n", "import requests\nfrom decouple import config\n"), ("os.environ[\"SHOP_BILLING_TOKEN\"]", "config(\"SHOP_BILLING_TOKEN\")"))
repaired("the example of .env has it", {".env.example": EXAMPLE + "SHOP_BILLING_TOKEN=\n"})
repaired("compose sets it", {"compose.yml": "services:\n  web:\n    image: shop\n    environment:\n      - SHOP_BILLING_TOKEN\n"})
repaired("a document explains it", {"docs/install.md": "Set `SHOP_BILLING_TOKEN` to the token of the bank.\n"})
repaired("a default", ("os.environ[\"SHOP_BILLING_TOKEN\"]", "os.environ.get(\"SHOP_BILLING_TOKEN\", \"\")"))
repaired("a value instead of nothing", ("os.environ[\"SHOP_BILLING_TOKEN\"]", "os.getenv(\"SHOP_BILLING_TOKEN\") or \"none\""))
repaired("KeyError is caught", ("TOKEN = os.environ[\"SHOP_BILLING_TOKEN\"]", "try:\n    TOKEN = os.environ[\"SHOP_BILLING_TOKEN\"]\nexcept KeyError:\n    TOKEN = \"\""))
repaired("a chart sets it", {"deploy/values.yaml": "env:\n  SHOP_BILLING_TOKEN: \"\"\n"})
harmless("a variable the project knows", ("SHOP_BILLING_TOKEN", "SHOP_MAIL_HOST"))
harmless("a variable of the system", ("SHOP_BILLING_TOKEN", "HOME"))
harmless("the program sets it", ("TOKEN = os", "os.environ[\"SHOP_BILLING_TOKEN\"] = \"1\"\nTOKEN = os"))
harmless_places("test", "script")
