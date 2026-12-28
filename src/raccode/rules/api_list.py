"""api_list.py - N_PLUS_ONE/api-list: a field of a list serializer is a property or a method of the model, or a path through its relations
(source="order.customer.name"), and what stands behind it asks the database once for every row.

DRF_N_PLUS_ONE compares the relations a serializer names with the ones the view loads; what a property of the model reads is not in
those names. The rows of a list are followed here for these fields only, so the two rules do not say the same."""
import re

from raccode.core import CHECK, is_test_file, read_text
from raccode.model.loading import serializers_of_view, view_loading
from raccode.rules.admin_list import Cost, fix_of, reads_named, rows_grow
from raccode.rules.query_proofs import facts_of_project
from raccode.rules.query_views import gives_rows
from raccode.rules.row_reads import ONE, QUERY, RowRead, RowReads

FEW = {"one", "small", "parent"}   # rows of the list: the ones of one object
DRF_CODE = "DRF_N_PLUS_ONE"


class ApiColumn:
    """A field of the serializer, named the way a column of an admin list is."""
    def __init__(self, text, node, file):
        self.text, self.node, self.file, self.function = text, node, file, None


def check_api_list(file_path, changed_lines, repository_index, findings):
    if is_test_file(file_path) or not re.search(r"[vV]iew|APIView", read_text(file_path)):
        return
    facts = facts_of_project(repository_index)
    if not facts.model.django.used:
        return
    lists = ApiLists(facts)
    for view in facts.model.django.views.values():
        if view.cls is None or view.file != file_path:
            continue
        last = max(getattr(view.cls.node, "end_lineno", view.line), view.line)
        if not changed_lines.intersection(range(view.line, last + 1)):
            continue
        said = " ".join(finding[4] for finding in findings.findings if finding[1] == file_path and finding[3] == DRF_CODE and view.cls.short_name in finding[4])
        costs = [cost for cost in lists.costs(view) if not re.search(r"\b{}\b".format(re.escape(cost.column.text)), said)]
        if costs:
            line = view.line if view.line in changed_lines else min(changed_lines.intersection(range(view.line, last + 1)))
            findings.add(CHECK, file_path, line, "N_PLUS_ONE", "The list of {} runs a query for every {} in {} field{} of its serializer: {}.".format(
                view.cls.short_name, facts.model.django.model(costs[0].table).short_name, len(costs), "" if len(costs) == 1 else "s", reads_named(costs)),
                fix_of(costs), sub_rule="api-list")


class ApiLists:
    def __init__(self, facts):
        self.facts, self.model, self.django, self.reads = facts, facts.model, facts.model.django, RowReads(facts.model)

    def costs(self, view):
        names = serializers_of_view(self.model, view, "list")
        info = self.django.serializer(next(iter(names))) if names is not None and len(names) == 1 and None not in names else None
        table = self.django.model(info.model) if info is not None and info.model else None
        read_by = {name: self.reads_of(field.source or name, field, table) for name, field in info.fields.items()
                   if field is not None and not field.write_only} if table is not None and info.fields else {}
        if not any(read_by.values()) or not rows_grow(self.model, table) or self.is_short(view) \
                or gives_rows(self.facts, view.cls.short_name, view.file, view.line) is not True:
            return []
        answer, found = view_loading(self.model, view, "list"), []
        for name, reads in read_by.items():
            field = info.fields[name]
            asked = [read for read in reads if read.kind == QUERY or self.is_loaded(read, answer) is False]
            if any(read.sure for read in asked):
                found.append(Cost(ApiColumn(name, field.node, field.file), asked, table, self.django))
        return found

    def is_short(self, view):
        found = self.facts.listed(view.cls.short_name, view.file, view.line)
        return found is not None and bool(found.sizes) and all(size in FEW for size in found.sizes)

    @staticmethod
    def is_loaded(read, answer):
        if answer is None:
            return None
        for count in range(1, len(read.path) + 1):
            known = answer.loads("__".join(read.path[:count]))
            if known is not True:
                return known
        return True

    def reads_of(self, source, field, table):
        """source: "first_phase", "order.total"; a plain relation and the method of the serializer are not looked at here."""
        if source == "*" or field.class_name is not None and field.class_name.endswith("SerializerMethodField"):
            return []
        found, path, parts = [], [], source.split(".")
        for count, name in enumerate(parts):
            if table is None:
                return found
            relation = table.relations.get(name)
            if relation is None:
                return found + [read.behind(path, read.file, read.line, True) for read in self.reads.of_method(table, name)] if name not in table.fields else found
            if relation.many or count == len(parts) - 1:
                return found
            path.append(name)
            found.append(RowRead(path, ONE, field.file, field.node.lineno if field.node is not None else 0))
            table = self.django.model(relation.target) if relation.target else None
        return found
