"""What hangs on some lines of the code, by general signs of Python code: such findings come first."""
import ast
import re

ACCESS = "who may do this"
REMOVAL = "what is deleted"
MONEY = "exact sums"
STATE = "what is saved"
ORDER = (ACCESS, REMOVAL, MONEY, STATE)

ACCESS_NAMES = re.compile(r"(?:PermissionDenied|PermissionError|Forbidden|Unauthorized|NotAuthenticated|AuthenticationFailed|HttpResponseForbidden|"
                          r"HTTP_40[13]_\w+|has(?:_\w+)?_perms?|has(?:_\w+)?_permissions?|check(?:_\w+)?_permissions?|permission_classes|"
                          r"is_authenticated|is_superuser|is_staff|check_password|login_required|permission_required)$")
REMOVAL_CALL = re.compile(r"(?:.*\.)?delete$|(?:os|shutil)\.(?:remove|unlink|rmdir|removedirs|rmtree)$|.*\.unlink$|.*\.(?:drop_table|drop_all|truncate)$", re.DOTALL)
MONEY_CALL = re.compile(r"(?:decimal\.)?Decimal$|.*\.quantize$", re.DOTALL)
STATE_CALL = re.compile(r".*\.(?:save|bulk_create|bulk_update|get_or_create|update_or_create|commit|executemany)$|"
                        r".*(?:\bobjects|\.filter\(.*\)|\.exclude\(.*\)|\.all\(\)|session|queryset)\.(?:create|update|add|merge)$", re.DOTALL)
REFUSING_CALL = re.compile(r"(?:.*\.)?(?:abort|HTTPException|HttpError|HTTPError)$", re.DOTALL)
SQL_CALL = re.compile(r"(?:.*\.)?(?:execute|executemany|executescript|raw|text)$", re.DOTALL)
SQL_REMOVAL, SQL_STATE = re.compile(r"\s*(?:DELETE|DROP|TRUNCATE)\b", re.IGNORECASE), re.compile(r"\s*(?:INSERT|UPDATE|MERGE|REPLACE)\b", re.IGNORECASE)
CALLS = ((REMOVAL, REMOVAL_CALL), (MONEY, MONEY_CALL), (STATE, STATE_CALL))


def signs_of(node):
    if isinstance(node, (ast.Name, ast.Attribute)) and ACCESS_NAMES.match(node.id if isinstance(node, ast.Name) else node.attr):
        yield ACCESS
    elif isinstance(node, ast.keyword) and node.arg in ("status", "status_code") and isinstance(node.value, ast.Constant) and node.value.value in (401, 403):
        yield ACCESS
    elif isinstance(node, ast.Call):
        name = ast.unparse(node.func)
        yield from (what for what, pattern in CALLS if pattern.match(name))
        first = next((inner.value for inner in ast.walk(node.args[0]) if isinstance(inner, ast.Constant)), None) if node.args else None
        if REFUSING_CALL.match(name) and first in (401, 403):
            yield ACCESS
        if SQL_CALL.match(name) and isinstance(first, str):
            yield from (what for what, pattern in ((REMOVAL, SQL_REMOVAL), (STATE, SQL_STATE)) if pattern.match(first))


def what_hangs_on(function, lines=None):
    """The weightiest of ORDER that these lines of the function decide or do, "" for none. lines: None for the whole function."""
    found = {sign for statement in function.body for node in ast.walk(statement)
             if lines is None or getattr(node, "lineno", getattr(getattr(node, "value", None), "lineno", 0)) in lines for sign in signs_of(node)}
    return next((what for what in ORDER if what in found), "")


def weight_of(what):
    return ORDER.index(what) if what in ORDER else len(ORDER)
