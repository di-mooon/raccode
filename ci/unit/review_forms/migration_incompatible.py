"""Forms of the MIGRATION_INCOMPATIBLE sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <-
is reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED). The forms run as a whole-project review."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path files")
Form.__new__.__defaults__ = ("shop/migrations/0007_change.py", None)


MODELS = {"shop/models.py": "from django.db import models\n\n\nclass Coupon(models.Model):\n    code = models.CharField(max_length=9)\n"}

FORMS = [
    Form("MIGRATION_INCOMPATIBLE/remove-column", "naming: migrations.RemoveField with keywords", FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.RemoveField(model_name="order", name="note")]  # <-
'''),
    Form("MIGRATION_INCOMPATIBLE/remove-column", "arguments: positional model and field", FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.RemoveField("order", "note")]  # <-
'''),
    Form("MIGRATION_INCOMPATIBLE/remove-column", "receiver: RemoveField of a model the migration deletes is part of the DeleteModel", NOT_FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [
        migrations.RemoveField(model_name="githubproject", name="users"),  # <-
        migrations.DeleteModel(name="GithubProject"),
    ]
'''),
    Form("MIGRATION_INCOMPATIBLE/remove-column", "binding: RemoveField and AddField of the same field (a primary key swap)", NOT_FLAGGED, '''
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [
        migrations.RemoveField(model_name="review", name="id"),  # <-
        migrations.AddField(model_name="review", name="id", field=models.BigAutoField(primary_key=True)),
    ]
'''),
    Form("MIGRATION_INCOMPATIBLE/remove-column", "wrapping: state_operations of SeparateDatabaseAndState change no column", NOT_FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.SeparateDatabaseAndState(state_operations=[
        migrations.RemoveField(model_name="order", name="note"),  # <-
    ])]
'''),
    Form("MIGRATION_INCOMPATIBLE/remove-column", "wrapping: state_operations as the first argument", NOT_FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.SeparateDatabaseAndState([
        migrations.RemoveField(model_name="order", name="note"),  # <-
    ])]
'''),
    Form("MIGRATION_INCOMPATIBLE/remove-column", "binding: a squash replays migrations that ran", NOT_FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    replaces = [("shop", "0038_a"), ("shop", "0042_b")]
    operations = [migrations.RemoveField(model_name="provider", name="admin_contact")]  # <-
''', "shop/migrations/0038_squashed_0042.py"),
    Form("MIGRATION_INCOMPATIBLE/rename-column", "naming: RenameField", FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.RenameField(model_name="order", old_name="note", new_name="comment")]  # <-
'''),
    Form("MIGRATION_INCOMPATIBLE/rename-column", "binding: initial = True", NOT_FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    initial = True
    operations = [migrations.RenameField(model_name="order", old_name="note", new_name="comment")]  # <-
''', "shop/migrations/0001_initial.py"),
    Form("MIGRATION_INCOMPATIBLE/drop-table", "naming: DeleteModel of a model the code still defines", FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.DeleteModel(name="Coupon")]  # <-
''', "shop/migrations/0007_change.py", MODELS),
    Form("MIGRATION_INCOMPATIBLE/drop-table", "binding: whole-project review, no class of the code defines the model any more", NOT_FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.DeleteModel(name="BitbucketProject")]  # <-
''', "shop/migrations/0007_change.py", MODELS),
    Form("MIGRATION_INCOMPATIBLE/drop-table", "binding: DeleteModel and CreateModel of the same name (a redesign)", NOT_FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [
        migrations.DeleteModel(name="Coupon"),  # <-
        migrations.CreateModel(name="Coupon", fields=[]),
    ]
''', "shop/migrations/0007_change.py", MODELS),
    Form("MIGRATION_INCOMPATIBLE/rename-table", "naming: RenameModel", FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.RenameModel(old_name="Coupon", new_name="Voucher")]  # <-
'''),
    Form("MIGRATION_INCOMPATIBLE/rename-table", "naming: AlterModelTable", FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.AlterModelTable(name="objectchange", table="core_objectchange")]  # <-
'''),
    Form("MIGRATION_INCOMPATIBLE/rename-table", "wrapping: state_operations of SeparateDatabaseAndState", NOT_FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [migrations.SeparateDatabaseAndState(state_operations=[
        migrations.RenameModel(old_name="Coupon", new_name="Voucher"),  # <-
    ])]
'''),
    Form("MIGRATION_INCOMPATIBLE/remove-column", "wrapping: replaces built by an expression (a squash)", NOT_FLAGGED, '''
from django.db import migrations

from . import _squashed


class Migration(migrations.Migration):
    replaces = [("shop", "0020_labels")] + _squashed.replaces(SQUASHED, applied=True)
    dependencies = [("shop", "0006_x")]
    operations = [migrations.RemoveField(model_name="order", name="note")]  # <-
'''),
    Form("MIGRATION_INCOMPATIBLE/remove-column", "binding: safe = Safe.after_deploy() removes after the old code is gone", NOT_FLAGGED, '''
from django.db import migrations
from django_safemigrate import Safe


class Migration(migrations.Migration):
    safe = Safe.after_deploy()
    dependencies = [("shop", "0006_x")]
    operations = [migrations.RemoveField(model_name="order", name="note")]  # <-
'''),
    Form("MIGRATION_INCOMPATIBLE/remove-column", "binding: Safe.before_deploy() still breaks the old code", FLAGGED, '''
from django.db import migrations
from django_safemigrate import Safe


class Migration(migrations.Migration):
    safe = Safe.before_deploy()
    dependencies = [("shop", "0006_x")]
    operations = [migrations.RemoveField(model_name="order", name="note")]  # <-
'''),
    Form("MIGRATION_INCOMPATIBLE/remove-column", "wrapping: a migration of an app only the tests install", NOT_FLAGGED, '''
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("catalogue", "0001_initial")]
    operations = [migrations.RemoveField(model_name="product", name="status")]  # <-
''', "tests/_site/apps/catalogue/migrations/0002_auto.py"),
]

AXES = {
    "MIGRATION_INCOMPATIBLE/remove-column": {
        "iteration": "n/a: operations are a list, not a loop",
        "strings": "n/a: the texts are model and field names, compared in lower case",
        "async": "n/a: migrations are synchronous",
        "py2": "n/a: a migration that does not parse is not checked",
        "js": "n/a: Django migrations only",
    },
    "MIGRATION_INCOMPATIBLE/rename-column": {
        "receiver": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "arguments": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "iteration": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "strings": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "wrapping": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "async": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "py2": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "js": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
    },
    "MIGRATION_INCOMPATIBLE/drop-table": {
        "receiver": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "arguments": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "iteration": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "strings": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "wrapping": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "async": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "py2": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "js": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
    },
    "MIGRATION_INCOMPATIBLE/rename-table": {
        "receiver": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "arguments": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "iteration": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "binding": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "strings": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "async": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "py2": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
        "js": "n/a: the operation is matched by its name; the same reading of the operations list as remove-column",
    },
}
