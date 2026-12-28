"""What the project is asked about a statement: its shape without literals, and the names it uses (a module of clones/api.py,
)."""
from raccode.clones.tree import label_id

LEAST_NODES = 8   # a smaller function says nothing about what is common in the project
WORD_KINDS = {"global", "attr", "const", "kw"}
LITERAL, LOCAL = label_id("shape literal"), label_id("shape local")


def all_nodes(node):
    yield node
    for kid in node.kids:
        yield from all_nodes(kid)


def shape_of(node, is_called=False):
    """A number, equal for two statements that call the same things in the same places. Names of attributes, arguments and
    globals count only in what is called."""
    kind, kids = node.kind, node.kids
    if kind in ("const", "words"):
        return LITERAL
    if kind == "local":
        return LOCAL
    if kind == "call" and kids:
        callee = kids[0]
        first = hash((label_id("." + callee.value), *[shape_of(kid, is_called) for kid in callee.kids])) \
            if callee.kind == "attr" else shape_of(callee, True)
        return hash((label_id("shape call"), first, *[shape_of(kid, is_called) for kid in kids[1:]]))
    name = "" if kind in ("attr", "global", "kw") and not is_called else node.value
    return hash((label_id(kind + ":" + name), *[shape_of(kid, is_called) for kid in kids]))


def words_of_heads(heads):
    """Numbers of the names and constants of a function."""
    return {label_id("word " + node.kind + ":" + node.value) for head in heads for node in all_nodes(head.node)
            if node.kind in WORD_KINDS and 0 < len(node.value) < 60}
