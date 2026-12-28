# All rules and their kinds

English | [Русский](rules-reference.ru.md)

This page is made by `python ci/check_package.py --update-docs` from the catalogue of rules, do not edit it by hand. In plain words: [rules.md](rules.md).

A rule has a code and a number. Most rules have several kinds: a kind is one form of the mistake with its own advice. The report names it after the
word `Rule:`, for example `N_PLUS_ONE/admin-list`. One rule with an example and the figures: `raccode --explain <CODE>`.

- **Level.** BLOCKING: repair it before you merge. CHECK: the reviewer decides. note: right less often than 7 times in 10, so the report only names the
  places in a line `Note:`; `--only <CODE>` puts them back into the list.
- **State.** What works without settings. A rule or a kind is off when more than 30 % of its findings were not worth a change, when too few of them were
  read to know, or when a linter finds the same. Switch it on in the settings of the project: `enable = ["<CODE>"]` or `enable = ["<CODE>/<kind>"]`;
  everything at once: `all-codes = true`.
- **Turn off.** "only to CHECK" is a rule about security: the settings of a project can make it CHECK, but cannot remove it.
- **Linter.** A linter rule that finds a part of the same. The rule here is for what the linter does not find; `--explain` says what that is.

The report also shows findings of the linters of your project: `ruff <rule>`, `wemake WPS<number>`, `eslint <rule>`. They are turned off in the same way.
ESLint runs with the settings of your project, no rules are added: its "error" is BLOCKING, its "warn" is CHECK, only changed lines count. Without
settings of ESLint or without `node_modules/eslint` the report has one note about it.

How to turn off a finding:

- One line: `# noqa: RVC061` at its end, with the number from the table; in JavaScript `// noqa: RVC061`.
- The project: `ignore`, `check` and `per-file-ignores` in the table `[tool.raccode]` of `pyproject.toml` or in `raccode.toml`.

## Rules

