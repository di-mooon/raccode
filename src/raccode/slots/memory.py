"""Memory of a search over a whole project (slots/api.py). The trees of a big project with every answer about them take many gigabytes, so the search
works with models of its own that are let go between two files; what it learns about the project is kept as names, texts and line numbers only."""
import contextlib
import gc
import os
import sys
import time

from raccode.model.api import ProjectModel
from raccode.model.index import ModuleMap, ProjectFiles, parse_text

MAXIMUM_BLOCKS = 8_000_000   # objects of the interpreter on top of the facts that stay: up to 700 MB of trees, scopes and types
LAST_TREES = 40
ASKED_AGAIN = 16   # the interpreter counts its objects by going through all of them: once in so many files
LARGEST_TEXT = 2_000_000   # a longer module is a table of data (codes of all ports, recorded answers): its tree alone takes one or two gigabytes


class _FewTrees(ProjectFiles):
    """kept: how many trees stay, the ones asked for last; None for all."""

    def __init__(self, root, files, kept):
        super().__init__(root, files, cache_dir=False)
        self.kept = kept

    def tree(self, path):
        if path in self._trees:
            tree = self._trees[path] = self._trees.pop(path)
            return tree
        text = self.text(path)
        tree = self._trees[path] = parse_text(text) if len(text) <= LARGEST_TEXT else None
        while self.kept is not None and len(self._trees) > self.kept:
            del self._trees[next(iter(self._trees))]
        return tree


class _Files(_FewTrees):
    """The files of another model with trees of their own: letting them go takes nothing from the rules that use the other model."""

    def __init__(self, whole, kept=None):
        super().__init__(whole.root, whole.files, kept)
        self.whole = whole

    @property
    def summaries(self):
        return self.whole.summaries

    def text(self, path):
        return self.whole.text(path)

    def files_with(self, word):
        return self.whole.files_with(word)


def light_model(root):
    """A model for a run that asks for nothing else: the summaries of a project of 170 MB are made without holding its trees."""
    model = ProjectModel(root, cache_dir=False)
    model.project = _FewTrees(model.root, model.files, 1)
    model.modules = ModuleMap(model.project)
    return model


def own_model(model, kept=None):
    """A model of the same project that shares what holds no tree: texts, summaries, names of the modules."""
    own = ProjectModel(model.root, model.files)
    own.project, own.modules = _Files(model.project, kept), model.modules
    return own


class Allowance:
    """How much text each step of a search may read. It counts characters and not seconds: one change gets one report on a slow and on a busy machine too.
    characters: {step: how many}, None or no entry for no limit. When the files of a step are more than that, the ones nearest to the change are read.
    change: {file: its changed lines, None for all}. seconds: the emergency brake, far behind the time the allowed text takes.
    missed: {step: files it did not get to}, is_stopped: by the brake; both for the report."""

    def __init__(self, characters=None, change=None, seconds=None):
        self.characters, self.change, self.seconds = characters or {}, change or {}, seconds
        self.missed, self.is_stopped, self._start = {}, False, time.monotonic()

    def is_over(self):
        return self.seconds is not None and time.monotonic() - self._start > self.seconds

    def within(self, files, step, text):
        """The files the step may read, in the order given; what is left out is noted. text(file): what the file holds."""
        files = self._allowed(list(files), step, text)
        for position, file in enumerate(files):
            if self.is_over():
                self.is_stopped = True
                self.missed.setdefault(step, []).extend(files[position:])
                return
            yield file

    def _allowed(self, files, step, text):
        left = self.characters.get(step)
        if left is None:
            return files
        sizes = {file: len(text(file)) for file in files}
        if sum(sizes.values()) <= left:
            return files
        chosen = set()
        for file in sorted(files, key=self._distance):
            if sizes[file] <= left:
                chosen.add(file)
                left -= sizes[file]
        self.missed.setdefault(step, []).extend(file for file in files if file not in chosen)
        return [file for file in files if file in chosen]

    def _distance(self, file):
        """Changed files first, the most changed one before the others; then by the folders between the file and the nearest changed one."""
        if file in self.change:
            lines = self.change[file]
            return 0, -len(lines) if lines is not None else 0, file
        folder = file.split("/")[:-1]
        ways = [len(folder) + len(other) - 2 * len(os.path.commonprefix([folder, other])) for other in (name.split("/")[:-1] for name in self.change)]
        return 1, min(ways, default=0), file


@contextlib.contextmanager
def collected_by_budget():
    """The collector of the interpreter goes through all kept trees again and again and frees little: here the budget says when it runs."""
    if not gc.isenabled() or not sys.getallocatedblocks():   # 0: this interpreter does not count, so nothing else would call it
        yield
        return
    gc.disable()
    gc.freeze()   # what is there now stays: a collection does not go through it
    try:
        yield
    finally:
        gc.unfreeze()
        gc.enable()


class Budget:
    """Says when it is time to let go."""

    def __init__(self, blocks=MAXIMUM_BLOCKS):
        self.blocks, self._start, self._asked = blocks, None, 0

    def is_spent(self):
        self._asked += 1
        if self._start is not None and self._asked % ASKED_AGAIN and self.blocks > 0:   # a negative number: after each file
            return False
        now = sys.getallocatedblocks()   # 0 where the interpreter does not count: then nothing is let go
        if self._start is None:
            self._start = now
        return now - self._start > self.blocks

    def start_again(self):
        gc.collect()   # definitions, scopes and the model point at each other
        if not gc.isenabled():   # collected_by_budget(): what is left are the facts that stay
            gc.freeze()
        self._start = sys.getallocatedblocks()
