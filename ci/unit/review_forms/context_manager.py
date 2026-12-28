"""Forms of the CONTEXT_MANAGER sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/files.py",)

FORMS = [
    Form("CONTEXT_MANAGER/close-outside-finally", "naming: a file of a storage closed after a loop of writes", FLAGGED, '''
def export(storage, path, rows, write_row):
    csv_file = storage.open(path, "w")  # <-
    for row in rows:
        write_row(csv_file, row)
    csv_file.close()
'''),
    Form("CONTEXT_MANAGER/close-outside-finally", "receiver: urlopen() response closed after read", FLAGGED, '''
from urllib.request import urlopen


def read_chunk(request, amount):
    response = urlopen(request)  # <-
    data = response.read(amount)
    response.close()
    return data
'''),
    Form("CONTEXT_MANAGER/close-outside-finally", "allowed: # noqa: SIM115 of the analog ruff rule on the line", NOT_FLAGGED, '''
def export(storage, path, rows, write_row):
    csv_file = storage.open(path, "w")  # noqa: SIM115 - held by the exporter  # <-
    for row in rows:
        write_row(csv_file, row)
    csv_file.close()
'''),
    Form("CONTEXT_MANAGER/close-outside-finally", "allowed: # noqa of an unrelated rule (E501) does not turn it off", FLAGGED, '''
def export(storage, path, rows, write_row):
    csv_file = storage.open(path, "w")  # noqa: E501  # <-
    for row in rows:
        write_row(csv_file, row)
    csv_file.close()
'''),
    Form("CONTEXT_MANAGER/close-outside-finally", "receiver: a local file read once and closed", NOT_FLAGGED, '''
def schema(path):
    f = open(path)  # <-
    text = f.read()
    f.close()
    return text
'''),
    Form("CONTEXT_MANAGER/close-outside-finally", "wrapping: closed in finally", NOT_FLAGGED, '''
def export(storage, path, rows, write_row):
    csv_file = storage.open(path, "w")  # <-
    try:
        for row in rows:
            write_row(csv_file, row)
    finally:
        csv_file.close()
'''),
    Form("CONTEXT_MANAGER/close-outside-finally", "receiver: process.stdout.close() closes a pipe, not the process", NOT_FLAGGED, '''
import subprocess


def journal_lines(command):
    journal = subprocess.Popen(command, stdout=subprocess.PIPE)  # <-
    grep = subprocess.Popen(["grep", "x"], stdin=journal.stdout, stdout=subprocess.PIPE)
    journal.stdout.close()
    return grep.communicate()[0]
'''),
    Form("CONTEXT_MANAGER/close-outside-finally", "binding: the resource enters a with block later", NOT_FLAGGED, '''
import tempfile


def dump(entries, write):
    fd = tempfile.NamedTemporaryFile(delete=False)  # <-
    with fd:
        write(fd, entries)
    fd.close()
    return fd.name
'''),
    Form("CONTEXT_MANAGER/cleanup-after-yield", "iteration: rmtree after yield, not in finally", FLAGGED, '''
import contextlib
import shutil
import tempfile


@contextlib.contextmanager
def temp_dir():
    path = tempfile.mkdtemp()
    yield path  # <-
    shutil.rmtree(path)
'''),
    Form("CONTEXT_MANAGER/cleanup-after-yield", "binding: a value saved before the yield is restored after it", FLAGGED, '''
from contextlib import contextmanager


@contextmanager
def override(settings, value):
    old = settings.mode
    settings.mode = value
    yield  # <-
    settings.mode = old
'''),
    Form("CONTEXT_MANAGER/cleanup-after-yield", "wrapping: try: yield finally: cleanup", NOT_FLAGGED, '''
import contextlib
import shutil
import tempfile


@contextlib.contextmanager
def temp_dir():
    path = tempfile.mkdtemp()
    try:
        yield path  # <-
    finally:
        shutil.rmtree(path)
'''),
    Form("CONTEXT_MANAGER/cleanup-after-yield", "arguments: code after yield only reports success (exit_json, a check)", NOT_FLAGGED, '''
from contextlib import contextmanager


@contextmanager
def api_connection(module):
    module.connect()
    yield  # <-
    module.exit_json(changed=module.changed)
'''),
    Form("CONTEXT_MANAGER/cleanup-after-yield", "async: asynccontextmanager closes after yield", FLAGGED, '''
from contextlib import asynccontextmanager


@asynccontextmanager
async def session(factory):
    db = factory()
    yield db  # <-
    await db.close()
'''),
    Form("CONTEXT_MANAGER/exit-returns-true", "naming: __exit__ returns True", FLAGGED, '''
class Quiet:
    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        return True  # <-
'''),
    Form("CONTEXT_MANAGER/exit-returns-true", "naming: __exit__ returns None", NOT_FLAGGED, '''
class Quiet:
    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        return None  # <-
'''),
    Form("CONTEXT_MANAGER/lazy-reader-returned", "iteration: csv.reader of a file returned from its with", FLAGGED, '''
import csv


def rows(path):
    with open(path) as handle:
        return csv.reader(handle)  # <-
'''),
    Form("CONTEXT_MANAGER/lazy-reader-returned", "iteration: list(csv.reader(...)) read inside the with", NOT_FLAGGED, '''
import csv


def rows(path):
    with open(path) as handle:
        return list(csv.reader(handle))  # <-
'''),
    Form("CONTEXT_MANAGER/exit-returns-true", "binding: return True only when nothing was raised", NOT_FLAGGED, '''
class Guard:
    def __exit__(self, ex_type, ex_value, ex_traceback):
        if not ex_value:
            return True
        raise ex_value
''', "app/guard_a.py"),
    Form("CONTEXT_MANAGER/exit-returns-true", "binding: return True under a test of another value", FLAGGED, '''
class Guard:
    def __exit__(self, ex_type, ex_value, ex_traceback):
        if not self.strict:
            return True  # <-
''', "app/guard_b.py"),
    Form("CONTEXT_MANAGER/cleanup-after-yield", "strings: the docstring says there is deliberately no finally",
         NOT_FLAGGED, '''
from contextlib import contextmanager


@contextmanager
def rebuild_in_progress(folder):
    """Flag the index as incomplete for the rebuild. There is deliberately
    no try/finally: an error must leave the marker for the next retry."""
    marker = folder / "rebuild"
    marker.touch()
    yield  # <-
    marker.unlink(missing_ok=True)
''', "app/marker_a.py"),
    Form("CONTEXT_MANAGER/cleanup-after-yield", "strings: a docstring that does not explain the missing finally",
         FLAGGED, '''
from contextlib import contextmanager


@contextmanager
def rebuild_in_progress(folder):
    """Flag the index as incomplete for the duration of a rebuild."""
    marker = folder / "rebuild"
    marker.touch()
    yield  # <-
    marker.unlink(missing_ok=True)
''', "app/marker_b.py"),
    Form("CONTEXT_MANAGER/close-outside-finally", "arguments: tarfile.open(fileobj=) over an io.BytesIO buffer",
         NOT_FLAGGED, '''
import io
import os
import tarfile


def pack(folder):
    buffer = io.BytesIO()
    tar = tarfile.open(fileobj=buffer, mode="w:bz2")  # <-
    for name in os.listdir(folder):
        tar.add(os.path.join(folder, name), arcname=name)
    tar.close()
    return buffer.getvalue()
''', "app/pack_a.py"),
    Form("CONTEXT_MANAGER/close-outside-finally", "wrapping: ZipFile over the file object of an enclosing with",
         NOT_FLAGGED, '''
import zipfile


def export(storage, name, reports):
    with storage.open(name, "wb") as output:
        archive = zipfile.ZipFile(output, "w")  # <-
        for report in reports:
            archive.writestr(report.name, report.render())
        archive.close()
''', "app/pack_c.py"),
    Form("CONTEXT_MANAGER/close-outside-finally", "binding: zipfile.ZipFile(io.BytesIO(data)) inline", NOT_FLAGGED,
         '''
import io
import zipfile


def names(data):
    archive = zipfile.ZipFile(io.BytesIO(data))  # <-
    listed = [info.filename for info in archive.infolist()]
    archive.close()
    return listed
''', "app/pack_d.py"),
    Form("CONTEXT_MANAGER/close-outside-finally", "arguments: tarfile.open(fileobj=) over a file of the disk", FLAGGED, '''
import os
import tarfile


def pack(folder, target):
    handle = open(target, "wb")
    tar = tarfile.open(fileobj=handle, mode="w:bz2")  # <-
    for name in os.listdir(folder):
        tar.add(os.path.join(folder, name), arcname=name)
    tar.close()
''', "app/pack_b.py"),
    Form("CONTEXT_MANAGER/exit-returns-true", "wrapping: return True in an except of one named error", NOT_FLAGGED, '''
class Event:
    def __exit__(self, ex_type, ex_value, ex_traceback):
        try:
            finish(self.name)
        except ActionNotFound:
            if self.graceful:
                return True  # <-
        return False
''', "app/guard_c.py"),
    Form("CONTEXT_MANAGER/exit-returns-true", "wrapping: return True in a broad except", FLAGGED, '''
class Event:
    def __exit__(self, ex_type, ex_value, ex_traceback):
        try:
            finish(self.name)
        except Exception:
            return True  # <-
        return False
''', "app/guard_d.py"),
    Form("CONTEXT_MANAGER/exit-returns-true", "naming: a comment above says why the error is suppressed", NOT_FLAGGED, '''
class Reporter:
    def __exit__(self, ex_type, ex_value, ex_traceback):
        report(ex_value)
        # suppress the exception: it was logged and reported, raising
        # would block the rest of boot
        return True  # <-
''', "app/guard_e.py"),
    Form("CONTEXT_MANAGER/exit-returns-true", "strings: the docstring of __exit__ says errors are swallowed on purpose",
         NOT_FLAGGED, '''
class BestEffort:
    def __exit__(self, ex_type, ex_value, ex_traceback):
        """Errors of the block are swallowed on purpose: the step is best-effort."""
        return True  # <-
''', "app/guard_g.py"),
    Form("CONTEXT_MANAGER/exit-returns-true", "naming: a TODO comment above is no reason", FLAGGED, '''
class Reporter:
    def __exit__(self, ex_type, ex_value, ex_traceback):
        report(ex_value)
        # TODO: stop hiding errors here later
        return True  # <-
''', "app/guard_f.py"),
    Form("CONTEXT_MANAGER/close-outside-finally", "wrapping: closed in an except that re-raises and after the try",
         NOT_FLAGGED, '''
def write(fs, path, chunks):
    out = fs.open(path, "wb")
    try:
        for chunk in chunks:
            out.write(chunk)
    except Exception:
        out.close()
        raise
    out.close()
''', "app/writer_a.py"),
    Form("CONTEXT_MANAGER/close-outside-finally", "wrapping: closed in an except that swallows", FLAGGED, '''
def write(fs, path, chunks):
    out = fs.open(path, "wb")  # <-
    try:
        for chunk in chunks:
            out.write(chunk)
    except ValueError:
        out.close()
        raise
    out.close()
''', "app/writer_b.py"),
    Form("CONTEXT_MANAGER/close-outside-finally", "wrapping: a sample script a developer runs from a terminal",
         NOT_FLAGGED, '''
from urllib.request import Request, urlopen


def read_range(url, start, end):
    response = urlopen(Request(url, headers={"Range": "bytes=%d-%d" % (start, end)}))
    data = response.read()
    response.close()
    return data


if __name__ == "__main__":
    print(read_range("https://example.com/disk.ova", 0, 99))
''', "samples/deploy_ova.py"),
    Form("CONTEXT_MANAGER/close-outside-finally", "wrapping: the same reader in a module of the application",
         FLAGGED, '''
from urllib.request import Request, urlopen


def read_range(url, start, end):
    response = urlopen(Request(url, headers={"Range": "bytes=%d-%d" % (start, end)}))  # <-
    data = response.read()
    response.close()
    return data
''', "app/ova.py"),
    Form("CONTEXT_MANAGER/cleanup-after-yield", "binding: after yield fills its own snapshot and logs the change", NOT_FLAGGED, '''
from contextlib import contextmanager


def settings_snapshot(obj):
    return dict(obj.settings)


@contextmanager
def log_settings_changes(obj, action):
    old_data = settings_snapshot(obj)
    old_css = obj.css
    yield  # <-
    new_data = settings_snapshot(obj)
    old_data["css"] = str(old_css)
    obj.log_action(action, old_data=old_data, new_data=new_data)
'''),
    Form("CONTEXT_MANAGER/cleanup-after-yield", "binding: a value saved before the yield is put back into a dict of the caller", FLAGGED, '''
from contextlib import contextmanager


@contextmanager
def override(config, key, value):
    old = config[key]
    config[key] = value
    yield  # <-
    config[key] = old
'''),
    Form("CONTEXT_MANAGER/exit-returns-true", "wrapping: under a test of the kind of the error and a switch", NOT_FLAGGED, '''
class Limit:
    def __exit__(self, kind, error, trace):
        if self.suppress and kind is TimeoutError:
            return True
''', "app/limits.py"),
    Form("CONTEXT_MANAGER/exit-returns-true", "wrapping: under a test for any Exception", FLAGGED, '''
class Limit:
    def __exit__(self, kind, error, trace):
        if isinstance(error, Exception):
            return True  # <-
''', "app/limits_any.py"),
    Form("CONTEXT_MANAGER/exit-returns-true", "binding: the error went to the hook of the interpreter", NOT_FLAGGED, '''
import sys


class Guard:
    def __exit__(self, kind, error, trace):
        if error is None:
            return False
        sys.unraisablehook(Report(kind, error, trace))
        return True
''', "app/guard.py"),
    Form("CONTEXT_MANAGER/close-outside-finally", "receiver: a local file, a socket and a database file close themselves", NOT_FLAGGED, '''
import socket
import sqlite3


def export(path, rows, write_row):
    csv_file = open(path, "w")
    link = socket.socket()
    base = sqlite3.connect(path)
    other = path.open("w")
    for row in rows:
        write_row(csv_file, link, base, other, row)
    csv_file.close()
    link.close()
    base.close()
    other.close()
''', "app/local_handles.py"),
    Form("CONTEXT_MANAGER/close-outside-finally", "receiver: a document of another library", FLAGGED, '''
import pymupdf


def text_of(path):
    document = pymupdf.open(path)  # <-
    text = "".join(page.get_text() for page in document)
    document.close()
    return text
''', "app/documents.py"),
    Form("CONTEXT_MANAGER/cleanup-after-yield", "wrapping: the handler of every error does the same undo", NOT_FLAGGED, '''
from contextlib import contextmanager


@contextmanager
def reserved(place):
    place.reserve()
    try:
        yield place
        place.release()
        print("done")
    except Exception:
        place.release()
        raise
'''),
    Form("CONTEXT_MANAGER/cleanup-after-yield", "wrapping: the handler does something else", FLAGGED, '''
from contextlib import contextmanager


@contextmanager
def reserved(place):
    place.reserve()
    try:
        yield place  # <-
        place.release()
    except Exception:
        print("failed")
        raise
'''),
]

AXES = {
    "CONTEXT_MANAGER/close-outside-finally": {
        "arguments": "n/a: the arguments of the factory do not change the form",
        "iteration": "n/a: a loop between open and close is one of the forms that can fail",
        "strings": "n/a: no strings in the form",
        "async": "n/a: async resources use async with; aclose is the same close helper",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "CONTEXT_MANAGER/cleanup-after-yield": {
        "naming": "n/a: contextmanager and asynccontextmanager are matched by the decorator name",
        "receiver": "n/a: the cleanup receiver is not resolved",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "CONTEXT_MANAGER/exit-returns-true": {
        "receiver": "n/a: the class is the receiver",
        "arguments": "n/a: __exit__ arguments are fixed",
        "iteration": "n/a: no loop in the form",
        "binding": "n/a: the return value is a literal",
        "strings": "n/a: no strings in the form",
        "async": "n/a: __aexit__ is the same form by name",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "CONTEXT_MANAGER/lazy-reader-returned": {
        "naming": "n/a: the lazy wrappers are a fixed list",
        "receiver": "n/a: the with target is the receiver",
        "arguments": "n/a: arguments of the wrapper do not change the form",
        "binding": "n/a: a lazy reader stored in a variable first is not followed",
        "strings": "n/a: no strings in the form",
        "wrapping": "n/a: the form is the with block",
        "async": "n/a: async with of an HTTP response stays readable (left out on purpose)",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
}
