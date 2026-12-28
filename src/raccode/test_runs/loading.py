"""What runs in a Python that the tests start themselves: also there the test database Django makes gets a name of this run and a mark, so a
`manage.py test` inside a test does not drop the database the settings name. inside.py loads this file by its path, and so does sitecustomize.py of
the run (start_file), which every such Python finds on PYTHONPATH: a linter too, so it only waits for Django."""
import _thread
import importlib
import importlib.machinery
import importlib.util
import os
import sys

class WhenImported:
    """Calls then() when the module is loaded, also after a new load of it, unless is_done(). A test database made before that drops one of
    somebody, so there are two lines that do not need each other: the step of Python all imports end in, whatever finder found the module,
    and the event before each import, which looks whether an earlier one went past the first line."""
    all, busy = [], set()

    def __init__(self, name, then, is_done):
        self.name, self.then, self.is_done = name, then, is_done
        if not self.all:
            self._start()
        self.all.append(self)
        self.look(name)

    @classmethod
    def look(cls, name=None):
        thread = _thread.get_ident()
        if thread in cls.busy:
            return
        cls.busy.add(thread)
        try:
            for one in list(cls.all):
                module = sys.modules.get(one.name) if name is None or name == one.name else None
                if module is not None and not getattr(getattr(module, "__spec__", None), "_initializing", False) and not one.is_done():
                    one.then()
        finally:
            cls.busy.discard(thread)

    @classmethod
    def _start(cls):
        bootstrap = importlib._bootstrap
        names = {"load": bootstrap._load_unlocked, "run": bootstrap._exec, "look": cls.look}
        # this name of the file keeps the frames out of tracebacks and out of the place a warning names, as those of Python itself
        exec(compile("def _load_unlocked(spec):\n    module = load(spec)\n    look(spec.name)\n    return module\n\n\n"
                     "def _exec(spec, module):\n    module = run(spec, module)\n    look(spec.name)\n    return module\n",
                     "<frozen importlib._bootstrap>", "exec"), names)
        bootstrap._load_unlocked, bootstrap._exec = names["_load_unlocked"], names["_exec"]
        if hasattr(sys, "addaudithook"):   # Python 3.8
            sys.addaudithook(lambda event, _arguments: cls.look() if event == "import" else None)


CREATION, CONNECTS = "django.db.backends.base.creation", "django.db.backends.base.base"
OF_CREATION = ("create_test_db", "destroy_test_db", "clone_test_db", "_create_test_db", "_destroy_test_db")


def is_in_force():
    """Our steps were put into the class of Django that is loaded now. The class says it, not its steps: somebody may have put his own there."""
    kind = getattr(sys.modules.get(CREATION), "BaseDatabaseCreation", None)
    return kind is None or hasattr(kind, "_of_reviewtests")


def watch_connect(refuse):
    """The last line: Django connects right before it drops or makes a database. When it does so without our names, it does not get there."""
    kind = getattr(sys.modules.get(CONNECTS), "BaseDatabaseWrapper", None)
    connect = getattr(kind, "connect", None)
    if connect is None or hasattr(connect, "_of_reviewtests"):
        return

    def checked(self, *arguments, **options):
        if CREATION in sys.modules and not is_in_force():
            WhenImported.look(CREATION)
            frame = sys._getframe(1)
            while frame is not None:
                if frame.f_code.co_name in OF_CREATION and str(frame.f_globals.get("__name__")).startswith("django.db.backends."):
                    refuse("a test database under the name of the settings, which may be one of somebody")
                frame = frame.f_back
        return connect(self, *arguments, **options)
    checked.__name__, checked.__doc__, checked._of_reviewtests = "connect", connect.__doc__, True
    kind.connect = checked


def is_connect_watched():
    return hasattr(getattr(getattr(sys.modules.get(CONNECTS), "BaseDatabaseWrapper", None), "connect", None), "_of_reviewtests")


STEPS = {"django.db.backends.postgresql.creation": "_watch_copies", "django.db.backends.mysql.creation": "_watch_copies",
         "django.db.backends.sqlite3.creation": "_watch_files"}   # {module: function of databases.py}


def watch_all(watch_making, databases, refuse, is_done=is_in_force):
    """databases: gives the loaded databases.py. It is not asked before Django is there."""
    WhenImported(CREATION, watch_making, is_done)
    WhenImported(CONNECTS, lambda: watch_connect(refuse), is_connect_watched)
    for name, watch in STEPS.items():
        WhenImported(name, lambda name=name, watch=watch: getattr(databases(), watch)(name), lambda name=name: databases()._is_step_watched(name))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Child:
    """In place of the Watch of inside.py: nothing is told, only the names and the marks count."""
    is_guard, servers = False, None

    def __init__(self, own_database, database_key, database_files):
        self.own_database, self.database_key, self.database_files, self.results = own_database, database_key, database_files, self

    def tell(self, *_words, **_row):
        pass

    def change(self, *_words, **_options):
        pass

    def refuse(self, what):
        raise PermissionError("raccode: no run of the tests may do this: " + what)


def start_child(databases_file, own_database, database_key, database_files):
    loaded = []

    def databases():
        if not loaded:
            loaded.append(load("review_tests_databases", databases_file))
            # the run that started this Python uses its own one now, and another may start beside this
            loaded[0].use(Child("{}c{:x}".format(own_database, os.getpid()), database_key, database_files))
        return loaded[0]

    def refuse(what):
        databases().from_run.refuse(what)
    watch_all(lambda: databases()._watch_django(), databases, refuse)


def run_the_next_one(folder):
    """A sitecustomize.py that was there before."""
    here = os.path.realpath(folder)
    spec = importlib.machinery.PathFinder.find_spec("sitecustomize", [path for path in sys.path if os.path.realpath(path) != here])
    if spec is not None and spec.loader is not None:
        module = importlib.util.module_from_spec(spec)
        sys.modules["sitecustomize"] = module
        spec.loader.exec_module(module)


def start_file(folder, own_database, database_key, database_files):
    """Writes sitecustomize.py into the folder."""
    databases_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "databases.py")
    text = ("import importlib.util\nspec = importlib.util.spec_from_file_location('review_tests_loading', {!r})\nloading = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(loading)\ntry:\n    loading.start_child({!r}, {!r}, {!r}, {!r})\nexcept Exception:   # the program runs as before\n    pass\n"
            "loading.run_the_next_one({!r})\n").format(os.path.abspath(__file__), databases_file, own_database, database_key, database_files, folder)
    os.mkdir(folder)
    with open(os.path.join(folder, "sitecustomize.py"), "w", encoding="utf-8") as file:
        file.write(text)
