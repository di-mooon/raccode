# raccode

[English](README.md) | Русский

raccode проверяет ветку до того, как её смотрит человек. Она читает изменённые строки вместе с остальным проектом и находит ошибки, которых не видно в одном файле: копию функции, которая уже есть, запрос на каждую строку списка, значение, которое передают и нигде не читают, тест, который не может упасть.

Читает Python (Django, Django REST Framework, Celery), JavaScript и TypeScript, миграции, шаблоны, тесты, скрипты bash и PowerShell, Ansible, Dockerfile, файлы compose и CI.

Название составлено из *raccoon* (енот) и *code* (код): программа роется в проекте и вытаскивает мёртвый код, копии и забытое.

## Что находит

| Тема | Пример находки |
|---|---|
| Копии и лишний код | `full_price` делает то же, что `price_with_delivery` в другом файле, только имена другие |
| Скорость базы | сериализатор читает `customer`, а представление его не загружает: по запросу на каждую строку |
| Два запроса сразу | билеты сверяют с лимитом и потом продают без блокировки: последний билет купят двое |
| Доступ | `**request.data` попадает в модель: клиент запишет любое поле, даже владельца |
| Имена, которых нет | админка ищет по `customer__title`, а у `Customer` нет поля `title` |
| Другие сервисы | `urlopen()` без ограничения времени: медленный сервер останавливает программу |
| Тесты | тест принимает и ответ 200, и ответ 404, то есть ничего не проверяет |
| Файлы вокруг кода | Dockerfile копирует файл, которого в репозитории нет; скрипт запускает скачанное без проверки |

Всего правил 146. [Все правила простыми словами](docs/rules.ru.md): что каждое находит, чем это грозит и что делать.

## Чего не делает

- **Своих правил линтера нет.** Запускаются линтеры вашего проекта (ruff, flake8 с wemake-python-styleguide, ESLint, shellcheck, ansible-lint) с настройками вашего проекта. В отчёт попадает то, что они говорят об изменённых строках.
- **Ваш код не запускается.** Исключений два. Если изменились модели, вызывается `manage.py makemigrations --check`, а он запускает Django; `--no-django` это выключает. Отдельная команда `raccode tests` запускает ваши тесты.
- **Ваш код не меняется.** Что править, решаете вы.
- **Ревьюера это не заменяет.** Программа не знает, в чём была задача.

## Установка

Python 3.10 или новее.

```bash
uv tool install raccode
```

