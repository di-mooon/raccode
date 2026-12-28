"""A part of test_review_checks__drf.py: queries in the rows of serializers."""
import unittest
from unittest import mock

from test_review_checks__noise import ReviewCase, dedent

from raccode.core import Finding
from raccode.rules.drf import tell_each_view_once
from test_review_checks__drf import MODELS, SERIALIZERS, SETTINGS, VIEW_HEADER


class DrfNPlusOneTestCase(ReviewCase):
    def view_codes(self, views, extra=None):
        base = {"shop/settings.py": SETTINGS, "shop/models.py": MODELS, "shop/serializers.py": SERIALIZERS}
        base.update(extra or {})   # the files the view relies on are committed: git grep reads tracked files
        return self.codes(self.run_checks({"shop/views.py": VIEW_HEADER + dedent(views)}, base=base), "shop/views.py")

    def advice(self, views, extra=None):
        self.view_codes(views, extra)
        return [line.partition(" Fix: ")[2].partition(". Rule: ")[0] for line in self.output.splitlines() if "[DRF_N_PLUS_ONE]" in line]

    ROW_VALUE_SERIALIZER = """
    from rest_framework import serializers

    from shop.models import Item
    from shop.serializers import KindSerializer


    class ItemWithSimilarSerializer(serializers.ModelSerializer):
        similar_kinds = KindSerializer(many=True)

        class Meta:
            model = Item
            fields = ["id", "similar_kinds"]
    """
    ROW_VALUE_VIEW = """
        from shop.extra import ItemWithSimilarSerializer


        class ItemSimilarViewSet(viewsets.ModelViewSet):
            serializer_class = ItemWithSimilarSerializer

            def get_queryset(self):
                rows = Item.objects.select_related("kind")
                for row in rows:
                    row.similar_kinds = [row.kind]
                return rows
        """


