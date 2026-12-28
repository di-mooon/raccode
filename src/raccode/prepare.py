"""The kept facts of a project (--build-index): made in the background at the start of a session, so that the check after an
edit finds them ready.

One process for a project: a lock the system frees with the process, however it ends. A process killed at any moment leaves
whole files: the facts of index.py are saved every few seconds and the next process goes on from there, those of the copies
(clones/) are written at their end. It writes nothing to the output, works at a low priority (people and tests come first)
and never outlives LIFE_SECONDS."""
import os
import sys
import threading
import time

from raccode.clones import api as clones
from raccode.core import list_repository_code_files, run_git
from raccode.index import index_cache_path, load_index_entries

LOCK_NAME = "raccode-build.lock"
SAVE_SECONDS = 3
LIFE_SECONDS = 600
LOW_PRIORITY = 15   # nice; on Windows the program that starts this process gives it the priority
FORGOTTEN_SECONDS = 3600   # a temporary file of that age belongs to a process that was killed


def take_lock(path):
    """The open lock file, None when another process has it. It is kept open to the end of the process."""
    lock_file = open(path, "a+b")
    try:
        if os.name == "nt":
            import msvcrt
            lock_file.seek(0)
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock_file.close()
        return None
    return lock_file


def remove_forgotten(folder):
    """Temporary files of the caches (<cache>.<process>.tmp) that a killed process left."""
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if name.startswith("raccode-") and name.endswith(".tmp"):
            try:
                if time.time() - os.path.getmtime(path) > FORGOTTEN_SECONDS:
                    os.remove(path)
            except OSError:
                pass   # another process was faster, or has it open


def end_in_time(seconds):
    """A git or a disk that hangs must not leave this process behind."""
    watcher = threading.Timer(seconds, os._exit, [1])
    watcher.daemon = True
    watcher.start()


def build_index():
    """Reads what is new in the project into the caches; the exit code."""
    lock_path = (run_git(["rev-parse", "--git-path", LOCK_NAME]) or "").strip()
    lock_file = take_lock(lock_path) if lock_path else None
    if lock_file is None:
        return 0
    end_in_time(LIFE_SECONDS)
    if hasattr(os, "nice"):
        os.nice(LOW_PRIORITY)
    with lock_file:
        remove_forgotten(os.path.dirname(os.path.abspath(lock_path)))
        if index_cache_path():
            load_index_entries(list_repository_code_files(), save_seconds=SAVE_SECONDS)
        clones.project_indexes(clones.default_cache_path(), with_left_out=False)
    return 0


def main():
    try:
        return build_index()
    except (OSError, ValueError, RecursionError, MemoryError) as error:   # the check after an edit works without the index
        print("the index of the project was not built: {}".format(error), file=sys.stderr)
        return 1
