"""Unit tests of clones/risks.py: the advice of a finding, followed to the letter, does not break the code."""
import types
import unittest
import unittest.mock

import test_rc_clones
from raccode.clones import risks

CACHE = """
def timed_cache(function):
    kept = {}

    @functools.wraps(function)
    def call(*names):
        if names in kept:
            return kept[names]
        started = time.monotonic()
        kept[names] = function(*names)
        call.seconds = time.monotonic() - started
        call.count = len(kept)
        return kept[names]
    return call
"""
PUT = """
class {0}View(View):
    def put(self, request, pk):
        machine = {1}(pk, request)
        if machine is None:
            return Response({{'detail': 'no machine'}}, status=404)
        account = request.data.get('account')
        changed = assign(machine, account, by=request.user)
        machine.refresh_from_db()
        return Response({{'machine': machine.pk, 'account': account, 'changed': changed}})
"""
FIND = "def {}(pk, request):\n    return Machine.objects.filter(pk=pk{}).first()\n"
CLIENT = """
class BoxClient:
    def __init__(self, url, token):
        self.url, self.token = url, token

    def power(self, box):
        answer = requests.get(self.url + '/power/' + box, headers={'token': self.token}, timeout=5)
        answer.raise_for_status()
        return answer.json()['power'].lower() == 'on'

    def address(self, box):
        answer = requests.get(self.url + '/net/' + box, headers={'token': self.token}, timeout=5)
        answer.raise_for_status()
        return [item['ip'] for item in answer.json()['cards'] if item['up']]
"""
MAKER = """
class {0}Maker:
    def create(self, order, host):
        box = self.pool.reserve(order.size, host)
        account = make_account(order.owner_name, prefix='{0}')
        {1}
        job = Job(box=box, account=account, kind='{0}')
        job.steps = [step for step in plan(kind='{0}') if step.enabled]
        job.save()
        self.queue.put(job.pk, priority=order.priority)
        return job
"""
CHECKED = "template = find_template(box)\n        if template is None:\n            raise TemplateMissing(box.name)"
ADD = """
    def {0}(self, host, name, password, **options):
        payload = {{'name': name, 'password': password, 'groups': ['{0}'], 'state': 'present'{1}}}
        client = self.connect(host, port=self.port)
        result = client.run_module('win_user', payload{2})
        if result.failed:
            raise ModuleError(result.message)
        return result.changed
"""
EXPORT = """
{decorators}def {name}({arguments}):
    {first}
    lines = [Header('title', 'price', 'state')]
    for row in rows:
        total = row.price * row.count - row.discount
        lines.append(Line(row.title, total, row.state.lower()))
    book = Workbook(lines, title='{name}')
    book.write_to(folder, mode='binary')
    return book.path
"""


def export(name, first="rows = list(rows)", decorators="", arguments="rows, folder"):
    return EXPORT.format(name=name, first=first, decorators=decorators, arguments=arguments)


class Risks(test_rc_clones.Projects):
    def one(self, files):
        found = self.find(files)
        self.assertEqual(len(found), 1, [finding.text() for finding in found])
        return found[0]

    def careful(self, own, other):
        """What the finding for two exports warns of."""
        finding = self.one({"app/a.py": other, "app/b.py": own})
        return finding.message.partition(" Careful: ")[2], finding.fix


