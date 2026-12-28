"""graph/update.py, graph/quick.py: the graph after an edit and right after it."""
import os
import unittest
from unittest import mock

from test_rc_graph import HAS_ENGINE, SHAPES, USES, WHY_SKIPPED, Project, engine, update


@unittest.skipUnless(HAS_ENGINE, WHY_SKIPPED)
class AfterAnEdit(unittest.TestCase):
    def setUp(self):
        self.project = Project.built({"shapes.py": SHAPES, "uses.py": USES})
        self.addCleanup(self.project.close)

    def test_new_caller(self):
        self.project.write("more.py", "from shapes import lonely\n\n\ndef again():\n    return lonely()\n")
        self.assertTrue(self.project.load().fresh)
        self.assertEqual(self.project.ask("callers", "lonely")[0], ["more.py:5"])

    def test_windows_line_ends(self):
        with open(os.path.join(self.project.root, "more.py"), "wb") as handle:
            handle.write("from shapes import lonely, Door\r\n\r\n\r\ndef again():\r\n    é = Door(); é.area()\r\n    return lonely()\r\n".encode())
        self.project.load()
        self.assertEqual(self.project.ask("callers", "lonely")[0], ["more.py:6"])
        self.assertIn("more.py:5", self.project.ask("callers", "Door.area")[0])

    def test_deleted_file(self):
        os.remove(os.path.join(self.project.root, "uses.py"))
        self.project.load()
        self.assertEqual(self.project.ask("callers", "Shape.title"), ([], True))

    def test_changed_type_reaches_the_other_file(self):
        self.project.write("source.py", "from shapes import Door\n\n\ndef find():\n    return Door()\n")
        self.project.write("reader.py", "from source import find\n\n\ndef read():\n    return find().area()\n")
        self.project.load()
        self.assertIn("reader.py:5", self.project.ask("callers", "Door.area")[0])
        self.project.write("source.py", "from shapes import Square\n\n\ndef find():\n    return Square(1)\n")
        self.project.load()
        self.assertNotIn("reader.py:5", self.project.ask("callers", "Door.area")[0])
        self.assertIn("reader.py:5", self.project.ask("callers", "Square.area")[0])

    def test_new_base_class(self):
        self.project.replace("shapes.py", "class Door:", "class Door(Shape):")
        self.project.load()
        below, _unknown = self.project.graph.subclasses(self.project.node("Shape"))
        self.assertEqual(sorted(node.qual for node in below), ["Circle", "Door", "Square"])

    def test_broken_text_keeps_the_last_state(self):
        self.project.write("uses.py", "def of_square(:\n")
        self.project.load()
        self.assertIn("uses.py:5", self.project.ask("callers", "Square.area")[0])


