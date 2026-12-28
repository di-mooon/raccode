"""Forms of UTC_DAY/now-date: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
SETTINGS = "INSTALLED_APPS = ['shop']\nMIDDLEWARE = []\nROOT_URLCONF = 'site.urls'\nTIME_ZONE = 'America/Bogota'\nUSE_TZ = True\n"
HEAD = "from datetime import timedelta\n\nfrom django.utils import timezone\n\nfrom shop.models import Visit\n\n\n"
MODELS = "from django.db import models\n\n\nclass Visit(models.Model):\n    day = models.DateField()\n    made = models.DateTimeField()\n"
TODAY = "def visits():\n    today = timezone.now().date()  # <-\n    return Visit.objects.filter(day=today)\n"


def project(code, settings=SETTINGS, **more):
    files = {"site/__init__.py": "", "site/settings.py": settings, "shop/__init__.py": "", "shop/models.py": MODELS, "shop/days.py": code}
    files.update({name.replace("__", "/") + ".py": text for name, text in more.items()})
    return files


def body(line, head=HEAD):
    return head + "def visits(visit, days):\n" + "".join("    " + part + "\n" for part in line.split("\n"))


def zone(old, new):
    return project(HEAD + TODAY.replace("  # <-", ""), SETTINGS.replace(old, new))


FORMS = [
    Form("UTC_DAY/now-date", "naming: a variable", FLAGGED, project(HEAD + TODAY)),
    Form("UTC_DAY/now-date", "binding: now of django.utils.timezone", FLAGGED, project(body("return visit.day == now().date()  # <-", "from django.utils.timezone import now\n\n\n"))),
    Form("UTC_DAY/now-date", "binding: another name of the module", FLAGGED, project(body("return visit.day == tz.now().date()  # <-", "from django.utils import timezone as tz\n\n\n"))),
    Form("UTC_DAY/now-date", "wrapping: the moment has a name", FLAGGED, project(body("moment = timezone.now()\nreturn visit.day < moment.date()  # <-"))),
    Form("UTC_DAY/now-date", "arguments: a near border", FLAGGED, project(body("return visit.day < timezone.now().date() + timedelta(days=3)  # <-"))),
    Form("UTC_DAY/now-date", "arguments: stored", FLAGGED, project(body("visit.day = timezone.now().date()  # <-\nvisit.save()"))),
    Form("UTC_DAY/now-date", "arguments: the default of a value", FLAGGED, project(body("return Visit.objects.create(day=days or timezone.now().date())  # <-"))),
    Form("UTC_DAY/now-date", "wrapping: the count of days left", FLAGGED, project(body("return (visit.day - timezone.now().date()).days  # <-"))),
    Form("UTC_DAY/now-date", "naming: an exact far use beside a rough one", FLAGGED, project(body("today = timezone.now().date()  # <-\nold = today - timedelta(days=90)\nreturn Visit.objects.filter(day__gt=old, day__lt=today)"))),
    Form("UTC_DAY/now-date", "strings: a zone with summer time", FLAGGED, project(HEAD + TODAY, SETTINGS.replace("America/Bogota", "Europe/London"))),
    Form("UTC_DAY/now-date", "binding: imported in the function", FLAGGED, project(body("from django.utils import timezone\nreturn visit.day == timezone.now().date()  # <-", ""))),
    Form("UTC_DAY/now-date", "arguments: one day after another", FLAGGED, project(body("today = timezone.now().date()  # <-\nreturn [Visit.objects.filter(day=today - timedelta(days=number)).count() for number in range(7)]"))),
    Form("UTC_DAY/now-date", "binding: a now of the project", NOT_FLAGGED, project(body("from shop.clock import now\nreturn visit.day == now().date()", ""), shop__clock="from django.utils import timezone\n\n\ndef now():\n    return timezone.localtime()\n")),
    Form("UTC_DAY/now-date", "async: a coroutine", FLAGGED, project(HEAD + "async def visits():\n    today = timezone.now().date()  # <-\n    return [row async for row in Visit.objects.filter(day=today)]\n")),
    Form("UTC_DAY/now-date", "iteration: compared in a loop", FLAGGED, project(body("today = timezone.now().date()  # <-\nfor row in Visit.objects.all():\n    if row.day == today:\n        print(row)"))),
    Form("UTC_DAY/now-date", "strings: UTC", NOT_FLAGGED, zone("America/Bogota", "UTC")),
    Form("UTC_DAY/now-date", "strings: a zone east of UTC", FLAGGED, project(HEAD + TODAY, SETTINGS.replace("America/Bogota", "Asia/Tokyo"))),
    Form("UTC_DAY/now-date", "strings: a zone equal to UTC all the year", NOT_FLAGGED, zone("America/Bogota", "Africa/Abidjan")),
    Form("UTC_DAY/now-date", "strings: from the environment", NOT_FLAGGED, zone("'America/Bogota'", "os.environ.get('TZ', 'America/Bogota')")),
    Form("UTC_DAY/now-date", "strings: USE_TZ off", NOT_FLAGGED, zone("USE_TZ = True", "USE_TZ = False")),
    Form("UTC_DAY/now-date", "strings: USE_TZ not written", NOT_FLAGGED, zone("USE_TZ = True\n", "")),
    Form("UTC_DAY/now-date", "strings: two zones", NOT_FLAGGED, zone("USE_TZ", "if DEBUG:\n    TIME_ZONE = 'UTC'\nUSE_TZ")),
    Form("UTC_DAY/now-date", "wrapping: a zone for each request", NOT_FLAGGED, project(HEAD + TODAY.replace("  # <-", ""), shop__middleware="from django.utils import timezone\n\n\ndef own_zone(get_response):\n    def run(request):\n        timezone.activate(request.user.zone)\n        return get_response(request)\n    return run\n")),
    Form("UTC_DAY/now-date", "arguments: a far border", NOT_FLAGGED, project(body("return Visit.objects.filter(day__gt=timezone.now().date() - timedelta(days=90))"))),
    Form("UTC_DAY/now-date", "arguments: a far border by a name", NOT_FLAGGED, project(body("today = timezone.now().date()\nreturn Visit.objects.filter(day__gt=today - timedelta(weeks=8))"))),
    Form("UTC_DAY/now-date", "arguments: a border of the caller", NOT_FLAGGED, project(body("return Visit.objects.filter(day__gt=timezone.now().date() - timedelta(days=days))"))),
    Form("UTC_DAY/now-date", "binding: both days in UTC", NOT_FLAGGED, project(body("return visit.made.date() == timezone.now().date()"))),
    Form("UTC_DAY/now-date", "wrapping: an age in years", NOT_FLAGGED, project(body("return (timezone.now().date() - visit.day).days // 365"))),
    Form("UTC_DAY/now-date", "wrapping: only the month", NOT_FLAGGED, project(body("today = timezone.now().date()\nreturn Visit.objects.filter(day__month=today.month, day__year=today.year, day__gte=today.replace(day=1))"))),
    Form("UTC_DAY/now-date", "wrapping: an age", NOT_FLAGGED, project(body("today = timezone.now().date()\nreturn visit.day < today.replace(year=today.year - 18)"))),
    Form("UTC_DAY/now-date", "wrapping: the month and the day itself", FLAGGED, project(body("today = timezone.now().date()  # <-\nfirst = today.replace(day=1)\nreturn Visit.objects.filter(day__range=(first, today))"))),
    Form("UTC_DAY/now-date", "binding: a zone for each request, another name", NOT_FLAGGED, project(HEAD + TODAY.replace("  # <-", ""), shop__middleware="from django.utils import timezone as tz\n\n\ndef own_zone(request):\n    tz.activate(request.user.zone)\n")),
    Form("UTC_DAY/now-date", "binding: a zone for each request, the module by its path", NOT_FLAGGED, project(HEAD + TODAY.replace("  # <-", ""), shop__middleware="import django.utils.timezone as clock\n\n\ndef own_zone(request):\n    clock.activate(request.user.zone)\n")),
    Form("UTC_DAY/now-date", "wrapping: a zone for each request, a long import", NOT_FLAGGED, project(HEAD + TODAY.replace("  # <-", ""), shop__middleware="from django.utils.timezone import (\n    activate,\n    now,\n)\n\n\ndef own_zone(request):\n    activate(request.user.zone)\n")),
    Form("UTC_DAY/now-date", "strings: the zone of a translation is no zone", FLAGGED, project(HEAD + TODAY, shop__texts="from django.utils import translation\n\n\ndef russian():\n    return translation.override('ru')\n")),
    Form("UTC_DAY/now-date", "binding: a day in UTC under a name", NOT_FLAGGED, project(body("made = visit.made.date()\nreturn made == timezone.now().date()"))),
    Form("UTC_DAY/now-date", "arguments: the caller gives the moment", NOT_FLAGGED, project(HEAD + "def visits(visit, moment=None):\n    if moment is None:\n        moment = timezone.now()\n    return visit.day == moment.date()\n")),
    Form("UTC_DAY/now-date", "arguments: the caller gives the function", NOT_FLAGGED, project("from django.utils.timezone import now\n\n\ndef visits(visit, now=now):\n    return visit.day == now().date()\n")),
    Form("UTC_DAY/now-date", "binding: another now inside the function", NOT_FLAGGED, project(body("from shop.clock import now\nreturn visit.day == now().date()", "from django.utils.timezone import now\n\n\n"), shop__clock="from django.utils import timezone\n\n\ndef now():\n    return timezone.localtime()\n")),
    Form("UTC_DAY/now-date", "strings: the name of a file with format()", NOT_FLAGGED, project(body("return 'visits-{}.csv'.format(timezone.now().date())"))),
    Form("UTC_DAY/now-date", "strings: the name of a file with %", NOT_FLAGGED, project(body("return 'visits-%s.csv' % timezone.now().date()"))),
    Form("UTC_DAY/now-date", "strings: the name of a file", NOT_FLAGGED, project(body("return f'visits-{timezone.now().date()}.csv'"))),
    Form("UTC_DAY/now-date", "strings: a text about it", NOT_FLAGGED, project(HEAD + "def visits():\n    \"\"\"Never timezone.now().date() here.\"\"\"\n    return timezone.localdate()  # not timezone.now().date()\n")),
    Form("UTC_DAY/now-date", "receiver: datetime.now()", NOT_FLAGGED, project(body("return visit.day == datetime.now().date()", "from datetime import datetime\n\nfrom django.utils import timezone\n\n\n"))),
    Form("UTC_DAY/now-date", "receiver: the local moment", NOT_FLAGGED, project(body("return visit.day == timezone.localtime(timezone.now()).date()"))),
]

AXES = {"UTC_DAY/now-date": {"py2": "n/a: django.utils.timezone.localdate() needs Django 1.11", "js": "n/a: Django"}}
