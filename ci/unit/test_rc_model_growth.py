"""Unit tests of model/growth.py: who creates rows of a table."""
import tempfile
import unittest
from pathlib import Path

from load_modules import load

rc_model = load("src/raccode/model/api.py")
growth = load("src/raccode/model/growth.py")


def project(case, files):
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    for name, text in files.items():
        path = Path(folder.name, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return rc_model.ProjectModel(folder.name, cache_dir=False)


MODELS = '''from django.db import models


class Kind(models.TextChoices):
    A = "a", "A"
    B = "b", "B"
    C = "c", "C"


class Tag(models.Model):
    name = models.CharField(max_length=5, unique=True)
    code = models.CharField(max_length=5, unique=True, null=True)


class Order(models.Model):
    number = models.IntegerField()
    year = models.IntegerField()
    tags = models.ManyToManyField(Tag)

    class Meta:
        unique_together = [("number", "year")]


class Line(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")
    position = models.IntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["order"], name="one", condition=models.Q(position=1)),
                       models.UniqueConstraint(fields=["order", "position"], name="two")]
'''
SETTINGS = "INSTALLED_APPS = ['shop']\nMIDDLEWARE = []\nLIMIT = 7\nHOSTS = ['a', 'b']\n"


class Growth(unittest.TestCase):
    def growth(self, name, **files):
        base = {"manage.py": "", "conf/__init__.py": "", "conf/settings.py": SETTINGS, "shop/__init__.py": "", "shop/models.py": MODELS}
        return growth.table_growth(project(self, {**base, **{file.replace("__", "/") + ".py": text for file, text in files.items()}}), "shop.models." + name)

    def test_kinds(self):
        head = "from .models import Order, Tag\n"
        api = "from rest_framework.decorators import api_view\n" + head + "\n\n@api_view(['POST'])\ndef add(request):\n    {}\n"
        for files, expected in (
                ({}, None),
                ({"shop__admin": "from django.contrib import admin\n" + head + "admin.site.register(Tag)\n"}, "reference"),
                ({"shop__migrations__0002_x": "def fill(apps, schema):\n    apps.get_model('shop', 'Tag').objects.create(name='a')\n"}, "reference"),
                ({"shop__views": api.format("Tag.objects.create(name='a')")}, "grows"),
                ({"shop__views": api.format("make()") + "\n\ndef make():\n    Tag(name='a').save()\n"}, "grows"),
                ({"shop__views": api.format("Tag(name='a')")}, None),
                ({"shop__views": api.format("Order.objects.create(number=1)")}, None),
                ({"shop__tasks": "from celery import shared_task\n" + head + "\n\n@shared_task\ndef t(name):\n    Tag.objects.get_or_create(name=name)\n"}, "grows"),
                ({"shop__util": head + "\n\ndef make():\n    Tag.objects.create(name='a')\n"}, None),
                ({"shop__tests__test_a": head + "\n\ndef test_a():\n    Tag.objects.create(name='a')\n"}, None),
                ({"shop__admin": "from django.contrib import admin\n" + head + "admin.site.register(Tag)\n",
                  "shop__any": "def copy(model):\n    model.objects.create(name='a')\n"}, None)):
            with self.subTest(str(files)):
                self.assertEqual(self.growth("Tag", **files).kind, expected)

    def test_no_reference_table_when_a_request_may_make_rows(self):
        head = ("from django import forms\nfrom django.apps import apps\nfrom rest_framework import generics, serializers, viewsets\nfrom . import models\nfrom .models import Order, Tag\n\n\n"
                "class TagSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Tag\n        fields = ['name']\n\n\nclass TagForm(forms.ModelForm):\n    class Meta:\n"
                "        model = Tag\n        fields = ['name']\n\n\n")
        admin = "from django.contrib import admin\nfrom .models import Tag\nadmin.site.register(Tag)\n"
        for code, expected in (
                ("", "reference"), ("def v(request):\n    print(Tag.objects.count(), isinstance(request, Tag))\n", "reference"),
                ("def v(request):\n    TagSerializer(Tag.objects.all(), many=True)\n", "reference"),
                ("def v(request):\n    TagForm(request.POST).save()\n", None), ("def v(request):\n    TagSerializer(data=request.POST).save()\n", None),
                ("class V(generics.CreateAPIView):\n    serializer_class = TagSerializer\n    def create(self, request):\n        return super().create(request)\n", "grows"),
                ("class V(viewsets.ModelViewSet):\n    queryset = Tag.objects.all()\n    serializer_class = TagSerializer\n    http_method_names = ['get']\n", "reference"),
                ("MAKERS = {'tag': Tag}\n", None), ("class A:\n    target = Tag\n", None), ("T = Tag\n", None), ("def v(request, k):\n    getattr(models, k)(name='a').save()\n", None),
                ("def v(request):\n    apps.get_model('shop', 'Tag')(name='a').save()\n", None), ("def v(request, m):\n    m.create(name='a')\n", None),
                ("def v(request, m):\n    m.create(other='a')\n", "reference"), ("def v(cursor):\n    cursor.execute('insert into shop_tag (name) values (1)')\n", None),
                ("def v(cursor):\n    cursor.execute('insert into shop_order (number) values (1)')\n", "reference"), ("USED = 'shop.Tag'\n", None)):
            with self.subTest(code):
                found = self.growth("Tag", shop__admin=admin, shop__api=head + code).kind
                self.assertIn(found, (expected, "grows") if expected is None else (expected,))

    HEAD = ("import uuid\nfrom django import forms\nfrom django.contrib.auth.decorators import user_passes_test\nfrom django.core.management import call_command\n"
            "from rest_framework import generics, permissions, serializers, viewsets\nfrom rest_framework.decorators import api_view\nfrom .models import Order, Tag\n\n\n"
            "class TagSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Tag\n        fields = ['name']\n\n\n")
    ADMIN = "from django.contrib import admin\nfrom .models import Tag\nadmin.site.register(Tag)\n"

    def test_creation_written_over_several_lines(self):
        """A file is parsed only when its text may create rows: a line break must not hide the creation, else the table looks like reference data."""
        command = ("from django.core.management.base import BaseCommand\nfrom shop.models import Tag\n\n\nclass Command(BaseCommand):\n    def handle(self, *args, **options):\n"
                   "        Tag.objects.create(name='a')\n")
        fill = {"shop/management/__init__.py": "", "shop/management/commands/__init__.py": "", "shop/management/commands/fill.py": command}
        self.assertEqual(self.growth("Tag", **fill).kind, "reference")
        make = "    maker(name='x').save()\n"
        for code in ("    maker = (\n        row._meta.get_field('tags')\n        .related_model\n    )\n" + make, "    maker = (\n        # the same class\n        type(row)\n    )\n" + make,
                     "    (\n        row.pk,\n        row.name,\n    ) = None, 'x'\n    row.save()\n", "    row.pk \\\n        = None\n    row.save()\n"):
            with self.subTest(code):
                self.assertIsNone(self.growth("Tag", **fill, **{"shop/work.py": "def copy(row):\n" + code}).kind)

    def test_rows_made_without_a_plain_create(self):
        post = "@api_view(['POST'])\ndef add(request):\n    {}\n"
        for code in ("tag = Tag.objects.get(pk=1); tag.pk = uuid.uuid4(); tag.save()", "tag = Tag.objects.get(pk=1); tag._state.adding = True; tag.save()", "TagSerializer().create(request.data)",
                     "Tag.objects.get_or_create(name__iexact=request.data['n'], defaults={'name': 'a'})", "globals()[request.data['k']](name='a').save()", "call_command('loaddata', 'tags')",
                     "cursor.execute('INSERT INTO ' + Tag._meta.db_table + ' (name) VALUES (1)')", "cursor.execute('INSERT OR IGNORE INTO shop_tag (name) VALUES (1)')",
                     "cursor.execute('REPLACE INTO shop_tag (name) VALUES (1)')", "frame.to_sql('shop_tag', engine)"):
            with self.subTest(code):
                self.assertNotEqual(self.growth("Tag", shop__admin=self.ADMIN, shop__api=self.HEAD + post.format(code)).kind, "reference")
        nested = "class OrderSerializer(serializers.ModelSerializer):\n    tags = TagSerializer(many=True)\n\n    def create(self, data):\n        return self.fields['tags'].create(data['tags'])\n"
        self.assertNotEqual(self.growth("Tag", shop__admin=self.ADMIN, shop__api=self.HEAD + nested).kind, "reference")
        own = self.HEAD.rstrip() + "\n\n    def create(self, data):\n        return super().create(data)\n"
        self.assertEqual(self.growth("Tag", shop__admin=self.ADMIN, shop__api=own).kind, "reference")
        site = self.ADMIN + "\n\nclass Site(admin.AdminSite):\n    def has_permission(self, request):\n        return True\n"
        self.assertIsNone(self.growth("Tag", shop__admin=site).kind)

    def test_object_that_is_not_saved(self):
        post = "@api_view(['POST'])\ndef add(request):\n    {}\n"
        for code, expected in (("tag = Tag(name='a'); names = set(); names.add(tag.name)", None), ("tag = Tag(name='a'); Order.objects.get(pk=1).save()", None), ("tag = Tag(name='a'); tag.save()", "grows"),
                               ("Tag.objects.bulk_create([Tag(name=name) for name in 'ab'])", "grows"), ("rows = []; rows.append(Tag(name='a')); Tag.objects.bulk_create(rows)", "grows")):
            with self.subTest(code):
                self.assertEqual(self.growth("Tag", shop__api=self.HEAD + post.format(code)).kind, expected)
        view = "class V(viewsets.ModelViewSet):\n    queryset = Tag.objects.all()\n    serializer_class = TagSerializer\n\n    def perform_create(self, serializer):\n        {}\n"
        for code, expected in (("serializer.save(code='a')", "grows"), ("Order.objects.get(pk=1).save()", None)):
            with self.subTest(code):
                self.assertEqual(self.growth("Tag", shop__api=self.HEAD + view.format(code)).kind, expected)
        old = self.HEAD.rstrip() + "\n\n    def create(self, data):\n        return Tag.objects.first()\n\n\n" + view.format("serializer.save()")
        self.assertIsNone(self.growth("Tag", shop__api=old).kind)

    def test_requests_of_the_staff(self):
        view = "class V(generics.CreateAPIView):\n    serializer_class = TagSerializer\n    permission_classes = [{}]\n"
        staff = "class Staff(permissions.BasePermission):\n    def has_permission(self, request, view):\n        return request.user.is_staff\n\n\n"
        for code, expected in ((view.format("permissions.IsAdminUser"), "reference"), (view.format("permissions.IsAuthenticated"), "grows"), (staff + view.format("Staff"), None),
                               ("class Own(permissions.IsAdminUser):\n    message = 'no'\n\n\n" + view.format("Own"), "reference"),
                               ("@user_passes_test(lambda user: user.is_staff)\ndef add(request):\n    Tag.objects.create(name='a')\n", None),
                               ("@api_view(['POST'])\ndef add(request):\n    if not request.user.is_staff:\n        raise ValueError\n    Tag.objects.create(name='a')\n", None),
                               ("@api_view(['POST'])\ndef add(request):\n    Tag.objects.create(name='a')\n", "grows")):
            with self.subTest(code):
                self.assertEqual(self.growth("Tag", shop__admin=self.ADMIN, shop__api=self.HEAD + code).kind, expected)

    def test_view_that_saves_a_serializer(self):
        found = self.growth("Tag", shop__api=(
            "from rest_framework import serializers, viewsets\nfrom .models import Tag\n\n\nclass TagSerializer(serializers.ModelSerializer):\n    class Meta:\n"
            "        model = Tag\n        fields = ['name']\n\n\nclass TagViewSet(viewsets.ModelViewSet):\n    queryset = Tag.objects.all()\n    serializer_class = TagSerializer\n"))
        self.assertEqual((found.kind, [(place.how, place.file) for place in found.places]), ("grows", [("serializer", "shop/api.py")]))

    def kind(self, code, **files):
        return self.growth("Tag", shop__admin=self.ADMIN, shop__api=self.HEAD + code, **files).kind

    def test_object_that_may_be_missing(self):
        """A form or a serializer without its object makes a new row."""
        form = "class TagForm(forms.ModelForm):\n    class Meta:\n        model = Tag\n        fields = ['name']\n\n\ndef edit(request, pk):\n    tag = {}\n    TagForm(request.POST, instance=tag).save()\n"
        serializer = "def edit(request, pk):\n    tag = {}\n    made = TagSerializer(tag, data=request.data)\n    made.save()\n"
        for text, expected in (("Tag.objects.get(pk=pk)", "reference"), ("Tag.objects.filter(pk=pk).first()", None), ("Tag.objects.get(pk=pk) if pk else None", None), ("find(pk)", None)):
            for code in (form, serializer):
                with self.subTest(code.format(text)):
                    self.assertEqual(self.kind(code.format(text)), expected)
        view = "from django.views.generic import UpdateView\nfrom django.views.generic.edit import ModelFormMixin, ProcessFormView\n\n\nclass V({}):\n    model = Tag\n    fields = ['name']\n{}"
        own = "\n    def get_object(self, queryset=None):\n        return Tag.objects.filter(pk=1).first()\n"
        for code, expected in ((view.format("UpdateView", ""), "reference"), (view.format("UpdateView", own), None), (view.format("ModelFormMixin, ProcessFormView", ""), None)):
            with self.subTest(code):
                self.assertEqual(self.kind(code), expected)

    def test_creation_somebody_else_calls(self):
        for line in ("sync_to_async(Tag.objects.create)(name=request.data['n'])", "make = Tag.objects.create", "pool.submit(Tag.objects.create, name='a')", "cursor.copy_from(file, 'shop_tag')"):
            with self.subTest(line):
                self.assertIsNone(self.kind("def add(request, pool, cursor, file):\n    " + line + "\n"))
        trigger = "SQL = 'CREATE TRIGGER t AFTER INSERT ON shop_order BEGIN INSERT INTO shop_tag (name) VALUES (1); END'\n"
        self.assertIsNone(self.kind("", shop__migrations__0002_x=trigger))

    def test_table_that_stays_small(self):
        """A key that the code fixes makes one row, however often a request comes."""
        head = "@api_view(['POST'])\ndef add(request):\n    "
        for line, expected in (("Tag.objects.get_or_create(pk=1)", "reference"), ("Tag.objects.first() or Tag.objects.create(name='a')", "reference"),
                               ("[Tag.objects.update_or_create(name=name) for name in 'ab']", "grows"), ("for name in ('a', 'b'):\n        Tag.objects.update_or_create(name=name)", "reference"),
                               ("Tag.objects.get_or_create(name=request.data['n'])", "grows"), ("Tag.objects.filter(name=request.data['n']).first() or Tag.objects.create(name=request.data['n'])", "grows")):
            with self.subTest(line):
                self.assertEqual(self.kind(head + line + "\n"), expected)

    def test_signals(self):
        code = "from django.db.models.signals import post_migrate, post_save\nfrom django.dispatch import receiver\n\n\n@receiver({})\ndef fill(sender, **more):\n    Tag.objects.create(name=str(sender))\n"
        admin = self.ADMIN + "from .models import Order\nadmin.site.register(Order)\n"
        makes = "\n\n@api_view(['POST'])\ndef add(request):\n    Order.objects.create(number=1)\n"
        for text, more, expected in (("post_migrate", "", "reference"), ("post_save, sender=Order", "", None), ("post_save, sender=Order", makes, "grows")):
            with self.subTest(text + more):
                self.assertEqual(self.growth("Tag", shop__admin=admin, shop__api=self.HEAD + code.format(text) + more).kind, expected)

    def test_ways_to_the_view(self):
        view = "class V(viewsets.ModelViewSet):\n    queryset = Tag.objects.all()\n    serializer_class = TagSerializer\n"
        urls = "from django.urls import path\nfrom . import api\nurlpatterns = [path('x', {})]\n"
        for route, expected in (("api.V.as_view({'get': 'list', 'post': 'create'})", "grows"), ("api.other", None)):
            with self.subTest(route):
                self.assertEqual(self.kind(view, shop__urls=urls.format(route)), expected)
        guard = "def only_staff(user):\n    if not user.is_staff:\n        raise ValueError\n\n\n@api_view(['POST'])\ndef add(request):\n    only_staff(request.user)\n    Tag.objects.create(name=request.data['n'])\n"
        self.assertIsNone(self.kind(guard))

    def test_signals_one_after_another(self):
        """The answer does not hang on the table that is asked about first, and a chain is as open as its start."""
        names = ["A", "B", "C", "D"]
        models = "from django.db import models\n" + "".join("\n\nclass {}(models.Model):\n    number = models.IntegerField()\n".format(name) for name in names)
        signal = "\n\n@receiver(post_save, sender={0})\ndef {0}_{1}(sender, instance, created, **more):\n    {1}.objects.create(number=1)\n"
        head = "from django.db.models.signals import post_save\nfrom django.dispatch import receiver\nfrom .models import A, B, C, D\n"
        view = "from rest_framework.decorators import api_view\nfrom .models import A, B, C, D\n\n\n@api_view(['POST'])\ndef add(request):\n    {}.objects.create(number=1)\n"
        for ways, start, growing in (("AB BC", None, ""), ("AB BC", "A", "ABC"), ("BA DB BD CD", "C", "ABCD"), ("BA DB BD", None, "")):
            files = {"conf/__init__.py": "", "conf/settings.py": SETTINGS, "shop/__init__.py": "", "shop/models.py": models, "shop/signals.py": head + "".join(signal.format(*way) for way in ways.split()),
                     "shop/admin.py": "from django.contrib import admin\nfrom .models import A\nadmin.site.register(A)\n", "shop/api.py": view.format(start) if start else ""}
            for order in (names, names[::-1], ["B", "D", "A", "C"]):
                with self.subTest((ways, start, order)):
                    model = project(self, files)
                    self.assertEqual({name for name in order if growth.table_growth(model, "shop.models." + name).kind == "grows"}, set(growing))

    def test_files_that_cannot_be_read(self):
        """A template, a fixture and an .sql file that are links to nothing: the review goes on with the others."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        files = {"conf/__init__.py": "", "conf/settings.py": SETTINGS, "shop/__init__.py": "", "shop/fixtures/b.json": '[{"model": "shop.a"}]', "sql/b.sql": "INSERT INTO shop_a VALUES (1);",
                 "shop/models.py": "from django.db import models\n\n\nclass A(models.Model):\n    number = models.IntegerField()\n\n    def shown(self):\n        return self.number\n",
                 "shop/load.py": "def load(cursor):\n    cursor.execute(open('sql/b.sql').read())\n", "shop/templates/b.html": "{{ item.shown }}"}
        for name, text in files.items():
            path = Path(folder.name, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        for name in ("shop/fixtures/a.json", "sql/a.sql", "shop/templates/a.html"):
            try:
                Path(folder.name, name).symlink_to("missing")
            except OSError:
                self.skipTest("no right to make links here")
        model = rc_model.ProjectModel(folder.name, cache_dir=False)
        creations = growth._Creations(model)
        self.assertEqual([place.how for place in creations.places["shop.models.A"]], ["fixture"])
        self.assertEqual(creations.inserts, ["shop_a"])
        self.assertTrue(growth.reach_of(model).other_ways(model.function_info("shop.models.A.shown"), []))


if __name__ == "__main__":
    unittest.main()
