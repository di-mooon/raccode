# Все правила и их виды

[English](rules-reference.md) | Русский

Страница создана командой `python ci/check_package.py --update-docs` из каталога правил, руками её не правят. Обычными словами: [rules.ru.md](rules.ru.md).

У правила есть код и номер. У большинства правил несколько видов: вид это одна форма ошибки со своим советом. Отчёт называет его после слова
`Rule:`, например `N_PLUS_ONE/admin-list`. Одно правило с примером и цифрами: `raccode --explain <CODE>`.

- **Уровень.** BLOCKING: исправить до слияния. CHECK: решает ревьюер. Примечание: верно реже 7 раз из 10, поэтому отчёт только называет
  места в строке `Note:`; в список их возвращает `--only <CODE>`.
- **Состояние.** Что работает без настройки. Правило или вид выключены, если больше 30 % находок не стоили правки, если прочитано слишком мало
  находок для вывода или если то же самое находит линтер. Включить в настройках проекта: `enable = ["<CODE>"]` или `enable = ["<CODE>/<kind>"]`;
  сразу всё: `all-codes = true`.
- **Отключение.** «Только до CHECK» стоит у правил о безопасности: настройки проекта могут понизить их до CHECK, но не убрать.
- **Линтер.** Правило линтера, которое находит часть того же. Здесь остаётся то, чего линтер не находит; что именно, говорит `--explain`.

В отчёте есть и находки линтеров вашего проекта: `ruff <rule>`, `wemake WPS<number>`, `eslint <rule>`. Они отключаются так же.
ESLint работает с настройками вашего проекта, своих правил пакет не добавляет: его «error» становится BLOCKING, «warn» становится CHECK, считаются только
изменённые строки. Без настроек ESLint или без `node_modules/eslint` в отчёте будет одно примечание об этом.

Как отключить находку:

- Одна строка: `# noqa: RVC061` в её конце, номер берётся из таблицы; в JavaScript `// noqa: RVC061`.
- Проект: `ignore`, `check` и `per-file-ignores` в таблице `[tool.raccode]` файла `pyproject.toml` или в `raccode.toml`.

## Правила

