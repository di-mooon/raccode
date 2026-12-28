"""Objects a test puts in the place of a class: they have only the attributes the test gives them.

    StandIns(model).lacks("shop/orders.py", "total_of", {"lines"}, {"lines", "owner"}, "discount")     a test of total_of has an object with lines, without discount
    StandIns(model).is_taken_away("DOMAIN")                                        a test deletes the setting"""
import re

from raccode.core import is_test_file
from raccode.syntax import ast, called_name

REBUILT = re.compile(r"\bexec\(\s*compile\(")
NAMESPACES = {"SimpleNamespace", "Namespace"}
NEARLY_ALL, MOST = 0.8, 0.6
ANSWER_FOR_ALL_NAMES = {"__getattr__", "__getattribute__"}
TAKEN_AWAY = re.compile(r"""delattr\(\s*(?:[\w.]*\bsettings\s*,\s*["'](\w+)["']|["'][\w.]*\bsettings\.(\w+)["'])|\bdel\s+(?:\w+\.)*settings\.(\w+)""")


def settings_taken_away(model):
    """delattr(settings, "DOMAIN"), monkeypatch.delattr("shop.settings.DOMAIN"), del settings.DOMAIN."""
    return {name for file in model.files if is_test_file(file) for groups in TAKEN_AWAY.findall(model.source(file) or "") for name in groups if name}


def stand_ins(tree):
    """[names of the attributes] of every object of a test that is no object of the project."""
    if tree is None:
        return []
    classes = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
    found = [members(node, classes) for node in classes.values()]
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if called_name(node) in NAMESPACES and not node.args and all(word.arg for word in node.keywords):
            found.append({word.arg for word in node.keywords})
        elif called_name(node) == "type" and len(node.args) == 3 and isinstance(node.args[1], ast.Tuple) and not node.args[1].elts \
                and isinstance(node.args[2], ast.Dict) and all(isinstance(key, ast.Constant) for key in node.args[2].keys):
            found.append({key.value for key in node.args[2].keys})
    return [one for one in found if one]


def members(node, classes, seen=()):
    """What a class of a test has; None when a base of it is not in the test, or it answers for every name."""
    names = set()
    for base in node.bases:
        name = getattr(base, "id", "")
        if name == "object":
            continue
        above = members(classes[name], classes, (*seen, node.name)) if name in classes and name not in (*seen, node.name) else None
        if above is None:
            return None
        names |= above
    for item in node.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(item.name)
        elif isinstance(item, (ast.Assign, ast.AnnAssign)):
            names.update(target.id for target in (item.targets if isinstance(item, ast.Assign) else [item.target]) if isinstance(target, ast.Name))
    names.update(part.attr for part in ast.walk(node) if isinstance(part, ast.Attribute) and isinstance(part.ctx, ast.Store) and getattr(part.value, "id", "") == "self")
    return None if names & ANSWER_FOR_ALL_NAMES else names


def rebuilt_from_source(model):
    """Tests that run a part of the source of a class: exec(compile(ast.Module(body=[node], ...))) after node.body lost some methods."""
    return [source for file in model.files if is_test_file(file) for source in [model.source(file) or ""] if REBUILT.search(source)]


class StandIns:
    def __init__(self, model):
        self.model, self._of_file, self._taken_away, self._rebuilt = model, {}, None, None
        self._tests = [file for file in model.files if is_test_file(file)]

    def is_taken_away(self, setting):
        if self._taken_away is None:
            self._taken_away = settings_taken_away(self.model)
        return setting in self._taken_away

    def is_rebuilt(self, class_name):
        if self._rebuilt is None:
            self._rebuilt = rebuilt_from_source(self.model)
        quoted = re.compile(r"""(["']){}\1""".format(re.escape(class_name)))    # node.name == "Row", names["Row"]
        return any(quoted.search(source) for source in self._rebuilt)

    def is_given_without(self, places, name):
        """A test makes the object with a stand-in of its own that has no such attribute: Loop(client=StubClient([])), client = StubClient(); Loop(client).
        places: [(class, place among the arguments or None, name of the parameter)]."""
        for file in self._tests if places else ():
            source = self.model.source(file) or ""
            asked = {class_name: (place, word) for class_name, place, word in places if class_name in source}
            tree = self.model.tree(file) if asked else None
            if tree is None:
                continue
            classes = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
            made = {target.id: node.value for node in ast.walk(tree) if isinstance(node, ast.Assign) for target in node.targets if isinstance(target, ast.Name)}
            for call in ast.walk(tree):
                if not isinstance(call, ast.Call) or called_name(call) not in asked:
                    continue
                place, word = asked[called_name(call)]
                given = next((one.value for one in call.keywords if one.arg == word), None) or (call.args[place] if place is not None and place < len(call.args) else None)
                given = made.get(given.id) if isinstance(given, ast.Name) else given
                if not isinstance(given, ast.Call):
                    continue
                has = members(classes[called_name(given)], classes) if called_name(given) in classes else {word.arg for word in given.keywords} if (
                    called_name(given) in NAMESPACES and not given.args and all(word.arg for word in given.keywords)) else None
                if has is not None and name not in has:
                    return True
        return False

    def lacks(self, module_path, function_name, read, read_in_module, name):
        """An object of a test without the attribute goes through the function. read: the attributes the function reads there; the object
        has nearly all of them, and the test names the function and its module: many a function is called get.
        A function that reads no other one: most of what the module reads."""
        stem = module_path.rpartition("/")[2][:-len(".py")]
        stem = module_path.split("/")[-2] if stem == "__init__" and "/" in module_path else stem
        wanted, share, words = (read, NEARLY_ALL, (function_name, stem)) if read else (read_in_module, MOST, (stem,))
        named = [re.compile(r"\b{}\b".format(re.escape(word))) for word in words]
        for file in self._tests if wanted else ():
            source = self.model.source(file) or ""
            if not all(word in source for word in words) or not all(one.search(source) for one in named):
                continue
            if file not in self._of_file:
                self._of_file[file] = stand_ins(self.model.tree(file))
            if any(name not in one and len(one & wanted) >= share * len(wanted) for one in self._of_file[file]):
                return True
        return False
