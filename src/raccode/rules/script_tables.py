"""The same list of texts under two names in JavaScript and TypeScript: a text added to one of them is missing in the other."""
import re

from raccode.core import CHECK, is_silent_rule
from raccode.rules.script_constants import script_facts, script_files_with, is_read_script, names_values
from raccode.script_modules import script_modules

SAME_VALUES = "DUPLICATE_CONSTANT/same-script-values"
LEAST_TEXTS = 3   # two texts are equal by chance
CHOSEN_ORDER_PATTERN = re.compile(r"(?:^|_)(?:ORDER|PRIORITY|RANKING)$|(?:^|[a-z])(?:Order|Priority|Ranking)$|^(?:order|priority|ranking)$")   # not ORDER_STATES


def are_equal(own, other):
    """Two objects give the same names to the same texts; of an object and a list the texts are compared, when its names only repeat them."""
    if own.kind == other.kind == "object":
        return own.members == other.members
    return set(own.members.values()) == set(other.members.values()) and all(names_values(one) for one in (own, other) if one.kind == "object")


def list_name(name):
    return re.sub(r"[^a-z0-9]", "", name.lower()).rstrip("s")


def takes_from(path, other_path):
    """They are parts of one package, or the module imports something of the other's package already: two programs may keep a list each."""
    modules = script_modules()
    folder = modules.package_folder(other_path)
    return modules.package_folder(path) == folder or any(modules.package_folder(one) == folder for one in modules.imports(path))


def is_one_list(path, own, other_path, other):
    """Equal texts prove nothing (three features have small, medium and large). It is one list when the two have one name and one module offers it,
    or when one is an array of the texts of a type that its module declares or imports: the compiler does not say that a text is missing."""
    modules = script_modules()
    if any(one.kind == "array" and CHOSEN_ORDER_PATTERN.search(one.name) for one in (own, other)) and own.kind != other.kind:
        return False   # RISK_ORDER: somebody has to choose the place of a new text, the type cannot give it
    is_list_of_type = "array" in (own.kind, other.kind) and own.kind != other.kind and "object" not in (own.kind, other.kind)
    if path == other_path:
        return is_list_of_type
    if modules.are_mirrored(path, other_path):
        return False
    if not takes_from(path, other_path) and not takes_from(other_path, path):
        return False
    is_offered = own.name in script_facts(path).exported or other.name in script_facts(other_path).exported
    if not is_offered:
        return False
    array_path, type_path = (path, other_path) if own.kind == "array" else (other_path, path)
    return list_name(own.name) == list_name(other.name) or is_list_of_type and type_path in modules.imports(array_path)


def check_same_tables(file_path, source_text, changed_lines, findings):
    if is_silent_rule(SAME_VALUES) or not is_read_script(file_path) or file_path not in script_modules().files:
        return
    from raccode.clones.script import missing_packages
    if missing_packages():
        return
    for own in script_facts(file_path).tables:
        texts = set(own.members.values())
        if len(texts) < LEAST_TEXTS or changed_lines.isdisjoint(range(own.line, own.end_line + 1)):
            continue
        for path in script_files_with(max(sorted(texts), key=len)):
            other = next((one for one in script_facts(path).tables if (path, one.line) != (file_path, own.line) and are_equal(own, one)
                          and is_one_list(file_path, own, path, one)), None)
            if other is None or path == file_path and other.line > own.line:
                continue
            is_offered = other.name in script_facts(path).exported or path == file_path
            findings.add(CHECK, file_path, own.line, "DUPLICATE_CONSTANT",
                         "{} repeats the {} texts of {} ({}:{}): a text added to one of them is missing in the other.".format(own.name, len(texts), other.name, path, other.line),
                         "make one of the two from the other{}".format("" if path == file_path else ": import {} from {}{}".format(
                             other.name, path, "" if is_offered else " (export it there)")), sub_rule="same-script-values")
            break
