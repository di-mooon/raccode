"""python -m raccode.slots <project> [--json <file>] [--only <text>]: every literal that repeats a constant."""
import argparse
import json
import sys

from raccode.runtime import stay_offline
from raccode.slots.api import ConstantSlots, as_row
from raccode.slots.memory import light_model
from raccode.slots.repeated import UnnamedValues
from raccode.slots.twins import Twin, Twins


def main(arguments=None):
    parser = argparse.ArgumentParser(prog="python -m raccode.slots")
    parser.add_argument("project")
    parser.add_argument("--json")
    parser.add_argument("--only", default="", help="only files with this text in the path")
    parser.add_argument("--twins", action="store_true", help="constants and enums defined twice instead of literals")
    parser.add_argument("--repeated", action="store_true", help="texts written several times for one field without a constant")
    parser.add_argument("--all", help="folder: literals.json, twins.json and repeated.json of one run")
    options = parser.parse_args(arguments)
    slots = ConstantSlots(light_model(options.project))
    if options.all:
        slots.survey()
        for name, rows in (("literals", literal_rows), ("twins", twin_rows), ("repeated", repeated_rows)):
            found = rows(slots, options)
            with open("{}/{}.json".format(options.all, name), "w", encoding="utf-8") as stream:
                json.dump(found, stream, ensure_ascii=False, indent=0)
            print("{} {}".format(name, len(found)), file=sys.stderr, end=" ")
        print("peak {} MB".format(peak_memory()), file=sys.stderr)
        return 0
    if options.twins:
        return print_twins(slots, options)
    if options.repeated:
        return print_repeated(slots, options)
    rows = literal_rows(slots, options)
    if options.json:
        with open(options.json, "w", encoding="utf-8") as stream:
            json.dump(rows, stream, ensure_ascii=False, indent=0)
    else:
        for row in rows:
            print("{file}:{line} {value!r} = {constant} ({constant_file}:{constant_line}) {proof} {form} | {slot} | import {importable} {evidence}".format(**row))
    print("{} findings".format(len(rows)), file=sys.stderr)
    return 0


def peak_memory():
    """Megabytes; None on Windows, which has no such counter in the standard library."""
    try:
        import resource
    except ImportError:
        return None
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024


def files_of(slots, options):
    for file in slots.model.files:
        if options.only in file:
            slots.relax()
            yield file


def literal_rows(slots, options):
    return [as_row(slots, match) for file in files_of(slots, options) for match in slots.matches(file)]


def twin_rows(slots, options):
    rows, twins = [], Twins(slots)
    for file in files_of(slots, options):
        for twin in twins.of_file(file):
            row = {name: getattr(twin, name) for name in Twin.__slots__}
            answers = [("same file", True)] if twin.file == twin.other_file else [
                (found.reason, found.possible) for found in (slots.import_possible(twin.file, twin.other_file), slots.import_possible(twin.other_file, twin.file))]
            rows.append(dict(row, imports=answers))
    return rows


def print_twins(slots, options):
    rows = twin_rows(slots, options)
    if options.json:
        with open(options.json, "w", encoding="utf-8") as stream:
            json.dump(rows, stream, ensure_ascii=False, indent=0)
    else:
        for row in rows:
            print("{file}:{line} {kind} {name} = {other_name} ({other_file}:{other_line}) name {same_name} size {size} {imports} | {value}".format(**row))
    print("{} findings".format(len(rows)), file=sys.stderr)
    return 0


def repeated_rows(slots, options):
    unnamed = UnnamedValues(slots)
    if slots.index.is_complete:
        unnamed.survey(slots.index.used_values())
    return [dict(file=item.file, line=item.line, value=item.value, slot=item.slot.label, form=item.form, key=list(map(str, item.slot.key)), places=item.places,
                 constants=[constant.name for constant in slots.vocabularies.with_value(item.value)][:5])
            for file in files_of(slots, options) for item in unnamed.of_file(file)]


def print_repeated(slots, options):
    rows = repeated_rows(slots, options)
    if options.json:
        with open(options.json, "w", encoding="utf-8") as stream:
            json.dump(rows, stream, ensure_ascii=False, indent=0)
    else:
        for row in rows:
            print("{file}:{line} {value!r} {form} | {slot} | {} places in {} files | constants {constants}".format(len(row["places"]), len({item[0] for item in row["places"]}), **row))
    print("{} findings".format(len(rows)), file=sys.stderr)
    return 0


if __name__ == "__main__":
    stay_offline()
    sys.exit(main())
