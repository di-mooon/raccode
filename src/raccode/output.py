"""--output FILE: the whole report in a file, always UTF-8. A shell writes ">" in its own encoding (PowerShell 5.1: UTF-16)."""
import contextlib
import io
import os
import sys


def report_place(parser, path):
    """The full path of --output, taken before the program changes its folder; a place that cannot hold a file ends the run here,
    not after minutes of work."""
    place = os.path.abspath(os.path.expanduser(path))
    if os.path.isdir(place):
        parser.error("--output: {} is a folder, name a file".format(place))
    if not os.path.isdir(os.path.dirname(place)):
        parser.error("--output: no such folder: {}".format(os.path.dirname(place)))
    return place


ATTENTION = "ATTENTION: "   # lines right after the first one: the report does not answer what was asked


def first_lines(text):
    """The first line of the report and the ATTENTION lines after it."""
    lines = text.splitlines()
    end = next((number for number, line in enumerate(lines[1:], 1) if not line.startswith(ATTENTION)), len(lines))
    return "\n".join(lines[:end])


@contextlib.contextmanager
def report_to(place, with_summary=False):
    """What the block prints goes to the file; the screen gets its name, with_summary: after the first lines of the report.
    A file that cannot be written (open in another program): the report is printed, the work is not lost."""
    text = io.StringIO()
    with contextlib.redirect_stdout(text):
        yield
    try:
        with open(place, "w", encoding="utf-8", errors="replace", newline="\n") as report_file:
            report_file.write(text.getvalue())
    except OSError as error:
        sys.stderr.write("--output: {} was not written: {}\n".format(place, error))
        sys.stdout.write(text.getvalue())
        return
    if with_summary:
        print(first_lines(text.getvalue()))
    print("The whole report: " + place)
