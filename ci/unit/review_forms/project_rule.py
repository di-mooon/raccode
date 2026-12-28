"""Forms of the PROJECT_RULE sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is reported
with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED). The rules come from a JSON file (PROJECT_RULES_VARIABLE):
here own/rules.json of the temporary repository, committed in the base, so the file itself is no change."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("tests/test_shelves.py",)

ENVIRONMENT = {"RACCODE_PROJECT_RULES": "{root}/own/rules.json"}

FORMS = [
    Form("PROJECT_RULE/project-check", 'strings: a test changed to the form the rule forbids', FLAGGED, {'tests/test_shelves.py': "def test_stored(item):\n    assert item.shelf_code == 'BOX-1'  # <-\n", '__base__': {'own/rules.json': '[{"files": "tests/**/*.py", "added": "shelf_code\\\\s*==\\\\s*.BOX-",\n  "say": "shelf_code keeps the code of the shelf WH-: stock.py finds the shelf by it"},\n {"files": ["app/warehouse/*.py"], "added": "\\\\.objects\\\\.raw\\\\(", "unless": "# raw-sql-reviewed",\n  "say": "raw SQL in the warehouse needs a review of the DBA"}]\n', 'tests/test_shelves.py': "def test_stored(item):\n    assert item.shelf_code == 'WH-1'\n"}}, 'tests/test_shelves.py'),
    Form("PROJECT_RULE/project-check", 'receiver: a glob of a list, one folder deep', FLAGGED, {'app/warehouse/report.py': "def rows(model):\n    return model.objects.raw('select 1')  # <-\n", '__base__': {'own/rules.json': '[{"files": "tests/**/*.py", "added": "shelf_code\\\\s*==\\\\s*.BOX-",\n  "say": "shelf_code keeps the code of the shelf WH-: stock.py finds the shelf by it"},\n {"files": ["app/warehouse/*.py"], "added": "\\\\.objects\\\\.raw\\\\(", "unless": "# raw-sql-reviewed",\n  "say": "raw SQL in the warehouse needs a review of the DBA"}]\n'}}, 'app/warehouse/report.py'),
    Form("PROJECT_RULE/project-check", 'iteration: the second of two lines in one file', FLAGGED, {'tests/unit/test_more.py': "def test_a(o):\n    assert o.shelf_code == 'WH-1'\n\n\ndef test_b(o):\n    assert o.shelf_code == 'BOX-2'  # <-\n", '__base__': {'own/rules.json': '[{"files": "tests/**/*.py", "added": "shelf_code\\\\s*==\\\\s*.BOX-",\n  "say": "shelf_code keeps the code of the shelf WH-: stock.py finds the shelf by it"},\n {"files": ["app/warehouse/*.py"], "added": "\\\\.objects\\\\.raw\\\\(", "unless": "# raw-sql-reviewed",\n  "say": "raw SQL in the warehouse needs a review of the DBA"}]\n'}}, 'tests/unit/test_more.py'),
    Form("PROJECT_RULE/project-check", 'naming: the file is outside the glob of the rule', NOT_FLAGGED, {'app/other/report.py': "def rows(model):\n    return model.objects.raw('select 1')  # <-\n", '__base__': {'own/rules.json': '[{"files": "tests/**/*.py", "added": "shelf_code\\\\s*==\\\\s*.BOX-",\n  "say": "shelf_code keeps the code of the shelf WH-: stock.py finds the shelf by it"},\n {"files": ["app/warehouse/*.py"], "added": "\\\\.objects\\\\.raw\\\\(", "unless": "# raw-sql-reviewed",\n  "say": "raw SQL in the warehouse needs a review of the DBA"}]\n'}}, 'app/other/report.py'),
    Form("PROJECT_RULE/project-check", 'binding: unless matches in the file', NOT_FLAGGED, {'app/warehouse/report.py': "# raw-sql-reviewed\ndef rows(model):\n    return model.objects.raw('select 1')  # <-\n", '__base__': {'own/rules.json': '[{"files": "tests/**/*.py", "added": "shelf_code\\\\s*==\\\\s*.BOX-",\n  "say": "shelf_code keeps the code of the shelf WH-: stock.py finds the shelf by it"},\n {"files": ["app/warehouse/*.py"], "added": "\\\\.objects\\\\.raw\\\\(", "unless": "# raw-sql-reviewed",\n  "say": "raw SQL in the warehouse needs a review of the DBA"}]\n'}}, 'app/warehouse/report.py'),
    Form("PROJECT_RULE/project-check", 'strings: the old form stays', NOT_FLAGGED, {'tests/test_shelves.py': "def test_stored(item):\n    assert item.shelf_code == 'WH-2'  # <-\n", '__base__': {'own/rules.json': '[{"files": "tests/**/*.py", "added": "shelf_code\\\\s*==\\\\s*.BOX-",\n  "say": "shelf_code keeps the code of the shelf WH-: stock.py finds the shelf by it"},\n {"files": ["app/warehouse/*.py"], "added": "\\\\.objects\\\\.raw\\\\(", "unless": "# raw-sql-reviewed",\n  "say": "raw SQL in the warehouse needs a review of the DBA"}]\n', 'tests/test_shelves.py': "def test_stored(item):\n    assert item.shelf_code == 'WH-1'\n"}}, 'tests/test_shelves.py'),
]

AXES = {
    "PROJECT_RULE/project-check": {
        "arguments": "n/a: a regex of a line, no call arguments decide the form",
        "wrapping": "n/a: a regex of a line, the code around it does not decide",
        "async": "n/a: a regex of a line, async or not",
        "py2": "n/a: a regex of a line, any language the glob names",
        "js": "n/a: the same regex over any file the glob names, a .js file too",
    },
}
