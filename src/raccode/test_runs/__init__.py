"""raccode tests: what only a run of the tests can tell. The other checks read code, this part runs it.

command.py   the command line and the order of the steps
project.py   the Python, the pytest folder and the test files of the checked project
process.py   one pytest process with its limits; inside.py is the program that runs in it, in the Python of the project
branches.py  which test ran which branch
changes.py   the functions and tests the branch wrote
mutants.py   small faults put into the code
trials.py    the runs of the tests against these faults
texts.py     what a test imports and asks for, by its words
same_rows.py rows of parametrize that check one case
report.py    the text and the JSON
"""
CODES_OF_TEST_RUNS = frozenset({"SAME_PATH_ROWS", "CHANGE_NOT_CAUGHT", "CHANGE_NOT_RUN"})
