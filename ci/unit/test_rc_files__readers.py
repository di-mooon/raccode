"""files/*.py: reading YAML, shell, Dockerfile, TOML, requirements, .env, Makefile, nginx with line numbers."""
import subprocess
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

import yaml

from load_modules import load

rc_files_docker = load("src/raccode/files/docker.py")
manifests = load("src/raccode/files/manifests.py")
files_base = load("src/raccode/files/base.py")
files_project = load("src/raccode/files/project.py")
rc_files_shell = load("src/raccode/files/shell.py")
rc_files_yaml = load("src/raccode/files/yaml.py")
from raccode.files import shell
from raccode.files.yaml import YamlError, read_yaml


def dedent(text):
    return textwrap.dedent(text).lstrip("\n")


class Yaml(unittest.TestCase):
    def test_line_ends_only_yaml_knows(self):
        text = "a: x # one\u2028b\nc:\n  - d # \x85 \x85\ne: |\n  f\u2029g"
        root = read_yaml(text)[0]
        self.assertEqual([("a", 1), ("c", 2), ("e", 4)], [(key.text, key.line) for key, _value in root.pairs()])

    def test_not_yaml_is_an_error_of_the_file(self):
        for loader in (yaml.SafeLoader, getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
            with mock.patch.object(rc_files_yaml, "LOADER", loader):
                for text in ('a: "\\UFFFFFFFF"\n', "a:\n\tb: 1\n", "a: [1\n"):
                    self.assertRaises(YamlError, read_yaml, text)
                self.assertEqual("1", read_yaml("a: 1\t# x\nb: 2\n")[0].scalar("a"))

    def test_same_without_the_c_loader(self):
        # a PyYAML wheel may come without the C loader: the result does not depend on it
        text = "---\n# empty\n---\na: &x\n  - 1\n  - !reference [b, c]\nd: *x\ne: |\n  one\n  two\nf:\ng: ''\n"

        def dump(node):
            children = node.items if node.is_sequence else [one for pair in node.own_pairs for one in pair] if node.is_mapping else ()
            return node.line, node.kind, node.text, node.style, node.tag, tuple(node.text_lines), [dump(one) for one in children]
        found = []
        for loader in (yaml.SafeLoader, getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
            with mock.patch.object(rc_files_yaml, "LOADER", loader):
                found.append([dump(one) for one in read_yaml(text)])
        self.assertEqual(1, len(found[0]))   # an empty document is not returned
        self.assertEqual(found[0], found[1])

    def test_values_and_lines(self):
        root = read_yaml(dedent("""
            base: &base   # a comment
              image: "a:1"
              ports: [80, '443']
            web:
              <<: *base
              image: b
              command: |
                one
                two
        """))[0]
        web = root.get("web")
        self.assertEqual(["80", "443"], web.get("ports").strings())
        self.assertEqual(("b", 6), (web.scalar("image"), web.get("image").line))
        self.assertEqual([(8, "one"), (9, "two")], web.get("command").text_lines)

    def test_documents_and_flow(self):
        documents = read_yaml("a: {b: [1, 2], c: 'x y'}\n---\n- d: e\n  f: >-\n    g\n    h\n")
        self.assertEqual("x y", documents[0].path("a", "c").text)
        self.assertEqual("g h", documents[1].items[0].scalar("f"))

    def test_says_what_it_cannot_read(self):
        with self.assertRaises(YamlError) as caught:
            read_yaml("a: 1\nb: {% if x %}\n")
        self.assertEqual(2, caught.exception.line)


class Shell(unittest.TestCase):
    def test_commands(self):
        script = rc_files_shell.read_shell(dedent("""
            X=1 make -C "$DIR" all && echo done
            if test -f a; then cat <<EOF > out
            text $Y
            EOF
            fi
        """), 10)
        self.assertTrue(script.is_complete)
        self.assertEqual(["make", "echo", "test", "cat"], [command.name for command in script.commands])
        self.assertEqual([10, 10, 11, 11], [command.line for command in script.commands])

    def test_not_complete(self):
        self.assertFalse(rc_files_shell.read_shell("if true; then echo 'x", 1).is_complete)

    def test_start_of_a_case_is_found_at_once(self):
        started = time.monotonic()
        self.assertIsNone(shell.CASE_START.match("case " + "a" * 26 + " of"))
        self.assertLess(time.monotonic() - started, 0.5)
        for text in ('case $1 in', 'case "$a b"$c in', "case 'x y' in", "case ${name%.*} in"):
            self.assertTrue(shell.CASE_START.match(text), text)


class Dockerfiles(unittest.TestCase):
    def test_stages(self):
        dockerfile = rc_files_docker.read_dockerfile(dedent("""
            ARG V=3.13
            FROM python:$V AS base
            RUN apt-get update && \\
                # a comment
                apt-get install -y x
            FROM base
            COPY --from=base ["a b", "/c/"]
        """))
        self.assertEqual(2, len(dockerfile.stages))
        self.assertEqual("python:3.13", dockerfile.base_image(dockerfile.stages[1])[0])
        copy = dockerfile.stages[1].of("COPY")[0]
        self.assertEqual((7, ["a b", "/c/"], "base"), (copy.line, copy.arguments, copy.flag("from")))

    def test_ignore_file(self):
        ignore = rc_files_docker.read_dockerignore("**/*.md\n!README.md\nnode_modules\n")
        self.assertEqual([True, False, True, False],
                         [ignore.excludes(path) for path in ("docs/a.md", "README.md", "node_modules/x.js", "a.py")])


class ProjectPaths(unittest.TestCase):
    """files/project.py: questions to git about paths and the search of names."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        subprocess.run(["git", "init", "-q", folder.name], check=True)

    def project(self, files):
        for path, text in files.items():
            self.root.joinpath(path).parent.mkdir(parents=True, exist_ok=True)
            self.root.joinpath(path).write_bytes(text.encode("utf-8"))
        project = files_project.ProjectFiles(self.root)
        self.addCleanup(project.close)
        return project

    def test_ignored_paths_from_one_process(self):
        project = self.project({".gitignore": "*.log\n!keep.log\nbuild/\n/top\n"})
        answers = {"a.log": True, "keep.log": False, "build": True, "sub/build/x": True, "top": True, "sub/top": False,
                   "a:1:b": False, '"q".log': True, "new\nline.log": True, "файл.log": True}
        with mock.patch.object(files_project.subprocess, "Popen", wraps=subprocess.Popen) as started:
            self.assertEqual({path: project.is_ignored(path) for path in answers}, answers)
        self.assertEqual(started.call_count, 1)

    def test_path_git_refuses_does_not_spoil_the_next_answer(self):
        project = self.project({".gitignore": "*.log\n"})
        self.assertEqual([project.is_ignored(path) for path in ("../out.log", "a.log", "", "b.log", "a.txt")], [False, True, False, True, False])

    def test_names_are_found_the_same_way_by_git_and_by_one_pass(self):
        project = self.project({"a.yml": "one: two\nxone: 1\n", "b/c.txt": "say one-two\r\n", "d.bin": "one\0two\n"})
        found = []
        for limit in (files_project.NAMES_FOR_GIT_GREP, 0):
            with mock.patch.object(files_project, "NAMES_FOR_GIT_GREP", limit):
                found.append([(path, line, set(names)) for path, line, names in project.lines_with({"one", "two"})])
        self.assertEqual(found[0], [("a.yml", "one: two", {"one", "two"}), ("b/c.txt", "say one-two\r", {"one", "two"})])
        self.assertEqual(found[0], found[1])

    def found_both_ways(self, project, names):
        found = []
        for limit in (files_project.NAMES_FOR_GIT_GREP, 0):
            with mock.patch.object(files_project, "NAMES_FOR_GIT_GREP", limit):
                found.append({(path, name) for path, _line, inside in project.lines_with(names) for name in inside})
        self.assertEqual(found[0], found[1])
        return found[0]

    def test_files_git_grep_leaves_out(self):
        """A file in git although .gitignore names it, and a file with -diff: git grep does not read them."""
        self.project({".gitignore": ".env*\n", ".gitattributes": "*.lock -diff\n", ".env.example": "one=\n", "a.lock": "two\n", ".env": "three\n"})
        subprocess.run(["git", "-C", str(self.root), "add", "-f", ".env.example", "a.lock"], check=True, capture_output=True)
        project = self.project({})
        self.assertEqual(self.found_both_ways(project, {"one", "two", "three"}), {(".env.example", "one"), ("a.lock", "two")})

    def test_new_file_without_diff(self):
        project = self.project({".gitattributes": "docs/* -diff\n", "docs/env.md": "one\n"})
        self.assertEqual(self.found_both_ways(project, {"one"}), {("docs/env.md", "one")})

    def test_file_without_diff_the_branch_deleted(self):
        self.project({".gitattributes": "*.lock -diff\n"})
        with mock.patch.object(files_base, "base_tree_files", return_value=["gone.lock"]), \
                mock.patch.object(files_base, "read_base_version", return_value="one\n"), \
                files_base.BaseProject(self.root, "HEAD", {"gone.lock"}) as project:
            self.assertEqual(self.found_both_ways(project, {"one"}), {("gone.lock", "one")})

    def test_name_where_a_block_of_a_long_line_ends(self):
        project = self.project({"a.json": "x " * 6 + "one two"})
        for size in range(4, 12):
            with mock.patch.object(files_project, "SEARCHED_BLOCK_SIZE", size):
                self.assertEqual(self.found_both_ways(project, {"one", "two"}), {("a.json", "one"), ("a.json", "two")})

    def test_base_commit_has_its_own_texts(self):
        self.project({"a.txt": "new\n", "b.txt": "same\n"})
        with mock.patch.object(files_base, "base_tree_files", return_value=["a.txt", "b.txt"]), \
                mock.patch.object(files_base, "read_base_version", return_value="old\n"), \
                mock.patch.object(files_project, "NAMES_FOR_GIT_GREP", 0), files_base.BaseProject(self.root, "HEAD", {"a.txt"}) as project:
            self.assertEqual({(path, line) for path, line, _names in project.lines_with({"old", "new", "same"})}, {("a.txt", "old"), ("b.txt", "same")})

    def test_base_takes_what_did_not_change_from_the_branch(self):
        head = self.project({"a.json": '{"a": 1}', "b.json": '{"b": 1}'})
        same, new = head.json("b.json"), head.json("a.json")
        with mock.patch.object(files_base, "base_tree_files", return_value=["a.json", "b.json"]), \
                mock.patch.object(files_base, "read_base_version", return_value='{"old": 1}'), \
                files_base.BaseProject(self.root, "HEAD", {"a.json"}, head) as project:
            self.assertIs(same, project.json("b.json"))
            self.assertEqual((["old"], ["a"]), ([key.text for key, _value in project.json("a.json").pairs()], [key.text for key, _value in new.pairs()]))


class BaseInsideHook(unittest.TestCase):
    """A git hook has GIT_DIR set: git init for a temporary folder would write core.bare = true into the repository of the hook."""

    def test_repository_of_the_hook_stays_as_it_was(self):
        with tempfile.TemporaryDirectory() as folder:
            main, linked = Path(folder, "main"), Path(folder, "linked")
            for arguments in (["init", "-q", str(main)], ["-C", str(main), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                              "commit", "-q", "--allow-empty", "-m", "base"], ["-C", str(main), "worktree", "add", "-q", str(linked)]):
                subprocess.run(["git", *arguments], check=True, capture_output=True, env=files_base.environment_without_repository())
            linked.joinpath(".gitignore").write_text("new\n", encoding="utf-8")
            files = {path: path.read_bytes() for path in main.joinpath(".git").rglob("*") if path.is_file()}
            hook = {"GIT_DIR": str(main / ".git" / "worktrees" / "linked"), "GIT_WORK_TREE": str(linked), "GIT_PREFIX": "",
                    "GIT_INDEX_FILE": str(main / ".git" / "worktrees" / "linked" / "index")}
            for environment in (hook, {name: value for name, value in hook.items() if name != "GIT_WORK_TREE"}):
                with self.subTest(sorted(environment)), mock.patch.object(files_base, "base_tree_files", return_value=[".gitignore"]), \
                        mock.patch.object(files_base, "read_base_version", return_value="old\n"), mock.patch.dict("os.environ", environment), \
                        files_base.BaseProject(linked, "HEAD", {".gitignore"}) as project:
                    self.assertEqual([project.is_ignored("old"), project.is_ignored("new")], [True, False])
                self.assertEqual({path: path.read_bytes() for path in main.joinpath(".git").rglob("*") if path.is_file()}, files)


class Manifests(unittest.TestCase):
    def test_toml(self):
        root = manifests.read_toml(dedent("""
            [project]
            requires-python = ">=3.10"
            dependencies = [
              "django>=5",  # a comment
              'x',
            ]
            [[tool.uv.index]]
            url = "https://x"
        """))
        self.assertEqual(["django>=5", "x"], root.path("project", "dependencies").strings())
        self.assertEqual(5, root.path("project", "dependencies").items[1].line)
        self.assertEqual("https://x", root.path("tool", "uv", "index").items[0].scalar("url"))

    def test_json_with_lines(self):
        root = manifests.read_json('{\n  "scripts": {\n    "a": "b"\n  }\n}\n')
        self.assertEqual(3, root.get("scripts").get("a").line)

    def test_requirement(self):
        one = manifests.parse_requirement("Django_Rest[a,b]>=3.1,<4 ; python_version < '3.12'", 7)
        self.assertEqual("django-rest", manifests.normal_name(one.name))

    def test_makefile_with_a_break_at_the_end_of_a_recipe(self):
        makefile = manifests.read_makefile("a: b\n\techo 1; \\\n\techo 2; \\\n\nc:\n\techo\n")
        self.assertEqual({"a", "c"}, set(makefile.names()))


if __name__ == "__main__":
    unittest.main()
