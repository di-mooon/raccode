"""A part of test_review_checks__drf_rows.py: what is already loaded and what counts as one row."""
import unittest
from test_review_checks__drf import SERIALIZERS
from test_review_checks__drf_rows import DrfNPlusOneTestCase


class DrfLoadedRowsTest(DrfNPlusOneTestCase):
    def test_depth_over_a_model_without_relations_is_not_reported(self):
        codes = self.view_codes("""

            class KindViewSet(viewsets.ModelViewSet):
                queryset = Kind.objects.all()
                serializer_class = KindDepthSerializer
            """)
        self.assertNotIn("DRF_N_PLUS_ONE", codes, self.output)

    def test_depth_over_a_foreign_key_not_loaded_is_reported(self):
        codes = self.view_codes("""

            class ItemViewSet(viewsets.ModelViewSet):
                queryset = Item.objects.all()
                serializer_class = ItemDepthSerializer
            """)
        self.assertIn("DRF_N_PLUS_ONE", codes, self.output)

    def test_depth_over_loaded_relations_is_not_reported(self):
        codes = self.view_codes("""

            class ItemViewSet(viewsets.ModelViewSet):
                queryset = Item.objects.select_related("kind")
                serializer_class = ItemDepthSerializer
            """)
        self.assertNotIn("DRF_N_PLUS_ONE", codes, self.output)

    def test_rows_of_a_one_to_one_owner_are_one_row(self):
        codes = self.view_codes("""

            class PreferenceViewSet(viewsets.ModelViewSet):
                queryset = Preference.objects.all()
                serializer_class = PreferenceSerializer

                def get_queryset(self):
                    return self.queryset.filter(user=self.request.user)
            """)
        self.assertNotIn("DRF_N_PLUS_ONE", codes, self.output)

    def test_value_the_view_sets_on_each_row_is_not_a_relation(self):
        codes = self.view_codes(self.ROW_VALUE_VIEW, {"shop/extra.py": self.ROW_VALUE_SERIALIZER})
        self.assertNotIn("DRF_N_PLUS_ONE", codes, self.output)

    def test_nested_value_nobody_sets_stays(self):
        view = self.ROW_VALUE_VIEW.replace("row.similar_kinds = [row.kind]", "print(row.kind)")
        codes = self.view_codes(view, {"shop/extra.py": self.ROW_VALUE_SERIALIZER})
        self.assertIn("DRF_N_PLUS_ONE", codes, self.output)

    def test_rows_of_a_search_engine_are_not_orm(self):
        codes = self.view_codes("""
            from search_engine import Search


            class ItemSearchViewSet(viewsets.ReadOnlyModelViewSet):
                serializer_class = ItemSerializer

                def get_queryset(self):
                    found = Search(index="items").extra(size=20)
                    return found
            """)
        self.assertNotIn("DRF_N_PLUS_ONE", codes, self.output)

    def test_serializer_that_loads_its_own_relations_is_not_reported(self):
        serializers_text = SERIALIZERS.replace('''        fields = ["id", "name", "kind"]
''', '''        fields = ["id", "name", "kind"]

    @classmethod
    def setup_eager_loading(cls, queryset):
        return queryset.select_related("kind")
''')
        base = """
        from rest_framework import viewsets


        class EagerViewSet(viewsets.ModelViewSet):
            def get_queryset(self):
                return self.get_serializer_class().setup_eager_loading(super().get_queryset())
        """
        codes = self.view_codes("""
            from shop.base import EagerViewSet


            class ItemViewSet(EagerViewSet):
                queryset = Item.objects.all()
                serializer_class = ItemSerializer
            """, {"shop/serializers.py": serializers_text, "shop/base.py": base})
        self.assertNotIn("DRF_N_PLUS_ONE", codes, self.output)


if __name__ == "__main__":
    unittest.main()
