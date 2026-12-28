# Rules in plain words

English | [Русский](rules.ru.md)

There are 146 rules. For each of them this page says what it finds, what goes wrong because of it, and what to do.

Below the name of a rule you see:

- **the code and the number**: the report and the settings use them to name the rule;
- **the state**: on, off, or on in part. Many rules have several kinds, and only the exact ones work without settings;
- **who decides**: "repair before you merge" or "the reviewer decides". In the second case a finding may not matter for your project.

Examples of code and all kinds of a rule: `raccode --explain <CODE>`. Switch on a rule that is off: `enable = ["<CODE>"]` in `[tool.raccode]`. Switch one off: `ignore = ["<CODE>"]`. More about it: [settings](settings.md).
The full technical table: [rules-reference.md](rules-reference.md).

This page is made by `python ci/check_package.py --update-docs`, do not edit it by hand. Its texts are in `ci/rules_about.txt`.

## Sections

- [Copies and code nobody needs](#copies-and-code-nobody-needs): 18
- [Database: speed](#database-speed): 11
- [Correct data and requests at the same time](#correct-data-and-requests-at-the-same-time): 13
- [Access and security](#access-and-security): 13
- [Django, DRF, Celery: the code will not work as it was meant](#django-drf-celery-the-code-will-not-work-as-it-was-meant): 9
- [Errors, failures and other services](#errors-failures-and-other-services): 10
- [Tests](#tests): 11
- [Migrations](#migrations): 4
- [Rules of the project and service messages](#rules-of-the-project-and-service-messages): 4
- [Docker, CI, dependencies](#docker-ci-dependencies): 4
- [Bash scripts](#bash-scripts): 10
- [Ansible](#ansible): 9
- [PowerShell: security](#powershell-security): 9
- [PowerShell: reliability](#powershell-reliability): 14
- [PowerShell: speed and extra code](#powershell-speed-and-extra-code): 7

## Copies and code nobody needs

### A function repeats another one

`DUPLICATE_FUNCTION` · RVC035 · on in part: 12 of 16 kinds · the reviewer decides

A new function or method does what the project already has: word for word, with other names, or almost the same. Later a mistake is repaired in one copy and forgotten in the other.

**What to do.** Call the function that exists and delete the new one.

### A piece of code is repeated

`DUPLICATE_BLOCK` · RVC032 · on · the reviewer decides

Several lines in a row are already written in another place of the project, or twice in one function.

**What to do.** Move them into one function, or call the one that exists.

### A class repeats another one

`DUPLICATE_CLASS` · RVC033 · on · the reviewer decides

A new class does the same work as an existing one.

**What to do.** Keep one of them, or move what they share into a base class.

### A second constant with the same value

`DUPLICATE_CONSTANT` · RVC034 · on in part: 1 of 5 kinds · the reviewer decides

The project already has a constant with this name and this value. When the value changes, one of the two will be forgotten.

**What to do.** Import the constant that exists.

### A value is typed by hand although it has a name

`USE_EXISTING_CONSTANT` · RVC132 · on in part: 4 of 9 kinds · the reviewer decides

The code has a text or a number for which the project already has a constant or a member of choices.

**What to do.** Use the name instead of the value.

### One value in several files, and no name for it

`UNNAMED_VALUE` · RVC129 · on in part: 1 of 5 kinds · the reviewer decides

The same text, for example a status, is written in several files and has no name anywhere. A misspelling in one of them causes no error.

**What to do.** Make a constant or a TextChoices class and use it everywhere.

### A function answers a question that is already answered

`SIMILAR_FUNCTION` · RVC114 · off · the reviewer decides

A new function compares the same values as an existing one, only written in another way.

**What to do.** Read both. Keep one if they always give the same answer.

### A similar query already exists

`SIMILAR_QUERY` · RVC115 · off · the reviewer decides

A new function reads the same model with the same conditions as an existing function.

**What to do.** Call the function that exists, or move the condition into the manager of the model.

### A function that only calls another one

`WRAPPER_FUNCTION` · RVC135 · on in part: 2 of 4 kinds · the reviewer decides

The function passes its arguments to another function and adds nothing.

**What to do.** Call the other function directly.

### A class that only makes one call

`WRAPPER_CLASS` · RVC134 · off · the reviewer decides

The class has one method, and this method only calls something else.

**What to do.** Use a function or the call itself.

### Nobody uses this code

`UNUSED_NEW_CODE` · RVC131 · on in part: 14 of 21 kinds · the reviewer decides

A new function, class, method, task or component is not called anywhere. What Django, DRF and Celery call by themselves is taken into account.

**What to do.** Delete it, or connect it if that was forgotten.

### Something is left after a change

`LEFT_BEHIND` · RVC047 · on in part: 3 of 4 kinds · the reviewer decides

The branch removed the last use of a function, a constant or a template, but the definition is still there. The rule also finds a condition that now always gives one answer, and a list that is filled and never read.

**What to do.** Delete what is left.

### A parameter nobody passes

`OPTION_NEVER_PASSED` · RVC063 · on in part: 4 of 8 kinds · the reviewer decides

The function has an optional parameter, and every call leaves the default value. The part of the code for another value never runs.

**What to do.** Remove the parameter and its part of the code.

### A passed value is lost

`ARGUMENT_LOST` · RVC139 · on in part: 2 of 3 kinds · the reviewer decides

A caller passes an argument, and the function never reads it. It looks like a setting that works, but it changes nothing.

**What to do.** Use the parameter in the function, or remove it.

### Nobody reads the answer of the function

`RESULT_NOT_READ` · RVC098 · off · the reviewer decides

The function returns True, False or another sign, and no call looks at it.

**What to do.** Check the answer, or return nothing.

### The same check a second time

`ALREADY_CHECKED` · RVC004 · on in part: 12 of 18 kinds · the reviewer decides

The condition is already decided earlier: by a decorator, a permission, a base class, every caller, or a line above. The second answer will be the same.

**What to do.** Delete the second check.

### An except that is not needed

`ALREADY_HANDLED` · RVC005 · on in part: 3 of 4 kinds · the reviewer decides

The code around it already handles this error in the same way, or nothing inside the try can cause this error.

**What to do.** Delete the extra except.

### A condition that is never true

`DEAD_CHECK` · RVC026 · on in part: 1 of 3 kinds · the reviewer decides

The condition is always false, so the code under it never runs.

**What to do.** Correct the condition, or delete that part of the code.

## Database: speed

### A query for every row of a list

`N_PLUS_ONE` · RVC061 · on in part: 3 of 12 kinds · the reviewer decides

A loop over rows reads a related object, and Django asks the database for it each time. A hundred orders make a hundred extra queries.

**What to do.** Add select_related or prefetch_related.

### A serializer makes a query for every row

`DRF_N_PLUS_ONE` · RVC031 · on in part: 6 of 7 kinds · the reviewer decides

The serializer shows related objects, and the view did not load them before.

**What to do.** Add select_related or prefetch_related to the queryset of the view.

### A query inside a method of a serializer

`SERIALIZER_QUERY` · RVC102 · on in part: 3 of 8 kinds · the reviewer decides

A method of the serializer or a column of the admin page asks the database itself. In a list this happens again for every row.

**What to do.** Compute the value before, with annotate or prefetch_related.

### A database query in a loop

`QUERY_IN_LOOP` · RVC096 · on in part: 4 of 15 kinds · the reviewer decides

Inside for or while the code calls filter, get, exists, count or create.

**What to do.** Get everything with one query before the loop. Create rows with bulk_create.

### A property of the model hides a query

`QUERY_IN_PROPERTY` · RVC097 · off · the reviewer decides

A loop reads a property, and inside this property there is a query.

**What to do.** Compute the value with annotate, or load it before the loop.

### Rows are saved one by one

`SAVE_IN_LOOP` · RVC100 · on in part: 2 of 7 kinds · the reviewer decides

In a loop every row is separately saved, deleted, read again or checked for uniqueness.

**What to do.** Use update, bulk_update or one query for all rows.

### Python computes what the database can compute

`AGGREGATE_IN_PYTHON` · RVC001 · on in part: 2 of 7 kinds · the reviewer decides

A sum, a maximum or a count is made by going through loaded rows. The whole table goes into memory for one number.

**What to do.** Use aggregate, annotate or count.

### len instead of count

`LEN_OF_QUERYSET` · RVC048 · off · the reviewer decides

All rows are loaded only to learn how many there are.

**What to do.** Use count().

### Counting instead of asking if there is one

`COUNT_FOR_EXISTS` · RVC024 · off · the reviewer decides

The code counts all rows, but it only needs to know if there is at least one.

**What to do.** Use exists().

### A list without pages

`UNPAGINATED_LIST` · RVC130 · on in part: 1 of 4 kinds · the reviewer decides

The API returns a whole big table at once. With time the answer becomes slow and heavy.

**What to do.** Add pagination_class.

### A search by a field without an index

`UNINDEXED_FILTER` · RVC127 · off · the reviewer decides

The query filters or sorts by a field that has no index. In a small table this does not matter.

**What to do.** Add an index if the table is big.

## Correct data and requests at the same time

### Two requests at the same time spoil the data

`NO_TRANSACTION` · RVC060 · on in part: 6 of 11 kinds · the reviewer decides

The code checks a condition and then writes, and a second request of the same kind comes in between. The result is a double row, a passed limit or a wrong balance. The rule also finds connected rows of which only a part is saved when the second write fails.

**What to do.** Use transaction.atomic with select_for_update, or a unique constraint in the database.

### A counter loses additions

`COUNTER_RACE` · RVC023 · on · the reviewer decides

A task, a webhook or a signal reads a number, adds to it in Python and saves it. Two runs at the same time add only once.

**What to do.** Compute in the database: update(n=F('n') + 1).

### A save overwrites the changes of others

`STALE_SAVE` · RVC117 · on in part: 2 of 3 kinds · the reviewer decides

The code loads an object, waits a long time for another service and then saves the whole object. Everything others changed in that time is lost.

**What to do.** Save only your own fields with update_fields, or read the row again under a lock.

### A change is not saved

`STATE_NOT_SAVED` · RVC118 · off · the reviewer decides

A field of the object is changed, but save is not called, or update_fields does not name this field.

**What to do.** Save the changed field.

### The status is written before the work is done

`STATUS_BEFORE_EFFECT` · RVC119 · on · the reviewer decides

The database already says "sent", and the sending comes after that. If it fails, the status stays wrong.

**What to do.** Change the status after the work succeeded.

### Something inside a transaction that does not belong there

`EXTERNAL_IN_TRANSACTION` · RVC041 · on in part: 3 of 7 kinds · the reviewer decides

Inside transaction.atomic the code starts a task, changes the cache or locks a whole table. When the transaction is undone, the database goes back, but the task and the cache do not.

**What to do.** Move it into transaction.on_commit.

### A task starts before the data is saved

`TASK_BEFORE_COMMIT` · RVC121 · off · some findings: repair before you merge

Celery gets the task before the transaction ends and may not find the row, because it is not saved yet.

**What to do.** Start the task with transaction.on_commit.

### Only half of the work may be saved

`SPLIT_COMMITS` · RVC116 · off · the reviewer decides

Two connected steps write to the database without one common transaction. If the second fails, the first stays.

**What to do.** Put both steps into one transaction.atomic.

### A repeated event works twice

`NON_IDEMPOTENT_HANDLER` · RVC056 · on in part: 1 of 3 kinds · the reviewer decides

A webhook or a task can arrive again, and the code creates the row, adds the money or sends the letter once more.

**What to do.** Store the key of the event and skip repeats.

### A late event brings an old status back

`EVENT_ORDER` · RVC039 · off · the reviewer decides

The status from the event is written without a comparison with the current one. An event that comes late moves the status back.

**What to do.** Allow only steps forward.

### Threads change shared data without a lock

`SHARED_STATE_WITHOUT_LOCK` · RVC103 · off · the reviewer decides

Several threads write to one variable of a module, a class or an object.

**What to do.** Add a lock, or remove the shared data.

### A flag stays on after an error

`FLAG_NOT_RESET` · RVC042 · off · the reviewer decides

A sign like is_processing is set to True, but it is not reset in finally. After an error it stays on.

**What to do.** Reset the flag in finally.

### "Today" is taken in UTC

`UTC_DAY` · RVC148 · off · the reviewer decides

The day comes from timezone.now().date(), but the project lives in another time zone. For some hours around midnight this is the wrong day.

**What to do.** Use timezone.localdate().

## Access and security

### Somebody can open a record of another person

`OBJECT_NOT_FILTERED` · RVC062 · on · the reviewer decides

The object is taken by an id from the request, and nobody checks the owner. It is enough to send another id.

**What to do.** Search only among the records of the user: filter(user=request.user).

### A list shows records of other people

`QUERYSET_NOT_FILTERED` · RVC095 · off · the reviewer decides

The view returns the records of all users, without a filter.

**What to do.** Limit get_queryset to the current user.

### The client chooses the owner

`WRITABLE_OWNER` · RVC136 · on · the reviewer decides

The field user or owner can be written through a serializer or a form. A record can be given to another person.

**What to do.** Make the field read_only and set the owner in the code.

### All fields of the request go into the model

`MASS_ASSIGNMENT` · RVC050 · on · the reviewer decides

The whole request.data is passed to the model. The client can also change what they must not change, for example is_staff.

**What to do.** Take only checked fields from validated_data.

### A serializer returns all fields

`ALL_FIELDS` · RVC003 · off · the reviewer decides

It has fields = "__all__". A new field of the model gets into the API at once.

**What to do.** List the fields by name.

### An address is open to everybody

`ALLOW_ANY` · RVC002 · off · the reviewer decides

The endpoint has AllowAny or an empty list of permissions.

**What to do.** Set the right permission, or confirm that the address is public.

### The protection against forged requests is off

`CSRF_EXEMPT` · RVC025 · off · the reviewer decides

A view that knows the user by a cookie is marked with csrf_exempt. Another site can send a request in the name of the user.

**What to do.** Remove csrf_exempt.

### A form without a CSRF token

`NO_CSRF_TOKEN` · RVC057 · on · the reviewer decides

A POST form in a template has no csrf_token. Django will not accept it.

**What to do.** Add {% csrf_token %}.

### Text is shown as HTML without cleaning

`XSS` · RVC137 · on · the reviewer decides

Escaping is off in a template or on a page: safe, autoescape off, innerHTML. If the text comes from a user, it can contain a script.

**What to do.** Show it as text, or clean the HTML.

### A password or a key in the code

`SECRET_LITERAL` · RVC101 · on · the reviewer decides

A token, a password or an address with a password is written in the file. It stays in the history of git.

**What to do.** Move it into an environment variable, and replace the key.

### Personal data gets into the log

`LOG_REQUEST_DATA` · RVC049 · on in part: 4 of 5 kinds · the reviewer decides

The whole request, a token, a password or a whole object is written to the log.

**What to do.** Write only the safe fields you need.

### A token is kept in localStorage

`TOKEN_IN_STORAGE` · RVC125 · on · the reviewer decides

Every script on the page can read it.

**What to do.** Keep it in a cookie with HttpOnly.

### Debug mode is on

`DEBUG_ON` · RVC027 · on in part: 2 of 3 kinds · the reviewer decides

DEBUG = True stands in settings that a real site may use. Visitors would see code and settings.

**What to do.** Take the value from the environment, with False as the default.

## Django, DRF, Celery: the code will not work as it was meant

### A name that does not exist

`UNKNOWN_MEMBER` · RVC128 · on in part: 9 of 23 kinds · the reviewer decides

The code names a field, an attribute, an argument, a template or a path of a module that the project does not have. It is a misspelling, or something was renamed. The code fails when this line runs.

**What to do.** Correct the name.

### An address and a view do not fit together

`ROUTE_MISMATCH` · RVC099 · on in part: 1 of 6 kinds · the reviewer decides

A link or a form uses a method the view does not answer, or a route with another name or other arguments.

**What to do.** Correct the route or the link.

### The framework will not read this

`FRAMEWORK_IGNORES` · RVC145 · on in part: 5 of 9 kinds · the reviewer decides

A setting, a method or a check is written, but this version of Django, DRF or Pydantic does not use it. Example: the validators of a model field do not run on an ordinary save.

**What to do.** Write it the way this version expects, or call the check yourself.

### The framework calls this code in another way

`CONTRACT_BROKEN` · RVC147 · on in part: 3 of 6 kinds · the reviewer decides

A signal receiver without **kwargs, or an address that a route above it takes first.

**What to do.** Correct the parameters or the order of the routes.

### A check that forbids nothing

`VALIDATOR_CHECKS_NOTHING` · RVC133 · off · the reviewer decides

A clean or validate method never gives an error.

**What to do.** Add raise ValidationError, or delete the method.

### Decorators in the wrong order

`DECORATOR_ORDER` · RVC028 · on · repair before you merge

For example, the access check stands above the decorator that registers the function, so it does not work. Or a page of one user is cached for everybody.

**What to do.** Change the order.

### A task gets the wrong values

`TASK_CONTRACT` · RVC122 · on · the reviewer decides

The call does not fit the task: another order of arguments, a missing key, or the label for people instead of the code.

**What to do.** Make the call and the task fit.

### A function now returns something else

`CHANGED_RETURN` · RVC018 · on in part: 1 of 2 kinds · the reviewer decides

The type of the answer has changed, and the callers still expect the old one.

**What to do.** Update all callers.

### An environment variable nobody explains

`ENV_VARIABLE` · RVC037 · on in part: 1 of 5 kinds · the reviewer decides

The program needs a variable that neither the example of .env nor the start settings name. The rule also finds a setting that nobody reads.

**What to do.** Describe the variable, or remove the extra one.

## Errors, failures and other services

### An error is swallowed

`SWALLOWED_ERROR` · RVC120 · on in part: 2 of 6 kinds · the reviewer decides

A broad except says nothing or only writes to the log, and the program goes on with a wrong or empty result.

**What to do.** Catch the exact error, and stop the action.

### The cause of an error is lost

`ERROR_LOST_CAUSE` · RVC038 · off · the reviewer decides

A new error hides the first one, or the function returns {'error': ...} and nobody reads it.

**What to do.** Write raise ... from error, and check the answer.

### A broad except comes first

`EXCEPT_ORDER` · RVC040 · off · repair before you merge

except Exception catches everything, and the more exact except below it never works.

**What to do.** Put the exact except first.

### A request without a time limit

`HTTP_WITHOUT_TIMEOUT` · RVC044 · on · some findings: repair before you merge

When the other service hangs, your process hangs too.

**What to do.** Pass timeout.

### A request to a service in a loop

`HTTP_IN_LOOP` · RVC043 · off · the reviewer decides

The code calls another service separately for every item. It is slow and soon reaches the limits of that service.

**What to do.** Use one call for many items, or a queue.

### Attempts without an end

`UNBOUNDED_RETRY` · RVC126 · off · the reviewer decides

After an error the code tries again, and nothing limits the number of attempts.

**What to do.** Set a limit and a pause between attempts.

### A file or a connection stays open after an error

`CONTEXT_MANAGER` · RVC022 · off · the reviewer decides

The closing does not stand in finally, or the data is read after the closing.

**What to do.** Use with.

### A mistake in async code

`ASYNC_MISUSE` · RVC016 · on in part: 1 of 3 kinds · the reviewer decides

An async function is called without await, so it never runs.

**What to do.** Add await.

### A slow operation stops the async server

`BLOCKING_IN_ASYNC` · RVC017 · on in part: 1 of 2 kinds · the reviewer decides

Inside async def there is an ordinary database query or a heavy computation. While it runs, all other requests wait.

**What to do.** Use the async ORM or sync_to_async.

### Nobody looks after a thread

`THREAD_LIFECYCLE` · RVC124 · off · the reviewer decides

A thread starts on import or inside a request, and nobody looks at its result.

**What to do.** Move the work into a task queue.

## Tests

### A new address has no important test

`ENDPOINT_TESTS` · RVC036 · on in part: 2 of 3 kinds · the reviewer decides

For a new address with private data no test was found in which another user gets 403 or 404. This does not mean that the code has no check: there is no test for it.

**What to do.** Add such a test.

### No test of a refusal

`NO_DENIAL_TEST` · RVC058 · on · the reviewer decides

For a new address with private data there is no test in which another user is refused. The report shows it under the code ENDPOINT_TESTS.

**What to do.** Add a test of the refusal.

### No test for the number of queries

`NO_QUERY_COUNT_TEST` · RVC059 · off · the reviewer decides

For a new list there is no test that would notice extra database queries. The report shows it under the code ENDPOINT_TESTS.

**What to do.** Add assertNumQueries.

### No test runs the changed code

`CHANGE_NOT_RUN` · RVC163 · on · the reviewer decides

This rule works in the command raccode tests. It runs the tests and shows the lines they did not reach.

**What to do.** Add a test that goes this way.

### The tests do not notice a fault

`CHANGE_NOT_CAUGHT` · RVC162 · on · the reviewer decides

The command raccode tests puts a small mistake into the changed code. If the tests still pass, they check the wrong thing.

**What to do.** Check the result in the test, not only the call.

### A test that always passes

`TEST_PROVES_NOTHING` · RVC146 · on in part: 5 of 12 kinds · the reviewer decides

The check is true whatever the program does: a comparison without meaning, an empty test, or the tested function itself is replaced by a stand-in.

**What to do.** Check a real result.

### This test already exists

`DUPLICATE_TEST` · RVC138 · on · the reviewer decides

A new test, fixture or helper repeats an existing one.

**What to do.** Keep one.

### Extra rows of parametrize

`SAME_PATH_ROWS` · RVC161 · off · the reviewer decides

Several sets of data check the same thing.

**What to do.** Keep one, and replace the others with values at the limits.

### A failed check is hidden

`ASSERT_SWALLOWED` · RVC015 · on in part: 1 of 2 kinds · the reviewer decides

The assert stands inside try, and except hides its error. The test passes although the check failed.

**What to do.** Remove the try around the assert.

### A test is switched off

`TEST_SKIPPED` · RVC123 · on in part: 2 of 5 kinds · the reviewer decides

There is a skip or an xfail without an end, or an only that stops all other tests from running.

**What to do.** Bring the test back, or delete it.

### A stand-in calls itself

`MOCK_RECURSION` · RVC055 · on · the reviewer decides

side_effect calls the same function that was replaced. The test never ends or stops with RecursionError.

**What to do.** Keep the real function in a variable before you replace it.

## Migrations

### A migration is forgotten

`MISSING_MIGRATION` · RVC054 · on · repair before you merge

The model has changed, and there is no migration.

**What to do.** Run makemigrations.

### A migration breaks the version that still runs

`MIGRATION_INCOMPATIBLE` · RVC051 · off · the reviewer decides

It deletes or renames a field or a table that the running code still uses.

**What to do.** Split it into two releases.

### A required field without a value

`MIGRATION_NOT_NULL` · RVC052 · off · the reviewer decides

A field that cannot be empty is added, and the existing rows have no value for it.

**What to do.** Set a default, or allow null first.

### A migration cannot be undone

`MIGRATION_NO_REVERSE` · RVC053 · off · the reviewer decides

RunPython or RunSQL has no reverse action.

**What to do.** Add reverse_code or reverse_sql.

## Rules of the project and service messages

### A rule of the team is broken

`PROJECT_RULE` · RVC045 · on · repair before you merge

The line fits a check that the team itself wrote for this project.

**What to do.** Do what that rule says.

### The settings of the review have changed

`PROJECT_RULES_CHANGED` · RVC064 · on · the reviewer decides

The branch changes a file that switches checks on and off.

**What to do.** Agree on it with the team.

### A comment that switches nothing off

`ALLOW_COMMENT` · RVC046 · on · repair before you merge

The branch adds a comment like review-check: allow, but exceptions are taken from the base branch here. It has no effect and only stays in the code.

**What to do.** Delete it. To switch off one line, use noqa with the number of the rule.

### A file was not checked completely

`CHECKS_SKIPPED` · RVC019 · on · the reviewer decides

The file is too complicated, or the time ran out. This is not a mistake in the code.

**What to do.** Read this file yourself.

## Docker, CI, dependencies

### A Dockerfile does not fit the project

`DOCKERFILE` · RVC030 · on in part: 7 of 16 kinds · the reviewer decides

It copies a file that does not exist or that .dockerignore leaves out, or it names a stage or an argument that is not there.

**What to do.** Correct the path or the name.

### A mistake in a compose file

`COMPOSE` · RVC021 · on in part: 6 of 13 kinds · the reviewer decides

It names a service, a file, a volume or a port that is not there.

**What to do.** Correct the name, or add what is missing.

### A mistake in a CI job

`CI_PIPELINE` · RVC020 · on in part: 9 of 15 kinds · the reviewer decides

A job uses a file, an artifact, a variable or a make target that does not exist.

**What to do.** Correct the name or the path.

### Versions do not fit together

`DEPS` · RVC029 · off · the reviewer decides

A version of Python, of an image or of a package gets no more updates, or differs between files.

**What to do.** Use one supported version everywhere.

## Bash scripts

### A script starts something that does not exist

`SHELL` · RVC104 · on in part: 1 of 6 kinds · the reviewer decides

The script calls a file the repository does not have. The rule also finds places where a step failed and the script goes on.

**What to do.** Correct the path, and add set -euo pipefail.

### A script does not stop on an error

`SH_NO_STRICT` · RVC110 · off · the reviewer decides

There is no set -e: after a failed command the next one runs.

**What to do.** Add set -euo pipefail.

### A dangerous delete

`SH_RM_RF_VARIABLE` · RVC111 · on · repair before you merge

rm -r uses a variable that may be empty. Then it deletes the wrong files.

**What to do.** Write "${VAR:?}", or check the path.

### A download is run at once

`SH_CURL_PIPE_SHELL` · RVC106 · on · repair before you merge

A script from the internet runs without any check.

**What to do.** Download it, compare the hash, then run it.

### curl does not notice an error

`SH_CURL_FLAGS` · RVC105 · on in part: 1 of 2 kinds · the reviewer decides

Without --fail the error page of a server is taken for the file. Without --max-time the request may hang.

**What to do.** Add --fail and --max-time.

### A download without encryption

`SH_HTTP_DOWNLOAD` · RVC108 · off · repair before you merge

The file comes over http, and somebody on the way can replace it.

**What to do.** Use https.

### The certificate check is off

`SH_INSECURE_TLS` · RVC109 · on · repair before you merge

curl -k and similar options: the script trusts any server.

**What to do.** Remove the option, and add the right certificate.

### A password in a script

`SH_SECRET_LITERAL` · RVC112 · on · repair before you merge

A password or a token is written in the file.

**What to do.** Take it from the environment or from a secret store.

### A fixed name in the temporary folder

`SH_FIXED_TMP` · RVC107 · on in part: 1 of 2 kinds · the reviewer decides

Two runs, or a file of somebody else with this name, get in the way of each other.

**What to do.** Use mktemp.

### Everybody can change the file

`SH_WORLD_WRITABLE` · RVC113 · on in part: 2 of 3 kinds · repair before you merge

The rights are 777 or similar.

**What to do.** Give rights only to the user who needs them.

## Ansible

### A role uses something that does not exist

`ANSIBLE` · RVC006 · on in part: 2 of 3 kinds · the reviewer decides

It names a file, a handler or a variable the repository does not have.

**What to do.** Correct the name.

### A password in plain text

`ANSIBLE_PLAIN_SECRET` · RVC010 · on · repair before you merge

A password or a token is written in a playbook or in a file of variables.

**What to do.** Move it into Ansible Vault.

### A password gets into the output

`ANSIBLE_SECRET_NO_LOG` · RVC012 · on · repair before you merge

The task works with a password, and the log will show it.

**What to do.** Add no_log: true.

### The certificate check is off

`ANSIBLE_NO_CERT_CHECK` · RVC009 · on · repair before you merge

validate_certs: false, or the same for WinRM.

**What to do.** Switch the check on, and add the certificate.

### A removed module

`ANSIBLE_LEGACY_MODULE` · RVC008 · on · repair before you merge

The win_domain* modules are gone from new versions of ansible.windows.

**What to do.** Move to microsoft.ad.

### A collection without a version

`ANSIBLE_UNPINNED_COLLECTION` · RVC014 · on · repair before you merge

Tomorrow another version is installed, and the playbook may break.

**What to do.** Set version.

### A restart on every run

`ANSIBLE_REBOOT_ALWAYS` · RVC011 · on · the reviewer decides

The reboot task has no condition.

**What to do.** Add when.

### A command in a loop

`ANSIBLE_SHELL_IN_LOOP` · RVC013 · on · the reviewer decides

For every item a new process starts on the remote machine, and that is slow.

**What to do.** Pass the whole list to one script.

### Facts are collected for nothing

`ANSIBLE_GATHER_FACTS` · RVC007 · on · the reviewer decides

The playbook collects data about the machines and does not use it.

**What to do.** Set gather_facts: false.

## PowerShell: security

### A password in a script

`PS_SECRET_LITERAL` · RVC088 · on · repair before you merge

A password, a token or a key is written in the code.

**What to do.** Use PSCredential or a secret store.

### A script switches a protection off

`PS_DISABLED_PROTECTION` · RVC073 · on · some findings: repair before you merge

It turns off Defender, the firewall, UAC, the certificate check or the execution policy.

**What to do.** Do not switch it off. If you must, make a narrow exception for a short time.

### A dangerous delete of a folder

`PS_REMOVE_RECURSE` · RVC086 · on in part: 1 of 2 kinds · repair before you merge

The script deletes a folder with everything in it, and the path may be empty or wrong.

**What to do.** Check the path before you delete.

### Input gets into an AD filter

`PS_AD_FILTER_INJECTION` · RVC067 · on · repair before you merge

The filter is put together from a text with a value from outside, and this value can change the meaning of the query.

**What to do.** Use -Identity, or escape the value.

### An unsafe login with CredSSP

`PS_CREDSSP` · RVC070 · on · the reviewer decides

The password is passed to the remote machine.

**What to do.** Use Kerberos or HTTPS.

### A request without encryption

`PS_HTTP_DOWNLOAD` · RVC078 · on · the reviewer decides

The request goes over http, and somebody on the way can replace the answer.

**What to do.** Use https.

### A downloaded file is not checked

`PS_DOWNLOAD_NO_HASH` · RVC074 · on · the reviewer decides

The script downloads a file and compares neither a hash nor a signature.

**What to do.** Check Get-FileHash or the signature.

### TLS 1.2 may be missing

`PS_TLS12` · RVC091 · on · the reviewer decides

Without a setting, Windows PowerShell 5.1 may not be able to connect to a modern server.

**What to do.** Switch on TLS 1.2 at the start of the script.

### An installation without a version

`PS_UNPINNED_INSTALL` · RVC093 · on in part: 2 of 3 kinds · some findings: repair before you merge

A module or a program is installed in the latest version there is.

**What to do.** Name the exact version.

## PowerShell: reliability

### A script goes on after an error

`PS_NO_STOP` · RVC083 · off · repair before you merge

There is no $ErrorActionPreference = 'Stop'.

**What to do.** Add it at the start of the script.

### A misspelled variable is not noticed

`PS_NO_STRICT_MODE` · RVC084 · off · repair before you merge

There is no Set-StrictMode, and the script reads a variable that nothing sets.

**What to do.** Switch on Set-StrictMode, and correct the name.

### No trial run is possible

`PS_NO_SHOULDPROCESS` · RVC082 · off · repair before you merge

The script changes the system but does not support -WhatIf.

**What to do.** Add SupportsShouldProcess.

### A failed program is not noticed

`PS_EXIT_CODE` · RVC075 · off · repair before you merge

Nothing checks $LASTEXITCODE after another program has run.

**What to do.** Check the exit code.

### A warning stops the script

`PS_NATIVE_STDERR_STOP` · RVC081 · on · repair before you merge

In PowerShell 5.1, with 2>&1 and the mode Stop, any line in the error output ends the work.

**What to do.** Send the error output to a file.

### A script is called with wrong parameters

`PS_SCRIPT_CALL` · RVC087 · on · the reviewer decides

A parameter is passed that the script does not have, or a required one is missing.

**What to do.** Correct the call.

### A path depends on the current folder

`PS_CURRENT_FOLDER` · RVC071 · off · the reviewer decides

The script fails when it is started from another place.

**What to do.** Build the path from $PSScriptRoot.

### A fixed name of a temporary file

`PS_FIXED_TEMP_NAME` · RVC076 · off · the reviewer decides

Two runs spoil the file for each other.

**What to do.** Add a random part to the name.

### An address is written in the code

`PS_HARDCODED_TARGET` · RVC077 · off · the reviewer decides

An AD path or a network folder stands in the script itself.

**What to do.** Make it a parameter.

### A group name depends on the language of Windows

`PS_LOCALIZED_NAME` · RVC079 · off · repair before you merge

The group Administrators has another name on a machine with another language.

**What to do.** Use the SID.

### The script reads text that depends on the language

`PS_LOCALIZED_OUTPUT` · RVC080 · on in part: 1 of 2 kinds · repair before you merge

It reads the output of ipconfig, net and similar programs, and that text depends on the language of the system.

**What to do.** Use cmdlets.

### The encoding of a file is not set

`PS_DEFAULT_ENCODING` · RVC072 · off · the reviewer decides

In PowerShell 5.1, letters that are not English may be spoiled.

**What to do.** Pass -Encoding.

### Waiting by guess

`PS_SLEEP_WITHOUT_LOOP` · RVC090 · off · the reviewer decides

The script waits a fixed time and does not check if the thing it waits for is ready.

**What to do.** Ask for the condition again and again, with a time limit.

### The domain controller is not fixed

`PS_AD_NO_SERVER` · RVC068 · off · the reviewer decides

The script writes to one server and reads from another, and the change is not there yet.

**What to do.** Pass -Server.

## PowerShell: speed and extra code

### The whole domain is loaded

`PS_AD_FILTER_ALL` · RVC066 · on in part: 1 of 2 kinds · repair before you merge

-Filter * reads all objects.

**What to do.** Search with an exact filter.

### All properties are loaded

`PS_AD_ALL_PROPERTIES` · RVC065 · on · the reviewer decides

-Properties * reads everything about every object.

**What to do.** List the properties you need.

### A slow and dangerous list of programs

`PS_WIN32_PRODUCT` · RVC094 · on · repair before you merge

A query to Win32_Product starts a check of every installed MSI package.

**What to do.** Read the list from the registry.

### An array is filled slowly

`PS_ARRAY_PLUS_EQUALS` · RVC069 · off · the reviewer decides

+= in a loop copies the whole array each time.

**What to do.** Assign the result of the loop, or use a List.

### A new connection on every step

`PS_SESSION_IN_LOOP` · RVC089 · off · the reviewer decides

The session is created inside the loop.

**What to do.** Create it once, before the loop.

### The progress bar slows the download

`PS_PROGRESS` · RVC085 · on in part: 1 of 3 kinds · the reviewer decides

In PowerShell 5.1 the progress bar makes downloads much slower.

**What to do.** Set $ProgressPreference = 'SilentlyContinue'.

### A function that is not needed

`PS_UNNEEDED_FUNCTION` · RVC092 · off · the reviewer decides

The function repeats another one, or nobody calls it.

**What to do.** Delete it.
