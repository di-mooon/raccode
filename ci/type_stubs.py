#!/usr/bin/env python3
"""The type stubs inside the package: src/raccode/stubs/ is a copy of the packages that the group `stubs` of pyproject.toml names.

    uv run --only-group stubs python ci/type_stubs.py           # is the copy the same as the packages of uv.lock?
    uv run --only-group stubs python ci/type_stubs.py --write   # copy them again, after a new version in pyproject.toml and `uv lock`

As dependencies they brought Django along and allowed a project only one version of django-stubs next to this package."""
import argparse
import importlib.metadata
import shutil
import sys
from pathlib import Path, PurePosixPath

STUBS = Path(__file__).resolve().parents[1] / "src" / "raccode" / "stubs"
PACKAGES = ("django-stubs", "django-stubs-ext", "djangorestframework-stubs", "celery-types", "types-PyYAML", "asgiref")
PLUGINS = ("mypy_",)   # folders with programs for mypy
# They have no stubs of their own, their code is read as one: the stubs of Django import types from both, and without asgiref nothing is known of
# what comes back through sync_to_async and async_to_sync
RUNTIME = ("django_stubs_ext", "asgiref")
VERSIONS = "versions.txt"


def files_of(name):
    """{path in the folder of the stubs: bytes} of one installed package, with its licence."""
    package, found = importlib.metadata.distribution(name), {}
    for file in package.files or ():
        path = PurePosixPath(file.as_posix())
        if ".dist-info" in path.parts[0]:
            if path.name.upper().startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE")):
                found["licenses/{}/{}".format(name, path.stem + ".txt")] = file.locate().read_bytes()
        elif path.suffix == ".pyi" or path.name == "py.typed" or path.suffix == ".py" and path.parts[0] in RUNTIME:
            if not path.parts[0].startswith(PLUGINS):
                found[str(path.with_suffix(".pyi") if path.suffix == ".py" else path)] = file.locate().read_bytes()
    if not any(path.startswith("licenses/") for path in found):
        raise SystemExit("type-stubs: {} has no licence file: it cannot be copied into the package".format(name))
    return {path: text.replace(b"\r\n", b"\n") for path, text in found.items()}


def wanted():
    files = {}
    for name in PACKAGES:
        files.update(files_of(name))
    files[VERSIONS] = "".join("{}=={}\n".format(name, importlib.metadata.version(name)) for name in PACKAGES).encode()
    return files


def present():
    return {path.relative_to(STUBS).as_posix(): path.read_bytes().replace(b"\r\n", b"\n") for path in STUBS.rglob("*") if path.is_file()}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="copy the stubs of the installed packages into src/raccode/stubs/")
    write = parser.parse_args().write
    try:
        new = wanted()
    except importlib.metadata.PackageNotFoundError as error:
        raise SystemExit("type-stubs: {} is not installed. Run: uv run --only-group stubs python ci/type_stubs.py".format(error.name)) from error
    if write:
        if STUBS.is_dir():
            shutil.rmtree(STUBS)
        for path, text in new.items():
            target = STUBS / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(text)
    old = present()
    different = sorted(path for path in old.keys() | new.keys() if old.get(path) != new.get(path))
    if different:
        print("type-stubs: src/raccode/stubs/ is not what uv.lock names: {} files differ, the first one: {}. Run: uv run --only-group stubs python "
              "ci/type_stubs.py --write".format(len(different), different[0]))
        return 1
    print("type-stubs: ok, {} files: {}".format(len(new), ", ".join(new[VERSIONS].decode().split())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
