"""Runs a file with stand-ins for everything it imports and writes down what it did: calls with their arguments, order.

Two files with the same meaning leave the same trace for every answer the outside may give. The answers (is it true, are
they equal, does the call fail, is it None) come from a hash of the question and a seed, so both files get the same ones.
What a value was read from is written with the number of calls made before (order.status@3): a read that moved behind a
call is seen. A callback is run when it is given and once more at the end: a name bound late is seen."""
import ast
import asyncio
import builtins
import contextlib
import functools
import hashlib
import inspect
import itertools
import re
import sys
import types

from rule_forms.source import FUNCTIONS, stored_names

REAL_MODULES = {"typing", "typing_extensions", "__future__", "abc", "enum", "functools", "contextlib", "dataclasses", "collections",
                "operator", "string", "re"}
MAXIMUM_STEPS, MAXIMUM_LINES, ITEMS, ENDLESS = 400, 20000, 3, 40
SEEDS = tuple(range(1, 19))
ONE_FAILS = 7   # from this seed on: the first call fails, then the second and so on; before it one call of nine
EACH_KIND = 8   # so many calls for each kind of error
MAY_BE_NONE = {"first", "last", "get", "one_or_none", "scalar_one_or_none", "scalar", "pop", "find", "match", "search", "fetchone", "getenv"}
ERROR_ENDINGS = ("Error", "Exception", "DoesNotExist", "MultipleObjectsReturned", "Exists", "Http404", "Timeout", "Failed", "Denied", "NotFound")
# the same call with a name before its argument: the trace writes the name
POSITIONS = {"requests.get": ["url", "params"], "requests.post": ["url", "data", "json"], "requests.delete": ["url"],
             "requests.put": ["url", "data"], "requests.request": ["method", "url"], "open": ["file", "mode"],
             "django.shortcuts.render": ["request", "template_name", "context"], "subprocess.run": ["args"], "subprocess.Popen": ["args"],
             "rest_framework.response.Response": ["data", "status"], "urllib.request.urlopen": ["url", "data", "timeout"]}


class Stop(BaseException):
    """Too long: the traces are compared as far as they go."""


class Trace:
    def __init__(self, seed, failures=()):
        self.seed, self.steps, self.errors, self.is_loading, self.is_quiet = seed, [], {}, True, False
        self.calls, self.later, self.failures, self.decorated = 0, [], list(failures), {}

    def note(self, step):
        if self.is_quiet:   # another module is being loaded: when that happens is no part of the meaning
            return
        self.steps.append(step)
        if len(self.steps) >= MAXIMUM_STEPS:
            raise Stop

    def answer(self, question, sides=2):
        return int(hashlib.sha256("{}|{}".format(self.seed, question).encode()).hexdigest()[:8], 16) % sides

    def error(self, name):
        if name not in self.errors:
            real = getattr(builtins, name, None)
            self.errors[name] = real if isinstance(real, type) and issubclass(real, Exception) else type(name, (Exception,), {})
        return self.errors[name]


def is_code_of_file(function):
    code = getattr(function, "__code__", None)
    return code is not None and code.co_filename.startswith("<")


def show(value, depth=0):
    if isinstance(value, Outside):
        read = object.__getattribute__(value, "_read")
        return object.__getattribute__(value, "_path") + ("@{}".format(read) if read else "")
    if isinstance(value, (list, tuple, set, frozenset)):
        items = [show(item) for item in value]
        return "{}({})".format(type(value).__name__, ", ".join(sorted(items) if isinstance(value, (set, frozenset)) else items))
    if isinstance(value, dict):
        return "dict({})".format(", ".join("{}: {}".format(show(key), show(item)) for key, item in value.items()))
    if isinstance(value, type):
        return "<class>"
    if isinstance(value, (str, int, float, bytes, bool, type(None))):
        return repr(value)
    if type(value).__module__ not in ("builtins", "types", "functools") and isinstance(getattr(value, "__dict__", None), dict) and depth < 3:
        return "<{} {}>".format(type(value).__name__, ", ".join("{}={}".format(name, show(item, depth + 1)) for name, item in sorted(vars(value).items())))
    return "<{}>".format(type(value).__name__)