| Code | Number | Area | Level | State | Turn off | Linter | What it finds |
|---|---|---|---|---|---|---|---|
| `AGGREGATE_IN_PYTHON` | RVC001 | django | CHECK | 2 of 7 kinds | yes |  | sum/len/max/min over queryset rows, or a loop adding up rows, computed in Python |
| `ALLOW_ANY` | RVC002 | drf | CHECK | off | only to CHECK |  | Endpoint with AllowAny or an empty permission_classes list |
| `ALL_FIELDS` | RVC003 | drf | CHECK | off | yes |  | ModelSerializer Meta with fields = "__all__" |
| `ALREADY_CHECKED` | RVC004 | python | CHECK | 12 of 18 kinds | yes |  | A condition whose answer is decided on every way to it: by a decorator, a base class, a permission, every caller, a validated field, an earlier line |
| `ALREADY_HANDLED` | RVC005 | python | CHECK | 3 of 4 kinds | yes |  | An except that does the same as the handler around it, or waits for an error nothing in the block can raise |
| `ANSIBLE_GATHER_FACTS` | RVC007 | ansible | CHECK | on | yes |  | Play without gather_facts that never reads facts |
| `ANSIBLE_LEGACY_MODULE` | RVC008 | ansible | BLOCKING | on | yes |  | win_domain* module removed from ansible.windows 2.0 |
| `ANSIBLE_NO_CERT_CHECK` | RVC009 | ansible | BLOCKING | on | only to CHECK |  | validate_certs: false (also key=value and flow form) or WinRM/PSRP cert_validation: ignore in Ansible |
| `ANSIBLE_PLAIN_SECRET` | RVC010 | ansible | BLOCKING | on | only to CHECK |  | A password/secret/token written in plain text in a playbook, role or vars file |
| `ANSIBLE_REBOOT_ALWAYS` | RVC011 | ansible | CHECK | on | yes |  | reboot/win_reboot task without when: |
| `ANSIBLE_SECRET_NO_LOG` | RVC012 | ansible | BLOCKING | on | only to CHECK |  | A task that passes or sets a password/secret/token without no_log: true |
| `ANSIBLE_SHELL_IN_LOOP` | RVC013 | ansible | CHECK | on | yes |  | win_shell/win_command/win_powershell (or shell on a Windows target) with loop/with_* |
| `ANSIBLE_UNPINNED_COLLECTION` | RVC014 | ansible | BLOCKING | on | yes |  | Collection in requirements.yml without version: |
| `ASSERT_SWALLOWED` | RVC015 | tests | CHECK | 1 of 2 kinds | yes |  | assert inside try whose except (AssertionError/Exception/bare) only passes, logs or skips |
| `ASYNC_MISUSE` | RVC016 | python | CHECK | 1 of 3 kinds | yes |  | async call without await; gather without return_exceptions before saves; async_to_sync in loop |
| `BLOCKING_IN_ASYNC` | RVC017 | python | BLOCKING | 1 of 2 kinds | yes |  | Sync ORM call or CPU-heavy hash inside async def, not handed to a thread |
| `CHANGED_RETURN` | RVC018 | python | CHECK | 1 of 2 kinds | yes |  | A function's return kind changed (e.g. list to dict, value to None) and unchanged callers use the old value |
| `CHECKS_SKIPPED` | RVC019 | python | CHECK | on | yes |  | A check did not run on a file (deeply nested expression, or STALE_SAVE caller search out of time) |
| `CONTEXT_MANAGER` | RVC022 | python | CHECK | off | yes | ruff SIM115, wemake WPS515, ruff RUF075 | Resource or @contextmanager cleanup outside finally; __exit__ returns True; lazy reader from with |
| `COUNTER_RACE` | RVC023 | django | CHECK | on | yes |  | Counter changed in Python (obj.n += 1) then saved, in a task/webhook/signal handler |
| `COUNT_FOR_EXISTS` | RVC024 | django | CHECK | off | yes |  | .count() compared with 0 or 1, or only tested for truth, where only presence matters |
| `CSRF_EXEMPT` | RVC025 | django | CHECK | off | only to CHECK |  | @csrf_exempt on a view that reads request.user or the cookie session |
| `DEAD_CHECK` | RVC026 | python | CHECK | 1 of 3 kinds | yes | mypy --warn-unreachable, pyright reportUnnecessaryComparison | A condition that is always false: its branch never runs |
| `DEBUG_ON` | RVC027 | django | CHECK | 2 of 3 kinds | yes |  | DEBUG = True assigned in code |
| `DECORATOR_ORDER` | RVC028 | python | BLOCKING | on | yes | ruff RUF074, ruff DJ013 | Wrapper decorator above a registering one, cache above classmethod/property, cache_page on a per-user view |
| `DRF_N_PLUS_ONE` | RVC031 | drf | CHECK | 6 of 7 kinds | yes |  | View queryset does not load relations its serializer reads (nested, many=True), one query per row |
| `DUPLICATE_BLOCK` | RVC032 | python | CHECK | on | yes |  | A run of statements repeats code the project already has |
| `DUPLICATE_CLASS` | RVC033 | python | CHECK | on | yes |  | A class does the same work as another class |
| `DUPLICATE_CONSTANT` | RVC034 | python | CHECK | 1 of 5 kinds | yes |  | New constant with the same value as an existing one |
| `DUPLICATE_FUNCTION` | RVC035 | python | CHECK | 12 of 16 kinds | yes |  | A function or method does the same work as one the project already has |
| `DUPLICATE_TEST` | RVC138 | tests | CHECK | on | yes |  | New test, test helper or fixture that repeats one the tests of the project have |
| `ENDPOINT_TESTS` | RVC036 | tests | CHECK | 2 of 3 kinds | yes |  | New endpoints with no denial test or no query-count test, listed in one line |
| `ERROR_LOST_CAUSE` | RVC038 | python | CHECK | off | yes |  | `raise ... from None` drops the caught error; function returns {'error': ...} and callers ignore it |
| `EVENT_ORDER` | RVC039 | python | CHECK | off | yes |  | Task, webhook or consumer writes a state from the event without comparing it with the stored one |
| `EXCEPT_ORDER` | RVC040 | python | BLOCKING | off | yes | pylint E0701, wemake WPS448 | A broad `except Exception` placed before a narrower except in the same try |
| `EXTERNAL_IN_TRANSACTION` | RVC041 | django | CHECK | 3 of 7 kinds | yes |  | HTTP call, mail, queued task, cache write or select_for_update on all rows inside transaction.atomic |
| `FLAG_NOT_RESET` | RVC042 | python | CHECK | off | yes |  | Flag like is_processing set True and reset to False only later, not in finally |
| `HTTP_IN_LOOP` | RVC043 | python | CHECK | off | yes |  | HTTP request (requests, httpx and similar) inside a loop |
| `HTTP_WITHOUT_TIMEOUT` | RVC044 | python | BLOCKING | on | only to CHECK | ruff S113 | urlopen, requests/httpx calls or Session calls without timeout= |
| `PROJECT_RULE` | RVC045 | project | BLOCKING | on | yes |  | A changed line matches a rule that the team of this project wrote |
| `ARGUMENT_LOST` | RVC139 | python | CHECK | 2 of 3 kinds | yes |  | A caller of the project passes a value, and the body of the function never reads the parameter |
| `ENV_VARIABLE` | RVC037 | project | CHECK | 1 of 5 kinds | yes |  | An environment variable the program needs and nothing in the repository sets or explains, one renamed on one side only, or a settings field no code reads |
| `ALLOW_COMMENT` | RVC046 | git | BLOCKING | on | yes |  | A review-check: allow comment on a line the branch added, where the exceptions of the base branch count |
| `LEFT_BEHIND` | RVC047 | python | CHECK | 3 of 4 kinds | yes |  | Code this branch left without a use: a definition that lost its last use, a branch a constant closes, a value nobody reads |
| `LEN_OF_QUERYSET` | RVC048 | django | CHECK | off | yes |  | len() of a queryset |
| `LOG_REQUEST_DATA` | RVC049 | python | CHECK | 4 of 5 kinds | only to CHECK |  | Log call or print writes request data, a token, a password or a whole object |
| `MASS_ASSIGNMENT` | RVC050 | drf | CHECK | on | only to CHECK |  | **request.data passed to a model call, or setattr() over every client field |
| `MIGRATION_INCOMPATIBLE` | RVC051 | migrations | CHECK | off | yes |  | Migration with RemoveField, RenameField, RenameModel, DeleteModel or AlterModelTable |
| `MIGRATION_NOT_NULL` | RVC052 | migrations | CHECK | off | yes |  | AddField of a non-null field without default |
| `MIGRATION_NO_REVERSE` | RVC053 | migrations | CHECK | off | yes |  | RunPython without reverse_code or RunSQL without reverse_sql |
| `MISSING_MIGRATION` | RVC054 | migrations | BLOCKING | on | yes |  | Models changed without a migration (makemigrations --check fails) |
| `MOCK_RECURSION` | RVC055 | tests | CHECK | on | yes |  | the side_effect of patch("a.b.c") calls a.b.c through the module: under the patch that is the mock itself |
| `NON_IDEMPOTENT_HANDLER` | RVC056 | python | CHECK | 1 of 3 kinds | yes |  | Webhook, retried task or consumer adds a row, counter or mail without a duplicate guard |
| `NO_CSRF_TOKEN` | RVC057 | templates | CHECK | on | only to CHECK |  | POST form in a template without {% csrf_token %} |
| `NO_DENIAL_TEST` | RVC058 | tests | CHECK | on | only to CHECK |  | New endpoint with no test where another user is denied (403/404) |
| `NO_QUERY_COUNT_TEST` | RVC059 | tests | CHECK | on | yes |  | New list endpoint with no test that counts its queries |
| `NO_TRANSACTION` | RVC060 | django | CHECK | 6 of 11 kinds | yes |  | Number changed in Python and saved with another write, no atomic or row lock; check-then-create |
| `N_PLUS_ONE` | RVC061 | django | CHECK | 3 of 12 kinds | yes |  | loop_var.relation read in a loop over a queryset without select_related/prefetch_related |
| `OBJECT_NOT_FILTERED` | RVC062 | django | CHECK | on | only to CHECK |  | View or serializer field takes an object by id from the request without filtering by owner |
| `OPTION_NEVER_PASSED` | RVC063 | python | CHECK | 4 of 8 kinds | yes |  | Parameter the code reads (default True, False, None, 0 or '') or **kwargs option that no caller in the repo ever passes |
| `PROJECT_RULES_CHANGED` | RVC064 | git | CHECK | on | yes |  | The branch edits the project review rules file |
| `PS_AD_ALL_PROPERTIES` | RVC065 | powershell | CHECK | on | yes |  | Get-AD* with -Properties * (every attribute of every object) |
| `PS_AD_FILTER_ALL` | RVC066 | powershell | CHECK | 1 of 2 kinds | yes |  | Get-AD* -Filter * loads every object of the domain |
| `PS_AD_FILTER_INJECTION` | RVC067 | powershell | BLOCKING | on | yes |  | AD -Filter or -LDAPFilter built from a double-quoted string or an expression with values |
| `PS_AD_NO_SERVER` | RVC068 | powershell | CHECK | off | yes |  | A script that reads and changes AD without a pinned domain controller (-Server) |
| `PS_ARRAY_PLUS_EQUALS` | RVC069 | powershell | CHECK | off | yes |  | $array += item inside a loop on an array made with @() |
| `PS_CREDSSP` | RVC070 | powershell | CHECK | on | yes |  | CredSSP authentication (Enable-WSManCredSSP, -Authentication CredSSP) |
| `PS_CURRENT_FOLDER` | RVC071 | powershell | CHECK | off | yes |  | A file command with a path relative to the current folder (.\x, ..\x) |
| `PS_DEFAULT_ENCODING` | RVC072 | powershell | CHECK | off | yes |  | Out-File, Set-Content, Add-Content, Export-Csv, Tee-Object or > without -Encoding in Windows PowerShell 5.1 |
| `PS_DISABLED_PROTECTION` | RVC073 | powershell | BLOCKING | on | yes |  | Code that turns a protection off: Defender, firewall, UAC, the certificate check, TrustedHosts *, WinRM AllowUnencrypted, old TLS, ExecutionPolicy Bypass, a Defender exclusion |
| `PS_DOWNLOAD_NO_HASH` | RVC074 | powershell | CHECK | on | yes |  | A file downloaded (-OutFile, DownloadFile, Start-BitsTransfer) in a script that never checks a hash or signature |
| `PS_EXIT_CODE` | RVC075 | powershell | BLOCKING | off | yes |  | An external program (git, msiexec, robocopy, docker, *.exe) whose $LASTEXITCODE is not checked |
| `PS_FIXED_TEMP_NAME` | RVC076 | powershell | CHECK | off | yes |  | A temporary path with a fixed name ($env:TEMP\x, Join-Path $env:TEMP 'x', GetTempPath() + 'x') |
| `PS_HARDCODED_TARGET` | RVC077 | powershell | CHECK | off | yes |  | An AD path (OU=...,DC=...) or a share (\\server\share) written in the code outside param() |
| `PS_HTTP_DOWNLOAD` | RVC078 | powershell | CHECK | on | yes |  | A web request to plain http:// (not localhost) |
| `PS_LOCALIZED_NAME` | RVC079 | powershell | BLOCKING | off | yes |  | An account or group by its English or Russian name (Administrators, Администраторы, Everyone, SYSTEM) |
| `PS_LOCALIZED_OUTPUT` | RVC080 | powershell | BLOCKING | 1 of 2 kinds | yes |  | The output of ipconfig, netstat, net, schtasks, systeminfo, whoami /groups, wmic and similar is parsed |
| `PS_NATIVE_STDERR_STOP` | RVC081 | powershell | BLOCKING | on | yes |  | 2>&1 on an external program while $ErrorActionPreference = 'Stop' (Windows PowerShell 5.1) |
| `PS_NO_SHOULDPROCESS` | RVC082 | powershell | BLOCKING | off | yes |  | A new script with param() that changes the system (Remove-*, Set-*, Stop-*, msiexec, sc.exe, reg add) without SupportsShouldProcess |
| `PS_NO_STOP` | RVC083 | powershell | BLOCKING | off | yes |  | A new script without $ErrorActionPreference = 'Stop' |
| `PS_NO_STRICT_MODE` | RVC084 | powershell | BLOCKING | off | yes |  | A new script without Set-StrictMode that reads a variable no line set before |
| `PS_PROGRESS` | RVC085 | powershell | CHECK | 1 of 3 kinds | yes |  | A download to a file, an archive or a copy to a session with the progress bar on in Windows PowerShell 5.1 |
| `PS_REMOVE_RECURSE` | RVC086 | powershell | BLOCKING | 1 of 2 kinds | yes |  | Remove-Item -Recurse (rm -r, rd, [IO.Directory]::Delete($p, $true)) of a root folder or a computed path without a check |
| `PS_SCRIPT_CALL` | RVC087 | powershell | CHECK | on | yes |  | A .ps1 of the repository is started with a parameter it does not have, or without a mandatory one |
| `PS_SECRET_LITERAL` | RVC088 | powershell | BLOCKING | on | yes |  | A password, token or key written in the code ($password = '...', -Password '...', ConvertTo-SecureString '...') |
| `PS_SESSION_IN_LOOP` | RVC089 | powershell | CHECK | off | yes |  | New-PSSession or New-CimSession inside a loop |
| `PS_SLEEP_WITHOUT_LOOP` | RVC090 | powershell | CHECK | off | yes |  | A fixed Start-Sleep in a script that never polls a condition |
| `PS_TLS12` | RVC091 | powershell | CHECK | on | yes |  | A web request in a script that never sets [Net.ServicePointManager]::SecurityProtocol (Windows PowerShell 5.1) |
| `PS_UNNEEDED_FUNCTION` | RVC092 | powershell | CHECK | off | yes |  | A PowerShell function that is not needed: a copy of a function of the repository, or one that nothing calls |
| `PS_UNPINNED_INSTALL` | RVC093 | powershell | BLOCKING | 2 of 3 kinds | yes |  | Install-Module / Install-Script / Save-Module / Update-*, Install-Package, choco or winget install without a fixed version |
| `PS_WIN32_PRODUCT` | RVC094 | powershell | BLOCKING | on | yes |  | Win32_Product (Get-WmiObject / Get-CimInstance) |
| `QUERYSET_NOT_FILTERED` | RVC095 | drf | CHECK | off | only to CHECK |  | DRF view serves a class-level queryset of user-owned rows without a filter by the user |
| `QUERY_IN_LOOP` | RVC096 | django | CHECK | 4 of 15 kinds | yes |  | ORM query (filter, get, exists, count...) inside a for/while loop |
| `QUERY_IN_PROPERTY` | RVC097 | django | CHECK | off | yes |  | loop_var.prop in a loop where a model @property runs a query |
| `RESULT_NOT_READ` | RVC098 | python | CHECK | off | yes |  | A function returns an answer (True, False, 1, its own argument) and no caller reads it |
| `SAVE_IN_LOOP` | RVC100 | django | CHECK | 2 of 7 kinds | yes |  | obj.save() or obj.delete() called in a loop, one write per row |
| `SECRET_LITERAL` | RVC101 | python | CHECK | on | only to CHECK | ruff S105, ruff S106 | Key, token, password or URL with a password written as a string in code |
| `SERIALIZER_QUERY` | RVC102 | drf | CHECK | 3 of 8 kinds | yes |  | Query in a serializer method, to_representation or admin column that runs for every row |
| `SHARED_STATE_WITHOUT_LOCK` | RVC103 | python | CHECK | off | yes |  | Shared module/class state or self.x changed in threads without a lock, or check-then-change |
| `SH_CURL_FLAGS` | RVC105 | shell | CHECK | 1 of 2 kinds | yes |  | curl whose body is used without --fail, or curl in a polling loop (or with --retry) without --max-time |
| `SH_CURL_PIPE_SHELL` | RVC106 | shell | BLOCKING | on | yes |  | curl or wget output run by a shell: piped into sh/bash, or bash <(curl ...), sh -c "$(curl ...)" |
| `SH_FIXED_TMP` | RVC107 | shell | CHECK | 1 of 2 kinds | yes |  | A fixed /tmp path written by the script (redirect, -o, tee, touch, mkdir, an assignment, the target of cp/mv) |
| `SH_HTTP_DOWNLOAD` | RVC108 | shell | BLOCKING | off | yes |  | curl or wget download over plain http:// (not localhost) |
| `SH_INSECURE_TLS` | RVC109 | shell | BLOCKING | on | yes |  | Certificate check turned off: curl -k/--insecure, wget --no-check-certificate, GIT_SSL_NO_VERIFY, git http.sslVerify false, PYTHONHTTPSVERIFY=0, NODE_TLS_REJECT_UNAUTHORIZED=0, npm strict-ssl false |
| `SH_NO_STRICT` | RVC110 | shell | CHECK | off | yes |  | New bash script without set -e where a failed step goes unnoticed |
| `SH_RM_RF_VARIABLE` | RVC111 | shell | BLOCKING | on | yes |  | rm -r of a variable that may be empty, or of / |
| `SH_SECRET_LITERAL` | RVC112 | shell | BLOCKING | on | yes |  | A PASSWORD, SECRET, TOKEN or API_KEY variable or a --password/--token option set to a literal value |
| `SH_WORLD_WRITABLE` | RVC113 | shell | BLOCKING | 2 of 3 kinds | yes |  | chmod, mkdir/install -m or umask that gives everyone write access (777, 0666, a+w, o+w, umask 000) |
| `SIMILAR_FUNCTION` | RVC114 | python | CHECK | off | yes |  | New function that compares the same values as an existing one |
| `SIMILAR_QUERY` | RVC115 | django | CHECK | off | yes |  | New function reads a model with the same conditions as an existing function |
| `SPLIT_COMMITS` | RVC116 | django | CHECK | off | yes |  | Function calls a writing function of another module, then writes more, outside one transaction.atomic |
| `STALE_SAVE` | RVC117 | django | CHECK | 2 of 3 kinds | yes |  | Object loaded, then a slow outside call, then save() of all fields overwrites newer changes |
| `STATE_NOT_SAVED` | RVC118 | django | CHECK | off | yes |  | Function sets an attribute on a model object and never saves it (or saves only some fields) |
| `STATUS_BEFORE_EFFECT` | RVC119 | django | CHECK | on | yes |  | Status saved before the outside effect (HTTP call, send) it describes |
| `SWALLOWED_ERROR` | RVC120 | python | CHECK | 2 of 6 kinds | yes |  | suppress(Exception) or a broad except that only logs and goes on |
| `TASK_BEFORE_COMMIT` | RVC121 | django | BLOCKING | off | yes |  | Celery .delay()/.apply_async() called inside transaction.atomic, outside on_commit |
| `TASK_CONTRACT` | RVC122 | python | CHECK | on | yes |  | Task call does not match the task: reordered positional params, dict missing read keys, label sent as code |
| `TEST_SKIPPED` | RVC123 | tests | CHECK | 2 of 5 kinds | yes |  | Test skipped or xfailed, JS .skip/.fixme/.only, or a pytest hook that skips tests |
| `THREAD_LIFECYCLE` | RVC124 | python | CHECK | off | yes |  | Thread started at import/ready() or in a request handler, non-daemon thread, futures never read |
| `TOKEN_IN_STORAGE` | RVC125 | js/ts | CHECK | on | only to CHECK |  | localStorage/sessionStorage.setItem with token, password or secret in the call |
| `UNBOUNDED_RETRY` | RVC126 | python | CHECK | off | yes |  | Retry with no limit: Celery max_retries=None, while True retry loop, function calling itself from except |
| `UNINDEXED_FILTER` | RVC127 | django | CHECK | off | yes |  | filter()/order_by()/exclude() on a model field that has no db_index |
| `UNPAGINATED_LIST` | RVC130 | drf | CHECK | 1 of 4 kinds | yes |  | New DRF list view with no pagination_class and no DEFAULT_PAGINATION_CLASS |
| `UNUSED_NEW_CODE` | RVC131 | python | CHECK | 14 of 21 kinds | yes |  | New function, class, task, method or component whose name appears nowhere else in the repo |
| `USE_EXISTING_CONSTANT` | RVC132 | python | CHECK | 4 of 9 kinds | yes | ruff PLR2004, wemake WPS432 | A literal for which the project has a name: the place it stands in is declared with the constant, takes it elsewhere, or is called like its set |
| `VALIDATOR_CHECKS_NOTHING` | RVC133 | django | CHECK | off | yes |  | Validator, clean_*/validate_* hook or validate() that never raises ValidationError |
| `WRAPPER_CLASS` | RVC134 | python | CHECK | off | yes |  | New class without a base whose only public method just returns one call |
| `WRAPPER_FUNCTION` | RVC135 | python | CHECK | 2 of 4 kinds | yes |  | New function that only calls another function of the project with the same arguments |
| `WRITABLE_OWNER` | RVC136 | drf | CHECK | on | only to CHECK |  | ModelSerializer/ModelForm Meta.fields lets the client set owner/user, not read-only |
| `XSS` | RVC137 | templates | CHECK | on | only to CHECK |  | \|safe, autoescape off, dangerouslySetInnerHTML, innerHTML/outerHTML set from code |
| `UNKNOWN_MEMBER` | RVC128 | django | CHECK | 9 of 23 kinds | yes |  | A field, method or key named by a text that the class does not have |
| `ANSIBLE` | RVC006 | ansible | CHECK | 2 of 3 kinds | yes |  | A role names a file, a handler or a variable that the repository does not have |
| `CI_PIPELINE` | RVC020 | ci | CHECK | 9 of 15 kinds | yes |  | A CI job, a Makefile or a package script names what does not exist, or reads a value that is always empty |
| `COMPOSE` | RVC021 | docker | CHECK | 6 of 13 kinds | yes |  | A compose file names a service, a host, a file or a port that is not there |
| `DEPS` | RVC029 | deps | CHECK | off | yes |  | Versions of the runtime and the packages that do not fit together or get no fixes any more |
| `DOCKERFILE` | RVC030 | docker | CHECK | 7 of 16 kinds | yes |  | A Dockerfile that does not fit the repository: a path, a stage or an argument that is not there, a layer that is built again each time |
| `SHELL` | RVC104 | shell | CHECK | 1 of 6 kinds | yes |  | A script whose failure nobody sees, or that names a file the repository does not have |
| `UNNAMED_VALUE` | RVC129 | python | CHECK | 1 of 5 kinds | yes | wemake WPS226 (one module), ruff PLR2004 (numbers) | A text or a list of texts written in several files for one thing, and the project has no name for it |
| `ROUTE_MISMATCH` | RVC099 | django | CHECK | 1 of 6 kinds | yes |  | A route name, argument, method, address or viewset action that no registered route answers to |
| `FRAMEWORK_IGNORES` | RVC145 | python | CHECK | 5 of 9 kinds | yes |  | Code written for a framework that this framework, in the version of the project, never reads or calls |
| `TEST_PROVES_NOTHING` | RVC146 | tests | CHECK | 5 of 12 kinds | yes |  | An assertion that passes whatever the program does |
| `CONTRACT_BROKEN` | RVC147 | python | CHECK | 3 of 6 kinds | yes |  | Code that the framework or Python calls in another way than it is written for |
| `UTC_DAY` | RVC148 | django | CHECK | off | yes |  | timezone.now().date() in a project whose TIME_ZONE is not UTC: the day in UTC taken for the day of the people |
| `SAME_PATH_ROWS` | RVC161 | tests | CHECK | off | yes |  | Rows of parametrize that run the same branches with values of the same kind and catch the same faults |
| `CHANGE_NOT_CAUGHT` | RVC162 | tests | CHECK | on | yes |  | Changed code that tests run, but a small fault put into it leaves all of them green |
| `CHANGE_NOT_RUN` | RVC163 | tests | CHECK | on | yes |  | Changed statements of a function that no test runs |

