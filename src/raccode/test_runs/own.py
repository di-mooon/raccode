"""What the guard calls while a test runs belongs to the guard alone. A test may put a stand-in for any function of Python (os.path.isdir, builtins.any,
json.dumps, os.getcwd), and the guard would believe it: a file outside would count as a folder, a refusal would not be told.

So the files of the guard get modules of their own: those written in Python run a second time, with their own functions and names of Python in them, for
one function there calls others by their names; of the rest a copy of the names is enough. The modules the tests see stay the same objects.
Standard library only and Python 3.7, as inside.py, which loads this file by its path before anything of the project."""
import builtins
import copyreg
import importlib.machinery
import importlib.util
import sys
import types

BUILTINS = dict(vars(builtins))
AGAIN = ("os", "posixpath", "ntpath", "genericpath", "stat", "json", "re", "sre_compile", "sre_parse", "sre_constants", "enum", "types", "urllib", "ipaddress",
         "sysconfig")   # and what is in them
NAMES = ("sys", "time", "functools", "threading", "_thread", "hashlib", "contextvars", "zlib", "_socket", "fcntl", "errno", "math", "warnings", "_sre", "_stat", "_json", "_locale", "_signal",
         "posix", "nt")
AT_START = "the guard calls it before the tests run"
SHARED = {   # what stays one module with the tests. A test in ci looks for every module the guard reaches and wants it here, with the reason, or above
    "builtins": "BUILTINS is a copy", "collections": "the kinds of tuple made of it run on their own", "_collections_abc": "of its classes only the dictionary of os.environ is used",
    "abc": "the guard asks isinstance only about plain types", "codecs": "names of encodings are looked up in C", "copyreg": "only pickle asks it",
    "gc": AT_START, "contextlib": AT_START, "keyword": AT_START, "operator": AT_START, "reprlib": AT_START, "importlib": "the tests load nothing for the guard; a finder that fails, fails the import",
    "_frozen_importlib": "as importlib", "_frozen_importlib_external": "as importlib", "typing": "one kind of type made in C", "ctypes": AT_START, "platform": AT_START,
    "struct": AT_START, "_struct": AT_START, "tempfile": AT_START, "multiprocessing": AT_START}

for _name in (*NAMES, "collections", "contextlib"):   # now, as the tests will have them: what is loaded for the first time among the modules of the guard is loaded twice
    try:
        importlib.import_module(_name)
    except ImportError:   # another system
        pass


class Loader:
    """Of a module that runs a second time."""

    def __init__(self, loader):
        self.loader = loader

    def __getattr__(self, name):
        return getattr(self.loader, name)

    def create_module(self, spec):
        return self.loader.create_module(spec)

    def exec_module(self, module):
        module.__dict__["__builtins__"] = BUILTINS
        self.loader.exec_module(module)


class Finder:
    """Only while the modules below are loaded."""

    @staticmethod
    def find_spec(name, path=None, target=None):
        for finder in (importlib.machinery.BuiltinImporter, importlib.machinery.FrozenImporter, importlib.machinery.PathFinder):
            spec = finder.find_spec(name, path)
            if spec is not None:
                if is_again(name) and spec.loader is not None:
                    spec.loader = Loader(spec.loader)
                return spec
        return None


def is_again(name):
    return name.partition(".")[0] in AGAIN


class Modules:
    """with Modules(): an import statement gives the modules of the guard, not those of the tests."""
    own = {}

    def __enter__(self):
        self.before = set(sys.modules)
        self.seen = {name: module for name, module in sys.modules.items() if is_again(name) or name in self.own}
        self.pickled = dict(copyreg.dispatch_table)   # re tells pickle its function
        for name in self.seen:
            del sys.modules[name]
        sys.modules.update(self.own)
        if not self.own:
            self.make()   # with nothing loaded for the first time: see below
        return self

    def __exit__(self, *_error):
        # what was loaded in between got the modules of the guard: the tests load it again for themselves
        for name in [name for name in sys.modules if is_again(name) or name in self.own or name not in self.before]:
            del sys.modules[name]
        sys.modules.update(self.seen)
        copyreg.dispatch_table.clear()
        copyreg.dispatch_table.update(self.pickled)

    def make(self):
        for name in NAMES:   # first: those below take their functions from the copies
            module = sys.modules.get(name)
            if module is not None:
                sys.modules[name] = copy = types.ModuleType(name)
                copy.__dict__.update(vars(module))
                self.seen[name] = module
        sys.meta_path.insert(0, Finder)
        try:
            for name in ("os", "re", "json", "urllib.parse", "ipaddress", "sysconfig"):
                importlib.import_module(name)
        finally:
            sys.meta_path.remove(Finder)
        sys.modules["os"].environ = self.seen["os"].environ   # what a test sets there is meant for the whole process
        self.own.update({name: module for name, module in sys.modules.items() if is_again(name) or name in NAMES})


def load(name, path):
    """A file of the guard: with its own modules and its own names of Python."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    module.__dict__["__builtins__"] = BUILTINS
    with Modules():
        spec.loader.exec_module(module)
    return module
