"""Forms of the MIGRATION_NO_REVERSE sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED)."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path files")
Form.__new__.__defaults__ = ("shop/migrations/0007_fill_codes.py", None)

FORMS = [
    Form("MIGRATION_NO_REVERSE/run-python-no-reverse", "naming: migrations.RunPython(forward)", FLAGGED, '''
from django.db import migrations


def fill(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.RunPython(fill)]  # <-
'''),
    Form("MIGRATION_NO_REVERSE/run-python-no-reverse", "naming: RunPython imported by name, code= keyword", FLAGGED, '''
from django.db import migrations
from django.db.migrations import RunPython


def fill(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [RunPython(code=fill)]  # <-
'''),
    Form("MIGRATION_NO_REVERSE/run-python-no-reverse", "arguments: the reverse as the second argument", NOT_FLAGGED, '''
from django.db import migrations


def fill(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]  # <-
'''),
    Form("MIGRATION_NO_REVERSE/run-python-no-reverse", "arguments: reverse_code=", NOT_FLAGGED, '''
from django.db import migrations


def fill(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.RunPython(fill, reverse_code=fill)]  # <-
'''),
    Form("MIGRATION_NO_REVERSE/run-python-no-reverse", "arguments: *make_pair(...) unpacks forward and backward", NOT_FLAGGED, '''
from django.db import migrations

from shop.sql import make_sql_migration


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.RunPython(*make_sql_migration("CREATE INDEX", "DROP INDEX"))]  # <-
'''),
    Form("MIGRATION_NO_REVERSE/run-python-no-reverse", "arguments: **options may hold reverse_code", NOT_FLAGGED, '''
from django.db import migrations

from shop.sql import options


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.RunPython(**options)]  # <-
'''),
    Form("MIGRATION_NO_REVERSE/run-python-no-reverse", "binding: 0001_initial is rolled back only with the whole app", NOT_FLAGGED, '''
from django.db import migrations


def initial_user(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    operations = [migrations.RunPython(initial_user)]  # <-
''', "shop/migrations/0001_initial.py"),
    Form("MIGRATION_NO_REVERSE/run-python-no-reverse", "binding: a module _squashed_30.py Django never loads as a migration", NOT_FLAGGED, '''
from django.db import migrations


def set_current_apps(apps, schema_editor):
    pass


SQUASHED_30 = {"0030_x": [migrations.RunPython(set_current_apps)]}  # <-
''', "shop/migrations/_squashed_30.py"),
    Form("MIGRATION_NO_REVERSE/run-python-no-reverse", "binding: a squash replays migrations that ran", NOT_FLAGGED, '''
from django.db import migrations


def fill(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    replaces = [("shop", "0002_a"), ("shop", "0003_b")]
    operations = [migrations.RunPython(fill)]  # <-
''', "shop/migrations/0002_squashed_0003.py"),
    Form("MIGRATION_NO_REVERSE/run-python-no-reverse", "iteration: one finding per RunPython of the list", FLAGGED, '''
from django.db import migrations


def one(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.RunPython(one), migrations.RunPython(one)]  # <-
'''),
    Form("MIGRATION_NO_REVERSE/run-sql-no-reverse", "naming: RunSQL(sql)", FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.RunSQL("ALTER TABLE a RENAME TO b")]  # <-
'''),
    Form("MIGRATION_NO_REVERSE/run-sql-no-reverse", "strings: a list of statements", FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.RunSQL(["ALTER SEQUENCE a_seq RENAME TO b_seq"])]  # <-
'''),
    Form("MIGRATION_NO_REVERSE/run-sql-no-reverse", "arguments: reverse_sql=", NOT_FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.RunSQL("ALTER TABLE a RENAME TO b", reverse_sql="ALTER TABLE b RENAME TO a")]  # <-
'''),
    Form("MIGRATION_NO_REVERSE/run-sql-no-reverse", "wrapping: database_operations of SeparateDatabaseAndState still run", FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.SeparateDatabaseAndState(database_operations=[
        migrations.RunSQL("ALTER TABLE a RENAME TO b"),  # <-
    ])]
'''),
]

AXES = {
    "MIGRATION_NO_REVERSE/run-python-no-reverse": {
        "receiver": "n/a: RunPython is matched by its name, migrations.RunPython and RunPython alike",
        "strings": "n/a: RunPython takes functions, not texts",
        "wrapping": "n/a: the same reading of the operations list as run-sql-no-reverse",
        "async": "n/a: migrations are synchronous",
        "py2": "n/a: a migration that does not parse is not checked",
        "js": "n/a: Django migrations only",
    },
    "MIGRATION_NO_REVERSE/run-sql-no-reverse": {
        "receiver": "n/a: RunSQL is matched by its name",
        "iteration": "n/a: the same reading of the operations list as run-python-no-reverse",
        "binding": "n/a: the same initial, squash and _module reading as run-python-no-reverse",
        "async": "n/a: migrations are synchronous",
        "py2": "n/a: a migration that does not parse is not checked",
        "js": "n/a: Django migrations only",
    },
}
