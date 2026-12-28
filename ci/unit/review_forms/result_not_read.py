"""Forms of RESULT_NOT_READ: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged), over the shop of ci/unit/rc_shop.py."""
from collections import namedtuple

from rc_shop import SERVICES, VIEWS, branch

Form = namedtuple("Form", "rule_id axis_variant expected code path existing", defaults=("shop/views.py", ()))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

FORMS = [
    Form("RESULT_NOT_READ/no-caller-reads-it", "binding: the only caller drops the result", FLAGGED, branch({"shop/services.py": SERVICES + "    return True  # <-\n"})),
    Form("RESULT_NOT_READ/no-caller-reads-it", "binding: the caller keeps the result", NOT_FLAGGED, branch({
        "shop/services.py": SERVICES + "    return True\n",
        "shop/views.py": VIEWS.replace("    charge(", "    left = charge(").replace('"ok": True', '"left": left')})),
    Form("RESULT_NOT_READ/no-caller-reads-it", "iteration: map() calls the function too", NOT_FLAGGED, branch({
        "shop/services.py": SERVICES + "    return True\n",
        "shop/many.py": "from shop.services import charge\n\n\ndef many(orders, amounts):\n    return list(map(charge, orders, amounts))\n"})),
    Form("RESULT_NOT_READ/no-caller-reads-it", "receiver: a method that gives its object back", NOT_FLAGGED, branch({
        "shop/box.py": "class Box:\n    def put(self, row):\n        self.row = row\n        return self\n\n\ndef box(row):\n    one = Box()\n    one.put(row)\n    return one\n"})),
    Form("RESULT_NOT_READ/no-caller-reads-it", "receiver: the row it made, a count", NOT_FLAGGED, branch({"shop/services.py": SERVICES + "    return order.left\n"})),
    Form("RESULT_NOT_READ/no-caller-reads-it", "wrapping: a decorator can read the result", NOT_FLAGGED, branch({
        "shop/services.py": (SERVICES + "    return True\n").replace("def charge(", "@logged\ndef charge(").replace("\n\n\n", "\n\nfrom shop.log import logged\n\n\n", 1)})),
    Form("RESULT_NOT_READ/no-caller-reads-it", "strings: the function is called by its name", NOT_FLAGGED, branch({
        "shop/services.py": SERVICES + "    return True\n", "shop/steps.py": "STEPS = [\"charge\"]\n"})),
    Form("RESULT_NOT_READ/failure-not-read", "binding: a caught error becomes False, and the caller drops it", FLAGGED, branch({
        "shop/services.py": SERVICES + "    try:\n        order.mail.send()\n    except Exception:\n        return False  # <-\n    return True\n"})),
    Form("RESULT_NOT_READ/failure-not-read", "wrapping: False says there was nothing to do", NOT_FLAGGED, branch({
        "shop/services.py": SERVICES + "    if not order.mail:\n        return False\n    order.mail.send()\n    return True\n"})),
    Form("RESULT_NOT_READ/failure-not-read", "wrapping: an optional library is not there", NOT_FLAGGED, branch({
        "shop/services.py": SERVICES + "    try:\n        import bells\n    except ImportError:\n        return False\n    bells.ring()\n    return True\n"})),
    Form("RESULT_NOT_READ/failure-not-read", "wrapping: an error the function expects by its name", NOT_FLAGGED, branch({
        "shop/services.py": SERVICES + "    try:\n        order.mail.send()\n    except KeyError:\n        return False\n    return True\n"})),
    Form("RESULT_NOT_READ/failure-not-read", "wrapping: the function only warns of it", NOT_FLAGGED, branch({
        "shop/services.py": SERVICES + "    try:\n        order.mail.send()\n    except Exception:\n        log.warning(\"no mail\")\n        return False\n    return True\n"})),
    Form("RESULT_NOT_READ/failure-not-read", "naming: only ever True", NOT_FLAGGED, branch({"shop/services.py": SERVICES + "    return True\n"})),
    Form("RESULT_NOT_READ/failure-not-read", "wrapping: a test reads the answer", NOT_FLAGGED, branch({
        "shop/services.py": SERVICES + "    try:\n        order.mail.send()\n    except Exception:\n        return False\n    return True\n",
        "tests/test_services.py": "from shop.services import charge\n\n\ndef test_charge(order):\n    assert charge(order, 3) is False\n"})),
]

AXES = {
    "RESULT_NOT_READ/failure-not-read": {
        "receiver": "n/a: the callers are found as for no-caller-reads-it", "arguments": "n/a: the arguments do not count",
        "iteration": "n/a: the callers are found as for no-caller-reads-it", "strings": "n/a: the callers are found as for no-caller-reads-it",
        "async": "n/a: an awaited call that drops its result is read like any other",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "RESULT_NOT_READ/no-caller-reads-it": {
        "naming": "n/a: the calls are resolved, an import under another name too", "arguments": "n/a: the arguments do not count",
        "async": "n/a: an awaited call that drops its result is read like any other",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
}