class NumbersOfTheUser(Risks):
    def test_import_of_the_other_module(self):
        """The word "imports" means only a direct import; through __init__ of a package the file that brings this module along is named."""
        for package, start, said in (("", "from shop import z\n", "shop/a.py imports this module"), ("", "from shop.z import other\n", "shop/a.py imports this module"),
                                     ("from shop.z import other\n", "from shop import other\nfrom shop.z import other as more\n", "shop/a.py imports this module"),
                                     ("from shop.z import other\n", "from shop import other\n", "shop/a.py loads this module through shop/__init__.py")):
            with self.subTest(package=package, start=start):
                self.write({"shop/__init__.py": package, "shop/a.py": start, "shop/z.py": "def other():\n    return 1\n"})
                asked = risks.Risks(self.index(), types.SimpleNamespace(code="DUPLICATE_FUNCTION"))
                asked.of_modules("shop/z.py", "shop/a.py", "call other")
                self.assertEqual(asked.place, said)

    def test_import_behind_many_modules(self):
        """The walk over imports reads a long chain to its end, and at the limit it says that it did not: silence would be advice to make a cycle."""
        work = ("def {}(rows, rate):\n    kept = {{}}\n    for row in rows:\n        if row.price > rate:\n"
                "            kept.setdefault(row.owner, []).append(row.price * rate)\n        else:\n            row.close(rate)\n"
                "    return sorted(kept.items(), key=len)\n")
        files = {"shop/a.py": "import shop.m0\n\n\n" + work.format("group_awards"), "shop/z.py": work.format("group_fields")}
        files.update({"shop/m{}.py".format(n): "import shop.{}\n".format("m{}".format(n + 1) if n < 99 else "z") for n in range(100)})
        finding = next(found for found in self.find(files) if found.sub_rule == "function-copy")
        self.assertEqual(finding.pair.own.file, "shop/z.py", finding.text())
        self.assertIn("shop/a.py loads this module through shop/m0.py", finding.text())
        with unittest.mock.patch.object(risks, "ASKED_MODULES", 50):
            text = next(found for found in self.find(files) if found.sub_rule == "function-copy").text()
        self.assertIn("shop/a.py loads more than 50 modules, whether this one is among them was not read", text)
        self.assertIn("a new module in shop/ that imports neither", text)

    def test_settings_do_not_import_models(self):
        finding = self.one({"shop/models.py": "from django.db import models\n",
                            "shop/common.py": "import functools\nimport time\nfrom shop.models import Order\n" + CACHE,
                            "shop/settings.py": "import functools\nimport time\n" + CACHE + "\nDEBUG = True\n",
                            "shop/run.py": "from shop import common, settings\n\nJOBS = [common.timed_cache, settings.timed_cache]\n"})
        self.assertIn("shop/common.py loads models and this file is settings", finding.message)
        self.assertIn("in a new module in shop/ that imports neither", finding.fix)

    def test_helpers_of_which_one_checks_the_owner(self):
        finding = self.one({
            "shop/staff.py": FIND.format("find_machine", ", branch__owner=request.user") + PUT.format("Staff", "find_machine"),
            "shop/clients.py": FIND.format("load_machine", "") + PUT.format("Client", "load_machine")})
        self.assertIn("only find_machine() checks branch__owner=request.user: decide first whether load_machine() needs it too",
                      finding.message)
        self.assertNotIn("delete", finding.fix)

    def test_one_of_two_classes_needs_a_framework(self):
        finding = self.one({"cache/reader.py": "import requests\n" + CLIENT,
                            "worker/start.py": "import requests\nfrom django.db import transaction\n" + CLIENT})
        self.assertIn("cache/reader.py works without django, worker/start.py needs it: the shared module must not import it",
                      finding.message)

    def test_what_the_bases_do(self):
        """Two views of the same methods: the checks of their bases are not seen at the views."""
        bases = ("class Plain(APIView):\n    pass\n\n\nclass ForMembers(LoginRequiredMixin, View):\n    pass\n\n\nclass Listed(ModelAdminListMixin, ModelAdmin):\n    pass\n\n\n"
                 "class ByToken(APIView):\n    authentication_classes = [TokenAuthentication]\n\n\n"
                 "class Chooses(APIView):\n    def get_permissions(self):\n        return [*super().get_permissions(), IsAdminUser()]\n\n\n"
                 "class ForStaff(APIView):\n    permission_classes = [IsAdminUser]\n\n\nclass StaffByToken(ForStaff):\n    authentication_classes = [TokenAuthentication]\n\n")
        token, staff = "authentication_classes = [TokenAuthentication]", "permission_classes = [IsAdminUser]"
        for own, other, field, differ, told in (
                ("ByToken", "Plain", "", "ByToken / Plain", "only New has {} (from ByToken): decide first whether Old needs it too".format(token)),
                ("StaffByToken", "ForStaff", "", "StaffByToken / ForStaff", "only New has {} (from StaffByToken): decide first whether Old needs it too".format(token)),
                ("ByToken", "ForStaff", "", "ByToken / ForStaff", "New has {} (from ByToken), Old {} (from ForStaff)".format(token, staff)),
                ("ForStaff", "Plain", "permission_classes = [IsAuthenticated]", "ForStaff / Plain",
                 "New has {} (from ForStaff), Old has permission_classes = [IsAuthenticated]".format(staff)),
                ("ForStaff", "Chooses", "", "ForStaff / Chooses", "New has {} (from ForStaff), Old has a get_permissions() of its own (from Chooses)".format(staff)),
                ("ForMembers", "Plain", "", "ForMembers / Plain", "only New has LoginRequiredMixin (from ForMembers): decide first whether Old needs it too"),
                ("Listed", "Plain", "", "Listed / Plain", ""), ("ForStaff", "Plain", staff, "ForStaff / Plain", ""), ("ByToken", "ByToken", "", "", "")):
            with self.subTest(own=own, other=other, field=field):
                old = CLIENT.replace("class BoxClient:", "class Old({}):{}".format(other, "\n    " + field if field else ""))
                message = self.one({"app/views.py": bases + old + CLIENT.replace("class BoxClient:", "class New({}):".format(own))}).message
                self.assertEqual(message.partition(", the bases differ (")[2].partition(")")[0], differ)
                self.assertEqual(message.partition(" Careful: ")[2].rstrip("."), told)

    def test_one_of_three_copies_has_lines_of_its_own(self):
        found = self.find({"shop/a.py": MAKER.format("Mail", "pass"), "shop/b.py": MAKER.format("Card", "pass"),
                           "shop/c.py": MAKER.format("Book", CHECKED)})
        self.assertIn("raises TemplateMissing", " ".join(finding.message for finding in found))
        for finding in found:
            if "TemplateMissing" in finding.message:
                self.assertIn("what only one side has stays", finding.fix)

    def test_options_in_the_payload_or_in_the_call(self):
        finding = self.one({"shop/users.py": "class Users:" + ADD.format("admins", ", **options", "") + ADD.format("users", "", ", **options")})
        self.assertIn("users puts **options into the call of run_module(), admins into a dict", finding.message)


