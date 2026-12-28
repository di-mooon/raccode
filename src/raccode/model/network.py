"""Which call waits for an answer of another machine: requests.post(), stripe.Charge.create(), a mail, a function of the project that does it."""
import re

from raccode.flow.api import last_name
from raccode.model.base import dotted_text, own_nodes, parameters_of
from raccode.syntax import ast

# by the module they come from
MODULES = {"requests", "httpx", "stripe", "openai", "anthropic", "paypalrestsdk", "braintree", "razorpay", "aiohttp"}
PLAIN_HTTP = {"requests", "httpx", "aiohttp"}
VERBS = {"get", "post", "put", "patch", "delete", "request", "send", "head"}
MAILS = {"django.core.mail.send_mail", "django.core.mail.send_mass_mail"}
# nothing is sent: stripe.Webhook.construct_event, httpx.Client(...), requests.Timeout
NOT_SENT = re.compile(r"construct_event$|\.[A-Z]\w*$|(^|\.)error\.")
ONLY_READS = re.compile(r"(^|[._])(get|head|retrieve|list|search|fetch|download|read|check|verify|validate|is|has|can|load|find|query|lookup|urlopen)(_\w*|$)|_(allowed|valid|status|exists)$")
LATER = {"save", "asave", "delay", "apply_async", "on_commit", "delay_on_commit"}
DEPTH = 3

SAME_WHEN_REPEATED = re.compile(r"(?:cancel|modify|update|delete|remove|put|disconnect|stop|void|revoke|sync|register|upsert|login|log_in|authenticate|get_token|refresh_token)(?![a-z])", re.I)
UNUSED_LATER = re.compile(r"Session\.create\b|create_(?:checkout_)?session\b", re.I)
DOTTED = re.compile(r"[A-Za-z_][\w.]*")


def waits(model, call, file, step=0):
    """(text of the call, "read", "change" or "mail") or None. Follows functions of the project."""
    name, last = _real_name(model, call, file), last_name(call.func)
    if last == "urlopen":
        return name, "read"
    if name in MAILS or last == "send" and _is_mail(model, call, file):
        return last, "mail"
    root = name.split(".")[0]
    if root in MODULES and "." in name:
        return None if NOT_SENT.search(name) or root in PLAIN_HTTP and last not in VERBS else (name, "read" if ONLY_READS.search(name) else "change")
    if step >= DEPTH or last in LATER:
        return None
    for target in model.resolve_call(call, file):
        found = _function_waits(model, target, step + 1) if getattr(target, "node", None) is not None else None
        if found:
            return "{} ({})".format(dotted_text(call.func) or last, found[0].split(" (")[0]), "read" if found[1] == "change" and ONLY_READS.search(last or "") else found[1]
    return None


def _real_name(model, call, file):
    """requests.post for http_client.post() after import requests as http_client; the text itself when it is a name of the project or a variable."""
    text = dotted_text(call.func) or ""
    found = model.resolve(call.func, file) if text else None
    name = getattr(found, "name", None)
    return name if isinstance(name, str) and getattr(found, "node", None) is None and "." in name else ""


def is_harmless_twice(text):
    """The first word of the called name says it: cancel_order(), stripe.Customer.modify(). The second call changes nothing more, or leaves an unused page of a payment behind."""
    return UNUSED_LATER.search(text) is not None or any(SAME_WHEN_REPEATED.match(name.rpartition(".")[2].lstrip("_")) for name in DOTTED.findall(text))


def _is_mail(model, call, file):
    """EmailMessage(...).send()"""
    found = model.type_of(call.func.value, file) if isinstance(call.func, ast.Attribute) else None
    return found is not None and found.kind == "instance" and str(found.name).startswith("django.core.mail.")


def _function_waits(model, info, step):
    kept = model.__dict__.setdefault("_facts", {}).setdefault("functions that wait", {})
    key = info.key, step   # near the end of the way less is seen
    if key not in kept:
        kept[key] = None   # a function that calls itself
        marks = " ".join(ast.unparse(item) for item in info.node.decorator_list)
        calls = [node for node in own_nodes(info.node) if isinstance(node, ast.Call)] if "cache" not in marks and "task" not in marks else []
        later = {id(item) for node in calls if last_name(node.func) in LATER for item in ast.walk(node)}
        names = {item.name for item in parameters_of(info.node)} - {"self", "cls"}
        for node in chosen_by_caller(info.node, names):   # if source.startswith("http"): the caller decides
            later |= {id(item) for item in ast.walk(node)}
        found = [waits(model, node, info.file, step) for node in calls if id(node) not in later]
        found = [item for item in found if item]
        kept[key] = next((item for item in found if item[1] != "read"), found[0] if found else None)
    return kept[key]


def chosen_by_caller(function, names):
    """Statements that run only for some values of the parameters."""
    for number, node in enumerate(function.body):   # if not source.startswith("http"): return ...; the rest is for addresses only
        if isinstance(node, ast.If) and isinstance(node.body[-1], ast.Return) and any(
                isinstance(item, ast.Call) and (last_name(item.func) == "isinstance" and item.args and getattr(item.args[0], "id", None) in names
                                                or last_name(item.func) == "startswith" and getattr(getattr(item.func, "value", None), "id", None) in names) for item in ast.walk(node.test)):
            yield from function.body[number + 1:]
    for node in own_nodes(function):
        if isinstance(node, ast.If) and any(isinstance(item, ast.Name) and item.id in names for item in ast.walk(node.test)):
            yield from node.body
            yield from node.orelse
