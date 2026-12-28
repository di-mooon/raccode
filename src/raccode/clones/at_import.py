"""Modules that do their work when they are imported (a module of clones/api.py).

The advice "call total_of" sends the caller to import the module of total_of. A script without a guard reads its arguments, draws and writes then:
the shared function has to move into a module both can import."""
import functools
import posixpath
import re

from raccode.clones.report import CORE
from raccode.clones.unused import FOUND_BY_NAME, CannotTellError, importers
from raccode.syntax import ast

DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
# calls that do the work of a program, by the last name: they start it, ask the person or the command line, send, draw, write, change or read data
WORK = {"parse_args", "parse_known_args", "input", "getpass", "run", "run_until_complete", "run_forever", "serve", "serve_forever", "mainloop", "launch", "main", "Fire", "polling", "infinity_polling",
        "run_polling", "start_polling", "check_call", "Popen", "sleep", "urlopen", "urlretrieve", "savefig", "imshow", "plot", "show", "flip", "imwrite", "save", "write", "writelines", "writerow", "writerows",
        "write_text", "write_bytes", "to_csv", "to_excel", "to_json", "to_sql", "to_parquet", "savetxt", "savez", "read_csv", "read_excel", "read_parquet", "read_sql", "loadtxt", "genfromtxt", "imread", "fit",
        "train", "backward", "commit", "sendmail", "send_message", "rmtree", "unlink", "copyfile", "copytree", "extractall", "execute", "executemany", "executescript", "bulk_create", "upload_file",
        "upload_fileobj", "flushall", "flushdb", "terminate_instances", "run_app", "loop_forever", "wait_for_termination", "bulk_write", "insert_one", "insert_many", "update_one", "update_many",
        "delete_one", "delete_many", "exec_command", "storbinary", "saveAsTable", "send_keys"}
WORK_PATTERN = re.compile(r"^(?:(?:requests|httpx)\.(?:get|post|put|patch|delete|request)|os\.(?:remove|rename|replace)|shutil\.(?:move|copy|copy2))$")
ROW_CHANGES = {"create", "get_or_create", "update_or_create", "delete", "update"}   # Shop.objects.filter(...).delete()
WEB_METHODS = {"get", "post", "put", "patch", "delete", "request"}
WEB_CLIENTS = {"Session", "Client", "AsyncClient", "ClientSession"}
READS_INPUT = {"read", "readline", "readlines", "load", "reader", "DictReader"}
# a function of the module itself that prepares it, whatever it reads or writes for that
PREPARES_PATTERN = re.compile(r"^_*(?:set_?up|configure|config|register|init|install|patch|load|import|get|add|enable|disable|discover|autodiscover|bootstrap|check|ensure|validate|include|declare|define)", re.IGNORECASE)
LEAST_PRINTS = 3   # so many lines of output, or one in a loop, are the answer of a program; fewer are left from a search for a mistake
MOST_CALLS = 3   # from the module into its own functions


@functools.lru_cache(maxsize=None)
def works_when_imported(file_path):
    """Statements outside of functions and of the guard do the work of a program, and no other file imports the module: one that others import
    does them no harm, whatever it does then."""
    if not file_path.endswith(".py") or posixpath.basename(file_path)[:-len(".py")] in FOUND_BY_NAME:   # a framework imports it, or everybody who takes the package
        return False
    tree = CORE.parsed_repository_file(file_path)
    if tree is None or not has_work(tree):
        return False
    try:
        return not importers(file_path)
    except CannotTellError:
        return False


def has_work(tree):
    return Loaded(tree).works(tree.body)


def called_name(node):
    return getattr(node.func, "attr", getattr(node.func, "id", "")) if isinstance(node, ast.Call) else ""


def condition_on_name(test):
    """What of an if runs at an import, "body" or "orelse", when it asks for __name__ or TYPE_CHECKING, else ""."""
    asks_name = any(isinstance(part, ast.Name) and part.id == "__name__" for part in ast.walk(test))
    if asks_name:
        return "body" if any(isinstance(part, ast.NotEq) for part in ast.walk(test)) else "orelse"
    return "orelse" if isinstance(test, (ast.Name, ast.Attribute)) and getattr(test, "attr", getattr(test, "id", "")) == "TYPE_CHECKING" else ""