class Forms(Risks):
    def test_what_only_one_side_has(self):
        plain = export("export_a")
        for own, sentence in (
                (export("export_b", decorators="@login_required\n"),
                 "only export_b checks @login_required: decide first whether export_a needs it too"),
                (export("export_b", "if not user.is_staff: raise PermissionDenied()"), "only export_b checks"),
                (export("export_b", "check_object_permissions(rows)"), "only export_b checks check_object_permissions()"),
                (export("export_b", decorators="@transaction.atomic\n"), "only export_b uses @transaction.atomic"),
                (export("export_b", "rows = rows.select_for_update()"), "only export_b uses select_for_update()"),
                (export("export_b", "if not rows: raise EmptyExport()"), "only export_b raises EmptyExport"),
                (export("export_b", decorators="@retry(3)\n"), "only export_b has @retry")):
            with self.subTest(sentence):
                told, fix = self.careful(own, plain)
                self.assertIn(sentence, told)
                self.assertIn("what only one side has stays there", fix)

    def test_what_differs(self):
        for own, other, sentence in (
                ("if not rows: raise NoRows()", "if not rows: raise NoOrders()", "export_b raises NoRows, export_a NoOrders"),
                ("if not rows: return Response(status=400)", "if not rows: return Response(status=404)",
                 "export_b returns status 400, export_a status 404")):
            with self.subTest(sentence):
                self.assertIn(sentence, self.careful(export("export_b", own), export("export_a", other))[0])

    def test_parameters(self):
        for own, other, sentence in (
                ({"arguments": "rows, folder, limit=10"}, {"arguments": "rows, folder, limit=50"},
                 "limit is 10 by default in export_b, 50 in export_a"),
                ({"arguments": "folder, rows"}, {}, "their parameters stand in another order"),
                ({"decorators": "@shared_task\n", "arguments": "rows, folder, limit"}, {"decorators": "@shared_task\n"},
                 "export_b and export_a are called from outside by name: keep name and parameters")):
            with self.subTest(sentence):
                self.assertIn(sentence, self.careful(export("export_b", **own), export("export_a", **other))[0])

    def test_nothing_is_told_without_a_risk(self):
        """The same check, exception and transaction on both sides."""
        for first, decorators in (("rows = list(rows)", ""), ("if not user.is_staff: raise PermissionDenied()", ""),
                                  ("if not rows: raise NoRows()", "@login_required\n@transaction.atomic\n")):
            with self.subTest(first):
                self.assertEqual(self.careful(*(export(name, first, decorators) for name in ("export_b", "export_a")))[0], "")

    def test_a_check_outside_of_the_equal_lines(self):
        """inside: in the lines the finding tells, whole: in the two functions."""
        login, staff, perm = ({name: name} for name in ("login", "staff", "perm"))
        for inside, whole, told in (
                ((perm, {}), ({**login, **perm}, {**login, **perm}), ({}, {})),
                ((perm, {}), ({**login, **perm}, login), (perm, {})),
                ((perm, {}), ({**login, **perm}, {**login, **staff}), (perm, staff)),
                (({}, {}), (login, {}), ({}, {}))):
            with self.subTest(told, whole=whole):
                self.assertEqual(tuple(risks.with_checks_outside(inside, whole)), told)

    def test_a_method_of_an_object_is_not_the_route_of_that_name(self):
        """Machines.get_machine(pk) in a file with a route get_machine that asks who is there."""
        route = "\n\ndef get_machine(pk, user=Depends(get_admin_user)):\n    return Machines.get_machine(pk)\n"
        finding = self.one({"shop/staff.py": PUT.format("Staff", "Machines.get_machine") + route,
                            "shop/clients.py": PUT.format("Client", "Clients.find_client")})
        self.assertNotIn("Careful", finding.message)

    def test_advice_that_takes_the_code_out_keeps_its_reason(self):
        guard = "\n\nif __name__ == '__main__':\n    run()\n"
        told, fix = self.careful(export("export_b", "if not rows: raise EmptyExport()") + guard, export("export_a") + guard)
        self.assertIn("raises EmptyExport", told)
        self.assertTrue(fix.startswith("move it to a module both can import"), fix)
        self.assertTrue(fix.endswith("is a script); what only one side has stays there"), fix)

    def test_a_note_is_short(self):
        own = export("export_b", "check_object_permissions(rows)\n    if not rows: raise EmptyExport()\n    rows = rows.select_for_update()",
                     "@login_required\n@retry(3)\n", "folder, rows, limit=10")
        told = self.careful(own, export("export_a", arguments="rows, folder, limit=50"))[0]
        self.assertTrue(told.startswith("only export_b checks"), told)
        self.assertLessEqual(len(told.split()), 34, told)


if __name__ == "__main__":
    unittest.main()
