# The graph of the project

English | [Русский](graph.ru.md)

The graph answers questions about the project: who calls a function, who writes a field, which tests check it. Every answer says if it is complete. The review works without the graph too.

```bash
raccode graph callers Order.close    # who calls the method
raccode graph writers Order.status   # who writes the field
raccode graph tests Order.close      # which tests run it
```

A real answer:

```text
$ raccode graph callers price_with_delivery
function price_with_delivery  orders/prices.py:6
  in tests 1 places (--tests lists them): orders/test_prices.py 1
  1 places, no other place seen (a call by a name made at run time stays possible: not a reason to delete by itself)
```

## Questions

A definition is written as a name, `Class.method`, `app.models.Order`, `path/file.py::Class.method` or `path/file.py:120`.

| Question | Answer |
|---|---|
| `find` | definitions with this name |
| `callers` | who calls it; for a class: who makes objects of it, for a property: who reads it |
| `callees` | what it calls |
| `uses` | every place that means it |
| `readers`, `writers` | who reads or sets a field, an attribute or a constant |
| `subclasses` | the classes below a class |
| `tests` | tests that run it or may run it |
| `copies` | functions that do the same work, whole or in part |
| `neighbours` | one step around it: what it uses and what uses it |
| `path A B` | how A leads to B through calls, routes, signals and templates |
| `build` | build the graph again |
| `refresh` | read the edited files in the background |
| `json` | questions of another program, see below |

| Option | What it does |
|---|---|
| `--root FOLDER` | a folder of the project; without it the current one |
| `--limit N` | at most N places, 40 without it |
| `--tests` | list every place in the tests, not only a number per file |
| `--old` | answer from the saved graph, do not look for edited files |
| `--quick` | right after an edit: read the changed lines without full types |
| `--times` | show how long the steps took |

| Exit code | Meaning |
|---|---|
| 0 | an answer |
| 1 | there is no such definition |
| 2 | wrong arguments |
| 3 | no graph can be made here |
| 5 | an answer without types: the type engine is not installed |

## How to read an answer

- The code of the project comes first. Places in tests are given as a number per file; `--tests` lists them all.
- "no other place seen" means that no other place is visible. A call by a name that is put together while the program runs stays possible. Do not delete code only because of this answer.
- When there is a sign that the name is taken in another way (a text, a dictionary, an Enum, a file with an error), the answer is "not complete" and gives the reason.
- "possible" marks a place where the type of the object is not known.

The type engine (`pyrefly`) is installed together with the package. Without it the graph knows only names: the first line of the answer is the command that installs it, almost all places are marked "possible", and the exit code is 5.

## What the graph does not see

These cases do not make an answer "not complete", if nothing else is said:

- `getattr(obj, name)` with a name put together while the program runs, on an object of an unknown type: the place is named in `limits`. For a module that is chosen while the program runs (`getattr(import_module(path), name)`), it is a reason for "not complete" for every function of the project.
- `vars(module)[name]`, `locals()[name]`, `__getattr__` of a module, a field inside a text: `"{0.width}".format(box)`.
- Fields of a model that are taken all at once: `.values()` without names, `_meta.fields`, `model_to_dict`. A form, a serializer and an admin page are named as a reason.
- `try: from fast import calc` with `except ImportError: from slow import calc`: the first call is marked "certain", although the second one may work.
- Templates outside of the folders `templates`, `jinja2` and `jinja`; JavaScript, SQL, shell.
- Right after an edit (`--quick`) the files that import the changed one are marked "possible". A type that came through a third file stays old until everything is read again.
- `tests` does not find everything. In a big project with factories and signals it finds about half of the real pairs of a function and a test. It is a hint what to run first, not a replacement for the whole run.

## For other programs

Another program asks with `raccode graph json`: questions as JSON in, answers as JSON out. This call does not wait until a graph is built. `raccode graph refresh` starts the building in the background. The format is described at the top of `graph/programs.py` in the package.

## Windows

The graph was never run on Windows. Its paths, locks and file names were only simulated in tests.
