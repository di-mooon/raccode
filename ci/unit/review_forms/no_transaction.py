"""Forms of the NO_TRANSACTION sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/services.py",)


MODELS = '''
from django.db import models


class Invite(models.Model):
    times_used = models.IntegerField(default=0)


class Link(models.Model):
    url = models.CharField(max_length=200)
    issue_id = models.IntegerField()


class Member(models.Model):
    user_id = models.IntegerField()
    project_id = models.IntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user_id", "project_id"], name="one_member")]


class Job(models.Model):
    name = models.CharField(max_length=20)


class Step(models.Model):
    job = models.ForeignKey(Job, on_delete=models.CASCADE)
'''


def with_models(code, path="app/services.py"):
    return {"app/models.py": MODELS, path: code}


SHOP = '''
from django.db import models


class Group(models.Model):
    name = models.CharField(max_length=9)


class Job(models.Model):
    code = models.CharField(max_length=9)


class Invite(models.Model):
    code = models.CharField(max_length=9)
    times_used = models.IntegerField(default=0)
    group = models.ForeignKey(Group, related_name="invites", on_delete=models.CASCADE)


class Card(models.Model):
    invite = models.ForeignKey(Invite, on_delete=models.CASCADE)


class Item(models.Model):
    stock = models.IntegerField(default=0)


class Line(models.Model):
    owner = models.ForeignKey("auth.User", on_delete=models.CASCADE)
    item = models.ForeignKey(Item, on_delete=models.CASCADE)
    pieces = models.IntegerField(default=1)


class Delivery(models.Model):
    attempts = models.IntegerField(default=0)
'''
LIMIT = "from app.models import Invite\n\n\ndef is_full(invite: Invite):\n    return invite.times_used >= 5\n"


def in_shop(code, use="", path="app/services.py"):
    """use: app/use.py, another file that reads the number."""
    return {"app/models.py": SHOP, "app/use.py": use, path: code}


def used_once(use, lines="    invite = Invite.objects.get(code=code)\n", mark="  # <-", head=""):
    return in_shop("from django.db import IntegrityError, transaction\nfrom app.models import Group, Invite, Job\n\n\n" + head + "def register(code, key):\n" + lines
                   + "    invite.times_used += 1" + mark + "\n    invite.save()\n", use)

SQLA = '''
from sqlalchemy import Column, Integer, String, select
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class Member(Base):
    __tablename__ = "member"
    id = Column(Integer, primary_key=True)
    email = Column(String)


class Tag(Base):
    __tablename__ = "tag"
    id = Column(Integer, primary_key=True)
    name = Column(String, unique=True)
'''


FORMS = [
    Form("NO_TRANSACTION/change-then-write", "binding: a parameter's number changed, saved, another row written", FLAGGED, with_models('''
from app.models import Link


def like(post, user):
    post.likes += 1  # <-
    post.save()
    Link.objects.create(url=user, issue_id=post.pk)
''')),
    Form("NO_TRANSACTION/change-then-write", "wrapping: every caller runs it in transaction.atomic", NOT_FLAGGED, with_models('''
from django.db import transaction
from app.models import Link


def like(post, user):
    post.likes += 1  # <-
    post.save()
    Link.objects.create(url=user, issue_id=post.pk)


def like_view(post, user):
    with transaction.atomic():
        like(post, user)
''')),
    Form("NO_TRANSACTION/lost-update", "receiver: Model.objects.get(...) number += 1 and save, a limit is compared with it elsewhere", FLAGGED, used_once(LIMIT)),
    Form("NO_TRANSACTION/lost-update", "data: the number decides nothing", NOT_FLAGGED, used_once("")),
    Form("NO_TRANSACTION/lost-update-hint", "data: the number decides nothing", FLAGGED, used_once("")),
    Form("NO_TRANSACTION/lost-update-hint", "data: a limit is compared with it", NOT_FLAGGED, used_once(LIMIT)),
    Form("NO_TRANSACTION/lost-update", "data: filter with a size in another file", FLAGGED, used_once('from app.models import Card, Invite\n\n\ndef ask(rows):\n    return Invite.objects.filter(times_used__gte=5)\n')),
    Form("NO_TRANSACTION/lost-update", "data: filter by a path from another model", FLAGGED, used_once('from app.models import Card, Invite\n\n\ndef ask(rows):\n    return Card.objects.filter(invite__times_used__gte=5)\n')),
    Form("NO_TRANSACTION/lost-update", "data: filter by an equal number", FLAGGED, used_once('from app.models import Card, Invite\n\n\ndef ask(rows):\n    return Invite.objects.exclude(times_used=5)\n')),
    Form("NO_TRANSACTION/lost-update", "data: a counter that goes up is only shown when it is above zero", NOT_FLAGGED, used_once('from app.models import Card, Invite\n\n\ndef ask(rows):\n    return [one for one in Invite.objects.all() if one.times_used > 0]\n')),
    Form("NO_TRANSACTION/lost-update", "data: a counter that goes up by one is only sorted by", NOT_FLAGGED, used_once('from app.models import Card, Invite\n\n\ndef ask(rows):\n    return Invite.objects.order_by("-times_used")\n')),
    Form("NO_TRANSACTION/lost-update", "data: sorted(key=lambda) of a counter that goes up by one", NOT_FLAGGED, used_once('from app.models import Card, Invite\n\n\ndef ask(rows):\n    return sorted(rows, key=lambda one: one.times_used)\n')),
    Form("NO_TRANSACTION/lost-update", "data: a new row is made with a number", NOT_FLAGGED, used_once('from app.models import Card, Invite\n\n\ndef ask(rows):\n    return Invite.objects.create(times_used=5)\n')),
    Form("NO_TRANSACTION/lost-update", "receiver: the row above is locked before the read", NOT_FLAGGED, used_once(LIMIT, lines='    group = Group.objects.select_for_update().get(pk=key)\n    invite = Invite.objects.get(group=group, code=code)\n')),
    Form("NO_TRANSACTION/lost-update", "receiver: the row above is locked after the read", FLAGGED, used_once(LIMIT, lines='    invite = Invite.objects.get(code=code)\n    group = Group.objects.select_for_update().get(pk=invite.group_id)\n    group.touch()\n')),
    Form("NO_TRANSACTION/lost-update", "receiver: the lock may fail and the function goes on", FLAGGED, used_once(LIMIT, lines='    try:\n        group = Group.objects.select_for_update().get(pk=key)\n    except IntegrityError:\n        group = Group.objects.get(pk=key)\n    invite = Invite.objects.get(group=group, code=code)\n')),
    Form("NO_TRANSACTION/lost-update", "receiver: the block that holds the lock has ended", FLAGGED, used_once(LIMIT, lines='    with transaction.atomic():\n        group = Group.objects.select_for_update().get(pk=key)\n    invite = Invite.objects.get(group=group, code=code)\n')),
    Form("NO_TRANSACTION/lost-update", "receiver: another row is locked", FLAGGED, used_once(LIMIT, lines='    job = Job.objects.select_for_update().get(pk=key)\n    job.touch()\n    invite = Invite.objects.get(code=code)\n')),
    Form("NO_TRANSACTION/lost-update", "receiver: the row belongs to one made here", NOT_FLAGGED, used_once(LIMIT, lines='    group = Group.objects.create(name=key)\n    invite = Invite.objects.get(group=group)\n')),
    Form("NO_TRANSACTION/lost-update", "arguments: a helper of the project locks only when asked to, and is asked", NOT_FLAGGED, used_once(
        LIMIT, "    group = get_group(key, lock=True)\n    invite = Invite.objects.get(group_id=key, code=code)\n",
        head="def get_group(key, lock=False):\n    rows = Group.objects.select_for_update() if lock else Group.objects\n    return rows.get(pk=key)\n\n\n")),
    Form("NO_TRANSACTION/lost-update", "arguments: the same helper is not asked to lock", FLAGGED, used_once(
        LIMIT, "    group = get_group(key)\n    invite = Invite.objects.get(group_id=group.pk, code=code)\n",
        head="def get_group(key, lock=False):\n    rows = Group.objects.select_for_update() if lock else Group.objects\n    return rows.get(pk=key)\n\n\n")),
    Form("NO_TRANSACTION/lost-update", "binding: stock taken down after a test for zero", FLAGGED, in_shop('''
from app.models import Item


def sell(pk):
    item = Item.objects.get(pk=pk)
    if item.stock > 0:
        item.stock -= 1  # <-
        item.save()
''')),
    Form("NO_TRANSACTION/lost-update", "wrapping: who asks changes a line of their own list", NOT_FLAGGED, in_shop('''
from app.models import Line


def more(request, pk):
    line = Line.objects.get(owner=request.user, item=pk)
    line.pieces += 1
    line.save()
    return line.pieces * 3
''')),
    Form("NO_TRANSACTION/lost-update", "wrapping: the same list, another place writes the lines of everybody", FLAGGED, in_shop('''
from app.models import Line


def more(request, pk):
    line = Line.objects.get(owner=request.user, item=pk)
    line.pieces += 1  # <-
    line.save()
    return line.pieces * 3
''', use='''
from app.models import Line


def correct(pk, pieces):
    line = Line.objects.get(pk=pk)
    line.pieces = pieces
    line.save()
''')),
    Form("NO_TRANSACTION/lost-update", "wrapping: a line of the own list whose number is a limit", FLAGGED, in_shop('''
from app.models import Line


def more(request, pk):
    line = Line.objects.get(owner=request.user, item=pk)
    if line.pieces >= 5:
        return None
    line.pieces += 1  # <-
    line.save()
''')),
    Form("NO_TRANSACTION/lost-update", "wrapping: a task counts its own tries", NOT_FLAGGED, in_shop('''
from celery import shared_task
from app.models import Delivery


@shared_task(bind=True)
def deliver(self, pk):
    delivery = Delivery.objects.get(pk=pk)
    delivery.attempts += 1
    delivery.save()
    if delivery.attempts < 5:
        self.retry()
''')),
    Form("NO_TRANSACTION/lost-update", "wrapping: a method nobody calls, the name belongs to another class", NOT_FLAGGED, in_shop('''
from app.models import Invite


class Old:
    def register(self, code):
        invite = Invite.objects.get(code=code)
        invite.times_used += 1
        invite.save()


class New:
    def register(self, code):
        return code


def use(code):
    return New().register(code)
''', use=LIMIT)),
    Form("NO_TRANSACTION/lost-update", "receiver: the row read with select_for_update", NOT_FLAGGED, with_models('''
from django.db import transaction
from app.models import Invite


def register(code):
    with transaction.atomic():
        invite = Invite.objects.select_for_update().get(pk=code)
        invite.times_used += 1  # <-
        invite.save()
''')),
    Form("NO_TRANSACTION/lost-update", "receiver: get_object_or_404 of the locked rows", NOT_FLAGGED, used_once(
        LIMIT, "    invite = get_object_or_404(Invite.objects.select_for_update(), code=code)\n", mark="", head="from django.shortcuts import get_object_or_404\n\n\n")),
    Form("NO_TRANSACTION/lost-update", "receiver: only a row in another argument is locked", FLAGGED, used_once(
        LIMIT, "    invite = Invite.objects.get(code=code, group__in=Group.objects.select_for_update().filter(name=key))\n")),
    Form("NO_TRANSACTION/lost-update", "binding: another statement on the same line", FLAGGED, used_once(LIMIT, mark='; invite.code = "a"  # <-')),
    Form("NO_TRANSACTION/lost-update-hint", "iteration: a number that decides nothing before one that does", FLAGGED, in_shop('''
from django.db import transaction
from app.models import Invite, Item


@transaction.atomic
def sell(pk, code):
    invite = Invite.objects.get(code=code)
    item = Item.objects.get(pk=pk)
    invite.times_used += 1  # <-
    invite.save()
    if item.stock > 0:
        item.stock -= 1
        item.save()
''')),
    Form("NO_TRANSACTION/lost-update", "iteration: a number that decides something after one that does not", FLAGGED, in_shop('''
from django.db import transaction
from app.models import Invite, Item


@transaction.atomic
def sell(pk, code):
    invite = Invite.objects.get(code=code)
    item = Item.objects.get(pk=pk)
    invite.times_used += 1
    invite.save()
    if item.stock > 0:
        item.stock -= 1  # <-
        item.save()
''')),
    Form("NO_TRANSACTION/lost-update", "strings: a text put before a title", NOT_FLAGGED, with_models('''
from app.models import Job


def mark(pk):
    job = Job.objects.get(pk=pk)
    job.name = "[ERROR] " + job.name
    job.save()
''')),
    Form("NO_TRANSACTION/lost-update", "wrapping: only a command run by hand calls it", NOT_FLAGGED, with_models('''
from django.core.management.base import BaseCommand
from app.models import Invite


class Command(BaseCommand):
    def handle(self, *args, **options):
        invite = Invite.objects.get(pk=1)
        invite.times_used += 1
        invite.save()
''', path="app/management/commands/add_use.py")),
    Form("NO_TRANSACTION/check-then-create", "naming: if Model.objects.filter(...).exists(): return; Model.objects.create(...)", FLAGGED, with_models('''
from app.models import Link


def add_link(url, issue_id):
    if Link.objects.filter(url=url, issue_id=issue_id).exists():
        return None
    return Link.objects.create(url=url, issue_id=issue_id)  # <-
''')),
    Form("NO_TRANSACTION/check-then-create", "receiver: the model has a UniqueConstraint", NOT_FLAGGED, with_models('''
from app.models import Member


def invite(user_id, project_id):
    if Member.objects.filter(user_id=user_id, project_id=project_id).exists():
        return None
    return Member.objects.create(user_id=user_id, project_id=project_id)  # <-
''')),
    Form("NO_TRANSACTION/check-then-create", "wrapping: an interactive management command", NOT_FLAGGED, with_models('''
from django.core.management.base import BaseCommand
from app.models import Link


class Command(BaseCommand):
    def handle(self, *args, **options):
        if Link.objects.filter(url="x", issue_id=1).exists():
            return
        Link.objects.create(url="x", issue_id=1)  # <-
''', "app/management/commands/create_dummy_data.py")),
    Form("NO_TRANSACTION/dependent-writes", "wrapping: a Celery task get_or_creates a row and writes another with it", FLAGGED, with_models('''
from celery import shared_task
from app.models import Job, Step


@shared_task
def build(name):
    job, _ = Job.objects.get_or_create(name=name)
    Step.objects.create(job=job)  # <-
''')),
    Form("NO_TRANSACTION/dependent-writes", "wrapping: a management command run by an operator", NOT_FLAGGED, with_models('''
from django.core.management.base import BaseCommand
from app.models import Job, Step


class Command(BaseCommand):
    def handle(self, *args, **options):
        job, _ = Job.objects.get_or_create(name="default")
        Step.objects.create(job=job)  # <-
''', "app/management/commands/register_defaults.py")),
    Form("NO_TRANSACTION/dependent-writes", "wrapping: the task wraps both writes in transaction.atomic", NOT_FLAGGED, with_models('''
from celery import shared_task
from django.db import transaction
from app.models import Job, Step


@shared_task
def build(name):
    with transaction.atomic():
        job, _ = Job.objects.get_or_create(name=name)
        Step.objects.create(job=job)  # <-
''')),
    Form("NO_TRANSACTION/check-then-add", "naming: execute(select(M).where(...)).scalar_one_or_none(), then add(M(...))", FLAGGED, SQLA + '''

def join(session, email):
    member = session.execute(select(Member).where(Member.email == email)).scalar_one_or_none()
    if member is None:
        session.add(Member(email=email))  # <-
        session.commit()
''', "app/members.py"),
    Form("NO_TRANSACTION/check-then-add", "receiver: session.query(M).filter_by(...).first() and an early return", FLAGGED, SQLA + '''

def join(db, email):
    found = db.query(Member).filter_by(email=email).first()
    if found:
        return found
    member = Member(email=email)
    db.add(member)  # <-
    db.commit()
    return member
''', "app/members.py"),
    Form("NO_TRANSACTION/check-then-add", "async: await session.execute(...) in an async function", FLAGGED, SQLA + '''

async def join(session, email):
    found = (await session.execute(select(Member).where(Member.email == email))).scalar_one_or_none()
    if not found:
        session.add(Member(email=email))  # <-
        await session.commit()
''', "app/members.py"),
    Form("NO_TRANSACTION/check-then-add", "wrapping: IntegrityError caught around commit", NOT_FLAGGED, SQLA + '''
from sqlalchemy.exc import IntegrityError


def join(session, email):
    member = session.execute(select(Member).where(Member.email == email)).scalar_one_or_none()
    if member is None:
        session.add(Member(email=email))  # <-
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
''', "app/members.py"),
    Form("NO_TRANSACTION/check-then-add", "arguments: the read locks the row with with_for_update()", NOT_FLAGGED, SQLA + '''

def join(session, email):
    member = session.execute(select(Member).where(Member.email == email).with_for_update()).scalar_one_or_none()
    if member is None:
        session.add(Member(email=email))  # <-
        session.commit()
''', "app/members.py"),
    Form("NO_TRANSACTION/check-then-add", "binding: the model has a unique column", NOT_FLAGGED, SQLA + '''

def tag(session, name):
    found = session.scalar(select(Tag).where(Tag.name == name))
    if found is None:
        session.add(Tag(name=name))  # <-
        session.commit()
''', "app/members.py"),
    Form("NO_TRANSACTION/check-then-add", "strings: the read is by the primary key (filter_by(id=...))", NOT_FLAGGED, SQLA + '''

def ensure(session, member_id):
    found = session.query(Member).filter_by(id=member_id).first()
    if found is None:
        session.add(Member(id=member_id))  # <-
        session.commit()
''', "app/members.py"),
    Form("NO_TRANSACTION/check-then-add", "wrapping: start-up provisioning that runs once", NOT_FLAGGED, SQLA + '''

def provision_default_member(session):
    member = session.execute(select(Member).where(Member.email == "admin@example.com")).scalar_one_or_none()
    if member is None:
        session.add(Member(email="admin@example.com"))  # <-
        session.commit()
''', "app/members.py"),
    Form("NO_TRANSACTION/check-then-add", "arguments: the primary key is built from the inputs", NOT_FLAGGED, SQLA + '''

def join(session, team, email):
    member = session.execute(select(Member).where(Member.email == email)).scalar_one_or_none()
    if member is None:
        session.add(Member(id=f"{team}_{email}", email=email))  # <-
        session.commit()
''', "app/members.py"),
    Form("NO_TRANSACTION/check-then-add", "arguments: the primary key is a new uuid4()", FLAGGED, SQLA + '''
import uuid


def join(session, email):
    member = session.execute(select(Member).where(Member.email == email)).scalar_one_or_none()
    if member is None:
        session.add(Member(id=str(uuid.uuid4()), email=email))  # <-
        session.commit()
''', "app/members.py"),
    Form("NO_TRANSACTION/check-then-add", "naming: the added row is of another model", NOT_FLAGGED, SQLA + '''

def note(session, email):
    member = session.execute(select(Member).where(Member.email == email)).scalar_one_or_none()
    if member is None:
        session.add(Tag(name=email))  # <-
        session.commit()
''', "app/members.py"),
]

ROW_AXES = {
    "naming": "n/a: the types of the rows decide, not names",
    "receiver": "n/a: the row is known by its model",
    "iteration": "n/a: a loop is the same form",
    "binding": "n/a: the flow of the function follows the variables",
    "strings": "n/a: no text decides the form",
    "wrapping": "n/a: a call around it does not change the write",
    "async": "n/a: the async ORM has the same calls with an a in front",
    "py2": "n/a: the project model reads Python 3 only",
    "js": "n/a: Python only",
}
AXES = {
    "NO_TRANSACTION/claimed-twice": ROW_AXES,
    "NO_TRANSACTION/limit-passed": ROW_AXES,
    "NO_TRANSACTION/second-row-breaks-get": ROW_AXES,
    "NO_TRANSACTION/second-row-breaks-question": ROW_AXES,
    "NO_TRANSACTION/balance-race": ROW_AXES,
    "NO_TRANSACTION/check-then-add": {
        "iteration": "n/a: one read and one add in the function; a loop is the same form",
        "strings": "n/a: no strings decide the form",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "NO_TRANSACTION/change-then-write": {
        "naming": "n/a: += and = x + n are one helper (number_changes)",
        "receiver": "n/a: the saved object is the receiver",
        "arguments": "n/a: arguments of the writes do not change the form",
        "iteration": "n/a: a loop is the same form",
        "strings": "n/a: no strings decide the form",
        "async": "n/a: the async ORM is not followed by these checks",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "NO_TRANSACTION/lost-update": {
        "naming": "n/a: += and = x + n are one helper",
        "arguments": "n/a: lookup arguments do not matter",
        "iteration": "n/a: a loop is the same form",
        "binding": "n/a: get/get_object_or_404 are the bindings",
        "async": "n/a: the async ORM is not followed by these checks",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "NO_TRANSACTION/lost-update-hint": {
        "naming": "n/a: the forms of lost-update; only the use of the number decides between the two",
        "receiver": "n/a: the forms of lost-update; only the use of the number decides between the two",
        "arguments": "n/a: the forms of lost-update; only the use of the number decides between the two",
        "iteration": "n/a: the forms of lost-update; only the use of the number decides between the two",
        "binding": "n/a: the forms of lost-update; only the use of the number decides between the two",
        "strings": "n/a: the forms of lost-update; only the use of the number decides between the two",
        "wrapping": "n/a: the forms of lost-update; only the use of the number decides between the two",
        "async": "n/a: the async ORM is not followed by these checks",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "NO_TRANSACTION/check-then-create": {
        "arguments": "n/a: the filter arguments are not compared with the create",
        "iteration": "n/a: a loop is the same form",
        "binding": "n/a: the check is an if on exists()",
        "strings": "n/a: no strings decide the form",
        "async": "n/a: the async ORM is not followed by these checks",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "NO_TRANSACTION/dependent-writes": {
        "naming": "n/a: create/get_or_create/update_or_create are one helper",
        "receiver": "n/a: Model.objects only",
        "arguments": "n/a: the created name in the arguments is the form",
        "iteration": "n/a: a loop is the same form",
        "binding": "n/a: the created variable is the binding",
        "strings": "n/a: no strings decide the form",
        "async": "n/a: the async ORM is not followed by these checks",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
}


# ---------- forms in a small Django project ----------
RACE_MODELS = '''from django.conf import settings
from django.db import models


class Account(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    balance = models.DecimalField(max_digits=12, decimal_places=2)
    views = models.IntegerField(default=0)


class Coupon(models.Model):
    code = models.CharField(max_length=20, unique=True)
    used = models.BooleanField(default=False)
    amount = models.DecimalField(max_digits=12, decimal_places=2)

    def is_open(self):
        return not self.used


class Credit(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    amount = models.DecimalField(max_digits=12, decimal_places=2)


class CouponUse(models.Model):
    coupon = models.OneToOneField(Coupon, on_delete=models.CASCADE)


class Event(models.Model):
    capacity = models.IntegerField()
    seats_left = models.IntegerField()
    stock = models.PositiveIntegerField()


class Ticket(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="tickets")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)


class Booking(models.Model):
    room = models.IntegerField()
    start = models.DateTimeField()
    end = models.DateTimeField()


class Cart(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)


class Wish(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=20)

    class Meta:
        unique_together = [("user", "name")]
'''
RACE_SUPPORT_FILES = {
    "manage.py": "import os\n\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'proj.settings')\n", "proj/__init__.py": "", "shop/__init__.py": "",
    "proj/settings.py": "ROOT_URLCONF = 'proj.urls'\nINSTALLED_APPS = ['shop']\nMIDDLEWARE = []\n",
    "proj/urls.py": "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('go/', views.go), path('cart/', views.show_cart)]\n",
    "shop/models.py": RACE_MODELS,
    "shop/views.py": "def go(request):\n    return None\n\n\ndef show_cart(request):\n    return None\n",
    "shop/reads.py": "from shop.models import Cart, Wish\n\n\ndef cart_of(user):\n    return Cart.objects.get(user=user)\n\n\n"
                     "def wish_of(user, name):\n    return Wish.objects.get(user=user, name=name)\n",
}
RACE_HEAD = "from django.db import transaction\nfrom django.db.models import F\nfrom django.http import HttpResponse\nfrom django.shortcuts import get_object_or_404\n\n" \
       "from shop.models import Account, Booking, Cart, Coupon, CouponUse, Credit, Event, Ticket, Wish\n\n\n" \
       "def show_cart(request):\n    return HttpResponse()\n\n\n"


def race(*lines, decorator="", more=""):
    return RACE_HEAD + more + decorator + "def go(request):\n" + "".join("    " + line + "\n" for line in lines) + "    return HttpResponse()\n"


RACE_COUPON = "coupon = get_object_or_404(Coupon, code=request.POST['code'])"
RACE_BADGE = "from django.db import models\n\n\nclass Badge(models.Model):\n    user = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n" \
        "    number = models.IntegerField(unique=True)\n\n\n"
PAY_FORM = "from django import forms\n\nfrom shop.models import Account\n\n\nclass PayForm(forms.Form):\n    account = forms.ModelChoiceField(queryset=Account.objects.all())\n    sum = forms.DecimalField()\n"
PAY_VIEW = "from django.views.generic import FormView\n\nfrom shop.forms import PayForm\n\n\ndef show_cart(request):\n    return None\n\n\nclass Pay(FormView):\n    form_class = PayForm\n\n" \
    "    def form_valid(self, form):\n        account = form.cleaned_data['account']\n        account.balance -= form.cleaned_data['sum']  # <-\n        account.save()\n        return super().form_valid(form)\n\n\ngo = Pay.as_view()\n"
ORDER_API = '''from rest_framework import serializers, viewsets

from shop.models import Event, Ticket


class LineSerializer(serializers.Serializer):
    event_id = serializers.PrimaryKeyRelatedField(source="product", queryset=Event.objects.all())
    count = serializers.IntegerField()


class OrderSerializer(serializers.ModelSerializer):
    lines = LineSerializer(source="items", many=True)

    class Meta:
        model = Ticket
        fields = ["lines"]

    def create(self, validated_data):
        items = validated_data.pop("items")
        ticket = Ticket.objects.create(**validated_data)
        for item in items:
            product = item["product"]
            if product.stock < item["count"]:
                raise serializers.ValidationError("sold out")
            product.stock -= item["count"]  # <-
            product.save()
        return ticket


class Orders(viewsets.ModelViewSet):
    queryset = Ticket.objects.all()
    serializer_class = OrderSerializer
'''
STOCK_API = {
    "app/tables.py": '''from sqlalchemy import Column, Integer
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class Product(Base):
    __tablename__ = "product"
    id = Column(Integer, primary_key=True)
    stock = Column(Integer)
''',
    "app/api.py": '''from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.tables import Product

router = APIRouter()


@router.post("/take/{product_id}")
def take(product_id: int, count: int, db: Session = Depends(get_db)):
    product = db.query(Product).filter(Product.id == product_id).first()
    if product.stock < count:
        raise HTTPException(409)
    product.stock -= count  # <-
    db.commit()
'''}
RACE_FORMS = [
    Form("NO_TRANSACTION/claimed-twice", "arguments: flag asked, a row made, flag set", FLAGGED, race(
        RACE_COUPON, "if coupon.used:", "    return HttpResponse(status=400)", "Credit.objects.create(user=request.user, amount=coupon.amount)", "coupon.used = True  # <-", "coupon.save()")),
    Form("NO_TRANSACTION/claimed-twice", "arguments: the question is a method of the row", FLAGGED, race(
        RACE_COUPON, "if coupon.is_open():", "    coupon.used = True  # <-", "    coupon.save(update_fields=['used'])", "    Credit.objects.create(user=request.user, amount=coupon.amount)")),
    Form("NO_TRANSACTION/claimed-twice", "arguments: the number of another row grows", FLAGGED, race(
        RACE_COUPON, "if coupon.used:", "    return HttpResponse(status=400)", "Account.objects.filter(user=request.user).update(balance=F('balance') + coupon.amount)",
        "coupon.used = True  # <-", "coupon.save()")),
    Form("NO_TRANSACTION/claimed-twice", "arguments: atomic alone locks nothing", FLAGGED, race(
        RACE_COUPON, "if coupon.used:", "    return HttpResponse(status=400)", "Credit.objects.create(user=request.user, amount=coupon.amount)", "coupon.used = True  # <-", "coupon.save()",
        decorator="@transaction.atomic\n")),
    Form("NO_TRANSACTION/claimed-twice", "arguments: row lock", NOT_FLAGGED, race(
        "coupon = Coupon.objects.select_for_update().get(code=request.POST['code'])", "if coupon.used:", "    return HttpResponse(status=400)",
        "Credit.objects.create(user=request.user, amount=coupon.amount)", "coupon.used = True  # <-", "coupon.save()", decorator="@transaction.atomic\n")),
    Form("NO_TRANSACTION/claimed-twice", "arguments: a unique rule refuses the second row", NOT_FLAGGED, race(
        RACE_COUPON, "if coupon.used:", "    return HttpResponse(status=400)", "CouponUse.objects.create(coupon=coupon)", "coupon.used = True  # <-", "coupon.save()")),
    Form("NO_TRANSACTION/claimed-twice", "arguments: nothing is done twice", NOT_FLAGGED, race(
        RACE_COUPON, "if coupon.used:", "    return HttpResponse(status=400)", "coupon.used = True  # <-", "coupon.save()")),
    Form("NO_TRANSACTION/claimed-twice", "arguments: the state is not asked", NOT_FLAGGED, race(
        RACE_COUPON, "Credit.objects.create(user=request.user, amount=coupon.amount)", "coupon.used = True  # <-", "coupon.save()")),
    Form("NO_TRANSACTION/claimed-twice", "arguments: nobody calls it from a request", NOT_FLAGGED, race(more=(
        "def repair(code, user):\n    coupon = Coupon.objects.get(code=code)\n    if coupon.used:\n        return\n    Credit.objects.create(user=user, amount=1)\n"
        "    coupon.used = True  # <-\n    coupon.save()\n\n\n"))),
    Form("NO_TRANSACTION/limit-passed", "arguments: count against the capacity", FLAGGED, race(
        "event = get_object_or_404(Event, pk=request.POST['event'])", "if event.tickets.count() >= event.capacity:", "    return HttpResponse(status=409)",
        "Ticket.objects.create(event=event, user=request.user)  # <-")),
    Form("NO_TRANSACTION/limit-passed", "arguments: the count stands in a variable", FLAGGED, race(
        "event = get_object_or_404(Event, pk=request.POST['event'])", "taken = Ticket.objects.filter(event=event).count()", "left = event.capacity - taken", "if left > 5:",
        "    Ticket.objects.create(event=event, user=request.user)  # <-")),
    Form("NO_TRANSACTION/limit-passed", "arguments: a span of time is asked", FLAGGED, race(
        "start, end = request.POST['start'], request.POST['end']", "if Booking.objects.filter(room=1, start__lt=end, end__gt=start).exists():", "    return HttpResponse(status=409)",
        "Booking.objects.create(room=1, start=start, end=end)  # <-")),
    Form("NO_TRANSACTION/limit-passed", "arguments: a step in the database after the question", FLAGGED, race(
        "event = get_object_or_404(Event, pk=request.POST['event'])", "if event.seats_left < 1:", "    return HttpResponse(status=409)",
        "Event.objects.filter(pk=event.pk).update(seats_left=F('seats_left') - 1)  # <-")),
    Form("NO_TRANSACTION/limit-passed", "arguments: the filter asks again", NOT_FLAGGED, race(
        "event = get_object_or_404(Event, pk=request.POST['event'])", "if event.seats_left < 1:", "    return HttpResponse(status=409)",
        "Event.objects.filter(pk=event.pk, seats_left__gte=1).update(seats_left=F('seats_left') - 1)  # <-")),
    Form("NO_TRANSACTION/limit-passed", "arguments: the database refuses a number below zero", NOT_FLAGGED, race(
        "event = get_object_or_404(Event, pk=request.POST['event'])", "if event.stock < 1:", "    return HttpResponse(status=409)",
        "Event.objects.filter(pk=event.pk).update(stock=F('stock') - 1)  # <-")),
    Form("NO_TRANSACTION/limit-passed", "arguments: row lock on the parent", NOT_FLAGGED, race(
        "with transaction.atomic():", "    event = Event.objects.select_for_update().get(pk=request.POST['event'])", "    if event.tickets.count() < event.capacity:",
        "        Ticket.objects.create(event=event, user=request.user)  # <-")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: a field of the row is made by a function nobody can read", FLAGGED, {
        "shop/members.py": "from django.db import models\n\nfrom outside import fields, picture\n\n\nclass Member(models.Model):\n    outside_id = models.IntegerField()\n    text = fields.MarkupField()\n    face = picture()\n",
        "shop/views.py": race("Member.objects.get_or_create(outside_id=request.POST['id'])  # <-", more="from shop.members import Member\n\n\n")}),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: get_or_create without a unique rule", FLAGGED, race("cart, _ = Cart.objects.get_or_create(user=request.user)  # <-")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: a check and a create, get() elsewhere", FLAGGED, race(
        "if not Cart.objects.filter(user=request.user).exists():", "    Cart.objects.create(user=request.user)  # <-")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: except DoesNotExist", FLAGGED, race(
        "try:", "    cart = Cart.objects.get(user=request.user)", "except Cart.DoesNotExist:", "    cart = Cart.objects.create(user=request.user)  # <-")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: unique_together covers the fields", NOT_FLAGGED, race("Wish.objects.get_or_create(user=request.user, name=request.POST['name'])  # <-")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: a script with SQL covers the fields", NOT_FLAGGED, {
        "shop/views.py": race("Cart.objects.get_or_create(user=request.user)  # <-"),
        "schema.sql": "CREATE TABLE `shop_cart` (\n  `id` int NOT NULL,\n  `user_id` int NOT NULL,\n  PRIMARY KEY (`id`),\n  UNIQUE KEY `one_cart` (`user_id`)\n);\n"}),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: RunSQL adds the unique rule", NOT_FLAGGED, {
        "shop/views.py": race("Cart.objects.get_or_create(user=request.user)  # <-"), "shop/migrations/__init__.py": "",
        "shop/migrations/0002_one_cart.py": "from django.db import migrations\n\n\nclass Migration(migrations.Migration):\n    operations = [migrations.RunSQL("
                                            "'CREATE UNIQUE INDEX one_cart ON shop_cart (user_id)')]\n"}),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: a later script drops the unique index", FLAGGED, {
        "shop/views.py": race("Cart.objects.get_or_create(user=request.user)  # <-"), "schema.sql": "CREATE UNIQUE INDEX one_cart ON shop_cart (user_id);\nDROP INDEX one_cart;\n"}),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: the script drops the index and makes it again", NOT_FLAGGED, {
        "shop/views.py": race("Cart.objects.get_or_create(user=request.user)  # <-"), "schema.sql": "DROP INDEX IF EXISTS one_cart;\nCREATE UNIQUE INDEX one_cart ON shop_cart (user_id);\n"}),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: the unique index stands in a comment of the script", FLAGGED, {
        "shop/views.py": race("Cart.objects.get_or_create(user=request.user)  # <-"), "schema.sql": "-- CREATE UNIQUE INDEX one_cart ON shop_cart (user_id);\nSELECT 1;\n"}),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: only the way back of RunSQL makes the unique index", FLAGGED, {
        "shop/views.py": race("Cart.objects.get_or_create(user=request.user)  # <-"), "shop/migrations/__init__.py": "",
        "shop/migrations/0003_many_carts.py": "from django.db import migrations\n\n\nclass Migration(migrations.Migration):\n    operations = [migrations.RunSQL("
                                              "'DROP INDEX one_cart', reverse_sql='CREATE UNIQUE INDEX one_cart ON shop_cart (user_id)')]\n"}),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: the script is about another table", FLAGGED, {
        "shop/views.py": race("Cart.objects.get_or_create(user=request.user)  # <-"), "schema.sql": "CREATE TABLE shop_cart_old (user_id int NOT NULL, UNIQUE (user_id));\n"}),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: the unique index of the script has a condition", FLAGGED, {
        "shop/views.py": race("Cart.objects.get_or_create(user=request.user)  # <-"), "schema.sql": "CREATE UNIQUE INDEX one_cart ON shop_cart (user_id) WHERE closed;\n"}),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: the primary key", NOT_FLAGGED, race("Cart.objects.update_or_create(id=1, defaults={'user': request.user})  # <-")),
    Form("NO_TRANSACTION/balance-race", "arguments: money of a row that is given", FLAGGED, race(
        "pay(get_object_or_404(Account, pk=1), 5)", more="def pay(account, amount):\n    account.balance -= amount  # <-\n    account.save()\n\n\n")),
    Form("NO_TRANSACTION/balance-race", "receiver: the row a field of the form has found", FLAGGED, {"shop/forms.py": PAY_FORM, "shop/views.py": race(
        "form = PayForm(request.POST)", "if form.is_valid():", "    account = form.cleaned_data['account']", "    account.balance -= form.cleaned_data['sum']  # <-", "    account.save()",
        more="from shop.forms import PayForm\n\n\n")}),
    Form("NO_TRANSACTION/balance-race", "receiver: form_valid of a view", FLAGGED, {"shop/forms.py": PAY_FORM, "shop/views.py": PAY_VIEW}),
    Form("NO_TRANSACTION/balance-race", "receiver: the view chooses the form", NOT_FLAGGED, {
        "shop/forms.py": PAY_FORM, "shop/views.py": PAY_VIEW.replace("    def form_valid", "    def get_form_class(self):\n        return self.kwargs['form']\n\n    def form_valid")}),
    Form("NO_TRANSACTION/balance-race", "receiver: the row of the form is read again with a lock", NOT_FLAGGED, {"shop/forms.py": PAY_FORM, "shop/views.py": race(
        "form = PayForm(request.POST)", "if form.is_valid():", "    with transaction.atomic():", "        account = Account.objects.select_for_update().get(pk=form.cleaned_data['account'].pk)",
        "        account.balance -= form.cleaned_data['sum']  # <-", "        account.save()", more="from shop.forms import PayForm\n\n\n")}),
    Form("NO_TRANSACTION/balance-race", "iteration: the rows of a nested serializer, its field has another source", FLAGGED, {"shop/views.py": race(), "shop/api.py": ORDER_API}),
    Form("NO_TRANSACTION/balance-race", "iteration: the key belongs to no field of the nested serializer", NOT_FLAGGED, {
        "shop/views.py": race(), "shop/api.py": ORDER_API.replace('item["product"]', 'item["thing"]')}),
    Form("NO_TRANSACTION/balance-race", "arguments: SQLAlchemy: the project refuses by the number", FLAGGED, STOCK_API),
    Form("NO_TRANSACTION/balance-race", "arguments: SQLAlchemy: the row is read for update", NOT_FLAGGED, {**STOCK_API, "app/api.py": STOCK_API["app/api.py"].replace(".first()", ".with_for_update().first()")}),
    Form("NO_TRANSACTION/balance-race", "arguments: SQLAlchemy: nobody asks the number", NOT_FLAGGED, {
        **STOCK_API, "app/api.py": STOCK_API["app/api.py"].replace("    if product.stock < count:\n        raise HTTPException(409)\n", "")}),
    Form("NO_TRANSACTION/balance-race", "arguments: SQLAlchemy: the database adds", NOT_FLAGGED, {
        **STOCK_API, "app/api.py": STOCK_API["app/api.py"].replace("product.stock -= count", "product.stock = Product.stock - count")}),
    Form("NO_TRANSACTION/balance-race", "async: SQLAlchemy: await session.execute(select(...))", FLAGGED, {
        **STOCK_API, "app/api.py": STOCK_API["app/api.py"].replace("def take", "async def take").replace("db.query(Product).filter(Product.id == product_id).first()",
                                                                 "(await db.execute(select(Product).where(Product.id == product_id))).scalar_one_or_none()")}),
    Form("NO_TRANSACTION/balance-race", "wrapping: SQLAlchemy: a function of the project works the number out before", NOT_FLAGGED, {
        **STOCK_API, "app/api.py": STOCK_API["app/api.py"].replace("    product.stock -= count", "    count_again(product)\n    product.stock -= count").replace(
            "@router", "def count_again(product):\n    product.stock = len(product.boxes)\n\n\n@router")}),
    Form("NO_TRANSACTION/balance-race", "arguments: a number that is only shown", NOT_FLAGGED, race(
        "seen(get_object_or_404(Account, pk=1))", more="def seen(account):\n    account.views += 1  # <-\n    account.save()\n\n\n")),
    Form("NO_TRANSACTION/balance-race", "arguments: F()", NOT_FLAGGED, race(
        "pay(get_object_or_404(Account, pk=1), 5)", more="def pay(account, amount):\n    account.balance = F('balance') - amount  # <-\n    account.save()\n\n\n")),
    Form("NO_TRANSACTION/balance-race", "arguments: the caller holds the row lock", NOT_FLAGGED, race(
        "with transaction.atomic():", "    pay(Account.objects.select_for_update().get(pk=1), 5)",
        more="def pay(account, amount):\n    account.balance -= amount  # <-\n    account.save()\n\n\n")),
    Form("NO_TRANSACTION/balance-race", "arguments: another view locks the same table on its way", NOT_FLAGGED, race(
        "pay(get_object_or_404(Account, pk=1), 5)",
        more="def pay(account, amount):\n    account.balance -= amount  # <-\n    account.save()\n\n\ndef show_cart(request):\n    with transaction.atomic():\n        pay(Account.objects.select_for_update().get(pk=2), 5)\n    return HttpResponse()\n\n\n")),
    Form("NO_TRANSACTION/balance-race", "arguments: another view locks another table on its way", FLAGGED, race(
        "pay(get_object_or_404(Account, pk=1), 5)",
        more="def pay(account, amount):\n    account.balance -= amount  # <-\n    account.save()\n\n\ndef show_cart(request):\n    with transaction.atomic():\n        coupon = Coupon.objects.select_for_update().get(pk=2)\n        pay(Account.objects.get(pk=2), coupon.amount)\n    return HttpResponse()\n\n\n")),
    Form("NO_TRANSACTION/balance-race", "arguments: the next place in a sequence", NOT_FLAGGED, {"shop/quiz.py": "from django.db import models\n\n\nclass Quiz(models.Model):\n    current_page = models.IntegerField(default=0)\n    tries = models.IntegerField(default=0)\n\n\n", "shop/views.py": race(
        "move(get_object_or_404(Quiz, pk=1), 2)", more="from shop.quiz import Quiz\n\n\ndef move(quiz, count):\n    if quiz.current_page >= 5:\n        raise ValueError('over')\n    quiz.current_page += 1  # <-\n    quiz.save()\n\n\n")}),
    Form("NO_TRANSACTION/balance-race", "arguments: a sequence moved by a given number", FLAGGED, {"shop/quiz.py": "from django.db import models\n\n\nclass Quiz(models.Model):\n    current_page = models.IntegerField(default=0)\n    tries = models.IntegerField(default=0)\n\n\n", "shop/views.py": race(
        "move(get_object_or_404(Quiz, pk=1), 2)", more="from shop.quiz import Quiz\n\n\ndef move(quiz, count):\n    if quiz.current_page >= 5:\n        raise ValueError('over')\n    quiz.current_page += count  # <-\n    quiz.save()\n\n\n")}),
    Form("NO_TRANSACTION/balance-race", "arguments: a number of tries", FLAGGED, {"shop/quiz.py": "from django.db import models\n\n\nclass Quiz(models.Model):\n    current_page = models.IntegerField(default=0)\n    tries = models.IntegerField(default=0)\n\n\n", "shop/views.py": race(
        "move(get_object_or_404(Quiz, pk=1), 2)", more="from shop.quiz import Quiz\n\n\ndef move(quiz, count):\n    if quiz.tries >= 5:\n        raise ValueError('over')\n    quiz.tries += 1  # <-\n    quiz.save()\n\n\n")}),
    Form("NO_TRANSACTION/balance-race", "arguments: the lock of another view is over", FLAGGED, race(
        "pay(get_object_or_404(Account, pk=1), 5)", more="def pay(account, amount):\n    account.balance -= amount  # <-\n    account.save()\n\n\ndef show_cart(request):\n    coupon = Coupon.objects.select_for_update().get(pk=1)\n    with transaction.atomic():\n        Account.objects.select_for_update().get(pk=2)\n    pay(Account.objects.get(pk=2), coupon.amount)\n    return HttpResponse()\n\n\n")),
    Form("NO_TRANSACTION/balance-race", "arguments: the lock of another view is in a branch that returned", FLAGGED, race(
        "pay(get_object_or_404(Account, pk=1), 5)", more="def pay(account, amount):\n    account.balance -= amount  # <-\n    account.save()\n\n\ndef show_cart(request):\n    coupon = Coupon.objects.select_for_update().get(pk=1)\n    if request.GET:\n        Account.objects.select_for_update().get(pk=2)\n        return HttpResponse()\n    pay(Account.objects.get(pk=2), coupon.amount)\n    return HttpResponse()\n\n\n")),
    Form("NO_TRANSACTION/balance-race", "arguments: only a function nobody calls locks", FLAGGED, race(
        "pay(get_object_or_404(Account, pk=1), 5)", more="def pay(account, amount):\n    account.balance -= amount  # <-\n    account.save()\n\n\ndef forgotten():\n    pay(Account.objects.select_for_update().get(pk=2), 5)\n\n\n")),
    Form("NO_TRANSACTION/balance-race", "arguments: a counter, current_seats", FLAGGED, {"shop/quiz.py": "from django.db import models\n\n\nclass Quiz(models.Model):\n    current_page = models.IntegerField(default=0)\n    current_seats = models.IntegerField(default=0)\n\n\n", "shop/views.py": race(
        "move(get_object_or_404(Quiz, pk=1), 2)", more="from shop.quiz import Quiz\n\n\ndef move(quiz, count):\n    if quiz.current_seats >= 5:\n        raise ValueError('over')\n    quiz.current_seats += 1  # <-\n    quiz.save()\n\n\n")}),
    Form("NO_TRANSACTION/balance-race", "arguments: a counter, next_number", FLAGGED, {"shop/quiz.py": "from django.db import models\n\n\nclass Quiz(models.Model):\n    current_page = models.IntegerField(default=0)\n    next_number = models.IntegerField(default=0)\n\n\n", "shop/views.py": race(
        "move(get_object_or_404(Quiz, pk=1), 2)", more="from shop.quiz import Quiz\n\n\ndef move(quiz, count):\n    if quiz.next_number >= 5:\n        raise ValueError('over')\n    quiz.next_number += 1  # <-\n    quiz.save()\n\n\n")}),
    Form("NO_TRANSACTION/claimed-twice", "arguments: a second row without a sum harms nobody", NOT_FLAGGED, race(
        RACE_COUPON, "if coupon.used:", "    return HttpResponse(status=400)", "Cart.objects.create(user=request.user)", "coupon.used = True  # <-", "coupon.save()")),
    Form("NO_TRANSACTION/claimed-twice", "arguments: a unique row before it stops the second request", NOT_FLAGGED, race(
        RACE_COUPON, "if coupon.used:", "    return HttpResponse(status=400)", "CouponUse.objects.create(coupon=coupon)", "Credit.objects.create(user=request.user, amount=coupon.amount)",
        "coupon.used = True  # <-", "coupon.save()")),
    Form("NO_TRANSACTION/limit-passed", "arguments: a function that is called takes the lock", NOT_FLAGGED, race(
        "with transaction.atomic():", "    event = held(request.POST['event'])", "    if event.tickets.count() < event.capacity:", "        Ticket.objects.create(event=event, user=request.user)  # <-",
        more="def held(pk):\n    return Event.objects.select_for_update().get(pk=pk)\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: a unique field in the defaults refuses the second row", NOT_FLAGGED, race("Badge.objects.get_or_create(user=request.user, defaults={'number': request.user.pk})  # <-", more=RACE_BADGE)),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: a unique field that stays empty refuses it too", NOT_FLAGGED, race("Badge.objects.get_or_create(user=request.user)  # <-", more=RACE_BADGE)),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: a unique field with a random value refuses nothing", FLAGGED, race("Badge.objects.get_or_create(user=request.user, defaults={'number': random.random()})  # <-", more=RACE_BADGE)),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: an open form of the API adds such rows as well: several are meant", NOT_FLAGGED, {
        "shop/views.py": race("Cart.objects.get_or_create(user=request.user)  # <-"),
        "shop/api.py": "from rest_framework import viewsets\n\nfrom shop.models import Cart\n\n\nclass Carts(viewsets.ModelViewSet):\n    queryset = Cart.objects.all()\n"}),
]
PURSE = "\n\nclass Purse(models.Model):\n    sum = models.DecimalField(max_digits=12, decimal_places=2)\n    owner = models.ForeignKey('self', on_delete=models.CASCADE)\n\n    def take(self, amount):\n        self.sum -= amount  # <-\n        self.save()\n\n    def settle(self):\n        self.owner.sum -= 1\n        self.owner.save()\n\n\nclass Closing(models.Model):\n    purse = models.OneToOneField(Purse, on_delete=models.CASCADE)\n"
RACE_FORMS += [
    Form("NO_TRANSACTION/balance-race", "receiver: a new row changes an old one", FLAGGED, {
        "shop/models.py": (RACE_MODELS + PURSE).replace("  # <-", "").replace("self.owner.sum -= 1", "self.owner.sum -= 1  # <-"), "shop/views.py": race("purse = Purse.objects.create(sum=9)", "purse.settle()", more="from shop.models import Purse\n\n\n")}),
    Form("NO_TRANSACTION/balance-race", "arguments: a unique row of the same account before it", NOT_FLAGGED, {
        "shop/models.py": (RACE_MODELS + PURSE).replace("  # <-", ""), "shop/views.py": race(
            "close(Purse.objects.get(pk=1))", more="from shop.models import Closing, Purse\n\n\ndef close(purse):\n    Closing.objects.create(purse=purse)\n    purse.sum -= 5  # <-\n    purse.save()\n\n\n")}),
    Form("NO_TRANSACTION/balance-race", "arguments: the unique row is written on one of two ways", FLAGGED, {
        "shop/models.py": (RACE_MODELS + PURSE).replace("  # <-", ""), "shop/views.py": race(
            "close(Purse.objects.get(pk=1), True)", more="from shop.models import Closing, Purse\n\n\ndef close(purse, last):\n    if last:\n        Closing.objects.create(purse=purse)\n    purse.sum -= 5  # <-\n    purse.save()\n\n\n")}),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: a unique row of something else before it", FLAGGED, race(
        "Coupon.objects.create(code=request.POST['code'], amount=1)", "Cart.objects.get_or_create(user=request.user)  # <-")),
    Form("NO_TRANSACTION/second-row-breaks-get", "wrapping: save() makes the unique field out of the key", NOT_FLAGGED, {
        "shop/members.py": "from django.db import models\n\n\nclass Member(models.Model):\n    outside_id = models.IntegerField()\n    name = models.CharField(max_length=50, unique=True, null=True)\n\n    def save(self, *args, **kwargs):\n        self.name = 'member_' + str(self.outside_id)\n        super().save(*args, **kwargs)\n\n\n", "shop/views.py": race("Member.objects.get_or_create(outside_id=request.POST['id'])  # <-", more="from shop.members import Member\n\n\n")}),
    Form("NO_TRANSACTION/second-row-breaks-get", "wrapping: save() makes the unique field out of another one", FLAGGED, {
        "shop/members.py": "from django.db import models\n\n\nclass Member(models.Model):\n    outside_id = models.IntegerField()\n    name = models.CharField(max_length=50, unique=True, null=True)\n\n    def save(self, *args, **kwargs):\n        self.name = 'member_' + str(self.pk)\n        super().save(*args, **kwargs)\n\n\n", "shop/views.py": race("Member.objects.get_or_create(outside_id=request.POST['id'])  # <-", more="from shop.members import Member\n\n\n")}),
    Form("NO_TRANSACTION/second-row-breaks-get", "wrapping: save() makes the unique field with a random end", FLAGGED, {
        "shop/members.py": "from django.db import models\n\n\nclass Member(models.Model):\n    outside_id = models.IntegerField()\n    name = models.CharField(max_length=50, unique=True, null=True)\n\n    def save(self, *args, **kwargs):\n        end = uuid4().hex\n        self.name = str(self.outside_id) + end\n        super().save(*args, **kwargs)\n\n\n", "shop/views.py": race("Member.objects.get_or_create(outside_id=request.POST['id'])  # <-", more="from shop.members import Member\n\n\n")}),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: a field of the row is made by a function nobody can read", FLAGGED, {
        "shop/members.py": "from django.db import models\n\nfrom outside import fields, picture\n\n\nclass Member(models.Model):\n    outside_id = models.IntegerField()\n    text = fields.MarkupField()\n    face = picture()\n",
        "shop/views.py": race("Member.objects.get_or_create(outside_id=request.POST['id'])  # <-", more="from shop.members import Member\n\n\n")}),
    Form("NO_TRANSACTION/balance-race", "receiver: the row was made in this request", NOT_FLAGGED, {
        "shop/models.py": RACE_MODELS + PURSE, "shop/views.py": race("purse = Purse.objects.create(sum=9)", "purse.take(5)", more="from shop.models import Purse\n\n\n")}),
    Form("NO_TRANSACTION/balance-race", "receiver: the row was there before", FLAGGED, {
        "shop/models.py": RACE_MODELS + PURSE, "shop/views.py": race("purse = Purse.objects.get(pk=1)", "purse.take(5)", more="from shop.models import Purse\n\n\n")}),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: one row for everybody, by a constant", NOT_FLAGGED, race("Event.objects.get_or_create(title='all')  # <-")),
]
# the same rows with a table that knows a payment by its token
PAYMENTS = "\n\nclass Payment(models.Model):\n    token = models.CharField(max_length=20, unique=True)\n    amount = models.DecimalField(max_digits=12, decimal_places=2)\n\n\n" \
           "class Visit(models.Model):\n    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n    day = models.DateField()\n"
RACE_FORMS += [form._replace(code={"shop/models.py": RACE_MODELS + PAYMENTS, "shop/views.py": form.code}) for form in [
    Form("NO_TRANSACTION/claimed-twice", "arguments: names that only end like a lock", FLAGGED, race(
        "start = clock()", RACE_COUPON, "if coupon.used:", "    return HttpResponse(status=400)", "Credit.objects.create(user=request.user, amount=coupon.amount)", "coupon.used = True  # <-",
        "coupon.save()", "unblock(request.user)", more="from time import perf_counter as clock\n\n\ndef unblock(user):\n    print(user)\n\n\n")),
    Form("NO_TRANSACTION/claimed-twice", "arguments: the unique token comes with the request, a second one is refused", NOT_FLAGGED, race(
        RACE_COUPON, "if coupon.used:", "    return HttpResponse(status=400)", "Payment.objects.create(token=request.POST['token'], amount=coupon.amount)", "coupon.used = True  # <-",
        "coupon.save()", more="from shop.models import Payment\n\n\n")),
    Form("NO_TRANSACTION/claimed-twice", "arguments: one caller locks, another request does not", FLAGGED, race(
        "claim(request, get_object_or_404(Coupon, pk=1))", more="def claim(request, coupon):\n    if coupon.used:\n        return\n    Credit.objects.create(user=request.user, amount=coupon.amount)\n"
        "    coupon.used = True  # <-\n    coupon.save()\n\n\ndef show_cart(request):\n    with transaction.atomic():\n        claim(request, Coupon.objects.select_for_update().get(pk=1))\n"
        "    return HttpResponse()\n\n\n").replace("def show_cart(request):\n    return HttpResponse()\n\n\n", "", 1)),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: the unique rule asks one field more, both requests write it alike", NOT_FLAGGED, race(
        "Wish.objects.get_or_create(user=request.user, defaults={'name': 'first'})  # <-")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: the row of the key was made in this request", NOT_FLAGGED, race(
        "event = Event.objects.create(title=request.POST['title'])", "Ticket.objects.get_or_create(event=event)  # <-")),
    Form("NO_TRANSACTION/second-row-breaks-get", "receiver: the view makes the row of the key", NOT_FLAGGED, race(
        "return HttpResponse()", more="from django.views.generic import CreateView\n\n\nclass AddEvent(CreateView):\n    model = Event\n    fields = ['title']\n\n    def form_valid(self, form):\n"
        "        event = form.save()\n        Ticket.objects.get_or_create(event=event)  # <-\n        return HttpResponse()\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: the row of the key is new only sometimes", FLAGGED, race(
        "event = Event.objects.filter(title=request.POST['title']).first()", "if event is None:", "    event = Event.objects.create(title=request.POST['title'])", "Ticket.objects.get_or_create(event=event)  # <-")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: the visitor of the new row is an old one", FLAGGED, race(
        "ticket = Ticket.objects.create(event_id=1, user=request.user)", "Visit.objects.get_or_create(user=ticket.user, day=date.today())  # <-", more="from datetime import date\n\nfrom shop.models import Visit\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: the defaults are a name, any value may be in it", FLAGGED, race(
        "data = {'name': request.POST['name']}", "Wish.objects.get_or_create(user=request.user, defaults=data)  # <-")),
    Form("NO_TRANSACTION/limit-passed", "arguments: a query inside the question has another constant", FLAGGED, race(
        "if Wish.objects.filter(user__in=Wish.objects.filter(name='old').values('user')).count() > 5:", "    return HttpResponse(status=409)", "Wish.objects.create(name='new', user=request.user)  # <-")),
    Form("NO_TRANSACTION/limit-passed", "arguments: rows of another kind are counted", NOT_FLAGGED, race(
        "if Wish.objects.filter(name='failed', user=request.user).count() > 5:", "    return HttpResponse(status=409)", "Wish.objects.create(name='passed', user=request.user)  # <-")),
    Form("NO_TRANSACTION/limit-passed", "arguments: rows of the same kind are counted", FLAGGED, race(
        "if Ticket.objects.filter(user=request.user).count() > 5:", "    return HttpResponse(status=409)", "Ticket.objects.create(event_id=1, user=request.user)  # <-")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: another place asks for one row with more fields", NOT_FLAGGED, race(
        "Ticket.objects.get_or_create(user=request.user)  # <-", more="def book(request, event):\n    return Ticket.objects.get_or_create(user=request.user, event=event)\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "wrapping: the lock is taken two calls above", NOT_FLAGGED, race(
        "with transaction.atomic():", "    Event.objects.select_for_update().get(pk=1)", "    fill(request.user)",
        more="def fill(user):\n    put(user)\n\n\ndef put(user):\n    Cart.objects.get_or_create(user=user)  # <-\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "wrapping: two calls above, no lock", FLAGGED, race(
        "with transaction.atomic():", "    fill(request.user)", more="def fill(user):\n    put(user)\n\n\ndef put(user):\n    Cart.objects.get_or_create(user=user)  # <-\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "wrapping: the lock is taken five calls above", NOT_FLAGGED, race(
        "with transaction.atomic():", "    Event.objects.select_for_update().get(pk=1)", "    step1(request.user)", more="def step1(user):\n    step2(user)\n\n\ndef step2(user):\n    step3(user)\n\n\ndef step3(user):\n    step4(user)\n\n\ndef step4(user):\n    step5(user)\n\n\ndef step5(user):\n    Cart.objects.get_or_create(user=user)  # <-\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "wrapping: five calls above, one of two views takes no lock", FLAGGED, race(
        "with transaction.atomic():", "    Event.objects.select_for_update().get(pk=1)", "    step1(request.user)", more="def step1(user):\n    step2(user)\n\n\ndef step2(user):\n    step3(user)\n\n\ndef step3(user):\n    step4(user)\n\n\ndef step4(user):\n    step5(user)\n\n\ndef step5(user):\n    Cart.objects.get_or_create(user=user)  # <-\n\n\n".replace("def step1", "def other(request):\n    step3(request.user)\n\n\ndef step1"), decorator="")),
    Form("NO_TRANSACTION/second-row-breaks-get", "receiver: an action of a list runs under the lock of the view", NOT_FLAGGED, race(
        "with transaction.atomic():", "    Event.objects.select_for_update().get(pk=1)", "    for action in ACTIONS:", "        action.execute(request.user)", more="class Fill:\n    def execute(self, user):\n        Cart.objects.get_or_create(user=user)  # <-\n\n\nACTIONS = [Fill()]\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "receiver: an action of a list, no lock", FLAGGED, race(
        "for action in ACTIONS:", "    action.execute(request.user)", more="class Fill:\n    def execute(self, user):\n        Cart.objects.get_or_create(user=user)  # <-\n\n\nACTIONS = [Fill()]\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "wrapping: five calls above, only a comment speaks of a lock", FLAGGED, race(
        "# select_for_update() is missing here", "step1(request.user)", more="def step1(user):\n    step2(user)\n\n\ndef step2(user):\n    step3(user)\n\n\ndef step3(user):\n    step4(user)\n\n\ndef step4(user):\n    step5(user)\n\n\ndef step5(user):\n    Cart.objects.get_or_create(user=user)  # <-\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "wrapping: a helper above is asked to lock", NOT_FLAGGED, race(
        "with transaction.atomic():", "    event = event_of(1, lock=True)", "    fill(request.user)", more="from shop.tools import event_of\n\n\ndef fill(user):\n    put(user)\n\n\ndef put(user):\n    Cart.objects.get_or_create(user=user)  # <-\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "wrapping: a helper above is told not to lock", FLAGGED, race(
        "with transaction.atomic():", "    event = event_of(1, lock=False)", "    fill(request.user)", more="from shop.tools import event_of\n\n\ndef fill(user):\n    put(user)\n\n\ndef put(user):\n    Cart.objects.get_or_create(user=user)  # <-\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "wrapping: a field named locked is asked above, no lock", FLAGGED, race(
        "if Event.objects.filter(locked=True).exists():", "    return HttpResponse(status=409)", "fill(request.user)", more="def fill(user):\n    put(user)\n\n\ndef put(user):\n    Cart.objects.get_or_create(user=user)  # <-\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "wrapping: block=True above is no lock", FLAGGED, race(
        "send(1, block=True)", "fill(request.user)", decorator="@ratelimit(key='ip', block=True)\n", more="def fill(user):\n    put(user)\n\n\ndef put(user):\n    Cart.objects.get_or_create(user=user)  # <-\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: a signal fills the time", FLAGGED, race(
        "Shift.objects.get_or_create(user=request.user)  # <-", more="from django.db import models\nfrom django.db.models.signals import pre_save\nfrom django.dispatch import receiver\n\n\nclass Shift(models.Model):\n    user = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    begins = models.DateTimeField()\n\n\n@receiver(pre_save, sender=Shift)\ndef begin(sender, instance, **kwargs):\n    instance.begins = now()\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: the field of the project fills itself", FLAGGED, race(
        "Shift.objects.get_or_create(user=request.user)  # <-", more="from django.db import models\n\n\nclass NowField(models.DateTimeField):\n    def pre_save(self, row, add):\n        return now()\n\n\nclass Shift(models.Model):\n    user = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    begins = NowField()\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: the unique rule is written with constants", NOT_FLAGGED, race(
        "Day.objects.get_or_create(user=request.user, day=date.today())  # <-", more="from datetime import date\n\nfrom django.db import models\n\nUSER = 'user'\nDAY = 'day'\n\nclass Day(models.Model):\n    user = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    day = models.DateField()\n\n    class Meta:\n        unique_together = (USER, DAY)\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: a constraint written with constants", NOT_FLAGGED, race(
        "Day.objects.get_or_create(user=request.user, day=date.today())  # <-", more="from datetime import date\n\nfrom django.db import models\n\nUSER = 'user'\nDAY = 'day'\n\nclass Day(models.Model):\n    user = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    day = models.DateField()\n\n    class Meta:\n        constraints = [models.UniqueConstraint(fields=[USER, DAY], name='one')]\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: constants that name other fields", FLAGGED, race(
        "Day.objects.get_or_create(user=request.user, day=date.today())  # <-", more="from datetime import date\n\nfrom django.db import models\n\nUSER = 'user'\nDAY = 'place'\n\nclass Day(models.Model):\n    user = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    day = models.DateField()\n    place = models.IntegerField(null=True)\n\n    class Meta:\n        unique_together = (USER, DAY)\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: a date the model fills is unique", NOT_FLAGGED, race(
        "Day.objects.get_or_create(day=date.today())  # <-", more="from datetime import date\n\nfrom django.db import models\n\n\nclass Day(models.Model):\n    user = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    day = models.DateField(auto_now_add=True)\n\n    class Meta:\n        unique_together = ('day',)\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: a time without a default is not given, the row is never written", NOT_FLAGGED, race(
        "Shift.objects.get_or_create(user=request.user)  # <-", more="from django.db import models\n\n\nclass Shift(models.Model):\n    user = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    begins = models.DateTimeField()\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: the time is filled by the model", FLAGGED, race(
        "Shift.objects.get_or_create(user=request.user)  # <-", more="from django.db import models\n\n\nclass Shift(models.Model):\n    user = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    begins = models.DateTimeField(auto_now_add=True)\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: the time comes with defaults", FLAGGED, race(
        "Shift.objects.get_or_create(user=request.user, defaults={'begins': request.POST['at']})  # <-", more="from django.db import models\n\n\nclass Shift(models.Model):\n    user = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    begins = models.DateTimeField()\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: the rows of the key are deleted first, both requests may do it", FLAGGED, race(
        "Cart.objects.filter(user=request.user).delete()", "Cart.objects.get_or_create(user=request.user)  # <-")),
    Form("NO_TRANSACTION/balance-race", "arguments: a unique row of something else before it", FLAGGED, race(
        "coupon = get_object_or_404(Coupon, pk=1)", "pay(get_object_or_404(Account, pk=1), coupon)", more="def pay(account, coupon):\n    CouponUse.objects.create(coupon=coupon)\n    account.balance -= coupon.amount  # <-\n    account.save()\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: the rest of the unique rule may come in the given data", NOT_FLAGGED, race(
        "put(name=request.POST['name'], user=request.user)", more="def put(name, **data):\n    try:\n        wish = Wish.objects.get(name=name)\n    except Wish.DoesNotExist:\n        wish = Wish(name=name, **data)  # <-\n        wish.save()\n    return wish\n\n\n")),
    Form("NO_TRANSACTION/limit-passed", "arguments: only finished rows are counted, the new one is not", NOT_FLAGGED, race(
        "if Ticket.objects.filter(user=request.user, event__isnull=False).count() > 5:", "    return HttpResponse(status=409)", "Ticket.objects.create(user=request.user)  # <-")),
    Form("NO_TRANSACTION/second-row-breaks-get", "arguments: both requests write the same day", FLAGGED, race(
        "Visit.objects.get_or_create(user=request.user, day=date.today())  # <-", more="from datetime import date\n\nfrom shop.models import Visit\n\n\n")),
]]
FORMS += [form._replace(code={**RACE_SUPPORT_FILES, **(form.code if isinstance(form.code, dict) else {"shop/views.py": form.code})}) for form in RACE_FORMS]


# ---------- the ways to write a unique rule over two fields ----------
LABEL = "from django.conf import settings\nfrom django.db import models\n\n\n{0}class Label({1}):\n{2}"
LABEL_FIELDS = "    name = models.CharField(max_length=50)\n    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n    color = models.CharField(max_length=9, null=True)\n"
LABEL_BASE = "class Base(models.Model):\n" + LABEL_FIELDS + "\n    class Meta:\n        abstract = True\n        {}\n\n\n"
ONE_LABEL = "models.UniqueConstraint(fields=['name', {!r}], name='one_label')"
LABEL_MIGRATION = "from django.db import migrations, models\n\n\nclass Migration(migrations.Migration):\n    dependencies = []\n    operations = [\n        {}\n    ]\n"
ADD_LABEL_RULE = "migrations.AddConstraint(model_name='label', constraint=models.UniqueConstraint(fields=('name', 'owner_id'), name='one_label')),"


def label(meta="", before="", parent="models.Model", fields=LABEL_FIELDS):
    return LABEL.format(before, parent, fields + ("\n    class Meta:\n        " + meta + "\n" if meta else "" if fields else "    pass\n"))


GET_LABEL = "Label.objects.get_or_create(owner=request.user, name=request.POST['name'])  # <-"
ASK_LABEL = ("if Label.objects.filter(owner=request.user, name=request.POST['name']).exists():", "    return HttpResponse(status=409)",
             "Label.objects.create(owner=request.user, name=request.POST['name'])  # <-")
LABEL_READ = "from shop.labels import Label\n\n\ndef label_of(user, name):\n    return Label.objects.get(owner=user, name=name)\n"
for variant, kind, text, migrations in [
        ("no rule", FLAGGED, label(), ()),
        ("the column owner_id in fields=", NOT_FLAGGED, label("constraints = [" + ONE_LABEL.format("owner_id") + "]"), ()),
        ("the column owner_id in unique_together", NOT_FLAGGED, label("unique_together = [('owner_id', 'name')]"), ()),
        ("the question names the key of the owner", NOT_FLAGGED, label("constraints = [" + ONE_LABEL.format("owner") + "]"), ()),
        ("the column of another field", FLAGGED, label("constraints = [models.UniqueConstraint(fields=['color', 'owner_id'], name='one_color')]"), ()),
        ("the list has a name", NOT_FLAGGED, label("constraints = RULES", before="RULES = [" + ONE_LABEL.format("owner") + "]\n\n\n"), ()),
        ("the constraint has a name", NOT_FLAGGED, label("constraints = [ONE]", before="ONE = " + ONE_LABEL.format("owner") + "\n\n\n"), ()),
        ("the named list is about another field", FLAGGED, label("constraints = RULES", before="RULES = [models.UniqueConstraint(fields=['owner', 'color'], name='one_color')]\n\n\n"), ()),
        ("the rules of the parent and one more", NOT_FLAGGED, label(
            "constraints = [*Base.Meta.constraints, models.CheckConstraint(check=models.Q(color='red'), name='red')]", before=LABEL_BASE.format("constraints = [" + ONE_LABEL.format("owner") + "]"), parent="Base", fields=""), ()),
        ("a sum of two lists", NOT_FLAGGED, label(
            "constraints = Base.Meta.constraints + [models.CheckConstraint(check=models.Q(color='red'), name='red')]", before=LABEL_BASE.format("constraints = [" + ONE_LABEL.format("owner") + "]"), parent="Base", fields=""), ()),
        ("the rule of the abstract parent", NOT_FLAGGED, label(before=LABEL_BASE.format("unique_together = [('owner', 'name')]"), parent="Base", fields=""), ()),
        ("an own Meta drops the rule of the parent", FLAGGED, label("ordering = ['name']", before=LABEL_BASE.format("unique_together = [('owner', 'name')]"), parent="Base", fields=""), ()),
        ("a function makes the constraint", NOT_FLAGGED, label("constraints = [one_of('owner', 'name')]", before="def one_of(*names):\n    return models.UniqueConstraint(fields=names, name='one_label')\n\n\n"), ()),
        ("a check is no unique rule", FLAGGED, label("constraints = [models.CheckConstraint(check=models.Q(color='red'), name='red')]"), ()),
        ("only a migration adds it", NOT_FLAGGED, label(), (ADD_LABEL_RULE,)),
        ("a later migration takes it away", FLAGGED, label(), (ADD_LABEL_RULE, "migrations.RemoveConstraint(model_name='label', name='one_label'),")),
        ("a migration about another table", FLAGGED, label(), (ADD_LABEL_RULE.replace("'label'", "'tag'"),)),
        ("a migration sets unique_together", NOT_FLAGGED, label(), ("migrations.AlterUniqueTogether(name='label', unique_together={('owner', 'name')}),",)),
        ("a migration empties unique_together", FLAGGED, label(), (
            "migrations.AlterUniqueTogether(name='label', unique_together={('owner', 'name')}),", "migrations.AlterUniqueTogether(name='label', unique_together=set()),"))]:
    for way, lines in (("get_or_create", (GET_LABEL,)), ("a check and a create", ASK_LABEL)):
        if "key of the owner" in variant:
            lines = [line.replace("owner=request.user", "owner_id=request.user.pk") for line in lines]
        files = {"shop/labels.py": text, "shop/views.py": "from shop.labels import Label\n\n\n" + race(*lines), "shop/label_reads.py": LABEL_READ, "shop/migrations/__init__.py": "",
                 **{"shop/migrations/000{}_rule.py".format(number): LABEL_MIGRATION.format(operation) for number, operation in enumerate(migrations, 2)}}
        FORMS.append(Form("NO_TRANSACTION/second-row-breaks-get", "arguments: {}, {}".format(way, variant), kind, {**RACE_SUPPORT_FILES, **files}))
        if way != "get_or_create" and kind == NOT_FLAGGED:   # without a get() the coarse check is left to say it
            FORMS.append(Form("NO_TRANSACTION/check-then-create", "arguments: " + variant, kind, {**RACE_SUPPORT_FILES, **{name: body for name, body in files.items() if name != "shop/label_reads.py"}}))


# ---------- SQLAlchemy: two rows make the question fail ----------
ASK_MODELS = "from sqlalchemy import Column, ForeignKey, Integer, String\nfrom sqlalchemy.orm import declarative_base\n\nBase = declarative_base()\n\n\n" \
             "class Member(Base):\n    __tablename__ = 'members'\n    id = Column(Integer, primary_key=True)\n    email = Column(String%s)\n    team = Column(String)\n"
ASK_HEAD = "from fastapi import APIRouter, HTTPException\nfrom sqlalchemy import select\n\nfrom shop.models import Member\n\nrouter = APIRouter()\n\n\n"
ASK_TEXT = "result = await db.execute(select(Member).where(Member.email == email))"


def asks(*lines, more="", **files):
    return {"shop/__init__.py": "", "shop/models.py": ASK_MODELS % "", "shop/api.py": ASK_HEAD + more + "@router.post('/join')\nasync def join(email: str, db):\n" + "".join("    " + line + "\n" for line in lines),
            **{name.replace("__", "/") + ".py": text for name, text in files.items()}}


ASK_ADD = ("if member is None:", "    db.add(Member(email=email))  # <-", "    await db.commit()")
FORMS += [
    Form("NO_TRANSACTION/second-row-breaks-question", "arguments: the result has a name", FLAGGED, asks(ASK_TEXT, "member = result.scalar_one_or_none()", *ASK_ADD)),
    Form("NO_TRANSACTION/second-row-breaks-question", "wrapping: one expression, the visitor is refused first", FLAGGED, asks(
        "member = (await db.execute(select(Member).filter_by(email=email))).scalar_one_or_none()", "if member:", "    raise HTTPException(409)", "member = Member(email=email)", "db.add(member)  # <-", "await db.commit()")),
    Form("NO_TRANSACTION/second-row-breaks-question", "wrapping: == None and a second question", FLAGGED, asks(ASK_TEXT, "member = result.scalar_one_or_none()", "if member == None and email:", *ASK_ADD[1:])),
    Form("NO_TRANSACTION/second-row-breaks-question", "wrapping: a question about a field decides", NOT_FLAGGED, asks(ASK_TEXT, "member = result.scalar_one_or_none()", "if member.team != 'a':", "    return None", "db.add(Member(email='x' + email))  # <-", "await db.commit()")),
    Form("NO_TRANSACTION/second-row-breaks-question", "arguments: an index that is not unique", FLAGGED, asks(ASK_TEXT, "member = result.scalar_one_or_none()", *ASK_ADD, alembic__one="from alembic import op\n\n\ndef upgrade():\n    op.create_index('ix', 'members', ['email'], unique=False)\n")),
    Form("NO_TRANSACTION/second-row-breaks-question", "arguments: the column of create_table is unique", NOT_FLAGGED, asks(ASK_TEXT, "member = result.scalar_one_or_none()", *ASK_ADD, alembic__one="import sqlalchemy as sa\nfrom alembic import op\n\n\ndef upgrade():\n    op.create_table('members', sa.Column('email', sa.String(), unique=True))\n")),
    Form("NO_TRANSACTION/second-row-breaks-question", "arguments: a script with SQL makes it unique", NOT_FLAGGED, {
        **asks(ASK_TEXT, "member = result.scalar_one_or_none()", *ASK_ADD), "db/init.sql": "CREATE TABLE members (id serial PRIMARY KEY, email text UNIQUE, team text);\n"}),
    Form("NO_TRANSACTION/second-row-breaks-question", "receiver: a function asks", FLAGGED, asks(
        "member = await by_email(db, email)", *ASK_ADD, more="async def by_email(db, email):\n    result = await db.execute(select(Member).where(Member.email == email))\n    return result.scalar_one_or_none()\n\n\n")),
    Form("NO_TRANSACTION/second-row-breaks-question", "arguments: the first of several is enough", NOT_FLAGGED, asks(ASK_TEXT, "member = result.scalars().first()", *ASK_ADD)),
    Form("NO_TRANSACTION/second-row-breaks-question", "arguments: limit(1)", NOT_FLAGGED, asks(ASK_TEXT.replace("email))", "email).limit(1))"), "member = result.scalar_one_or_none()", *ASK_ADD)),
    Form("NO_TRANSACTION/second-row-breaks-question", "arguments: the column is unique", NOT_FLAGGED, asks(ASK_TEXT, "member = result.scalar_one_or_none()", *ASK_ADD, shop__models=ASK_MODELS % ", unique=True")),
    Form("NO_TRANSACTION/second-row-breaks-question", "arguments: a migration makes it unique", NOT_FLAGGED, asks(
        ASK_TEXT, "member = result.scalar_one_or_none()", *ASK_ADD, alembic__one="from alembic import op\n\n\ndef upgrade():\n    op.create_index('ix', 'members', ['email'], unique=True)\n")),
    Form("NO_TRANSACTION/second-row-breaks-question", "arguments: the error of the second one is caught", NOT_FLAGGED, asks(
        ASK_TEXT, "member = result.scalar_one_or_none()", "try:", "    if member is None:", "        db.add(Member(email=email))  # <-", "        await db.commit()", "except IntegrityError:", "    await db.rollback()")),
    Form("NO_TRANSACTION/second-row-breaks-question", "arguments: another question decides, several may match", NOT_FLAGGED, asks(
        "result = await db.execute(select(Member).where(Member.email.like(email)))", "member = result.scalar_one_or_none()", *ASK_ADD)),
]
