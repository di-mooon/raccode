"""Forms of the SAVE_IN_LOOP sub-rules (one write per row of a loop): data for ci/unit/test_review_checks__forms.py.

Each Form: rule id, "<axis>: <variant>", FLAGGED or NOT_FLAGGED, the module source, the file path
({n}: the form number; default app/form_<n>.py). A FLAGGED form is reported on every line marked # <- with
that rule id after "Rule:"; a NOT_FLAGGED form gets no finding of the code. SUPPORT_FILES go into the same
repository. AXES: the axes with no form, each with "n/a: <reason>"."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

MODELS = 'from django.db import models\n\n\nclass Customer(models.Model):\n    name = models.CharField(max_length=100)\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Order(models.Model):\n    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="orders")\n    total = models.IntegerField(default=0)\n    external_ref = models.CharField(max_length=40)\n    created = models.DateTimeField(auto_now_add=True)\n    data = models.JSONField(default=dict)\n\n    @property\n    def paid(self):\n        return Payment.objects.filter(order=self).count()\n\n    @property\n    def first_line(self):\n        return self.lines.first()\n\n\nclass Payment(models.Model):\n    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="payments")\n    amount = models.IntegerField(default=0)\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Line(models.Model):\n    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Asset(models.Model):\n    created = models.DateTimeField(auto_now_add=True)\n\n    def delete(self, *args, **kwargs):\n        self.remove_file()\n        return super().delete(*args, **kwargs)\n'
SUPPORT_FILES = {"shop/__init__.py": "", "shop/models.py": MODELS,
                 "shop/serializers.py": "from rest_framework import serializers\n\n\n"
                                        "class OrderSerializer(serializers.Serializer):\n    pass\n"}

FORMS = [
    Form('SAVE_IN_LOOP/save-per-row', 'naming: save', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef reset(customer):\n    for order in Order.objects.filter(total__gt=0):\n        order.total = 0\n        order.save()  # <-\n'),
    Form('SAVE_IN_LOOP/save-per-row', 'iteration: rows of a queryset variable', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef reset(customer):\n    orders = Order.objects.filter(total__gt=0)\n    for order in orders:\n        order.total = 0\n        order.save()  # <-\n'),
    Form('SAVE_IN_LOOP/save-per-row', 'receiver: serializer.save', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef reset(serializers):\n    for serializer in serializers:\n        serializer.save()\n'),
    Form('SAVE_IN_LOOP/save-per-row', 'wrapping: except branch of a step', NOT_FLAGGED, "from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef resume(customer, start):\n    for order in Order.objects.filter(customer=customer):\n        try:\n            start(order)\n        except Exception:\n            order.total = 0\n            order.save(update_fields=['total'])\n"),
    Form('SAVE_IN_LOOP/save-per-row', 'wrapping: no Django import (another API)', NOT_FLAGGED, 'def reset(documents):\n    for document in documents:\n        document.save()\n'),
    Form('SAVE_IN_LOOP/delete-per-row', 'naming: delete', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef purge(customer):\n    for order in Order.objects.filter(total__gt=0):\n        order.delete()  # <-\n'),
    Form('SAVE_IN_LOOP/delete-per-row', 'wrapping: model with its own delete()', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef purge():\n    for asset in Asset.objects.all():\n        asset.delete()\n'),
    Form('SAVE_IN_LOOP/delete-per-row', 'binding: rows of a model with its own delete()', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef purge():\n    stale = Asset.objects.filter(created__isnull=True)\n    for item in stale:\n        item.delete()\n'),
    Form('SAVE_IN_LOOP/delete-per-row', 'strings: comment says one by one', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef purge(customer):\n    # delete individually, so that the files are removed too\n    for order in Order.objects.filter(customer=customer):\n        order.delete()\n'),
    Form('SAVE_IN_LOOP/refresh-per-row', 'naming: refresh_from_db', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef reread(customer):\n    for order in Order.objects.filter(total__gt=0):\n        order.refresh_from_db()  # <-\n        print(order.total)\n'),
    Form('SAVE_IN_LOOP/refresh-per-row', 'naming: refresh of another API', NOT_FLAGGED, 'def reread(widgets):\n    for widget in widgets:\n        widget.refresh_from_db()\n'),
    Form('SAVE_IN_LOOP/validate-per-row', 'naming: full_clean', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef check(customer):\n    for order in Order.objects.filter(total__gt=0):\n        order.full_clean()  # <-\n'),
    Form('SAVE_IN_LOOP/validate-per-row', 'wrapping: test', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef test_check(customer):\n    for order in Order.objects.filter(customer=customer):\n        order.full_clean()\n', 'shop/tests/test_{n}.py'),
    Form('SAVE_IN_LOOP/delete-per-row', 'wrapping: each row in try, the handler logs and goes on', NOT_FLAGGED, "import logging\n\nfrom shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef sweep():\n    for order in Order.objects.filter(total=0):\n        try:\n            order.delete()\n        except Exception:\n            logging.exception('skip %s', order.pk)\n"),
    Form('SAVE_IN_LOOP/delete-per-row', 'wrapping: try whose handler raises again', FLAGGED, "import logging\n\nfrom shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef sweep():\n    for order in Order.objects.filter(total=0):\n        try:\n            order.delete()  # <-\n        except Exception:\n            logging.exception('stop %s', order.pk)\n            raise\n"),
    Form('SAVE_IN_LOOP/save-per-row', 'wrapping: each row in its own transaction.atomic', NOT_FLAGGED, "from django.db import transaction\n\nfrom shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef rename():\n    for order in Order.objects.filter(total=0):\n        order.external_ref = 'x'\n        with transaction.atomic():\n            order.save()\n"),
    Form('SAVE_IN_LOOP/save-per-row', 'iteration: positions of the children of one object', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\nclass Renumber:\n    def run(self):\n        for index, line in enumerate(self.order.lines.all()):\n            line.position = index\n            line.save()\n'),
    Form('SAVE_IN_LOOP/save-per-row', 'iteration: children of one object (no source that grows with a table)', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\nclass Renumber:\n    def run(self):\n        for index, line in enumerate(self.order.lines.all()):\n            line.position = 0\n            line.save()\n'),
    Form('SAVE_IN_LOOP/save-per-row', 'naming: name built from the position, parent not self', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef rename_lines(order):\n    for index, line in enumerate(order.lines.order_by("created")):\n        line.name = "%s - %d" % (order.external_ref, index + 1)\n        line.save()\n'),
    Form('SAVE_IN_LOOP/save-per-row', 'iteration: positions of the children of each row of an outer loop', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef renumber(orders):\n    for order in Order.objects.all():\n        for index, line in enumerate(order.lines.all()):\n            line.position = index\n            line.save()  # <-\n'),
    Form('SAVE_IN_LOOP/save-per-row', 'wrapping: private attribute the save logic reads', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef rename(orders, message):\n    for order in orders:\n        order.external_ref = order.external_ref.upper()\n        order._changelog_message = message\n        order.save()\n'),
    Form('SAVE_IN_LOOP/save-per-row', 'wrapping: public attribute only', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef rename(customer):\n    for order in Order.objects.filter(total__gt=0):\n        order.external_ref = order.external_ref.upper()\n        order.save()  # <-\n'),
    Form('SAVE_IN_LOOP/source-not-proven', 'iteration: rows not proven to grow with a table (a parameter, one parent, children of one object)', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef reset(order):\n    for line in order.lines.all():\n        line.created = None\n        line.save()  # <-\n'),
    Form('SAVE_IN_LOOP/source-not-proven', 'wrapping: a test file (a fact: a few rows), no finding', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef test_reset(order):\n    for line in order.lines.all():\n        line.created = None\n        line.save()\n', 'shop/tests/test_{n}.py'),
    Form('SAVE_IN_LOOP/rows-of-one-object', 'iteration: a filter by one parent', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef reset(order: Order):\n    for line in Line.objects.filter(order=order):\n        line.created = None\n        line.save()  # <-\n'),
    Form('SAVE_IN_LOOP/rows-of-one-object', 'iteration: a unique key gives one row', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef reset(pk):\n    for line in Line.objects.filter(pk=pk):\n        line.created = None\n        line.save()\n'),
    Form('SAVE_IN_LOOP/save-per-row', 'binding: the project gets one row by the same columns', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef read(ref):\n    return Order.objects.get(external_ref=ref)\n\n\ndef reset(ref):\n    for order in Order.objects.filter(external_ref=ref):\n        order.total = 0\n        order.save()\n'),
    Form('SAVE_IN_LOOP/save-per-row', 'binding: the project gets one row by more columns', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef read(ref, total):\n    return Order.objects.get(external_ref=ref, total=total)\n\n\ndef reset(total):\n    for order in Order.objects.filter(total=total):\n        order.total = 0\n        order.save()  # <-\n'),
    Form('SAVE_IN_LOOP/one-condition-open', 'receiver: a base class of the model is not known', FLAGGED, 'from django.db import models\nfrom tree.models import TreeModel\n\n\nclass Shelf(TreeModel):\n    owner = models.IntegerField()\n\n\ndef move(old, new):\n    for shelf in Shelf.objects.filter(owner=old):\n        shelf.owner = new\n        shelf.save()  # <-\n'),
    Form('SAVE_IN_LOOP/one-condition-open', 'receiver: the model has its own delete()', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef clean(old):\n    for asset in Asset.objects.filter(created__lt=old):\n        asset.delete()\n'),
]

# ---------- rows that keep each other: the queryset refuses to delete a parent together with its children ----------
SHELVES = """from django.db import models


