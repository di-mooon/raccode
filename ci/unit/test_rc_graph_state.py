"""graph/update.py: after any edits the answers are the same as those of a graph built anew."""
import os
import unittest

from test_rc_graph import HAS_ENGINE, SHAPES, USES, WHY_SKIPPED, Project, store, update


@unittest.skipUnless(HAS_ENGINE, WHY_SKIPPED)
class LikeANewGraph(unittest.TestCase):
    """Edits after which the meaning of places changes in files that nobody touched."""

    def setUp(self):
        self.project = Project.built({"shapes.py": SHAPES, "uses.py": USES})
        self.addCleanup(self.project.close)

    def same_as_new(self, names):
        """After the edit: the same answers as those of a graph built anew."""
        edited = {name: self.project.ask("callers", name) for name in names}
        self.project.rebuild()
        self.assertEqual(edited, {name: self.project.ask("callers", name) for name in names})
        return edited

    def test_module_becomes_a_package(self):
        with open(os.path.join(self.project.root, "shapes.py"), encoding="utf-8") as handle:
            text = handle.read()
        os.remove(os.path.join(self.project.root, "shapes.py"))
        self.project.write("shapes/__init__.py", text)
        self.assertTrue(self.project.load().fresh)
        self.assertIn("uses.py:5", self.same_as_new(["Square.area", "Door.area"])["Door.area"][0] + self.project.ask("callers", "Square.area")[0])

    def test_module_that_comes_after_its_user(self):
        self.project.write("early.py", "from helpers import fmt\n\n\ndef say():\n    return fmt(1)\n")
        self.project.load()
        self.project.write("helpers.py", "def fmt(value):\n    return value\n")
        self.project.load()
        self.assertEqual(self.same_as_new(["fmt"])["fmt"], (["early.py:5"], True))

    def test_name_given_on_from_another_module(self):
        self.project.write("first.py", "class Lamp:\n    def on(self):\n        return 1\n")
        self.project.write("second.py", "class Lamp:\n    def on(self):\n        return 2\n")
        self.project.write("shop/__init__.py", "from first import Lamp\n")
        self.project.write("more.py", "from shop import Lamp\n")
        self.project.write("light.py", "from more import Lamp\n\n\ndef light():\n    return Lamp().on()\n")
        self.project.load()
        self.assertEqual(self.project.ask("callers", "first.Lamp.on")[0], ["light.py:5"])
        self.project.write("shop/__init__.py", "from second import Lamp\n")
        self.project.load()
        answers = self.same_as_new(["first.Lamp.on", "second.Lamp.on"])
        self.assertEqual((answers["first.Lamp.on"][0], answers["second.Lamp.on"][0]), ([], ["light.py:5"]))

    def test_type_that_goes_through_many_files(self):
        self.project.write("f1.py", "from shapes import Door, Square\n\n\ndef f1():\n    return Door()\n")
        for number in range(2, 7):
            self.project.write("f{}.py".format(number), "from f{0} import f{0}\n\n\ndef f{1}():\n    return f{0}()\n".format(number - 1, number))
        self.project.write("end.py", "from f6 import f6\n\n\ndef end():\n    return f6().area()\n")
        self.project.load()
        self.assertIn("end.py:5", self.project.ask("callers", "Door.area")[0])
        self.project.write("f1.py", "from shapes import Door, Square\n\n\ndef f1():\n    return Square(1)\n")
        self.assertTrue(self.project.load().stale)   # not everything is read at once, and the answer says so
        for _ in range(3):
            self.project.load()
        self.assertTrue(self.project.state.fresh)
        self.assertIn("end.py:5", self.same_as_new(["Door.area", "Square.area"])["Square.area"][0])

    def test_first_code_in_a_folder_of_texts(self):
        self.project.write("docs/readme.rst", "text")
        self.project.load()
        self.project.load()
        self.project.write("docs/run.py", "from uses import direct\n\ndirect()\n")
        self.assertIn("docs/run.py:3", self.project.ask("callers", "direct")[0] if self.project.load() else [])

    def test_unknown_base_two_files_above(self):
        self.project.write("a.py", "class A:\n    pass\n")
        self.project.write("b.py", "from a import A\n\n\nclass B(A):\n    pass\n")
        self.project.write("c.py", "from b import B\n\n\nclass C(B):\n    pass\n\n\ndef run(c: C):\n    return c.lift()\n")
        self.project.write("d.py", "class D:\n    def lift(self):\n        return 1\n")
        self.project.load()
        self.project.write("a.py", "import nolib\n\n\nclass A(nolib.X):\n    pass\n")
        self.project.load()
        self.assertEqual(self.same_as_new(["D.lift"])["D.lift"][0], ["c.py:9?"])

    def test_deleted_definition(self):
        self.project.write("lost.py", "class Lost:\n    def area(self):\n        return 1\n")
        self.project.write("seeks.py", "from lost import Lost\n\n\ndef seek():\n    return Lost().area()\n")
        self.project.load()
        os.remove(os.path.join(self.project.root, "lost.py"))
        self.project.load()
        self.assertIn("seeks.py:5?", self.same_as_new(["Door.area"])["Door.area"][0])

    def test_file_that_was_never_read(self):
        self.project.write("old.py", "print 'x'\n")
        for _ in range(2):
            state = self.project.load()
            self.assertEqual((state.fresh, state.stale), (True, []))
            self.assertIn("old.py", state.problem)
            self.project.rebuild()
        self.project.write("old.py", "from uses import direct\n\ndirect()\n")
        self.assertIsNone(self.project.load().problem)
        self.assertIn("old.py:3", self.project.ask("callers", "direct")[0])

    def test_file_damaged_in_the_middle(self):
        path = store.place_of(self.project.root)
        size = os.path.getsize(path)
        with open(path, "r+b") as handle:
            handle.seek(size // 10 * 4)
            handle.write(bytes(size // 5))
        self.project.state.graph.connection.close()
        places, state = update.ask(self.project.root, lambda graph: [len(graph.callers(node).places) for node in graph.nodes("name='area'", ())])
        self.project.state = state
        self.assertEqual((state.fresh, len(places)), (True, 4))
        self.same_as_new(["Square.area"])


if __name__ == "__main__":
    unittest.main()
