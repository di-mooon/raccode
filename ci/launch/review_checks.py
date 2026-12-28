"""Stands in for a program that starts the checks: runs the sources of this clone and passes what such a program may pass (package_source.py).

    python ci/launch/review_checks.py [arguments of raccode]

The tests and the banks use it. A real program finds the installed package and passes files of its own.
"""
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import package_source  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, str(package_source.source_folder(ROOT)))


def start(*arguments):
    os.environ.update(package_source.passed_by_a_program(ROOT))
    from raccode.__main__ import main
    return main([*arguments, *sys.argv[1:]])


if __name__ == "__main__":
    sys.exit(start())