class Meta(type):
    def __getattr__(cls, name):
        if name.startswith("__") or name.startswith("_abc"):
            raise AttributeError(name)
        if name[:1].isupper() and name.endswith(ERROR_ENDINGS):
            return cls._trace.error(name)
        return Outside(cls._trace, cls.__name__ + "." + name)


class Outside:
    """Anything that is not in the file: every use is written down, every answer is another stand-in."""

    def __init__(self, trace, path, read=0):
        object.__setattr__(self, "_trace", trace)
        object.__setattr__(self, "_path", path)
        object.__setattr__(self, "_read", read)
        object.__setattr__(self, "_values", {})

    def _next(self, path, read=0):
        return Outside(self._trace, path if len(path) < 600 else hashlib.sha256(path.encode()).hexdigest(), read)

    def _moment(self):
        """Number of calls so far, for a part of something the function got: a member of a module does not change."""
        path = self._path
        return self._trace.calls if not self._trace.is_loading and (path.startswith(("given ", "self.")) or "(" in path) else 0

    def __mro_entries__(self, bases):
        trace = self._trace

        class Base(metaclass=Meta):
            _trace = trace

            def __init__(self, *args, **kwargs):
                if args or kwargs:
                    trace.note("new {}({})".format(type(self).__name__, ", ".join(
                        [show(item) for item in args] + ["{}={}".format(name, show(item)) for name, item in sorted(kwargs.items())])))

            def __getattr__(self, name):
                if name.startswith("__"):
                    raise AttributeError(name)
                value = Outside(trace, "self." + name)
                object.__setattr__(self, name, value)
                return value

            def __setattr__(self, name, value):
                trace.note("set self.{} = {}".format(name, show(value)))
                object.__setattr__(self, name, value)

            def __init_subclass__(cls, **kwargs):
                pass
        first = next(item for item in bases if isinstance(item, Outside))
        return (Base,) if first is self else ()

    def __getattr__(self, name):
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        if name in self._values:
            return self._values[name]
        if name[:1].isupper() and name.endswith(ERROR_ENDINGS):
            return self._trace.error(name)
        return self._next(self._path + "." + name, self._moment())

    def __setattr__(self, name, value):
        self._trace.note("set {}.{} = {}".format(self._path, name, show(value)))
        self._values[name] = value

    def __delattr__(self, name):
        self._trace.note("del {}.{}".format(self._path, name))

    def __call__(self, *args, **kwargs):
        trace = self._trace
        if len(args) == 1 and not kwargs and isinstance(args[0], (types.FunctionType, type)) and trace.is_loading:
            name = args[0].__name__
            trace.decorated[name] = trace.decorated.get(name, 0) + 1
            trace.note("decorate {} with {} ({})".format(name, self._path, trace.decorated[name]))
            return args[0]
        positions = POSITIONS.get(self._path)
        if positions and len(args) <= len(positions):
            kwargs = dict(zip(positions, args), **kwargs)
            args = ()
        given = [show(item) for item in args] + ["{}={}".format(name, show(item)) for name, item in sorted(kwargs.items())]
        step = "{}({})".format(self._path, ", ".join(given))
        trace.note(step)
        if not trace.is_loading:
            trace.calls += 1
        number = 0 if trace.is_loading else trace.calls
        for item in list(args) + list(kwargs.values()):   # a callback given to the outside may be called there
            if isinstance(item, (types.FunctionType, types.MethodType, functools.partial)):
                run_callback(trace, item)
                if not trace.is_loading:
                    trace.later.append(item)
        name = self._path.rpartition(".")[2]
        if not trace.is_loading:
            kinds = trace.failures + ["ValueError", "RequestException"]
            turn, planned = divmod(trace.seed - ONE_FAILS, EACH_KIND)
            if trace.seed >= ONE_FAILS and planned + 1 == number or trace.seed < ONE_FAILS and trace.answer("fails {} {}".format(number, step), 9) == 0:
                kind = turn if trace.seed >= ONE_FAILS else trace.answer("which {} {}".format(number, step), len(kinds))
                raise trace.error(kinds[kind])("from " + step[:200])
        if not args and not kwargs and name == "count" or name == "len":
            return trace.answer("count " + step, 4)
        if not trace.is_loading and name in MAY_BE_NONE and trace.answer("none {} {}".format(number, step), 3) == 0:
            return None
        return self._next(step, number)

    def __getitem__(self, key):
        self._trace.note("item {}[{}]".format(self._path, show(key)))
        return self._values.get(("item", show(key))) or self._next("{}[{}]".format(self._path, show(key)), self._moment())

    def __setitem__(self, key, value):
        self._trace.note("set {}[{}] = {}".format(self._path, show(key), show(value)))
        self._values[("item", show(key))] = value

    def __delitem__(self, key):
        self._trace.note("del {}[{}]".format(self._path, show(key)))

    def __iter__(self):
        self._trace.note("iterate " + self._path)
        return iter([self._next("{}<{}>".format(self._path, number)) for number in range(ITEMS)])

    def __aiter__(self):
        async def steps():
            for item in self:
                yield item
        return steps()

    def __await__(self):
        self._trace.note("await " + self._path)
        yield from ()   # a generator that ends at once and gives the object
        return self

    def __len__(self):
        return self._trace.answer("len " + self._path, 4)

    def __bool__(self):
        return bool(self._trace.answer("true " + self._path))

    def __int__(self):
        return self._trace.answer("int " + self._path, 9)

    __index__ = __int__

    def __float__(self):
        return float(int(self))

    def __contains__(self, item):
        return bool(self._trace.answer("in {} {}".format(show(item), self._path)))

    def __hash__(self):
        return hash(self._path)

    def __eq__(self, other):
        return self is other or show(self) == show(other) or bool(self._trace.answer("equal " + " ".join(sorted([show(self), show(other)]))))

    def __ne__(self, other):
        return not self == other

    def _less(self, first, second):
        return show(first) != show(second) and not bool(self._trace.answer("equal " + " ".join(sorted([show(first), show(second)])))) \
            and (bool(self._trace.answer("order " + " ".join(sorted([show(first), show(second)])))) == (show(first) < show(second)))

    def __lt__(self, other):
        return self._less(self, other)

    def __gt__(self, other):
        return self._less(other, self)

    def __le__(self, other):
        return not self._less(other, self)

    def __ge__(self, other):
        return not self._less(self, other)

    def __enter__(self):
        self._trace.note("enter " + self._path)
        return self._next(self._path + ".entered")

    def __exit__(self, kind, value, traceback):
        self._trace.note("exit {} {}".format(self._path, kind.__name__ if kind else ""))
        return False

    async def __aenter__(self):
        return self.__enter__()

    async def __aexit__(self, *given):
        return self.__exit__(*given)

    def __str__(self):
        return "<{}>".format(show(self))

    __repr__ = __str__

    def __format__(self, spec):
        return "<{}{}>".format(show(self), ":" + spec if spec else "")

    def __fspath__(self):
        return self._path


