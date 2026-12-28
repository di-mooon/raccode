"""Texts of Python that lead to a constant by their value alone, the candidates of USE_EXISTING_CONSTANT/written-by-name (data for ci/unit/test_rc_slots.py: ByValue):
the line marked # <- of the file at path is one (FLAGGED) or no line is (NOT_FLAGGED). Whether the project writes the constant by its name is decided after it."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "axis_variant kind code path files")
Form.__new__.__defaults__ = ("shop/views.py", None)

STATUS_MODULE = {
    "shop/__init__.py": "",
    "shop/constants.py": 'ORDER_PENDING = "pending"\nORDER_PAID = "paid"\nORDER_SHIPPED = "shipped"\n'
                         'PAYMENT_GATEWAY_URL = "https://pay.example.com/api/v2"\n',
}
ENUM_MODULE = {
    "shop/__init__.py": "",
    "shop/enums.py": 'import enum\n\n\nclass ShelfGrade(enum.Enum):\n    RSYNC = "rsync"\n    YUM = "yum"\n'
                     '    APT = "apt"\n\n\nclass PointerModel(enum.Enum):\n    TOUCHPAD = "touchpad"\n',
}
SETTINGS_MODULE = {
    "shop/__init__.py": "",
    "shop/settings.py": 'AUTH_USER_MODEL = "shop.User"\n',
}
TRANSLATION_MODULE = dict(ENUM_MODULE, **{"shop/api.py": "import enum\n\n\nclass ApiGrade(enum.Enum):\n"
                                                         "    RSYNC = 1\n    YUM = 2\n"})

FORMS = [
    Form("naming: compared with the field the constant names", FLAGGED,
         "from shop import constants\n\n\ndef is_open(order):\n"
         "    return order.status == \"pending\"  # <-\n", files=STATUS_MODULE),
    Form("receiver: subscript of a row", FLAGGED,
         "from shop import constants\n\n\ndef is_open(order):\n"
         "    return order[\"status\"] != \"pending\"  # <-\n", files=STATUS_MODULE),
    Form("strings: an address in a keyword", FLAGGED,
         "import requests\n\nfrom shop import constants\n\n\ndef pay(data):\n"
         "    return requests.post(url=\"https://pay.example.com/api/v2\", json=data)  # <-\n", files=STATUS_MODULE),
    Form("iteration: compared inside a comprehension", FLAGGED,
         "from shop import constants\n\n\ndef open_orders(orders):\n"
         "    return [order for order in orders if order.status == \"pending\"]  # <-\n", files=STATUS_MODULE),
    Form("binding: private constant of another module", NOT_FLAGGED,
         "from shop import states\n\n\ndef is_open(order):\n    return order.status == \"pending\"\n",
         files={"shop/__init__.py": "", "shop/states.py": '_ORDER_PENDING = "pending"\n'}),
    Form("binding: constant of a module that imports this one (a cycle)",
         NOT_FLAGGED, "def is_open(order):\n    return order.status == \"pending\"\n",
         files={"shop/__init__.py": "", "shop/states.py": 'from shop import views\n\nORDER_PENDING = "pending"\n'}),
    Form("binding: a module imported inside a function that imports this one when it loads (a cycle kept open)",
         NOT_FLAGGED, "def is_open(order):\n    from shop import states\n\n"
         "    return order.status == \"pending\" and states\n",
         files={"shop/__init__.py": "", "shop/states.py": 'from shop import views\n\nORDER_PENDING = "pending"\n'}),
    Form("binding: a module imported inside a function that imports this one inside a function too", FLAGGED,
         "def is_open(order):\n    from shop import states\n\n"
         "    return order.status == \"pending\" and states  # <-\n",
         files={"shop/__init__.py": "", "shop/states.py": 'def views():\n    from shop import views\n\n'
                                                           '    return views\n\n\nORDER_PENDING = "pending"\n'}),
    Form("binding: constant of a program script", NOT_FLAGGED,
         "from shop import constants\n\n\ndef is_open(order):\n    return order.status == \"pending\"\n",
         files={"shop/__init__.py": "", "shop/constants.py": "",
                "shop/report.py": 'ORDER_PENDING = "pending"\n\nif __name__ == "__main__":\n    print(ORDER_PENDING)\n'}),
    Form("arguments: substring search in a text", NOT_FLAGGED,
         "from shop import constants\n\n\ndef is_open(order):\n    return \"pending\" in order.note.lower()\n",
         files=STATUS_MODULE),
    Form("strings: a key of a container the constant does not name",
         NOT_FLAGGED, "from shop import cookies\n\n\ndef token(data):\n    return data.get(\"refreshToken\")\n",
         files={"shop/__init__.py": "", "shop/cookies.py": 'JWT_REFRESH_TOKEN_COOKIE_NAME = "refreshToken"\n'}),
    Form("receiver: a key of a mapping the constant does not name",
         NOT_FLAGGED, "BOX_DETAILS_DELIVERY_ADDRESS = \"delivery_address\"\n\n\ndef address(box):\n"
         "    return box[\"meta\"].get(\"delivery_address\") or box[\"details\"].get(BOX_DETAILS_DELIVERY_ADDRESS)\n",
         files=STATUS_MODULE),
    Form("wrapping: typed by Literal[...]", NOT_FLAGGED,
         "from typing import Literal\n\nfrom shop import constants\n\n\n"
         "def page(sort: Literal[\"pending\", \"recent\"]):\n    return sort == \"pending\"\n", files=STATUS_MODULE),
    Form("wrapping: test file", NOT_FLAGGED,
         "from shop import constants\n\n\ndef test_open(order):\n    assert order.status == \"pending\"\n",
         "shop/tests/test_views.py", STATUS_MODULE),
    Form("binding: a bare constant name in a match pattern would capture",
         NOT_FLAGGED, "from shop.constants import ORDER_PENDING\n\n\ndef state(event):\n    match event:\n"
         "        case {\"status\": \"pending\"}:\n            return ORDER_PENDING\n    return None\n",
         files=STATUS_MODULE),
    Form("arguments: the model label of apps.get_model", NOT_FLAGGED,
         "from django.apps import apps\n\nfrom shop import settings\n\n\ndef owner():\n"
         "    return apps.get_model(\"shop.User\", require_ready=True), settings\n", files=SETTINGS_MODULE),
    Form("wrapping: a sample of the examples keyword", NOT_FLAGGED,
         "from pydantic import Field\n\nfrom shop import constants\n\n\ndef callback_field():\n"
         "    return Field(examples=[{\"url\": \"https://pay.example.com/api/v2\"}]), constants\n",
         files=STATUS_MODULE),
    Form("wrapping: a sample under the key 'example' of a dict", NOT_FLAGGED,
         "from shop import constants\n\n\ndef schema():\n"
         "    return {\"type\": \"string\", \"example\": \"https://pay.example.com/api/v2\"}, constants\n",
         files=STATUS_MODULE),
    Form("binding: a sample assigned to schema_extra of a Config class",
         NOT_FLAGGED, "from shop import constants\n\n\nclass Alert:\n    class Config:\n"
         "        schema_extra = {\"examples\": [{\"url\": \"https://pay.example.com/api/v2\"}]}\n",
         "shop/alerts.py", STATUS_MODULE),
    Form("binding: a constant of a sibling plugin module (same class name)",
         NOT_FLAGGED, "from shop import base\n\n\nclass Carrier(base.Carrier):\n"
         "    price_gen_fn = \"/etc/prices.gen\"\n", "shop/north.py",
         {"shop/__init__.py": "", "shop/base.py": "class Carrier:\n    pass\n",
          "shop/south.py": "from shop import base\n\nPRICE_GEN_FN = \"/etc/prices.gen\"\n\n\n"
                            "class Carrier(base.Carrier):\n    pass\n"}),
    Form("binding: a constant of a sibling module of other classes",
         FLAGGED, "from shop import base\n\n\nclass North(base.Carrier):\n"
         "    price_gen_fn = \"/etc/prices.gen\"  # <-\n", "shop/north.py",
         {"shop/__init__.py": "", "shop/base.py": "class Carrier:\n    pass\n",
          "shop/south.py": "from shop import base\n\nPRICE_GEN_FN = \"/etc/prices.gen\"\n\n\n"
                            "class South(base.Carrier):\n    pass\n"}),
    Form("naming: the text is a member of two enums, the place does not say which one", FLAGGED,
         "from shop.enums import ShelfGrade\n\n\ndef sync(shelf):\n    if shelf.grade == \"rsync\":  # <-\n"
         "        return ShelfGrade.RSYNC\n",
         files=dict(ENUM_MODULE, **{"shop/tools.py": 'import enum\n\n\nclass CopyTool(enum.Enum):\n    RSYNC = "rsync"\n    SCP = "scp"\n'})),
    Form("wrapping: a tuple of another vocabulary", NOT_FLAGGED,
         "from shop.enums import ShelfGrade\n\n\ndef cached(view):\n"
         "    return view.grade in (\"rsync\", \"retrieve\", \"update\", \"destroy\")\n", files=ENUM_MODULE),
    Form("receiver: self attribute compared in other methods of the class",
         NOT_FLAGGED, "from shop.enums import ShelfGrade\n\n\nclass View:\n    def a(self):\n"
         "        return self.grade == \"rsync\"\n\n    def b(self):\n"
         "        return self.grade in (\"retrieve\", \"list\") or ShelfGrade\n", files=ENUM_MODULE),
    Form("wrapping: match cases of another vocabulary", NOT_FLAGGED,
         "from shop.enums import ShelfGrade\n\n\ndef tool(grade):\n    match grade:\n        case \"rsync\":\n"
         "            return 1\n        case \"scp\":\n            return 2\n        case \"ftp\":\n"
         "            return 3\n    return ShelfGrade\n", files=ENUM_MODULE),
    Form("arguments: one of the texts the module passes to that call",
         NOT_FLAGGED, "from shop.enums import ShelfGrade\n\n\ndef tools(run):\n"
         "    return run(\"rsync\"), run(\"scp\"), run(\"ftp\"), ShelfGrade\n", files=ENUM_MODULE),
    Form("arguments: a keyword the repository passes other texts with",
         NOT_FLAGGED, "from shop.enums import ShelfGrade\n\n\n@audit(kind=\"rsync\")\ndef sync():\n    return ShelfGrade\n",
         files=dict(ENUM_MODULE, **{"shop/audit.py": "def audit(kind):\n    return kind\n\n\n"
                                    "@audit(kind=\"table\")\ndef a():\n    pass\n\n\n"
                                    "@audit(kind=\"case\")\ndef b():\n    pass\n"})),
    Form("wrapping: the branch of an if on a member of another class",
         NOT_FLAGGED, "from shop.api import ApiGrade\nfrom shop.enums import ShelfGrade\n\n\n"
         "def shelf_grade(grade):\n    if grade == ApiGrade.RSYNC:\n        return \"rsync\"\n    return ShelfGrade\n",
         files=TRANSLATION_MODULE),
    Form("wrapping: a conditional expression on a member of another class",
         NOT_FLAGGED, "from shop.api import ApiGrade\nfrom shop.enums import ShelfGrade\n\n\n"
         "def shelf_grade(grade):\n    return (\"rsync\" if grade == ApiGrade.RSYNC else None), ShelfGrade\n",
         files=TRANSLATION_MODULE),
    Form("iteration: the case of a match on a member of another class",
         NOT_FLAGGED, "from shop.api import ApiGrade\nfrom shop.enums import ShelfGrade\n\n\n"
         "def shelf_grade(grade):\n    match grade:\n        case ApiGrade.RSYNC:\n            return \"rsync\"\n"
         "    return ShelfGrade\n", files=TRANSLATION_MODULE),
    Form("receiver: the value of a dict keyed by a member of another class",
         NOT_FLAGGED, "from shop.api import ApiGrade\nfrom shop.enums import ShelfGrade\n\n\n"
         "def shelf_grade(grade):\n    shelf_grades = {ApiGrade.RSYNC: {\"grade\": \"rsync\"}}\n    return shelf_grades, ShelfGrade\n",
         files=TRANSLATION_MODULE),
    Form("strings: '__all__', a word of the Django protocol", NOT_FLAGGED,
         "def valid_fields(view):\n    fields = view.ordering_fields\n    if fields == \"__all__\":\n"
         "        return view.model_fields()\n    return fields\n", "rest/filters.py",
         {"rest/__init__.py": "", "rest/serializers.py": "ALL_FIELDS = \"__all__\"\n"}),
    Form("strings: an encoding name where the constant's subject is",
         FLAGGED, "def unicode_http_header(value):\n    if isinstance(value, bytes):\n"
         "        return value.decode(\"iso-8859-1\")  # <-\n    return value\n", "rest/compat.py",
         {"rest/__init__.py": "HTTP_HEADER_ENCODING = \"iso-8859-1\"\n"}),
    Form("strings: an encoding name in another subject (a query string)",
         NOT_FLAGGED, "def get(path):\n    query_string = path.split(\"?\")[1].encode()\n"
         "    return query_string.decode(\"iso-8859-1\")\n", "rest/client.py",
         {"rest/__init__.py": "HTTP_HEADER_ENCODING = \"iso-8859-1\"\n"}),
    Form("arguments: a path part equal to an object type constant",
         NOT_FLAGGED, "import os\n\nfrom rules.collection import ORDER_SOURCE_OBJ_TYPE\n\n\n"
         "def filter_path(name):\n    return os.path.join(\"order_filter\", name + \".py\")\n", "rules/engine.py",
         {"rules/__init__.py": "", "rules/collection.py": "ORDER_SOURCE_OBJ_TYPE = \"order_source\"\n"
                                                          "ORDER_SOURCE_FILTER_OBJ_TYPE = \"order_filter\"\n"}),
]
