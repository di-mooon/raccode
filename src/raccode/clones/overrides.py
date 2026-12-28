"""Which methods that repeat the one they override are worth a line of their own (a module of clones/api.py).

override: the lines are work, a change of one copy has to reach the other. override-hint: the claim holds too, but there is little to join: one statement, a constructor
that only keeps its arguments, a side nobody uses. No finding: the base is another class where its import fails, or a comment says that both are kept."""
import ast
import io
import re
import tokenize

from raccode.clones.report import CORE, function_node, statements_in
from raccode.clones.unused import surely_unused

FEW_STATEMENTS = 2     # so many of a longer method: super() in their place saves next to nothing
LINES_OF_ONE = 3       # one statement that is written out over more lines (a call with ten arguments) has something to keep in step
ON_PURPOSE = r"(?:(?:intentional|deliberate)(?:ly)?|(?:on|by) (?:purpose|design|intention)|(?:намеренн|умышленн|специальн)\w*)"
A_COPY = r"(?:duplicat\w+|cop(?:y|ies|ied) (?:of|from)|copied(?= (?:on|by) )|(?:kept|keeps?|stays?|held) (?:apart|separate)|separate from|repeat(?:s|ed)?|mirror(?:s|ed)?|дублир\w+|копи[яиюей]\w*|повторя\w+|отдельно)"
COPY_ON_PURPOSE = re.compile(r"(?i)\b{0}\b(?:\W+\w+){{0,2}}?\W+{1}\b|\b{1}\b(?:\W+\w+){{0,4}}?\W+{0}\b".format(ON_PURPOSE, A_COPY))   # not: intentionally copy the dict
SPEAKS_AGAINST = re.compile(r"(?i)\b(?:not|never|no|stop|remove|todo|fixme|xxx|без|не|нет|убрать)\b|n't\b|\?\W*$")
END_OF_SENTENCE = re.compile(r"(?<=[.!?;:])\s+")


def split_overrides(findings, hierarchy, with_unused=True):
    """The findings without those that are kept apart on purpose; what is not worth a line of its own gets the sub-rule override-hint."""
    left = []
    for finding in findings:
        if finding.sub_rule != "override":
            left.append(finding)
            continue
        own, other = finding.pair.own, finding.pair.other
        over, base = (own, other) if (other.file, other.owner) in hierarchy.ancestors(own.file, own.owner) else (other, own)
        if not all(entry.file.endswith(".py") and function_node(entry) is not None for entry in (over, base)):
            left.append(finding)
            continue
        if has_a_second_base(over, base, hierarchy) or is_said_to_be_apart(over, base):
            continue
        reason, unused = little_to_join(finding), unused_side(over, base, hierarchy) if with_unused else None
        if unused is not None:
            reason = "nobody uses {}, delete it instead".format(unused.name)
            finding.fix = "delete {}, there is nothing to join".format(unused.name)
        if reason:
            finding.sub_rule = "override-hint"
            finding.add_note(" Little to join: {}.".format(reason))
        left.append(finding)
    return left


# ---- silent ----
def class_node(entry):
    """The class statement of a method."""
    tree, line = CORE.parsed_repository_file(entry.file), function_node(entry).lineno
    around = [node for node in ast.walk(tree) if isinstance(node, ast.ClassDef) and node.lineno <= line <= node.end_lineno]
    return max(around, key=lambda node: node.lineno, default=None)


def names_made_in(body):
    """{name: what an import takes it from, None for any other value} of a try or its except at the level of the module."""
    names = {}
    for node in body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((alias.asname or alias.name.partition(".")[0], alias.name) for alias in node.names)
        elif isinstance(node, ast.Assign):
            names.update((target.id, None) for target in node.targets if isinstance(target, ast.Name))
        elif isinstance(node, ast.ClassDef):
            names[node.name] = None
    return names


def has_a_second_base(over, base, hierarchy):
    """try: from .file import File / except ImportError: File = dict. Without the package the class has only what stands in itself. The same name imported from
    another place is the same class."""
    leading, replaced = set(), set()   # the names of its bases that lead to the class with the other method: a mixin beside them does not matter
    for name in hierarchy.bases.get((over.file, over.owner), ()):
        place = hierarchy.find(name, over.file)
        if place is not None and (place == (base.file, base.owner) or (base.file, base.owner) in hierarchy.ancestors(*place)):
            leading.add(name.partition(".")[0])
    for node in CORE.parsed_repository_file(over.file).body:
        if isinstance(node, ast.Try):
            made = names_made_in(node.body)
            for others in map(names_made_in, (handler.body for handler in node.handlers)):
                replaced.update(name for name in leading if name in made and name in others and (others[name] is None or others[name] != made[name]))
    return bool(leading) and replaced == leading