def operator_method(sign, is_reflected=False):
    def method(self, other):
        sides = (show(other), show(self)) if is_reflected else (show(self), show(other))
        return self._next("({} {} {})".format(sides[0], sign, sides[1]))
    return method


for _name, _sign in {"add": "+", "sub": "-", "mul": "*", "truediv": "/", "floordiv": "//", "mod": "%", "or": "|", "and": "&", "xor": "^",
                     "pow": "**", "matmul": "@", "lshift": "<<", "rshift": ">>"}.items():
    setattr(Outside, "__{}__".format(_name), operator_method(_sign))
    setattr(Outside, "__r{}__".format(_name), operator_method(_sign, True))
for _name in ("invert", "neg", "pos"):
    setattr(Outside, "__{}__".format(_name), lambda self, name=_name: self._next("{}({})".format(name, show(self))))


def run_callback(trace, function):
    """The function with as many stand-ins as it has parameters without a default."""
    try:
        wanted = [item for item in inspect.signature(function).parameters.values()
                  if item.default is item.empty and item.kind in (item.POSITIONAL_ONLY, item.POSITIONAL_OR_KEYWORD)]
    except (TypeError, ValueError):
        wanted = []
    finish(trace, function(*[Outside(trace, "handed on {}".format(number)) for number, _ in enumerate(wanted)]))