| Код | Номер | Область | Уровень | Состояние | Отключение | Линтер | Что находит |
|---|---|---|---|---|---|---|---|
| `AGGREGATE_IN_PYTHON` | RVC001 | django | CHECK | 2 из 7 видов | да |  | sum/len/max/min по строкам queryset или цикл-накопитель в Python вместо БД |
| `ALLOW_ANY` | RVC002 | drf | CHECK | выключено | только до CHECK |  | Эндпоинт с AllowAny или пустым permission_classes |
| `ALL_FIELDS` | RVC003 | drf | CHECK | выключено | да |  | ModelSerializer с fields = "__all__" в Meta |
| `ALREADY_CHECKED` | RVC004 | python | CHECK | 12 из 18 видов | да |  | Условие, ответ на которое уже решён на всех путях к нему: декоратором, базовым классом, правом доступа, всеми вызывающими, проверенным полем, строкой выше |
| `ALREADY_HANDLED` | RVC005 | python | CHECK | 3 из 4 видов | да |  | except делает то же, что обработчик снаружи, или ждёт ошибку, которую ничто в блоке не может вызвать |
| `ANSIBLE_GATHER_FACTS` | RVC007 | ansible | CHECK | включено | да |  | Play без gather_facts, который не читает факты |
| `ANSIBLE_LEGACY_MODULE` | RVC008 | ansible | BLOCKING | включено | да |  | Модуль win_domain*, удалённый из ansible.windows 2.0 |
| `ANSIBLE_NO_CERT_CHECK` | RVC009 | ansible | BLOCKING | включено | только до CHECK |  | validate_certs: false (и в форме key=value) или cert_validation: ignore у WinRM/PSRP в Ansible |
| `ANSIBLE_PLAIN_SECRET` | RVC010 | ansible | BLOCKING | включено | только до CHECK |  | Пароль/секрет/токен открытым текстом в плейбуке, роли или файле переменных |
| `ANSIBLE_REBOOT_ALWAYS` | RVC011 | ansible | CHECK | включено | да |  | Задача reboot/win_reboot без when: |
| `ANSIBLE_SECRET_NO_LOG` | RVC012 | ansible | BLOCKING | включено | только до CHECK |  | Задача передаёт или задаёт пароль/секрет/токен без no_log: true |
| `ANSIBLE_SHELL_IN_LOOP` | RVC013 | ansible | CHECK | включено | да |  | win_shell/win_command/win_powershell (или shell на Windows) в loop/with_* |
| `ANSIBLE_UNPINNED_COLLECTION` | RVC014 | ansible | BLOCKING | включено | да |  | Коллекция в requirements.yml без version: |
| `ASSERT_SWALLOWED` | RVC015 | tests | CHECK | 1 из 2 видов | да |  | assert внутри try, а except молча проглатывает ошибку (pass, лог, skip) |
| `ASYNC_MISUSE` | RVC016 | python | CHECK | 1 из 3 видов | да |  | async-функция без await; gather без return_exceptions с сохранением после; async_to_sync в цикле |
| `BLOCKING_IN_ASYNC` | RVC017 | python | BLOCKING | 1 из 2 видов | да |  | Синхронный вызов ORM или тяжёлый хеш внутри async def без передачи в поток |
| `CHANGED_RETURN` | RVC018 | python | CHECK | 1 из 2 видов | да |  | Изменён тип возврата функции, а вызывающий код по-прежнему использует старое значение |
| `CHECKS_SKIPPED` | RVC019 | python | CHECK | включено | да |  | Проверка не выполнилась на файле (слишком глубокая вложенность или кончилось время поиска) |
| `CONTEXT_MANAGER` | RVC022 | python | CHECK | выключено | да | ruff SIM115, wemake WPS515, ruff RUF075 | Закрытие ресурса вне finally; __exit__ возвращает True; ленивый reader из with |
| `COUNTER_RACE` | RVC023 | django | CHECK | включено | да |  | Счётчик меняется в Python (obj.n += 1) и сохраняется в обработчике задачи, вебхука или сигнала |
| `COUNT_FOR_EXISTS` | RVC024 | django | CHECK | выключено | да |  | .count() сравнивается с 0 или 1 или проверяется на истинность, хотя нужно только наличие |
| `CSRF_EXEMPT` | RVC025 | django | CHECK | выключено | только до CHECK |  | @csrf_exempt на view, который читает request.user или cookie-сессию |
| `DEAD_CHECK` | RVC026 | python | CHECK | 1 из 3 видов | да | mypy --warn-unreachable, pyright reportUnnecessaryComparison | Условие, которое всегда ложно: ветка никогда не выполняется |
| `DEBUG_ON` | RVC027 | django | CHECK | 2 из 3 видов | да |  | В коде присвоено DEBUG = True |
| `DECORATOR_ORDER` | RVC028 | python | BLOCKING | включено | да | ruff RUF074, ruff DJ013 | Обёртка над регистрирующим декоратором, cache над classmethod, cache_page для view по request.user |
| `DRF_N_PLUS_ONE` | RVC031 | drf | CHECK | 6 из 7 видов | да |  | Queryset view не подгружает связи, которые читает сериализатор (many=True), запрос на каждую строку |
| `DUPLICATE_BLOCK` | RVC032 | python | CHECK | включено | да |  | Блок инструкций повторяет код, который уже есть в проекте |
| `DUPLICATE_CLASS` | RVC033 | python | CHECK | включено | да |  | Класс делает ту же работу, что другой |
| `DUPLICATE_CONSTANT` | RVC034 | python | CHECK | 1 из 5 видов | да |  | Новая константа с тем же значением, что уже есть |
| `DUPLICATE_FUNCTION` | RVC035 | python | CHECK | 12 из 16 видов | да |  | Функция или метод делает ту же работу, что уже существующие в проекте |
| `DUPLICATE_TEST` | RVC138 | tests | CHECK | включено | да |  | Новый тест, помощник или фикстура повторяет то, что в тестах проекта уже есть |
| `ENDPOINT_TESTS` | RVC036 | tests | CHECK | 2 из 3 видов | да |  | Новые эндпоинты без теста отказа или теста числа запросов, одной строкой |
| `ERROR_LOST_CAUSE` | RVC038 | python | CHECK | выключено | да |  | `raise ... from None` теряет пойманную ошибку; функция возвращает {'error': ...}, вызывающие игнорируют |
| `EVENT_ORDER` | RVC039 | python | CHECK | выключено | да |  | Задача, вебхук или консьюмер пишет статус из события, не сравнивая с сохранённым |
| `EXCEPT_ORDER` | RVC040 | python | BLOCKING | выключено | да | pylint E0701, wemake WPS448 | Широкий `except Exception` стоит раньше более узкого except в том же try |
| `EXTERNAL_IN_TRANSACTION` | RVC041 | django | CHECK | 3 из 7 видов | да |  | HTTP, почта, задача, запись в кэш или select_for_update всех строк внутри transaction.atomic |
| `FLAG_NOT_RESET` | RVC042 | python | CHECK | выключено | да |  | Флаг вроде is_processing ставится True и сбрасывается позже, не в finally |
| `HTTP_IN_LOOP` | RVC043 | python | CHECK | выключено | да |  | HTTP-запрос (requests, httpx и т.п.) внутри цикла |
| `HTTP_WITHOUT_TIMEOUT` | RVC044 | python | BLOCKING | включено | только до CHECK | ruff S113 | urlopen, вызовы requests/httpx или Session без timeout= |
| `PROJECT_RULE` | RVC045 | project | BLOCKING | включено | да |  | изменённая строка подходит под правило, которое написала команда этого проекта |
| `ARGUMENT_LOST` | RVC139 | python | CHECK | 2 из 3 видов | да |  | Вызывающий передаёт значение, а тело функции этот параметр не читает |
| `ENV_VARIABLE` | RVC037 | project | CHECK | 1 из 5 видов | да |  | Переменная окружения, которая нужна программе и которую ничто в репозитории не задаёт и не описывает, переименованная только с одной стороны, или поле настроек, которое не читает никакой код |
| `ALLOW_COMMENT` | RVC046 | git | BLOCKING | включено | да |  | Комментарий review-check: allow в строке, которую добавила ветка, там, где исключения берутся из базовой ветки |
| `LEFT_BEHIND` | RVC047 | python | CHECK | 3 из 4 видов | да |  | Код, который ветка оставила без применения: определение без последнего использования, ветвь, закрытая константой, значение, которое никто не читает |
| `LEN_OF_QUERYSET` | RVC048 | django | CHECK | выключено | да |  | len() от queryset |
| `LOG_REQUEST_DATA` | RVC049 | python | CHECK | 4 из 5 видов | только до CHECK |  | Лог или print пишет данные запроса, токен, пароль или объект целиком |
| `MASS_ASSIGNMENT` | RVC050 | drf | CHECK | включено | только до CHECK |  | **request.data в вызов модели или setattr() по всем полям клиента |
| `MIGRATION_INCOMPATIBLE` | RVC051 | migrations | CHECK | выключено | да |  | Миграция с RemoveField, RenameField, RenameModel, DeleteModel или AlterModelTable |
| `MIGRATION_NOT_NULL` | RVC052 | migrations | CHECK | выключено | да |  | AddField не-null поля без default |
| `MIGRATION_NO_REVERSE` | RVC053 | migrations | CHECK | выключено | да |  | RunPython без reverse_code или RunSQL без reverse_sql |
| `MISSING_MIGRATION` | RVC054 | migrations | BLOCKING | включено | да |  | Модели изменены без миграции (makemigrations --check падает) |
| `MOCK_RECURSION` | RVC055 | tests | CHECK | включено | да |  | side_effect у patch("a.b.c") вызывает a.b.c через модуль: под patch это сам мок — бесконечная рекурсия |
| `NON_IDEMPOTENT_HANDLER` | RVC056 | python | CHECK | 1 из 3 видов | да |  | Вебхук, повторяемая задача или консьюмер добавляет строку, счётчик или письмо без защиты от дублей |
| `NO_CSRF_TOKEN` | RVC057 | templates | CHECK | включено | только до CHECK |  | POST-форма в шаблоне без {% csrf_token %} |
| `NO_DENIAL_TEST` | RVC058 | tests | CHECK | включено | только до CHECK |  | Новый эндпоинт без теста, где чужой пользователь получает отказ (403/404) |
| `NO_QUERY_COUNT_TEST` | RVC059 | tests | CHECK | включено | да |  | Новый list-эндпоинт без теста, считающего запросы |
| `NO_TRANSACTION` | RVC060 | django | CHECK | 6 из 11 видов | да |  | Число меняется в Python и сохраняется вместе с другой записью без atomic/блокировки; проверка и create |
| `N_PLUS_ONE` | RVC061 | django | CHECK | 3 из 12 видов | да |  | Обращение к связи в цикле по queryset без select_related/prefetch_related |
| `OBJECT_NOT_FILTERED` | RVC062 | django | CHECK | включено | только до CHECK |  | View или поле сериализатора берёт объект по id из запроса без фильтра по владельцу |
| `OPTION_NEVER_PASSED` | RVC063 | python | CHECK | 4 из 8 видов | да |  | Параметр, который читает код (по умолчанию True, False, None, 0 или ''), или опция из **kwargs, которую не передаёт ни один вызов |
| `PROJECT_RULES_CHANGED` | RVC064 | git | CHECK | включено | да |  | Ветка меняет файл правил ревью проекта |
| `PS_AD_ALL_PROPERTIES` | RVC065 | powershell | CHECK | включено | да |  | Get-AD* с -Properties * (все атрибуты каждого объекта) |
| `PS_AD_FILTER_ALL` | RVC066 | powershell | CHECK | 1 из 2 видов | да |  | Get-AD* -Filter * загружает все объекты домена |
| `PS_AD_FILTER_INJECTION` | RVC067 | powershell | BLOCKING | включено | да |  | -Filter или -LDAPFilter AD собран из строки в двойных кавычках или выражения со значениями |
| `PS_AD_NO_SERVER` | RVC068 | powershell | CHECK | выключено | да |  | Скрипт читает и меняет AD без закреплённого контроллера домена (-Server) |
| `PS_ARRAY_PLUS_EQUALS` | RVC069 | powershell | CHECK | выключено | да |  | $array += элемент в цикле по массиву из @() |
| `PS_CREDSSP` | RVC070 | powershell | CHECK | включено | да |  | Аутентификация CredSSP (Enable-WSManCredSSP, -Authentication CredSSP) |
| `PS_CURRENT_FOLDER` | RVC071 | powershell | CHECK | выключено | да |  | Команда с файлом по пути от текущей папки (.\x, ..\x) |
| `PS_DEFAULT_ENCODING` | RVC072 | powershell | CHECK | выключено | да |  | Out-File, Set-Content, Add-Content, Export-Csv, Tee-Object или > без -Encoding в Windows PowerShell 5.1 |
| `PS_DISABLED_PROTECTION` | RVC073 | powershell | BLOCKING | включено | да |  | Код выключает защиту: Defender, брандмауэр, UAC, проверку сертификата, TrustedHosts *, AllowUnencrypted WinRM, старый TLS, ExecutionPolicy Bypass, исключение Defender |
| `PS_DOWNLOAD_NO_HASH` | RVC074 | powershell | CHECK | включено | да |  | Файл скачан (-OutFile, DownloadFile, Start-BitsTransfer), а скрипт нигде не проверяет хеш или подпись |
| `PS_EXIT_CODE` | RVC075 | powershell | BLOCKING | выключено | да |  | Внешняя программа (git, msiexec, robocopy, docker, *.exe), у которой не проверен $LASTEXITCODE |
| `PS_FIXED_TEMP_NAME` | RVC076 | powershell | CHECK | выключено | да |  | Временный путь с фиксированным именем ($env:TEMP\x, Join-Path $env:TEMP 'x', GetTempPath() + 'x') |
| `PS_HARDCODED_TARGET` | RVC077 | powershell | CHECK | выключено | да |  | Путь AD (OU=...,DC=...) или шара (\\server\share) в коде вне param() |
| `PS_HTTP_DOWNLOAD` | RVC078 | powershell | CHECK | включено | да |  | Веб-запрос по открытому http:// (не localhost) |
| `PS_LOCALIZED_NAME` | RVC079 | powershell | BLOCKING | выключено | да |  | Учётная запись или группа по английскому или русскому имени (Administrators, Администраторы, Everyone, SYSTEM) |
| `PS_LOCALIZED_OUTPUT` | RVC080 | powershell | BLOCKING | 1 из 2 видов | да |  | Разбирается вывод ipconfig, netstat, net, schtasks, systeminfo, whoami /groups, wmic и подобных |
| `PS_NATIVE_STDERR_STOP` | RVC081 | powershell | BLOCKING | включено | да |  | 2>&1 у внешней программы при $ErrorActionPreference = 'Stop' (Windows PowerShell 5.1) |
| `PS_NO_SHOULDPROCESS` | RVC082 | powershell | BLOCKING | выключено | да |  | Новый скрипт с param() меняет систему (Remove-*, Set-*, Stop-*, msiexec, sc.exe, reg add) без SupportsShouldProcess |
| `PS_NO_STOP` | RVC083 | powershell | BLOCKING | выключено | да |  | Новый скрипт без $ErrorActionPreference = 'Stop' |
| `PS_NO_STRICT_MODE` | RVC084 | powershell | BLOCKING | выключено | да |  | Новый скрипт без Set-StrictMode, который читает переменную, не заданную ни одной строкой выше |
| `PS_PROGRESS` | RVC085 | powershell | CHECK | 1 из 3 видов | да |  | Скачивание в файл, архив или копирование в сессию с включённым индикатором прогресса в Windows PowerShell 5.1 |
| `PS_REMOVE_RECURSE` | RVC086 | powershell | BLOCKING | 1 из 2 видов | да |  | Remove-Item -Recurse (rm -r, rd, [IO.Directory]::Delete($p, $true)) корня или вычисленного пути без проверки |
| `PS_SCRIPT_CALL` | RVC087 | powershell | CHECK | включено | да |  | Скрипт .ps1 репозитория запускают с параметром, которого у него нет, или без обязательного |
| `PS_SECRET_LITERAL` | RVC088 | powershell | BLOCKING | включено | да |  | Пароль, токен или ключ в коде ($password = '...', -Password '...', ConvertTo-SecureString '...') |
| `PS_SESSION_IN_LOOP` | RVC089 | powershell | CHECK | выключено | да |  | New-PSSession или New-CimSession в цикле |
| `PS_SLEEP_WITHOUT_LOOP` | RVC090 | powershell | CHECK | выключено | да |  | Фиксированный Start-Sleep в скрипте, который нигде не опрашивает условие |
| `PS_TLS12` | RVC091 | powershell | CHECK | включено | да |  | Веб-запрос в скрипте, который нигде не задаёт [Net.ServicePointManager]::SecurityProtocol (Windows PowerShell 5.1) |
| `PS_UNNEEDED_FUNCTION` | RVC092 | powershell | CHECK | выключено | да |  | Лишняя функция PowerShell: копия функции репозитория или функция, которую никто не вызывает |
| `PS_UNPINNED_INSTALL` | RVC093 | powershell | BLOCKING | 2 из 3 видов | да |  | Install-Module / Install-Script / Save-Module / Update-*, Install-Package, choco или winget install без фиксированной версии |
| `PS_WIN32_PRODUCT` | RVC094 | powershell | BLOCKING | включено | да |  | Win32_Product (Get-WmiObject / Get-CimInstance) |
| `QUERYSET_NOT_FILTERED` | RVC095 | drf | CHECK | выключено | только до CHECK |  | DRF view отдаёт queryset строк пользователей без фильтра по пользователю |
| `QUERY_IN_LOOP` | RVC096 | django | CHECK | 4 из 15 видов | да |  | ORM-запрос (filter, get, exists, count...) внутри цикла for/while |
| `QUERY_IN_PROPERTY` | RVC097 | django | CHECK | выключено | да |  | loop_var.prop в цикле, где @property модели делает запрос |
| `RESULT_NOT_READ` | RVC098 | python | CHECK | выключено | да |  | Функция возвращает ответ (True, False, 1, свой аргумент), который не читает ни один вызывающий |
| `SAVE_IN_LOOP` | RVC100 | django | CHECK | 2 из 7 видов | да |  | obj.save() или obj.delete() в цикле, по записи на строку |
| `SECRET_LITERAL` | RVC101 | python | CHECK | включено | только до CHECK | ruff S105, ruff S106 | Ключ, токен, пароль или URL с паролем, записанные строкой в коде |
| `SERIALIZER_QUERY` | RVC102 | drf | CHECK | 3 из 8 видов | да |  | Запрос в методе сериализатора, to_representation или колонке админки: он идёт на каждую строку |
| `SHARED_STATE_WITHOUT_LOCK` | RVC103 | python | CHECK | выключено | да |  | Общее состояние (модуль, класс, self.x) меняется в потоках без блокировки или проверка-затем-запись |
| `SH_CURL_FLAGS` | RVC105 | shell | CHECK | 1 из 2 видов | да |  | curl без --fail, когда тело ответа используется, или curl в цикле ожидания (или с --retry) без --max-time |
| `SH_CURL_PIPE_SHELL` | RVC106 | shell | BLOCKING | включено | да |  | Вывод curl или wget выполняет оболочка: через \| sh/bash, bash <(curl ...), sh -c "$(curl ...)" |
| `SH_FIXED_TMP` | RVC107 | shell | CHECK | 1 из 2 видов | да |  | Скрипт пишет в /tmp по фиксированному имени (перенаправление, -o, tee, touch, mkdir, присваивание, цель cp/mv) |
| `SH_HTTP_DOWNLOAD` | RVC108 | shell | BLOCKING | выключено | да |  | Загрузка curl или wget по открытому http:// (не localhost) |
| `SH_INSECURE_TLS` | RVC109 | shell | BLOCKING | включено | да |  | Проверка сертификата выключена: curl -k, wget --no-check-certificate, GIT_SSL_NO_VERIFY и подобные |
| `SH_NO_STRICT` | RVC110 | shell | CHECK | выключено | да |  | Новый bash-скрипт без set -e, в котором упавший шаг пройдёт незамеченным |
| `SH_RM_RF_VARIABLE` | RVC111 | shell | BLOCKING | включено | да |  | rm -r переменной, которая может быть пустой, или / |
| `SH_SECRET_LITERAL` | RVC112 | shell | BLOCKING | включено | да |  | Переменная PASSWORD, SECRET, TOKEN или API_KEY или параметр --password/--token с литеральным значением |
| `SH_WORLD_WRITABLE` | RVC113 | shell | BLOCKING | 2 из 3 видов | да |  | chmod, mkdir/install -m или umask, дающие запись всем (777, 0666, a+w, o+w, umask 000) |
| `SIMILAR_FUNCTION` | RVC114 | python | CHECK | выключено | да |  | Новая функция сравнивает те же значения, что существующая |
| `SIMILAR_QUERY` | RVC115 | django | CHECK | выключено | да |  | Новая функция читает модель с теми же условиями, что существующая |
| `SPLIT_COMMITS` | RVC116 | django | CHECK | выключено | да |  | Функция вызывает пишущую функцию другого модуля, затем пишет ещё, без общей transaction.atomic |
| `STALE_SAVE` | RVC117 | django | CHECK | 2 из 3 видов | да |  | Объект загружен, затем долгий внешний вызов, затем save() всех полей затирает чужие изменения |
| `STATE_NOT_SAVED` | RVC118 | django | CHECK | выключено | да |  | Функция меняет атрибут модели и не сохраняет её (или сохраняет только часть полей) |
| `STATUS_BEFORE_EFFECT` | RVC119 | django | CHECK | включено | да |  | Статус сохранён до внешнего действия (HTTP-запрос, отправка), которое он описывает |
| `SWALLOWED_ERROR` | RVC120 | python | CHECK | 2 из 6 видов | да |  | suppress(Exception) или широкий except, который только пишет в лог и идёт дальше |
| `TASK_BEFORE_COMMIT` | RVC121 | django | BLOCKING | выключено | да |  | Celery-задача запускается внутри transaction.atomic, не через on_commit |
| `TASK_CONTRACT` | RVC122 | python | CHECK | включено | да |  | Вызов задачи не совпадает с задачей: порядок аргументов, нет ключей словаря, метка вместо кода |
| `TEST_SKIPPED` | RVC123 | tests | CHECK | 2 из 5 видов | да |  | Тест пропущен (skip, xfail, .skip, .only) или хук pytest пропускает тесты |
| `THREAD_LIFECYCLE` | RVC124 | python | CHECK | выключено | да |  | Поток стартует при импорте/ready() или в обработчике запроса; futures никто не читает |
| `TOKEN_IN_STORAGE` | RVC125 | js/ts | CHECK | включено | только до CHECK |  | token, password или secret кладётся в localStorage/sessionStorage |
| `UNBOUNDED_RETRY` | RVC126 | python | CHECK | выключено | да |  | Повтор без предела: max_retries=None, цикл повторов без лимита, функция вызывает себя из except |
| `UNINDEXED_FILTER` | RVC127 | django | CHECK | выключено | да |  | filter/order_by/exclude по полю модели без db_index |
| `UNPAGINATED_LIST` | RVC130 | drf | CHECK | 1 из 4 видов | да |  | Новый DRF list-view без pagination_class и без DEFAULT_PAGINATION_CLASS |
| `UNUSED_NEW_CODE` | RVC131 | python | CHECK | 14 из 21 видов | да |  | Новая функция, класс, задача, метод или компонент, имя которых нигде больше не встречается |
| `USE_EXISTING_CONSTANT` | RVC132 | python | CHECK | 4 из 9 видов | да | ruff PLR2004, wemake WPS432 | Литерал, у которого в проекте есть имя: место объявлено с этой константой, получает её в другом коде или называется как её набор |
| `VALIDATOR_CHECKS_NOTHING` | RVC133 | django | CHECK | выключено | да |  | Валидатор или хук clean_*/validate_*, который никогда не бросает ValidationError |
| `WRAPPER_CLASS` | RVC134 | python | CHECK | выключено | да |  | Новый класс без базы, единственный публичный метод которого только возвращает один вызов |
| `WRAPPER_FUNCTION` | RVC135 | python | CHECK | 2 из 4 видов | да |  | Новая функция только вызывает другую функцию проекта с теми же аргументами |
| `WRITABLE_OWNER` | RVC136 | drf | CHECK | включено | только до CHECK |  | ModelSerializer/ModelForm даёт клиенту записать owner/user (поле не read-only) |
| `XSS` | RVC137 | templates | CHECK | включено | только до CHECK |  | \|safe, autoescape off, dangerouslySetInnerHTML, запись в innerHTML/outerHTML |
| `UNKNOWN_MEMBER` | RVC128 | django | CHECK | 9 из 23 видов | да |  | Поле, метод или ключ назван текстом, а в классе такого имени нет |
| `ANSIBLE` | RVC006 | ansible | CHECK | 2 из 3 видов | да |  | Роль называет файл, обработчик или переменную, которых в репозитории нет |
| `CI_PIPELINE` | RVC020 | ci | CHECK | 9 из 15 видов | да |  | Задание CI, Makefile или скрипт пакета называет то, чего нет, или читает всегда пустое значение |
| `COMPOSE` | RVC021 | docker | CHECK | 6 из 13 видов | да |  | Compose-файл называет сервис, хост, файл или порт, которых нет |
| `DEPS` | RVC029 | deps | CHECK | выключено | да |  | Версии среды и пакетов, которые не подходят друг другу или больше не получают исправлений |
| `DOCKERFILE` | RVC030 | docker | CHECK | 7 из 16 видов | да |  | Dockerfile не подходит к репозиторию: нет пути, стадии или аргумента, слой собирается заново каждый раз |
| `SHELL` | RVC104 | shell | CHECK | 1 из 6 видов | да |  | Скрипт, сбой которого никто не видит, или который называет файл, которого в репозитории нет |
| `UNNAMED_VALUE` | RVC129 | python | CHECK | 1 из 5 видов | да | wemake WPS226 (one module), ruff PLR2004 (numbers) | Текст или список текстов, написанный в нескольких файлах для одного и того же, без имени в проекте |
| `ROUTE_MISMATCH` | RVC099 | django | CHECK | 1 из 6 видов | да |  | Имя маршрута, аргумент, метод, адрес или действие viewset, которому не отвечает ни один маршрут |
| `FRAMEWORK_IGNORES` | RVC145 | python | CHECK | 5 из 9 видов | да |  | Код написан для фреймворка, но фреймворк этой версии его не читает и не вызывает |
| `TEST_PROVES_NOTHING` | RVC146 | tests | CHECK | 5 из 12 видов | да |  | Проверка в тесте, которая проходит при любом поведении программы |
| `CONTRACT_BROKEN` | RVC147 | python | CHECK | 3 из 6 видов | да |  | Фреймворк или сам Python вызывает этот код не так, как он написан |
| `UTC_DAY` | RVC148 | django | CHECK | выключено | да |  | timezone.now().date() в проекте, где TIME_ZONE не UTC: день по UTC вместо дня людей |
| `SAME_PATH_ROWS` | RVC161 | tests | CHECK | выключено | да |  | Строки parametrize проходят те же ветви со значениями того же вида и ловят те же ошибки |
| `CHANGE_NOT_CAUGHT` | RVC162 | tests | CHECK | включено | да |  | Изменённый код тесты выполняют, но внесённую в него ошибку ни один не замечает |
| `CHANGE_NOT_RUN` | RVC163 | tests | CHECK | включено | да |  | Изменённые строки функции, которые не выполняет ни один тест |

## Виды

`<CODE>` в `noqa` и в настройках означает все виды правила, `<CODE>/<kind>` означает один.