def is_said_to_be_apart(over, base):
    """A comment or a description at one class names the other one and says in the same sentence that it is a copy on purpose."""
    for entry, other in ((over, base), (base, over)):
        name = re.compile(r"\b{}\b".format(re.escape(other.owner.rpartition(".")[2])))
        if name.search(CORE.read_text(entry.file) or "") and any(name.search(sentence) and says_kept_apart(sentence, name) for text in texts_at_class(entry) for sentence in END_OF_SENTENCE.split(text)):
            return True
    return False


def says_kept_apart(sentence, name):
    """intentionally duplicates the steps of Listed: the class stands behind the word for the copy. Not: Listed intentionally repeats the query."""
    return not SPEAKS_AGAINST.search(sentence) and any(name.search(sentence, match.start() + re.search("(?i)" + A_COPY, match[0]).start()) for match in COPY_ON_PURPOSE.finditer(sentence))


def texts_at_class(entry):
    """The comments directly above the class of a method and inside it, lines that follow each other as one; its description and the one of the method."""
    owner = class_node(entry)
    if owner is None:
        return
    first = min([owner.lineno, *(item.lineno for item in owner.decorator_list)])
    blocks, last = [], None
    for line, is_alone, words in comments_of(entry.file):
        if is_alone and last == line - 1:
            blocks[-1][1:] = [line, blocks[-1][2] + " " + words]
        else:
            blocks.append([line, line, words])
        last = line if is_alone else None
    yield from (words for start, end, words in blocks if start <= owner.end_lineno and (start >= first or end == first - 1))
    for node in (function_node(entry), owner):
        yield " ".join((ast.get_docstring(node) or "").split())


def comments_of(file_path):
    """(line, stands alone in it, text) of every comment."""
    try:
        for token in tokenize.generate_tokens(io.StringIO(CORE.read_text(file_path) or "").readline):
            if token.type == tokenize.COMMENT:
                yield token.start[0], not token.line[:token.start[1]].strip(), token.string.lstrip("#").strip()
    except (tokenize.TokenError, SyntaxError):   # what was read before counts
        return


# ---- a hint ----
def little_to_join(finding):
    """Why super() in the place of the equal lines saves next to nothing; "" when they do work."""
    over = function_node(finding.pair.own)
    region = finding.pair.match.region
    equal = list(statements_in(without_description(over), region.own_lines if region is not None else (over.lineno, over.end_lineno)))
    if not equal:
        return ""
    every = [node for one in equal for node in ast.walk(one) if isinstance(node, ast.stmt)]
    if over.name == "__init__" and all(map(only_keeps, every)):
        return "the constructor only keeps or hands on its arguments"
    is_part = [id(one) for one in equal] != [id(one) for one in without_description(over)]   # one of them may stand inside an if of this method
    are_short = all(one.end_lineno - one.lineno < LINES_OF_ONE for one in every)
    if len(every) == 1 and (is_part or are_short) or is_part and are_short and len(every) <= FEW_STATEMENTS:
        return "one statement is equal" if len(every) == 1 else "{} short statements are equal".format(len(every))
    return ""


def without_description(function):
    return function.body[1:] if ast.get_docstring(function, clean=False) is not None else function.body


def only_keeps(node):
    """self.name = name, super().__init__(name): nothing is worked out."""
    if isinstance(node, ast.Pass):
        return True
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return all(isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) for target in targets) and isinstance(node.value, (ast.Name, ast.Constant))
    call = node.value if isinstance(node, ast.Expr) else None
    if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute) or not isinstance(call.func.value, ast.Call):
        return False
    given = [getattr(item, "value", item) if isinstance(item, ast.Starred) else item for item in call.args] + [item.value for item in call.keywords]
    return getattr(call.func.value.func, "id", "") == "super" and all(isinstance(value, (ast.Name, ast.Constant)) for value in given)


def unused_side(over, base, hierarchy):
    """The class or the method the rule of unused code proves to be unused, on either side."""
    for entry in (over, base):
        unused = surely_unused(entry, hierarchy)
        if unused is not None and unused.kind in ("class", "method"):
            return unused
    return None
