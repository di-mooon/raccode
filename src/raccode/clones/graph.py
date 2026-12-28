"""Value graph of a function and its features for the search of copies (a module of clones/api.py).

A local name is replaced by the value it holds, so names, temporary names and the order of independent statements do not
matter. The features are Weisfeiler-Lehman labels: a node, the node with the values it is made of, and so on, DEPTH
levels deep. Built from the statement tree of any language (clones/tree.py).
"""
import collections

from raccode.clones.tree import label_id

DEPTH = 3
PLACE_LABELS = {"param", "self", "local", "part", "each", "either"}   # they say where a value comes from, not what is done
PLACE_IDS = {label_id(label) for label in PLACE_LABELS}
ORDERED = {"Sub", "Div", "FloorDiv", "Mod", "Pow", "MatMult", "LShift", "RShift", "Lt", "LtE", "In", "NotIn", "item",
           "slice", "pair"}
SAME_QUESTION = {"NotEq": "Eq", "IsNot": "Is", "NotIn": "In"}


class ValueGraph:
    """Nodes are numbers: labels[i] and kids[i], the (nodes the value is made of, whether their order matters). A node
    always has a larger number than its kids."""

    def __init__(self, parameters, steps):
        self.labels, self.kids, self.values = [], [], {}
        for position, name in enumerate(parameters):
            self.values[name] = self.add("self" if position == 0 and name in ("self", "cls") else "param")
        self.steps(steps)

    def add(self, label, kids=(), ordered=False):
        self.labels.append(label)
        self.kids.append((tuple(kids), ordered))
        return len(self.labels) - 1

    # ---- expressions ----
    def value(self, node):
        method = self.VALUES.get(node.kind)
        if method is not None:
            return method(self, node)
        kind = SAME_QUESTION.get(node.kind, node.kind)
        label = kind + ":" + node.value if node.value else kind
        return self.add(label, [self.value(kid) for kid in node.kids], (node.value or kind) in ORDERED)

    def of_local(self, node):
        known = self.values.get(node.value)
        return known if known is not None else self.add("local")

    def of_name(self, node):
        return self.add("name:" + node.value)

    def of_attribute(self, node):
        return self.add("." + node.value, (self.value(node.kids[0]),))

    def of_text(self, node):
        return self.add("text", [self.value(kid) for kid in node.kids[1:]])

    def of_inner(self, node):
        return self.value(node.kids[0])

    def of_nothing(self, node):
        return self.add("local")

    def of_lambda(self, node):
        for parameter in node.kids[:-1]:
            self.values[parameter.value] = self.add("param")
        return self.add("lambda", (self.value(node.kids[-1]),))

    def of_choice(self, node):
        self.condition(node.kids[0])
        return self.either([self.value(node.kids[1]), self.value(node.kids[2])])

    def of_walrus(self, node):
        value = self.value(node.kids[1])
        self.store(node.kids[0], value)
        return value

    def of_call(self, node):
        function, kids = node.kids[0], []
        if function.kind == "attr":
            label = "call." + function.value
            kids.append(self.value(function.kids[0]))
        elif function.kind == "global":
            label = "call:" + function.value
        else:
            label = "call"
            kids.append(self.value(function))
        for argument in node.kids[1:]:
            if argument.kind == "kw":   # f(a, size=b) and f(a, b) are one call: the name of the argument is a word apart
                value = self.value(argument.kids[0])
                self.add("kw:" + argument.value, (value,))
                kids.append(value)
            else:
                kids.append(self.value(argument))
        return self.add(label, kids)

    def of_comprehension(self, node):
        elements = [kid for kid in node.kids if kid.kind != "gen"]
        for clause in node.kids[len(elements):]:
            self.store(clause.kids[0], self.add("each", (self.value(clause.kids[1]),)))
            for test in clause.kids[2:]:
                self.condition(test)
        return self.add("collect", [self.value(element) for element in elements], len(elements) > 1)

    VALUES = {"local": of_local, "global": of_name, "attr": of_attribute, "text": of_text, "format": of_inner,
              "not": of_inner, "empty": of_nothing, "lambda": of_lambda, "choice": of_choice, "walrus": of_walrus,
              "call": of_call, "comp": of_comprehension}

    def either(self, values):
        """One of the values, by the way the code took: a name set in two branches."""
        flat = set()
        for value in values:
            flat.update(self.kids[value][0] if self.labels[value] == "either" else (value,))
        return flat.pop() if len(flat) == 1 else self.add("either", sorted(flat))

    def condition(self, node):
        """Each part of a test on its own: "if a and b" and "if a: if b" ask the same."""
        if node.kind in ("and", "or"):
            for kid in node.kids:
                self.condition(kid)
        else:
            self.add("if", (self.value(node),))

    def store(self, target, value):
        kind = target.kind
        if kind == "local":
            self.values[target.value] = value
        elif kind in ("tuple", "list"):
            for item in target.kids:
                self.store(item, self.add("part", (value,)))
        elif kind == "star":
            self.store(target.kids[0], value)
        elif kind == "attr":
            self.add("set." + target.value, (self.value(target.kids[0]), value))
        elif kind == "item":
            self.add("setitem", (self.value(target.kids[0]), self.value(target.kids[1]), value), True)

    # ---- statements ----
    def branches(self, blocks):
        """Blocks of which one runs; a name they leave with different values holds either of them."""
        before, ends = self.values, []
        for block in blocks:
            self.values = dict(before)
            self.steps(block)
            ends.append(self.values)
        merged = {}
        for name in {name: None for end in ends for name in end}:
            values = {end[name] for end in ends if name in end}
            merged[name] = values.pop() if len(values) == 1 else self.either(sorted(values))
        self.values = merged

    def steps(self, steps):
        for step in steps:
            method = self.STEPS.get(step.kind)
            if method is not None:
                method(self, step, [inner for _, inner in step.blocks])
            else:   # raise, assert, delete, class, field
                self.add(step.kind + ":" + step.value if step.value else step.kind, [self.value(kid) for kid in step.kids])
                for _, inner in step.blocks:
                    self.steps(inner)

    def do_assign(self, step, blocks):
        value = self.value(step.kids[-1])
        for target in step.kids[:-1]:
            self.store(target, value)

    def do_augment(self, step, blocks):
        values = [self.value(kid) for kid in step.kids]
        self.store(step.kids[0], self.add("binary:" + step.value, values, step.value in ORDERED))

    def do_return(self, step, blocks):
        for kid in step.kids:
            value = self.value(kid)
            for one in self.kids[value][0] if self.labels[value] == "either" else (value,):
                self.add("return", (one,))

    def do_call(self, step, blocks):
        self.value(step.kids[0])

    def do_if(self, step, blocks):
        self.condition(step.kids[0])
        self.branches(blocks)

    def do_for(self, step, blocks):
        self.store(step.kids[0], self.add("each", (self.value(step.kids[1]),)))
        self.branches([blocks[0], ()])
        self.steps(blocks[1])

    def do_while(self, step, blocks):
        self.condition(step.kids[0])
        self.branches([blocks[0], ()])
        self.steps(blocks[1])

    def do_with(self, step, blocks):
        value = self.value(step.kids[0])
        self.add("with", (value,))
        if len(step.kids) > 1:
            self.store(step.kids[1], value)
        self.steps(blocks[0])

    def do_try(self, step, blocks):
        self.branches([blocks[0], *[[handler] for handler in blocks[1]]])
        self.steps(blocks[2])

    def do_except(self, step, blocks):
        caught = self.value(step.kids[0])
        self.add("except", (caught,))
        if len(step.kids) > 1:
            self.values[step.kids[1].value] = self.add("part", (caught,))
        self.steps(blocks[0])

    def do_finally(self, step, blocks):
        self.steps(blocks[0])

    def do_def(self, step, blocks):
        outer = dict(self.values)
        for parameter in step.kids[1].kids:
            self.values[parameter.value] = self.add("param")
        for decorator in step.kids[2:]:
            self.value(decorator)
        self.steps(blocks[0])
        self.values = outer
        self.values[step.kids[0].value] = self.add("local")

    STEPS = {"assign": do_assign, "augment": do_augment, "return": do_return, "do": do_call, "if": do_if, "for": do_for,
             "while": do_while, "with": do_with, "try": do_try, "except": do_except, "finally": do_finally, "def": do_def}