def bounded_itertools(trace):
    """itertools with an end: list(count()) must not fill the memory."""
    module = types.ModuleType("itertools")
    module.__dict__.update({name: value for name, value in vars(itertools).items() if not name.startswith("__")})

    def endless(function):
        def limited(*args, **kwargs):
            for number, item in enumerate(function(*args, **kwargs)):
                if number >= ENDLESS:
                    raise Stop
                yield item
        return limited
    for name in ("count", "cycle", "repeat"):
        setattr(module, name, endless(getattr(itertools, name)))
    return module


def loader(trace, files, others):
    """An import function: modules of the files are loaded, a few real ones stay, the rest are stand-ins.
    others: files the change did not touch, their loading is not written down."""
    loaded = {"itertools": bounded_itertools(trace)}

    def path_of(name):
        for path in (name.replace(".", "/") + ".py", name.replace(".", "/") + "/__init__.py"):
            if path in files:
                return path
        return None

    def load(name):
        if name in loaded:
            return loaded[name]
        path = path_of(name)
        if path is None:
            if any(item.startswith(name.replace(".", "/") + "/") for item in files):
                loaded[name] = types.ModuleType(name)
            else:
                loaded[name] = Outside(trace, name)
            return loaded[name]
        module = types.ModuleType(name)
        module.__package__ = name if path.endswith("__init__.py") else name.rpartition(".")[0]
        module.__file__ = path
        loaded[name] = module
        state = trace.is_loading, trace.is_quiet
        trace.is_loading, trace.is_quiet = True, path in others
        try:
            run(module, files[path])
        finally:
            trace.is_loading, trace.is_quiet = state
        return module

    def is_kind(value, kinds):
        """isinstance() with a stand-in on one of the sides: an answer of the seed."""
        items = kinds if isinstance(kinds, tuple) else (kinds,)
        if isinstance(value, Outside) or any(isinstance(item, Outside) for item in items):
            return bool(trace.answer("is {} {}".format(show(value), [getattr(item, "__name__", show(item)) for item in items])))
        return isinstance(value, kinds)

    def run(module, source):
        module.__dict__["__builtins__"] = dict(vars(builtins), __import__=take, open=Outside(trace, "open"),
                                              breakpoint=Outside(trace, "breakpoint"), isinstance=is_kind,
                                               print=Outside(trace, "print"), input=Outside(trace, "input"))
        exec(compile(source, "<{}>".format(module.__name__), "exec", dont_inherit=True), module.__dict__)

    def take(name, scope=None, local=None, names=(), level=0):
        if name.split(".")[0] in REAL_MODULES and not level:
            return __import__(name, scope, local, names, level)
        if level:
            package = (scope or {}).get("__package__", "").split(".")
            package = package[:len(package) - level + 1]
            name = ".".join([part for part in package if part] + ([name] if name else []))
        if not names:
            for number in range(1, name.count(".") + 2):
                part = ".".join(name.split(".")[:number])
                module = load(part)
                if number > 1 and isinstance(loaded[part.rpartition(".")[0]], types.ModuleType):
                    setattr(loaded[part.rpartition(".")[0]], part.rpartition(".")[2], module)
            return load(name.split(".")[0])
        module = load(name)
        if isinstance(module, types.ModuleType):
            for item in names:
                if item != "*" and not hasattr(module, item):
                    setattr(module, item, load(name + "." + item))
        return module
    return load, run, take


def entries(tree):
    """[(owner classes with dots or "", function name)] of the functions of a file, before any transformation."""
    found = []

    def walk(items, owner):
        for item in items:
            if isinstance(item, FUNCTIONS):
                if (owner, item.name) not in found:
                    found.append((owner, item.name))
            elif isinstance(item, ast.ClassDef):
                walk(item.body, (owner + "." if owner else "") + item.name)
            elif isinstance(item, (ast.If, ast.Try)):
                walk(item.body + item.orelse + [part for handler in getattr(item, "handlers", []) for part in handler.body], owner)
    walk(tree.body, "")
    return found


