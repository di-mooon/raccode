"""Methods whose name or decorator looks like the work of a framework, and nobody calls them (UNUSED_NEW_CODE): validate_x of a serializer without a
field x, a static method, a property or a get_x() of a class of the project that nothing reads.

A name that stands once in the project is not enough here: a framework calls methods by their names. framework_calls knows which; where it does not know,
nothing is said."""
import re

from raccode import outside_callers
from raccode.core import CHECK, finding_rule_id, is_silent_rule, read_text, sub_rule_of
from raccode.index import parsed_repository_file
from raccode.model.base import ExternalClass
from raccode.model.framework_calls import NOBODY, call_answer
from raccode.names.api import name_checks
from raccode.shapes import body_without_docstring
from raccode.shared import project_model
from raccode.surely_unused import KEPT_WORDS, MAYBE_LIBRARY, NO_IMPORTER, NO_METHOD_CALLED, SET_OF_NAMES, UNFINISHED_PATTERN, doubt_about_place, is_named_elsewhere, open_doubt
from raccode.syntax import ast

HOOK, MEMBER = "hook", "member"   # the forms, see SUB_RULES_BY_FORM
# nothing in the code speaks of a caller outside, one is only not ruled out. Any other doubt names a reader (a package offers it, a library gets the object)
DOUBTS_WORTH_TELLING = {MAYBE_LIBRARY, NO_IMPORTER, NO_METHOD_CALLED, SET_OF_NAMES}
ARCHIVE_FOLDER_PATTERN = re.compile(r"(^|/)archived/", re.IGNORECASE)
NAMES_OF_LIBRARIES = {"django": "Django", "djangorestframework": "Django REST framework"}


def report_members(members, findings, told=None):
    """members: (file, line, name, kind) of methods whose name stands nowhere else in the project."""
    if is_silent_rule("UNUSED_NEW_CODE/unused-hook") and is_silent_rule("UNUSED_NEW_CODE/unused-member"):
        return
    for file_path, line, name, _kind in members:
        answer = answer_about(file_path, line, name)
        if answer is None:
            continue
        form, message, advice = answer
        sub_rule = sub_rule_of("UNUSED_NEW_CODE", form)
        if is_silent_rule("UNUSED_NEW_CODE/" + sub_rule):
            continue
        findings.add(CHECK, file_path, line, "UNUSED_NEW_CODE", message, advice, sub_rule=sub_rule)
        if told is not None:
            told.add(file_path)


def answer_about(file_path, line, name):
    """(form, the message, the advice), None when somebody may call it."""
    class_node, method = outside_callers.method_at(parsed_repository_file(file_path), line, name)
    info = project_model().class_by_name(file_path, class_node.name) if class_node is not None else None
    if info is None or outside_callers.is_second_name(method) or outside_callers.takes_members_by_name(class_node, parsed_repository_file(file_path)):
        return None
    if is_table_of_unread_base(info):
        return answer_for_member(file_path, line, name)
    answer = call_answer(info.own_methods[name]) if name in info.own_methods else None
    if answer is None or answer.verdict != NOBODY:
        return None
    if not answer.library or answer.library == "python":
        return answer_for_member(file_path, line, name)
    if doubt_about_place(file_path, line, name, "method") or not is_named_elsewhere(class_node.name) and not class_node.decorator_list:
        return None
    if answer.reason.startswith("no class above"):
        return HOOK, "new method {} of {} is not used anywhere in the repository (git grep), and {} calls no method of this name.".format(name, class_node.name, NAMES_OF_LIBRARIES.get(answer.library, answer.library)), \
            "delete it, or call it where the task needs it"
    meant = name_checks(project_model()).field_of_hook(info, name)
    message = "new method {} of {} is never called: {}, and no other place of the repository names it (git grep){}.".format(
        name, class_node.name, answer.reason, "; the field is " + meant if meant else "")
    return HOOK, message, "give it the name of the field it is meant for, or delete it"


def join_hooks(findings):
    """UNKNOWN_MEMBER/hook-name says the same of a method: one place gives one finding."""
    told = {finding[1:3] for finding in findings.findings if finding_rule_id(finding) == "UNUSED_NEW_CODE/unused-hook"}
    if told:
        findings.findings = [finding for finding in findings.findings if finding_rule_id(finding) != "UNKNOWN_MEMBER/hook-name" or finding[1:3] not in told]


def is_table_of_unread_base(info):
    """db.Model of an SQLAlchemy() made in the project: nobody can read the base, but it calls no method of a table by a name it does not have."""
    bases = [(base, node) for item in info.mro if not isinstance(item, ExternalClass) for base, node in zip(item.bases, item.node.bases) if base is None]
    return bool(bases) and all(isinstance(node, ast.Attribute) and node.attr == "Model" for _base, node in bases) and not project_model().subclasses(info)


def answer_for_member(file_path, line, name):
    """The way of unused-method for a method that one leaves out because of its name or decorator."""
    class_node, method = outside_callers.method_at(parsed_repository_file(file_path), line, name)
    if outside_callers.is_offered_to_others(file_path, line, name) or not is_named_elsewhere(class_node.name):   # nobody uses the class: that is said of the class
        return None
    doubt = open_doubt(file_path, line, name, "method")
    message = "new method {} is not used anywhere in the repository (git grep)".format(name)
    if doubt in DOUBTS_WORTH_TELLING:
        if is_left_so(file_path, class_node, method):
            return None
        return MEMBER + "-hint", "{}; not proven dead: {}.".format(message, doubt), "check that nothing outside the code calls it, then delete it"
    return (MEMBER, message + ".", "delete it, or call it where the task needs it") if not doubt else None


def is_left_so(file_path, class_node, method):
    """The author knows that nobody calls it: old code in an archive, work put off for later, a word beside the def that says for whom it is kept."""
    own_line = (read_text(file_path) or "").split("\n")[method.lineno - 1]
    body = body_without_docstring(method)
    return bool(ARCHIVE_FOLDER_PATTERN.search(file_path) or UNFINISHED_PATTERN.search(ast.get_docstring(class_node) or "")
                or any(pattern.search(own_line.partition(" #")[2]) for pattern, _doubt in KEPT_WORDS)
                or len(body) == 1 and isinstance(body[0], ast.Raise) and "NotImplementedError" in ast.unparse(body[0]))