| Вид | Уровень | Состояние | Что находит |
|---|---|---|---|
| `AGGREGATE_IN_PYTHON/sum-over-rows` | CHECK | выключено | sum/max/min/len/Counter/mean по строкам queryset в Python |
| `AGGREGATE_IN_PYTHON/any-over-rows` | CHECK | включено | any()/all() по строкам queryset в Python |
| `AGGREGATE_IN_PYTHON/loop-accumulator` | CHECK | включено | цикл по строкам queryset, накапливающий значение (total += row.x) |
| `AGGREGATE_IN_PYTHON/rows-of-one-object` | CHECK | выключено | строки одного объекта загружаются только ради суммы или счётчика |
| `AGGREGATE_IN_PYTHON/one-condition-open` | CHECK | выключено | строки загружаются только ради суммы или счётчика, но в другом месте проекта те же строки загружаются |
| `AGGREGATE_IN_PYTHON/source-not-proven` | CHECK | выключено | та же форма, но не доказано, что строки растут с таблицей: параметр, дети одного объекта, фильтр по одному родителю или пользователю, payload запроса, очередь while, внутренний цикл |
| `AGGREGATE_IN_PYTHON/aggregate-over-long-table` | CHECK | выключено | сумма, максимум или число считаются в Python по строкам таблицы, которую наполняют посетители |
| `ALLOW_ANY/decorator-allow-any` | CHECK | выключено | @permission_classes([AllowAny]) на функции-представлении |
| `ALLOW_ANY/class-allow-any` | CHECK | выключено | permission_classes = [AllowAny] у класса представления |
| `ALLOW_ANY/empty-permission-classes` | CHECK | выключено | permission_classes = [] у класса представления |
| `ALLOW_ANY/no-default-permission` | CHECK | выключено | классы DRF без permission_classes в проекте, где в настройках нет DEFAULT_PERMISSION_CLASSES: входит любой без логина; одна находка на проект, с классами, которые пишут или показывают данные о людях |
| `ALL_FIELDS/model-serializer-all` | CHECK | выключено | ModelSerializer, принимающий данные, с Meta.fields = "__all__" |
| `ALREADY_CHECKED/decided-before-the-function` | CHECK | включено | Условие решают до функции декоратор, dispatch(), примесь, класс прав или вызванная проверка |
| `ALREADY_CHECKED/decided-by-the-callers` | CHECK | выключено | Все вызывающие уже спросили то же самое или всегда передают такое значение |
| `ALREADY_CHECKED/every-caller-asks-it` | CHECK | включено | Внутренняя функция файла (_имя) спрашивает то, что каждый вызывающий уже проверил перед вызовом, и выходит: эти строки не выполняются |
| `ALREADY_CHECKED/no-caller-takes-it` | CHECK | включено | Строки закрытой функции (имя с подчёркиванием), до которых не доводит ни один вызов: у условия всегда один ответ из-за того, что передают или уже проверили вызывающие |
| `ALREADY_CHECKED/caller-decides-it-hint` | CHECK | выключено | То же в открытой функции или в последней ветке выбора между словами |
| `ALREADY_CHECKED/callee-never-gives-it` | CHECK | включено | Строки, которые никогда не выполняются: вызванная функция не возвращает значение, которого они ждут (бросает ошибку или всегда возвращает объект) |
| `ALREADY_CHECKED/one-value-parameter` | CHECK | включено | Строки, которые никогда не выполняются: все вызывающие передают в параметр одно и то же значение |
| `ALREADY_CHECKED/decided-on-the-way` | CHECK | выключено | Строки, которые никогда не выполняются: условие уже решил более ранний вызов или он вместе с декораторами и вызывающими |
| `ALREADY_CHECKED/decided-by-the-field` | CHECK | включено | Значение уже проверено полем сериализатора или формы |
| `ALREADY_CHECKED/decided-in-the-function` | CHECK | включено | Условие решено строкой выше в этой же функции на всех путях |
| `ALREADY_CHECKED/asked-by-called-function` | CHECK | включено | Вызываемая функция начинается с того же вопроса и сразу возвращается |
| `ALREADY_CHECKED/two-ifs-in-row` | CHECK | включено | Два if с одним условием подряд |
| `ALREADY_CHECKED/loop-in-an-if` | CHECK | включено | if вокруг цикла по той же коллекции, которая не бывает None |
| `ALREADY_CHECKED/same-default` | CHECK | включено | Условие спрашивает о ключе, хотя get() и так вернёт то же значение по умолчанию |
| `ALREADY_CHECKED/default-never-used` | CHECK | включено | Значение по умолчанию для настройки, ключа или поля, которые есть всегда |
| `ALREADY_CHECKED/asked-by-the-guard` | CHECK | выключено | Представление спрашивает то, что уже решил его класс прав или миксин входа |
| `ALREADY_CHECKED/asked-by-the-caller` | CHECK | выключено | Функция снова спрашивает то, что её единственный вызывающий спросил перед вызовом |
| `ALREADY_CHECKED/asked-twice-hint` | CHECK | выключено | Тот же вопрос о доступе задаёт и вызывающий, или путь между ними прочитан не полностью |
| `ALREADY_HANDLED/same-handler-outside` | CHECK | включено | Ошибку так же обрабатывает декоратор, вызывающий или внешний try |
| `ALREADY_HANDLED/error-never-raised` | CHECK | включено | except Model.DoesNotExist вокруг вызовов, которые не ищут одну строку |
| `ALREADY_HANDLED/no-raise-reaches-it` | CHECK | включено | Обработчик ошибки проекта, которую ничто под try не бросает: его ответ никогда не отдаётся |
| `ALREADY_HANDLED/same-handler-hint` | CHECK | выключено | Внешний обработчик делает почти то же самое (меньше пишет в журнал) |
| `ANSIBLE_GATHER_FACTS/play-without-facts` | CHECK | включено | Play с hosts: без gather_facts, задачи которого не используют факты |
| `ANSIBLE_LEGACY_MODULE/win-domain-module` | BLOCKING | включено | win_domain, win_domain_user, _group, _computer, _membership, _controller (короткое имя или FQCN) |
| `ANSIBLE_NO_CERT_CHECK/validate-certs-off` | BLOCKING | включено | validate_certs: no/false/0/off у модуля или module_defaults (блок, flow или key=value) |
| `ANSIBLE_NO_CERT_CHECK/cert-validation-ignore` | BLOCKING | включено | ansible_winrm_server_cert_validation / ansible_psrp_cert_validation / cert_validation: ignore |
| `ANSIBLE_PLAIN_SECRET/task-argument` | BLOCKING | включено | Литеральный пароль в аргументе модуля задачи (блок или key=value) |
| `ANSIBLE_PLAIN_SECRET/variable-value` | BLOCKING | включено | Литеральный пароль в значении переменной (vars:, set_fact, файлы переменных, defaults, список пользователей) |
| `ANSIBLE_REBOOT_ALWAYS/reboot-without-when` | CHECK | включено | reboot или win_reboot (короткое имя или FQCN) без when: |
| `ANSIBLE_SECRET_NO_LOG/secret-argument` | BLOCKING | включено | Секретный аргумент модуля, который пишет свои аргументы в лог (shell, command, uri, debug, copy, template...) |
| `ANSIBLE_SECRET_NO_LOG/secret-fact` | BLOCKING | включено | set_fact переменной пароля/секрета/токена без no_log |
| `ANSIBLE_SHELL_IN_LOOP/command-per-item` | CHECK | включено | Модуль команд Windows выполняется на каждый элемент цикла |
| `ANSIBLE_UNPINNED_COLLECTION/galaxy-no-version` | BLOCKING | включено | Коллекция из Galaxy (name или просто a.b) без version: |
| `ANSIBLE_UNPINNED_COLLECTION/git-no-version` | BLOCKING | включено | Коллекция из git (type: git, git+ или .git URL) без version: |
| `ASSERT_SWALLOWED/assertion-error-caught` | CHECK | включено | except AssertionError вокруг assert, а обработчик только pass, лог или skip |
| `ASSERT_SWALLOWED/broad-except` | CHECK | выключено | голый except, except Exception или BaseException вокруг assert или pytest.fail, а обработчик только pass, лог или skip |
| `ASYNC_MISUSE/coroutine-not-awaited` | CHECK | включено | async-функция этого файла (функция модуля, вложенная, метод класса или его базы) вызвана без await |
| `ASYNC_MISUSE/gather-drops-results` | CHECK | выключено | asyncio.gather без return_exceptions, а результаты сохраняются после |
| `ASYNC_MISUSE/async-to-sync-loop` | CHECK | выключено | async_to_sync(f)(...) на каждой итерации цикла |
| `BLOCKING_IN_ASYNC/sync-orm-call` | CHECK | включено | синхронный вызов ORM (Model.objects.get/count/..., row.save() загруженной строки) внутри async def без await и передачи в поток |
| `BLOCKING_IN_ASYNC/cpu-heavy-hash` | BLOCKING | выключено | тяжёлый хеш (make_password, pbkdf2_hmac, bcrypt) внутри async def в потоке цикла событий |
| `CHANGED_RETURN/callers-use-old-value` | CHECK | включено | функция теперь возвращает другой вид значения, а неизменённые вызывающие используют старый (len, индекс, ключ) |
| `CHANGED_RETURN/return-kind-changed` | CHECK | выключено | вид возвращаемого значения (аннотация или значение) изменился, а использование у вызывающего не проследить |
| `CONTEXT_MANAGER/close-outside-finally` | CHECK | выключено | x = open/connect/urlopen/NamedTemporaryFile/ZipFile/Popen(...) без with, закрыт позже вне finally |
| `CONTEXT_MANAGER/cleanup-after-yield` | CHECK | выключено | @contextmanager/@asynccontextmanager, где код после yield что-то отменяет (close, remove, release, возврат значения) вне finally |
| `CONTEXT_MANAGER/exit-returns-true` | CHECK | выключено | __exit__/__aexit__ возвращает True: все исключения блока with проглатываются |
| `CONTEXT_MANAGER/lazy-reader-returned` | CHECK | выключено | ленивый читатель (csv.reader, iter, map, генератор) ресурса with возвращается изнутри with |
| `COUNT_FOR_EXISTS/count-compared` | CHECK | выключено | .count() сравнивается с 0 или 1 для проверки наличия |
| `COUNT_FOR_EXISTS/count-as-truth` | CHECK | выключено | .count() проверяется только на истинность: if rows.count(), not rows.count(), bool(rows.count()) |
| `COUNT_FOR_EXISTS/count-in-variable` | CHECK | выключено | число лежит в переменной, а функция спрашивает только, ноль ли это |
| `COUNT_FOR_EXISTS/rows-of-one-object` | CHECK | выключено | подсчёт строк одного объекта один раз за запрос, когда спрашивают только, есть ли они |
| `COUNT_FOR_EXISTS/source-not-proven` | CHECK | выключено | тот же вопрос, но не видно, сколько строк подойдёт |
| `CSRF_EXEMPT/exempt-view` | CHECK | выключено | @csrf_exempt на view, читающем сессию из cookie |
| `DEAD_CHECK/never` | CHECK | включено | значения, которые доходят до условия, дают один ответ, или его части исключают друг друга |
| `DEAD_CHECK/never-unless-call` | CHECK | выключено | то же, но между записью и условием стоят вызовы функций, которым объект не передан, или вызовы чтения: в находке сказано, что один из них мог бы изменить значение |
| `DEAD_CHECK/filtered` | CHECK | выключено | сравнение со значением, которое более ранняя проверка по списку не пропускает |
| `DEBUG_ON/served-settings` | CHECK | включено | DEBUG = True в настройках, с которыми запускается сервер проекта (Dockerfile, compose, wsgi.py) |
| `DEBUG_ON/only-settings` | CHECK | включено | DEBUG = True в единственных настройках проекта: этот модуль называют manage.py и wsgi.py (или asgi.py), больше нигде DEBUG не задан, а сервер в репозитории не запускается |
| `DEBUG_ON/settings-literal` | CHECK | выключено | DEBUG = True в модуле настроек, в репозитории ничто не запускает сервер, и у проекта есть другие настройки или программы |
| `DRF_N_PLUS_ONE/view-queryset` | CHECK | включено | queryset представления не загружает связи, которые читает его сериализатор |
| `DRF_N_PLUS_ONE/view-queryset-hint` | CHECK | включено | то же, предположение: один шаг не доказан (сообщение называет его: отдаётся ли список, какой сериализатор, читает ли он связь у каждой строки, что загружено) |
| `DRF_N_PLUS_ONE/serializer-changed` | CHECK | включено | изменённое поле сериализатора читает связь, которую его представления не загружают |
| `DRF_N_PLUS_ONE/serializer-changed-hint` | CHECK | включено | то же, предположение: один шаг не доказан (сообщение называет его) |
| `DRF_N_PLUS_ONE/serializer-call` | CHECK | включено | XSerializer(rows, many=True) по строкам без загрузки читаемых связей |
| `DRF_N_PLUS_ONE/serializer-call-hint` | CHECK | включено | то же, предположение: один шаг не доказан (сообщение называет его) |
| `DRF_N_PLUS_ONE/list-not-proven` | CHECK | выключено | те же связи, но не видно, что представление отвечает списком строк |
| `DUPLICATE_BLOCK/existing-helper` | CHECK | включено | Строки функции делают работу функции, которая уже есть в проекте: её можно вызвать |
| `DUPLICATE_BLOCK/block-copy` | CHECK | включено | Одни и те же строки стоят внутри двух функций с разной работой |
| `DUPLICATE_BLOCK/twice-in-function` | CHECK | включено | Одни и те же строки стоят дважды в одной функции, отличаются только имена переменных и несколько значений |
| `DUPLICATE_CLASS/class-copy` | CHECK | включено | Большая часть методов и полей класса — как в другом классе |
| `DUPLICATE_CONSTANT/same-file` | CHECK | выключено | константа модуля, заново присвоенная с тем же именем и значением в том же модуле |
| `DUPLICATE_CONSTANT/same-name` | CHECK | включено | константа с тем же именем и значением в двух модулях одной папки: число, которое случайно не повторяют, или текст модулей, один из которых уже импортирует другой |
| `DUPLICATE_CONSTANT/same-folder` | CHECK | выключено | новая константа модуля с тем же значением и смыслом, что у константы модуля той же папки |
| `DUPLICATE_CONSTANT/one-fact` | CHECK | выключено | Новая константа сообщает тот же факт, что константа другого модуля программы: один предмет в обоих именах и одно значение |
| `DUPLICATE_CONSTANT/same-script-values` | CHECK | выключено | JavaScript и TypeScript: enum, объект, union или массив с теми же тремя и более текстами, что у другого, и это один и тот же список |
| `DUPLICATE_FUNCTION/function-copy` | CHECK | включено | Функция — тот же код, что другая, кроме нескольких мест |
| `DUPLICATE_FUNCTION/method-copy` | CHECK | включено | Метод — тот же код, что метод другого класса |
| `DUPLICATE_FUNCTION/module-copy` | CHECK | включено | Три и больше функций файла скопированы из одного другого файла: модуль скопирован |
| `DUPLICATE_FUNCTION/override` | CHECK | включено | Метод повторяет метод базового класса, который переопределяет |
| `DUPLICATE_FUNCTION/override-hint` | CHECK | включено | То же, но объединять почти нечего: одна инструкция или две короткие (до трёх строк каждая) в более длинном методе, целый метод из одной такой короткой инструкции, конструктор, который только сохраняет аргументы, при проверке всего проекта — класс или метод, которым никто не пользуется. Одна строка на папку верхнего уровня или на ветку называет каждое место с причиной |
| `DUPLICATE_FUNCTION/separate-packages` | CHECK | выключено | Один и тот же код в двух деревьях, которые разворачиваются отдельно: общего модуля для них нет |
| `DUPLICATE_FUNCTION/whole-copy` | CHECK | включено | Функция слово в слово повторяет другую, кроме имён переменных, и экономит от 24 узлов, но короче меры точных копий (три одинаковые инструкции на 35 узлов) |
| `DUPLICATE_FUNCTION/short-copy` | CHECK | включено | Маленькая функция или метод (до 10 строк) целиком повторяет другую: текст равен с точностью до имён переменных, каждое имя в нём значит на обеих сторонах одно и то же, и работы в ней хватает на общую функцию: не меньше четырёх инструкций, которые что-то делают, или одно длинное выражение. Если функции одного файла повторяют три и больше функций другого, это одна находка |
| `DUPLICATE_FUNCTION/short-copy-hint` | CHECK | включено | То же, но работы мало: от одной до трёх инструкций. Повтор есть, но общая функция, импорт и вызов часто читаются не легче |
| `DUPLICATE_FUNCTION/possible-copy` | CHECK | включено | Те же инструкции подряд, что в другом коде (функция, её часть, класс, модуль), но по одному коду не доказано, что их надо объединять: находка говорит, что осталось решить |
| `DUPLICATE_FUNCTION/likely-copy` | CHECK | включено | Функция, её часть или класс делает ту же работу, что другой код, если не считать формы записи, или с отличиями в нескольких местах |
| `DUPLICATE_FUNCTION/proven-script-copy` | CHECK | включено | Функция, компонент или хук JavaScript/TypeScript (или их часть) написаны дважды, и по самому коду видно, что хватит одного |
| `DUPLICATE_FUNCTION/script-copy` | CHECK | включено | Функция, компонент или хук JavaScript/TypeScript (или их часть) написаны дважды, но по одному коду не доказано, что их надо объединять: находка говорит, что осталось решить |
| `DUPLICATE_FUNCTION/likely-script-copy` | CHECK | выключено | Функция, компонент или хук JavaScript/TypeScript (или их часть) делает ту же работу, что другой код, с отличиями в нескольких местах |
| `DUPLICATE_FUNCTION/short-script-copy` | CHECK | выключено | Короткая функция JavaScript/TypeScript, которая уже есть в другом модуле под тем же именем и с тем же кодом или дважды записана внутри функций одного файла |
| `DUPLICATE_FUNCTION/same-script-type` | CHECK | выключено | Интерфейс или тип TypeScript с теми же полями, что у другого, в любом порядке |
| `DUPLICATE_TEST/test-repeat` | CHECK | включено | тест с теми же вызовами и теми же проверками с теми же значениями, что у другого теста |
| `DUPLICATE_TEST/test-helper` | CHECK | включено | помощник или фикстура тестов с тем же кодом, что у другого |
| `ENDPOINT_TESTS/no-denial-test` | CHECK | включено | новые эндпоинты к объекту пользователя, и нет теста, где другой пользователь получает 403 или 404 |
| `ENDPOINT_TESTS/no-query-count-test` | CHECK | выключено | новые эндпоинты-списки, и нет теста числа запросов |
| `ENDPOINT_TESTS/refusal-not-found` | примечание | включено | новые эндпоинты, для которых тест отказа не распознан, но файл тестов о них говорит об отказе или о втором пользователе, строка не названа по id или эти строки показывают всем |
| `ERROR_LOST_CAUSE/from-none` | CHECK | выключено | raise NewError(...) from None в except подробной ошибки, без лога |
| `ERROR_LOST_CAUSE/error-dict-ignored` | CHECK | выключено | функция возвращает {'error': ...} вместо исключения, а вызывающие отбрасывают результат |
| `EVENT_ORDER/state-from-event` | CHECK | выключено | задача, вебхук или потребитель пишет состояние из события, не сравнивая с сохранённым |
| `EXTERNAL_IN_TRANSACTION/http-call` | CHECK | выключено | HTTP-запрос (requests/httpx, HTTP-сессия или клиент, функция проекта, которая его делает) внутри transaction.atomic |
| `EXTERNAL_IN_TRANSACTION/mail` | CHECK | выключено | письмо (send_mail Django, mail.send_mail, connection.send_messages, self.send_mail) внутри transaction.atomic |
| `EXTERNAL_IN_TRANSACTION/queued-task` | CHECK | включено | функция проекта, которая ставит задачу Celery, вызвана внутри transaction.atomic |
| `EXTERNAL_IN_TRANSACTION/cache-write` | CHECK | включено | запись в кэш/redis (set, hset, incr, ...) внутри transaction.atomic не последней строкой |
| `EXTERNAL_IN_TRANSACTION/lock-whole-table` | CHECK | включено | select_for_update().all()/iterator() без фильтра внутри транзакции |
| `EXTERNAL_IN_TRANSACTION/effect-before-rollback` | CHECK | выключено | вызов, который меняет что-то в другом сервисе, или письмо уходит внутри открытой транзакции, а после него в той же транзакции ещё пишут строки |
| `EXTERNAL_IN_TRANSACTION/lock-held-while-waiting` | CHECK | выключено | запрос блокирует строки через select_for_update() и ждёт ответа другого сервиса до конца транзакции |
| `HTTP_IN_LOOP/request-per-item` | CHECK | выключено | вызов requests/httpx на каждый элемент цикла по строкам или коллекции |
| `HTTP_WITHOUT_TIMEOUT/urlopen-unattended` | CHECK | включено | urlopen() без timeout в запросе, задаче очереди, потоке или бесконечном цикле |
| `HTTP_WITHOUT_TIMEOUT/urlopen-call` | CHECK | включено | urlopen() без timeout: запроса, задачи или цикла вокруг не видно |
| `HTTP_WITHOUT_TIMEOUT/stdlib-unattended` | CHECK | включено | сетевой клиент стандартной библиотеки без timeout в запросе, задаче очереди, потоке или бесконечном цикле |
| `HTTP_WITHOUT_TIMEOUT/stdlib-client` | CHECK | включено | сетевой клиент стандартной библиотеки без timeout (smtplib, ftplib, imaplib, http.client, socket): запроса, задачи или цикла вокруг не видно |
| `HTTP_WITHOUT_TIMEOUT/session-call` | BLOCKING | включено | вызов requests.Session без timeout |
| `HTTP_WITHOUT_TIMEOUT/silenced-call` | CHECK | включено | вызов requests без timeout, у которого noqa: S113 стоит без причины (CHECK) |
| `PROJECT_RULE/project-check` | BLOCKING | включено | изменённая строка файла из files подходит под added, и в файле нет совпадения unless |
| `ARGUMENT_LOST/forgotten` | CHECK | включено | значение по умолчанию говорит, что будет без параметра (False, 10, 'upload'), вызывающий просит другое, а тело параметр не читает. Два и больше в папке верхнего уровня или в ветке стоят одной строкой, которая называет каждое место |
| `ARGUMENT_LOST/forgotten-hint` | CHECK | включено | значение по умолчанию None или пустое, либо его нет, но описание говорит, что делает параметр, либо вызывающие только передают дальше параметр, который никто не заполняет; вызывающий передаёт значение, а тело его не читает. Одна строка на папку верхнего уровня или на ветку называет каждое место |
| `ARGUMENT_LOST/left-over` | CHECK | выключено | обязательный параметр, который телу не нужен |
| `ENV_VARIABLE/needed-not-set` | CHECK | выключено | чтение без значения по умолчанию, которое останавливает программу или портит текст, а имени нет нигде |
| `ENV_VARIABLE/read-not-told` | CHECK | выключено | чтение, которое продолжает с None, хотя такая же переменная того же файла описана |
| `ENV_VARIABLE/renamed-one-side` | CHECK | выключено | ветка переименовала переменную в программе или в файлах развёртывания и оставила другую сторону |
| `ENV_VARIABLE/two-defaults` | CHECK | выключено | две части одной программы читают одну переменную с разными значениями по умолчанию |
| `ENV_VARIABLE/never-read` | CHECK | включено | Поле класса настроек, которое не читает никакой код |
| `LEFT_BEHIND/lost-its-last-use` | CHECK | включено | Функция, метод, класс, константа, значение self.name, шаблон или статический файл, последнее использование которых убрала ветка, вместе с тем, что нужно было только им; класс ошибки, которую больше ничто не вызывает |
| `LEFT_BEHIND/only-tests-use-it` | CHECK | выключено | Ветка убрала последнее использование в программе, остались только тесты |
| `LEFT_BEHIND/closed-by-a-constant` | CHECK | включено | Условие на локальное имя, у которого на всех путях одно постоянное значение |
| `LEFT_BEHIND/filled-never-read` | CHECK | включено | Локальный список, который только наполняют, или счётчик, который только увеличивают |
| `LEN_OF_QUERYSET/len-of-query` | CHECK | выключено | len() от Model.objects... или переменной queryset |
| `LEN_OF_QUERYSET/len-of-relation` | CHECK | выключено | len() от row.relation.all() |
| `LEN_OF_QUERYSET/one-condition-open` | CHECK | выключено | len() загружает строки одного объекта, но в другом месте проекта те же строки загружаются |
| `LEN_OF_QUERYSET/source-not-proven` | CHECK | выключено | та же форма, но не доказано, что строки растут с таблицей: параметр, дети одного объекта, фильтр по одному родителю или пользователю, payload запроса, очередь while, внутренний цикл |
| `LOG_REQUEST_DATA/request-payload` | CHECK | включено | лог получает данные запроса целиком (request.data, POST, body, headers, validated_data), и по коду проекта в них есть секрет или данные о человеке |
| `LOG_REQUEST_DATA/unknown-body` | CHECK | выключено | лог получает тело запроса целиком, а что в нём, по коду проекта не видно (вебхук) |
| `LOG_REQUEST_DATA/secret-value` | CHECK | включено | лог получает токен, пароль или ключ |
| `LOG_REQUEST_DATA/token-response` | CHECK | включено | лог получает тело ответа на запрос токена |
| `LOG_REQUEST_DATA/whole-object` | CHECK | включено | лог получает все поля объекта пользователя (vars(user), user.__dict__) |
| `MASS_ASSIGNMENT/request-data-kwargs` | CHECK | включено | **request.data (или initial_data) передан в запись модели |
| `MASS_ASSIGNMENT/setattr-every-field` | CHECK | включено | setattr(obj, key, value) для каждого ключа клиента |
| `MIGRATION_INCOMPATIBLE/remove-column` | CHECK | выключено | RemoveField: работающий код ещё читает колонку |
| `MIGRATION_INCOMPATIBLE/rename-column` | CHECK | выключено | RenameField: работающий код ещё использует старое имя колонки |
| `MIGRATION_INCOMPATIBLE/drop-table` | CHECK | выключено | DeleteModel: работающий код ещё обращается к таблице |
| `MIGRATION_INCOMPATIBLE/rename-table` | CHECK | выключено | RenameModel или AlterModelTable: работающий код ещё использует старое имя таблицы |
| `MIGRATION_NOT_NULL/field-no-default` | CHECK | выключено | AddField не-null колонки значения без default, db_default и blank-текста |
| `MIGRATION_NOT_NULL/foreign-key-no-default` | CHECK | выключено | AddField не-null ForeignKey или OneToOneField без default |
| `MIGRATION_NO_REVERSE/run-python-no-reverse` | CHECK | выключено | RunPython без reverse_code |
| `MIGRATION_NO_REVERSE/run-sql-no-reverse` | CHECK | выключено | RunSQL без reverse_sql |
| `MOCK_RECURSION/side-effect-calls-target` | CHECK | включено | функция или lambda в side_effect у patch / patch.object вызывает подменённое имя через его модуль |
| `NON_IDEMPOTENT_HANDLER/repeated-effect` | CHECK | выключено | вебхук, повторяемая задача или потребитель потока добавляет строку, прибавляет число или шлёт письмо без защиты от повтора |
| `NON_IDEMPOTENT_HANDLER/key-saved-after-work` | CHECK | включено | ключ идемпотентности читается cache.get и пишется cache.set только после работы |
| `NON_IDEMPOTENT_HANDLER/repeated-by-retry` | CHECK | выключено | задача с autoretry_for или self.retry() отправляет письмо, зовёт сервис или пишет строку, а потом вызов, который может упасть, запускает всё заново; или шлёт в цикле, и ошибка на позднем элементе повторяет ранние |
| `NO_CSRF_TOKEN/post-form` | CHECK | включено | <form method="post"> в шаблоне без {% csrf_token %} |
| `NO_TRANSACTION/change-then-write` | CHECK | выключено | число объекта меняется в Python и сохраняется, а после пишется другая строка, без atomic и блокировки |
| `NO_TRANSACTION/lost-update` | CHECK | выключено | строка прочитана get/get_object_or_404, число изменено в Python и сохранено без блокировки строки, и по этому числу проект что-то решает |
| `NO_TRANSACTION/lost-update-hint` | CHECK | выключено | такое же изменение числа, но ни одна строка не доказывает, что потерянный шаг вредит |
| `NO_TRANSACTION/check-then-create` | CHECK | выключено | if Model.objects.filter(...).exists(): return; потом Model.objects.create(...) |
| `NO_TRANSACTION/dependent-writes` | CHECK | включено | задача Celery делает get_or_create строки и пишет другую строку с ней, без transaction.atomic |
| `NO_TRANSACTION/check-then-add` | CHECK | выключено | SQLAlchemy/SQLModel: строку читают по условию, при пустом результате добавляют новую той же модели и делают commit |
| `NO_TRANSACTION/claimed-twice` | CHECK | включено | состояние строки спрашивают и меняют в одной функции без блокировки, а между этим делают то, что второй запрос повторит: новую строку, число другой строки |
| `NO_TRANSACTION/limit-passed` | CHECK | включено | строки считают и сравнивают с пределом, или спрашивают, свободен ли промежуток времени, а потом пишут строку без блокировки |
| `NO_TRANSACTION/second-row-breaks-question` | CHECK | включено | SQLAlchemy/SQLModel: строку спрашивают через scalar_one_or_none() или one_or_none(), при None добавляют новую, а уникального правила на эти колонки нет: после двух одновременных запросов падает сам вопрос |
| `NO_TRANSACTION/second-row-breaks-get` | CHECK | включено | get_or_create() или проверка и create() по полям без уникальности, а get() читает по ним одну строку: два запроса пишут две строки, и get() с тех пор падает |
| `NO_TRANSACTION/balance-race` | CHECK | включено | сумму денег или число, по которому проект отказывает, меняют в Python и сохраняют без блокировки: у строки, которую функция получила, которую нашла форма или сериализатор или которую прочитали через сессию SQLAlchemy |
| `N_PLUS_ONE/admin-list` | CHECK | включено | колонка списка в админке Django делает запрос на каждую строку страницы |
| `N_PLUS_ONE/api-list` | CHECK | выключено | поле сериализатора списка — свойство или метод модели либо путь через связи, и на каждую строку уходит запрос |
| `N_PLUS_ONE/deferred-field` | CHECK | включено | поле, исключённое .only()/.defer(), читается в цикле по строкам |
| `N_PLUS_ONE/relation-of-every-row` | CHECK | выключено | связь читается на каждом шаге цикла по строкам таблицы, и ни один запрос её не загружает: доказан каждый шаг |
| `N_PLUS_ONE/relation-in-template` | CHECK | выключено | шаблон Django читает связь у каждой строки списка, представление её не загружает, строк может стать много |
| `N_PLUS_ONE/relation-not-selected` | CHECK | выключено | внешний ключ строки цикла без select_related |
| `N_PLUS_ONE/relation-not-prefetched` | CHECK | выключено | обратная связь или M2M строки цикла без prefetch_related |
| `N_PLUS_ONE/rows-of-one-object` | CHECK | выключено | связь строки читается в цикле по строкам одного объекта (order.lines.all(), фильтр по одному родителю) |
| `N_PLUS_ONE/one-condition-open` | CHECK | выключено | связь строки читается в цикле, сам цикл её не загружает, но в другом месте проекта она загружается |
| `N_PLUS_ONE/source-not-proven` | CHECK | выключено | та же форма, но не доказано, что строки растут с таблицей: параметр, дети одного объекта, фильтр по одному родителю или пользователю, payload запроса, очередь while, внутренний цикл |
| `N_PLUS_ONE/relation-over-long-list` | CHECK | включено | связь, которую ни один запрос не загружает, читается в цикле по таблице, которую наполняют посетители, или по тому, что к объекту добавили многие люди (голоса, участники, ответы темы), в коде запроса, задачи, сигнала или админки |
| `N_PLUS_ONE/relation-over-crowd` | CHECK | выключено | связь, которую queryset не загружает, читается у каждой строки, добавленной к объекту многими людьми: голоса, участники |
| `OBJECT_NOT_FILTERED/view-get-by-id` | примечание | включено | представление читает объект модели пользователя только по id из запроса |
| `OBJECT_NOT_FILTERED/lookup-without-owner` | примечание | включено | функция от имени пользователя ищет объект по внешнему id без владельца |
| `OBJECT_NOT_FILTERED/parent-not-checked` | примечание | включено | объект или строки берутся по внешнему id родителя без проверки владельца родителя |
| `OBJECT_NOT_FILTERED/related-field-any-row` | CHECK | включено | поле-связь сериализатора принимает id любой строки модели пользователя |
| `OBJECT_NOT_FILTERED/meta-relation-any-row` | CHECK | включено | связь в Meta.fields у ModelSerializer принимает id любой строки таблицы, которую проект держит по пользователям |
| `OBJECT_NOT_FILTERED/form-choice-any-row` | CHECK | включено | ModelChoiceField(queryset=Folder.objects.all()) или связь в ModelForm показывает и принимает любую строку таблицы, которую проект держит по пользователям; форма поиска (request.GET) показывает их в списке |
| `OBJECT_NOT_FILTERED/written-id-any-row` | CHECK | включено | id из тела запроса записан во внешний ключ без чтения строки для текущего пользователя |
| `OBJECT_NOT_FILTERED/generic-view-any-row` | примечание | включено | базовое представление читает по id клиента строки таблицы, которую называют наследники, и не ограничивает их, а другой код проекта эти таблицы ограничивает |
| `OBJECT_NOT_FILTERED/kept-row-by-id` | примечание | включено | представление читает строку только по id клиента, поля с именем владельца у модели нет, а другой код проекта ограничивает эту таблицу пользователем |
| `OBJECT_NOT_FILTERED/visibility-not-asked` | CHECK | включено | строка читается по id клиента внутри организации, но без условия, кому её видно (признак «личное» или автор), которое есть в других запросах |
| `OBJECT_NOT_FILTERED/first-read-by-id` | CHECK | включено | представление читает по одному id строку таблицы, у которой есть владелец, а другой код проекта эту таблицу ещё не читает: сообщается без привычки проекта |
| `OBJECT_NOT_FILTERED/access-not-proven` | примечание | включено | строка или связь берётся по id клиента, и проверка не найдена, но на пути есть место, которое правило не понимает: декоратор или класс прав проекта, условие на пользователя, строка названа через родителя, список, который показывает эти строки всем. Место названо в тексте: сначала прочитайте его |
| `OPTION_NEVER_PASSED/switch-branch` | CHECK | включено | Новый параметр со значением по умолчанию True, False или None, который не передаёт ни один вызов: ветка условия с ним никогда не выполняется |
| `OPTION_NEVER_PASSED/switch-parameter` | CHECK | выключено | Новый параметр со значением по умолчанию True, False или None, который читает условие и не передаёт ни один вызов |
| `OPTION_NEVER_PASSED/off-value-parameter` | CHECK | выключено | Новый параметр со значением по умолчанию 0 или '', который читает код и не передаёт ни один вызов |
| `OPTION_NEVER_PASSED/off-value-branch` | CHECK | включено | Новый параметр со значением по умолчанию 0 или '', который не передаёт ни один вызов: условие с ним никогда не выполняется |
| `OPTION_NEVER_PASSED/kwargs-option` | CHECK | выключено | Опция из **kwargs (kwargs.get('x')), которую не передаёт ни один вызов |
| `OPTION_NEVER_PASSED/every-caller-known` | CHECK | включено | Новый параметр-переключатель, который не передаёт никто, все вызывающие известны |
| `OPTION_NEVER_PASSED/script-prop` | CHECK | включено | Проп-переключатель со значением по умолчанию, который не передаёт ни одно место, где показан компонент (React, JavaScript и TypeScript) |
| `OPTION_NEVER_PASSED/script-argument` | CHECK | выключено | Аргумент или опция-переключатель со значением по умолчанию, которые не передаёт ни один вызов функции JavaScript или TypeScript |
| `PS_AD_ALL_PROPERTIES/properties-all` | CHECK | включено | -Properties * у Get-ADUser, Get-ADComputer или Get-ADGroup, когда читается много объектов |
| `PS_AD_FILTER_ALL/filter-all` | CHECK | выключено | -Filter * без фильтра после него (CHECK) |
| `PS_AD_FILTER_ALL/filter-all-then-where` | BLOCKING | включено | -Filter * с \| Where-Object / where / ? (BLOCKING): фильтр должен быть на сервере |
| `PS_AD_FILTER_INJECTION/filter-expanded` | BLOCKING | включено | -Filter "...$value..." или -Filter (выражение) |
| `PS_AD_FILTER_INJECTION/ldap-filter-unescaped` | BLOCKING | включено | -LDAPFilter "...$value..." без экранирования значения |
| `PS_AD_NO_SERVER/no-pinned-controller` | CHECK | выключено | Set/New/Add/Remove-AD* и Get/Search-AD* в одном скрипте без -Server |
| `PS_ARRAY_PLUS_EQUALS/append-in-loop` | CHECK | выключено | $x += в foreach / for / while / do / ForEach-Object, где $x = @() |
| `PS_CREDSSP/credssp-auth` | CHECK | включено | слово CredSSP в коде (значение параметра или имя команды) |
| `PS_CURRENT_FOLDER/relative-path` | CHECK | выключено | .\name или ..\name (в кавычках или без) в Get-Content, Set-Content, -Path, Test-Path, Join-Path, Import-*, Export-*, точечном вызове |
| `PS_DEFAULT_ENCODING/write-cmdlet` | CHECK | выключено | Out-File, Set-Content, Add-Content, Export-Csv, Tee-Object без -Encoding |
| `PS_DEFAULT_ENCODING/redirect` | CHECK | выключено | > или >> в файл (в 5.1 пишет UTF-16) |
| `PS_DISABLED_PROTECTION/defender-off` | CHECK | включено | Set-MpPreference -Disable* (защита в реальном времени, поведение, IOAV, сканирование скриптов) |
| `PS_DISABLED_PROTECTION/firewall-off` | CHECK | включено | Set-NetFirewallProfile -Enabled False, netsh advfirewall set ... state off |
| `PS_DISABLED_PROTECTION/certificate-check-off` | CHECK | включено | ServerCertificateValidationCallback, TrustAllCertsPolicy, ICertificatePolicy, -SkipCertificateCheck |
| `PS_DISABLED_PROTECTION/trusted-hosts-any` | BLOCKING | включено | TrustedHosts WSMan = * |
| `PS_DISABLED_PROTECTION/uac-off` | BLOCKING | включено | EnableLUA или ConsentPromptBehaviorAdmin = 0 |
| `PS_DISABLED_PROTECTION/winrm-unencrypted` | CHECK | включено | AllowUnencrypted WinRM = true |
| `PS_DISABLED_PROTECTION/old-tls` | BLOCKING | включено | SecurityProtocolType Ssl3, Tls или Tls11 |
| `PS_DISABLED_PROTECTION/execution-policy-bypass` | BLOCKING | включено | Set-ExecutionPolicy Bypass или Unrestricted без -Scope Process |
| `PS_DISABLED_PROTECTION/defender-exclusion` | CHECK | включено | Add-MpPreference -Exclusion* (CHECK): папка или процесс, которые Defender не проверяет |
| `PS_DOWNLOAD_NO_HASH/file-not-verified` | CHECK | включено | скачанный файл запускают, устанавливают или загружают, а хэш и подпись не проверяют |
| `PS_EXIT_CODE/result-ignored` | BLOCKING | выключено | программа запущена ради действия (отдельная команда), $LASTEXITCODE после не проверен |
| `PS_EXIT_CODE/output-used` | BLOCKING | выключено | $x = программа ..., вывод используется без $LASTEXITCODE и без проверки вывода |
| `PS_FIXED_TEMP_NAME/fixed-temp-name` | CHECK | выключено | $env:TEMP / $env:TMP / GetTempPath() плюс литеральное имя |
| `PS_HARDCODED_TARGET/ad-path` | CHECK | выключено | Отличительное имя OU=/CN=/DC= в строке |
| `PS_HARDCODED_TARGET/unc-share` | CHECK | выключено | \\server\share в строке |
| `PS_HTTP_DOWNLOAD/plain-http-url` | CHECK | включено | строка http:// в Invoke-WebRequest, Invoke-RestMethod, iwr, irm, DownloadFile, DownloadString, Start-BitsTransfer, -Uri |
| `PS_LOCALIZED_NAME/account-name` | BLOCKING | выключено | встроенное локализованное имя в команде с LocalGroup, Acl, icacls, правилом доступа, -Group, -Member, -Identity, -User, Grant-/Revoke- |
| `PS_LOCALIZED_OUTPUT/wmic` | BLOCKING | включено | wmic (устарел, вывод зависит от языка) |
| `PS_LOCALIZED_OUTPUT/parsed-output` | BLOCKING | выключено | $x = программа / (программа) / программа ... \| у локализованной программы |
| `PS_NATIVE_STDERR_STOP/stderr-merged` | BLOCKING | включено | & программа ... 2>&1 (или & $exe 2>&1) при Stop |
| `PS_NO_SHOULDPROCESS/system-change` | BLOCKING | выключено | первая меняющая систему команда нового скрипта с param() без SupportsShouldProcess |
| `PS_NO_STOP/new-script` | BLOCKING | выключено | новый скрипт, нигде не ставящий $ErrorActionPreference = 'Stop' |
| `PS_NO_STRICT_MODE/new-script` | BLOCKING | выключено | новый скрипт без Set-StrictMode, читающий переменную до её задания |
| `PS_PROGRESS/web-download` | CHECK | включено | Invoke-WebRequest / iwr -OutFile программы, архива или образа |
| `PS_PROGRESS/archive` | CHECK | выключено | Expand-Archive или Compress-Archive |
| `PS_PROGRESS/copy-to-session` | CHECK | выключено | Copy-Item -ToSession |
| `PS_REMOVE_RECURSE/root-folder` | BLOCKING | включено | рекурсивное удаление литерального корня: C:\, \, C:\Windows, C:\Users, C:\Program Files |
| `PS_REMOVE_RECURSE/computed-path` | BLOCKING | выключено | рекурсивное удаление переменной, значение которой не проверено и не фиксировано |
| `PS_SCRIPT_CALL/unknown-parameter` | CHECK | включено | в вызове есть параметр, которого нет в блоке param скрипта |
| `PS_SCRIPT_CALL/missing-mandatory` | CHECK | включено | в вызове нет обязательного параметра скрипта |
| `PS_SECRET_LITERAL/variable-literal` | BLOCKING | включено | $...password / token / secret / apikey... = 'литерал' |
| `PS_SECRET_LITERAL/parameter-literal` | BLOCKING | включено | -Password / -Token / -ApiKey / -Secret 'литерал' |
| `PS_SECRET_LITERAL/secure-string-literal` | BLOCKING | включено | ConvertTo-SecureString 'литерал' (-AsPlainText) |
| `PS_SESSION_IN_LOOP/session-per-item` | CHECK | выключено | New-PSSession / New-CimSession в foreach, for, while, do, ForEach-Object |
| `PS_SLEEP_WITHOUT_LOOP/fixed-wait` | CHECK | выключено | Start-Sleep / sleep вне цикла в скрипте без опроса |
| `PS_TLS12/tls-not-set` | CHECK | включено | первая веб-команда скрипта без SecurityProtocol |
| `PS_UNNEEDED_FUNCTION/copied-function` | CHECK | выключено | тот же текст без комментариев и пробелов, что у функции другого файла репозитория |
| `PS_UNNEEDED_FUNCTION/uncalled-function` | CHECK | выключено | имя функции скрипта или закрытой папки модуля больше нигде в репозитории не встречается |
| `PS_UNPINNED_INSTALL/gallery-module` | CHECK | включено | Install-Module, Install-Script, Save-Module без -RequiredVersion; Update-Module / Update-Script |
| `PS_UNPINNED_INSTALL/package-provider` | BLOCKING | включено | Install-Package (PackageManagement) без -RequiredVersion |
| `PS_UNPINNED_INSTALL/package-manager` | BLOCKING | выключено | choco install / upgrade, winget install / upgrade без --version |
| `PS_WIN32_PRODUCT/win32-product-query` | BLOCKING | включено | Win32_Product в коде (Get-WmiObject, Get-CimInstance, [wmiclass], строка WQL) |
| `QUERYSET_NOT_FILTERED/list-not-scoped` | CHECK | выключено | списочное представление отдаёт queryset модели пользователей без фильтра по пользователю |
| `QUERY_IN_LOOP/get-per-row` | CHECK | включено | get/first/last/earliest/latest — одна строка на каждый шаг цикла |
| `QUERY_IN_LOOP/get-per-row-hint` | CHECK | включено | то же, предположение: цикл идёт по всей таблице или по её строкам за дату, со статусом, одной организации; что таблица большая или что запрос есть в каждом проходе, не доказано |
| `QUERY_IN_LOOP/get-in-open-loop` | CHECK | выключено | то же, предположение: по чему идёт цикл, из кода не видно, или это строки одного объекта, список из параметра или запроса |
| `QUERY_IN_LOOP/filter-per-row` | CHECK | выключено | all/filter/exclude/values/order_by... — чтение queryset на каждый шаг цикла |
| `QUERY_IN_LOOP/exists-per-row` | CHECK | выключено | exists() на каждый шаг цикла |
| `QUERY_IN_LOOP/count-per-row` | CHECK | выключено | count()/aggregate() на каждый шаг цикла |
| `QUERY_IN_LOOP/create-per-item` | CHECK | включено | create на каждый шаг цикла |
| `QUERY_IN_LOOP/create-per-item-hint` | CHECK | выключено | то же, предположение: цикл идёт по всей таблице или по её строкам за дату, со статусом, одной организации; что таблица большая или что запрос есть в каждом проходе, не доказано |
| `QUERY_IN_LOOP/create-in-open-loop` | CHECK | выключено | то же, предположение: по чему идёт цикл, из кода не видно, или это строки одного объекта, список из параметра или запроса |
| `QUERY_IN_LOOP/upsert-per-item` | CHECK | выключено | update_or_create на каждый шаг цикла |
| `QUERY_IN_LOOP/write-per-row` | CHECK | выключено | update()/delete() queryset на каждый шаг цикла |
| `QUERY_IN_LOOP/rows-of-one-object` | CHECK | выключено | запрос на каждую строку в цикле по строкам одного объекта |
| `QUERY_IN_LOOP/source-not-proven` | CHECK | выключено | та же форма, но не доказано, что строки растут с таблицей: параметр, дети одного объекта, фильтр по одному родителю или пользователю, payload запроса, очередь while, внутренний цикл |
| `QUERY_IN_LOOP/query-over-long-table` | CHECK | включено | запрос на каждом шаге цикла по таблице, которую наполняют посетители, в коде запроса, задачи, сигнала или админки |
| `QUERY_IN_LOOP/query-over-crowd` | CHECK | выключено | запрос на каждом шаге цикла по тому, что к одному объекту добавили многие люди: голоса, участники, ответы темы |
| `QUERY_IN_PROPERTY/query-property` | CHECK | выключено | property модели, выполняющее Model.objects..., читается у строки в цикле |
| `QUERY_IN_PROPERTY/relation-property` | CHECK | выключено | property модели, читающее связь self, читается у строки в цикле |
| `QUERY_IN_PROPERTY/rows-of-one-object` | CHECK | выключено | property с запросом читается в цикле по строкам одного объекта |
| `QUERY_IN_PROPERTY/one-condition-open` | CHECK | выключено | property с запросом читается в цикле, число строк неизвестно |
| `QUERY_IN_PROPERTY/source-not-proven` | CHECK | выключено | та же форма, но не доказано, что строки растут с таблицей: параметр, дети одного объекта, фильтр по одному родителю или пользователю, payload запроса, очередь while, внутренний цикл |
| `RESULT_NOT_READ/no-caller-reads-it` | CHECK | выключено | Функция возвращает ответ, все вызывающие известны и отбрасывают его |
| `RESULT_NOT_READ/failure-not-read` | CHECK | выключено | Функция ловит любую ошибку и возвращает False, а все вызывающие отбрасывают ответ: сбой теряется |
| `SAVE_IN_LOOP/save-per-row` | CHECK | выключено | row.save() на каждый шаг цикла |
| `SAVE_IN_LOOP/delete-per-row` | CHECK | выключено | row.delete() на каждый шаг цикла |
| `SAVE_IN_LOOP/refresh-per-row` | CHECK | включено | row.refresh_from_db() на каждый шаг цикла |
| `SAVE_IN_LOOP/validate-per-row` | CHECK | включено | row.full_clean() на каждый шаг цикла |
| `SAVE_IN_LOOP/rows-of-one-object` | CHECK | выключено | save() или delete() на каждую строку в цикле по строкам одного объекта |
| `SAVE_IN_LOOP/one-condition-open` | CHECK | выключено | save() или delete() на каждую строку, модель строк не определена |
| `SAVE_IN_LOOP/source-not-proven` | CHECK | выключено | та же форма, но не доказано, что строки растут с таблицей: параметр, дети одного объекта, фильтр по одному родителю или пользователю, payload запроса, очередь while, внутренний цикл |
| `SECRET_LITERAL/key-prefix` | CHECK | включено | текст с известным префиксом ключа (AKIA..., ghp_..., xoxb-..., sk_live_...), адрес Slack webhook или целый текст Bearer ... |
| `SECRET_LITERAL/auth-header` | CHECK | включено | значение Authorization со схемой и секретом одним токеном (Token ..., Basic ..., ApiKey ...) |
| `SECRET_LITERAL/url-password` | CHECK | включено | URL с пользователем и паролем |
| `SECRET_LITERAL/random-default` | CHECK | включено | случайный текст как значение по умолчанию секретной настройки |
| `SECRET_LITERAL/named-value` | CHECK | включено | текст, присвоенный имени секрета (PASSWORD, API_KEY, SECRET_KEY) |
| `SERIALIZER_QUERY/object-relation` | CHECK | выключено | obj.<связь>.all()/count()/filter() в методе сериализатора — на каждую строку |
| `SERIALIZER_QUERY/model-query` | CHECK | включено | Model.objects... в методе сериализатора — на каждую строку |
| `SERIALIZER_QUERY/custom-manager-query` | CHECK | включено | Model.<свой менеджер>... в методе сериализатора — на каждую строку |
| `SERIALIZER_QUERY/admin-column` | CHECK | выключено | колонка списка админки делает свой запрос на каждую из 100 строк страницы |
| `SERIALIZER_QUERY/query-over-filled-table` | CHECK | выключено | запрос в методе сериализатора, которым доказанно отдаётся список, а таблицу наполняют запросы, задачи или сигналы |
| `SERIALIZER_QUERY/model-query-hint` | CHECK | выключено | то же, предположение: что этим сериализатором отдаётся список или что метод спрашивает на каждую строку, не доказано |
| `SERIALIZER_QUERY/source-not-proven` | CHECK | выключено | запрос в сериализаторе, для которого не доказано, что он отдаёт список |
| `SERIALIZER_QUERY/row-of-long-table` | CHECK | включено | метод сериализатора или колонка админки делает запрос на каждую строку таблицы, которую наполняют посетители |
| `SHARED_STATE_WITHOUT_LOCK/shared-module-state` | CHECK | выключено | состояние модуля или класса меняется без блокировки целью потока или после проверки |
| `SHARED_STATE_WITHOUT_LOCK/self-state-in-threads` | CHECK | выключено | метод, который несколько потоков выполняют на одном объекте, меняет self.x от старого значения без блокировки |
| `SH_CURL_FLAGS/no-fail` | CHECK | выключено | curl, тело ответа которого используется, а HTTP-статус никто не проверяет |
| `SH_CURL_FLAGS/no-max-time` | CHECK | включено | curl в цикле ожидания или с --retry без ограничения времени |
| `SH_CURL_PIPE_SHELL/pipe-to-shell` | BLOCKING | включено | вывод curl или wget передаётся в sh/bash через конвейер (и через sudo, env, tee) |
| `SH_CURL_PIPE_SHELL/shell-reads-download` | BLOCKING | включено | оболочка выполняет скачанное как файл или строку: bash <(curl ...), sh -c "$(curl ...)", eval "$(wget ...)" |
| `SH_FIXED_TMP/fixed-file` | CHECK | выключено | скрипт пишет в /tmp файл с фиксированным именем |
| `SH_FIXED_TMP/fixed-folder` | CHECK | включено | скрипт создаёт или наполняет в /tmp папку с фиксированным именем |
| `SH_HTTP_DOWNLOAD/plain-http` | BLOCKING | выключено | загрузка curl или wget по открытому http:// |
| `SH_INSECURE_TLS/curl-insecure` | BLOCKING | включено | curl -k / --insecure |
| `SH_INSECURE_TLS/wget-no-check` | BLOCKING | включено | wget --no-check-certificate |
| `SH_INSECURE_TLS/git-no-verify` | BLOCKING | включено | GIT_SSL_NO_VERIFY=1, git http.sslVerify false |
| `SH_INSECURE_TLS/runtime-no-verify` | BLOCKING | включено | PYTHONHTTPSVERIFY=0, NODE_TLS_REJECT_UNAUTHORIZED=0, strict-ssl false |
| `SH_NO_STRICT/no-errexit` | CHECK | выключено | новый bash-скрипт без set -e: упавший шаг пройдёт незамеченным |
| `SH_RM_RF_VARIABLE/root-path` | BLOCKING | включено | rm -r корня / или /* |
| `SH_RM_RF_VARIABLE/empty-variable` | BLOCKING | включено | rm -r переменной, которая может быть пустой и стоит целой частью более длинного пути ("$x/", /opt/$x) |
| `SH_SECRET_LITERAL/assigned-value` | BLOCKING | включено | переменная PASSWORD, SECRET, TOKEN или API_KEY с литеральным значением |
| `SH_SECRET_LITERAL/option-value` | BLOCKING | включено | секрет в параметре команды: --password=x, --token x, sshpass -p x, mysql -px |
| `SH_WORLD_WRITABLE/chmod-mode` | BLOCKING | выключено | chmod с правом записи для всех: 777, 0666, a+w, o+rwx |
| `SH_WORLD_WRITABLE/mode-option` | BLOCKING | включено | mkdir/install -m с записью для всех |
| `SH_WORLD_WRITABLE/umask-open` | BLOCKING | включено | umask, оставляющий запись для всех (umask 0, 000) |
| `SIMILAR_FUNCTION/same-predicate` | CHECK | выключено | Новая функция сравнивает те же значения, что другая: один факт решается дважды |
| `SIMILAR_QUERY/same-rows` | CHECK | выключено | новая функция читает строки модели по тем же условиям, что и существующая |
| `SIMILAR_QUERY/same-check` | CHECK | выключено | новая проверка exists()/count() по тем же условиям, что и существующая |
| `SIMILAR_QUERY/same-write` | CHECK | выключено | новые update()/delete() по тем же условиям, что и существующие |
| `SPLIT_COMMITS/self-committing-call` | CHECK | выключено | вызвана функция другого модуля, которая сама коммитит строки (atomic внутри), после неё пишутся ещё строки без общей транзакции |
| `STALE_SAVE/save-after-slow-call` | CHECK | выключено | x = Model.objects.get(...), потом медленный внешний вызов, потом x.save() всех полей |
| `STALE_SAVE/stale-guard-in-method` | CHECK | включено | метод модели проверяет self.<состояние> и сохраняет; вызывающий загрузил объект, ждал внешний вызов и вызвал метод |
| `STALE_SAVE/other-field-lost` | CHECK | включено | строку прочитали, вызов другого сервиса ждёт ответа, потом save() пишет все поля, а другой запрос или задача пишет поле, которое этот код не меняет |
| `STATE_NOT_SAVED/caller-does-not-save` | CHECK | выключено | параметр-модель (или модель в self) изменён, функция не сохраняет, и вызывающий тоже |
| `STATE_NOT_SAVED/loop-row-not-saved` | CHECK | выключено | строки цикла по Model.objects... изменены и не сохранены |
| `STATE_NOT_SAVED/loaded-row-not-saved` | CHECK | выключено | x = Model.objects.get(...) изменён, но не сохранён и не возвращён |
| `STATE_NOT_SAVED/bulk-update-of-iterator` | CHECK | выключено | bulk_update(qs, ...) того queryset, который цикл читал через iterator(): изменённые объекты не сохраняются |
| `STATE_NOT_SAVED/field-left-out` | CHECK | выключено | поле задано, но не попало в save(update_fields=[...]) / поля bulk_update |
| `STATE_NOT_SAVED/changed-row-not-saved` | CHECK | выключено | строка из get_object/serializer.save/queryset изменена и не сохранена |
| `STATE_NOT_SAVED/change-dropped` | CHECK | выключено | у строки, только что прочитанной из базы, меняют поле, и после этого её никто не сохраняет, не возвращает и не читает |
| `STATE_NOT_SAVED/field-not-in-update` | CHECK | выключено | поле строки меняют, но update_fields единственного save() его не называет, и после этого строку никто не читает; в методе модели: self больше никто не сохраняет, ни здесь, ни у вызывающего |
| `STATUS_BEFORE_EFFECT/final-state-before-call` | CHECK | включено | состояние под проверкой выставлено в итоговое и сохранено до HTTP-вызова или письма, которое оно означает |
| `SWALLOWED_ERROR/suppress-broad` | CHECK | выключено | with suppress(Exception): вокруг кода, результат которого идёт дальше как успешный |
| `SWALLOWED_ERROR/log-and-continue` | CHECK | выключено | except Exception, который только логирует, а функция идёт дальше и использует результат или отвечает успехом |
| `SWALLOWED_ERROR/gathered-errors-dropped` | CHECK | выключено | await asyncio.gather(..., return_exceptions=True) стоит отдельной строкой: ошибки возвращаются списком, который никто не берёт, а сопрограммы свои ошибки выпускают |
| `SWALLOWED_ERROR/failed-write-hidden` | CHECK | выключено | единственная запись представления стоит в try, except Exception только пишет в журнал, и посетитель получает тот же ответ, что при успехе |
| `SWALLOWED_ERROR/unread-file-emptied` | CHECK | включено | файл, который не удалось прочитать или разобрать, в except превращается в {} (или в значения по умолчанию), а функция меняет одну часть и записывает файл целиком: остальные настройки, учётные записи или ключи из файла пропадают |
| `SWALLOWED_ERROR/validity-not-read` | CHECK | включено | formset.is_valid() стоит отдельной строкой, а цикл по formset читает cleaned_data: строка с ошибкой пропадает без сообщения |
| `TASK_BEFORE_COMMIT/task-in-atomic` | BLOCKING | выключено | task.delay()/apply_async() внутри transaction.atomic (with или декоратор), а не в on_commit |
| `TASK_BEFORE_COMMIT/new-row-not-committed` | CHECK | выключено | задача получает ключ строки, созданной в ещё открытой транзакции (transaction.atomic, ATOMIC_REQUESTS), здесь или в вызванной функции |
| `TASK_BEFORE_COMMIT/changed-row-not-committed` | CHECK | выключено | строку меняют и сохраняют в ещё открытой транзакции, потом задача получает её ключ и читает изменённое поле |
| `TASK_BEFORE_COMMIT/signal-inside-transaction` | CHECK | выключено | post_save отправляет задачу с ключом новой строки, а какой-то код создаёт такие строки внутри транзакции |
| `TASK_CONTRACT/parameters-reordered` | CHECK | включено | функция или задача поменяла порядок параметров, а вызывающие передают их по позиции в старом порядке |
| `TASK_CONTRACT/payload-keys-missing` | CHECK | включено | словарь, отправленный задаче, не содержит ключа, который задача читает |
| `TASK_CONTRACT/display-label-sent` | CHECK | включено | get_<field>_display() (подпись для людей) отправлена задаче, которая сравнивает или хранит коды |
| `TASK_CONTRACT/text-key-lookup` | CHECK | включено | словарь из in_bulk() (ключи-числа) читается значением из Redis (текстом) |
| `TEST_SKIPPED/skipped-for-good` | CHECK | включено | тест Python со skip без условия, у которого причины нет или она говорит, что что-то сломано |
| `TEST_SKIPPED/existing-test-skipped` | CHECK | выключено | skip, skipif с постоянным условием, xfail, expectedFailure; в JS it.skip, xit, describe.skip, test.fixme у теста, который уже был в базе |
| `TEST_SKIPPED/new-test-skipped` | CHECK | выключено | тест, который пишет ветка, добавлен сразу пропущенным (skip, fixme, xfail) |
| `TEST_SKIPPED/skip-hook` | CHECK | выключено | хук pytest (pytest_collection_modifyitems) или фикстура пропускает тесты |
| `TEST_SKIPPED/focused-only` | CHECK | включено | JS it.only, test.only, describe.only, fit, fdescribe: остальные тесты файла не запускаются |
| `THREAD_LIFECYCLE/future-dropped` | CHECK | выключено | future от executor.submit() отброшен или сохранён в имени, которое никто не читает |
| `THREAD_LIFECYCLE/map-not-consumed` | CHECK | выключено | результат executor.map() выброшен: ошибки поднимаются только при чтении |
| `THREAD_LIFECYCLE/thread-at-import` | CHECK | выключено | поток запускается при импорте или в AppConfig.ready() |
| `THREAD_LIFECYCLE/thread-in-request` | CHECK | выключено | поток запускается из обработчика запроса и не отслеживается |
| `THREAD_LIFECYCLE/thread-not-joined` | CHECK | выключено | не-daemon поток без ссылки, цель которого может ждать или зациклиться |
| `THREAD_LIFECYCLE/stale-db-connection` | CHECK | выключено | долгоживущий цикл потока ходит в БД без close_old_connections |
| `THREAD_LIFECYCLE/pool-error-unseen` | CHECK | выключено | ответ submit() или apply_async(), результаты map() исполнителя выброшены, а функция в пуле выпускает свои ошибки |
| `TOKEN_IN_STORAGE/storage-set-item` | CHECK | включено | localStorage или sessionStorage .setItem токена, пароля или секрета |
| `UNBOUNDED_RETRY/max-retries-none` | CHECK | выключено | декоратор задачи Celery с max_retries=None (или retry_kwargs={'max_retries': None}) |
| `UNBOUNDED_RETRY/retry-loop` | CHECK | выключено | while True / while not done / for in count() вокруг try, где успех выходит из цикла, а except продолжает |
| `UNBOUNDED_RETRY/recursive-retry` | CHECK | выключено | функция вызывает себя из except с теми же аргументами |
| `UNBOUNDED_RETRY/retry-without-pause` | CHECK | выключено | цикл повторяет один вызов, пока не получится; после ошибки, которая может длиться, начинает сразу снова: без паузы и без предела |
| `UNINDEXED_FILTER/filter-unindexed` | CHECK | выключено | filter/get/exclude/count по полю без индекса в растущей таблице |
| `UNINDEXED_FILTER/order-unindexed` | CHECK | выключено | order_by по полю без индекса в растущей таблице без фильтра |
| `UNINDEXED_FILTER/source-not-proven` | CHECK | выключено | фильтр по полю без индекса, когда не доказан рост таблицы или запуск на каждый запрос |
| `UNPAGINATED_LIST/list-without-pagination` | CHECK | выключено | новый DRF list-view или viewset со списком без пагинации |
| `UNPAGINATED_LIST/source-not-proven` | CHECK | выключено | ответ-список без страниц, когда рост таблицы не доказан |
| `UNPAGINATED_LIST/whole-long-table` | CHECK | включено | список отдаёт все строки таблицы, которую наполняют посетители, без страниц |
| `UNPAGINATED_LIST/own-rows-that-grow` | CHECK | выключено | список отдаёт без страниц строки посетителя, которых с каждым использованием больше |
| `UNUSED_NEW_CODE/unused-function` | CHECK | включено | Новая функция модуля, которую не называет ни одно место репозитория, в программе, которая запускает сервер и импортирует этот модуль; фраза в документации или плане, которая только называет её, использованием не считается |
| `UNUSED_NEW_CODE/unused-function-hint` | CHECK | включено | Новая функция модуля, которую не называет ни одно место репозитория, но один факт оставляет место для внешнего вызова; сообщение называет этот факт |
| `UNUSED_NEW_CODE/unused-class` | CHECK | включено | Новый класс, который не называет ни одно место репозитория, в программе, которая запускает сервер и импортирует этот модуль |
| `UNUSED_NEW_CODE/unused-class-hint` | CHECK | включено | Новый класс, который не называет ни одно место репозитория, но один факт оставляет место для внешнего вызова; сообщение называет этот факт |
| `UNUSED_NEW_CODE/unused-method` | CHECK | включено | Новый метод обычного класса или модели, который нигде не называется, в программе, которая запускает сервер и импортирует этот модуль |
| `UNUSED_NEW_CODE/unused-method-hint` | CHECK | включено | Новый метод обычного класса или модели, который нигде не называется, но один факт оставляет место для внешнего вызова; сообщение называет этот факт |
| `UNUSED_NEW_CODE/unused-hook` | CHECK | включено | Метод класса Django или Django REST framework с именем, которое фреймворк мог бы вызвать, но не вызывает: validate_x сериализатора без записываемого поля x, get_x без x = SerializerMethodField(), clean_x формы без поля x или имя, которое не вызывают ни фреймворк, ни проект |
| `UNUSED_NEW_CODE/unused-member` | CHECK | включено | Статический метод, метод класса или свойство либо метод с именем обработчика (get_x, has_x, on_x, handle_x, validate_x) в классе без библиотечных родителей, который нигде больше в репозитории не назван |
| `UNUSED_NEW_CODE/unused-member-hint` | CHECK | выключено | То же, что unused-member, но один из четырёх фактов оставляет место для внешнего вызова: проект могут ставить как библиотеку, модуль никто не импортирует, ни один метод класса здесь не вызывают, имя — одно из набора имён, которыми никто не пользуется; сообщение называет этот факт |
| `UNUSED_NEW_CODE/unused-task` | CHECK | выключено | Новая задача очереди, которую никто не вызывает через .delay() и нет в расписании |
| `UNUSED_NEW_CODE/unused-script-export` | CHECK | включено | Новый экспорт модуля JavaScript или TypeScript, который не импортирует ни один файл |
| `UNUSED_NEW_CODE/unused-script-export-hint` | CHECK | выключено | Новая экспортируемая функция, класс или компонент JavaScript/TypeScript, которую не называет ни одно место репозитория, но один факт оставляет место для внешнего вызова; сообщение называет этот факт |
| `UNUSED_NEW_CODE/unused-script-catalogue` | CHECK | выключено | JavaScript и TypeScript: десять и более модулей папки или экспортов модуля нигде не используются, и это половина или больше: одна находка на всех |
| `UNUSED_NEW_CODE/unused-script-module` | CHECK | включено | Новый модуль JavaScript или TypeScript с экспортами, который не импортирует и не называет по пути ни один файл, хотя такие же имена где-то встречаются |
| `UNUSED_NEW_CODE/unused-script-member` | CHECK | выключено | Новый метод объекта или класса JavaScript/TypeScript, имя которого больше нигде в проекте не встречается, хотя другие его методы вызываются |
| `UNUSED_NEW_CODE/unused-default-export` | CHECK | выключено | Новый export default имени, которое модуль отдаёт и по имени, а все импорты берут его по имени |
| `UNUSED_NEW_CODE/only-tests-use-it` | CHECK | включено | Код как он есть: функция или класс программы, которыми пользуются только тесты |
| `UNUSED_NEW_CODE/unused-namesake` | CHECK | включено | Новая функция или класс, которыми никто не пользуется: каждое место с этим именем в репозитории означает другое определение |
| `UNUSED_NEW_CODE/unused-namesake-hint` | CHECK | включено | То же, что unused-namesake, но проект могут ставить как библиотеку или модуль никто не импортирует |
| `UNUSED_NEW_CODE/unused-only-imported` | CHECK | включено | Новая функция или класс, которыми никто не пользуется: другие места только импортируют имя, перечисляют его в __all__ или пишут о нём в комментарии |
| `UNUSED_NEW_CODE/new-only-in-tests` | CHECK | выключено | Ветка добавляет функцию, метод или класс программы, которыми пользуются только тесты |
| `USE_EXISTING_CONSTANT/declared-field` | CHECK | включено | литерал для поля, колонки или атрибута, объявленного с именованными значениями (choices=Status.choices, enum как тип), в том числе в filter() и create() |
| `USE_EXISTING_CONSTANT/passed-value` | CHECK | включено | литерал для параметра или переменной, значения которых берутся из набора имён или идут в поле, объявленное с ним |
| `USE_EXISTING_CONSTANT/declared-script-place` | CHECK | выключено | JavaScript и TypeScript: текст для параметра, поля или переменной, объявленных с enum или с типом объекта констант |
| `USE_EXISTING_CONSTANT/same-script-place` | CHECK | выключено | JavaScript и TypeScript: текст в месте (параметр, поле, результат функции, состояние, ключ localStorage), куда в другом коде проекта пишут имя из enum или объекта констант |
| `USE_EXISTING_CONSTANT/script-written-by-name` | CHECK | выключено | JavaScript и TypeScript: текст записан буквально там, где проект обычно пишет имя константы: имя стоит в большем числе мест, чем текст, и место означает эту константу |
| `USE_EXISTING_CONSTANT/written-by-name` | CHECK | включено | Текст записан буквально там, где проект обычно пишет имя константы: имя стоит в большем числе мест, чем текст, и место означает эту константу |
| `USE_EXISTING_CONSTANT/near-collection` | CHECK | включено | Список, кортеж или множество текстов записаны буквально, хотя эти значения уже собраны под именем в этом модуле или в его пакете |
| `USE_EXISTING_CONSTANT/string-literal` | CHECK | выключено | JavaScript и TypeScript: текст совпадает с обычной константой модуля того же смысла (сравнение, аргумент или присваивание тому, что она называет) |
| `USE_EXISTING_CONSTANT/enum-member` | CHECK | выключено | JavaScript и TypeScript: текст совпадает с членом перечисления или объекта, словарь которого использует место (файл импортирует его или его модуль) |
| `VALIDATOR_CHECKS_NOTHING/returns-input-only` | CHECK | выключено | функция validate_/check_/verify_/ensure_/is_valid, которая только возвращает вход (возможно, приведённый) или None |
| `VALIDATOR_CHECKS_NOTHING/validator-never-raises` | CHECK | выключено | функция из validators=[...] (или validate_ модуля), которая не бросает ошибку и не возвращает вердикт |
| `VALIDATOR_CHECKS_NOTHING/hook-never-raises` | CHECK | выключено | clean/clean_<field>/validate/validate_<field> формы, сериализатора или модели, которые только заполняют значения и не бросают ошибку |
| `VALIDATOR_CHECKS_NOTHING/unique-check-off` | CHECK | выключено | clean() у ModelForm не вызывает super().clean(), и Django не проверяет уникальность: повтор значения кончается ошибкой IntegrityError |
| `WRAPPER_CLASS/stored-object-call` | CHECK | выключено | Класс, единственный публичный метод которого возвращает один вызов того, что сохранил __init__ |
| `WRAPPER_CLASS/direct-call` | CHECK | выключено | Класс, единственный публичный метод которого возвращает один вызов модуля, модели или функции |
| `WRAPPER_FUNCTION/second-name` | CHECK | включено | Закрытая функция только передаёт свои аргументы другой функции проекта, и её имя никому не нужно |
| `WRAPPER_FUNCTION/project-function` | CHECK | выключено | Новая функция только вызывает функцию проекта с теми же аргументами |
| `WRAPPER_FUNCTION/library-alias` | CHECK | включено | Новая приватная функция только вызывает импортированную функцию библиотеки с теми же аргументами |
| `WRAPPER_FUNCTION/one-known-caller` | CHECK | выключено | Новая функция только вызывает функцию проекта со своими аргументами, и вызывает её одно место |
| `WRITABLE_OWNER/serializer-owner-field` | CHECK | включено | ModelSerializer даёт клиенту записать поле владельца (user, owner, created_by) |
| `WRITABLE_OWNER/form-owner-field` | CHECK | включено | ModelForm даёт клиенту записать поле владельца |
| `WRITABLE_OWNER/owner-not-proven` | примечание | включено | сериализатор или форма даёт клиенту записать поле с именем владельца, но место, где проект решает по нему, кому доступен объект, не найдено |
| `XSS/template-safe` | CHECK | включено | {{ value\|safe }} в HTML-шаблоне |
| `XSS/autoescape-off` | CHECK | включено | {% autoescape off %} в HTML-шаблоне |
| `XSS/react-dangerous-html` | CHECK | включено | dangerouslySetInnerHTML со значением, которое файл не очистил |
| `XSS/react-html-from-helper` | CHECK | включено | dangerouslySetInnerHTML с результатом импортированного подсветчика целиком |
| `XSS/inner-html` | CHECK | включено | присваивание el.innerHTML или el.outerHTML из кода |
| `UNKNOWN_MEMBER/query-name` | CHECK | включено | вложенный путь, lookup или имя в Q, F, When, агрегате, *списке, **словаре или в функции проекта, которая сортирует |
| `UNKNOWN_MEMBER/view-option` | CHECK | выключено | ordering, ordering_fields, search_fields, filterset_fields, lookup_field, slug_field или fields у view |
| `UNKNOWN_MEMBER/admin-option` | CHECK | включено | search_fields, list_select_related, ordering через связь, fields, fieldsets или exclude в админке |
| `UNKNOWN_MEMBER/filter-field` | CHECK | выключено | field_name с lookup_expr у фильтра django-filter или поле в его OrderingFilter |
| `UNKNOWN_MEMBER/method-name` | CHECK | выключено | метод фильтра django-filter или SerializerMethodField, которого нет |
| `UNKNOWN_MEMBER/serializer-field` | CHECK | включено | имя в Meta.fields, source или поле только для чтения у ModelSerializer, которого нет в модели |
| `UNKNOWN_MEMBER/serializer-meta` | CHECK | выключено | read_only_fields или extra_kwargs с опечаткой в имени: само поле остаётся доступным для записи |
| `UNKNOWN_MEMBER/form-option` | CHECK | выключено | widgets, labels, help_texts, error_messages или field_classes для поля, которого нет в форме |
| `UNKNOWN_MEMBER/form-key` | CHECK | выключено | чтение cleaned_data или self.fields по имени, которого нет в форме |
| `UNKNOWN_MEMBER/hook-name` | CHECK | выключено | clean_x() или validate_x() без поля x: метод никто не вызывает |
| `UNKNOWN_MEMBER/key-as-attribute` | CHECK | выключено | getattr() со значением по умолчанию или hasattr() для ключа словаря |
| `UNKNOWN_MEMBER/attribute-text` | CHECK | выключено | getattr() со значением по умолчанию или hasattr() для имени, которого нет в классе |
| `UNKNOWN_MEMBER/own-attribute` | CHECK | включено | метод читает self.x, а ни одно место проекта не даёт объекту x |
| `UNKNOWN_MEMBER/object-attribute` | CHECK | выключено | вне класса читают x.name, класс x — класс проекта, и никто не даёт ему такого имени |
| `UNKNOWN_MEMBER/method-attribute` | CHECK | выключено | в методе читают x.name, класс x — класс проекта, и никто не даёт ему такого имени |
| `UNKNOWN_MEMBER/builtin-attribute` | CHECK | выключено | читают x.name, а x — str, list, dict или другое встроенное значение, у которого такого имени нет |
| `UNKNOWN_MEMBER/call-arguments` | CHECK | включено | вызов функции проекта с аргументом, которого она не принимает, или без обязательного |
| `UNKNOWN_MEMBER/template-file` | CHECK | включено | render() или template_name называет шаблон, которого в проекте нет |
| `UNKNOWN_MEMBER/project-import` | CHECK | выключено | импорт модуля проекта, которого нет, или имени, которого в модуле нет |
| `UNKNOWN_MEMBER/local-name` | CHECK | выключено | переменная функции читается там, куда не ведёт ни один путь, на котором она получает значение |
| `UNKNOWN_MEMBER/lost-in-this-branch` | CHECK | включено | поле, которое ветка убрала из модели, формы или сериализатора, а строка, которой ветка не касалась, всё ещё называет его: Meta.fields, filterset_fields, ordering, list_display, запрос |
| `UNKNOWN_MEMBER/dotted-path` | CHECK | включено | текст называет модуль, задачу или класс проекта по пути, а там ничего нет: расписание beat, include у Celery, MIDDLEWARE, WSGI_APPLICATION, классы DRF по умолчанию |
| `UNKNOWN_MEMBER/log-field` | CHECK | включено | Формат лога просит поле, которое никто не кладёт в запись |
| `ANSIBLE/source-missing` | CHECK | включено | template или copy: src нет ни в одной папке, где его ищет Ansible |
| `ANSIBLE/handler-unknown` | CHECK | включено | notify называет обработчик, которого в репозитории нет |
| `ANSIBLE/variable-undefined` | CHECK | выключено | переменная читается без default, и ничто в репозитории её не задаёт и не описывает |
| `CI_PIPELINE/path-missing` | CHECK | включено | команда запускает или читает файл, которого в репозитории нет |
| `CI_PIPELINE/package-path-missing` | CHECK | выключено | скрипт package.json запускает файл, которого в репозитории нет |
| `CI_PIPELINE/path-filter-dead` | CHECK | включено | фильтр путей (paths, changes), под который не подходит ни один файл |
| `CI_PIPELINE/hash-of-nothing` | CHECK | включено | ключ кеша — хеш файлов, которых в репозитории нет |
| `CI_PIPELINE/file-missing` | CHECK | включено | действию передан файл или папка, которых нет, или uses: называет локальное действие, которого нет |
| `CI_PIPELINE/artifact-unknown` | CHECK | включено | задание скачивает артефакт, который ни одно задание не загружает |
| `CI_PIPELINE/artifact-without-needs` | CHECK | выключено | задание скачивает артефакт задания, которого не ждёт |
| `CI_PIPELINE/output-never-set` | CHECK | включено | steps.<id>.outputs.<name>, который шаг не пишет |
| `CI_PIPELINE/variable-of-other-step` | CHECK | включено | переменная оболочки из прошлого шага: у каждого шага своя оболочка |
| `CI_PIPELINE/input-not-used` | CHECK | включено | вход workflow или действия, который в файле никто не читает |
| `CI_PIPELINE/make-target-missing` | CHECK | включено | make <цель>, а в Makefile такой цели нет |
| `CI_PIPELINE/script-missing` | CHECK | выключено | npm run <имя>, а в package.json такого скрипта нет |
| `CI_PIPELINE/glob-one-level` | CHECK | выключено | src/**/*.ts без кавычек: оболочка читает ** как *, команда получает файлы одного уровня |
| `CI_PIPELINE/context-always-empty` | CHECK | выключено | github.event.pull_request или github.head_ref в workflow, который не запускает ни один pull request |
| `CI_PIPELINE/concurrency-group-empty` | CHECK | выключено | группа concurrency из github.head_ref в workflow, который запускают и push |
| `COMPOSE/name-undefined` | CHECK | включено | сервис, том, сеть, секрет или config, которых не определяет ни один compose-файл |
| `COMPOSE/host-not-a-service` | CHECK | включено | переменная указывает на хост, который не является сервисом проекта |
| `COMPOSE/proxy-target-unknown` | CHECK | включено | proxy_pass или upstream в nginx-конфиге сервиса называет хост, который не является сервисом |
| `COMPOSE/mount-missing` | CHECK | включено | монтируется файл, которого в репозитории нет: Docker создаст на его месте пустую папку |
| `COMPOSE/env-file-missing` | CHECK | включено | env_file нет в репозитории, и нигде не сказано, как его создать |
| `COMPOSE/healthcheck-missing` | CHECK | включено | сервис ждёт здоровья другого, а у того нет healthcheck |
| `COMPOSE/probe-without-fail` | CHECK | выключено | проверка здоровья запускает curl без --fail: ответ 500 считается здоровьем |
| `COMPOSE/port-not-listened` | CHECK | выключено | ports: публикует порт контейнера, который никто не слушает |
| `COMPOSE/service-port-differs` | CHECK | выключено | переменная называет порт, который другой сервис не слушает |
| `COMPOSE/proxy-port-differs` | CHECK | выключено | proxy_pass называет порт, который сервис не слушает |
| `COMPOSE/starts-too-early` | CHECK | выключено | миграции идут, как только создан контейнер базы, а не когда она принимает подключения |
| `COMPOSE/image-variable-unknown` | CHECK | выключено | опечатка в переменной официального образа |
| `COMPOSE/variable-not-documented` | CHECK | выключено | ${ИМЯ} без значения по умолчанию, которое ничто в репозитории не задаёт и не описывает |
| `DEPS/end-of-support` | CHECK | выключено | базовый образ или образ compose версии, которая больше не получает исправлений безопасности |
| `DEPS/runtime-not-allowed` | CHECK | выключено | образ или CI использует версию, которую не разрешает requires-python или engines |
| `DEPS/image-version-not-tested` | CHECK | выключено | CI проверяет другие версии среды, чем запускает образ |
| `DEPS/tool-version-differs` | CHECK | выключено | ruff, mypy или pyright настроены на другой Python, чем младший из requires-python |
| `DEPS/one-version-not-pinned` | CHECK | выключено | одна строка без == в файле зависимостей, где почти у всех версия точная |
| `DEPS/vcs-without-revision` | CHECK | выключено | зависимость из git без коммита и тега, и ни один lock-файл не хранит коммит |
| `DEPS/lock-out-of-date` | CHECK | выключено | диапазон в package.json, под который не подходит lock-файл |
| `DEPS/two-lock-files` | CHECK | выключено | два lock-файла разных менеджеров для одного package.json |
| `DEPS/types-of-other-version` | CHECK | выключено | @types/x другой основной версии, чем x |
| `DEPS/two-libraries-one-job` | CHECK | выключено | две библиотеки для одного дела, и код импортирует обе |
| `DOCKERFILE/copy-missing` | CHECK | включено | COPY или ADD пути, которого нет в контексте сборки |
| `DOCKERFILE/copy-ignored` | CHECK | включено | COPY пути, который .dockerignore не пускает в контекст сборки |
| `DOCKERFILE/dockerfile-missing` | CHECK | включено | сборка называет Dockerfile, которого в репозитории нет |
| `DOCKERFILE/build-context-missing` | CHECK | включено | сборка называет папку контекста, которой в репозитории нет |
| `DOCKERFILE/target-missing` | CHECK | включено | сборка с target, которого нет среди стадий Dockerfile |
| `DOCKERFILE/argument-not-declared` | CHECK | включено | RUN читает аргумент сборки, который стадия не объявляет: значение пустое |
| `DOCKERFILE/exec-form-string` | CHECK | включено | ENTRYPOINT или CMD с целой командой в одной строке: программы с таким именем нет |
| `DOCKERFILE/install-after-source` | CHECK | выключено | pip, uv или poetry ставит зависимости после COPY . .: любая правка файла ставит их заново |
| `DOCKERFILE/node-install-after-source` | CHECK | выключено | npm, yarn, pnpm или bun ставит зависимости после COPY . . |
| `DOCKERFILE/download-not-verified` | CHECK | выключено | файл из сети ставится или запускается в образе без контрольной суммы |
| `DOCKERFILE/server-without-exec` | CHECK | выключено | точка входа запускает сервер без exec: SIGTERM от docker stop до него не доходит |
| `DOCKERFILE/argument-overridden` | CHECK | выключено | ENV задаёт аргументу сборки постоянное значение раньше, чем его прочтут: --build-arg ничего не меняет |
| `DOCKERFILE/build-argument-unknown` | CHECK | выключено | сборка передаёт аргумент, которого Dockerfile не объявляет |
| `DOCKERFILE/variable-of-other-run` | CHECK | выключено | RUN читает переменную, заданную в прошлом RUN |
| `DOCKERFILE/heredoc-status` | CHECK | выключено | RUN <<EOF без set -e: сборка видит статус только последней команды |
| `DOCKERFILE/secrets-in-image` | CHECK | выключено | COPY . . берёт в образ локальный .env или .git: .dockerignore их не называет |
| `SHELL/failure-not-seen` | CHECK | выключено | шаг падает, а скрипт без set -e идёт дальше, к шагу, которому он нужен |
| `SHELL/script-file-missing` | CHECK | включено | скрипт запускает файл из своей папки, которого в репозитории нет |
| `SHELL/error-exits-with-zero` | CHECK | выключено | сообщение об ошибке, затем exit без числа: статус 0 |
| `SHELL/empty-test-never-runs` | CHECK | выключено | x=$(grep ...) при set -e, затем проверка на пустое x: скрипт уже остановился |
| `SHELL/counter-stops-script` | CHECK | выключено | ((count++)) при set -e и count=0: статус 1, скрипт останавливается |
| `SHELL/poll-without-pause` | CHECK | выключено | цикл опрашивает сервис без паузы |
| `UNNAMED_VALUE/field-set-and-asked` | CHECK | включено | Значение, которое программа записывает в поле и спрашивает в другом месте, не имеет имени |
| `UNNAMED_VALUE/field` | CHECK | выключено | один текст для одного поля в трёх и более местах двух и более файлов, хотя бы раз в условии, и нигде не объявлен |
| `UNNAMED_VALUE/list-asked` | CHECK | выключено | Один и тот же вопрос «входит ли значение в эти четыре и более текста» задан в нескольких местах двух файлов, а имени у текстов нет |
| `UNNAMED_VALUE/list-in-order` | CHECK | выключено | Один и тот же список выписан в одном порядке в трёх местах двух файлов |
| `UNNAMED_VALUE/list` | CHECK | выключено | одни и те же четыре и более текста написаны списком, кортежем или множеством в трёх и более местах двух и более модулей, и константы с ними нет |
| `ROUTE_MISMATCH/route-name` | CHECK | выключено | reverse(), redirect() или {% url %} с именем, которого нет ни у одного маршрута |
| `ROUTE_MISMATCH/route-arguments` | CHECK | выключено | аргументы, которые не принимает ни один маршрут с этим именем |
| `ROUTE_MISMATCH/route-text` | CHECK | выключено | регулярное выражение в path() или re_path() без ^ |
| `ROUTE_MISMATCH/route-method` | CHECK | включено | ссылка или форма, на метод которой view не отвечает: 405 |
| `ROUTE_MISMATCH/route-address` | CHECK | выключено | адрес, написанный вручную, которого нет среди маршрутов |
| `ROUTE_MISMATCH/viewset-action` | CHECK | выключено | self.action сравнивается с именем, которого нет среди методов viewset, или такое имя дано в as_view() |
| `FRAMEWORK_IGNORES/event-with-lifespan` | CHECK | выключено | on_event() у приложения с lifespan= |
| `FRAMEWORK_IGNORES/declared-read-only` | CHECK | выключено | read_only_fields называет поле, объявленное в самом сериализаторе, и сериализатор принимает данные |
| `FRAMEWORK_IGNORES/declared-kwargs` | CHECK | выключено | extra_kwargs для поля, объявленного в самом сериализаторе |
| `FRAMEWORK_IGNORES/serializer-option` | CHECK | выключено | Опция class Meta, которую не читает ни один сериализатор |
| `FRAMEWORK_IGNORES/old-model-config` | CHECK | включено | Ключ настройки модели, переименованный в Pydantic 2 |
| `FRAMEWORK_IGNORES/old-setting` | CHECK | включено | STATICFILES_STORAGE или DEFAULT_FILE_STORAGE при Django 5.1 и новее |
| `FRAMEWORK_IGNORES/delete-view` | CHECK | включено | delete() у DeleteView при Django 4.0 и новее |
| `FRAMEWORK_IGNORES/choices-not-checked` | CHECK | включено | значение из запроса сохраняется в поле модели с choices, и никто не сверяет его с этим списком |
| `FRAMEWORK_IGNORES/validators-not-run` | CHECK | включено | значение из запроса сохраняется в поле модели со своими validators=[...] или файл в ImageField, и никто его не проверяет |
| `TEST_PROVES_NOTHING/half-known` | CHECK | включено | `or` в проверке, одна половина которой уже проверена выше |
| `TEST_PROVES_NOTHING/any-status` | CHECK | включено | Статус может быть и успехом, и ошибкой, и дальше тест их не различает |
| `TEST_PROVES_NOTHING/source-text` | CHECK | выключено | Тест только ищет кусок кода в файле программы |
| `TEST_PROVES_NOTHING/message-for-value` | CHECK | выключено | assertTrue(значение, ожидаемое): ожидаемое — лишь текст ошибки |
| `TEST_PROVES_NOTHING/always-holds` | CHECK | включено | Проверка верна при любом значении: `len(...) >= 0`, `x is None or x is not None` |
| `TEST_PROVES_NOTHING/own-stand-in` | CHECK | выключено | Тест вызывает собственную заглушку и проверяет её же ответ |
| `TEST_PROVES_NOTHING/replaced-itself` | CHECK | включено | Функция, которую вызывает тест, на время этого вызова заменена заглушкой |
| `TEST_PROVES_NOTHING/check-under-condition` | CHECK | выключено | Все проверки теста стоят под `if` от результата |
| `TEST_PROVES_NOTHING/prints-verdict` | CHECK | выключено | Тест печатает или возвращает результат и ничего не проверяет |
| `TEST_PROVES_NOTHING/answer-not-read` | CHECK | выключено | Тест посылает запрос, не смотрит на ответ и ничего не проверяет |
| `TEST_PROVES_NOTHING/empty-test` | CHECK | включено | Тест без кода, который считается пройденным |
| `TEST_PROVES_NOTHING/constants-only` | CHECK | выключено | Новый тест не выполняет код проекта: он сверяет константы и атрибуты с тем, что написано в их исходнике |
| `CONTRACT_BROKEN/signal-receiver` | CHECK | включено | Обработчик сигнала Django с параметром, которого Django не передаёт, или без **kwargs |
| `CONTRACT_BROKEN/shadowed-route` | CHECK | включено | Маршрут, все адреса которого забирает более ранний маршрут с параметром |
| `CONTRACT_BROKEN/two-actions-one-path` | CHECK | выключено | Два @action одного набора с одним url_path |
| `CONTRACT_BROKEN/queryset-of-class` | CHECK | выключено | self.queryset представления читают без копии |
| `CONTRACT_BROKEN/formset-without-management` | CHECK | выключено | Шаблон выводит формы набора по одной без management_form |
| `CONTRACT_BROKEN/name-in-class-body` | CHECK | включено | Класс внутри функции, тело которого присваивает параметр функции тому же имени |
| `UTC_DAY/now-date` | CHECK | выключено | День от timezone.now() сравнивается, хранится или показывается в проекте с другим часовым поясом |
