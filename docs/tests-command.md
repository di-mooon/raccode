# The command `tests`

English | [Русский](tests-command.ru.md)

The ordinary report reads the code and runs nothing. This separate command runs the tests of your project and answers one question: would the tests notice a mistake in the code you changed?

```bash
raccode tests                 # the branch: the changed functions
raccode tests app/price.py    # the whole file, as if all of it were new
raccode tests --json          # everything as one JSON object
```

| Rule | What it means |
|---|---|
| `CHANGE_NOT_RUN` | no test runs the changed lines |
| `CHANGE_NOT_CAUGHT` | the tests run the line, but do not notice a mistake that was put there |
| `SAME_PATH_ROWS` | rows of `parametrize` check one and the same case; off by default, switch it on with `enable = ["SAME_PATH_ROWS"]` |

## How to start

1. Install `pytest` and `pytest-cov` into the environment of the project you check, not into the environment of this package. Tests written with `unittest` or for Django are run by pytest too; `pytest-django` is not required.
2. Run the command in the root of the repository. It takes Python from the active environment, otherwise from `.venv` of the project.
3. Read the part `NOT MEASURED`: it names everything the command learned nothing about, and why.

A real report. The function gives a discount from 100 and a bigger one above 1000; the tests try 50 and 200:

```text
Test runs: 1 function, 3 of 4 statements run by 2 tests, 3 faults put into the code; 2 findings in 1 s; compared with main.

CHANGED CODE NO TEST RUNS: 1
  price.py:3 [CHANGE_NOT_RUN] discount(): no test runs line 3. Fix: add a case that goes this way to the test of the nearest entry point (a request, a command, a public function) and check its result.

NO TEST NOTICES A FAULT PUT HERE: true, look whether it matters: 1
  price.py:4 [CHANGE_NOT_CAUGHT] discount(): `total >= 100` is turned into `total > 100`, and every test that runs it stays green (2 tests: test_price.py::test_large_order, test_price.py::test_small_order). Shown again by: raccode tests price.py. Fix: add the value at this limit, or the input that goes this way; a fault that cannot change what the function does needs nothing.

NOT MEASURED, so nothing is known about it: 1
  whether a test notices that in price.py:1 discount() `total > 1000` is turned into `total >= 1000`: no test runs the lines under this condition: ask again when one does
```

The exit code is 0 when something was measured, with findings too. It is 4 when nothing was measured; the first line says why.

## How to read the findings

- Findings in code that decides who may do what, that deletes, computes exact sums or saves come first: `On it hangs …`. In JSON every finding has `whole_function`: `true` when no test runs the function, or nobody notices that its body is gone.
- The findings are almost always true, but not each of them matters. On recent changes in projects of other people about 4 of 10 were worth a test of their own. Ask yourself: does the named mistake change what the function promises?
- `In doubt` in `CHANGE_NOT_RUN`: some tests failed or could not be loaded, and working ones might have reached this code. They import it, take a fixture that imports it, or send a request to the application where it stands behind an address. Install everything the tests of the project need, and run the command again.
- The command does not ask about a function where only the layout, comments or words of messages are new. It names the function in `Note:` (in JSON: `changed_only_in_words`), with the number of such lines in the other functions. In doubt it asks: a line moved out of a `with`, or another setting of the log, counts as a change.
- Lines that only print, or catch an error and say nothing, are listed in `Note:`. The command looks at the body of a function, not at its signature. A condition with only a line of the log under it gets no mistake.
- You agree that there is nothing to test: write `# noqa: RVC162 reason` at the end of the line the report named.
- When the time is over, the report has what was measured until then. Name fewer files, or raise `tests-time-limit`.
- The command does not look for unnecessary tests. An exact repeat is found by `DUPLICATE_TEST` of the ordinary report, without a run. A test that goes the same way with another value almost always checks another case, for example a leap year and an ordinary one. Do not delete it.

## What the command may touch

The mistakes are put into the memory of the process that runs the tests. The source files are not changed. The command itself deletes and repairs nothing, you decide.

First the tests run as with an ordinary `pytest`, only without the internet. Then come the runs with a mistake. These runs may not do anything that stays after the process ends:

- change files outside of a temporary folder, and every run has its own one;
- start programs;
- connect to servers the test did not start itself;
- work in databases other than their own test databases.

Lines that an ordinary run adds to a log go into a temporary file, the log itself is not changed. A test that needs something forbidden says nothing about mistakes and is named in `NOT MEASURED`.

**This protects from an accident, not from harmful code of somebody else.** A test that was written to get around it will get around it. Run such code only in a container.

A run that writes without end is stopped: more than 200,000 files or 2 GB in its temporary folder. On an almost full disk the limit is an eighth of the free space, but at least 64 MB. The answer has it as `NOT MEASURED` with the reason.

Requests of the tests to the internet are refused; `tests-network = true` allows them. Processes the tests start themselves are not seen.

If nothing can be lost, for example in a copy of the project or on a test machine, `tests-disposable = true` allows everything named here.

## Libraries in C

