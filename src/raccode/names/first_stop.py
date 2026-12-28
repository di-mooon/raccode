"""Of several mistakes on one way only the first one stops the program: the lines after it do not run.

    stops = FirstStop(model, budget, parts)      parts: the checks whose hits stop a line, each with find_in(node, file)
    stops.before(file, line)                     the line of a mistake that every way to this line passes, None without one
    stops.is_refused(call, file)                 the call gives arguments the function does not take: its body never runs from here"""
import ast

from raccode.model.base import FUNCTION_NODES
from raccode.names.budget import OutOfSteps

PLAIN = (ast.Expr, ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Return, ast.Delete, ast.Assert, ast.Raise)


class FirstStop:
    def __init__(self, model, budget, parts):
        self.model, self.budget, self.parts = model, budget, parts
        self.forget()

    def forget(self):
        self._found = {}   # {(file, line, end, name): the line of the first mistake there}

    def before(self, file, line):
        block, found = self.model.tree(file).body, None
        while block:
            node = next((item for item in block if item.lineno <= line <= item.end_lineno), None)
            if node is None:
                break
            if isinstance(node, FUNCTION_NODES):   # what stands before the def stops the module, not the call
                found = None
            for earlier in block[:block.index(node)] if isinstance(node, ast.stmt) else ():
                found = found or self._stop_in(earlier, file)
            fields = [getattr(node, field) for field in ("body", "orelse", "finalbody", "handlers") if getattr(node, field, None)] + [case.body for case in getattr(node, "cases", ())]
            block = next((part for part in fields if part[0].lineno <= line <= part[-1].end_lineno), None)
        return found

    def is_refused(self, call, file):
        return self._first_in(call, file, self.parts[-1:]) is not None

    def _stop_in(self, node, file):
        """The statement runs as a whole, without a condition, and nobody catches its error."""
        if isinstance(node, (ast.With, ast.AsyncWith)):
            return next((found for item in node.body for found in [self._stop_in(item, file)] if found), None) if "suppress" not in ast.unparse(node.items[0]) else None
        if isinstance(node, (ast.If, ast.While, ast.For, ast.AsyncFor)):
            return self._first_in(node.test if hasattr(node, "test") else node.iter, file, self.parts)
        return self._first_in(node, file, self.parts) if isinstance(node, PLAIN) else None

    def _first_in(self, node, file, parts):
        key = file, node.lineno, node.col_offset, node.end_lineno, node.end_col_offset, len(parts)
        if key not in self._found:
            self._found[key] = None   # while it is read for its mistakes nobody asks again
            try:
                with self.budget.apart():
                    self._found[key] = min((hit.line for part in parts for hit in part.find_in(node, file)), default=None)
            except OutOfSteps:
                pass
        return self._found[key]