@unittest.skipUnless(HAS_ENGINE, WHY_SKIPPED)
class RightAfterAnEdit(unittest.TestCase):
    """quick=True: the changed lines without full types, the rest as it was."""

    def setUp(self):
        self.project = Project.built({"shapes.py": SHAPES, "uses.py": USES})
        self.addCleanup(self.project.close)

    def test_unchanged_functions_keep_their_certainty(self):
        self.project.replace("uses.py", "def of_shape(item: Shape):", "# two\n# lines\ndef of_shape(item: Shape):")
        state = self.project.load(quick=True)
        self.assertEqual((state.fresh, state.stale), (False, ["uses.py"]))
        places = self.project.ask("callers", "Square.area")[0]
        self.assertIn("uses.py:5", places)
        self.assertIn("uses.py:11?", places)
        self.assertEqual(self.project.ask("callers", "Shape.title")[0], ["uses.py:11"])

    def test_changed_line_is_possible_until_the_full_reading(self):
        self.project.replace("uses.py", "    return Door().area()", "    door = Door()\n    return door.area() + lonely()")
        self.project.load(quick=True)
        self.assertIn("uses.py:14?", self.project.ask("callers", "Door.area")[0])
        self.assertEqual(self.project.ask("callers", "lonely")[0], ["uses.py:14"])
        self.assertTrue(self.project.load().fresh)
        self.assertIn("uses.py:14", self.project.ask("callers", "Door.area")[0])

    def test_changed_result_reaches_other_files_with_the_full_reading(self):
        self.project.write("source.py", "from shapes import Door, Square\n\n\ndef find():\n    return Door()\n")
        self.project.write("reader.py", "from source import find\n\n\ndef read():\n    return find().area()\n")
        self.project.load()
        self.project.replace("source.py", "return Door()", "return Square(1)")
        self.project.load(quick=True)
        self.project.load()
        self.assertIn("reader.py:5", self.project.ask("callers", "Square.area")[0])
        self.assertNotIn("reader.py:5", self.project.ask("callers", "Door.area")[0])

    def test_result_of_a_function(self):
        self.project.write("source.py", "from shapes import Door, Square\n\n\ndef find(items: list[Square]):\n    return [item for item in items]\n\n\ndef first():\n    return Door()\n")
        self.project.load()
        graph = self.project.graph
        self.assertEqual([node.qual for node in graph.returns(self.project.node("find"))[1]], ["Square"])
        self.assertIn("first", [node.qual for node in graph.returned_by(self.project.node("Door"))])
        self.project.replace("source.py", "return Door()", "return Door() or None")
        self.project.load(quick=True)
        graph = self.project.graph
        self.assertEqual([node.qual for node in graph.returns(self.project.node("find"))[1]], ["Square"])   # it did not change
        self.assertEqual(graph.returns(self.project.node("first")), (None, []))

    def test_method_that_replaces_one_of_a_library(self):
        self.project.write("page.py", """\
            from html.parser import HTMLParser


            class Links(HTMLParser):
                def feed(self, data):
                    return data

                def error(self, message):
                    return message


            def tell():
                return Links().error("no")
            """)
        self.project.load()
        outside = lambda name: self.project.graph.callers(self.project.node(name)).outside
        self.assertTrue(outside("Links.feed"))
        self.assertEqual(outside("Links.error"), [])
        self.project.replace("page.py", "return data", "return data + data")
        self.project.replace("page.py", "    def error(", "    def reset(self):\n        return None\n\n    def error(")
        self.project.load(quick=True)
        for name in ("Links.feed", "Links.reset"):   # one was there before the edit, the other is new
            self.assertTrue(outside(name), name)
        self.assertEqual(outside("Links.error"), [])   # known from the full reading

    def test_attribute_that_holds_another_type(self):
        """The method that reads the attribute did not change, but the meaning of its call did."""
        self.project.write("room.py", """\
            from shapes import Door, Square


            class Room:
                def __init__(self):
                    self.thing = Door()

                def go(self):
                    return self.thing.area()

                def quiet(self, item: Door):
                    return item.area()


            def first():
                return Door()


            def second():
                return first()


            def third():
                return second().area()
            """)
        self.project.load()
        self.assertEqual([place for place in self.project.ask("callers", "Door.area")[0] if "room" in place], ["room.py:9", "room.py:12", "room.py:24"])
        self.project.replace("room.py", "self.thing = Door()", "self.thing = Square(1)")
        self.project.replace("room.py", "    return Door()", "    return Square(2)")
        self.project.load(quick=True)
        self.assertEqual([place for place in self.project.ask("callers", "Door.area")[0] if "room" in place and not place.endswith("?")], ["room.py:12"])
        self.project.load()
        self.assertEqual([place for place in self.project.ask("callers", "Square.area")[0] if "room" in place], ["room.py:9", "room.py:24"])

    def test_engine_without_an_answer(self):
        self.project.write("later.py", "import shapes as s\n\n\ndef later():\n    return 1\n")
        self.project.load()
        self.project.replace("later.py", "return 1", "return s.lonely()")
        with mock.patch.object(engine, "start_quick", side_effect=engine.EngineError("no")):
            state = self.project.load(quick=True)
        self.assertIn("not known", state.problem)
        places, _complete = self.project.ask("callers", "lonely")
        self.assertTrue("later.py:5?" in places or not self.project.ask("callers", "lonely")[1])

    def test_syntax_error_in_the_middle_of_an_edit(self):
        self.project.replace("uses.py", "return Door().area()", "return Door(.area()")
        for quick in (True, False):
            state = self.project.load(quick=quick)
            self.assertEqual((state.fresh, state.stale), (False, ["uses.py"]))
            self.assertIn("uses.py:5", self.project.ask("callers", "Square.area")[0])   # as before the error
        self.project.replace("uses.py", "return Door(.area()", "return Door().area()")
        self.assertTrue(self.project.load().fresh)

    def test_new_class_and_changed_base(self):
        self.project.write("uses.py", USES + "\n\n    class Tiny(Square):\n        def area(self):\n            return 0\n")
        self.project.load(quick=True)
        below, _unknown = self.project.graph.subclasses(self.project.node("Shape"))
        self.assertEqual(sorted(node.qual for node in below), ["Circle", "Square", "Tiny"])

    def test_same_answer_as_a_new_build(self):
        self.project.replace("uses.py", "def of_nobody(item):", "def of_nobody(item: Door):")
        self.project.replace("shapes.py", "def lonely():", "def lonely(count=1):")
        self.project.load(quick=True)
        self.project.load()
        names = ("Square.area", "Shape.area", "Door.area", "lonely", "double", "Shape.title")
        after = {name: self.project.ask("callers", name) for name in names}
        self.project.graph.connection.close()
        self.project.state = update.rebuild(self.project.root, wait=5)
        self.assertEqual(after, {name: self.project.ask("callers", name) for name in names})


if __name__ == "__main__":
    unittest.main()
