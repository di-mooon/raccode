"""Forms of OPTION_NEVER_PASSED sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is
flagged). Form(rule_id, "axis: variant", FLAGGED or NOT_FLAGGED, code of the new file, its path)."""
from collections import namedtuple

from rc_shop import SERVICES, VIEWS, branch

WITH_NOTE = SERVICES.replace("amount):", "amount, note=None):").replace("order.charge(amount)", "order.charge(amount)\n    order.write(note or amount)")

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("app/utils.py",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

def stands_in(name, option, mark=""):
    """A function with the first words of shutil.copytree in a module that imports shutil."""
    return """import shutil

import requests


def {0}(src, dst,
        {1}=False):{2}
    if {1}:
        return None
    return shutil.move(src, dst)


{0}("a", "b")
""".format(name, option, mark)


FORMS = [
    Form("OPTION_NEVER_PASSED/switch-branch", "naming: a False switch no call passes", FLAGGED, '''def strip_none(data, omit_none=False):  # <-
    if omit_none:
        return {key: value for key, value in data.items() if value is not None}
    return data


CLEAN = strip_none({})
'''),
    Form("OPTION_NEVER_PASSED/switch-parameter", "naming: one of two functions with the same option", FLAGGED, '''def install_tool(name, home=None):  # <-
    if home:
        return home + name
    return name


def remove_tool(name, home=None):
    return (name, home)


NAME = install_tool("x"), remove_tool("x", home="y")
'''),
    Form("OPTION_NEVER_PASSED/switch-branch", "naming: a function about something else has an option of that name", FLAGGED, '''def install_tool(name, home=None):  # <-
    if home:
        return home + name
    return name


def find_user(name, home=None):
    return (name, home)


NAME = install_tool("x"), find_user("x", home="y")
'''),
    Form("OPTION_NEVER_PASSED/switch-parameter", "strings: a function copied from a library", FLAGGED, '''# Copied from https://example.org/tools/data.py
def strip_none(data, omit_none=False):  # <-
    if omit_none:
        return {key: value for key, value in data.items() if value is not None}
    return data


VALUE = strip_none({})
'''),
    Form("OPTION_NEVER_PASSED/switch-branch", "arguments: a None default read in a conditional expression", FLAGGED, '''def mdev_name(uuid,
              parent=None):  # <-
    return "mdev_" + uuid if parent is None else parent + uuid


NAME = mdev_name("x")
'''),
    Form("OPTION_NEVER_PASSED/switch-branch", "receiver: a method switch, calls through self", FLAGGED, '''class Details:
    def _get_text(self, name,
                  strip=True):  # <-
        if strip:
            return name.strip()
        return name

    def show(self):
        return self._get_text("x")
'''),
    Form("OPTION_NEVER_PASSED/switch-parameter", "binding: a number that equals True (min_length=1) is a boundary", NOT_FLAGGED, '''def validate_name(name, min_length=1, max_length=15):
    if not (min_length <= len(name) <= max_length):
        raise ValueError(name)


validate_name("x")
'''),
    Form("OPTION_NEVER_PASSED/switch-parameter", "iteration: a call passes it in a loop", NOT_FLAGGED, '''def strip_none(data, omit_none=False):
    if omit_none:
        return {key: value for key, value in data.items() if value is not None}
    return data


CLEAN = [strip_none(item, omit_none=True) for item in ITEMS]
'''),
    Form("OPTION_NEVER_PASSED/switch-parameter", "strings: a sample script shows the other value of an API", NOT_FLAGGED, '''def create_profile(spec, dvpg_moref=None):
    if dvpg_moref:
        return spec + dvpg_moref
    return spec


PROFILE = create_profile("spec")
''', path="vsan-samples/ConfigureHciSample.py"),
    Form("OPTION_NEVER_PASSED/switch-parameter", "wrapping: a route the framework calls with its options", NOT_FLAGGED, '''@router.get("/items", response_model=None)
def list_items(include_hidden=False):
    if include_hidden:
        return ALL
    return VISIBLE


ITEMS = list_items()
'''),
    Form("OPTION_NEVER_PASSED/switch-branch", "async: an async function switch", FLAGGED, '''async def send_ephemeral(channel, text,
                         thread_ts=None):  # <-
    if thread_ts:
        return (channel, text, thread_ts)
    return (channel, text)


async def notify():
    return await send_ephemeral("c", "t")
'''),
    Form("OPTION_NEVER_PASSED/switch-branch", "py2: a keyword-only switch", FLAGGED, '''def set_permissions(directory, *,
                    force_create=False):  # <-
    if force_create:
        return directory
    return None


DONE = set_permissions("d")
'''),
    Form("OPTION_NEVER_PASSED/switch-parameter", "naming: a switch that decides together with something else", FLAGGED, '''def strip_none(data, omit_none=False):  # <-
    if omit_none != bool(data):
        return {key: value for key, value in data.items() if value is not None}
    return data


CLEAN = strip_none({})
'''),
    Form("OPTION_NEVER_PASSED/switch-branch", "arguments: the condition also needs the other values", NOT_FLAGGED, '''def strip_none(data, omit_none=False):
    if omit_none or not data:
        return {}
    return data


CLEAN = strip_none({}, omit_none=True)
'''),
    Form("OPTION_NEVER_PASSED/switch-branch", "binding: the function gives the name another value first", NOT_FLAGGED, '''def stamp(row, now=None):
    now = now or clock()
    if now is None:
        return row
    return dict(row, at=now)


ROW = stamp({})
'''),
    Form("OPTION_NEVER_PASSED/switch-branch", "receiver: another module calls it through the package and passes the option", NOT_FLAGGED, '''def create_account(email, middle_name=None):
    if middle_name:
        return email, middle_name
    return email


ACCOUNT = create_account("a@b.c")
OTHER = users.create_account("a@b.c", middle_name="B")
'''),
    Form("OPTION_NEVER_PASSED/switch-branch", "iteration: a call passes it in a loop", NOT_FLAGGED, '''def strip_none(data, omit_none=False):
    if omit_none:
        return {}
    return data


CLEAN = [strip_none(item, omit_none=True) for item in ITEMS]
'''),
    Form("OPTION_NEVER_PASSED/switch-branch", "wrapping: a method the protocol of files names", NOT_FLAGGED, '''class Stored:
    def seek(self, position, from_end=False):
        if from_end:
            position = self.size + position
        self.position = position


Stored().seek(3)
'''),
    Form("OPTION_NEVER_PASSED/switch-branch", "strings: a helper for the tests of other projects", NOT_FLAGGED, '''def mock_node(name, display_name=None):
    if display_name is None:
        display_name = name
    return name, display_name


NODE = mock_node("a")
''', "app/testing/nodes.py"),
    Form("OPTION_NEVER_PASSED/switch-branch", "receiver: only a test calls it", NOT_FLAGGED, {
        "app/strip.py": "def strip_none(data, omit_none=False):\n    if omit_none:\n        return {}\n    return data\n\n\nHANDLERS = {\"strip\": strip_none}\n",
        "tests/test_strip.py": "from app.strip import strip_none\n\n\ndef test_strip():\n    assert strip_none({}) == {}\n"}),
    Form("OPTION_NEVER_PASSED/switch-branch", "wrapping: a migration passes it", NOT_FLAGGED, {
        "app/strip.py": "def strip_none(data, omit_none=False):\n    if omit_none:\n        return {}\n    return data\n\n\nCLEAN = strip_none({})\n",
        "app/migrations/0002_strip.py": "from app.strip import strip_none\n\n\ndef forwards(apps, schema_editor):\n    strip_none({}, omit_none=True)\n"}),
    Form("OPTION_NEVER_PASSED/switch-branch", "receiver: it stands in for a function of the standard library", NOT_FLAGGED, stands_in("copytree", "symlinks")),
    Form("OPTION_NEVER_PASSED/switch-branch", "receiver: a name of the library, an option of its own", FLAGGED, stands_in("copytree", "quiet", "  # <-")),
    Form("OPTION_NEVER_PASSED/switch-branch", "receiver: put over a function of a library", NOT_FLAGGED, stands_in("fetch", "quiet") + "requests.get = fetch\n"),
    Form("OPTION_NEVER_PASSED/off-value-parameter", "naming: a 0 offset no call passes", FLAGGED, '''def normalize_ordering(items,
                       add_offset=0):  # <-
    return [index + add_offset for index, _ in enumerate(items)]


ORDER = normalize_ordering([])
'''),
    Form("OPTION_NEVER_PASSED/off-value-parameter", "strings: an empty text default", FLAGGED, '''def prepare_intervals(intervals,
                      parent_label=""):  # <-
    return [parent_label + item for item in intervals]


PREPARED = prepare_intervals([])
'''),
    Form("OPTION_NEVER_PASSED/off-value-branch", "naming: a 0 limit a condition reads", FLAGGED, '''def humanize(value,
             minimum=0):  # <-
    if minimum and value < minimum:
        return "less than {}".format(minimum)
    return str(value)


TEXT = humanize(5)
'''),
    Form("OPTION_NEVER_PASSED/off-value-branch", "strings: an empty agent a conditional expression reads", FLAGGED, '''def request_headers(token,
                    user_agent=""):  # <-
    headers = {"Authorization": token}
    return dict(headers, **{"User-Agent": user_agent}) if user_agent else headers


HEADERS = request_headers("t")
'''),
    Form("OPTION_NEVER_PASSED/off-value-branch", "naming: a 0 that is none of the values the condition names", FLAGGED, '''def prefixes_of(rows,
                family=0):  # <-
    if family in (4, 6):
        return [row for row in rows if row["family"] == family]
    return rows


PREFIXES = prefixes_of([])
'''),
    Form("OPTION_NEVER_PASSED/off-value-branch", "naming: a depth of 0 never over the maximum", FLAGGED, '''MAXIMUM_DEPTH = 3


def read_archive(archive,
                 depth=0):  # <-
    if depth > MAXIMUM_DEPTH:
        raise ValueError("nested too deep")
    return archive.read()


CONTENT = read_archive(open("a.zip"))
'''),
    Form("OPTION_NEVER_PASSED/off-value-branch", "arguments: a bound compared with the value of the call", NOT_FLAGGED, '''def clamp(value, minimum=0):
    if value < minimum:
        return minimum
    return value


SIZE = clamp(5)
'''),
    Form("OPTION_NEVER_PASSED/off-value-branch", "arguments: one call passes the limit by position", NOT_FLAGGED, '''def humanize(value, minimum=0):
    if minimum and value < minimum:
        return "less than {}".format(minimum)
    return str(value)


TEXT = humanize(5) + humanize(5, 10)
'''),
    Form("OPTION_NEVER_PASSED/off-value-branch", "binding: the parameter is only handed on", NOT_FLAGGED, '''def send(text, title=""):
    return deliver(text, title=title)


def deliver(text, title):
    return title, text


SENT = send("hello")
'''),
    Form("OPTION_NEVER_PASSED/off-value-parameter", "arguments: a value like batch_size=500", NOT_FLAGGED, '''def chunks(items, batch_size=500):
    return [items[start:start + batch_size] for start in range(0, len(items), batch_size)]


PARTS = chunks([])
'''),
    Form("OPTION_NEVER_PASSED/switch-parameter", "receiver: an argument of a GraphQL resolver", NOT_FLAGGED, '''class ProductMedia:
    @staticmethod
    def resolve_url(root, info, *, size=None):
        if size:
            return root.url + "?size=%d" % size
        return root.url


URL = ProductMedia.resolve_url(None, None)
'''),
    Form("OPTION_NEVER_PASSED/kwargs-option", "strings: an option named in a module constant tuple of passed options", NOT_FLAGGED, '''LIST_KWARGS = ("allow_empty", "min_length")


class ListSerializer:
    def __init__(self, **kwargs):
        self.min_length = kwargs.pop("min_length", None)


def many_init(kwargs):
    return {key: value for key, value in kwargs.items() if key in LIST_KWARGS}


SERIALIZER = ListSerializer()
'''),
    Form("OPTION_NEVER_PASSED/kwargs-option", "binding: a key of the dict an earlier pipeline step returns", NOT_FLAGGED, '''def clean_username(strategy, details, **kwargs):
    return {"clean_username": details["username"].strip()}


def create_user_with_form(strategy, details, **kwargs):
    return {"username": kwargs.get("clean_username"), "email": details.get("email")}


USER = create_user_with_form(None, {})
'''),
    Form("OPTION_NEVER_PASSED/kwargs-option", "wrapping: only a default set before kwargs go to the parent", NOT_FLAGGED, '''class ExtendedURLField(CharField):
    def __init__(self, *args, **kwargs):
        kwargs["max_length"] = kwargs.get("max_length", 200)
        CharField.__init__(self, *args, **kwargs)


FIELD = ExtendedURLField()
'''),
    Form("OPTION_NEVER_PASSED/kwargs-option", "strings: the option text in a plain list, not where options are kept", FLAGGED, '''class Capacity:
    def __init__(self, **kwargs):
        self.fields = kwargs.get("task_fields")  # <-


LABELS = ["task_fields"]
CAPACITY = Capacity()
'''),
    Form("OPTION_NEVER_PASSED/kwargs-option", "naming: kwargs.get of an option no call passes", FLAGGED, '''class Capacity:
    def __init__(self, **kwargs):
        self.fields = kwargs.get("task_fields")  # <-


CAPACITY = Capacity()
'''),
    Form("OPTION_NEVER_PASSED/kwargs-option", "binding: an option left for super().__init__(**kwargs)", NOT_FLAGGED, '''class LimitedField(Field):
    def __init__(self, **kwargs):
        self.has_validators = kwargs.get("validators")
        super().__init__(**kwargs)


FIELD = LimitedField()
'''),
    Form("OPTION_NEVER_PASSED/kwargs-option", "arguments: kwargs.pop with a default, passed by one call", NOT_FLAGGED, '''class Capacity:
    def __init__(self, **kwargs):
        self.fields = kwargs.pop("task_fields", None)


CAPACITY = Capacity(task_fields=["a"])
'''),
    # every-caller-known: the shop of ci/unit/rc_shop.py
    Form("OPTION_NEVER_PASSED/every-caller-known", "arguments: the only caller lets the default", FLAGGED, branch({
        "shop/services.py": WITH_NOTE.replace("note=None):", "note=None):  # <-")})),
    Form("OPTION_NEVER_PASSED/every-caller-known", "wrapping: the function only hands it on, no code waits for it", NOT_FLAGGED, branch({
        "shop/services.py": WITH_NOTE.replace("note or amount", "note")})),
    Form("OPTION_NEVER_PASSED/every-caller-known", "naming: a neighbour has the same option", NOT_FLAGGED, branch({
        "shop/services.py": WITH_NOTE + "\n\ndef give_back(order, note=None):\n    order.write(note)\n"})),
    Form("OPTION_NEVER_PASSED/every-caller-known", "naming: a row of functions with the same option", NOT_FLAGGED, branch({
        "shop/services.py": WITH_NOTE + "".join("\n\ndef {}_total(order, note=None):\n    return note or order.{}\n".format(one, one) for one in ("tax", "net", "gross", "last"))})),
    Form("OPTION_NEVER_PASSED/every-caller-known", "arguments: the caller passes it", NOT_FLAGGED, branch({
        "shop/services.py": WITH_NOTE, "shop/views.py": VIEWS.replace("old_total(order))", "old_total(order), pk)")})),
    Form("OPTION_NEVER_PASSED/every-caller-known", "arguments: a caller gives stars", NOT_FLAGGED, branch({
        "shop/services.py": WITH_NOTE, "shop/more.py": "from shop.services import charge\n\n\ndef more(order, **words):\n    charge(order, 1, **words)\n"})),
    Form("OPTION_NEVER_PASSED/every-caller-known", "strings: the function is called by its name", NOT_FLAGGED, branch({
        "shop/services.py": WITH_NOTE, "shop/steps.py": "STEPS = [\"charge\"]\n"})),
    Form("OPTION_NEVER_PASSED/every-caller-known", "wrapping: a decorator can call it with more", NOT_FLAGGED, branch({
        "shop/services.py": WITH_NOTE.replace("def charge(", "@task\ndef charge(").replace("\n\n\n", "\n\nfrom shop.queue import task\n\n\n", 1)})),
    Form("OPTION_NEVER_PASSED/script-prop", "js: a prop with a default, two places show the component without it", FLAGGED, '''export function Hero({
  title,
  centered = false,  // <-
}) {
  return <h1 className={centered ? 'middle' : ''}>{title}</h1>;
}

export const First = () => <Hero title="a" />;
export const Second = () => <Hero title="b" />;
''', "src/Hero.jsx"),
    Form("OPTION_NEVER_PASSED/script-prop", "receiver: the component is given away or shown with a spread", NOT_FLAGGED, '''export function Hero({ title, centered = false }) {
  return <h1 className={centered ? 'middle' : ''}>{title}</h1>;
}

export const First = (props) => <Hero title="a" {...props} />;
export const Second = () => <Hero title="b" />;
''', "src/Hero.jsx"),
    Form("OPTION_NEVER_PASSED/script-prop", "wrapping: a dressed element that hands on the rest", NOT_FLAGGED, '''export function Popover({ offset = 4, ...props }) {
  return <Base offset={offset} {...props} />;
}

export const First = () => <Popover title="a" />;
export const Second = () => <Popover title="b" />;
''', "src/Popover.jsx"),
    Form("OPTION_NEVER_PASSED/script-argument", "js: an argument with a default no call has", FLAGGED, '''export function contrast(color, inverted = false) {  // <-
  return inverted ? 1 - color.light : color.light;
}

export const LIGHT = contrast({ light: 1 });
export const DARK = contrast({ light: 0 });
''', "src/color.ts"),
    Form("OPTION_NEVER_PASSED/script-argument", "strings: a named setting with a default", NOT_FLAGGED, '''export function contrast(color, ratio = 5) {
  return color.light * ratio;
}

export const LIGHT = contrast({ light: 1 });
export const DARK = contrast({ light: 0 });
''', "src/color.ts"),
    Form("OPTION_NEVER_PASSED/script-argument", "receiver: map() calls the function with what it likes", NOT_FLAGGED, '''export function contrast(color, inverted = false) {
  return inverted ? 1 - color.light : color.light;
}

export const LIGHT = contrast({ light: 1 });
export const DARK = contrast({ light: 0 });
export const ALL = (colors) => colors.map(contrast);
''', "src/color.ts"),
]

AXES = {
    "OPTION_NEVER_PASSED/script-prop": {
        "naming": "n/a: every caller is found the same way (the forms of js and receiver)",
        "arguments": "n/a: every caller is found the same way (the forms of js and receiver)",
        "iteration": "n/a: every caller is found the same way (the forms of js and receiver)",
        "binding": "n/a: every caller is found the same way (the forms of js and receiver)",
        "strings": "n/a: every caller is found the same way (the forms of js and receiver)",
        "async": "n/a: every caller is found the same way (the forms of js and receiver)",
        "py2": "n/a: a rule for JavaScript and TypeScript",
    },
    "OPTION_NEVER_PASSED/script-argument": {
        "naming": "n/a: every caller is found the same way (the forms of js and receiver)",
        "arguments": "n/a: every caller is found the same way (the forms of js and receiver)",
        "iteration": "n/a: every caller is found the same way (the forms of js and receiver)",
        "binding": "n/a: every caller is found the same way (the forms of js and receiver)",
        "wrapping": "n/a: every caller is found the same way (the forms of js and receiver)",
        "async": "n/a: every caller is found the same way (the forms of js and receiver)",
        "py2": "n/a: a rule for JavaScript and TypeScript",
    },
    "OPTION_NEVER_PASSED/every-caller-known": {
        "naming": "n/a: the calls are resolved, an import under another name too",
        "receiver": "n/a: a method whose receiver is not known at one call is never proven",
        "iteration": "n/a: map() gives the function away, that is the form of strings",
        "binding": "n/a: the arguments are bound to the parameters by place and by name",
        "async": "n/a: an awaited call binds its arguments like any other",
        "py2": "n/a: a file that does not parse under Python 3 is not checked", "js": "n/a: Python files only"},
    "OPTION_NEVER_PASSED/switch-branch": {
        "js": "n/a: Python parameters only",
    },
    "OPTION_NEVER_PASSED/switch-parameter": {
        "receiver": "n/a: the callers are found the same way as switch-branch",
        "arguments": "n/a: the callers are found the same way as switch-branch",
        "async": "n/a: async def is the same definition (switch-branch async form)",
        "py2": "n/a: keyword-only parameters are the forms of switch-branch",
        "js": "n/a: Python parameters only",
    },
    "OPTION_NEVER_PASSED/off-value-parameter": {
        "receiver": "n/a: the callers are found the same way as switch-parameter",
        "iteration": "n/a: the callers are found the same way as switch-parameter",
        "binding": "n/a: the callers are found the same way as switch-parameter",
        "wrapping": "n/a: the decorator exemptions are those of switch-parameter",
        "async": "n/a: async def is the same definition (switch-parameter async form)",
        "py2": "n/a: keyword-only parameters are the forms of switch-parameter",
        "js": "n/a: Python parameters only",
    },
    "OPTION_NEVER_PASSED/off-value-branch": {
        "receiver": "n/a: the callers are found the same way as switch-parameter",
        "iteration": "n/a: the callers are found the same way as switch-parameter",
        "wrapping": "n/a: the decorator exemptions are those of switch-parameter",
        "async": "n/a: async def is the same definition (switch-parameter async form)",
        "py2": "n/a: keyword-only parameters are the forms of switch-parameter",
        "js": "n/a: Python parameters only",
    },
    "OPTION_NEVER_PASSED/kwargs-option": {
        "receiver": "n/a: the class is created by its name, no receiver",
        "iteration": "n/a: the calls are found the same way as switch-parameter",
        "async": "n/a: __init__ is not async",
        "py2": "n/a: a file that does not parse under Python 3 is not checked",
        "js": "n/a: Python parameters only",
    },
}
