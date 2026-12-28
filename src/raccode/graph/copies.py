"""Copies of one definition (a module of graph/): the search of clones/ asked for a single function.

It keeps its own features in the git folder and reads edited files again, so the graph does not hold a second copy of them. What counts
as a copy is decided there, by the same limits as in a review.
"""
import os

from raccode.graph.query import is_test


class Copy:
    """node: the other definition; share of the asked one that is in both, places that differ, lines of the other one."""
    __slots__ = ("node", "share", "differences", "lines")

    def __init__(self, node, share, differences, lines):
        self.node, self.share, self.differences, self.lines = node, share, differences, lines


def copies(graph, node):
    """[Copy], the closest first. A class is asked for method by method."""
    if node.kind not in ("function", "method"):
        return []
    from raccode.clones import api   # reads the whole project once, other questions do not pay for it
    before = os.getcwd()
    os.chdir(graph.root)   # clones/ and the readers it shares with the checks know the project as the current folder
    try:
        tests = is_test(node.path)
        indexes, _notes = api.project_indexes(api.default_cache_path(), with_tests=tests)
        found = []
        for index in indexes:
            probes = [entry for entry in index.entries_by_file.get(node.path, ()) if entry.name == node.qual and node.line <= entry.end_line <= node.last]
            for pair in api.compared_pairs(index, probes):
                if api.is_reported(pair, index.language.are_tests):
                    found.append(pair)
    finally:
        os.chdir(before)
    answer = []
    for pair in found:
        region = pair.match.region
        turned = pair.own.file == node.path and pair.own.name == node.qual
        entry, share, lines = (pair.other, region.own_share, region.other_lines) if turned else (pair.own, region.other_share, region.own_lines)
        other = graph.at(entry.file, entry.line)
        if other:
            answer.append(Copy(other[0], share, len(region.holes), lines))
    return sorted(answer, key=lambda item: (-item.share, item.differences, item.node.path, item.node.line))