## Kinds

`<CODE>` in `noqa` and in the settings means all kinds of the rule, `<CODE>/<kind>` means one.

| Kind | Level | State | What it finds |
|---|---|---|---|
| `AGGREGATE_IN_PYTHON/sum-over-rows` | CHECK | off | sum/max/min/len/Counter/mean over queryset rows in Python |
| `AGGREGATE_IN_PYTHON/any-over-rows` | CHECK | on | any()/all() over queryset rows in Python |
| `AGGREGATE_IN_PYTHON/loop-accumulator` | CHECK | on | a for loop over queryset rows that adds up a value (total += row.x) |
| `AGGREGATE_IN_PYTHON/rows-of-one-object` | CHECK | off | the rows of one object are loaded only to sum or count them |
| `AGGREGATE_IN_PYTHON/one-condition-open` | CHECK | off | rows are loaded only to sum or count them, but the project loads the same rows in another place |
| `AGGREGATE_IN_PYTHON/source-not-proven` | CHECK | off | the same form where the rows are not proven to grow with a table: a parameter, the children of one object, a filter by one parent or user, a request payload, a while queue, an inner loop |
| `AGGREGATE_IN_PYTHON/aggregate-over-long-table` | CHECK | off | a sum, a maximum or a count worked out in Python over the rows of a table that visitors fill |
| `ALLOW_ANY/decorator-allow-any` | CHECK | off | @permission_classes([AllowAny]) on a function view |
| `ALLOW_ANY/class-allow-any` | CHECK | off | permission_classes = [AllowAny] on a view class |
| `ALLOW_ANY/empty-permission-classes` | CHECK | off | permission_classes = [] on a view class |
| `ALLOW_ANY/no-default-permission` | CHECK | off | views of Django REST framework without permission_classes in a project whose settings have no DEFAULT_PERMISSION_CLASSES: anybody gets in without login; one finding for the project, with the views that write or show data about people |
| `ALL_FIELDS/model-serializer-all` | CHECK | off | a ModelSerializer that takes input with Meta.fields = "__all__" |
| `ALREADY_CHECKED/decided-before-the-function` | CHECK | on | A decorator, dispatch(), a mixin, a permission class or a called check decides the condition before the code asks it |
| `ALREADY_CHECKED/decided-by-the-callers` | CHECK | off | Every caller has asked the same question or always gives this value |
| `ALREADY_CHECKED/every-caller-asks-it` | CHECK | on | A private helper asks what every caller has already asked before the call, and leaves: these lines never run |
| `ALREADY_CHECKED/no-caller-takes-it` | CHECK | on | Lines of a private function that no caller ever reaches: every call gives a value, or has asked before, so that the condition has one answer |
| `ALREADY_CHECKED/caller-decides-it-hint` | CHECK | off | The same in a public function, or the last branch of a choice between words |
| `ALREADY_CHECKED/callee-never-gives-it` | CHECK | on | Lines that never run because the called function never returns the value they wait for: it raises or always returns an object |
| `ALREADY_CHECKED/one-value-parameter` | CHECK | on | Lines that never run because all callers give a parameter the same value |
| `ALREADY_CHECKED/decided-on-the-way` | CHECK | off | Lines that never run because an earlier call has decided the condition, or it together with the decorators and the callers |
| `ALREADY_CHECKED/decided-by-the-field` | CHECK | on | The serializer or the form has checked the value with its field |
| `ALREADY_CHECKED/decided-in-the-function` | CHECK | on | An earlier line of the function decides the condition on every way |
| `ALREADY_CHECKED/asked-by-called-function` | CHECK | on | The called function starts with the same question and returns at once |
| `ALREADY_CHECKED/two-ifs-in-row` | CHECK | on | Two ifs with the same condition, one right after the other |
| `ALREADY_CHECKED/loop-in-an-if` | CHECK | on | An if around a loop over the same collection that is never None |
| `ALREADY_CHECKED/same-default` | CHECK | on | A condition asks for a key and get() gives the same default anyway |
| `ALREADY_CHECKED/default-never-used` | CHECK | on | A default for a setting, a key or a field that is always there |
| `ALREADY_CHECKED/asked-by-the-guard` | CHECK | off | A view asks what its permission class or login mixin has already settled |
| `ALREADY_CHECKED/asked-by-the-caller` | CHECK | off | A function asks again what its only caller asked right before the call |
| `ALREADY_CHECKED/asked-twice-hint` | CHECK | off | The same access question is asked by the caller too, or the way in between could not be read completely |
| `ALREADY_HANDLED/same-handler-outside` | CHECK | on | A decorator, the caller or an outer try handles the error the same way |
| `ALREADY_HANDLED/error-never-raised` | CHECK | on | except Model.DoesNotExist around calls that never miss a row |
| `ALREADY_HANDLED/no-raise-reaches-it` | CHECK | on | A handler of an error of the project that nothing below the try block raises: its answer is never given |
| `ALREADY_HANDLED/same-handler-hint` | CHECK | off | The outer handler does almost the same (less logging) |
| `ANSIBLE_GATHER_FACTS/play-without-facts` | CHECK | on | hosts: play without gather_facts whose tasks use no facts |
| `ANSIBLE_LEGACY_MODULE/win-domain-module` | BLOCKING | on | win_domain, win_domain_user, _group, _computer, _membership, _controller (short or FQCN) |
| `ANSIBLE_NO_CERT_CHECK/validate-certs-off` | BLOCKING | on | validate_certs: no/false/0/off of a module or module_defaults (block, flow or key=value form) |
| `ANSIBLE_NO_CERT_CHECK/cert-validation-ignore` | BLOCKING | on | ansible_winrm_server_cert_validation / ansible_psrp_cert_validation / cert_validation: ignore |
| `ANSIBLE_PLAIN_SECRET/task-argument` | BLOCKING | on | A literal password argument of a task module (block or key=value form) |
| `ANSIBLE_PLAIN_SECRET/variable-value` | BLOCKING | on | A literal password value of a variable (vars:, set_fact, vars files, defaults, a list of users) |
| `ANSIBLE_REBOOT_ALWAYS/reboot-without-when` | CHECK | on | reboot or win_reboot (short or FQCN) with no when: |
| `ANSIBLE_SECRET_NO_LOG/secret-argument` | BLOCKING | on | A secret argument of a module that logs its arguments (shell, command, uri, debug, copy, template...) |
| `ANSIBLE_SECRET_NO_LOG/secret-fact` | BLOCKING | on | set_fact of a password/secret/token variable without no_log |
| `ANSIBLE_SHELL_IN_LOOP/command-per-item` | CHECK | on | A Windows command module run once per loop item |
| `ANSIBLE_UNPINNED_COLLECTION/galaxy-no-version` | BLOCKING | on | A Galaxy collection (name or bare a.b) without version: |
| `ANSIBLE_UNPINNED_COLLECTION/git-no-version` | BLOCKING | on | A collection from git (type: git, git+ or .git URL) without version: |
| `ASSERT_SWALLOWED/assertion-error-caught` | CHECK | on | except AssertionError around an assert, and the handler only passes, logs or skips |
| `ASSERT_SWALLOWED/broad-except` | CHECK | off | bare except, except Exception or except BaseException around an assert or pytest.fail, and the handler only passes, logs or skips |
| `ASYNC_MISUSE/coroutine-not-awaited` | CHECK | on | an async def of this file (module function, nested function, method of the class or its base) called without await |
| `ASYNC_MISUSE/gather-drops-results` | CHECK | off | asyncio.gather without return_exceptions, and the results are saved after it |
| `ASYNC_MISUSE/async-to-sync-loop` | CHECK | off | async_to_sync(f)(...) called for every item of a loop |
| `BLOCKING_IN_ASYNC/sync-orm-call` | CHECK | on | a sync ORM call (Model.objects.get/count/..., row.save() of a loaded row) inside async def, not awaited or handed off |
| `BLOCKING_IN_ASYNC/cpu-heavy-hash` | BLOCKING | off | a CPU-heavy hash (make_password, pbkdf2_hmac, bcrypt) inside async def on the event loop |
| `CHANGED_RETURN/callers-use-old-value` | CHECK | on | a function now returns another kind of value and unchanged callers use the old one (len, index, a key) |
| `CHANGED_RETURN/return-kind-changed` | CHECK | off | the return kind (annotation or value) changed and a caller's use cannot be followed |
| `CONTEXT_MANAGER/close-outside-finally` | CHECK | off | x = open/connect/urlopen/NamedTemporaryFile/ZipFile/Popen(...) without with, closed later outside finally |
| `CONTEXT_MANAGER/cleanup-after-yield` | CHECK | off | a @contextmanager/@asynccontextmanager whose code after yield undoes something (close, remove, release, restore a saved value) outside finally |
| `CONTEXT_MANAGER/exit-returns-true` | CHECK | off | __exit__/__aexit__ returns True: every exception of the with block is swallowed |
| `CONTEXT_MANAGER/lazy-reader-returned` | CHECK | off | a lazy reader (csv.reader, iter, map, a generator) of a with resource is returned from inside the with |
| `COUNT_FOR_EXISTS/count-compared` | CHECK | off | .count() compared with 0 or 1 to test presence |
| `COUNT_FOR_EXISTS/count-as-truth` | CHECK | off | .count() asked only whether it is true: if rows.count(), not rows.count(), bool(rows.count()) |
| `COUNT_FOR_EXISTS/count-in-variable` | CHECK | off | the number stands in a name and the function only asks whether it is zero |
| `COUNT_FOR_EXISTS/rows-of-one-object` | CHECK | off | a count over the rows of one object, asked only for zero, once per request |
| `COUNT_FOR_EXISTS/source-not-proven` | CHECK | off | the same question where nothing shows how many rows can match |
| `CSRF_EXEMPT/exempt-view` | CHECK | off | @csrf_exempt on a view that reads the cookie session |
| `DEAD_CHECK/never` | CHECK | on | the values that reach the condition give it one answer, or its parts exclude each other |
| `DEAD_CHECK/never-unless-call` | CHECK | off | the same, but functions that are not given the object and reading calls stand in between: the finding says that one of them could change the value |
| `DEAD_CHECK/filtered` | CHECK | off | a comparison with a value that an earlier check of the same name against a list never lets through |
| `DEBUG_ON/served-settings` | CHECK | on | DEBUG = True in the settings a server of the project runs with (Dockerfile, compose, wsgi.py) |
| `DEBUG_ON/only-settings` | CHECK | on | DEBUG = True in the only settings of a project: manage.py and wsgi.py (or asgi.py) name this module, nothing else sets DEBUG, and no file starts a server |
| `DEBUG_ON/settings-literal` | CHECK | off | DEBUG = True assigned in a settings module, nothing in the repository starts a server, and the project has other settings or programs |
| `DRF_N_PLUS_ONE/view-queryset` | CHECK | on | a view's queryset does not load the relations its serializer reads |
| `DRF_N_PLUS_ONE/view-queryset-hint` | CHECK | on | the same, a guess: one step is not proven (the message names it: that a list is answered, which serializer, that it reads the relation for each row, what the rows load) |
| `DRF_N_PLUS_ONE/serializer-changed` | CHECK | on | a changed serializer field reads a relation its views do not load |
| `DRF_N_PLUS_ONE/serializer-changed-hint` | CHECK | on | the same, a guess: one step is not proven (the message names it) |
| `DRF_N_PLUS_ONE/serializer-call` | CHECK | on | XSerializer(rows, many=True) on rows that do not load the relations it reads |
| `DRF_N_PLUS_ONE/serializer-call-hint` | CHECK | on | the same, a guess: one step is not proven (the message names it) |
| `DRF_N_PLUS_ONE/list-not-proven` | CHECK | off | the same relations where nothing shows that the view answers with a list of rows |
| `DUPLICATE_BLOCK/existing-helper` | CHECK | on | Lines of a function do the work of a function the project has: it can be called for them |
| `DUPLICATE_BLOCK/block-copy` | CHECK | on | The same lines stand inside two functions that do other work too |
| `DUPLICATE_BLOCK/twice-in-function` | CHECK | on | The same statements stand twice in one function, but for the names of variables and a few values |
| `DUPLICATE_CLASS/class-copy` | CHECK | on | Most methods and fields of a class are the same as in another class |
| `DUPLICATE_CONSTANT/same-file` | CHECK | off | a module constant assigned again with the same name and value in the same module |
| `DUPLICATE_CONSTANT/same-name` | CHECK | on | a constant of the same name and value in two modules of one folder: a number nobody picks twice, or a text of modules that import one another |
| `DUPLICATE_CONSTANT/same-folder` | CHECK | off | a new module constant whose value and meaning a constant of a module of the same folder already has |
| `DUPLICATE_CONSTANT/one-fact` | CHECK | off | A new constant that states the same fact as a constant of another module of the program: the same subject in both names and the same value |
| `DUPLICATE_CONSTANT/same-script-values` | CHECK | off | JavaScript and TypeScript: an enum, object, union or array with the same three or more texts as another one that is the same list |
| `DUPLICATE_FUNCTION/function-copy` | CHECK | on | A function is the same code as another function, up to a few places that differ |
| `DUPLICATE_FUNCTION/method-copy` | CHECK | on | A method is the same code as a method of another class |
| `DUPLICATE_FUNCTION/module-copy` | CHECK | on | Three or more functions of a file are copies of functions of one other file: the module is copied |
| `DUPLICATE_FUNCTION/override` | CHECK | on | A method repeats the method of its base class that it overrides |
| `DUPLICATE_FUNCTION/override-hint` | CHECK | on | The same with little to join: one statement or two short ones (up to three lines each) of a longer method, a whole method of one such short statement, a constructor that only keeps its arguments, in a review of the whole project a class or method nobody uses. One line for a top folder or a branch names every place with its reason |
| `DUPLICATE_FUNCTION/separate-packages` | CHECK | off | The same code in two trees that are deployed apart: no module both can import exists |
| `DUPLICATE_FUNCTION/whole-copy` | CHECK | on | A function repeats another one word for word, up to the names of its variables, and saves 24 nodes or more, but is too short for the measure of the sure copies (three equal statements of 35 nodes) |
| `DUPLICATE_FUNCTION/short-copy` | CHECK | on | A small function or method (up to 10 lines) repeats another one whole: the text is equal up to the names of its variables, every name in it means the same on both sides, and it does enough to be worth a function for both: at least four statements that do work, or one long expression. Small functions of one file that repeat three or more of another file are one finding |
| `DUPLICATE_FUNCTION/short-copy-hint` | CHECK | on | The same with little work in it: one to three statements. The claim holds, but a function for both, an import and a call are often no less to read |
| `DUPLICATE_FUNCTION/possible-copy` | CHECK | on | The same statements in a row as other code (a function, a part of it, a class, a module), but the code alone does not prove that they should be one: the finding says what is left to decide |
| `DUPLICATE_FUNCTION/likely-copy` | CHECK | on | A function, a part of it or a class does the same work as other code by the normal form, or with places that differ |
| `DUPLICATE_FUNCTION/proven-script-copy` | CHECK | on | A function, component or hook of JavaScript or TypeScript, or a part of it, is written out twice, and the code itself says that one can take the place of both |
| `DUPLICATE_FUNCTION/script-copy` | CHECK | on | A function, component or hook of JavaScript or TypeScript, or a part of it, is written out twice, but the code alone does not prove that they should be one: the finding says what is left to decide |
| `DUPLICATE_FUNCTION/likely-script-copy` | CHECK | off | A function, component or hook of JavaScript or TypeScript, or a part of it, does the same work as other code with places that differ |
| `DUPLICATE_FUNCTION/short-script-copy` | CHECK | off | A short function of JavaScript or TypeScript that another module has under the same name with the same code, or that stands twice inside the functions of one file |
| `DUPLICATE_FUNCTION/same-script-type` | CHECK | off | An interface or an object type of TypeScript has the very fields of another one, in any order |
| `DUPLICATE_TEST/test-repeat` | CHECK | on | a test with the same calls and the same asserts with the same values as another test |
| `DUPLICATE_TEST/test-helper` | CHECK | on | a helper or fixture of the tests with the same code as another one |
| `ENDPOINT_TESTS/no-denial-test` | CHECK | on | new endpoints that reach an object of a user and no test calls them as another user and expects 403 or 404 |
| `ENDPOINT_TESTS/no-query-count-test` | CHECK | off | new list endpoints and no test counts their queries |
| `ENDPOINT_TESTS/refusal-not-found` | note | on | new endpoints where no test of a refused user is recognized, but a test file about them speaks of a refusal or of a second user, no row is named by an id, or other code shows the rows to everybody |
| `ERROR_LOST_CAUSE/from-none` | CHECK | off | raise NewError(...) from None in an except of a detailed error, without logging it |
| `ERROR_LOST_CAUSE/error-dict-ignored` | CHECK | off | a function returns {'error': ...} instead of raising, and callers drop the result |
| `EVENT_ORDER/state-from-event` | CHECK | off | a task, webhook or consumer writes the state it got from the event without comparing it with the stored one |
| `EXTERNAL_IN_TRANSACTION/http-call` | CHECK | off | an HTTP request (requests/httpx, an HTTP session or client, a function of the project that makes one) inside transaction.atomic |
| `EXTERNAL_IN_TRANSACTION/mail` | CHECK | off | an e-mail (django send_mail, mail.send_mail, connection.send_messages, self.send_mail) inside transaction.atomic |
| `EXTERNAL_IN_TRANSACTION/queued-task` | CHECK | on | a function of the project that queues a Celery task, called inside transaction.atomic |
| `EXTERNAL_IN_TRANSACTION/cache-write` | CHECK | on | cache/redis write (set, hset, incr, ...) inside transaction.atomic before the last statement |
| `EXTERNAL_IN_TRANSACTION/lock-whole-table` | CHECK | on | select_for_update().all()/iterator() without a filter inside a transaction |
| `EXTERNAL_IN_TRANSACTION/effect-before-rollback` | CHECK | off | a call that changes something at another service, or a mail, is made inside an open transaction, and rows are written after it in the same transaction |
| `EXTERNAL_IN_TRANSACTION/lock-held-while-waiting` | CHECK | off | a request locks rows with select_for_update() and then waits for another service before the transaction ends |
| `HTTP_IN_LOOP/request-per-item` | CHECK | off | requests/httpx call for every item of a loop over rows or a collection |
| `HTTP_WITHOUT_TIMEOUT/urlopen-unattended` | CHECK | on | urlopen() without timeout in a request, a queue task, a thread or an endless loop |
| `HTTP_WITHOUT_TIMEOUT/urlopen-call` | CHECK | on | urlopen() without timeout: no request, task or loop is seen around it |
| `HTTP_WITHOUT_TIMEOUT/stdlib-unattended` | CHECK | on | a network client of the standard library without timeout in a request, a queue task, a thread or an endless loop |
| `HTTP_WITHOUT_TIMEOUT/stdlib-client` | CHECK | on | a network client of the standard library without timeout (smtplib, ftplib, imaplib, http.client, socket): no request, task or loop is seen around it |
| `HTTP_WITHOUT_TIMEOUT/session-call` | BLOCKING | on | a call of a requests.Session without timeout |
| `HTTP_WITHOUT_TIMEOUT/silenced-call` | CHECK | on | a requests call without timeout whose noqa: S113 gives no reason (CHECK) |
| `PROJECT_RULE/project-check` | BLOCKING | on | a changed line of a file the rule names matches its added regex, and the file has no unless match |
| `ARGUMENT_LOST/forgotten` | CHECK | on | the parameter has a default that says what happens without it (False, 10, 'upload'), a caller asks for something else, and the body never reads it. Two or more in a top folder, or in a branch, are one line that names every place |
| `ARGUMENT_LOST/forgotten-hint` | CHECK | on | the default is None or empty, or there is none and the description promises what the parameter does, or the callers only hand on a parameter nobody fills; a caller gives it a value, and the body never reads it. One line for a top folder or a branch names every place |
| `ARGUMENT_LOST/left-over` | CHECK | off | a required parameter that nothing in the body needs |
| `ENV_VARIABLE/needed-not-set` | CHECK | off | a read without a default that stops the program or spoils a text, and nothing has the name |
| `ENV_VARIABLE/read-not-told` | CHECK | off | a read that goes on with None, while a variable of the same kind in the same file is written down |
| `ENV_VARIABLE/renamed-one-side` | CHECK | off | the branch renames a variable in the program or in the deployment files and leaves the other side |
| `ENV_VARIABLE/two-defaults` | CHECK | off | two parts of one program read the same variable with different default values |
| `ENV_VARIABLE/never-read` | CHECK | on | A field of a settings class that no code reads |
| `LEFT_BEHIND/lost-its-last-use` | CHECK | on | A function, method, class, constant, self.name value, template or static file whose last use this branch removed, told together with what only it still uses; an error class nothing raises any more |
| `LEFT_BEHIND/only-tests-use-it` | CHECK | off | The branch removed the last use in the program, only tests still use it |
| `LEFT_BEHIND/closed-by-a-constant` | CHECK | on | A condition on a local name that has one constant value on every way |
| `LEFT_BEHIND/filled-never-read` | CHECK | on | A local list that is only filled or a counter that is only counted |
| `LEN_OF_QUERYSET/len-of-query` | CHECK | off | len() of Model.objects... or of a queryset variable |
| `LEN_OF_QUERYSET/len-of-relation` | CHECK | off | len() of row.relation.all() |
| `LEN_OF_QUERYSET/one-condition-open` | CHECK | off | len() loads the rows of one object, but the project loads the same rows in another place |
| `LEN_OF_QUERYSET/source-not-proven` | CHECK | off | the same form where the rows are not proven to grow with a table: a parameter, the children of one object, a filter by one parent or user, a request payload, a while queue, an inner loop |
| `LOG_REQUEST_DATA/request-payload` | CHECK | on | a log call gets request data whole (request.data, POST, body, headers, validated_data), and the project shows a secret or data about a person in it |
| `LOG_REQUEST_DATA/unknown-body` | CHECK | off | a log call gets the whole body of a request, and the project does not show what is in it (a webhook) |
| `LOG_REQUEST_DATA/secret-value` | CHECK | on | a log call gets a token, a password or a key |
| `LOG_REQUEST_DATA/token-response` | CHECK | on | a log call gets the body of a response to a token request |
| `LOG_REQUEST_DATA/whole-object` | CHECK | on | a log call gets every field of a user object (vars(user), user.__dict__) |
| `MASS_ASSIGNMENT/request-data-kwargs` | CHECK | on | **request.data (or initial_data) passed into a model write |
| `MASS_ASSIGNMENT/setattr-every-field` | CHECK | on | setattr(obj, key, value) for every key the client sent |
| `MIGRATION_INCOMPATIBLE/remove-column` | CHECK | off | RemoveField: the running code still reads the column |
| `MIGRATION_INCOMPATIBLE/rename-column` | CHECK | off | RenameField: the running code still uses the old column name |
| `MIGRATION_INCOMPATIBLE/drop-table` | CHECK | off | DeleteModel: the running code still queries the table |
| `MIGRATION_INCOMPATIBLE/rename-table` | CHECK | off | RenameModel or AlterModelTable: the running code still uses the old table name |
| `MIGRATION_NOT_NULL/field-no-default` | CHECK | off | AddField of a non-null value column without default, db_default or blank text |
| `MIGRATION_NOT_NULL/foreign-key-no-default` | CHECK | off | AddField of a non-null ForeignKey or OneToOneField without default |
| `MIGRATION_NO_REVERSE/run-python-no-reverse` | CHECK | off | RunPython without reverse_code |
| `MIGRATION_NO_REVERSE/run-sql-no-reverse` | CHECK | off | RunSQL without reverse_sql |
| `MOCK_RECURSION/side-effect-calls-target` | CHECK | on | a side_effect function or lambda of patch / patch.object calls the patched name through its module |
| `NON_IDEMPOTENT_HANDLER/repeated-effect` | CHECK | off | a webhook, a retried task or a stream consumer adds a row, adds to a number or sends mail with no duplicate guard |
| `NON_IDEMPOTENT_HANDLER/key-saved-after-work` | CHECK | on | an idempotency key read with cache.get and written with cache.set only after the work |
| `NON_IDEMPOTENT_HANDLER/repeated-by-retry` | CHECK | off | a task with autoretry_for or self.retry() sends a mail, calls a service or writes a row, and then a call that may fail starts all of it again; or it sends in a loop, and an error of a later item repeats the earlier ones |
| `NO_CSRF_TOKEN/post-form` | CHECK | on | <form method="post"> in a template without {% csrf_token %} |
| `NO_TRANSACTION/change-then-write` | CHECK | off | a number of an object is changed in Python and saved, and another row is written after it, without atomic or a lock |
| `NO_TRANSACTION/lost-update` | CHECK | off | a row read with get/get_object_or_404, a number changed in Python and saved without a row lock, and the project decides something by this number |
| `NO_TRANSACTION/lost-update-hint` | CHECK | off | the same change of a number of which no line proves that a lost step does harm |
| `NO_TRANSACTION/check-then-create` | CHECK | off | if Model.objects.filter(...).exists(): return; then Model.objects.create(...) |
| `NO_TRANSACTION/dependent-writes` | CHECK | on | a Celery task get_or_creates a row and writes another row with it, without transaction.atomic |
| `NO_TRANSACTION/check-then-add` | CHECK | off | SQLAlchemy/SQLModel: a row is read by a condition, a new row of the same model is added when none came back, then commit |
| `NO_TRANSACTION/claimed-twice` | CHECK | on | a state of a row is asked and changed in one function without a row lock, and between the two something is done that a second request does again: a new row, a number of another row |
| `NO_TRANSACTION/limit-passed` | CHECK | on | rows are counted against a limit, a number is compared with it, or it is asked whether a span of time is free; then the row is written without a lock |
| `NO_TRANSACTION/second-row-breaks-question` | CHECK | on | SQLAlchemy/SQLModel: a row is asked for with scalar_one_or_none() or one_or_none(), a new one is added when none came back, and no unique rule covers the columns: after two requests at once the question itself fails |
| `NO_TRANSACTION/second-row-breaks-get` | CHECK | on | get_or_create(), or a check and a create(), by fields no unique rule covers, while get() reads the row by them: two requests write two rows and get() fails from then on |
| `NO_TRANSACTION/balance-race` | CHECK | on | a sum of money, or a number the project refuses by, of a row that is given to the function, found by a form or a serializer, or read through a SQLAlchemy session, is changed in Python and saved without a row lock |
| `N_PLUS_ONE/admin-list` | CHECK | on | a column of a Django admin list asks the database once for every row of the page |
| `N_PLUS_ONE/api-list` | CHECK | off | a field of a list serializer is a property or a method of the model, or a path through its relations, that asks the database once for every row |
| `N_PLUS_ONE/deferred-field` | CHECK | on | a field left out with .only()/.defer() read in the loop over the rows |
| `N_PLUS_ONE/relation-of-every-row` | CHECK | off | a relation read in every pass over the rows of a table, none of its queries loads it: every step is proven |
| `N_PLUS_ONE/relation-in-template` | CHECK | off | a Django template reads a relation of each row of a list, the view does not load it, the rows can become many |
| `N_PLUS_ONE/relation-not-selected` | CHECK | off | a foreign key of the loop row read without select_related |
| `N_PLUS_ONE/relation-not-prefetched` | CHECK | off | a reverse or many-to-many relation of the loop row read without prefetch_related |
| `N_PLUS_ONE/rows-of-one-object` | CHECK | off | the relation of a row is read in a loop over the rows of one object (order.lines.all(), a filter by one parent) |
| `N_PLUS_ONE/one-condition-open` | CHECK | off | the relation of a row is read in a loop, the loop does not load it, but the project loads it in another place |
| `N_PLUS_ONE/source-not-proven` | CHECK | off | the same form where the rows are not proven to grow with a table: a parameter, the children of one object, a filter by one parent or user, a request payload, a while queue, an inner loop |
| `N_PLUS_ONE/relation-over-long-list` | CHECK | on | a relation no query loads is read in a loop over a table that visitors fill, or over what many people added to one object (votes, members, posts of a topic), in code a request, a task, a signal or the admin runs |
| `N_PLUS_ONE/relation-over-crowd` | CHECK | off | a relation that the queryset does not load, read for each of the rows many people added to one object: votes, members |
| `OBJECT_NOT_FILTERED/view-get-by-id` | note | on | a view reads an object of a user-owned model by an id from the request only |
| `OBJECT_NOT_FILTERED/lookup-without-owner` | note | on | a function that acts for a user looks an owned object up by an id from outside without its owner |
| `OBJECT_NOT_FILTERED/parent-not-checked` | note | on | an object or rows are reached through a parent id from outside without checking the parent's owner |
| `OBJECT_NOT_FILTERED/related-field-any-row` | CHECK | on | a serializer related field accepts the id of any row of a user-owned model |
| `OBJECT_NOT_FILTERED/meta-relation-any-row` | CHECK | on | a relation in Meta.fields of a ModelSerializer accepts the id of any row of a user-owned table |
| `OBJECT_NOT_FILTERED/form-choice-any-row` | CHECK | on | ModelChoiceField(queryset=Folder.objects.all()) or a relation of a ModelForm offers and accepts every row of a user-owned table; a search form (request.GET) shows them as choices |
| `OBJECT_NOT_FILTERED/written-id-any-row` | CHECK | on | an id of the request body is written into a foreign key without reading the row for the current user |
| `OBJECT_NOT_FILTERED/generic-view-any-row` | note | on | a base view reads rows of the table its subclasses name by ids of the client and does not limit them, other code of the project limits these tables |
| `OBJECT_NOT_FILTERED/kept-row-by-id` | note | on | a view reads a row by an id of the client alone, the model has no field named like an owner, and other code of the project keeps the table to its users |
| `OBJECT_NOT_FILTERED/visibility-not-asked` | CHECK | on | a row is read by an id of the client within the tenant, and the condition who may see it (a private flag or its author), which other queries have, is missing |
| `OBJECT_NOT_FILTERED/first-read-by-id` | CHECK | on | a view reads a row of a table with an owner by its id alone, and no other code reads this table yet: reported without a habit of the project |
| `OBJECT_NOT_FILTERED/access-not-proven` | note | on | a row or a link is taken by an id of the client and no check is recognized, but something on the way was not understood: a decorator or a permission class of the project, a condition on who comes, a parent that names the row, a list that shows the rows to everybody. The text names it: read that place first |
| `OPTION_NEVER_PASSED/switch-branch` | CHECK | on | A new parameter with a True, False or None default no caller passes: with the default one branch of the condition never runs |
| `OPTION_NEVER_PASSED/switch-parameter` | CHECK | off | A new parameter with a True, False or None default that a condition reads and no caller passes |
| `OPTION_NEVER_PASSED/off-value-parameter` | CHECK | off | A new parameter with a 0 or '' default that the code reads and no caller passes |
| `OPTION_NEVER_PASSED/off-value-branch` | CHECK | on | A new parameter with a 0 or '' default no caller passes, so a condition on it is never true |
| `OPTION_NEVER_PASSED/kwargs-option` | CHECK | off | An option read from **kwargs (kwargs.get('x')) that no call passes |
| `OPTION_NEVER_PASSED/every-caller-known` | CHECK | on | A new option (None, True, False, 0, '' by default) that no caller passes, all callers are known |
| `OPTION_NEVER_PASSED/script-prop` | CHECK | on | A prop that only chooses between two ways that no place showing the component passes (React, JavaScript and TypeScript) |
| `OPTION_NEVER_PASSED/script-argument` | CHECK | off | An argument or option that only chooses between two ways that no call of the JavaScript or TypeScript function passes |
| `PS_AD_ALL_PROPERTIES/properties-all` | CHECK | on | -Properties * on Get-ADUser, Get-ADComputer or Get-ADGroup that reads many objects |
| `PS_AD_FILTER_ALL/filter-all` | CHECK | off | -Filter * (also '*' and "*") without a filter after it (CHECK) |
| `PS_AD_FILTER_ALL/filter-all-then-where` | BLOCKING | on | -Filter * piped to Where-Object / where / ? (BLOCKING): the filter belongs to the server |
| `PS_AD_FILTER_INJECTION/filter-expanded` | BLOCKING | on | -Filter "...$value..." or -Filter (expression) |
| `PS_AD_FILTER_INJECTION/ldap-filter-unescaped` | BLOCKING | on | -LDAPFilter "...$value..." without escaping the value |
| `PS_AD_NO_SERVER/no-pinned-controller` | CHECK | off | Set/New/Add/Remove-AD* and Get/Search-AD* in one script without -Server |
| `PS_ARRAY_PLUS_EQUALS/append-in-loop` | CHECK | off | $x += in foreach / for / while / do / ForEach-Object where $x = @() |
| `PS_CREDSSP/credssp-auth` | CHECK | on | the word CredSSP in code (a parameter value or a cmdlet name) |
| `PS_CURRENT_FOLDER/relative-path` | CHECK | off | .\name or ..\name (quoted or bare) in Get-Content, Set-Content, -Path, Test-Path, Join-Path, Import-*, Export-*, dot-sourcing |
| `PS_DEFAULT_ENCODING/write-cmdlet` | CHECK | off | Out-File, Set-Content, Add-Content, Export-Csv, Tee-Object without -Encoding |
| `PS_DEFAULT_ENCODING/redirect` | CHECK | off | > or >> to a file (writes UTF-16 in 5.1) |
| `PS_DISABLED_PROTECTION/defender-off` | CHECK | on | Set-MpPreference -Disable* (real-time monitoring, behavior, IOAV, script scanning) |
| `PS_DISABLED_PROTECTION/firewall-off` | CHECK | on | Set-NetFirewallProfile -Enabled False / $false / 0, netsh advfirewall set ... state off |
| `PS_DISABLED_PROTECTION/certificate-check-off` | CHECK | on | ServerCertificateValidationCallback, TrustAllCertsPolicy, ICertificatePolicy, -SkipCertificateCheck |
| `PS_DISABLED_PROTECTION/trusted-hosts-any` | BLOCKING | on | WSMan TrustedHosts set to * |
| `PS_DISABLED_PROTECTION/uac-off` | BLOCKING | on | EnableLUA or ConsentPromptBehaviorAdmin set to 0 |
| `PS_DISABLED_PROTECTION/winrm-unencrypted` | CHECK | on | WinRM AllowUnencrypted set to true |
| `PS_DISABLED_PROTECTION/old-tls` | BLOCKING | on | SecurityProtocolType Ssl3, Tls or Tls11 |
| `PS_DISABLED_PROTECTION/execution-policy-bypass` | BLOCKING | on | Set-ExecutionPolicy Bypass or Unrestricted without -Scope Process |
| `PS_DISABLED_PROTECTION/defender-exclusion` | CHECK | on | Add-MpPreference -Exclusion* (CHECK): a folder or process Defender never scans |
| `PS_DOWNLOAD_NO_HASH/file-not-verified` | CHECK | on | a downloaded file is started, installed or loaded and nothing checks its hash or signature |
| `PS_EXIT_CODE/result-ignored` | BLOCKING | off | a program run for its effect (a statement of its own), no $LASTEXITCODE after |
| `PS_EXIT_CODE/output-used` | BLOCKING | off | $x = program ... whose output is used without $LASTEXITCODE or a test of the output |
| `PS_FIXED_TEMP_NAME/fixed-temp-name` | CHECK | off | $env:TEMP / $env:TMP / GetTempPath() plus a literal name |
| `PS_HARDCODED_TARGET/ad-path` | CHECK | off | OU=/CN=/DC= distinguished name in a string |
| `PS_HARDCODED_TARGET/unc-share` | CHECK | off | \\server\share in a string |
| `PS_HTTP_DOWNLOAD/plain-http-url` | CHECK | on | an http:// string in Invoke-WebRequest, Invoke-RestMethod, iwr, irm, DownloadFile, DownloadString, Start-BitsTransfer, -Uri |
| `PS_LOCALIZED_NAME/account-name` | BLOCKING | off | a localized built-in name in a statement with LocalGroup, Acl, icacls, an access rule, -Group, -Member, -Identity, -User, Grant-/Revoke- |
| `PS_LOCALIZED_OUTPUT/wmic` | BLOCKING | on | wmic (deprecated, output depends on the language) |
| `PS_LOCALIZED_OUTPUT/parsed-output` | BLOCKING | off | $x = program / (program) / program ... \| of a localized program |
| `PS_NATIVE_STDERR_STOP/stderr-merged` | BLOCKING | on | & program ... 2>&1 (or & $exe 2>&1) under Stop |
| `PS_NO_SHOULDPROCESS/system-change` | BLOCKING | off | the first system-changing command of a new script with param() and without SupportsShouldProcess |
| `PS_NO_STOP/new-script` | BLOCKING | off | a new script that never sets $ErrorActionPreference = 'Stop' |
| `PS_NO_STRICT_MODE/new-script` | BLOCKING | off | a new script without Set-StrictMode that reads a variable before any line sets it |
| `PS_PROGRESS/web-download` | CHECK | on | Invoke-WebRequest / iwr -OutFile of a program, an archive or an image |
| `PS_PROGRESS/archive` | CHECK | off | Expand-Archive or Compress-Archive |
| `PS_PROGRESS/copy-to-session` | CHECK | off | Copy-Item -ToSession |
| `PS_REMOVE_RECURSE/root-folder` | BLOCKING | on | a recursive delete of a literal root: C:\, \, C:\Windows, C:\Users, C:\Program Files |
| `PS_REMOVE_RECURSE/computed-path` | BLOCKING | off | a recursive delete of a variable whose value is not checked and not fixed |
| `PS_SCRIPT_CALL/unknown-parameter` | CHECK | on | the call gives a parameter the param block of the script does not have |
| `PS_SCRIPT_CALL/missing-mandatory` | CHECK | on | the call leaves out a mandatory parameter of the script |
| `PS_SECRET_LITERAL/variable-literal` | BLOCKING | on | $...password / token / secret / apikey... = 'literal' |
| `PS_SECRET_LITERAL/parameter-literal` | BLOCKING | on | -Password / -Token / -ApiKey / -Secret 'literal' |
| `PS_SECRET_LITERAL/secure-string-literal` | BLOCKING | on | ConvertTo-SecureString 'literal' (-AsPlainText) |
| `PS_SESSION_IN_LOOP/session-per-item` | CHECK | off | New-PSSession / New-CimSession in foreach, for, while, do, ForEach-Object |
| `PS_SLEEP_WITHOUT_LOOP/fixed-wait` | CHECK | off | Start-Sleep / sleep outside a loop in a script without any poll |
| `PS_TLS12/tls-not-set` | CHECK | on | the first web command of a script without SecurityProtocol |
| `PS_UNNEEDED_FUNCTION/copied-function` | CHECK | off | the same text, without comments and spaces, as a function of another file of the repository |
| `PS_UNNEEDED_FUNCTION/uncalled-function` | CHECK | off | the name of a function of a script, or of the private folder of a module, stands nowhere else in the repository |
| `PS_UNPINNED_INSTALL/gallery-module` | CHECK | on | Install-Module, Install-Script, Save-Module without -RequiredVersion; Update-Module / Update-Script |
| `PS_UNPINNED_INSTALL/package-provider` | BLOCKING | on | Install-Package (PackageManagement) without -RequiredVersion |
| `PS_UNPINNED_INSTALL/package-manager` | BLOCKING | off | choco install / upgrade, winget install / upgrade without --version |
| `PS_WIN32_PRODUCT/win32-product-query` | BLOCKING | on | Win32_Product in code (Get-WmiObject, Get-CimInstance, [wmiclass], a WQL string) |
| `QUERYSET_NOT_FILTERED/list-not-scoped` | CHECK | off | a listing view serves the class queryset of a user-owned model without a filter by the user |
| `QUERY_IN_LOOP/get-per-row` | CHECK | on | get/first/last/earliest/latest of one row per loop step |
| `QUERY_IN_LOOP/get-per-row-hint` | CHECK | on | the same, a guess: the loop goes over a whole table, or its rows by date, status or organisation; that the table is large or that the query runs in every pass is not proven |
| `QUERY_IN_LOOP/get-in-open-loop` | CHECK | off | the same, a guess: the code does not show what the loop runs over, or it is the rows of one object, a list from a parameter or a request |
| `QUERY_IN_LOOP/filter-per-row` | CHECK | off | all/filter/exclude/values/order_by... read of a queryset per loop step |
| `QUERY_IN_LOOP/exists-per-row` | CHECK | off | exists() per loop step |
| `QUERY_IN_LOOP/count-per-row` | CHECK | off | count()/aggregate() per loop step |
| `QUERY_IN_LOOP/create-per-item` | CHECK | on | create per loop step |
| `QUERY_IN_LOOP/create-per-item-hint` | CHECK | off | the same, a guess: the loop goes over a whole table, or its rows by date, status or organisation; that the table is large or that the query runs in every pass is not proven |
| `QUERY_IN_LOOP/create-in-open-loop` | CHECK | off | the same, a guess: the code does not show what the loop runs over, or it is the rows of one object, a list from a parameter or a request |
| `QUERY_IN_LOOP/upsert-per-item` | CHECK | off | update_or_create per loop step |
| `QUERY_IN_LOOP/write-per-row` | CHECK | off | queryset update()/delete() per loop step |
| `QUERY_IN_LOOP/rows-of-one-object` | CHECK | off | a query per row in a loop over the rows of one object |
| `QUERY_IN_LOOP/source-not-proven` | CHECK | off | the same form where the rows are not proven to grow with a table: a parameter, the children of one object, a filter by one parent or user, a request payload, a while queue, an inner loop |
| `QUERY_IN_LOOP/query-over-long-table` | CHECK | on | a query in every pass of a loop over a table that visitors fill, in code a request, a task, a signal or the admin runs |
| `QUERY_IN_LOOP/query-over-crowd` | CHECK | off | a query in every pass of a loop over what many people added to one object: votes, members, posts of a topic |
| `QUERY_IN_PROPERTY/query-property` | CHECK | off | a model property that runs Model.objects... read on a row inside a loop |
| `QUERY_IN_PROPERTY/relation-property` | CHECK | off | a model property that reads a related manager of self, read on a row inside a loop |
| `QUERY_IN_PROPERTY/rows-of-one-object` | CHECK | off | a property that queries is read in a loop over the rows of one object |
| `QUERY_IN_PROPERTY/one-condition-open` | CHECK | off | a property that queries is read in a loop, the number of rows is not known |
| `QUERY_IN_PROPERTY/source-not-proven` | CHECK | off | the same form where the rows are not proven to grow with a table: a parameter, the children of one object, a filter by one parent or user, a request payload, a while queue, an inner loop |
| `RESULT_NOT_READ/no-caller-reads-it` | CHECK | off | A function returns an answer, all its callers are known and drop it |
| `RESULT_NOT_READ/failure-not-read` | CHECK | off | A function catches any error and returns False, and every caller drops the answer: the failure is lost |
| `SAVE_IN_LOOP/save-per-row` | CHECK | off | row.save() per loop step |
| `SAVE_IN_LOOP/delete-per-row` | CHECK | off | row.delete() per loop step |
| `SAVE_IN_LOOP/refresh-per-row` | CHECK | on | row.refresh_from_db() per loop step |
| `SAVE_IN_LOOP/validate-per-row` | CHECK | on | row.full_clean() per loop step |
| `SAVE_IN_LOOP/rows-of-one-object` | CHECK | off | save() or delete() per row in a loop over the rows of one object |
| `SAVE_IN_LOOP/one-condition-open` | CHECK | off | save() or delete() per row where the model of the rows is not known |
| `SAVE_IN_LOOP/source-not-proven` | CHECK | off | the same form where the rows are not proven to grow with a table: a parameter, the children of one object, a filter by one parent or user, a request payload, a while queue, an inner loop |
| `SECRET_LITERAL/key-prefix` | CHECK | on | a text with a known key prefix (AKIA..., ghp_..., xoxb-..., sk_live_...), a Slack webhook URL or a whole Bearer text |
| `SECRET_LITERAL/auth-header` | CHECK | on | an Authorization value with a scheme and a one-token secret (Token ..., Basic ..., ApiKey ...) |
| `SECRET_LITERAL/url-password` | CHECK | on | a URL with a user and a password |
| `SECRET_LITERAL/random-default` | CHECK | on | a random text as the fallback of a secret setting |
| `SECRET_LITERAL/named-value` | CHECK | on | a text assigned to a name of a secret (PASSWORD, API_KEY, SECRET_KEY) |
| `SERIALIZER_QUERY/object-relation` | CHECK | off | obj.<relation>.all()/count()/filter() in a serializer method, run for every row |
| `SERIALIZER_QUERY/model-query` | CHECK | on | Model.objects... in a serializer method, run for every row |
| `SERIALIZER_QUERY/custom-manager-query` | CHECK | on | Model.<own manager>... in a serializer method, run for every row |
| `SERIALIZER_QUERY/admin-column` | CHECK | off | a column of the admin list runs a query of its own for each of the 100 rows of the page |
| `SERIALIZER_QUERY/query-over-filled-table` | CHECK | off | a query in a serializer method of a proven list, over a table that requests, tasks or signals are seen to fill |
| `SERIALIZER_QUERY/model-query-hint` | CHECK | off | the same, a guess: that a list is answered with this serializer, or that the method asks for every row, is not proven |
| `SERIALIZER_QUERY/source-not-proven` | CHECK | off | the query of a serializer where it is not proven that the serializer renders a list |
| `SERIALIZER_QUERY/row-of-long-table` | CHECK | on | a serializer method or an admin column asks the database for each row of a table that visitors fill |
| `SHARED_STATE_WITHOUT_LOCK/shared-module-state` | CHECK | off | module or class state changed without a lock by a thread target, or checked and then changed |
| `SHARED_STATE_WITHOUT_LOCK/self-state-in-threads` | CHECK | off | a method run by several threads at once on one object changes self.x from its old value without a lock |
| `SH_CURL_FLAGS/no-fail` | CHECK | off | curl whose body is used (saved, piped, taken by $(...)) and nothing checks the HTTP status |
| `SH_CURL_FLAGS/no-max-time` | CHECK | on | curl in a polling loop (a loop that sleeps: for, while ! curl, until curl, a function the loop calls) or with --retry without a time limit |
| `SH_CURL_PIPE_SHELL/pipe-to-shell` | BLOCKING | on | curl or wget output piped into sh/bash (also through sudo, env or tee) |
| `SH_CURL_PIPE_SHELL/shell-reads-download` | BLOCKING | on | a shell runs a download read as a file or a string: bash <(curl ...), sh -c "$(curl ...)", eval "$(wget -qO- ...)", source <(curl ...) |
| `SH_FIXED_TMP/fixed-file` | CHECK | off | a fixed /tmp file the script writes (redirect, -o, tee, touch, an assignment, the target of cp/mv) |
| `SH_FIXED_TMP/fixed-folder` | CHECK | on | a fixed /tmp folder the script creates or fills (mkdir, cd, DESTDIR=, -d, a path inside it) |
| `SH_HTTP_DOWNLOAD/plain-http` | BLOCKING | off | curl or wget download over plain http:// (not localhost) |
| `SH_INSECURE_TLS/curl-insecure` | BLOCKING | on | curl -k / --insecure / --proxy-insecure |
| `SH_INSECURE_TLS/wget-no-check` | BLOCKING | on | wget --no-check-certificate |
| `SH_INSECURE_TLS/git-no-verify` | BLOCKING | on | GIT_SSL_NO_VERIFY=1, git http.sslVerify false (also -c http.sslVerify=false) |
| `SH_INSECURE_TLS/runtime-no-verify` | BLOCKING | on | PYTHONHTTPSVERIFY=0, NODE_TLS_REJECT_UNAUTHORIZED=0, npm/yarn/pnpm config set strict-ssl false |
| `SH_NO_STRICT/no-errexit` | CHECK | off | new bash script without set -e (errexit) where a failed step goes unnoticed |
| `SH_RM_RF_VARIABLE/root-path` | BLOCKING | on | rm -r of / or /* |
| `SH_RM_RF_VARIABLE/empty-variable` | BLOCKING | on | rm -r of a variable that may be empty and is a whole part of a longer path ("$x/", "$x"/*, /opt/$x, "$a/$b") |
| `SH_SECRET_LITERAL/assigned-value` | BLOCKING | on | a PASSWORD, SECRET, TOKEN or API_KEY variable set to a literal (also export/local/declare, before a command: PGPASSWORD=x psql, docker run -e TOKEN=x) |
| `SH_SECRET_LITERAL/option-value` | BLOCKING | on | a secret given as a command option: --password=x, --token x, sshpass -p x, mysql -px |
| `SH_WORLD_WRITABLE/chmod-mode` | BLOCKING | off | chmod with a mode that gives others write access: 777, 0666, a+w, o+rwx, ugo=rwx, u+x,o+w (any options before) |
| `SH_WORLD_WRITABLE/mode-option` | BLOCKING | on | mkdir/install/mknod/mkfifo -m with a world-writable mode |
| `SH_WORLD_WRITABLE/umask-open` | BLOCKING | on | umask that leaves the write bit for others (umask 0, 000, 0001) |
| `SIMILAR_FUNCTION/same-predicate` | CHECK | off | A new function compares the same values as another function: the same fact decided twice |
| `SIMILAR_QUERY/same-rows` | CHECK | off | a new function reads rows of a model by the same conditions as an existing one |
| `SIMILAR_QUERY/same-check` | CHECK | off | a new exists()/count() check by the same conditions as an existing one |
| `SIMILAR_QUERY/same-write` | CHECK | off | a new update()/delete() by the same conditions as an existing one |
| `SPLIT_COMMITS/self-committing-call` | CHECK | off | a function of another module that commits its own rows (atomic inside) is called, then more rows are written outside a common transaction |
| `STALE_SAVE/save-after-slow-call` | CHECK | off | x = Model.objects.get(...), then a slow outside call, then x.save() of every field |
| `STALE_SAVE/stale-guard-in-method` | CHECK | on | a model method checks self.<state> and saves; a caller loads the object, waits on an outside call, then calls it |
| `STALE_SAVE/other-field-lost` | CHECK | on | a row is read, a call to another service waits for its answer, then save() writes every field, while another request or task writes a field this code does not set |
| `STATE_NOT_SAVED/caller-does-not-save` | CHECK | off | a model parameter (or a model attribute of self) is changed, the function does not save it and a caller does not either |
| `STATE_NOT_SAVED/loop-row-not-saved` | CHECK | off | rows of a loop over Model.objects... are changed and never saved |
| `STATE_NOT_SAVED/loaded-row-not-saved` | CHECK | off | x = Model.objects.get(...) changed, then neither saved nor returned |
| `STATE_NOT_SAVED/bulk-update-of-iterator` | CHECK | off | bulk_update(qs, ...) of the queryset the loop read with iterator(): the changed objects are not kept |
| `STATE_NOT_SAVED/field-left-out` | CHECK | off | a field is set on a row but left out of save(update_fields=[...]) / the bulk_update fields |
| `STATE_NOT_SAVED/changed-row-not-saved` | CHECK | off | a row from get_object/serializer.save/a queryset is changed and never saved |
| `STATE_NOT_SAVED/change-dropped` | CHECK | off | a field of a row that was just read from the database is changed, and nothing saves, returns or reads the row afterwards |
| `STATE_NOT_SAVED/field-not-in-update` | CHECK | off | a field of a row is changed, but update_fields of the only save() leaves it out, and nothing reads the row afterwards; in a method of the model: no other save of self follows, here or in a caller |
| `STATUS_BEFORE_EFFECT/final-state-before-call` | CHECK | on | a guarded state is set to its final value and saved before the HTTP call or e-mail that it stands for |
| `SWALLOWED_ERROR/suppress-broad` | CHECK | off | with suppress(Exception): around code whose result goes on as if it worked |
| `SWALLOWED_ERROR/log-and-continue` | CHECK | off | except Exception that only logs, then the function goes on and uses the results or answers success |
| `SWALLOWED_ERROR/gathered-errors-dropped` | CHECK | off | await asyncio.gather(..., return_exceptions=True) stands as a statement: the errors come back as a list that nobody takes, and the coroutines let their errors out |
| `SWALLOWED_ERROR/failed-write-hidden` | CHECK | off | the only write of a view stands in a try whose except Exception writes a line in the log, and the visitor gets the same answer as after success |
| `SWALLOWED_ERROR/unread-file-emptied` | CHECK | on | a file that cannot be read or parsed becomes {} (or defaults) in the except, and a function changes one part of it and writes the whole file back: the settings, accounts or keys the file held are lost |
| `SWALLOWED_ERROR/validity-not-read` | CHECK | on | formset.is_valid() stands as a statement and the loop over the formset reads cleaned_data: a row with an error is passed over without a word |
| `TASK_BEFORE_COMMIT/task-in-atomic` | BLOCKING | off | task.delay()/apply_async() inside transaction.atomic (with-block or decorator), not in on_commit |
| `TASK_BEFORE_COMMIT/new-row-not-committed` | CHECK | off | a task gets the key of a row that was made in the transaction that is still open (transaction.atomic, ATOMIC_REQUESTS), here or in the function that is called |
| `TASK_BEFORE_COMMIT/changed-row-not-committed` | CHECK | off | a row is changed and saved in a transaction that is still open, then a task gets its key and reads the changed field |
| `TASK_BEFORE_COMMIT/signal-inside-transaction` | CHECK | off | post_save sends a task with the key of the new row, and some code makes such rows inside a transaction |
| `TASK_CONTRACT/parameters-reordered` | CHECK | on | a function or task changed the order of its parameters and callers pass them by position in the old order |
| `TASK_CONTRACT/payload-keys-missing` | CHECK | on | a dict sent to a queued task has no key the task reads from that parameter |
| `TASK_CONTRACT/display-label-sent` | CHECK | on | get_<field>_display() (a label for people) sent to a task that compares or stores codes |
| `TASK_CONTRACT/text-key-lookup` | CHECK | on | a dict from in_bulk() (number keys) read by a value from Redis (a text) |
| `TEST_SKIPPED/skipped-for-good` | CHECK | on | a Python test with a skip without a condition, whose reason is missing or says that something is broken |
| `TEST_SKIPPED/existing-test-skipped` | CHECK | off | skip, skipif with a constant condition, xfail, expectedFailure; JS it.skip, xit, describe.skip, test.fixme on a test the base already had |
| `TEST_SKIPPED/new-test-skipped` | CHECK | off | a test the branch writes is added skipped (skip, fixme, xfail): it runs nothing yet |
| `TEST_SKIPPED/skip-hook` | CHECK | off | a pytest hook (pytest_collection_modifyitems) or a fixture skips tests |
| `TEST_SKIPPED/focused-only` | CHECK | on | JS it.only, test.only, describe.only, fit, fdescribe: the other tests of the file are skipped |
| `THREAD_LIFECYCLE/future-dropped` | CHECK | off | the future of executor.submit() is dropped or kept in a name nothing reads |
| `THREAD_LIFECYCLE/map-not-consumed` | CHECK | off | the result of executor.map() is thrown away: errors are raised only when it is read |
| `THREAD_LIFECYCLE/thread-at-import` | CHECK | off | a thread started at import or in AppConfig.ready() |
| `THREAD_LIFECYCLE/thread-in-request` | CHECK | off | a thread started from a request handler and never tracked |
| `THREAD_LIFECYCLE/thread-not-joined` | CHECK | off | a non-daemon thread started without a reference whose target may wait or loop |
| `THREAD_LIFECYCLE/stale-db-connection` | CHECK | off | a long-lived thread loop queries the database without close_old_connections |
| `THREAD_LIFECYCLE/pool-error-unseen` | CHECK | off | the future of submit() or apply_async(), or the results of map() of an executor, are dropped, and the function in the pool lets its errors out |
| `TOKEN_IN_STORAGE/storage-set-item` | CHECK | on | localStorage or sessionStorage .setItem of a token, password or secret |
| `UNBOUNDED_RETRY/max-retries-none` | CHECK | off | a Celery task decorator with max_retries=None (or retry_kwargs={'max_retries': None}) |
| `UNBOUNDED_RETRY/retry-loop` | CHECK | off | while True / while not done / for in count() around a try whose success leaves the loop and whose except goes on |
| `UNBOUNDED_RETRY/recursive-retry` | CHECK | off | a function calls itself again from its except with the same arguments it got |
| `UNBOUNDED_RETRY/retry-without-pause` | CHECK | off | a loop repeats one call until it works; after an error that may last (Exception, a connection error) it starts again at once: no pause, no limit |
| `UNINDEXED_FILTER/filter-unindexed` | CHECK | off | filter/get/exclude/count by a field without an index on a growing table |
| `UNINDEXED_FILTER/order-unindexed` | CHECK | off | order_by a field without an index on a growing table, with no filter |
| `UNINDEXED_FILTER/source-not-proven` | CHECK | off | a filter by a column without an index where the growth of the table or a run per request is not proven |
| `UNPAGINATED_LIST/list-without-pagination` | CHECK | off | new DRF list view or viewset with a list route and no pagination |
| `UNPAGINATED_LIST/source-not-proven` | CHECK | off | a list answer without pages where the growth of the table is not proven |
| `UNPAGINATED_LIST/whole-long-table` | CHECK | on | a list view answers with all rows of a table that visitors fill, without pages |
| `UNPAGINATED_LIST/own-rows-that-grow` | CHECK | off | a list view answers without pages with rows of the visitor, one more after each use |
| `UNUSED_NEW_CODE/unused-function` | CHECK | on | A new module-level function no other place of the repository names, in a program that starts a server and imports the module; a sentence of a guide or a plan that only names it is no use |
| `UNUSED_NEW_CODE/unused-function-hint` | CHECK | on | A new module-level function no other place of the repository names, while a fact leaves room for a caller outside; the message names the fact |
| `UNUSED_NEW_CODE/unused-class` | CHECK | on | A new class no other place of the repository names, in a program that starts a server and imports the module |
| `UNUSED_NEW_CODE/unused-class-hint` | CHECK | on | A new class no other place of the repository names, while a fact leaves room for a caller outside; the message names the fact |
| `UNUSED_NEW_CODE/unused-method` | CHECK | on | A new method of a plain class or model no other place names, in a program that starts a server and imports the module |
| `UNUSED_NEW_CODE/unused-method-hint` | CHECK | on | A new method of a plain class or model no other place names, while a fact leaves room for a caller outside; the message names the fact |
| `UNUSED_NEW_CODE/unused-hook` | CHECK | on | A method of a Django or Django REST framework class with a name such a framework could call, and it does not: validate_x of a serializer without a field x to write, get_x without x = SerializerMethodField(), clean_x of a form without a field x, or a name neither the framework nor the project calls |
| `UNUSED_NEW_CODE/unused-member` | CHECK | on | A static method, class method or property, or a method named like a hook (get_x, has_x, on_x, handle_x, validate_x), of a class with no library above it that no other place of the repository names |
| `UNUSED_NEW_CODE/unused-member-hint` | CHECK | off | The same as unused-member while one of four facts leaves room for a caller outside: the project may be installed as a library, no module imports the module, no method of the class is called here, the name is one of a set of names nobody uses; the message names the fact |
| `UNUSED_NEW_CODE/unused-task` | CHECK | off | A new queue task nothing calls with .delay() and no schedule names |
| `UNUSED_NEW_CODE/unused-script-export` | CHECK | on | A new export of a JavaScript or TypeScript module no other file imports |
| `UNUSED_NEW_CODE/unused-script-export-hint` | CHECK | off | A new exported function, class or component of JavaScript or TypeScript no other place of the repository names, while a fact leaves room for a caller outside; the message names the fact |
| `UNUSED_NEW_CODE/unused-script-catalogue` | CHECK | off | JavaScript and TypeScript: ten or more modules of a folder, or exports of a module, are used nowhere, and they are half of it or more: one finding for all of them |
| `UNUSED_NEW_CODE/unused-script-module` | CHECK | on | A new JavaScript or TypeScript module with exports that no file imports or names by its path, although other places use the same names |
| `UNUSED_NEW_CODE/unused-script-member` | CHECK | off | A new method of an object or a class of JavaScript or TypeScript whose name stands nowhere else in the project, while other methods of it are called |
| `UNUSED_NEW_CODE/unused-default-export` | CHECK | off | A new export default of a name the module exports by its name too, and every import takes the name |
| `UNUSED_NEW_CODE/only-tests-use-it` | CHECK | on | The code as it is: a function or class of the program that only tests use |
| `UNUSED_NEW_CODE/unused-namesake` | CHECK | on | A new function or class nobody uses: every use of its name in the repository means another definition |
| `UNUSED_NEW_CODE/unused-namesake-hint` | CHECK | on | The same as unused-namesake while the project may be installed as a library, or no module imports the module |
| `UNUSED_NEW_CODE/unused-only-imported` | CHECK | on | A new function or class nobody uses: other places only import its name, list it in __all__ or speak of it in a comment |
| `UNUSED_NEW_CODE/new-only-in-tests` | CHECK | off | A branch adds a function, method or class of the program that only tests use |
| `USE_EXISTING_CONSTANT/declared-field` | CHECK | on | a literal for a field, column or attribute that is declared with named values (choices=Status.choices, an enum as its type), also in filter() and create() |
| `USE_EXISTING_CONSTANT/passed-value` | CHECK | on | a literal for a parameter or a variable whose values come from a set of names, or go to a field declared with one |
| `USE_EXISTING_CONSTANT/declared-script-place` | CHECK | off | JavaScript and TypeScript: a text for a parameter, field or variable that is declared with an enum, or with the type of an object of constants |
| `USE_EXISTING_CONSTANT/same-script-place` | CHECK | off | JavaScript and TypeScript: a text in a place (parameter, field, result of a function, state, key of localStorage) where the project writes the name of an enum or of an object of constants elsewhere |
| `USE_EXISTING_CONSTANT/script-written-by-name` | CHECK | off | JavaScript and TypeScript: a text written out where the project writes its constant by name as a rule: the name stands in more places than the text, and this place means the constant |
| `USE_EXISTING_CONSTANT/written-by-name` | CHECK | on | A text written out where the project writes its constant by name as a rule: the name stands in more places than the text, and this place means the constant |
| `USE_EXISTING_CONSTANT/near-collection` | CHECK | on | A list, tuple or set of texts written out although a collection of this module or of its package has the same values and a name |
| `USE_EXISTING_CONSTANT/string-literal` | CHECK | off | JavaScript and TypeScript: a text equal to a plain module constant of the same meaning (compared with, passed to or assigned to what the constant names) |
| `USE_EXISTING_CONSTANT/enum-member` | CHECK | off | JavaScript and TypeScript: a text equal to a member of an enum or object whose vocabulary the place uses (the file imports it or its module) |
| `VALIDATOR_CHECKS_NOTHING/returns-input-only` | CHECK | off | a validate_/check_/verify_/ensure_/is_valid function whose body only returns its input (maybe converted) or None |
| `VALIDATOR_CHECKS_NOTHING/validator-never-raises` | CHECK | off | a function passed in validators=[...] (or a module validate_ function) that never raises or returns a verdict |
| `VALIDATOR_CHECKS_NOTHING/hook-never-raises` | CHECK | off | clean/clean_<field>/validate/validate_<field> of a form, serializer or model that only fills values and never raises |
| `VALIDATOR_CHECKS_NOTHING/unique-check-off` | CHECK | off | clean() of a ModelForm does not call super().clean(), so Django asks no unique rule of the model: a double value ends in an IntegrityError |
| `WRAPPER_CLASS/stored-object-call` | CHECK | off | A class whose only public method returns one call on what __init__ stored |
| `WRAPPER_CLASS/direct-call` | CHECK | off | A class whose only public method returns one call of a module, model or function |
| `WRAPPER_FUNCTION/second-name` | CHECK | on | A private function that only gives its arguments on to another function of the project, and nothing asks for its name |
| `WRAPPER_FUNCTION/project-function` | CHECK | off | A new function only calls a function of the project with the same arguments |
| `WRAPPER_FUNCTION/library-alias` | CHECK | on | A new private function only calls an imported library function with the same arguments |
| `WRAPPER_FUNCTION/one-known-caller` | CHECK | off | A new function only calls a function of the project with its own arguments and has one caller |
| `WRITABLE_OWNER/serializer-owner-field` | CHECK | on | a ModelSerializer lets the client set the owner field (user, owner, created_by) |
| `WRITABLE_OWNER/form-owner-field` | CHECK | on | a ModelForm lets the client set the owner field |
| `WRITABLE_OWNER/owner-not-proven` | note | on | a serializer or a form lets the client write a field with the name of an owner, and no place is found where the project decides by it who may see or change the object |
| `XSS/template-safe` | CHECK | on | {{ value\|safe }} in an HTML template |
| `XSS/autoescape-off` | CHECK | on | {% autoescape off %} in an HTML template |
| `XSS/react-dangerous-html` | CHECK | on | dangerouslySetInnerHTML with a value the file does not sanitize |
| `XSS/react-html-from-helper` | CHECK | on | dangerouslySetInnerHTML with the whole result of an imported highlighter |
| `XSS/inner-html` | CHECK | on | el.innerHTML or el.outerHTML assigned from code |
| `UNKNOWN_MEMBER/query-name` | CHECK | on | a nested path, a lookup, or a name in Q, F, When, an aggregate, *list, **dict or a project function that orders |
| `UNKNOWN_MEMBER/view-option` | CHECK | off | ordering, ordering_fields, search_fields, filterset_fields, lookup_field, slug_field or fields of a view |
| `UNKNOWN_MEMBER/admin-option` | CHECK | on | search_fields, list_select_related, ordering through a relation, fields, fieldsets or exclude of an admin class |
| `UNKNOWN_MEMBER/filter-field` | CHECK | off | field_name with lookup_expr of a django-filter filter, or a field of its OrderingFilter |
| `UNKNOWN_MEMBER/method-name` | CHECK | off | method of a django-filter filter or of a SerializerMethodField that nobody wrote |
| `UNKNOWN_MEMBER/serializer-field` | CHECK | on | a name in Meta.fields, a source, or a read-only field of a ModelSerializer that the model does not have |
| `UNKNOWN_MEMBER/serializer-meta` | CHECK | off | read_only_fields or extra_kwargs of a misspelled field: the field meant stays writable |
| `UNKNOWN_MEMBER/form-option` | CHECK | off | widgets, labels, help_texts, error_messages or field_classes of a field the form does not have |
| `UNKNOWN_MEMBER/form-key` | CHECK | off | cleaned_data or self.fields read by a name the form does not have |
| `UNKNOWN_MEMBER/hook-name` | CHECK | off | clean_x() or validate_x() without a field x: nothing calls it |
| `UNKNOWN_MEMBER/key-as-attribute` | CHECK | off | getattr() with a default or hasattr() for a key of a dictionary |
| `UNKNOWN_MEMBER/attribute-text` | CHECK | off | getattr() with a default or hasattr() of a name the class does not have |
| `UNKNOWN_MEMBER/own-attribute` | CHECK | on | a method reads self.x, and no code of the project gives the object an x |
| `UNKNOWN_MEMBER/object-attribute` | CHECK | off | x.name is read outside of a class, the class of x is a class of the project, and nobody gives that class the name |
| `UNKNOWN_MEMBER/method-attribute` | CHECK | off | x.name is read in a method, the class of x is a class of the project, and nobody gives that class the name |
| `UNKNOWN_MEMBER/builtin-attribute` | CHECK | off | x.name is read, x is a str, list, dict or another built-in value, and that type has no such name |
| `UNKNOWN_MEMBER/call-arguments` | CHECK | on | a call of a function of the project with an argument it does not take, or without one it needs |
| `UNKNOWN_MEMBER/template-file` | CHECK | on | render() or template_name names a template no file of the project has |
| `UNKNOWN_MEMBER/project-import` | CHECK | off | an import of a module of the project that does not exist, or of a name the module does not have |
| `UNKNOWN_MEMBER/local-name` | CHECK | off | a variable of a function read where no way leads to that gives it a value |
| `UNKNOWN_MEMBER/lost-in-this-branch` | CHECK | on | a field the branch took away from a model, a form or a serializer, still named in a line the branch did not touch: Meta.fields, filterset_fields, ordering, list_display, a query |
| `UNKNOWN_MEMBER/dotted-path` | CHECK | on | a text that names a module, a task or a class of the project by its path, and nothing stands there: beat schedule, Celery include, MIDDLEWARE, WSGI_APPLICATION, the default classes of DRF |
| `UNKNOWN_MEMBER/log-field` | CHECK | on | A format of the log asks for a field that nothing puts on a record |
| `ANSIBLE/source-missing` | CHECK | on | template or copy with a src that no folder Ansible looks into has |
| `ANSIBLE/handler-unknown` | CHECK | on | notify of a name that no handler of the repository has |
| `ANSIBLE/variable-undefined` | CHECK | off | a variable read without a default that nothing in the repository sets, passes or explains |
| `CI_PIPELINE/path-missing` | CHECK | on | a command runs or reads a file that the repository does not have |
| `CI_PIPELINE/package-path-missing` | CHECK | off | a script of package.json runs a file that the repository does not have |
| `CI_PIPELINE/path-filter-dead` | CHECK | on | a path filter (paths, changes) that no file of the repository matches |
| `CI_PIPELINE/hash-of-nothing` | CHECK | on | the key of a cache is the hash of files the repository does not have |
| `CI_PIPELINE/file-missing` | CHECK | on | an action gets a file or a folder that the repository does not have, or uses: names a local action that is not there |
| `CI_PIPELINE/artifact-unknown` | CHECK | on | a job downloads an artifact that no job of the workflow uploads |
| `CI_PIPELINE/artifact-without-needs` | CHECK | off | a job downloads the artifact of a job it does not wait for |
| `CI_PIPELINE/output-never-set` | CHECK | on | steps.<id>.outputs.<name> that the step never writes |
| `CI_PIPELINE/variable-of-other-step` | CHECK | on | a shell variable that an earlier step has set: each step is a new shell |
| `CI_PIPELINE/input-not-used` | CHECK | on | an input of a workflow or an action that nothing in the file reads |
| `CI_PIPELINE/make-target-missing` | CHECK | on | make <target> where the Makefile has no such target |
| `CI_PIPELINE/script-missing` | CHECK | off | npm run <name> where package.json has no such script |
| `CI_PIPELINE/glob-one-level` | CHECK | off | src/**/*.ts without quotes: the shell reads ** as *, the command gets the files one folder deep |
| `CI_PIPELINE/context-always-empty` | CHECK | off | github.event.pull_request or github.head_ref in a workflow that no pull request starts |
| `CI_PIPELINE/concurrency-group-empty` | CHECK | off | a concurrency group of github.head_ref in a workflow that pushes start too |
| `COMPOSE/name-undefined` | CHECK | on | a service, volume, network, secret or config that no compose file of the project defines |
| `COMPOSE/host-not-a-service` | CHECK | on | a variable points to a host that is no service of the project |
| `COMPOSE/proxy-target-unknown` | CHECK | on | proxy_pass or upstream of an nginx config that a service runs names a host that is no service |
| `COMPOSE/mount-missing` | CHECK | on | a file mounted from the repository that does not exist: Docker makes an empty folder in its place |
| `COMPOSE/env-file-missing` | CHECK | on | an env_file that is not in the repository and nothing says how to make it |
| `COMPOSE/healthcheck-missing` | CHECK | on | a service waits until another one is healthy, and that one has no healthcheck |
| `COMPOSE/probe-without-fail` | CHECK | off | a health check runs curl without --fail: an answer 500 is healthy |
| `COMPOSE/port-not-listened` | CHECK | off | ports: publishes a container port that nothing listens on |
| `COMPOSE/service-port-differs` | CHECK | off | a variable names a port that the other service does not listen on |
| `COMPOSE/proxy-port-differs` | CHECK | off | proxy_pass names a port that the service does not listen on |
| `COMPOSE/starts-too-early` | CHECK | off | migrations run as soon as the container of the database exists, not when it accepts connections |
| `COMPOSE/image-variable-unknown` | CHECK | off | a misspelled variable of an official image |
| `COMPOSE/variable-not-documented` | CHECK | off | ${NAME} without a default that nothing in the repository sets or explains |
| `DEPS/end-of-support` | CHECK | off | a base image or a compose image of a release that gets no security fixes any more |
| `DEPS/runtime-not-allowed` | CHECK | off | the image or CI uses a version that requires-python or engines does not allow |
| `DEPS/image-version-not-tested` | CHECK | off | CI tests other versions of the runtime than the one the image runs |
| `DEPS/tool-version-differs` | CHECK | off | ruff, mypy or pyright set to another Python than the lowest one requires-python allows |
| `DEPS/one-version-not-pinned` | CHECK | off | one line without == in a requirements file where nearly all others have it |
| `DEPS/vcs-without-revision` | CHECK | off | a dependency from git without a commit or a tag, and no lock file keeps its commit |
| `DEPS/lock-out-of-date` | CHECK | off | a range in package.json that the lock file does not fit |
| `DEPS/two-lock-files` | CHECK | off | two lock files of different package managers for one package.json |
| `DEPS/types-of-other-version` | CHECK | off | @types/x of another major version than x |
| `DEPS/two-libraries-one-job` | CHECK | off | two libraries for one job, and the code imports both |
| `DOCKERFILE/copy-missing` | CHECK | on | COPY or ADD of a path that the build context does not have |
| `DOCKERFILE/copy-ignored` | CHECK | on | COPY of a path that .dockerignore keeps out of the build context |
| `DOCKERFILE/dockerfile-missing` | CHECK | on | a build that names a Dockerfile the repository does not have |
| `DOCKERFILE/build-context-missing` | CHECK | on | a build that names a context folder the repository does not have |
| `DOCKERFILE/target-missing` | CHECK | on | a build with a target that is no stage of the Dockerfile |
| `DOCKERFILE/argument-not-declared` | CHECK | on | a RUN that reads a build argument its stage does not declare: the value is empty |
| `DOCKERFILE/exec-form-string` | CHECK | on | ENTRYPOINT or CMD with a whole command as one string: no program has this name |
| `DOCKERFILE/install-after-source` | CHECK | off | pip, uv or poetry installs the dependencies after COPY . .: each change of a file installs them again |
| `DOCKERFILE/node-install-after-source` | CHECK | off | npm, yarn, pnpm or bun installs the dependencies after COPY . . |
| `DOCKERFILE/download-not-verified` | CHECK | off | a file from the network is installed or run in the image without a checksum |
| `DOCKERFILE/server-without-exec` | CHECK | off | the entrypoint starts the server without exec: SIGTERM of docker stop does not reach it |
| `DOCKERFILE/argument-overridden` | CHECK | off | ENV gives a build argument a fixed value before anything reads it: --build-arg changes nothing |
| `DOCKERFILE/build-argument-unknown` | CHECK | off | a build gives an argument that the Dockerfile does not declare |
| `DOCKERFILE/variable-of-other-run` | CHECK | off | a RUN that reads a variable an earlier RUN has set |
| `DOCKERFILE/heredoc-status` | CHECK | off | RUN <<EOF without set -e: the build sees only the status of the last command |
| `DOCKERFILE/secrets-in-image` | CHECK | off | COPY . . takes a local .env or .git into the image: .dockerignore does not name them |
| `SHELL/failure-not-seen` | CHECK | off | a step fails, and a script without set -e goes on with the step that needs it |
| `SHELL/script-file-missing` | CHECK | on | a script runs a file from its own folder that the repository does not have |
| `SHELL/error-exits-with-zero` | CHECK | off | a message of an error and then exit without a number: the status is 0 |
| `SHELL/empty-test-never-runs` | CHECK | off | x=$(grep ...) under set -e and then a test for an empty x: the script has stopped already |
| `SHELL/counter-stops-script` | CHECK | off | ((count++)) under set -e with count=0: the status is 1, the script stops |
| `SHELL/poll-without-pause` | CHECK | off | a loop asks a service again and again without a pause |
| `UNNAMED_VALUE/field-set-and-asked` | CHECK | on | A value the program writes into a field and asks for elsewhere has no name |
| `UNNAMED_VALUE/field` | CHECK | off | one text for the same field in three or more places of two or more files, at least once in a decision, and nothing declares it |
| `UNNAMED_VALUE/list-asked` | CHECK | off | The same question "is it one of these four or more texts" is asked in several places of two files, and the texts have no name |
| `UNNAMED_VALUE/list-in-order` | CHECK | off | The same list is written out in the same order in three places of two files |
| `UNNAMED_VALUE/list` | CHECK | off | the same four or more texts written out as a list, tuple or set in three or more places of two or more modules, and no constant holds them |
| `ROUTE_MISMATCH/route-name` | CHECK | off | reverse(), redirect() or {% url %} with a name no route has |
| `ROUTE_MISMATCH/route-arguments` | CHECK | off | arguments that none of the routes of this name captures |
| `ROUTE_MISMATCH/route-text` | CHECK | off | a regular expression in path(), or re_path() without ^ |
| `ROUTE_MISMATCH/route-method` | CHECK | on | a link or a form whose view does not answer the method: 405 |
| `ROUTE_MISMATCH/route-address` | CHECK | off | an address written by hand that no route has |
| `ROUTE_MISMATCH/viewset-action` | CHECK | off | self.action compared with, or as_view() given, a name that is no method of the viewset |
| `FRAMEWORK_IGNORES/event-with-lifespan` | CHECK | off | on_event() of an application that has lifespan= |
| `FRAMEWORK_IGNORES/declared-read-only` | CHECK | off | read_only_fields names a field the serializer declares itself, and the serializer takes input |
| `FRAMEWORK_IGNORES/declared-kwargs` | CHECK | off | extra_kwargs for a field the serializer declares itself |
| `FRAMEWORK_IGNORES/serializer-option` | CHECK | off | An option of class Meta that no serializer reads |
| `FRAMEWORK_IGNORES/old-model-config` | CHECK | on | A key of the model configuration that Pydantic 2 has renamed |
| `FRAMEWORK_IGNORES/old-setting` | CHECK | on | STATICFILES_STORAGE or DEFAULT_FILE_STORAGE with Django 5.1 and later |
| `FRAMEWORK_IGNORES/delete-view` | CHECK | on | delete() of a DeleteView with Django 4.0 and later |
| `FRAMEWORK_IGNORES/choices-not-checked` | CHECK | on | a value of the request saved into a model field with choices, and nothing compares it with the choices |
| `FRAMEWORK_IGNORES/validators-not-run` | CHECK | on | a value of the request saved into a model field with validators=[...] of its own, or a file into an ImageField, and nothing checks it |
| `TEST_PROVES_NOTHING/half-known` | CHECK | on | `or` in an assertion whose one half is asserted above already |
| `TEST_PROVES_NOTHING/any-status` | CHECK | on | A status that may be a success or an error, and nothing after it tells them apart |
| `TEST_PROVES_NOTHING/source-text` | CHECK | off | A test that only looks for a piece of code in a source file |
| `TEST_PROVES_NOTHING/message-for-value` | CHECK | off | assertTrue(value, expected): the expected value is only the message |
| `TEST_PROVES_NOTHING/always-holds` | CHECK | on | An assertion that holds for every value: `len(...) >= 0`, `x is None or x is not None` |
| `TEST_PROVES_NOTHING/own-stand-in` | CHECK | off | The test calls its own mock and checks what the mock gives back |
| `TEST_PROVES_NOTHING/replaced-itself` | CHECK | on | The function the test calls is replaced by a mock for that very call |
| `TEST_PROVES_NOTHING/check-under-condition` | CHECK | off | Every check of the test stands under an `if` on the result |
| `TEST_PROVES_NOTHING/prints-verdict` | CHECK | off | A test that prints or returns its result and checks nothing |
| `TEST_PROVES_NOTHING/answer-not-read` | CHECK | off | A test that sends a request, never looks at the answer and checks nothing |
| `TEST_PROVES_NOTHING/empty-test` | CHECK | on | A test without code, counted as passed |
| `TEST_PROVES_NOTHING/constants-only` | CHECK | off | A new test that runs no code of the project: it compares constants and attributes with what their source says |
| `CONTRACT_BROKEN/signal-receiver` | CHECK | on | A receiver of a Django signal with a parameter Django does not send, or without **kwargs |
| `CONTRACT_BROKEN/shadowed-route` | CHECK | on | A route whose every address an earlier route with a parameter takes |
| `CONTRACT_BROKEN/two-actions-one-path` | CHECK | off | Two @action of one view set with one url_path |
| `CONTRACT_BROKEN/queryset-of-class` | CHECK | off | self.queryset of a view read without a copy |
| `CONTRACT_BROKEN/formset-without-management` | CHECK | off | A template that writes the forms of a formset one by one without management_form |
| `CONTRACT_BROKEN/name-in-class-body` | CHECK | on | A class inside a function whose body assigns a parameter of the function to the same name |
| `UTC_DAY/now-date` | CHECK | off | The day of timezone.now(), compared, stored or shown in a project of another zone |
