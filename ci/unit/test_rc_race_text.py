"""Unit tests of EarlyTasks.transaction_at: a race inside an open transaction names the transaction, and stays a race."""
import ast
import tempfile
import unittest
from pathlib import Path

from load_modules import load

rc_model = load("src/raccode/model/api.py")
early_tasks = load("src/raccode/rules/early_tasks.py")

COUNT = "{0}if Basket.objects.filter(owner=request.user).count() < 5:  # here\n{0}    Basket.objects.create(owner=request.user)\n"
SETTINGS = "DATABASES = {{'default': {{'ENGINE': 'django.db.backends.postgresql'{}}}}}\nINSTALLED_APPS = ['shop']\nROOT_URLCONF = 'shop.urls'\n"
ABOVE = "class Maker:\n    def make(self, request):\n" + COUNT.format("        ") + "\n\nclass Near(Maker):\n"
CASES = (
    ("nothing is open", "def add(request):\n" + COUNT.format("    "), "", ""),
    ("a with block", "def add(request):\n    with transaction.atomic():\n" + COUNT.format("        "), "", "transaction.atomic"),
    ("a with block that is over", "def add(request):\n    with transaction.atomic():\n        note()\n" + COUNT.format("    "), "", ""),
    ("the decorator", "@transaction.atomic\ndef add(request):\n" + COUNT.format("    "), "", "transaction.atomic"),
    ("the setting", "def add(request):\n" + COUNT.format("    "), ", 'ATOMIC_REQUESTS': True", "the transaction of the request (ATOMIC_REQUESTS)"),
    ("the setting, but not this view", "@transaction.non_atomic_requests\ndef add(request):\n" + COUNT.format("    "), ", 'ATOMIC_REQUESTS': True", ""),
    ("every caller", "def add(request):\n    with transaction.atomic():\n        make(request)\n\n\ndef make(request):\n" + COUNT.format("    "), "", "transaction.atomic of the caller"),
    ("one caller of two", "def add(request):\n    with transaction.atomic():\n        make(request)\n\n\ndef other(request):\n    make(request)\n\n\ndef make(request):\n"
     + COUNT.format("    "), "", ""),
    ("every caller, but the function has an address too", "def other(request):\n    with transaction.atomic():\n        add(request)\n\n\ndef add(request):\n" + COUNT.format("    "), "", ""),
    ("every caller, but the function is given away too", "def add(request):\n    with transaction.atomic():\n        make(request)\n    Thread(target=make, args=[request]).start()\n\n\n"
     "def make(request):\n" + COUNT.format("    "), "", ""),
    ("the method below asks the one above", ABOVE + "    def make(self, request):\n        with transaction.atomic():\n            super().make(request)\n\n\ndef add(request):\n    Near().make(request)\n", "",
     "transaction.atomic of the caller"),
    ("the method below asks the one above, which runs alone too", ABOVE + "    def make(self, request):\n        with transaction.atomic():\n            super().make(request)\n\n\n"
     "def add(request):\n    Near().make(request)\n    Maker().make(request)\n", "", ""),
    ("a helper between", "def add(request):\n    with transaction.atomic():\n        first(request)\n\n\ndef first(request):\n    make(request)\n\n\ndef make(request):\n" + COUNT.format("    "), "",
     "transaction.atomic of the caller"),
    ("a function that calls itself", "def add(request):\n    make(request)\n\n\ndef make(request):\n    make(request)\n" + COUNT.format("    "), "", ""),
)


class TransactionOfALineTestCase(unittest.TestCase):
    def test_words(self):
        for name, code, setting, expected in CASES:
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                views = "from threading import Thread\nfrom django.db import transaction\nfrom shop.models import Basket\n\n\n" + code
                files = {"manage.py": "import os\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'shop.settings')\n", "shop/__init__.py": "", "shop/settings.py": SETTINGS.format(setting),
                         "shop/urls.py": "from django.urls import path\nfrom shop import views\nurlpatterns = [path('add/', views.add)]\n", "shop/views.py": views,
                         "shop/models.py": "from django.db import models\n\n\nclass Basket(models.Model):\n    owner = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n"}
                for path, text in files.items():
                    Path(folder, path).parent.mkdir(exist_ok=True)
                    Path(folder, path).write_text(text, encoding="utf-8")
                model = rc_model.ProjectModel(folder, cache_dir=False)
                line = next(number for number, text in enumerate(views.splitlines(), 1) if text.endswith("# here"))
                node = max((node for node in ast.walk(model.tree("shop/views.py")) if isinstance(node, ast.FunctionDef) and node.lineno <= line), key=lambda found: found.lineno)
                info = model.function_at(node, "shop/views.py")
                self.assertEqual(early_tasks.EarlyTasks(model, "shop/views.py").transaction_at(info, line), expected)


if __name__ == "__main__":
    unittest.main()
