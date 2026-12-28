"""The project model all rules of one run share: built at the first question, forgotten when the next run starts.

    model = project_model()
    node_in_model(node, file)     the node of the model's tree at the place of a node of another parse of the same file
    keep_branch(lines, is_whole)   the lines the branch changed; is_in_branch(file, line) asks for them, False in a check of the whole project
    files_with(text, mask)        the files of the repository that hold the text, new ones too
    call_arguments(function, call)   parameter name -> the value the call gives it"""
import ast
import gc
import os
import sys

from raccode.core import run_git, searched_scopes
from raccode.index import forget_notes, keep_parsed_text, parsed_repository_file
from raccode.model.api import ProjectModel
from raccode.model.base import all_nodes
from raccode.syntax import forget_nodes

KEPT_MEGABYTES = 150   # of trees between two parts of a run
FILE_MEGABYTES = 300   # between two files, less by the share of a giant project
MOST_FILES = 2   # a table with an entry for every node of a file is several times the file: only those of the last files stay
_kept = {}
SHORTAGES_BEFORE_END, _shortages = 2, [0]   # one may be a single huge file


class ModelTooBig(MemoryError):
    """The model did not fit into the memory twice: nobody tries it a third time in this run."""


def project_model():
    """The model of the repository the checks run in. A run whose rules never ask pays nothing."""
    if _shortages[0] >= SHORTAGES_BEFORE_END:
        raise ModelTooBig
    if "model" not in _kept or _kept["model"].root != os.getcwd():
        _kept["model"] = ProjectModel(".", parse=parsed_repository_file)
        keep_parsed_text(_kept["model"].project.share)
    return _kept["model"]


def node_place(node):
    return type(node), node.lineno, node.col_offset, node.end_lineno, node.end_col_offset


def node_in_model(node, file):
    placed = _kept.setdefault("placed", {})
    if file not in placed:
        while len(placed) >= MOST_FILES:
            del placed[next(iter(placed))]
        placed[file] = {node_place(item): item for item in all_nodes(project_model().tree(file) or ast.Module([], []))
                        if isinstance(item, (ast.expr, ast.stmt))}
    return placed[file].get(node_place(node))


def files_with(text, *masks):
    kept = _kept.setdefault("files_with", {})
    if (text, masks) not in kept:
        kept[text, masks] = sorted({file for scope in searched_scopes() for file in (
            run_git(["grep", *scope, "-l", "-I", "-F", "-e", text, "--"] + list(masks)) or "").splitlines()})
    return kept[text, masks]


def call_arguments(function, call):
    parameters = [parameter.name for parameter in function.parameters if parameter.kind not in ("vararg", "kwarg")]
    if function.cls is not None and not function.is_static:
        parameters = parameters[1:]
    found = {} if any(isinstance(item, ast.Starred) for item in call.args) else dict(zip(parameters, call.args))
    found.update({word.arg: word.value for word in call.keywords if word.arg})
    return found


def keep_branch(changed_lines_by_file, is_whole):
    _kept["branch"] = {} if is_whole else changed_lines_by_file


def is_in_branch(file, line):
    return line in _kept.get("branch", {}).get(file, ())


def let_old_trees_go(repository_index):
    """Between two files of a giant project: a class with a thousand subclasses loads all their files, and they would stay to the end."""
    model = _kept.get("model")
    if model is not None and model.project.share < 1 and model.project.is_above(FILE_MEGABYTES):
        model.relax(FILE_MEGABYTES)
        model.types.forget_all_but(model.project.loaded)
        _kept.pop("placed", None)
        repository_index.query_facts = None   # knows nodes by their address
        forget_nodes()
        gc.collect()


def let_trees_go(repository_index=None):
    """Between two parts of a run that read other files: what the first one kept at the trees would stay beside what the next one reads."""
    if "model" in _kept:
        _kept["model"].relax(KEPT_MEGABYTES)
    _kept.pop("placed", None)
    if repository_index is not None:
        repository_index.query_facts = None   # knows nodes by their address: another node may stand there now
    gc.collect()


def forget_half_learned(repository_index=None):
    """A check was stopped in the middle: an answer the model had begun to work out would be taken for a whole one."""
    branch = _kept.get("branch")
    _kept.clear()
    if branch is not None:
        _kept["branch"] = branch
    if repository_index is not None:
        repository_index.query_facts = None
    for name, module in list(sys.modules.items()):   # some hold nodes of the trees that go here, and tables of a tree hang on it: one may be half filled
        if name.startswith(__package__ + "."):
            for value in list(vars(module).values()):
                for kept in (value, *vars(value).values()) if isinstance(value, type) else (value,):
                    if callable(getattr(kept, "cache_clear", None)):
                        kept.cache_clear()
    forget_nodes()


def memory_was_short(repository_index=None):
    """A check has met a MemoryError: what the model holds goes, the checks that do without it go on."""
    _shortages[0] += 1
    forget_half_learned(repository_index)
    if _shortages[0] <= SHORTAGES_BEFORE_END + 1:   # it goes through all that is kept, and without a model there is little to free
        gc.collect()


def forget_model():
    """A new run: the files may have changed since the last one."""
    _kept.clear()
    _shortages[0] = 0
    forget_notes()