class Tree(models.Model):
    above = models.ForeignKey('self', null=True, on_delete=models.PROTECT)

    class Meta:
        abstract = True


class Shelf({base}):
    depth = models.IntegerField(default=0){field}


def clear():
    {loop}
        shelf.depth = 0
        shelf.{method}(){mark}
"""
FORMS += [
    Form("SAVE_IN_LOOP/{}-per-row".format(method), "receiver: " + name, FLAGGED if flagged else NOT_FLAGGED,
         SHELVES.format(base=base, field="\n    parent = " + field if field else "", method=method, mark="  # <-" if flagged else "", loop=loop or "for shelf in Shelf.objects.order_by('-depth'):"), "shop/shelves.py")
    for name, base, field, method, flagged, loop in (
        ("children protect their parent, 'self'", "models.Model", "models.ForeignKey('self', null=True, on_delete=models.PROTECT)", "delete", False, ""),
        ("children protect their parent, the deepest first in a list", "models.Model", "models.ForeignKey('self', null=True, on_delete=models.PROTECT)", "delete", False,
         "rows = Shelf.objects.filter(depth__gt=1)\n    shelves = sorted(rows, key=lambda row: -row.depth)\n    for shelf in shelves:"),
        ("children protect their parent, the list is turned round", "models.Model", "models.ForeignKey('self', null=True, on_delete=models.PROTECT)", "delete", False,
         "shelves = list(Shelf.objects.filter(depth__gt=1))\n    shelves.reverse()\n    for shelf in shelves:"),
        ("children protect their parent, the rows come as they are", "models.Model", "models.ForeignKey('self', null=True, on_delete=models.PROTECT)", "delete", True,
         "for shelf in Shelf.objects.filter(depth__gt=1):"),
        ("children protect their parent, another list is put in order", "models.Model", "models.ForeignKey('self', null=True, on_delete=models.PROTECT)", "delete", True,
         "print(sorted(Shelf.objects.values_list('depth')))\n    for shelf in Shelf.objects.filter(depth__gt=1):"),
        ("children protect their parent, the name of the class", "models.Model", "models.ForeignKey('Shelf', models.PROTECT, null=True, related_name='children')", "delete", False, ""),
        ("children protect their parent, an abstract base has the field", "Tree", "", "delete", False, ""),
        ("children go with their parent", "models.Model", "models.ForeignKey('self', null=True, on_delete=models.CASCADE)", "delete", True, ""),
        ("the row protects a row of another table", "models.Model", "models.ForeignKey('shop.Customer', on_delete=models.PROTECT)", "delete", True, ""),
        ("children protect their parent, but the rows are saved", "models.Model", "models.ForeignKey('self', null=True, on_delete=models.PROTECT)", "save", True, ""),
    )
]

AXES = {'SAVE_IN_LOOP/one-condition-open': {
        'arguments': 'n/a: the arguments do not change what is proven',
        'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method sets yet',
        'binding': 'n/a: one binding helper for all sub-rules',
        'js': 'n/a: Django ORM is Python only',
        'naming': 'n/a: the names are those of the other sub-rules',
        'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
        'strings': 'n/a: no text is built',
        'wrapping': 'n/a: one wrapping test for all sub-rules',
        'iteration': 'n/a: one iteration helper for all sub-rules',
    },
    'SAVE_IN_LOOP/delete-per-row': {'arguments': 'n/a: the arguments do not change the form',
                                 'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method sets '
                                          'yet',
                                 'iteration': 'n/a: one iteration helper for all sub-rules (forms of save-per-row)',
                                 'js': 'n/a: Django ORM is Python only',
                                 'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST '
                                        'checks',
                                 'receiver': 'n/a: one receiver test for all sub-rules (forms of save-per-row)'},
 'SAVE_IN_LOOP/refresh-per-row': {'arguments': 'n/a: the arguments do not change the form',
                                  'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method sets '
                                           'yet',
                                  'binding': 'n/a: forms of save-per-row',
                                  'iteration': 'n/a: one iteration helper for all sub-rules (forms of '
                                               'save-per-row)',
                                  'js': 'n/a: Django ORM is Python only',
                                  'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST '
                                         'checks',
                                  'receiver': 'n/a: one receiver test for all sub-rules (forms of save-per-row)',
                                  'strings': 'n/a: the comment test is shared (form of delete-per-row)',
                                  'wrapping': 'n/a: the exemptions are shared (forms of save-per-row and '
                                              'delete-per-row)'},
 'SAVE_IN_LOOP/save-per-row': {'arguments': 'n/a: save(update_fields=...) is the same form',
                               'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method sets yet',
                               'binding': 'n/a: forms of iteration',
                               'js': 'n/a: Django ORM is Python only',
                               'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST '
                                      'checks',
                               'strings': 'n/a: a comment is a form of delete-per-row; the same helper'},
 'SAVE_IN_LOOP/validate-per-row': {'arguments': 'n/a: the arguments do not change the form',
                                   'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method sets '
                                            'yet',
                                   'binding': 'n/a: forms of save-per-row',
                                   'iteration': 'n/a: one iteration helper for all sub-rules (forms of '
                                                'save-per-row)',
                                   'js': 'n/a: Django ORM is Python only',
                                   'py2': 'n/a: a file that does not parse under Python 3 is not checked by the '
                                          'AST checks',
                                   'receiver': 'n/a: one receiver test for all sub-rules (forms of save-per-row)',
                                   'strings': 'n/a: the comment test is shared (form of delete-per-row)'},
 'SAVE_IN_LOOP/rows-of-one-object': {'arguments': 'n/a: the arguments do not change whose rows they are',
  'async': 'n/a: async ORM methods are not in the ORM method sets yet',
  'binding': 'n/a: the binding is the one of the other sub-rules',
  'js': 'n/a: Django ORM is Python only',
  'naming': 'n/a: the form of the query or read is the one of the other sub-rules; only the source of the '
            'rows decides',
  'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
  'receiver': 'n/a: the receiver is the one of the other sub-rules',
  'strings': 'n/a: no text is built',
  'wrapping': 'n/a: the wrapping exemptions are shared with the other sub-rules'},
 'SAVE_IN_LOOP/source-not-proven': {'arguments': 'n/a: the arguments do not change whether the source is proven',
  'async': 'n/a: async ORM methods are not in the ORM method sets yet',
  'binding': 'n/a: the binding is the one of the other sub-rules',
  'js': 'n/a: Django ORM is Python only',
  'naming': 'n/a: the form of the query or read is the one of the other sub-rules; only the source of the '
            'rows decides',
  'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
  'receiver': 'n/a: the receiver is the one of the other sub-rules',
  'strings': 'n/a: no text is built'}}
