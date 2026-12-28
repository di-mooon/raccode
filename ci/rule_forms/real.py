"""A true finding of a real project as a starting point: the file, what it imports, the files its text names, who uses it.

The rules ask the whole project for facts; a slice of at most MAX_FILES files answers fast. A finding the slice does not
show is told as "not in the slice" and says nothing about the rule."""
import ast
import json
import os
import re
import subprocess
from collections import defaultdict, namedtuple
from pathlib import Path

Place = namedtuple("Place", "root path line text")
MAX_FILES = 120
MAX_BYTES = 400000
MAX_USERS = 40


def places_from(file_name):
    """JSON lines: {"project": folder, "path": file in it, "line": number, "text": what the finding says (it may be missing)}."""
    rows = [json.loads(line) for line in Path(file_name).read_text(encoding="utf-8").splitlines() if line.strip()]
    return [Place(str(Path(row["project"]).expanduser()), row["path"], int(row["line"]), row.get("text", "")) for row in rows]


def git_lines(root, *arguments):
    done = subprocess.run(["git", "--no-optional-locks", "-c", "core.quotepath=off"] + list(arguments), cwd=root, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")
    return [line for line in done.stdout.split("\n") if line and '"' not in line]


class Project:
    """The Python files of one project by the ends of their import names."""

    def __init__(self, root):
        self.root = root
        self.names = set(git_lines(root, "ls-files"))
        self.by_module = defaultdict(list)
        for name in sorted(self.names):
            if name.endswith(".py"):
                parts = name[:-3].split("/")
                parts = parts[:-1] if parts[-1] == "__init__" else parts
                for start in range(len(parts)):
                    self.by_module[".".join(parts[start:])].append(name)

    def read(self, name):
        full = os.path.join(self.root, name)
        if os.path.islink(full) or not os.path.isfile(full) or os.path.getsize(full) > MAX_BYTES:
            return None
        try:
            return Path(full).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            return None

    def imported(self, name, text):
        """Files of the project that a file imports."""
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            return []
        found, folder = [], name.split("/")[:-1]
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level:
                base = "/".join(folder[:len(folder) - node.level + 1] + (node.module or "").split(".")).strip("/")
                wanted = [base + ".py", base + "/__init__.py"] + ["{}/{}.py".format(base, alias.name) for alias in node.names]
                found += [item for item in wanted if item in self.names]
                continue
            modules = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom):
                modules = [node.module] + ["{}.{}".format(node.module, alias.name) for alias in node.names]
            for module in modules:
                hits = self.by_module.get(module, [])
                if hits and ("." in module or len(hits) == 1):
                    found.append(max(hits, key=lambda item: len(os.path.commonprefix([item, name]))))
        return list(dict.fromkeys(found))

    def slice_of(self, place, steps, with_users):
        """{path: text}; None when the file cannot be read."""
        files = {place.path: self.read(place.path)}
        if files[place.path] is None:
            return None
        pending = [place.path]
        for _ in range(steps):
            fresh = []
            for name in pending:
                for other in self.imported(name, files[name]):
                    text = self.read(other) if other not in files and len(files) < MAX_FILES else None
                    if text is not None:
                        files[other] = text
                        fresh.append(other)
            pending = fresh
        more = [name for name in re.findall(r"[\w./-]+\.\w+", place.text) if name in self.names]
        if with_users:
            more += git_lines(self.root, "grep", "-lw", Path(place.path).stem, "--", "*.py")[:MAX_USERS]
        for name in more:
            text = self.read(name) if name not in files else None
            if text is not None:
                files[name] = text
        for name in list(files):   # the packages of the slice
            parts = name.split("/")[:-1]
            for end in range(1, len(parts) + 1):
                package = "/".join(parts[:end]) + "/__init__.py"
                if package in self.names and package not in files:
                    files[package] = self.read(package) or ""
        return files

    def slices(self, place):
        """Slices that grow, the smallest first."""
        for steps, with_users in ((1, False), (2, False), (2, True)):
            files = self.slice_of(place, steps, with_users)
            if files is None:
                return
            yield files
