"""Flows of the functions of a project: which function a call runs, in which order two places run, what a decorator leaves as it is."""
from raccode.flow.api import (
    FUNCTIONS, FlowTooLarge, Module, context_kind, evaluation_order, inside, is_conditional, is_none, key, last_name, position, precedes, walk,
)
from raccode.syntax import ast

# The function under one of these gets the arguments of the call and gives its own answer back
HARMLESS_DECORATORS = {"staticmethod", "classmethod", "wraps", "lru_cache", "cache", "override", "overload", "atomic",
                       "contextmanager", "asynccontextmanager", "retry", "login_required", "permission_required", "final"}


KEPT_TREES_MEGABYTES = 300
KEPT_FLOWS = 600                # in a giant project, of all modules together: one takes a few hundred kilobytes
KEPT_MODULE_TEXT = 3_000_000   # characters of the files that stay as modules: with their flows they need several times the memory of the tree


class Engine:
    """The files of a model.ProjectModel as flow.api.Module; those asked for last stay. A module that has gone is made again over the
    same tree, so what a rule holds of it stays good."""

    def __init__(self, model, share=1):
        """share: how many times more than usual stays, for a search that goes through the whole project several times."""
        self.model, self.modules, self.at_work = model, {}, None   # at_work: the file a rule goes through; it stays
        self._text, self._share = 0, share
        self.text_gone = 0      # characters of the modules that have gone: an answer that names one keeps it in memory

    def module(self, path):
        module = self.modules.pop(path, None)
        if module is not None and path != self.at_work and self.model.project.loaded.get(path, module.tree) is not module.tree:
            self._let_go(module)           # the model has read the file again: its answers name the nodes of the new tree
            module = None
        if module is None:
            tree = self.model.tree(path)
            if tree is None:
                return None
            module = Module(tree, path, self.model.source(path) or "")
            self._text += len(module.source)
        self.modules[path] = module        # the one asked for last at the end
        while self._text > KEPT_MODULE_TEXT * self._share * self.model.project.share:
            oldest = next((one for one in self.modules if one not in (path, self.at_work)), None)
            if oldest is None:
                break
            self._let_go(self.modules.pop(oldest))
        return module

    def drop(self, path):
        """The file will not be asked for again: it does not push out one that will be."""
        if path in self.modules:
            self._let_go(self.modules.pop(path))

    def _let_go(self, module):
        self._text -= len(module.source)
        self.text_gone += len(module.source)
        module.forget_flows()              # they lead back to the module: without them it goes at once

    def relax(self, path=None):
        """Between two files: the flows of the last one and the trees nobody needs now go. path: the file that comes next."""
        if self.at_work in self.modules and self.at_work != path:
            self.modules[self.at_work].forget_flows()
        self.at_work = path
        if self.model.project.share < 1 and sum(module.count_of_flows for module in self.modules.values()) > KEPT_FLOWS:
            for module in self.modules.values():
                module.forget_flows()
        self.model.relax(KEPT_TREES_MEGABYTES * self._share, keep=(path, *self.modules))

    def targets(self, module, call, function=None):
        """[(module, def)] the call runs; [] when it is not known."""
        found = []
        for info in self.model.resolve_call(call, module.path, function):
            if isinstance(info.node, FUNCTIONS):
                owner = module if info.file == module.path else self.module(info.file)
                if owner is not None and id(info.node) in owner.nodes:
                    found.append((owner, info.node))
        return found

    @staticmethod
    def never_gives_none(module, function):
        """Every way out of the function returns a value that is not None."""
        try:
            flow = module.flow(function)
        except FlowTooLarge:
            return False
        if flow.nodes(ast.Yield, ast.YieldFrom):
            return True             # the call gives a generator, whatever the body returns
        if any(one.value is None or is_none(one.value) or flow.nullness(one.value) != "not_none" for one in flow.nodes(ast.Return)):
            return False
        alive = flow.reachable_units()
        return all(source not in alive or isinstance(flow.units[source].node, ast.Return) for source, _ in flow.units[flow.exit].back)


def bind_arguments(call, function, is_method=False, unbound=False):
    """{parameter name: argument expression} of the call; arguments behind * and ** are left out. unbound: Base.run(row, 1), the
    object is the first argument; in every other call of a method, also in Order(1), it is not among the arguments."""
    positional = [argument.arg for argument in list(function.args.posonlyargs) + list(function.args.args)]
    static = any(last_name(decorator) == "staticmethod" for decorator in function.decorator_list)
    in_class_body = isinstance(call.func, ast.Name) and call.func.id == function.name
    if is_method and positional and not static and not unbound and not in_class_body:
        positional = positional[1:]
    found = {}
    for name, value in zip(positional, call.args):
        if isinstance(value, ast.Starred):
            break
        found[name] = value
    named = set(positional) | {argument.arg for argument in function.args.kwonlyargs}
    for word in call.keywords:
        if word.arg in named:
            found[word.arg] = word.value
    return found


def has_star_arguments(call):
    """f(*args), f(**options): not known which parameter gets what."""
    return any(isinstance(argument, ast.Starred) for argument in call.args) or any(
        word.arg is None for word in call.keywords)


def own_node(module, node):
    """The same call in the tree of the module: the model can have another parse of the file."""
    if id(node) in module.parent:
        return node
    for scope in [module.tree] + module.functions:
        for call in module.scope_nodes(scope, ast.Call):
            if position(call) == position(node) and key(call) == key(node):
                return call
    return None


def reaches(flow, first, second):
    """Execution can go from the first node to the second one; in the same statement by position."""
    starts, ends = flow.units_of(first), set(flow.units_of(second))
    if not starts or not ends:
        return False
    if ends.intersection(starts) and (inside(first, second, flow.parent) or precedes(first, second, flow.parent)):
        return True
    if flow.is_late(second):
        return True                 # a nested function can run at any time after it was made
    after = flow.units_after(starts)
    return any(after[unit] for unit in ends)


def always_after(flow, calls, node):
    """Every way to the node runs one of the calls first, to its end."""
    alive = flow.reachable_units()
    ends = {unit for unit in flow.units_of(node) if unit in alive}
    if not ends or flow.is_late(node):
        return False
    taken = {unit for call in calls if not is_conditional(call, flow) for unit in flow.units_of(call)}
    seen, stack = {flow.entry}, [flow.entry]
    while stack:                    # the ways that have not run a call yet
        index = stack.pop()
        if index in ends and not (index in taken and any(evaluation_order(call, node, flow.parent) == "always" for call in calls)):
            return False
        unit = flow.units[index]
        for target in unit.raises + ([] if index in taken else [target for target, _ in unit.next]):
            if target not in seen:
                seen.add(target)
                stack.append(target)
    return True


def may_be_locked(flow, node):
    """In a transaction, or a lock may be held: the question is asked again on purpose. A release is not looked for."""
    child, above = node, flow.parent.get(id(node))
    while above is not None and child is not flow.node:
        if isinstance(above, (ast.With, ast.AsyncWith)) and any(
                context_kind(item.context_expr) in ("atomic", "lock", "cache_lock") for item in above.items):
            return True
        child, above = above, flow.parent.get(id(above))
    return any(last_name(part) == "atomic" for decorator in getattr(flow.node, "decorator_list", ()) for part in walk(decorator)) or any(
        last_name(call) in ("acquire", "select_for_update") and reaches(flow, call, node) for call in flow.nodes(ast.Call))
