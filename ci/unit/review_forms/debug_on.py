"""Forms of DEBUG_ON sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

SUPPORT_FILES = {"web/__init__.py": "",
                 "served/wsgi.py": "import os\n\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'served.settings_live')\n",
                 "served/settings_live.py": "from served.settings import *  # noqa\n\nDEBUG = False\n",
                 "site/settings/production.py": "from .base import *  # noqa\n\nDEBUG = False\n"}

# what starts a server, for a program in a folder of its own
def server(folder, module="settings", more=()):
    return {folder + "/manage.py": "", folder + "/Dockerfile": "FROM python:3.12\nCMD gunicorn {}.wsgi\n".format(folder),
            folder + "/core/wsgi.py": "import os\n\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'core.{}')\n".format(module), **dict(more)}


# a whole Django program in a folder of its own, and nothing starts a server
def program(module="settings", more=()):
    text = "import os\n\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'core.{}')\n".format(module)
    return {"nine/manage.py": text, "nine/core/wsgi.py": text, "nine/core/settings.py": "DEBUG = True\nALLOWED_HOSTS = []\n", **dict(more)}


ONLY_SETTINGS = {"nine/core/settings.py": "DEBUG = True  # <-\nALLOWED_HOSTS = []\n"}

FORMS = [
    Form("DEBUG_ON/only-settings", "naming: manage.py and wsgi.py name the module", FLAGGED, program(more=ONLY_SETTINGS)),
    Form("DEBUG_ON/only-settings", "binding: only the tests set DEBUG elsewhere", FLAGGED,
         program(more={**ONLY_SETTINGS, "nine/tests/settings.py": "DEBUG = False\n"})),
    Form("DEBUG_ON/only-settings", "binding: another module of the program sets DEBUG", NOT_FLAGGED,
         program(more={"nine/core/hosted.py": "from .settings import *  # noqa\n\nDEBUG = False\n"})),
    Form("DEBUG_ON/only-settings", "binding: manage.py and wsgi.py name another module", NOT_FLAGGED,
         program("hosted", {"nine/core/hosted.py": "ALLOWED_HOSTS = ['*']\n"})),
    Form("DEBUG_ON/only-settings", "wrapping: several programs side by side", NOT_FLAGGED, program(more={"mail/manage.py": ""})),
    Form("DEBUG_ON/only-settings", "wrapping: the project a library is tested in", NOT_FLAGGED, program(more={"setup.py": ""})),
    Form("DEBUG_ON/only-settings", "arguments: DEBUG from the environment", NOT_FLAGGED,
         program(more={"nine/core/settings.py": "import os\n\nDEBUG = os.environ.get('DEBUG') == '1'\n"})),
    Form("DEBUG_ON/served-settings", "naming: the module wsgi.py names, a Dockerfile starts the server", FLAGGED,
         {**server("one"), "one/core/settings.py": "DEBUG = True  # <-\nALLOWED_HOSTS = ['*']\n"}),
    Form("DEBUG_ON/served-settings", "binding: the module the server loads takes everything from this one", FLAGGED,
         {**server("two", "settings.live"), "two/core/settings/live.py": "from .base import *  # noqa\n\nALLOWED_HOSTS = ['*']\n",
          "two/core/settings/base.py": "DEBUG = True  # <-\nINSTALLED_APPS = []\n"}),
    Form("DEBUG_ON/served-settings", "binding: the module the server loads turns it off", NOT_FLAGGED,
         {**server("three", "settings.live"), "three/core/settings/live.py": "from .base import *  # noqa\n\nDEBUG = False\n",
          "three/core/settings/base.py": "DEBUG = True\nINSTALLED_APPS = []\n"}),
    Form("DEBUG_ON/served-settings", "binding: the compose file for production names another module", NOT_FLAGGED,
         {**server("six", more={"six/compose.yml": "services:\n  web:\n    command: gunicorn core.wsgi\n    environment:\n      - DJANGO_SETTINGS_MODULE=core.settings\n",
                                "six/compose.prod.yml": "services:\n  web:\n    command: gunicorn core.wsgi\n    environment:\n      - DJANGO_SETTINGS_MODULE=core.settings_prod\n"}.items()),
          "six/core/settings.py": "DEBUG = True\nALLOWED_HOSTS = ['*']\n", "six/core/settings_prod.py": "from .settings import *  # noqa\n\nDEBUG = False\n"}),
    Form("DEBUG_ON/served-settings", "binding: only the tests name this module", NOT_FLAGGED,
         {"seven/Dockerfile": "FROM python\nENV DJANGO_SETTINGS_MODULE=core.settings_prod\nCMD gunicorn core.wsgi\n",
          "seven/pyproject.toml": "[tool.pytest.ini_options]\nDJANGO_SETTINGS_MODULE = \"core.settings\"\n",
          "seven/core/settings.py": "DEBUG = True\nALLOWED_HOSTS = ['*']\n", "seven/core/settings_prod.py": "from .settings import *  # noqa\n\nDEBUG = False\n"}),
    Form("DEBUG_ON/served-settings", "naming: a module for developers in camel case", NOT_FLAGGED,
         {**server("eight"), "eight/core/settings.py": "DEBUG = False\nALLOWED_HOSTS = ['*']\n",
          "eight/core/devSettings.py": "from .settings import *  # noqa\n\nDEBUG = True\n"}),
    Form("DEBUG_ON/served-settings", "arguments: the branch of a variable nobody sets", FLAGGED,
         {**server("four"), "four/core/settings.py": "import os\n\nif os.environ.get('PRODUCTION'):\n    DEBUG = False\nelse:\n    DEBUG = True  # <-\nALLOWED_HOSTS = []\n"}),
    Form("DEBUG_ON/served-settings", "arguments: the deployment sets the variable", NOT_FLAGGED,
         {**server("five", more={"five/compose.yml": "services:\n  web:\n    environment:\n      - LIVE_SITE=1\n"}.items()),
          "five/core/settings.py": "import os\n\nif os.environ.get('LIVE_SITE'):\n    DEBUG = False\nelse:\n    DEBUG = True\nALLOWED_HOSTS = []\n"}),
    Form("DEBUG_ON/served-settings", "wrapping: an example project", NOT_FLAGGED,
         {**server("example_project"), "example_project/core/settings.py": "DEBUG = True\nALLOWED_HOSTS = ['*']\n"}),
    Form("DEBUG_ON/settings-literal", "naming: DEBUG = True in settings.py", FLAGGED,
         "DEBUG = True  # <-\nALLOWED_HOSTS = ['*']\n", "web/settings.py"),
    Form("DEBUG_ON/settings-literal", "wrapping: a second settings module of the app", FLAGGED,
         "DEBUG = True  # <-\n", "web/guac_settings.py"),
    Form("DEBUG_ON/settings-literal", "binding: base settings without a production sibling", FLAGGED,
         "DEBUG = True  # <-\n", "conf/settings/base.py"),
    Form("DEBUG_ON/settings-literal", "naming: DEBUG from the environment", NOT_FLAGGED,
         "import os\n\nDEBUG = os.environ.get('DEBUG') == '1'\n", "app/settings.py"),
    Form("DEBUG_ON/settings-literal", "wrapping: dev settings module", NOT_FLAGGED, "DEBUG = True\n",
         "app/settings/dev.py"),
    Form("DEBUG_ON/settings-literal", "wrapping: dev project of the repository", NOT_FLAGGED, "DEBUG = True\n",
         "devproject/settings.py"),
    Form("DEBUG_ON/settings-literal", "wrapping: test utilities settings", NOT_FLAGGED, "DEBUG = True\n",
         "src/shop/testutils/settings.py"),
    Form("DEBUG_ON/settings-literal", "binding: base settings overridden in production", NOT_FLAGGED,
         "DEBUG = True\n", "site/settings/base.py"),
    Form("DEBUG_ON/settings-literal", "arguments: DEBUG = False", NOT_FLAGGED, "DEBUG = False\n", "other/settings.py"),
    Form("DEBUG_ON/settings-literal", "wrapping: a later star import takes the values of the server", NOT_FLAGGED,
         "DEBUG = True\n\ntry:\n    from web.local import *  # noqa\nexcept ImportError:\n    pass\n", "shop/settings.py"),
    Form("DEBUG_ON/settings-literal", "wrapping: a class for development nothing takes by default", NOT_FLAGGED,
         "class DevConfig:\n    DEBUG = True\n\n\nclass ProdConfig:\n    DEBUG = False\n", "shop/config.py"),
    Form("DEBUG_ON/settings-literal", "wrapping: the class for development is the default", FLAGGED,
         "class DevConfig:\n    DEBUG = True  # <-\n\n\nclass ProdConfig:\n    DEBUG = False\n\n\nCONFIGS = {'default': DevConfig, 'production': ProdConfig}\n", "shop/config_default.py"),
    Form("DEBUG_ON/settings-literal", "binding: the server names another settings module", NOT_FLAGGED, "DEBUG = True\n", "served/settings.py"),
]

AXES = {
    "DEBUG_ON/served-settings": {
        "receiver": "n/a: a module assignment has no receiver",
        "iteration": "n/a: settings have no loop form",
        "strings": "n/a: the value is the constant True",
        "async": "n/a: settings have no async form",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Django settings only",
    },
    "DEBUG_ON/only-settings": {
        "receiver": "n/a: a module assignment has no receiver",
        "iteration": "n/a: settings have no loop form",
        "strings": "n/a: the value is the constant True",
        "async": "n/a: settings have no async form",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Django settings only",
    },
    "DEBUG_ON/settings-literal": {
        "receiver": "n/a: a module assignment has no receiver",
        "iteration": "n/a: settings have no loop form",
        "strings": "n/a: the value is the constant True",
        "async": "n/a: settings have no async form",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Django settings only",
    },
}
