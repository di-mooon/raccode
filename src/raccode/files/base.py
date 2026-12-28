"""The files of the base commit for the rules of files/api.py: what they found before the branch."""
import os
import posixpath
import re
import subprocess
import tempfile
from pathlib import Path

from raccode.core import base_tree_files, read_base_version
from raccode.files.project import IgnoredPaths, ProjectFiles


class BaseProject(ProjectFiles):
    """The repository as the base commit has it. Only the files that differ are read from git; of the others head, the project
    of the branch, has the text and the parsed content already."""

    def __init__(self, root, base_commit, changed_paths, head=None):
        self.base_commit = base_commit
        self.head = head
        self.changed_paths = changed_paths
        self.ignore_folder = None
        super().__init__(root, base_tree_files(base_commit))

    def __enter__(self):
        return self

    def __exit__(self, *_error):
        self.close()   # before its folder goes: Windows does not remove a folder a process uses
        if self.ignore_folder is not None:
            self.ignore_folder.cleanup()

    def read(self, path):
        return read_base_version(self.base_commit, path) if path in self.changed_paths else super().read(path)

    def text(self, path):
        return super().text(path) if self.head is None or path in self.changed_paths else self.head.text(path)

    def _read(self, kind, path, reader, errors):
        if self.head is None or path in self.changed_paths:
            return super()._read(kind, path, reader, errors)
        return self.head._read(kind, path, reader, errors)

    def text_blocks(self, path):
        if path not in self.changed_paths:
            return super().text_blocks(path)
        text = read_base_version(self.base_commit, path) or ""
        return () if "\0" in text[:8000] else (text,)

    def ignored_paths(self):
        if any(posixpath.basename(path) == ".gitignore" for path in self.changed_paths):
            return IgnoredPaths(self.folder_with_base_ignores(), environment_without_repository())
        return super().ignored_paths()

    def git(self, *arguments, given=None):
        if arguments[0] != "grep":
            return super().git(*arguments, given=given)
        words = [word for word in arguments if word != "--untracked"]
        place = words.index("--") if "--" in words else len(words)
        output = super().git(*words[:place], self.base_commit, *words[place:])
        return re.sub("^" + re.escape(self.base_commit) + ":", "", output, flags=re.MULTILINE)

    def folder_with_base_ignores(self):
        """git takes .gitignore from the disk, the branch changed one: an empty repository with those of the base."""
        if self.ignore_folder is None:
            self.ignore_folder = tempfile.TemporaryDirectory(prefix="review-base-", ignore_cleanup_errors=True)
            folder = Path(self.ignore_folder.name)
            subprocess.run(["git", "init", "-q", str(folder)], capture_output=True, check=False, env=environment_without_repository())
            for path in self.files:
                if posixpath.basename(path) == ".gitignore":
                    (folder / path).parent.mkdir(parents=True, exist_ok=True)
                    (folder / path).write_bytes((self.text(path) or "").encode("utf-8"))   # its own line ends
        return self.ignore_folder.name


def environment_without_repository():
    """A git hook sets GIT_DIR: git init would write to the configuration of that repository, not to the new folder."""
    return {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
