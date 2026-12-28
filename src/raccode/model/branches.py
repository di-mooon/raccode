"""Do two places of a function ever run one after the other?"""
from raccode.syntax import ast


def apart(parent, first, second):
    """The two nodes stand in different branches of one question, or the first branch leaves the function."""
    above, node = {}, first
    while node is not None:
        up = parent.get(id(node))
        above[id(up)] = node
        node = up
    node = second
    while node is not None:
        up = parent.get(id(node))
        if up is not None and id(up) in above:
            side = above[id(up)]
            if isinstance(up, ast.If) and side in up.body + up.orelse and node in up.body + up.orelse and (side in up.orelse) != (node in up.orelse):
                return True
            if isinstance(up, ast.Try) and isinstance(side, ast.ExceptHandler) != isinstance(node, ast.ExceptHandler):
                return True
            if isinstance(side, ast.match_case) and isinstance(node, ast.match_case):
                return True
            while isinstance(side, (ast.If, ast.Try)):
                blocks = (side.body, side.orelse) if isinstance(side, ast.If) else (side.body, side.orelse, *(handler.body for handler in side.handlers))
                part = next((block for block in blocks if any(first is item for statement in block for item in ast.walk(statement))), None)
                if part is None:
                    return False
                if isinstance(part[-1], (ast.Return, ast.Raise, ast.Continue, ast.Break)):
                    return True
                side = next((statement for statement in part if any(first is item for item in ast.walk(statement))), None)
            return False
        node = up
    return False
