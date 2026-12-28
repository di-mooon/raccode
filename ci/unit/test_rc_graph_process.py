"""graph/update.py, graph/store.py: an engine without an answer, a broken file, two processes at once, the search of copies."""
import os
import sqlite3
import unittest
from unittest import mock

from test_rc_graph import HAS_ENGINE, SHAPES, USES, WHY_SKIPPED, Project, copies, engine, store, update


@unittest.skipUnless(HAS_ENGINE, WHY_SKIPPED)
class EngineThatFails(unittest.TestCase):
    """A failure of the engine does not stay in the graph forever and is not given out as a full answer."""

    def setUp(self):
        self.project = Project({"shapes.py": SHAPES, "uses.py": USES})
        self.addCleanup(self.project.close)

    def test_engine_that_appears(self):
        with mock.patch.dict(os.environ, {engine.ENGINE_VARIABLE: os.path.join(self.project.root, "no-such-program")}):
            self.assertIn("names only", self.project.load().problem)
            self.assertIn("names only", self.project.load().problem)   # it is not built again the second time
        self.assertIsNone(self.project.load().problem)
        self.assertIn("uses.py:5", self.project.ask("callers", "Square.area")[0])

    def test_failure_after_an_edit(self):
        self.project.load()
        self.project.replace("uses.py", "return Door().area()", "return Square(1).area()")
        with mock.patch.object(engine, "finish", side_effect=engine.EngineError("no memory")):
            state = self.project.load()
        self.assertEqual((state.fresh, state.stale), (False, ["uses.py"]))
        self.assertIn("no memory", state.problem)
        self.assertFalse(self.project.load().fresh)   # it does not try again at once
        with mock.patch.object(update, "RETRY", -1):
            state = self.project.load()
        self.assertEqual((state.fresh, state.stale, state.problem), (True, [], None))

    def test_another_branch(self):
        self.project.load()
        self.project.write("shapes.py", SHAPES + "\n\n    def added():\n        return lonely()\n")
        self.project.write("uses.py", USES + "\n\n    def more():\n        return lonely()\n")
        with mock.patch.object(update, "MANY_FILES", 1), mock.patch.object(update, "repair", side_effect=AssertionError("file by file")):
            self.assertTrue(self.project.load().fresh)
        self.assertEqual(len([place for place in self.project.ask("callers", "lonely")[0] if not place.endswith("?")]), 2)


@unittest.skipUnless(HAS_ENGINE, WHY_SKIPPED)
class TwoProcesses(unittest.TestCase):
    def setUp(self):
        self.project = Project.built({"shapes.py": SHAPES, "uses.py": USES})
        self.addCleanup(self.project.close)

    def test_other_writer_old_state(self):
        other = sqlite3.connect(os.path.join(self.project.root, ".git", "review-graph.db"), isolation_level=None)
        other.execute("BEGIN IMMEDIATE")
        try:
            self.project.write("uses.py", "import shapes\n")
            state = update.load(self.project.root)
            self.assertFalse(state.fresh)
            self.assertEqual(state.stale, ["uses.py"])
            self.assertTrue(state.graph.callers(state.graph.find("Square.area")[0]).places)
            state.graph.connection.close()
        finally:
            other.close()
        self.assertTrue(self.project.load().fresh)

    def test_reader_does_not_stop_the_writer(self):
        reader = sqlite3.connect(os.path.join(self.project.root, ".git", "review-graph.db"), isolation_level=None)
        try:
            reader.execute("BEGIN")
            before = reader.execute("SELECT count(*) FROM node").fetchone()
            self.project.write("more.py", "def more():\n    return 1\n")
            self.assertTrue(self.project.load().fresh)
            self.assertEqual(reader.execute("SELECT count(*) FROM node").fetchone(), before)   # its snapshot did not change
        finally:
            reader.close()

    def test_damaged_file_that_stays_open_is_named(self):
        self.project.graph.connection.close()
        path = os.path.join(self.project.root, ".git", "review-graph.db")
        with open(path, "wb") as handle:
            handle.write(b"not a database" * 1000)
        with mock.patch("os.remove", side_effect=PermissionError(13, "in use")):   # Windows answers so
            state = update.load(self.project.root)
        self.assertIsNone(state.graph)
        self.assertIn(path, state.problem)

    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, "the rights of the folder forbid nothing here")
    def test_folder_that_cannot_be_written(self):
        self.project.graph.connection.close()
        folder = os.path.join(self.project.root, ".git")
        store.remove(os.path.join(folder, "review-graph.db"))
        os.chmod(folder, 0o500)
        try:
            state = update.load(self.project.root)
        finally:
            os.chmod(folder, 0o700)
        self.assertIsNone(state.graph)
        self.assertIn("cannot be written", state.problem)

    def test_copies(self):
        body = """\
            def {0}(rows, limit):
                found = {{}}
                for row in rows:
                    key = row.customer, row.day
                    if key in found and found[key].total > limit:
                        found[key].total += row.total
                        found[key].count += 1
                    elif row.total > 0:
                        found[key] = row
                return sorted(found.values(), key=lambda item: item.total)
            """
        self.project.write("orders.py", body.format("by_day"))
        self.project.write("bills.py", body.format("merged"))
        self.project.load()
        here = os.getcwd()
        found = copies.copies(self.project.graph, self.project.node("by_day"))
        self.assertEqual([(copy.node.symbol, copy.differences) for copy in found], [("bills.py::merged", 0)])
        self.assertEqual(os.getcwd(), here)
        self.assertEqual(copies.copies(self.project.graph, self.project.node("lonely")), [])

    def test_damaged_file_is_built_again(self):
        self.project.graph.connection.close()
        with open(os.path.join(self.project.root, ".git", "review-graph.db"), "wb") as handle:
            handle.write(b"not a database" * 1000)
        self.assertTrue(self.project.load().fresh)
        self.assertIn("uses.py:5", self.project.ask("callers", "Square.area")[0])


if __name__ == "__main__":
    unittest.main()
