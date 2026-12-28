"""One place of a finding (file, line) inside a set of files, and the changed set a transformation makes of it."""
import ast
import sys
from collections import namedtuple

from rule_forms.source import FUNCTIONS, NotApplicable, Edit, Text, bound_names, need

# files: changed and new files; places: {path: lines where the finding may stand now, None = the whole file}
Variant = namedtuple("Variant", "name files places")


class Case:
    said = ""   # the text of the finding: some repairs need the other place it names

    def __init__(self, files, path, line):
        self.files, self.path, self.line = files, path, line
        self.text = Text(files[path])
        self.statement = self.text.statement_at(line)
        if self.statement is None:
            raise NotApplicable
        text, statement = self.text, self.statement
        self.function = statement if isinstance(statement, FUNCTIONS) else text.function_of(statement)
        self.cls = statement if isinstance(statement, ast.ClassDef) else text.class_of(statement)
        self.imports = {}   # name -> (statement, alias): bound by an import on the level of the module
        for item in text.tree.body:
            if isinstance(item, (ast.Import, ast.ImportFrom)):
                for alias in item.names:
                    self.imports[alias.asname or alias.name.split(".")[0]] = (item, alias)

    def variant(self, name, edits, new_files=(), whole=()):
        """The changed file and new files (whole: their paths where the finding may stand on any line)."""
        text, lines = self.text.apply(edits, [self.line])
        compile(text, self.path, "exec", dont_inherit=True)
        files = {self.path: text}
        files.update(new_files)
        places = {self.path: lines}
        for path in whole:
            compile(files[path], path, "exec", dont_inherit=True)
            places[path] = None
        return Variant(name, files, places)

    def import_edit(self, line):
        """Puts an import line behind the docstring and the __future__ imports."""
        position = 0
        for item in self.text.tree.body:
            is_text = isinstance(item, ast.Expr) and isinstance(item.value, ast.Constant)
            is_future = isinstance(item, ast.ImportFrom) and item.module == "__future__"
            if not (is_text or is_future):
                break
            position = self.text.line_end(item)
        return Edit(position, position, line + "\n", False)

    def import_lines(self, names):
        """The import statements that bind these names, one line each; NotApplicable for a name of another origin."""
        lines = []
        for name in names:
            need(name in self.imports)
            statement, alias = self.imports[name]
            what = alias.name + (" as " + alias.asname if alias.asname else "")
            if isinstance(statement, ast.Import):
                lines.append("import " + what)
            else:
                lines.append("from {}{} import {}".format("." * statement.level, statement.module or "", what))
        return sorted(set(lines), key=lines.index)

    def module_names(self):
        """Names bound on the level of the module, besides imports."""
        names = set()
        for item in self.text.tree.body:
            if isinstance(item, FUNCTIONS + (ast.ClassDef,)):
                names.add(item.name)
            elif not isinstance(item, (ast.Import, ast.ImportFrom)):
                names |= bound_names(item)
        return names

    def neighbour_module(self, stem):
        """(path, import name) of a new module in the folder of the file."""
        folder = self.path.rsplit("/", 1)[0] + "/" if "/" in self.path else ""
        need(all(part.isidentifier() for part in folder.split("/")[:-1]))   # my-app/ is no package
        number, path = "", folder + stem + ".py"
        while path in self.files:
            number = number + "x"
            path = folder + stem + number + ".py"
        return path, path[:-3].replace("/", ".")

    def uses(self, name):
        """Every load of a name in the file; NotApplicable when some scope binds it again."""
        found, bound = [], 0
        for node in ast.walk(self.text.tree):
            if isinstance(node, ast.Name) and node.id == name:
                need(isinstance(node.ctx, ast.Load) and not self.text.is_in_debug_text(node))
                need(sys.version_info >= (3, 12) or not self.text.is_in_f_string(node))   # no positions inside of an f-string
                found.append(node)
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                bound += sum((item.asname or item.name.split(".")[0]) == name for item in node.names)
                need(bound < 2)
            need(not (isinstance(node, (ast.Global, ast.Nonlocal)) and name in node.names))
            need(not (isinstance(node, ast.arg) and node.arg == name))
            need(not (isinstance(node, FUNCTIONS + (ast.ClassDef,)) and node.name == name))
        return found
