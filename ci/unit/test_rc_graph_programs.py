"""graph/programs.py and graph/related.py: answers to other programs, nobody waits for the graph to be built."""
import json
import os
import subprocess
import unittest
from unittest import mock

from load_modules import load
from test_rc_graph import HAS_ENGINE, SHAPES, USES, WHY_SKIPPED, Project, store, update

programs = load("src/raccode/graph/programs.py")
related = load("src/raccode/graph/related.py")


@unittest.skipUnless(HAS_ENGINE, WHY_SKIPPED)
class Answers(unittest.TestCase):
    def setUp(self):
        self.project = Project.built({"shapes.py": SHAPES, "uses.py": USES})
        self.addCleanup(self.project.close)

    def ask(self, **questions):
        return programs.answer(self.project.root, questions)

    def test_places(self):
        answer = self.ask(places=["shapes.py:Square.area", "Circle.show", "nothing"])
        self.assertEqual((answer["format"], answer["problem"], answer["late"], answer["stale"]), (1, "", False, []))
        definition, = answer["places"]["shapes.py:Square.area"]["definitions"]
        self.assertEqual((definition["symbol"], definition["path"]), ("shapes.py::Square.area", "shapes.py"))
        self.assertIn(["uses.py", 5], [place[:2] for place in definition["places"] if place[3]])
        inherited, = answer["places"]["Circle.show"]["definitions"]
        self.assertEqual(inherited["symbol"], "shapes.py::Shape.show")
        self.assertEqual(answer["places"]["nothing"], {"definitions": [], "more": []})

    def test_edited_file_is_answered_at_once(self):
        self.project.replace("uses.py", "return Door().area()", "return Door().area() + 1")
        answer = self.ask(places=["Square.area"])
        self.assertEqual((answer["problem"], answer["late"], answer["stale"]), ("", True, ["uses.py"]))

    def test_nobody_waits_for_a_build(self):
        for number in range(update.QUICK_FILES + 1):
            self.project.write("new{}.py".format(number), "x = 1\n")
        answer = self.ask(places=["Square.area"])
        self.assertTrue(answer["late"])
        self.assertIn("5 files changed", answer["problem"])
        self.project.state.graph.connection.close()
        store.remove(store.place_of(self.project.root))
        self.assertEqual(self.ask(places=["Square.area"])["problem"], "there is no graph yet")
        self.assertFalse(os.path.exists(store.place_of(self.project.root)))

    def test_a_writer_that_holds_the_graph(self):
        """The lines of the changed file moved, and the graph cannot be written: nobody gets the old numbers."""
        self.project.replace("uses.py", "def of_door", "# a line more\ndef of_door")
        writer = store.connect(store.place_of(self.project.root))
        self.addCleanup(writer.close)
        writer.execute("BEGIN IMMEDIATE")
        answer = self.ask(places=["Door.area"])
        self.assertEqual((answer["problem"], "places" in answer), ("another process writes the graph", False))

    def test_engine_that_failed(self):
        connection = store.connect(store.place_of(self.project.root))
        update.set_meta(connection, "problem", "types are not known, names only: exit code 3")
        connection.close()
        with mock.patch.object(update, "is_untyped", return_value=False):   # not yet time to try again
            self.assertEqual(self.ask(places=["Door.area"])["problem"], "types are not known, names only: exit code 3")

    def test_what_makes_an_answer_not_complete(self):
        self.project.write("late.py", "from shapes import Door\n\n\nclass Wide(Door):\n    pass\n\n\ndef call(thing, name):\n    return getattr(thing, name)()\n")
        self.project.load()
        answer = self.ask(places=["./shapes.py:Door.area"])
        self.assertFalse(answer["places"]["./shapes.py:Door.area"]["definitions"][0]["complete"])
        self.assertEqual(answer["any_attribute"], [("late.py", 9)])

    def test_many_waiting_files_are_a_whole_build(self):
        connection = store.connect(store.place_of(self.project.root))
        update.set_meta(connection, "behind", json.dumps(["shapes.py", "uses.py"]))
        connection.close()
        with mock.patch.object(update, "MANY_FILES", 1), mock.patch.object(update, "whole", wraps=update.whole) as whole:
            self.assertTrue(self.project.load().fresh)
        whole.assert_called_once()

    def test_related_functions(self):
        def git(*arguments):
            subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b", *arguments], cwd=self.project.root, check=True, capture_output=True)
        self.project.write("far.py", "def far(value):\n    return value\n")
        git("add", ".")
        git("commit", "-qm", "one")
        self.project.replace("far.py", "return value", "return value + 1")
        self.project.replace("shapes.py", "self.size ** 2", "self.size ** 3")
        git("commit", "-qam", "two")
        node = self.project.load().graph.find("shapes.py::Square.area")[0]
        found = {item.qual: signs for item, signs in related.related(self.project.graph, node, None)}
        self.assertEqual(found["far"], [related.HISTORY])
        self.assertTrue(any(related.CALLS in signs for signs in found.values()), found)


if __name__ == "__main__":
    unittest.main()
