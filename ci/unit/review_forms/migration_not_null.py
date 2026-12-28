"""Forms of the MIGRATION_NOT_NULL sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED). files= holds other migrations of the app."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path files")
Form.__new__.__defaults__ = ("shop/migrations/0007_order_code.py", None)


INITIAL = '''from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    operations = [migrations.CreateModel(name="Basket", fields=[]), migrations.CreateModel(name="Line", fields=[])]
'''

FORMS = [
    Form("MIGRATION_NOT_NULL/field-no-default", "naming: AddField with field= of a CharField", FLAGGED, '''
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [
        migrations.AddField(model_name="order", name="code", field=models.CharField(max_length=10)),  # <-
    ]
'''),
    Form("MIGRATION_NOT_NULL/field-no-default", "arguments: the field as the third argument", FLAGGED, '''
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [
        migrations.AddField("order", "count", models.IntegerField()),  # <-
    ]
'''),
    Form("MIGRATION_NOT_NULL/field-no-default", "arguments: null='True' as a text", NOT_FLAGGED, '''
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [
        migrations.AddField("order", "count", models.IntegerField(null="True")),  # <-
    ]
'''),
    Form("MIGRATION_NOT_NULL/field-no-default", "arguments: db_default", NOT_FLAGGED, '''
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [
        migrations.AddField("order", "count", models.IntegerField(db_default=0)),  # <-
    ]
'''),
    Form("MIGRATION_NOT_NULL/field-no-default", "naming: TaggableManager is a many-to-many table, no column", NOT_FLAGGED, '''
import taggit.managers
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [
        migrations.AddField(model_name="rack", name="tags", field=taggit.managers.TaggableManager(through="extras.TaggedItem", to="extras.Tag")),  # <-
    ]
'''),
    Form("MIGRATION_NOT_NULL/field-no-default", "naming: BigAutoField takes its values from a sequence", NOT_FLAGGED, '''
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [
        migrations.RemoveField(model_name="review", name="id"),
        migrations.AddField(model_name="review", name="id", field=models.BigAutoField(primary_key=True, serialize=False)),  # <-
    ]
'''),
    Form("MIGRATION_NOT_NULL/field-no-default", "receiver: the model is created in the same migration", NOT_FLAGGED, '''
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [
        migrations.CreateModel(name="Order", fields=[]),
        migrations.AddField(model_name="order", name="code", field=models.CharField(max_length=10)),  # <-
    ]
'''),
    Form("MIGRATION_NOT_NULL/field-no-default", "wrapping: inside state_operations of SeparateDatabaseAndState", NOT_FLAGGED, '''
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [
        migrations.SeparateDatabaseAndState(state_operations=[
            migrations.AddField(model_name="order", name="code", field=models.CharField(max_length=10)),  # <-
        ]),
    ]
'''),
    Form("MIGRATION_NOT_NULL/field-no-default", "wrapping: inside database_operations of SeparateDatabaseAndState", FLAGGED, '''
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [
        migrations.SeparateDatabaseAndState(database_operations=[
            migrations.AddField(model_name="order", name="code", field=models.CharField(max_length=10)),  # <-
        ]),
    ]
'''),
    Form("MIGRATION_NOT_NULL/field-no-default", "binding: initial = True, the tables are new", NOT_FLAGGED, '''
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    replaces = []
    dependencies = [("pivots", "0001_1_initial")]
    operations = [
        migrations.AddField(model_name="pivotconfig", name="playbook", field=models.CharField(max_length=10)),  # <-
    ]
''', "shop/migrations/0001_2_initial_squashed.py"),
    Form("MIGRATION_NOT_NULL/field-no-default", "binding: a squash (replaces = [...]) replays migrations that ran", NOT_FLAGGED, '''
from django.db import migrations, models


class Migration(migrations.Migration):
    replaces = [("shop", "0002_a"), ("shop", "0003_b")]
    dependencies = [("shop", "0001_initial")]
    operations = [
        migrations.AddField(model_name="order", name="code", field=models.CharField(max_length=10)),  # <-
    ]
''', "shop/migrations/0002_squashed_0003.py"),
    Form("MIGRATION_NOT_NULL/foreign-key-no-default", "naming: AddField of a ForeignKey", FLAGGED, '''
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [
        migrations.AddField(model_name="line", name="basket", field=models.ForeignKey(to="shop.Basket", on_delete=models.CASCADE)),  # <-
    ]
'''),
    Form("MIGRATION_NOT_NULL/foreign-key-no-default", "naming: OneToOneField", FLAGGED, '''
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [
        migrations.AddField("profile", "user", models.OneToOneField(to="auth.User", on_delete=models.CASCADE)),  # <-
    ]
'''),
    Form("MIGRATION_NOT_NULL/foreign-key-no-default", "binding: 0002_auto split off 0001_initial (every dependency initial, the model created there)", NOT_FLAGGED, '''
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial"), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.AddField(model_name="line", name="basket", field=models.ForeignKey(to="shop.Basket", on_delete=models.CASCADE)),  # <-
    ]
''', "shop/migrations/0002_auto_20140827_1705.py", {"shop/migrations/0001_initial.py": INITIAL}),
    Form("MIGRATION_NOT_NULL/foreign-key-no-default", "binding: a later migration on a model of 0001_initial with other dependencies", FLAGGED, '''
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial"), ("shop", "0005_coupon")]
    operations = [
        migrations.AddField(model_name="line", name="basket", field=models.ForeignKey(to="shop.Basket", on_delete=models.CASCADE)),  # <-
    ]
''', "shop/migrations/0006_line_basket.py", {"shop/migrations/0001_initial.py": INITIAL}),
    Form("MIGRATION_NOT_NULL/foreign-key-no-default", "arguments: null=True", NOT_FLAGGED, '''
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0006_x")]
    operations = [
        migrations.AddField(model_name="line", name="basket", field=models.ForeignKey(to="shop.Basket", null=True, on_delete=models.SET_NULL)),  # <-
    ]
'''),
]

AXES = {
    "MIGRATION_NOT_NULL/field-no-default": {
        "iteration": "n/a: operations are a list, not a loop",
        "strings": "n/a: the texts are model and field names; null='True' is in arguments",
        "async": "n/a: migrations are synchronous",
        "py2": "n/a: a migration that does not parse is not checked",
        "js": "n/a: Django migrations only",
    },
    "MIGRATION_NOT_NULL/foreign-key-no-default": {
        "receiver": "n/a: the same model reading as field-no-default",
        "iteration": "n/a: operations are a list, not a loop",
        "strings": "n/a: the texts are model and field names",
        "wrapping": "n/a: the same SeparateDatabaseAndState reading as field-no-default",
        "async": "n/a: migrations are synchronous",
        "py2": "n/a: a migration that does not parse is not checked",
        "js": "n/a: Django migrations only",
    },
}