class Loaded:
    """What runs when the module is loaded, with the functions of its own that it calls then."""

    def __init__(self, tree):
        self.own = {item.name: item for item in tree.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))}
        self.clients, self.in_memory, self.seen, self.prints = set(), set(), set(), 0   # names of web clients and of files in memory
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                kept = self.clients if called_name(node.value) in WEB_CLIENTS else self.in_memory if called_name(node.value) in ("StringIO", "BytesIO") else set()
                kept.update(target.id for target in node.targets if isinstance(target, ast.Name))
        self.has_database_in_memory = any(called_name(node) == "connect" and any(isinstance(item, ast.Constant) and item.value == ":memory:" for item in node.args) for node in ast.walk(tree))

    def works(self, body, calls=0):
        return any(self.is_work(node, place, calls) for node, place in nodes_run(body))

    def is_work(self, node, place, calls):
        """place: "alone" for a call that is a statement, "loop" for one in a loop, "asked" under a condition, "compared" for a part of a comparison, else ""."""
        if isinstance(node, ast.While):   # while True: the module never ends
            return isinstance(node.test, (ast.Constant, ast.Name))
        if isinstance(node, (ast.For, ast.AsyncFor)):
            return ast.unparse(node.iter) == "sys.stdin"
        if isinstance(node, ast.Subscript):   # TESTING = sys.argv[1] == "test" only asks
            return place != "compared" and isinstance(node.ctx, ast.Load) and ast.unparse(node.value) in ("sys.argv", "argv") and ast.unparse(node.slice) != "0"
        if not isinstance(node, ast.Call):
            return False
        name = called_name(node)
        if isinstance(node.func, ast.Name) and name in self.own:
            if name in self.seen or calls >= MOST_CALLS or PREPARES_PATTERN.match(name):
                return False
            self.seen.add(name)
            is_command = any(called_name(item).endswith(("command", "group")) for item in self.own[name].decorator_list)   # @click.command()
            return name == "main" or is_command or self.works(self.own[name].body, calls + 1)
        if name == "print" and "asked" in place:   # a warning of the settings
            return False
        if name == "print":
            self.prints += LEAST_PRINTS if "loop" in place else "alone" in place
            return self.prints >= LEAST_PRINTS
        return self.is_foreign_work(node, name, "alone" in place)

    def is_foreign_work(self, node, name, is_alone):
        text, receiver = ast.unparse(node.func), getattr(node.func, "value", None)
        if name == "open":
            mode = next((item.value for item in (*node.args[1:2], *(word.value for word in node.keywords if word.arg == "mode")) if isinstance(item, ast.Constant)), "r")
            return isinstance(mode, str) and any(letter in mode for letter in "wax")
        if name in READS_INPUT and "sys.stdin" in (ast.unparse(receiver) if receiver is not None else "", *map(ast.unparse, node.args)):
            return True
        if name == "dump":   # yaml.dump(DEFAULTS) gives the text back
            return len(node.args) > 1 or any(word.arg in ("fp", "stream", "file") for word in node.keywords)
        if name == "cli" and receiver is None:
            return is_alone
        if text == "os.system":
            return bool(node.args) and not (isinstance(node.args[0], ast.Constant) and node.args[0].value in ("", "cls", "clear", "color"))
        if text.startswith("sys.std"):   # one line of a warning
            return False
        if isinstance(receiver, ast.Name) and (receiver.id in self.in_memory or receiver.id in self.clients and name in WEB_METHODS):
            return receiver.id in self.clients
        if text == "subprocess.run":   # VERSION = subprocess.run(["git", "describe"], ...).stdout only reads
            return is_alone
        if name.startswith(("execute", "commit")) and self.has_database_in_memory:
            return False
        if name in ROW_CHANGES and receiver is not None and any(isinstance(part, ast.Attribute) and part.attr == "objects" for part in ast.walk(receiver)):
            return True
        return name in WORK or WORK_PATTERN.match(text) is not None


def nodes_run(body):
    """(node, its place, see Loaded.is_work) of all that runs with these statements; not what stands under a condition on __name__."""
    pending = [(item, "") for item in reversed(body)]
    while pending:
        node, place = pending.pop()
        if isinstance(node, DEFINITIONS):
            continue
        part = condition_on_name(node.test) if isinstance(node, ast.If) else ""
        if part:
            pending.extend((item, place) for item in reversed(getattr(node, part)))
            continue
        yield node, place
        asked = "asked " if "asked" in place or isinstance(node, (ast.If, ast.ExceptHandler)) else ""
        loop = asked + "loop" if "loop" in place or isinstance(node, (ast.For, ast.AsyncFor, ast.While)) else asked
        inner = "compared" if isinstance(node, ast.Compare) or place == "compared" else loop + (" alone" if isinstance(node, ast.Expr) else "")
        pending.extend((child, inner) for child in ast.iter_child_nodes(node))


def advice_for_program(finding):
    """The fix without the call into a module that works when it is imported, None when it names none."""
    own, other, fix = finding.pair.own.file, finding.pair.other.file, finding.fix
    if own == other or not fix.startswith(("call ", "give {} a parameter".format(finding.pair.other.short_name), "import them from ", "keep one class")):
        return None
    if fix.startswith("keep one class"):
        return "keep one class, in a module both can import ({})".format(why(other)) if works_when_imported(own) and works_when_imported(other) else None
    called = own if fix.startswith("call {} in ".format(finding.pair.own.short_name)) else other
    if not works_when_imported(called):
        return None
    parameter = " with a parameter for what differs" if "parameter for what differs" in fix else ""
    if fix.startswith("import them from "):
        return "keep the shared code in a module both can import ({})".format(why(called))
    if finding.code == "DUPLICATE_BLOCK" or "for these lines" in fix or "for its lines" in fix:
        return "move these lines into one function{}, in a module both can import ({})".format(parameter, why(called))
    return "move it to a module both can import{} ({})".format(parameter, why(called))


def why(file_path):
    return "{} does its work when it is imported".format(file_path)
