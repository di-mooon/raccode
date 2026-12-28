"""Forms of the DUPLICATE_CONSTANT sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- of
the file at path is reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED). files holds the other files
of the repository (where the constant of the same value already is). The forms run as a whole-project review."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path files")
Form.__new__.__defaults__ = ("app/jobs/sync.py", None)

PACKAGE = {"app/__init__.py": "", "app/jobs/__init__.py": "", "app/api/__init__.py": ""}


def with_package(**files):
    """The package files plus the given ones (keyword: path with / written as __)."""
    result = dict(PACKAGE)
    result.update({name.replace("__", "/") + ".py": text for name, text in files.items()})
    return result


ONE_FACT = (
    "DEFAULT_NVIDIA_SMI_TIMEOUT = 7{}\n\n\ndef watch(run):\n    return run(timeout=DEFAULT_NVIDIA_SMI_TIMEOUT)\n",
    "from app.jobs.run import watch\n\nNVIDIA_SMI_TIMEOUT = 7\n\n\ndef look(run):\n    return watch(run) or run(timeout=NVIDIA_SMI_TIMEOUT)\n",
    'BILLING_RUN_LOCK_KEY = "billing:run_lock"{}\n\n\ndef drop(store):\n    return store.delete(BILLING_RUN_LOCK_KEY)\n',
    'BILLING_LOCK = "billing:run_lock"\n\n\ndef take(store):\n    return store.add(BILLING_LOCK)\n')
# a constant nobody reads is no copy to share
READ = "\n\ndef deleted(row):\n    return row[GRAPH_DELETED_PROPERTY]\n"

FORMS = [
    # same-file: the module assigns the same name again with the same value; another name of the value is not a copy
    Form("DUPLICATE_CONSTANT/same-file", "naming: the same name twice in a module", FLAGGED,
         'UUID = "_uuid"\nTAGS = "_tags"\nUUID = "_uuid"  # <-\n', files=PACKAGE),
    Form("DUPLICATE_CONSTANT/same-file", "binding: annotated assignment", FLAGGED,
         'from typing import Final\n\nOWNER_FIELD: Final = "__owner_id__"\nNOTES = 1\n'
         'OWNER_FIELD: Final = "__owner_id__"  # <-\n', files=PACKAGE),
    # another name of the same value in one module: two settings kept apart (labels 2026-12-05: 22 noise of 22)
    Form("DUPLICATE_CONSTANT/same-file", "naming: a qualifier of one name is another setting", NOT_FLAGGED,
         "ANALYTICS_GATHER_INTERVAL = 14400\nAUTOMATION_ANALYTICS_GATHER_INTERVAL = 14400  # <-\n", files=PACKAGE),
    Form("DUPLICATE_CONSTANT/same-file", "binding: an alias on the next line in a table of one prefix", NOT_FLAGGED,
         "REG_NONE = 0\nREG_SZ = 1\nREG_BINARY = 3\nREG_DWORD_LITTLE_ENDIAN = 4\nREG_DWORD = 4  # <-\n"
         "REG_DWORD_BIG_ENDIAN = 5\n", files=PACKAGE),
    Form("DUPLICATE_CONSTANT/same-file", "binding: another name of the value far apart in the table", NOT_FLAGGED,
         "REG_NONE = 0\nREG_DWORD_LITTLE_ENDIAN = 4\nREG_SZ = 1\nREG_BINARY = 3\nREG_DWORD = 4  # <-\n",
         files=PACKAGE),
    Form("DUPLICATE_CONSTANT/same-file", "naming: a leading qualifier that names a family of the module",
         NOT_FLAGGED, 'BUILD_STATUS_FAILURE = "failed"\nBUILD_STATUS_SUCCESS = "success"\n'
         'GITHUB_BUILD_STATUS_FAILURE = "failure"\nGITHUB_BUILD_STATUS_PENDING = "pending"\n'
         'GITHUB_BUILD_STATUS_SUCCESS = "success"\n', files=PACKAGE),
    Form("DUPLICATE_CONSTANT/same-file", "naming: a trailing qualifier that names a family of the module",
         NOT_FLAGGED, 'BUILD_STATUS_FAILURE = "failed"\nBUILD_STATUS_FAILURE_GITLAB = "failed"\n'
         'BUILD_STATUS_PENDING_GITLAB = "pending"\nBUILD_STATUS_SUCCESS_GITLAB = "success"\n', files=PACKAGE),
    Form("DUPLICATE_CONSTANT/same-file", "wrapping: a migration keeps the values of its day", NOT_FLAGGED,
         'STATE_DONE = "done"\nSTATE_DONE = "done"\n', "app/migrations/0002_state.py", PACKAGE),
    Form("DUPLICATE_CONSTANT/same-file", "wrapping: an Alembic revision outside a migrations folder", NOT_FLAGGED,
         'revision = "b2"\ndown_revision = "a1"\nTASK_REPORTED = "reported"\n', "app/versions/b2_state.py",
         with_package(app__core__database='TASK_REPORTED = "reported"\n', app__core____init__="")),
    # same-folder: a sibling module holds it
    Form("DUPLICATE_CONSTANT/same-folder", "naming: a name that holds the other name's words", FLAGGED,
         "from app.jobs import registry\n\nAUTOMATION_ANALYTICS_GATHER_INTERVAL = 14400  # <-\n",
         files=with_package(app__jobs__registry="ANALYTICS_GATHER_INTERVAL = 14400\n")),
    Form("DUPLICATE_CONSTANT/same-folder", "strings: a dotted identifier", FLAGGED,
         'WALLET_PAYMENTS_WATCH_PERMISSION = "wallet.payments.watch"  # <-\n',
         files=with_package(app__jobs__events='WALLET_PAYMENTS_WATCH_PERMISSION = "wallet.payments.watch"\n')),
    Form("DUPLICATE_CONSTANT/same-folder", "receiver: a module that does not import the other, many subject words",
         FLAGGED, "PUBLIC_APPEND_DEFAULT_MAX_ROWS_PER_SOURCE = 10_000  # <-\n",
         files=with_package(app__jobs__permissions="PUBLIC_APPEND_DEFAULT_MAX_ROWS_PER_SOURCE = 10_000\n")),
    Form("DUPLICATE_CONSTANT/same-folder", "naming: one subject word that names the other module", FLAGGED,
         "MAX_REPLICAS = 8  # <-\n", "app/jobs/capacity.py",
         with_package(app__jobs__replicas="MAX_REPLICAS = 8\n")),
    Form("DUPLICATE_CONSTANT/same-folder", "binding: the other module imported under an alias", FLAGGED,
         "from app.jobs import replicas as rep\n\nMAX_REPLICAS = 8  # <-\n", "app/jobs/capacity.py",
         with_package(app__jobs__replicas="MAX_REPLICAS = 8\n")),
    Form("DUPLICATE_CONSTANT/same-folder", "receiver: two peer modules each with its own setting", NOT_FLAGGED,
         "MD_RETRIES = 30\n", files=with_package(app__jobs__upcloud="MD_RETRIES = 30\n")),
    Form("DUPLICATE_CONSTANT/same-folder", "naming: a name other modules give another value", NOT_FLAGGED,
         "WEBSOCKET_TIMEOUT = 30\n", files=with_package(app__jobs__slack="WEBSOCKET_TIMEOUT = 30\n",
                                                         app__jobs__teams="WEBSOCKET_TIMEOUT = 10\n")),
    Form("DUPLICATE_CONSTANT/same-folder", "wrapping: two program scripts", NOT_FLAGGED,
         'PLUGIN_SLUG = "dummy-app-plugin"\n\nif __name__ == "__main__":\n    print(PLUGIN_SLUG)\n',
         "scripts/check_imported.py",
         {"scripts/check_exported.py": 'PLUGIN_SLUG = "dummy-app-plugin"\n\nif __name__ == "__main__":\n'
                                       '    print(PLUGIN_SLUG)\n'}),
    Form("DUPLICATE_CONSTANT/same-folder", "naming: a module whose file name is no module name", NOT_FLAGGED,
         'VMWARE_COOKIE_NAME = "vmware_soap_session"\n', "samples/pyvmomi-to-suds.py",
         {"samples/suds-to-pyvmomi.py": 'VMWARE_COOKIE_NAME = "vmware_soap_session"\n'}),
    Form("DUPLICATE_CONSTANT/same-name", "binding: the other module imports this one, the finding stands there",
         NOT_FLAGGED, 'GRAPH_DELETED_PROPERTY = "deletedDateTime"\n' + READ, "app/jobs/delta.py",
         with_package(app__jobs__items='from app.jobs.delta import parse\n\n'
                                       'GRAPH_DELETED_PROPERTY = "deletedDateTime"\n' + READ)),
    Form("DUPLICATE_CONSTANT/same-name", "binding: this module imports the other one (the reuse is here)",
         FLAGGED, 'from app.jobs.delta import parse\n\nGRAPH_DELETED_PROPERTY = "deletedDateTime"  # <-\n' + READ,
         "app/jobs/items.py", with_package(app__jobs__delta='GRAPH_DELETED_PROPERTY = "deletedDateTime"\n' + READ)),
    # same-name: one name, and a value nobody picks twice
    Form("DUPLICATE_CONSTANT/same-name", "naming: a measure, the other name starts with an underscore", FLAGGED,
         "STANDARD_GRAVITY = 9.80665  # <-\n\n\ndef weight(mass):\n    return mass * STANDARD_GRAVITY\n", "app/jobs/weight.py",
         files=with_package(app__jobs__thrust="_STANDARD_GRAVITY = 9.80665\n\n\ndef thrust(flow):\n    return flow * _STANDARD_GRAVITY\n")),
    Form("DUPLICATE_CONSTANT/same-name", "wrapping: a program that works while it loads, imported inside a function only", NOT_FLAGGED,
         'def start():\n    from app.jobs import oracle\n    oracle.main()\n\n\nRESET_MARK = "\\x1b[0m-reset"\n', "app/jobs/cli.py",
         with_package(app__jobs__oracle='import sys\n\nRESET_MARK = "\\x1b[0m-reset"\nMODE = sys.stdin.read()\nprint(MODE)\n')),
    Form("DUPLICATE_CONSTANT/same-name", "binding: a private copy its module never reads", NOT_FLAGGED,
         '_LOG_PROPERTY = "deletedDateTime"\n', "app/jobs/delta.py",
         with_package(app__jobs__items='from app.jobs.delta import parse\n\n_LOG_PROPERTY = "deletedDateTime"\n')),
    Form("DUPLICATE_CONSTANT/same-name", "receiver: a module that sets something up while it loads, imported inside a function only", NOT_FLAGGED,
         'def start():\n    from app.jobs import oracle\n    oracle.main()\n\n\nRESET_MARK = "\\x1b[0m-reset"\n', "app/jobs/cli.py",
         with_package(app__jobs__oracle='from app import entry\n\nentry.ensure_ready("oracle")\nRESET_MARK = "\\x1b[0m-reset"\n')),
    Form("DUPLICATE_CONSTANT/same-name", "binding: a third module gives the name a value of its own", NOT_FLAGGED,
         'GRAPH_DELETED_PROPERTY = "deletedDateTime"\n' + READ, "app/jobs/delta.py",
         with_package(app__jobs__items='from app.jobs.delta import parse\n\nGRAPH_DELETED_PROPERTY = "deletedDateTime"\n' + READ,
                      app__jobs__groups='GRAPH_DELETED_PROPERTY = "removedDateTime"\n' + READ)),
    Form("DUPLICATE_CONSTANT/same-name", "binding: the other copy is read by nobody", NOT_FLAGGED,
         'GRAPH_DELETED_PROPERTY = "deletedDateTime"\n' + READ, "app/jobs/delta.py",
         with_package(app__jobs__items='from app.jobs.delta import parse\n\nGRAPH_DELETED_PROPERTY = "deletedDateTime"\n')),
    Form("DUPLICATE_CONSTANT/same-name", "receiver: another file reads the copy through its module", FLAGGED,
         'from app.jobs.delta import parse\n\nGRAPH_DELETED_PROPERTY = "deletedDateTime"  # <-\n', "app/jobs/items.py",
         with_package(app__jobs__delta='GRAPH_DELETED_PROPERTY = "deletedDateTime"\n' + READ,
                      app__jobs__report='from app.jobs import items\n\n\ndef deleted(row):\n    return row[items.GRAPH_DELETED_PROPERTY]\n')),
    Form("DUPLICATE_CONSTANT/same-name", "naming: a round number is a limit of each module", NOT_FLAGGED,
         "PUBLIC_APPEND_DEFAULT_MAX_ROWS_PER_SOURCE = 10_000\n",
         files=with_package(app__jobs__permissions="PUBLIC_APPEND_DEFAULT_MAX_ROWS_PER_SOURCE = 10_000\n")),
    Form("DUPLICATE_CONSTANT/same-name", 'strings: a terminal code', NOT_FLAGGED,
         "from shop.colours import paint\n\nSTYLE_RESET_CODE = '\\x1b[0m'\n\n\ndef show(text):\n    return paint(text) + STYLE_RESET_CODE\n",
         'shop/show.py',
         {'shop/colours.py': "STYLE_RESET_CODE = '\\x1b[0m'\n\n\ndef paint(text):\n    return STYLE_RESET_CODE + text\n"}),
    Form("DUPLICATE_CONSTANT/same-name", 'receiver: a module copied from another project', NOT_FLAGGED,
         'STANDARD_GRAVITY = 9.80665\n\n\ndef weight(mass):\n    return mass * STANDARD_GRAVITY\n',
         'shop/thrust.py',
         {'shop/drag.py': '# vendored from flightlib 2.1\nSTANDARD_GRAVITY = 9.80665\n\n\ndef weight(mass):\n    return mass * STANDARD_GRAVITY\n'}),
    Form("DUPLICATE_CONSTANT/same-name", 'receiver: two versions of one module', NOT_FLAGGED,
         'STANDARD_GRAVITY = 9.80665\n\n\ndef weight(mass):\n    return mass * STANDARD_GRAVITY\n',
         'shop/drag_V2.py',
         {'shop/drag.py': 'STANDARD_GRAVITY = 9.80665\n\n\ndef weight(mass):\n    return mass * STANDARD_GRAVITY\n'}),
    Form("DUPLICATE_CONSTANT/same-name", 'binding: a comment says why the value is written twice', NOT_FLAGGED,
         '# Mirrors drag.STANDARD_GRAVITY, a literal here to avoid an import cycle\nSTANDARD_GRAVITY = 9.80665\n\n\ndef weight(mass):\n    return mass * STANDARD_GRAVITY\n',
         'shop/thrust.py',
         {'shop/drag.py': 'STANDARD_GRAVITY = 9.80665\n\n\ndef weight(mass):\n    return mass * STANDARD_GRAVITY\n'}),
    Form("DUPLICATE_CONSTANT/same-name", 'binding: a comment on the unit gives no reason for two', FLAGGED,
         '# metres per second squared\nSTANDARD_GRAVITY = 9.80665  # <-\n\n\ndef weight(mass):\n    return mass * STANDARD_GRAVITY\n',
         'shop/thrust.py',
         {'shop/drag.py': 'STANDARD_GRAVITY = 9.80665\n\n\ndef weight(mass):\n    return mass * STANDARD_GRAVITY\n'}),
    Form("DUPLICATE_CONSTANT/same-name", "strings: a text of modules that do not import one another", NOT_FLAGGED,
         'WALLET_PAYMENTS_WATCH_PERMISSION = "wallet.payments.watch"\n',
         files=with_package(app__jobs__events='WALLET_PAYMENTS_WATCH_PERMISSION = "wallet.payments.watch"\n')),
    Form("DUPLICATE_CONSTANT/same-folder", "wrapping: a module per locale", NOT_FLAGGED,
         "WEEK_DAY_FORMAT = 'D, M j'\n", "app/formats/en_CA/formats.py",
         {"app/formats/en/formats.py": "WEEK_DAY_FORMAT = 'D, M j'\n", "app/formats/de/formats.py": "X = 1\n",
          "app/formats/fr/formats.py": "Y = 2\n"}),
    # one-fact: the names and the value say that both state one thing
    Form("DUPLICATE_CONSTANT/one-fact", "naming: a timeout of one program under two names", FLAGGED, ONE_FACT[0].format("  # <-"), "app/jobs/run.py",
         with_package(app__api__look=ONE_FACT[1])),
    Form("DUPLICATE_CONSTANT/one-fact", "strings: a key only one thing has", FLAGGED, ONE_FACT[2].format("  # <-"), "app/jobs/run.py",
         with_package(app__api__look=ONE_FACT[3])),
    Form("DUPLICATE_CONSTANT/one-fact", "iteration: a round number of two parts that do not know each other", NOT_FLAGGED, ONE_FACT[0].format(""), "app/jobs/run.py",
         with_package(app__api__look=ONE_FACT[1].replace("from app.jobs.run import watch\n\n", "").replace("watch(run) or ", ""))),
    Form("DUPLICATE_CONSTANT/one-fact", "arguments: a long number says one thing anywhere", FLAGGED, ONE_FACT[0].replace("= 7", "= 6371.5").format("  # <-"), "app/jobs/run.py",
         with_package(app__api__look=ONE_FACT[1].replace("from app.jobs.run import watch\n\n", "").replace("watch(run) or ", "").replace("= 7", "= 6371.5"))),
    Form("DUPLICATE_CONSTANT/one-fact", "strings: the namespace of a standard", NOT_FLAGGED, ONE_FACT[2].format("").replace("billing:run_lock", "urn:oasis:names:tc:SAML:2.0:assertion"),
         "app/jobs/run.py", with_package(app__api__look=ONE_FACT[3].replace("billing:run_lock", "urn:oasis:names:tc:SAML:2.0:assertion"))),
    Form("DUPLICATE_CONSTANT/one-fact", "arguments: another knob of the same program", NOT_FLAGGED, ONE_FACT[0].format("").replace("TIMEOUT", "RETRIES"), "app/jobs/run.py",
         with_package(app__api__look=ONE_FACT[1])),
    Form("DUPLICATE_CONSTANT/one-fact", "binding: a program with a build of its own", NOT_FLAGGED, ONE_FACT[2].format(""), "worker/run.py",
         dict(with_package(app__api__look=ONE_FACT[3]), **{"worker/Dockerfile": "FROM python\n", "worker/__init__.py": ""})),
    Form("DUPLICATE_CONSTANT/one-fact", "wrapping: settings, each name for itself", NOT_FLAGGED, ONE_FACT[2].format(""), "app/settings.py",
         with_package(app__api__look=ONE_FACT[3])),
    Form("DUPLICATE_CONSTANT/same-script-values", "js: the array of a type beside it", FLAGGED,
         "export type OrderState = 'open' | 'paid' | 'closed';\nexport const ORDER_STATES: OrderState[] = ['open', 'paid', 'closed'];  // <-\n", "web/src/orders.ts"),
    Form("DUPLICATE_CONSTANT/same-script-values", "naming: a list with the same name in another module", FLAGGED,
         "export const orderStates = ['open', 'paid', 'closed'];  // <-\n", "web/src/orders.ts",
         {"web/package.json": "{}", "web/src/states.ts": "export enum OrderState {\n  Open = 'open',\n  Paid = 'paid',\n  Closed = 'closed',\n}\n"}),
    Form("DUPLICATE_CONSTANT/same-script-values", "naming: the same texts of another thing", NOT_FLAGGED,
         "export type BillSize = 'small' | 'medium' | 'large';\n", "web/src/orders.ts",
         {"web/package.json": "{}", "web/src/states.ts": "export type IconSize = 'small' | 'medium' | 'large';\n"}),
    Form("DUPLICATE_CONSTANT/same-script-values", "naming: an order somebody has chosen", NOT_FLAGGED,
         "export type RiskTier = 'low' | 'high' | 'open';\nexport const RISK_ORDER: RiskTier[] = ['high', 'open', 'low'];\n", "web/src/risks.ts"),
    Form("DUPLICATE_CONSTANT/same-script-values", "strings: one text more", NOT_FLAGGED,
         "export type OrderState = 'open' | 'paid' | 'closed';\nexport const ORDER_STATES: OrderState[] = ['open', 'paid'];\n", "web/src/orders.ts"),
    Form("DUPLICATE_CONSTANT/same-folder", "wrapping: the other module reads its arguments when it is imported", NOT_FLAGGED,
         "AUTOMATION_ANALYTICS_GATHER_INTERVAL = 14400\n", files=with_package(
             app__jobs__registry="import argparse\n\nANALYTICS_GATHER_INTERVAL = 14400\nOPTIONS = argparse.ArgumentParser().parse_args()\n")),
    Form("DUPLICATE_CONSTANT/same-folder", "wrapping: the example of a settings file", NOT_FLAGGED,
         "ANALYTICS_GATHER_INTERVAL = 14400\n", files={**PACKAGE, "app/jobs/sync.example.py": "ANALYTICS_GATHER_INTERVAL = 14400\n"}),
    Form("DUPLICATE_CONSTANT/same-folder", "wrapping: two variants of one module name the same things", NOT_FLAGGED,
         "".join('TEXT_OF_BUTTON_{} = "Press the button {}"\n'.format(letter, letter) for letter in "ABCDEFGHIJ"), files=with_package(
             app__jobs__sync_base="".join('TEXT_OF_BUTTON_{} = "Press the button {}"\n'.format(letter, letter) for letter in "ABCDEFGHIJ"))),
]

AXES = {
    "DUPLICATE_CONSTANT/one-fact": {
        "receiver": "n/a: a module constant has no receiver", "iteration": "n/a: module-level assignments only",
        "async": "n/a: module-level assignments only", "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: scripts have same-script-values",
    },
    "DUPLICATE_CONSTANT/same-script-values": {
        "receiver": "n/a: a list of texts has no receiver",
        "arguments": "n/a: a list of texts has no arguments",
        "iteration": "n/a: module-level definitions only",
        "binding": "n/a: the import rules are those of USE_EXISTING_CONSTANT/same-script-place",
        "wrapping": "n/a: what is left out is decided once for the search in scripts",
        "async": "n/a: module-level definitions only",
        "py2": "n/a: a rule for JavaScript and TypeScript",
    },
    "DUPLICATE_CONSTANT/same-file": {
        "receiver": "n/a: a module constant has no receiver; class members are not compared (enums repeat values)",
        "arguments": "n/a: an assignment has no arguments",
        "iteration": "n/a: module-level assignments only",
        "strings": "n/a: the value is compared as a whole; forms of same-folder",
        "async": "n/a: module-level assignments only",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: scripts have same-script-values",
    },
    "DUPLICATE_CONSTANT/same-name": {
        "arguments": "n/a: an assignment has no arguments",
        "iteration": "n/a: module-level assignments only",
        "async": "n/a: module-level assignments only",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: scripts have same-script-values",
    },
    "DUPLICATE_CONSTANT/same-folder": {
        "arguments": "n/a: an assignment has no arguments",
        "iteration": "n/a: module-level assignments only",
        "async": "n/a: module-level assignments only",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: scripts have same-script-values",
    },
}