class DrfNPlusOneTest(DrfNPlusOneTestCase):
    def test_plain_queryset_with_nested_relation_is_reported(self):
        codes = self.view_codes("""

            class ItemViewSet(viewsets.ModelViewSet):
                queryset = Item.objects.all()
                serializer_class = ItemSerializer
            """)
        self.assertIn("DRF_N_PLUS_ONE", codes, self.output)

    def test_the_advice_names_the_whole_manager(self):
        for name, start in (("a module", "models.Item.objects"), ("a manager of the project", "Item.shown")):
            with self.subTest(name):
                self.assertEqual(["queryset = {}.select_related('kind')".format(start)], self.advice("""
                    from shop import models


                    class ItemViewSet(viewsets.ModelViewSet):
                        queryset = {}.filter(name="a").all()
                        serializer_class = ItemSerializer
                    """.format(start)), self.output)

    def test_rows_read_by_a_manager_are_prefetched(self):
        """select_related over many rows raises FieldError; a column called count of one related object is loaded by it."""
        serializer = """
            from rest_framework import serializers

            from shop.models import Item


            class ItemSerializer(serializers.ModelSerializer):
                amount = serializers.IntegerField(source="{}", read_only=True)

                class Meta:
                    model = Item
                    fields = ["id", "amount"]


            class ItemDepthSerializer(ItemSerializer):
                pass


            class KindDepthSerializer(ItemSerializer):
                pass


            class PreferenceSerializer(ItemSerializer):
                pass
            """
        view = """
            class ItemViewSet(viewsets.ModelViewSet):
                queryset = Item.objects.all()
                serializer_class = ItemSerializer
            """
        for source, expected in (("tags.count", "prefetch_related('tags')"), ("kind.count", "select_related('kind')")):
            with self.subTest(source):
                advice = self.advice(view, {"shop/serializers.py": dedent(serializer.format(source))})
                self.assertEqual(["queryset = Item.objects." + expected], advice, self.output)

    def test_the_advice_names_the_queryset_that_is_read(self):
        view = """
            {}

            class ItemViewSet({}viewsets.ModelViewSet):
                queryset = Item.objects.all()
                serializer_class = ItemSerializer
            {}
            """
        own = "\n                def get_queryset(self):\n                    return {}"
        named = {"shop/named.py": "from shop.models import Item\n\n\nclass Named:\n    def get_queryset(self):\n        return Item.objects.exclude(name='')\n"}
        attribute = "queryset = Item.objects.select_related('kind')"
        for name, code, expected in (
                ("replaced", view.format("", "", own.format("Item.objects.exclude(name='')")), "add select_related('kind') to the queryset in get_queryset"),
                ("replaced by a base", view.format("from shop.named import Named", "Named, ", ""), "add select_related('kind') to the queryset in Named.get_queryset"),
                ("super() reads it", view.format("", "", own.format("super().get_queryset().exclude(name='')")), attribute),
                ("read by its name", view.format("", "", own.format("self.queryset.exclude(name='')")), attribute)):
            with self.subTest(name):
                self.assertEqual([expected], self.advice(code, named), self.output)

    def test_a_view_and_its_serializer_tell_it_once(self):
        serializers = {"shop/serializers.py": SERIALIZERS}
        view = VIEW_HEADER + dedent("""

            class ItemViewSet(viewsets.ModelViewSet):
                queryset = Item.objects.all()
                serializer_class = ItemSerializer
            """)
        base = {"shop/settings.py": SETTINGS, "shop/models.py": MODELS}
        own_field = SERIALIZERS.replace("    kind = KindSerializer()\n", "    kind = serializers.CharField(source='kind.name')\n", 1)
        method = view + "\n    def get_queryset(self):\n        return Item.objects.exclude(name='')\n"
        for name, changed, old, file_path in (("both are changed", {**serializers, "shop/views.py": view}, base, "shop/views.py"),
                                              ("get_queryset gives the rows", {**serializers, "shop/views.py": method}, base, "shop/views.py"),
                                              ("the field itself reads", {"shop/serializers.py": own_field, "shop/views.py": method}, base, "shop/serializers.py"),
                                              ("only the serializer", serializers, {**base, "shop/views.py": view}, "shop/serializers.py")):
            with self.subTest(name):
                self.run_checks(changed, base=old)
                told = [line.split(":")[0].strip() for line in self.output.splitlines() if "[DRF_N_PLUS_ONE]" in line]
                self.assertEqual([file_path], told, self.output)

    def test_a_relation_only_one_side_names_is_not_lost(self):
        def told(view_text, serializer_text):
            view = Finding(("CHECK", "shop/views.py", 9, "DRF_N_PLUS_ONE", "ItemViewSet uses ItemSerializer, which reads {}".format(view_text),
                            "add it to the queryset in get_queryset"), sub_rule="view-queryset")
            serializer = Finding(("CHECK", "shop/serializers.py", 5, "DRF_N_PLUS_ONE", "ItemSerializer now reads {}".format(serializer_text), ""),
                                 sub_rule="serializer-changed")
            findings = mock.Mock(findings=[view, serializer])
            tell_each_view_once(findings, mock.Mock(serializers_by_name={"ItemSerializer": [("", 1, [{"name": "tags", "many": True, "serializer": "TagSerializer"}])]}))
            return [finding[1] for finding in findings.findings]
        view, serializer = "{}; the queryset does not load them: one query per row.{}", "{}; ItemViewSet (shop/views.py:8) does not load it in its queryset: one query per row.{}"
        more = " Not proven, look too: owner."
        for name, view_text, serializer_text, files in (
                ("the view asks to look at one more", view.format("kind", more), serializer.format("kind", ""), ["shop/views.py"]),
                ("the serializer asks to look at one more", view.format("tags (many)", ""), serializer.format("tags (many)", more), ["shop/serializers.py"]),
                ("each has its own", view.format("kind", ""), serializer.format("owner", ""), ["shop/views.py", "shop/serializers.py"]),
                ("many rows of a nested serializer", view.format("tags (many)", ""), serializer.format("tags (many)", ""), ["shop/views.py"])):
            with self.subTest(name):
                self.assertEqual(files, told(view_text, serializer_text))

    def test_attribute_the_base_view_applies_is_loaded(self):
        base = """
        from rest_framework import viewsets


        class LoadingViewSet(viewsets.ModelViewSet):
            select_related = None

            def get_queryset(self):
                queryset = super().get_queryset()
                if self.select_related:
                    queryset = queryset.select_related(*self.select_related)
                return queryset
        """
        codes = self.view_codes("""
            from shop.base import LoadingViewSet


            class ItemViewSet(LoadingViewSet):
                queryset = Item.objects.all()
                serializer_class = ItemSerializer
                select_related = ["kind"]
            """, {"shop/base.py": base})
        self.assertNotIn("DRF_N_PLUS_ONE", codes, self.output)


if __name__ == "__main__":
    unittest.main()
