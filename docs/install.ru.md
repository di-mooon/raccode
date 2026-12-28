# Установка

[English](install.md) | Русский

Нужен Python 3.10 или новее, а для проверки ветки ещё и git.

## Из PyPI

```bash
uv tool install raccode
```

[uv](https://docs.astral.sh/uv/getting-started/installation/) держит пакет как отдельную программу. Обновить потом: `uv tool upgrade raccode`.

Чтобы у всей команды была одна версия, добавьте его в зависимости разработки своего проекта. Точные версии тогда стоят в `uv.lock` проекта:

```bash
uv add --dev raccode
uv run raccode
```

Без uv: `python -m pip install --upgrade raccode`. Python из состава Linux может ответить `externally-managed-environment`, тогда возьмите uv или pipx.

Ставить пакет в окружение проверяемого проекта не нужно. Кое-что нужно там только [команде `tests`](tests-command.ru.md).

## Из клона

```bash
git clone https://github.com/di-mooon/raccode.git
cd raccode
uv tool install --force .
```

Ровно с теми версиями, с которыми идут тесты: `uv sync --locked --no-dev`, затем `uv run --no-dev raccode`. Без uv: `python -m pip install --upgrade .`

## Из файла или папки

Один файл wheel: `uv tool install --force <файл>`. Зависимости придут из обычного источника пакетов.

Можно собрать пакет и все его зависимости в одну папку. Собирайте в клоне, на той же операционной системе и той же версии Python, что на компьютерах, куда будете ставить:

```bash
python -m pip wheel --wheel-dir <папка> .
```

Поставить из неё:

```bash
uv tool install --force --no-index --find-links <папка> raccode
```

## Проверить установку

```bash
raccode --version
```

## Зависимости

Отдельно ничего ставить не нужно: всё приходит вместе с пакетом, около 100 МБ на диске. Подходящие версии названы границами в `pyproject.toml`, в списке `dependencies`; в `uv.lock` стоят точные версии, с которыми идут тесты.

| Пакет | Для чего | Без него | Лицензия |
|---|---|---|---|
| `tree-sitter`, `tree-sitter-javascript`, `tree-sitter-typescript` | разбор JavaScript и TypeScript | остаётся несколько простых проверок этих файлов; отчёт пишет `not checked` и называет пакеты | MIT |
| `PyYAML` | разбор файлов CI, compose и другого YAML | Dockerfile, файлы compose и CI, манифесты и скрипты не сравниваются с проектом; отчёт об этом говорит | MIT |
| `pyrefly` | граф проекта: кто вызывает функцию, кто пишет поле | поиск идёт по имени и находит чужие функции с тем же именем | MIT |
| `django-stubs`, `djangorestframework-stubs` | типы Django и Django REST Framework для графа; первый ставит и сам Django | в проектах на них граф знает меньше | MIT |
| `celery-types` | типы Celery для графа | в проектах с Celery граф знает меньше | Apache-2.0 |

Вместе с ними приходят другие: Django, `asgiref` и `sqlparse` (BSD), `django-stubs-ext` и `tomli` (MIT), `types-PyYAML` и `tzdata` (Apache-2.0), `typing-extensions` (PSF-2.0). `tomli` ставится только с Python 3.10, `tzdata` только в Windows.

Ни одна зависимость не скопирована в этот пакет. Каждая ставится из своего источника, под своей лицензией.

## Линтеры

Линтеров пакет не ставит. Он запускает те, что уже есть в проекте: ruff, flake8, ESLint, shellcheck, ansible-lint. Если линтера нет, об этом сказано в конце отчёта.

## Собрать пакет

```bash
uv build
```

Версия стоит в `__version__` файла `src/raccode/__init__.py`.
