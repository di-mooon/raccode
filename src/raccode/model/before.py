"""The project as it was before a branch: the same files, only the changed ones with their old texts.

    old = model_before(model, {"app/views.py": "app/views.py", "app/new.py": None}, base.text)

It shares the texts and the summaries of the files that did not change, so it costs the reading of the changed ones and of what a rule asks about."""
from raccode.model.api import ProjectModel
from raccode.model.index import ModuleMap, ProjectFiles, parse_text, summarize


class _OldFiles(ProjectFiles):
    """changed: {old path: its text}; every other file is the one of the present project."""

    def __init__(self, present, files, changed):
        super().__init__(present.root, files, cache_dir=False)
        self.present, self.changed = present, changed

    def text(self, path):
        return self.changed[path] if path in self.changed else self.present.text(path)

    def _load_summaries(self):
        found = {path: self.present.summary(path) for path in self.files if path not in self.changed}
        for path, text in self.changed.items():
            tree = parse_text(text)
            if tree is not None:
                found[path] = summarize(tree, text)
        return found

    def files_with(self, word):
        found = {path for path in self.present.files_with(word) if path not in self.changed}
        return sorted(path for path in found | {path for path, text in self.changed.items() if word in text} if path in self._places)

    @property
    def _places(self):
        if not hasattr(self, "_known_places"):
            self._known_places = frozenset(self.files)
        return self._known_places


def model_before(model, changed_files, text_of):
    """changed_files: {path now: path before, None for a new file}; a removed file stands under its old path. text_of(path): the old text."""
    old_paths = {old for old in changed_files.values() if old and old.endswith(".py")}
    files = sorted((set(model.files) - set(changed_files)) | old_paths)
    before = ProjectModel(model.root, files, cache_dir=False)
    before.project = _OldFiles(model.project, files, {path: text_of(path) for path in old_paths})
    before.modules = ModuleMap(before.project)
    return before