BARE_MARKS = ("name:", "const:", ".", "call.", "call:", "kw:", "set.", "field:", "class:")
BARE_LABELS = {}


def bare_label(label):
    """The label without the name or the value in it: call.save is a call of some method."""
    known = BARE_LABELS.get(label)
    if known is None:
        known = BARE_LABELS[label] = next((label_id("bare " + mark) for mark in BARE_MARKS if label.startswith(mark)),
                                          label_id(label))
    return known


def graph_features(graph):
    """Two sorted lists of numbers: labels with names and values (depth 0 to DEPTH), and labels of the bare shape (depth
    2 to DEPTH: a smaller one is in every function). The second node with the same label is another number, so two
    functions share as many of them as the smaller count."""
    base, kids = [label_id(label) for label in graph.labels], graph.kids
    height = [0] * len(base)
    for index, (own_kids, _) in enumerate(kids):
        if own_kids:
            height[index] = 1 + max(height[kid] for kid in own_kids)
    inner_nodes = [index for index in range(len(base)) if height[index]]
    counts = collections.Counter(at_depth(0, number) for number in base if number not in PLACE_IDS)
    add_deeper_labels(counts, base, kids, height, inner_nodes, 1)
    bare_counts = collections.Counter()
    add_deeper_labels(bare_counts, [bare_label(label) for label in graph.labels], kids, height, inner_nodes, 2)
    return numbered_copies(counts), numbered_copies(bare_counts)


def at_depth(depth, number):
    """The last two bits of a feature are its depth."""
    return number & ~3 | depth


def depth_of(feature):
    return feature & 3


def add_deeper_labels(counts, base, kids, height, inner_nodes, first_depth):
    current = base
    for depth in range(1, DEPTH + 1):
        following = list(base)
        for index in inner_nodes:
            own_kids, ordered = kids[index]
            inner = [current[kid] for kid in own_kids]
            if not ordered and len(inner) > 1:
                inner.sort()
            following[index] = label = hash((base[index], *inner))
            if first_depth <= depth <= height[index] and base[index] not in PLACE_IDS:
                counts[at_depth(depth, hash((depth, label)))] += 1
        current = following


def numbered_copies(counts):
    result = list(counts)
    for number, count in counts.items():
        if count > 1:
            result.extend(at_depth(depth_of(number), hash((number, copy))) for copy in range(1, count))
    result.sort()
    return result
