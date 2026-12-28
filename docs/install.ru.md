# Установка

[English](install.md) | Русский

Нужен Python 3.10 или новее, а для проверки ветки ещё и git.

## Из PyPI

```bash
uv tool install raccode
```

[uv](https://docs.astral.sh/uv/getting-started/installation/) держит пакет как отдельную программу. Обновить потом: `uv tool upgrade raccode`.

Чтобы у всей команды была одна версия, назовите её в команде или добавьте пакет в зависимости разработки своего проекта:

```bash
uvx raccode@<версия>
uv add --dev raccode
```

Первая команда никогда не встречается с пакетами проекта. Вторая ставит raccode среди них, см. [с чем он уживается](#зависимости).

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

Отдельно ничего ставить не нужно: всё приходит вместе с пакетом, около 65 МБ на диске. У всего, от чего зависят находки, точная версия, общая для всех систем и для Python 3.10, 3.11, 3.12, 3.13 и 3.14. Только `tree-sitter` с Python 3.10 старше: новая версия его не поддерживает.

| Пакет | Версия | Для чего | Без него | Лицензия |
|---|---|---|---|---|
| `tree-sitter`, `tree-sitter-javascript`, `tree-sitter-typescript` | 0.27.0 (0.26.1 с Python 3.10), 0.25.0, 0.23.2 | разбор JavaScript и TypeScript | остаётся несколько простых проверок этих файлов; отчёт пишет `not checked` и называет пакеты | MIT |
| `PyYAML` | 6.0.1 или новее, ниже 7 | разбор файлов CI, compose и другого YAML | Dockerfile, файлы compose и CI, манифесты и скрипты не сравниваются с проектом; отчёт об этом говорит | MIT |
| `pyrefly` | 1.5.3 | граф проекта: кто вызывает функцию, кто пишет поле | поиск идёт по имени и находит чужие функции с тем же именем | MIT |

**Рядом с вашим проектом.** Django и Celery среди них нет, поэтому raccode уживается с любой их версией, а также с вашими `django-stubs`, `djangorestframework-stubs` и `celery-types`. В одно окружение не встают два случая: проект с другой версией `pyrefly` или `tree-sitter` и проект с PyYAML 5. Тогда берите `uv tool install raccode` или `uvx`: у программы будет своё окружение, а пакеты вашего проекта она всё равно видит.

Типы Django, Django REST Framework, Celery, PyYAML и `asgiref` лежат в самом пакете, в `raccode/stubs`: это копии `django-stubs` и `djangorestframework-stubs` (MIT), `celery-types` и `types-PyYAML` (Apache-2.0), `asgiref` (BSD-3-Clause). Версии названы в `stubs/versions.txt`, лицензии лежат в `stubs/licenses`. Все остальные пакеты ставятся из своего источника, под своей лицензией.

## Линтеры

Линтеров пакет не ставит. Он запускает те, что уже есть в проекте: ruff, flake8, ESLint, shellcheck. Если линтера нет, об этом сказано в конце отчёта.

## Собрать пакет

```bash
uv build
```

Версия стоит в `__version__` файла `src/raccode/__init__.py`.