def finish(trace, value, depth=0):
    """Runs what a function gives back to its end: a coroutine, a generator, a context manager, a function made inside."""
    if asyncio.iscoroutine(value):
        try:
            while True:
                value.send(None)
        except StopIteration as end:
            return end.value
    if isinstance(value, types.GeneratorType):
        return list(itertools.islice(value, ENDLESS))
    if isinstance(value, contextlib._GeneratorContextManager):
        with value as given:
            trace.note("inside with " + show(given))
        return "a context"
    if hasattr(value, "__anext__") and not isinstance(value, Outside):
        async def collect():
            return [item async for item in value]
        return finish(trace, collect())
    if depth == 0 and isinstance(value, types.FunctionType) and is_code_of_file(value):
        trace.note("the function made inside")
        run_callback(trace, value)
    return value


def globals_of(module, names):
    return ["{} = {}".format(name, show(vars(module).get(name))) for name in names
            if not isinstance(vars(module).get(name), (types.FunctionType, type, types.ModuleType, Outside, functools._lru_cache_wrapper))]


def loading_steps(module, steps, names, classes):
    """What loading a file did, its values and the attributes of its classes, wherever a base class holds them."""
    found = sorted(steps) + globals_of(module, names)
    for path, members in classes:
        place = module
        for part in path.split("."):
            place = getattr(place, part)
        bases = {show(base) for item in getattr(place, "__mro__", ()) for base in vars(item).get("__orig_bases__", ()) if isinstance(base, Outside)}
        found.append("{} is made of {}".format(path, sorted(bases)))
        for name in members:
            value = inspect.getattr_static(place, name, "nothing") if isinstance(place, type) else getattr(place, name)
            kind = "function" if isinstance(value, (types.FunctionType, staticmethod, classmethod, property)) else show(value)
            found.append("{}.{} is {}".format(path, name, kind))
    return found


def members_of(tree):
    """[(class with dots, names its body binds)] and the names of the module, before any transformation."""
    classes = []

    def walk(items, owner):
        for item in items:
            if isinstance(item, ast.ClassDef):
                path = (owner + "." if owner else "") + item.name
                names = stored_names([node for part in item.body for node in ([part] if isinstance(part, FUNCTIONS + (ast.ClassDef,)) else ast.walk(part))])
                classes.append((path, sorted(name for name in names if not name.startswith("__"))))
                walk(item.body, path)
    walk(tree.body, "")
    names = stored_names([node for part in tree.body if not isinstance(part, FUNCTIONS + (ast.ClassDef, ast.Import, ast.ImportFrom))
                          for node in ast.walk(part)])
    names |= {name for node in ast.walk(tree) if isinstance(node, ast.Global) for name in node.names}
    return classes, sorted(names)


def call(trace, module, owner, name):
    """Calls one function of the file with stand-ins and writes down what it gives back."""
    place = module
    for part in owner.split(".") if owner else []:
        place = getattr(place, part)
    if name.startswith("__") and not name.endswith("__") and owner:
        name = "_{}{}".format(owner.split(".")[-1].lstrip("_"), name)
    target = getattr(place, name)
    if owner and isinstance(place, type):
        kind = next((vars(item)[name] for item in place.__mro__ if name in vars(item)), None)
        instance = place.__new__(place)
        if isinstance(kind, (property, functools.cached_property)):
            trace.steps.append("result " + show(finish(trace, getattr(instance, name))))
            return
        target = getattr(instance, name) if hasattr(kind, "__get__") else kind
    inner = inspect.unwrap(target)
    code = getattr(getattr(inner, "__func__", inner), "__code__", None)
    if code is None or not is_code_of_file(getattr(inner, "__func__", inner)):
        trace.steps.append("no function")
        return
    names = list(code.co_varnames[:code.co_argcount + code.co_kwonlyargcount])
    is_bound = hasattr(target, "__self__") and not isinstance(target, functools._lru_cache_wrapper) \
        or inner is not target and owner and names[:1] in (["self"], ["cls"])
    count = code.co_argcount - (1 if is_bound else 0)
    names = names[1:] if is_bound else names
    args = [Outside(trace, "given " + item) for item in names[:count]]
    kwargs = {item: Outside(trace, "given " + item) for item in names[count:]}
    if code.co_flags & inspect.CO_VARKEYWORDS:   # kwargs["pk"]: the texts of the function that could be such a key
        kwargs.update({item: Outside(trace, "given " + item) for item in code.co_consts
                       if isinstance(item, str) and item.isidentifier() and item not in names and len(item) < 30})
    trace.steps.append("defaults {} {}".format(show(inner.__defaults__), show(inner.__kwdefaults__)))
    trace.steps.append("result " + show(finish(trace, target(*args, **kwargs))))