A library in C can get around these limits. When the tests load one that is not known as harmless, the kernel holds the run with a mistake. This works on Linux (x86-64, a kernel with Landlock and seccomp): files are changed only in the temporary folder, and there are no new processes, no signals to others and no connections.

- A test that needs one of these things says nothing about mistakes and is named. This is also so for a connection to its own server, `multiprocessing.Lock` and shared memory.
- Changes of rights, owner and time of a file do nothing under this limit. If Python code of the test run made such a change, or caught the refusal and went on, a mistake the test did not notice is told as `NOT MEASURED`. What is not seen: a library in C changed rights itself, or got a refusal and said nothing. Then "no test notices" may be wrong.
- There is no such limit on Windows and macOS, on other processors, on an old kernel, in a container that forbids it, and when the tests load a known driver of a database server (`psycopg2`, `asyncpg`, `mysqlclient`, `pyodbc` and similar). There no mistakes are put in at all when such a library is loaded. The reason stands in the report and in JSON (`no_kernel_limit`).
- Common libraries where this happens: `grpc`, `pycurl`, `uvloop`, `gevent`, `ddtrace`, `scipy`.
- These do not get in the way: `psycopg2`, `psycopg`, `Pillow`, `numpy`, `pandas`, `cryptography`, `pydantic`, `orjson`, `hiredis`, `pywatchman`, `psutil` (except on Windows).
- `lxml` writes files and uses the network itself, past the limits. It is let through only if no `.py` file of the project names it, so that it came with another library. What stays possible: because of a mistake such a library writes the wrong file through `lxml`, and nothing stops it.

These things are not seen either:

- what `ctypes` does when it was loaded before the limits, and `readline`;
- the SQL of a function or a trigger that is already in the database;
- the SQL of a handler of `connection_created` while Django makes the test database;
- rare SQL of MySQL with the name of another database;
- code that takes `set_authorizer` off a SQLite connection;
- writing into a socket with `os.write` or `_socket` directly.

## Databases

Every run of Django tests gets its own test database, with a name that ends in `_rc…`, whatever name stands in `TEST NAME`. Your test database is not touched. The name works before the first line of the project's code, whoever makes the databases: `conftest.py` on import, a plugin from `pytest.ini`, a runner of your own, or `manage.py test` that a test starts itself.

**The run without a mistake does what your tests do themselves.** If their settings make them work in a database that already exists, that data is lost here too. Examples: the pytest-django recipe "existing external database", a runner of your own, psycopg2 without Django, `manage.py flush` in a test. The same is true for tests that delete `MEDIA_ROOT`.

Not protected:

- the SQL of the project itself (`DROP DATABASE` in `conftest.py`) in the run without a mistake;
- a connection by name past Django;
- a Python that a test starts with its own `PYTHONPATH`, without this variable, or with `-E` or `-I`.

A program started by a test makes the database under the name of its own run. A test that then connects by the name from the settings will not find it.

### Other databases on the server

If the server of the test databases has other databases too, no mistake is put in at all. Templates, `test_…` databases and, in PostgreSQL, empty ones do not count. The same happens if the list cannot be read. The command names the databases and gives a ready line that starts a temporary server in docker. If nothing on the server can be lost, a person sets the environment variable `REVIEW_TESTS_SHARED_SERVER=yes`. SQLite works without it.

On the server the databases of this command have a mark: a comment in PostgreSQL, a table `reviewtests_…` in MySQL. A database without the mark is neither used nor deleted. With `pytest-django` these databases stay on the server until the next start of the command. It makes them again, also those left by a run that was stopped.

If the Django tests would work in the real database, the run stops before the first query, with exit code 4.

### SQL in the runs with a mistake

- Through psycopg2, psycopg and mysqlclient only SQL passes that is on a list of kinds that stay inside one database, in migrations and signals too. Everything else is forbidden and named.
- Inside `DO` and the body of a function `CREATE SCHEMA` and `GRANT` are forbidden too. With a migration that has them, no mistakes are put in.
- Also forbidden: functions that are not in SQL or PL/pgSQL (C, Python), names and blocks written as `U&"…"`, SQL that comes as a value (`DO %s`), and direct calls of `psycopg.pq`.
- SQL that the server itself puts together (`EXECUTE` in `DO` and in the body of a function, `query_to_xml` with a text that is not fixed) passes in a run with a mistake only if the same text was there in the run without it, as in migrations.
- Not seen: what a function that is already in the database does with new arguments, for example `SELECT f('DROP ROLE x')`.
- The limits were not tried with a real MySQL server. The command says so itself.

### SQLite files

Test databases of SQLite that are files are made in the temporary folder of the command, not in the project. Code that looks for another file next to the test database will not find it there.

If the engine of the project sets the place of the file, the command deletes at the end what it made itself. After a run that was stopped such a file stays, and you delete it. A SQLite file that this run did not make is neither overwritten nor deleted. So a test or the whole run fails and names the file, if the engine of the project sets such a name or if `default_1.sqlite3` of a stopped `--parallel` lies next to it.

## Windows

The command was never run on Windows. There is no limit from the kernel there: when the tests load a library in C that is not known as harmless, no mistakes are put in.
