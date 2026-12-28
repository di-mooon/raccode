"""known_rows.py - SERIALIZER_QUERY/admin-column and /query-over-filled-table: does the query run for every row. How many rows there are: list_length.py."""
import ast

from raccode.rules.query_proofs import asks_for_every_row, facts_of_project


def form_of_open_query(repository_index, node, file):
    """"column", "filled" or "hint" for a query over a long list whose view the project model did not prove."""
    facts = facts_of_project(repository_index)
    node = facts.own_node(node, file) if facts.model.tree(file) is not None else None
    function = facts.model.enclosing_function(node, file) if node is not None else None
    while function is not None and function.cls is None and function.outer is not None:
        function = function.outer
    if function is None or function.cls is None:
        return "hint"
    if names_column(function.cls, function.name):
        return "column" if asks_by_row(node, function) else "hint"
    return "filled" if asks_for_every_row(node, function, facts, file) and not takes_value_of_row(function) else "hint"


def names_column(cls, name):
    """list_display = ["name", "orders_count"] in the class itself; the base of the class may come from a package."""
    attribute = cls.attributes.get("list_display")
    return attribute is not None and any(isinstance(item, ast.Constant) and item.value == name for item in getattr(attribute.value, "elts", []))


def asks_by_row(node, function):
    """Order.objects.filter(customer=customer), also through a local name; not a key that is parsed out of a text of the row."""
    names = {parameter.name for parameter in function.parameters[1:2]}
    for item in ast.walk(function.node):
        if isinstance(item, ast.Assign) and isinstance(item.value, (ast.Name, ast.Attribute)) and any(isinstance(part, ast.Name) and part.id in names for part in ast.walk(item.value)):
            names |= {target.id for target in item.targets if isinstance(target, ast.Name)}   # customer_id = customer.pk
    return any(isinstance(item, ast.Name) and item.id in names for item in ast.walk(node))


def takes_value_of_row(function):
    """if hasattr(obj, "total_chunks"): return obj.total_chunks: a view that counts in its queryset is asked first."""
    return any(isinstance(item, ast.Call) and isinstance(item.func, ast.Name) and item.func.id in ("hasattr", "getattr") for item in ast.walk(function.node))