def traces(files, path, functions, seed, known, failures, others):
    """{(owner, name) or None for loading: steps}."""
    result = {}
    for wanted in [None] + functions:
        trace = Trace(seed, failures)
        load, _, _ = loader(trace, files, others)
        lines = [0]

        def count(frame, event, argument):
            if not frame.f_code.co_filename.startswith("<"):
                return None
            lines[0] += 1
            if lines[0] > MAXIMUM_LINES:
                raise Stop
            return count

        sys.settrace(count)
        try:
            module = load(path[:-3].replace("/", ".") if not path.endswith("/__init__.py") else path[:-12].replace("/", "."))
            loading, trace.steps, trace.is_loading = trace.steps, [], False
            if wanted is None:
                trace.steps = loading_steps(module, loading, known[1], known[0])
            else:
                try:
                    call(trace, module, *wanted)
                finally:
                    trace.steps += globals_of(module, known[1])
                    for function in trace.later[:5]:
                        trace.steps.append("later")
                        run_callback(trace, function)
        except Stop:
            trace.steps.append("stop")
        except (Exception, SystemExit) as error:
            has_text = type(error).__name__ not in ("TypeError", "NameError", "AttributeError", "UnboundLocalError")
            trace.steps.append("raise {} {}{}".format(type(error).__name__, str(error)[:300] if has_text else "", " from " + type(
                error.__cause__).__name__ if error.__cause__ else " from None" if error.__suppress_context__ else ""))
        finally:
            sys.settrace(None)
        result[wanted] = trace.steps
    return result


def failures_of(source):
    """Names of the errors the file catches: the outside raises these as well."""
    names = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ExceptHandler) and node.type is not None:
            for item in node.type.elts if isinstance(node.type, ast.Tuple) else [node.type]:
                name = ast.unparse(item).split(".")[-1]
                if re.fullmatch(r"\w+", name) and name not in names and name not in ("BaseException", "SystemExit", "KeyboardInterrupt", "GeneratorExit"):
                    names.append(name)
    return names


def difference(before, after, path, functions=None, seeds=SEEDS):
    """"" when the changed files do the same as the files before, else a line that says where they part."""
    tree = ast.parse(before[path])
    functions = entries(tree) if functions is None else functions
    known, failures, others = members_of(tree), failures_of(before[path]), set(before) - {path}
    most = EACH_KIND
    for seed in seeds:
        if seed >= ONE_FAILS and (seed - ONE_FAILS) % EACH_KIND >= most:   # no function makes so many calls
            continue
        first, second = (
            traces(files, path, functions, seed, known, failures, others) for files in (before, after))
        if seed < ONE_FAILS:
            most = max([0 if seed == 1 else most] + [sum("(" in step for step in steps) for steps in first.values()])
        for name in first:
            one, two = first[name], second[name]
            if one[-1:] == ["stop"] or two[-1:] == ["stop"]:
                size = min(len(one), len(two)) - 1
                one, two = one[:size], two[:size]
            if one != two:
                place = next((number for number, (left, right) in enumerate(zip(one, two)) if left != right), min(len(one), len(two)))
                return "{} seed {} step {}: {!r} | {!r}".format(name, seed, place, one[place:place + 1], two[place:place + 1])[:700]
    return ""
