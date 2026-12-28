"""Who a test signs in as, and whose rows it asks for: bert signs in and calls the address of an order that was made with owner=anna.

asks_for_row_of_another(node, helpers, shared)    True for such a test. shared: [(name, text)] of the values the tests of the file share
ROW_NOT_FOUND                                     pattern: with raises(Order.DoesNotExist), with assertRaises(Http404)"""
import re

from raccode.syntax import ast, attribute_chain, called_name, node_source

MAKES_PERSON = re.compile(r"\bcreate_(?:super|staff)?user\(|(?i:\b\w*(?:user|account|person)\w*?(?:factory|\.objects\.create|_model\(\)\.objects\.create|_model\(\)\.objects\.get_or_create|\.objects\.get_or_create)\w*\()"
                          r"|(?i:baker\.make\((?:\w+\.)?\w*user\w*\b)")
SIGN_IN_CALL = re.compile(r"\b(?:force_authenticate|force_login|login|login_user|authenticate|credentials)\(\s*(?:user(?:name)?\s*=\s*)?([\w.\[\]\"']+)")
SIGNS_IN_SHARED = re.compile(r"\b(?:force_authenticate|force_login)\(")
BEFORE_EACH_TEST = {"setUp", "asyncSetUp", "setup", "setup_method", "setUpTestData"}
NAME_IN_TEXT = re.compile(r"[A-Za-z_]\w*")
PLAIN_TEXT = re.compile(r"(?<![\w{])'[^'{}\n]*'|(?<![\w{])\"[^\"{}\n]*\"")   # reverse("order-page") names no order, f"/orders/{order.pk}/" does
ROW_NOT_FOUND = re.compile(r"[Rr]aises\([^)\n]*(?:(?:\.|\bObject)DoesNotExist|Http404)\b")   # not TemplateDoesNotExist
REFUSED, ANSWER = re.compile(r"\b40[34]\b|HTTP_40[34]"), re.compile(r"\b[2345]\d\d\b|HTTP_\d{3}")
REQUESTS = {"get", "post", "put", "patch", "delete", "head", "options", "generic"}
PEOPLE_STEPS = 3   # line -> its order -> the owner of the order


def asks_for_row_of_another(node, helpers, shared):
    """Every request of the test for a row of the other person is refused. One that is answered shows that the row may be seen, or that a later 404 is about a row
    that has gone; a row the test changes itself may be refused for its state; an id that is not there names no row."""
    values = {}
    for name, text in [*shared, *assigned_in([node, *helpers])]:
        values.setdefault(name, []).append(text)
    people = {name for name, texts in values.items() if any(MAKES_PERSON.search(text) and not SIGNS_IN_SHARED.search(text) for text in texts)}
    if len(people) < 2:
        return False
    text = node_source(node)
    named = names_outside_texts(text) & set(values)
    signed_in = {name for found in SIGN_IN_CALL.findall("\n".join([text, *map(node_source, helpers)])) for name in NAME_IN_TEXT.findall(found)} & people
    for clients in (named, BEFORE_EACH_TEST & set(values)):   # the client of a fixture, bert_client; then the one setUp() signs in
        signed_in = signed_in or {name for client in clients for value in values[client] for found in SIGN_IN_CALL.findall(value) for name in NAME_IN_TEXT.findall(found)} & people
    if not signed_in:
        return False
    answers = []
    for asked, is_refused in requests_of(node, helpers):
        rows = {name for name in asked & set(values) - people if not any(SIGNS_IN_SHARED.search(value) for value in values[name])}
        owners = [people_behind(name, values, people, PEOPLE_STEPS) for name in rows]
        if any(found and not found & signed_in for found in owners):
            rows |= {word for name in rows for value in values[name] for word in names_outside_texts(value)}   # url = reverse("order-page", args=[order.pk])
            answers.append(is_refused and not any(re.search(r"\b{}\.(?:save\(|delete\(|\w+ = )".format(re.escape(name)), text) for name in rows))
    return bool(answers) and all(answers)


def requests_of(node, helpers):
    """(names in the address and the data, is it refused) of each request of a test: client.get(...), or a call of a helper of the test file that makes one."""
    by_name = {helper.name: helper for helper in helpers if any(asks_the_program(item) for item in ast.walk(helper))}
    expected = {id(item) for block in ast.walk(node) if isinstance(block, (ast.With, ast.AsyncWith)) and any(ROW_NOT_FOUND.search(node_source(item.context_expr)) for item in block.items)
                for statement in block.body for item in ast.walk(statement)}
    steps = sorted((item for item in ast.walk(node) if isinstance(item, ast.stmt) and not hasattr(item, "body")), key=lambda item: item.lineno)
    for index, step in enumerate(steps):
        for call in ast.walk(step):
            helper = by_name.get(called_name(call)) if isinstance(call, ast.Call) else None
            if helper is not None or asks_the_program(call):
                given = " ".join(node_source(part) for part in [*call.args, *(word.value for word in call.keywords)])
                yield names_outside_texts(given), id(step) in expected or is_refused(step, steps[index + 1:], node_source(helper) if helper is not None else "")


def asks_the_program(node):
    chain = attribute_chain(node) if isinstance(node, ast.Call) else []
    return len(chain) > 1 and chain[-1] in REQUESTS and not {"objects", "_default_manager", "_base_manager"} & set(chain) and bool(node.args)


def is_refused(step, later, helper_text):
    """The first status the test compares the answer with: in the statement itself, in one that names the answer before the name gets another one, in the helper that asks."""
    kept, texts = answer_names(step), [node_source(step)]
    for item in later if kept else ():
        if kept & answer_names(item):
            break
        if kept & names_outside_texts(node_source(item)):
            texts.append(node_source(item))
    for text in [*texts, helper_text]:
        statuses = ANSWER.findall(PLAIN_TEXT.sub("", text))
        if statuses:
            return all(REFUSED.search(status) for status in statuses)
    return False


def answer_names(step):
    return {name.id if isinstance(name, ast.Name) else name.attr for target in getattr(step, "targets", ()) for name in ast.walk(target) if isinstance(name, (ast.Name, ast.Attribute))} - {"self"}


def names_outside_texts(text):
    return set(NAME_IN_TEXT.findall(PLAIN_TEXT.sub("", text)))


def assigned_in(functions):
    for function in functions:
        for item in ast.walk(function):
            if isinstance(item, ast.Assign):
                for target in item.targets:
                    name = target.id if isinstance(target, ast.Name) else target.attr if isinstance(target, ast.Attribute) else ""
                    if name:
                        yield name, node_source(item.value)


def people_behind(name, values, people, steps):
    """anna of order = Order.objects.create(owner=self.anna) and of line = Line.objects.create(order=order)."""
    found = set()
    for text in values.get(name, ()):
        words = names_outside_texts(text) - {name}
        found |= words & people
        if steps:
            for word in (words - people) & set(values):
                found |= people_behind(word, values, people, steps - 1)
    return found