[uv](https://docs.astral.sh/uv/getting-started/installation/) держит его как отдельную программу, в стороне от пакетов вашего проекта. `uvx raccode` пробует его без установки. Без uv: `pip install raccode`.

Всё нужное ставится вместе с ним, около 65 МБ. Django и Celery он не ставит и уживается с любой их версией. [Подробно об установке](docs/install.ru.md): из клона, из папки с файлами wheel, список зависимостей с лицензиями.

## Первый запуск

Перейдите в корень репозитория, на ветку с вашими изменениями:

```bash
raccode
```

Это отчёт о маленьком учебном проекте. Примечания в его конце здесь убраны. Сам отчёт всегда на английском:

```text
Review checks: 1 blocking, 5 to check (1 of them similar code), in 9 changed files (base main).

BLOCKING (confirm each, then fix before push):
  scripts/install_tools.sh:3 [SH_CURL_PIPE_SHELL] downloaded code is run straight from the network. Fix: download to a file, check its SHA256 (sha256sum -c), then run it. Rule: SH_CURL_PIPE_SHELL/pipe-to-shell.

CHECK (the reviewer decides; drop false positives with a reason):
  orders/rates.py:8 [HTTP_WITHOUT_TIMEOUT] urlopen() without timeout: a slow or dead server holds the worker (and the user's request) forever. Fix: pass timeout= from a constant or settings, and catch URLError. Rule: HTTP_WITHOUT_TIMEOUT/urlopen-unattended.
  orders/serializers.py:7 [DRF_N_PLUS_ONE] OrderSerializer now reads customer; OrderList (orders/views.py:22) does not load it in its queryset: one query per row. Not proven: whether the rows can become many. Fix: add .select_related('customer') to the queryset in get_queryset of the view. Rule: DRF_N_PLUS_ONE/serializer-changed-hint.
  Dockerfile:3 [DOCKERFILE] COPY requirements.txt: the repository has no such path, the build stops here. Fix: copy the path that exists, or make the file before the build. Rule: DOCKERFILE/copy-missing.
  orders/test_views.py:3 [TEST_PROVES_NOTHING] the test passes with a success (200) and with an error (404): it does not say what the endpoint must do. Fix: assert the one status this request must get. Rule: TEST_PROVES_NOTHING/any-status.

SIMILAR CODE (to check too, read it last; whether to join it is a matter of judgement; files that share the most stand first):
  orders/views.py:13 [DUPLICATE_FUNCTION] full_price is the same code as price_with_delivery in orders/prices.py:6, 1 place differs: FREE_DELIVERY_FROM -> Decimal(...). Fix: give price_with_delivery a parameter for what differs and call it. Rule: DUPLICATE_FUNCTION/likely-copy.
```

В каждой строке есть место, код правила, что не так, как исправить и точный вид правила.

Что ещё можно спросить:

```bash
raccode --all                      # весь проект, а не ветка
raccode --path back/api            # одна папка или файл как есть; можно повторить; работает и вне git
raccode --base origin/develop      # сравнить с другой веткой
raccode --only N_PLUS_ONE,XSS      # только эти правила, другие проверки не идут
raccode --all --output report.txt  # весь отчёт в файл, UTF-8
raccode --explain N_PLUS_ONE       # одно правило: что находит, почему, пример, исправление
raccode --list-rules               # все правила
raccode --file app/views.py        # один файл сразу после правки: только находки BLOCKING
raccode --find order total         # функции, классы, компоненты и константы с этими словами
raccode tests                      # запустить тесты: какие изменённые строки они не проверяют?
raccode graph callers Order.close  # кто вызывает этот метод
```

У двух последних свои страницы: [команда `tests`](docs/tests-command.ru.md), [граф проекта](docs/graph.ru.md).

## Уровни и коды выхода

- **BLOCKING**: исправьте до слияния. Здесь же находки ruff и ошибки ESLint.
- **CHECK**: прочитайте и решите. Часть таких находок правдива, но код из-за них менять не стоит.

| Код выхода | Что значит |
|---|---|
| 0 | отчёт сделан, с находками или без них |
| 2 | неверные аргументы |
| 3 | только с `--file`: есть находка BLOCKING |
| 4 | ничего не проверено, причина в первой строке |

Строка `ATTENTION:` под первой строкой значит, что отчёт отвечает только на часть вопроса, например потому, что не нашлась ветка для сравнения. Код выхода при этом тот же. [Подробнее](docs/settings.ru.md#строка-attention).

## Выключить одну находку

Напишите номер правила в конце строки или отдельной строкой над ней, и скажите почему:

```python
for order in orders:
    print(order.customer.name)  # noqa: RVC061 заказов не больше трёх
```

В JavaScript и TypeScript это `// noqa: RVC061`, в HTML `<!-- noqa: RVC061 -->`. Новые `noqa` ветки отчёт показывает ревьюеру. [Другие формы, и как научить ruff этим номерам](docs/settings.ru.md#отключить-одну-строку).

## Настройки проекта

В `pyproject.toml` или, без приставки `tool.raccode`, в файле `raccode.toml`:

```toml
[tool.raccode]
exclude = ["legacy/", "*/generated/*"]    # эти папки не проверять
ignore = ["RVC035"]                       # это правило не показывать
enable = ["QUERY_IN_PROPERTY"]            # включить правило, выключенное по умолчанию
base-branch = "origin/develop"            # с чем сравнивать ветку

[tool.raccode.per-file-ignores]
"tests/*" = ["RVC061"]                    # это правило не показывать в тестах
```

В конце отчёта сказано, что выключили настройки, и названы ключи и коды с опечаткой. [Все ключи](docs/settings.ru.md).

## Как часто отчёт прав

У правил о Python, Django и тестах примерно из-за одной находки из четырёх код менять не стоит, поэтому о каждой решает человек. Это измерено по 120 случайных находок в каждой строке, на чужих проектах, не больше трёх из одного проекта. Читали их языковые модели, а не люди из этих проектов. «Верно» значит, что находка правдива и её стоит править.

| Что проверялось | Верно | Без похожего кода | Только похожий код |
|---|---|---|---|
| целые проекты (`--all`) | 89 из 120, 74 % (65–83) | 44 из 60, 73 % | 45 из 60, 75 % |
| ветки | 87 из 120, 72 % (63–81) | 51 из 69, 74 % | 36 из 51, 71 % |

В скобках 95-процентный интервал. Просто неверных находок: 10 из 120 на целых проектах, 7 из 120 на ветках. Остальные промахи правдивы, но менять из-за них код никто не станет. Другая модель признала верными 84 из тех же 120 находок целых проектов, это 70 %.

**Не измерено:** доля для JavaScript и TypeScript, скриптов, Ansible, файлов Docker и CI и для части правил о безопасности, например о секретах и XSS. О них таблица ничего не говорит.

Правила, которые были правы реже, по умолчанию обычно выключены. [Как измеряли, и прежние цифры](docs/accuracy.ru.md).

## Ограничения

- Цифры выше относятся ко многим правилам вместе. Вашему проекту они ничего не обещают. Нет находок — не значит, что нет ошибок.
- Код читается без запуска. Имя, которое программа собирает во время работы, не видно.
- **Windows:** граф и команда `tests` там не запускались. Пути, блокировки и имена файлов графа проверены только подменой в тестах.
- **Windows и macOS:** ядро не даёт тех ограничений, которыми `tests` пользуется в Linux, поэтому там можно измерить меньше.
- Граф и поиск копий читают весь проект, поэтому первый запуск на большом проекте дольше.

## Находка неверна?

[Напишите об этом](https://github.com/di-mooon/raccode/issues/new?template=false-finding.md): правило, самый маленький код, на котором это видно, и почему находка неверна. Для этого проекта такие сообщения полезнее всех. Не присылайте код, который нельзя публиковать: замените имена или напишите маленький пример.

## Участвовать

В [CONTRIBUTING.ru.md](CONTRIBUTING.ru.md) сказано, как настроить проект и как добавить или изменить правило.

## Лицензия

[MIT](LICENSE). Что сделано по другим открытым проектам: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
