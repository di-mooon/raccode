"""Forms of OBJECT_NOT_FILTERED sub-rules: data for ci/unit/test_review_checks__forms.py (# <- marks the flagged line)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

MODELS = '''from django.conf import settings
from django.db import models


class Post(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.TextField()


class Like(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    post = models.ForeignKey(Post, on_delete=models.CASCADE)


class Comment(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE)
    text = models.TextField()
'''
# the rows of these tables are kept to their owner everywhere else: that is why one open lookup is a defect
KEPT_ELSEWHERE = '''from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from blog.models import Comment, Post


class MyPosts(APIView):
    def get(self, request):
        return Response([post.title for post in Post.objects.filter(user=request.user)])

    def delete(self, request, pk):
        get_object_or_404(Post, pk=pk, user=request.user).delete()
        return Response()


class MyPost(APIView):
    def get(self, request, pk):
        return Response(Post.objects.get(pk=pk, user=request.user).title)


class MyComment(APIView):
    def get(self, request, pk):
        return Response(Comment.objects.get(pk=pk, post__user=request.user).text)


class MyComments(APIView):
    def get(self, request):
        return Response([comment.text for comment in Comment.objects.filter(post__user=request.user)])

    def delete(self, request, pk):
        get_object_or_404(Comment, pk=pk, post__user=request.user).delete()
        return Response()
'''
SUPPORT_FILES = {"blog/__init__.py": "", "blog/models.py": MODELS, "blog/mine.py": KEPT_ELSEWHERE}
SAME_MODULE_VIEW = '''

class ServiceView(APIView):
    def post(self, request, pk):
        {call}
        return Response()
'''
CALLED_BY_A_VIEW = '''from rest_framework.response import Response
from rest_framework.views import APIView

from blog import services


class ServiceView(APIView):
    def post(self, request, pk):
        services.{call}
        return Response()
'''
DISPATCH_HEAD = ("from django.core.exceptions import PermissionDenied\nfrom django.http import JsonResponse\n"
                 "from django.shortcuts import get_object_or_404\nfrom django.views import View\n\n"
                 "from blog.models import Comment, Post\n\n\n")
VIEW_HEAD = ("from django.shortcuts import get_object_or_404\nfrom rest_framework.response import Response\n"
             "from rest_framework.views import APIView\n\nfrom blog.models import Comment, Post\n\n\n")
HELPER_HEAD = "from celery import shared_task\n\nfrom blog.models import Comment, Post\n\n\n"
SAME_MODULE_HEAD = "from rest_framework.response import Response\nfrom rest_framework.views import APIView\n\nfrom blog.models import Comment, Post\n\n\n"
Q_HEAD = ("from django.db.models import Exists, Q\nfrom django.shortcuts import get_object_or_404\n"
          "from rest_framework.response import Response\nfrom rest_framework.views import APIView\n\n"
          "from blog.models import Like, Post\n\n\n")
SERIALIZER_HEAD = "from rest_framework import serializers\n\nfrom blog.models import Comment, Post\n\n\n"

LINK_HEAD = "from rest_framework import mixins, permissions, serializers, viewsets\n\nfrom blog.models import Like, Post\n\n\n"
LIKES = ("\n\nclass LikeViewSet(viewsets.ModelViewSet):\n    serializer_class = LikeSerializer\n    queryset = Like.objects.all()\n\n"
         "    def get_queryset(self):\n        return Like.objects.filter(user=self.request.user)\n\n")
CHOICE_HEAD = ("from django import forms\nfrom django.http import HttpResponse\nfrom django.shortcuts import get_object_or_404\n\n"
               "from blog.models import Like, Post\n\n\n")
CHOICE_VIEW = ("\n\ndef like(request):\n    form = LikeForm(request.POST)\n    if form.is_valid():\n"
               "        Like.objects.create(user=request.user, post=form.cleaned_data['post'])\n    return HttpResponse('ok')\n")

CHECKED_PART = CHOICE_HEAD + ("def may_open(model, name):\n    def wrap(view):\n        def inner(request, **kwargs):\n"
                              "            row = get_object_or_404(model, pk=kwargs[name])\n            if row.user != request.user:\n"
                              "                raise PermissionError\n            return view(request, **kwargs)\n        return inner\n    return wrap\n\n\n")

MEMBERS = CHOICE_HEAD + ("def for_writers(view):\n    def inner(request, *args, **kwargs):\n"
                         "        if not Post.objects.filter(pk=kwargs['group_id'], user=request.user).exists():\n"
                         "            return HttpResponse(status=403)\n        return view(request, *args, **kwargs)\n    return inner\n\n\n"
                         "def mine(request):\n    return HttpResponse(Like.objects.filter(user=request.user).count())\n\n\n"
                         "def titles(request):\n    return HttpResponse(list(Like.objects.filter(user=request.user).values_list('post__title')))\n\n\n"
                         "def drop(request, pk):\n    get_object_or_404(Like, pk=pk, user=request.user).delete()\n    return HttpResponse('ok')\n\n\n")

# a base view that reads a table its subclasses name, and a table with a rule who may see a row
GENERIC = """from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.views.generic import View

from blog.models import Post


class BulkView(View):
    parent_model = None

    def post(self, request):
        ids = [int(pk) for pk in request.POST.getlist('pk')]
        rows = QUERY
        return HttpResponse(rows)


class PostBulkView(BulkView):
    parent_model = Post


def mine(request, pk):
    return HttpResponse(get_object_or_404(Post, pk=pk, user=request.user).title)


def my_list(request):
    return HttpResponse(Post.objects.filter(user=request.user).count())
"""
RECIPES = """from django.conf import settings
from django.db import models
from django.db.models import Q
from django.http import HttpResponse


class Space(models.Model):
    name = models.TextField()


class Recipe(models.Model):
    space = models.ForeignKey(Space, on_delete=models.CASCADE)
    private = models.BooleanField(default=False)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.TextField()


def recipes(request):
    return HttpResponse(Recipe.objects.filter(space=request.space).filter(Q(private=False) | (Q(private=True) & Q(author=request.user))))


def print_recipe(request, pk):
    return HttpResponse(Recipe.objects.filter(pk=pk, space=request.space).filter(Q(private=False) | Q(author=request.user)))


def share(request, pk):
    recipe = Recipe.objects.get(pk=pk, space=request.space)MARK
    BODY
"""


def generic(query, mark="", base="View"):
    code = GENERIC.replace("QUERY", query + mark).replace("class BulkView(View)", "class BulkView({})".format(base))
    return {"blog/__init__.py": "", "blog/models.py": MODELS, "blog/views.py": code}


def recipes(body, mark="", changed=("", "")):
    code = RECIPES.replace(*changed) if changed[0] else RECIPES
    return {"desk/__init__.py": "", "desk/views.py": code.replace("MARK", mark).replace("BODY", body)}


def first_read(view, other=None, audit=False, new=False):
    """A table with an owner and its first view: no other code reads it by an id, unless other is given; new: the branch adds the other one too."""
    owner = "    {} = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n"
    tables = "from django.conf import settings\nfrom django.db import models\n\n\n"
    if audit:
        tables += "class Base(models.Model):\n" + owner.format("created_by") + "\n    class Meta:\n        abstract = True\n\n\n" + "".join(
            "class Part{}(Base):\n    title = models.TextField()\n\n\n".format(number) for number in range(6)) + "class Letter(Base):\n    text = models.TextField()\n"
    else:
        tables += "class Letter(models.Model):\n" + owner.format("user") + "    text = models.TextField()\n"
    files = {"mail/__init__.py": "", "mail/models.py": tables, "mail/views.py": VIEW_HEAD.replace("blog.models import Comment, Post", "mail.models import Letter") + view}
    if other:
        text = files["mail/views.py"].split("\n\n\n")[0] + "\n\n\n" + other
        files.update({"mail/other.py": text} if new else {"__base__": {"mail/other.py": text}})
    return files


JOB_MODELS = """from django.conf import settings
from django.db import models


class Space(models.Model):
    name = models.TextField()


class Member(models.Model):
    space = models.ForeignKey(Space, on_delete=models.CASCADE)
    person = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)


class ImportJob(models.Model):
    space = models.ForeignKey(Space, on_delete=models.CASCADE)
    token = models.CharField(max_length=30, unique=True)
    html = models.TextField()

    def is_open_to(self, person):
        return Member.objects.filter(space=self.space, person=person).exists()
"""
JOB_HEAD = """from rest_framework import permissions, serializers, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView

from jobs.models import ImportJob, Member


class ImportJobSerializer(serializers.ModelSerializer):
    class Meta:
        model = ImportJob
        fields = ['html']


class ImportJobViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ImportJob.objects.all()
    serializer_class = ImportJobSerializer

    def get_queryset(self):
        return self.queryset.filter(space=self.request.space)


class IsMember(permissions.BasePermission):
    def has_permission(self, request, view):
        return Member.objects.filter(person=request.user, space_id=view.space_id).exists()


"""


def job_view(code):
    """A view that reads a job; the other view keeps the jobs to the space of the request."""
    urls = ("from django.urls import path\nfrom rest_framework.routers import DefaultRouter\n\nfrom jobs.views import Import, ImportJobViewSet\n\n"
            "router = DefaultRouter()\nrouter.register('jobs', ImportJobViewSet)\n"
            "urlpatterns = router.urls + [path('spaces/<int:space_id>/import/<int:pk>/', Import.as_view())]\n")
    return {"jobs/__init__.py": "", "jobs/models.py": JOB_MODELS, "jobs/urls.py": urls, "jobs/views.py": JOB_HEAD + code}


MEMBERS_ONLY = ("class Import(APIView):\n    permission_classes = [IsMember]\n\n    @property\n    def space_id(self):\n"
                "        return self.kwargs.get('space_id')\n\n    def get(self, request, space_id, pk):\n")


def job_check(code, method="", route=None, root=False):
    """job_view() with a method of the job and another address of the view; root: conf/urls.py is the root of the addresses and does not name jobs/urls.py."""
    files = job_view(code)
    files["jobs/models.py"] += "\n" + method if method else ""
    if route:
        files["jobs/urls.py"] = files["jobs/urls.py"].replace("spaces/<int:space_id>/import/<int:pk>/", route)
    if root:
        files.update({"conf/__init__.py": "", "conf/settings.py": "ROOT_URLCONF = 'conf.urls'\nINSTALLED_APPS = ['jobs']\n",
                      "conf/urls.py": "from django.urls import include, path\n\nfrom conf.health import health\n\nurlpatterns = [path('health/', health)" + (
                          ", path('', include('jobs.urls'))]\n" if root == "named" else "]\n"),
                      "conf/health.py": "def health(request):\n    return None\n"})
    return files


def inherited(base):
    """A serializer whose class body is empty: what is wrong stands far below in a base class the branch does not touch."""
    files = job_view("class NoteSerializer(NoteBase):  # <-\n    pass\n\n\nclass NoteViewSet(viewsets.ModelViewSet):\n    queryset = Note.objects.all()\n"
                     "    serializer_class = NoteSerializer\n\n    def get_queryset(self):\n        return Note.objects.filter(author=self.request.user)\n\n\n"
                     "class Import(APIView):\n    pass\n")
    files["jobs/models.py"] += ("\n\nclass Note(models.Model):\n    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n"
                                "    job = models.ForeignKey(ImportJob, on_delete=models.CASCADE)\n")
    files["jobs/views.py"] = files["jobs/views.py"].replace("import ImportJob, Member", "import ImportJob, Member, Note").replace("\n\n\n", "\nfrom jobs.parts import NoteBase\n\n\n", 1)
    files["jobs/urls.py"] = files["jobs/urls.py"].replace("ImportJobViewSet\n", "ImportJobViewSet, NoteViewSet\n", 1).replace(
        "urlpatterns", "router.register('notes', NoteViewSet)\nurlpatterns")
    files["__base__"] = {"jobs/parts.py": "from rest_framework import serializers\n\nfrom jobs.models import ImportJob, Note\n" + "\n" * 90 + base,
                         "jobs/mine.py": "from jobs.models import ImportJob\n\n\ndef mine(request):\n    return [job.html for job in ImportJob.objects.filter(space__member__person=request.user)]\n\n\n"
                                         "def one(request, pk):\n    return ImportJob.objects.get(pk=pk, space__member__person=request.user).html\n"}
    return files


SHOWN = "        return Response(job.html)\n"
GET = "class Import(APIView):\n    def get(self, request, space_id, pk):\n"


TAGS = """from django.conf import settings
from django.db import models
from rest_framework import filters, serializers, viewsets


class Tag(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.CASCADE)
    parent = models.ForeignKey("self", null=True, on_delete=models.CASCADE)
    title = models.TextField()


def first(request, pk):
    return Tag.objects.get(pk=pk).title


def second(request, pk):
    return Tag.objects.get(pk=pk).title


class OwnTags(filters.BaseFilterBackend):
    def filter_queryset(self, request, queryset, view):
        return queryset.filter(owner=request.user)


class TagSerializer(serializers.ModelSerializer):
    above = serializers.PrimaryKeyRelatedField(queryset=Tag.objects.all(), source="parent")  # <-

    class Meta:
        model = Tag
        fields = ["title", "above"]


class TagViewSet(viewsets.ModelViewSet):
    queryset = Tag.objects.all()
    serializer_class = TagSerializer
    filter_backends = [OwnTags]
"""

LOOP_CHECK = """fields = ["title", "above"]

    def validate(self, attrs):
        parent = attrs.get("parent", self.instance.parent if self.instance else None)
        if self.instance:
            before = self.instance.parent
            try:
                self.instance.parent = parent
                self.instance.clean()
            except ValueError as error:
                raise serializers.ValidationError({"above": str(error)})
            finally:
                self.instance.parent = before
        else:
            try:
                Tag(parent=parent).clean()
            except ValueError as error:
                raise serializers.ValidationError({"above": str(error)})
        return super().validate(attrs)
"""

NOTE_MODELS = """from django.conf import settings
from django.db import models


class Team(models.Model):
    members = models.ManyToManyField(settings.AUTH_USER_MODEL)


class Folder(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)


class Note(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    folder = models.ForeignKey(Folder, null=True, on_delete=models.CASCADE)


class Project(models.Model):
    team = models.ForeignKey(Team, on_delete=models.CASCADE)


class Page(models.Model):
    note = models.ForeignKey(Note, on_delete=models.CASCADE)


class Entry(models.Model):
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
"""
NOTE_HEAD = """import json

from django import forms
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views import View
from rest_framework import generics, mixins, permissions, serializers, viewsets
from rest_framework.views import APIView

from notes.models import Entry, Folder, Note, Page, Project, Team


"""
KEPT_NOTES = """def folders(request, pk):
    return HttpResponse(get_object_or_404(Folder, pk=pk, owner=request.user).pk)


def all_folders(request):
    return render(request, "f.html", {"rows": Folder.objects.filter(owner=request.user)})


def notes(request, pk):
    return HttpResponse(get_object_or_404(Note, pk=pk, owner=request.user).pk)


def all_notes(request):
    return render(request, "n.html", {"rows": Note.objects.filter(owner=request.user)})


def projects(request, pk):
    return HttpResponse(get_object_or_404(Project, pk=pk, team__members=request.user).pk)


def all_projects(request):
    return render(request, "p.html", {"rows": Project.objects.filter(team__members=request.user)})
"""


def notes(code, kept=KEPT_NOTES, **files):
    """A branch that adds notes/views.py; kept: the code the project had before, none in a young one."""
    base = {"notes/__init__.py": "", "notes/models.py": NOTE_MODELS} | ({"notes/kept.py": NOTE_HEAD + kept} if kept else {})
    return {"__base__": base, "notes/views.py": NOTE_HEAD + code} | {"notes/{}.py".format(name): text for name, text in files.items()}


NOTE_IN = "class NoteIn(serializers.ModelSerializer):\n    class Meta:\n        model = Note\n        fields = ['id', 'folder']{}\n\n\n"
NOTE_WRITE = """class NoteWrite(mixins.CreateModelMixin, viewsets.GenericViewSet):
    serializer_class = NoteIn

    def get_queryset(self):
        return Note.objects.filter(owner=self.request.user)

    def perform_create(self, serializer):
"""
TEAM_CHECK = """class InTeam(permissions.BasePermission):
    def has_permission(self, request, view):
        return Team.objects.filter(pk=view.kwargs["team_id"], members=request.user).exists()


class ProjectView(APIView):
    permission_classes = [InTeam]

    def get(self, request, team_id, pk):
"""
NOTE_CANCEL = "from notes.models import Note\n\n\ndef cancel(user, note_id):\n    Note.objects.get(pk=note_id){}.delete()\n"
CANCEL_VIEW = "from notes.services import cancel\n\n\nclass Cancel(APIView):\n    def post(self, request):\n{}        cancel(request.user, request.data['note'])\n        return HttpResponse()\n"
FOLDER_FORM = "class NoteFilter(forms.Form):\n    folder = forms.ModelChoiceField(queryset=Folder.objects.all())  # <-\n\n\n"

FORMS = [
    # view-get-by-id
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "naming: Model.objects.get", FLAGGED, VIEW_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.get(pk=pk)  # <-\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "naming: get_object_or_404", FLAGGED, VIEW_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = get_object_or_404(Post, pk=pk)  # <-\n        return Response({'title': post.title})\n",
         "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "arguments: owner in the lookup", NOT_FLAGGED, VIEW_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.get(pk=pk, user=request.user)\n        return Response({'title': post.title})\n",
         "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "wrapping: access check right after the lookup", NOT_FLAGGED, VIEW_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n        post = get_object_or_404(Post, pk=pk)\n"
         "        check_view_post_permission(request.user_permissions, post)\n"
         "        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "binding: field compared and refused", NOT_FLAGGED, VIEW_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n        post = Post.objects.get(pk=pk)\n"
         "        if post.user_id != request.auth.user_id:\n            return Response(status=404)\n"
         "        return Response({'title': post.title})\n", "blog/views.py"),
    # lookup-without-owner
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "naming: helper with user and id", FLAGGED, SAME_MODULE_HEAD +
         "def archive(user, post_id):\n    post = Post.objects.get(pk=post_id)  # <-\n    post.delete()\n" +
         SAME_MODULE_VIEW.format(call="archive(request.user, pk)"), "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "naming: the view that calls the helper is in another module", FLAGGED, {
         "blog/services.py": HELPER_HEAD + "def archive(user, post_id):\n"
                             "    post = Post.objects.get(pk=post_id)  # <-\n    post.delete()\n",
         "blog/views.py": CALLED_BY_A_VIEW.format(call="archive(request.user, pk)")}),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "receiver: the view checks before it calls the helper", NOT_FLAGGED, {
         "blog/services.py": HELPER_HEAD + "def archive(user, post_id):\n"
                             "    post = Post.objects.get(pk=post_id)\n    post.delete()\n",
         "blog/views.py": "from django.shortcuts import get_object_or_404\nfrom blog.models import Post\n" + CALLED_BY_A_VIEW.format(
             call="archive(request.user, get_object_or_404(Post, pk=pk, user=request.user).pk)")}),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "wrapping: Celery task", NOT_FLAGGED, HELPER_HEAD +
         "@shared_task\ndef archive(user, post_id):\n    post = Post.objects.get(pk=post_id)\n    post.delete()\n",
         "blog/tasks.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "arguments: Celery error callback with the task request",
         NOT_FLAGGED, HELPER_HEAD + "@shared_task\ndef on_error(request, exc, tb, post_id):\n"
         "    post = Post.objects.get(pk=post_id)\n    post.delete()\n", "blog/tasks.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "wrapping: job function handed on a line of its own",
         NOT_FLAGGED, {"blog/services.py": HELPER_HEAD + "def archive(user, post_id):\n"
                       "    post = Post.objects.get(pk=post_id)\n    post.delete()\n",
                       "blog/api.py": "from blog.services import archive\n\n\ndef start(start_job, user, post):\n"
                       "    start_job(\n        archive,\n        user,\n        post.pk,\n    )\n"}),
    # parent-not-checked
    Form("OBJECT_NOT_FILTERED/parent-not-checked", "naming: child by its id, parent owner not checked", FLAGGED, SAME_MODULE_HEAD +
         "def comment(user, comment_id):\n    return Comment.objects.get(pk=comment_id)  # <-\n" +
         SAME_MODULE_VIEW.format(call="comment(request.user, pk)"), "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/parent-not-checked", "binding: parent taken by the user first", NOT_FLAGGED, HELPER_HEAD +
         "def comments(user, post_id):\n    post = Post.objects.get(pk=post_id, user=user)\n"
         "    return list(Comment.objects.filter(post=post))\n", "blog/services.py"),
    # the user named in a condition that does not keep the rows to the user
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "operators: owner OR the id from the URL", FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.filter(Q(user=request.user) | Q(pk=pk)).first()  # <-\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "operators: owner OR the id, then get by the id", FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.filter(Q(user=request.user) | Q(pk=pk)).get(pk=pk)  # <-\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "operators: owner OR the id in get_object_or_404", FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = get_object_or_404(Post, Q(user=request.user) | Q(pk=pk))  # <-\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "operators: OR by _connector", FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.filter(Q(user=request.user, pk=pk, _connector=Q.OR)).first()  # <-\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "operators: rows of the others, ~Q", FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.filter(~Q(user=request.user)).get(pk=pk)  # <-\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "operators: rows of the others, exclude", FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.exclude(user=request.user).get(pk=pk)  # <-\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "operators: the user only in annotate", FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.annotate(mine=Exists(Like.objects.filter(user=request.user))).get(pk=pk)  # <-\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "operators: the user only in update", FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.filter(pk=pk).update(user=request.user)  # <-\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "binding: scope name widened by |=", FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        scope = Q(user=request.user)\n        scope |= Q(pk=pk)\n        post = Post.objects.filter(scope).first()  # <-\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "binding: scope name widened by add", FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        scope = Q(user=request.user)\n        scope.add(Q(pk=pk), Q.OR)\n        post = Post.objects.filter(scope).first()  # <-\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "operators: only the id in Q", FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.get(Q(pk=pk))  # <-\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "operators: owner OR any owner by isnull", FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.filter(Q(user=request.user) | Q(user__isnull=False)).get(pk=pk)  # <-\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "operators: owner OR rows without an owner", NOT_FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.filter(Q(user=request.user) | Q(user__isnull=True)).get(pk=pk)\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "operators: owner OR public rows", NOT_FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.filter(Q(user=request.user) | Q(is_public=True)).get(pk=pk)\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "operators: owner AND the id", NOT_FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.get(Q(user=request.user) & Q(pk=pk))\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "operators: owner filter before OR", NOT_FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.filter(user=request.user).filter(Q(title=pk) | Q(pk=pk)).first()\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "operators: double negation of the owner", NOT_FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.exclude(~Q(user=request.user)).get(pk=pk)\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "operators: annotation of the user filtered", NOT_FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.annotate(mine=Exists(Like.objects.filter(user=request.user))).get(pk=pk, mine=True)\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "operators: owner OR the secret of the link", NOT_FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.get(Q(user=request.user) | Q(token=request.GET['token']))\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "binding: scope name with owner or public", NOT_FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        scope = Q(user=request.user)\n        scope |= Q(is_public=True)\n        post = Post.objects.filter(scope).get(pk=pk)\n        return Response({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "receiver: rows of the user by a subquery", NOT_FLAGGED, Q_HEAD +
         "class PostView(APIView):\n    def get(self, request, pk):\n"
         "        post = Post.objects.get(pk=pk, pk__in=Like.objects.filter(user=request.user).values('post'))\n        return Response({'title': post.title})\n", "blog/views.py"),
    # related-field-any-row
    Form("OBJECT_NOT_FILTERED/related-field-any-row", "naming: PrimaryKeyRelatedField", FLAGGED, SERIALIZER_HEAD +
         "class CommentSerializer(serializers.ModelSerializer):\n"
         "    post = serializers.PrimaryKeyRelatedField(queryset=Post.objects.all())  # <-\n\n"
         "    class Meta:\n        model = Comment\n        fields = ['post', 'text']\n\n\n"
         "def add(request):\n    serializer = CommentSerializer(data=request.data)\n    serializer.is_valid(raise_exception=True)\n"
         "    serializer.save()\n", "blog/serializers.py"),
    Form("OBJECT_NOT_FILTERED/related-field-any-row", "wrapping: validate() refuses a row outside the scope", NOT_FLAGGED,
         SERIALIZER_HEAD + "class CommentSerializer(serializers.ModelSerializer):\n"
         "    post = serializers.PrimaryKeyRelatedField(queryset=Post.objects.all())\n\n"
         "    class Meta:\n        model = Comment\n        fields = ['post', 'text']\n\n"
         "    def validate(self, attrs):\n        if attrs.get('post') and not Post.objects.filter(\n"
         "                title=self.context['title'], pk=attrs.get('post').id).exists():\n"
         "            raise serializers.ValidationError('post')\n        return attrs\n\n\n"
         "def add(request):\n    serializer = CommentSerializer(data=request.data)\n    serializer.is_valid(raise_exception=True)\n"
         "    serializer.save()\n", "blog/serializers.py"),
    Form("OBJECT_NOT_FILTERED/related-field-any-row", "arguments: read_only=True", NOT_FLAGGED, SERIALIZER_HEAD +
         "class CommentSerializer(serializers.ModelSerializer):\n"
         "    post = serializers.PrimaryKeyRelatedField(queryset=Post.objects.all(), read_only=True)\n\n"
         "    class Meta:\n        model = Comment\n        fields = ['post', 'text']\n", "blog/serializers.py"),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'receiver: manager whose base filters by organization', NOT_FLAGGED, "from django.conf import settings\nfrom django.db import models\nfrom rest_framework.response import Response\nfrom rest_framework.views import APIView\n\n\nclass OrgManager(models.Manager):\n    def get_queryset(self):\n        return super().get_queryset().filter(organization=current_organization())\n\n\nclass FlowManager(OrgManager):\n    pass\n\n\nclass Organization(models.Model):\n    name = models.TextField()\n\n\nclass Flow(models.Model):\n    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n    organization = models.ForeignKey(Organization, on_delete=models.CASCADE)\n    objects = FlowManager()\n    all_rows = models.Manager()\n\n\nclass FlowView(APIView):\n    def get(self, request, pk):\n        flow = Flow.objects.get(pk=pk)\n        return Response({'id': flow.pk})\n", 'blog/flows_{n}.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'receiver: plain manager of the same model', FLAGGED, "from django.conf import settings\nfrom django.db import models\nfrom rest_framework.response import Response\nfrom rest_framework.views import APIView\n\n\nclass OrgManager(models.Manager):\n    def get_queryset(self):\n        return super().get_queryset().filter(organization=current_organization())\n\n\nclass FlowManager(OrgManager):\n    pass\n\n\nclass Organization(models.Model):\n    name = models.TextField()\n\n\nclass Flow(models.Model):\n    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n    organization = models.ForeignKey(Organization, on_delete=models.CASCADE)\n    objects = FlowManager()\n    all_rows = models.Manager()\n\n\nclass Job(models.Model):\n    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n    objects = VisibleManager()\n\n\nclass VisibleManager(models.Manager):\n    def get_queryset(self):\n        return super().get_queryset().filter(hidden=False)\n\n\nclass MyJob(APIView):\n    def get(self, request, pk):\n        return Response(Job.objects.get(pk=pk, created_by=request.user).pk)\n\n\nclass MyJobs(APIView):\n    def get(self, request):\n        return Response([job.pk for job in Job.objects.filter(created_by=request.user)])\n\n    def delete(self, request, pk):\n        Job.objects.get(pk=pk, created_by=request.user).delete()\n        return Response()\n\n\nclass FlowView(APIView):\n    def get(self, request, pk):\n        flow = Job.objects.get(pk=pk)  # <-\n        return Response({'id': flow.pk})\n", 'blog/flows_{n}.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'wrapping: queryset narrowed by a helper with the request', NOT_FLAGGED, "from django.conf import settings\nfrom django.db import models\nfrom rest_framework.response import Response\nfrom rest_framework.views import APIView\n\n\nclass OrgManager(models.Manager):\n    def get_queryset(self):\n        return super().get_queryset().filter(organization=current_organization())\n\n\nclass FlowManager(OrgManager):\n    pass\n\n\nclass Organization(models.Model):\n    name = models.TextField()\n\n\nclass Flow(models.Model):\n    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n    organization = models.ForeignKey(Organization, on_delete=models.CASCADE)\n    objects = FlowManager()\n    all_rows = models.Manager()\n\n\nclass Job(models.Model):\n    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n    organization = models.ForeignKey(Organization, on_delete=models.CASCADE)\n\n\nclass FlowView(APIView):\n    def get(self, request, pk):\n        flows = Job.objects.filter(pk=pk)\n        flows = filter_queryset_by_organization(flows, request)\n        return Response({'id': flows.first().pk})\n", 'blog/flows_{n}.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'arguments: organization object the code holds', NOT_FLAGGED, "from django.conf import settings\nfrom django.db import models\nfrom rest_framework.response import Response\nfrom rest_framework.views import APIView\n\n\nclass OrgManager(models.Manager):\n    def get_queryset(self):\n        return super().get_queryset().filter(organization=current_organization())\n\n\nclass FlowManager(OrgManager):\n    pass\n\n\nclass Organization(models.Model):\n    name = models.TextField()\n\n\nclass Flow(models.Model):\n    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n    organization = models.ForeignKey(Organization, on_delete=models.CASCADE)\n    objects = FlowManager()\n    all_rows = models.Manager()\n\n\nclass Job(models.Model):\n    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n    organization = models.ForeignKey(Organization, on_delete=models.CASCADE)\n\n\nclass FlowView(APIView):\n    def get(self, request, pk, org_id):\n        organization = Organization.objects.get(name=org_id)\n        flow = Job.objects.get(pk=pk, organization=organization)\n        return Response({'id': flow.pk})\n", 'blog/flows_{n}.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'wrapping: the same pk locked after self.get_object()', NOT_FLAGGED, "from django.shortcuts import get_object_or_404\nfrom rest_framework.response import Response\nfrom rest_framework.views import APIView\n\nfrom blog.models import Comment, Post\n\n\nclass PostView(APIView):\n    def post(self, request, pk):\n        self.get_object()\n        post = Post.objects.select_for_update().get(pk=pk)\n        return Response({'title': post.title})\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'wrapping: get_object() of another key', FLAGGED, "from django.shortcuts import get_object_or_404\nfrom rest_framework.response import Response\nfrom rest_framework.views import APIView\n\nfrom blog.models import Comment, Post\n\n\nclass PostView(APIView):\n    def post(self, request, pk):\n        self.get_object()\n        post = Post.objects.get(pk=request.data['other'])  # <-\n        return Response({'title': post.title})\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'naming: the same pk after self.check_object_permissions()', NOT_FLAGGED, "from django.shortcuts import get_object_or_404\nfrom rest_framework.response import Response\nfrom rest_framework.views import APIView\n\nfrom blog.models import Comment, Post\n\n\nclass PostView(APIView):\n    def post(self, request, pk):\n        self.check_object_permissions(request, self.get_queryset().get(pk=pk))\n        post = Post.objects.select_for_update().get(pk=pk)\n        return Response({'title': post.title})\n", 'blog/views.py'),
    # the check stands in another place of the same request
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "wrapping: dispatch() refuses another user's row", NOT_FLAGGED, DISPATCH_HEAD +
         "class PostView(View):\n    def dispatch(self, request, *args, **kwargs):\n"
         "        post = get_object_or_404(Post, pk=kwargs['pk'])\n        if post.user != request.user:\n"
         "            raise PermissionDenied\n        return super().dispatch(request, *args, **kwargs)\n\n"
         "    def get(self, request, pk):\n        post = Post.objects.get(pk=pk)\n"
         "        return JsonResponse({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "wrapping: dispatch() that checks nothing", FLAGGED, DISPATCH_HEAD +
         "class PostView(View):\n    def dispatch(self, request, *args, **kwargs):\n"
         "        self.started = True\n        return super().dispatch(request, *args, **kwargs)\n\n"
         "    def get(self, request, pk):\n        post = Post.objects.get(pk=pk)  # <-\n"
         "        return JsonResponse({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "wrapping: dispatch() works with the user and the address and turns nobody away", FLAGGED, DISPATCH_HEAD +
         "class PostView(View):\n    def dispatch(self, request, *args, **kwargs):\n"
         "        if request.user.is_authenticated:\n            self.language = request.user.language\n"
         "        return super().dispatch(request, *args, **kwargs)\n\n"
         "    def get(self, request, pk):\n        post = Post.objects.get(pk=pk)  # <-\n        return HttpResponse(post.title)\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "wrapping: dispatch() loads the row of the user and finds nothing for a stranger", NOT_FLAGGED, DISPATCH_HEAD +
         "class PostView(View):\n    def dispatch(self, request, *args, **kwargs):\n"
         "        self.mine = Post.objects.get(pk=kwargs['pk'], user=request.user)\n"
         "        return super().dispatch(request, *args, **kwargs)\n\n"
         "    def get(self, request, pk):\n        post = Post.objects.get(pk=pk)\n        return HttpResponse(post.title)\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "wrapping: a decorator of the project checks the row", NOT_FLAGGED, DISPATCH_HEAD +
         "def own_post(view):\n    def inner(request, pk):\n"
         "        if not Post.objects.filter(pk=pk, user=request.user).exists():\n            raise PermissionDenied\n"
         "        return view(request, pk)\n    return inner\n\n\n"
         "@own_post\ndef show(request, pk):\n    post = Post.objects.get(pk=pk)\n"
         "    return JsonResponse({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "binding: the row checked through a method of the view", NOT_FLAGGED, DISPATCH_HEAD +
         "class PostView(View):\n    def allow(self, post):\n        if post.user != self.request.user:\n"
         "            raise PermissionDenied\n\n    def get(self, request, pk):\n        post = Post.objects.get(pk=pk)\n"
         "        self.allow(post)\n        return JsonResponse({'title': post.title})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "receiver: a table that no other code keeps to its owner", NOT_FLAGGED, VIEW_HEAD.replace(
         "Comment, Post", "Like") +
         "class LikeView(APIView):\n    def get(self, request, pk):\n        like = Like.objects.get(pk=pk)\n"
         "        return Response({'post': like.post_id})\n", "blog/views.py"),
    # links by an id nobody checks: Meta.fields, choices of a form, an id of the body in a foreign key
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "naming: a relation in Meta.fields", FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']  # <-\n" + LIKES, "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "wrapping: another name of the model is made by a call without a name", FLAGGED, "from django.conf import settings\nfrom django.db import models\n\nfrom tagging import managers\n" + LINK_HEAD +
         "class Pin(models.Model):\n    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n    post = models.ForeignKey(Post, on_delete=models.CASCADE)\n    tags = managers['pins']()\n\n\n"
         "class PinSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Pin\n        fields = ['id', 'post', 'tags']  # <-\n" + LIKES.replace("Like", "Pin"), "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "wrapping: validate_post() looks at it", NOT_FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']\n\n"
         "    def validate_post(self, post):\n        if post.user != self.context['request'].user:\n            raise serializers.ValidationError('no')\n"
         "        return post\n" + LIKES, "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "arguments: the field is read-only", NOT_FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']\n"
         "        read_only_fields = ['post']\n" + LIKES, "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "binding: the view puts the row in itself", NOT_FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']\n" + LIKES.replace("viewsets.ModelViewSet", "mixins.CreateModelMixin, viewsets.GenericViewSet") +
         "\n    def perform_create(self, serializer):\n        serializer.save(post=Post.objects.get(pk=self.kwargs['post'], user=self.request.user))\n",
         "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "receiver: a serializer of a staff view", NOT_FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']\n" + LIKES +
         "    permission_classes = [permissions.IsAdminUser]\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/form-choice-any-row", "naming: ModelChoiceField with all rows", FLAGGED, CHOICE_HEAD +
         "class LikeForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())  # <-\n" + CHOICE_VIEW, "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/form-choice-any-row", "receiver: a relation of a ModelForm", FLAGGED, CHOICE_HEAD +
         "class LikeForm(forms.ModelForm):\n    class Meta:\n        model = Like\n        fields = ['post']  # <-\n" + CHOICE_VIEW, "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/form-choice-any-row", "wrapping: a page of users takes only a form that inherits the choice", FLAGGED, CHOICE_HEAD +
         "class BaseLikeForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())  # <-\n\n\n"
         "class LikeForm(BaseLikeForm):\n    note = forms.CharField()\n" + CHOICE_VIEW, "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/form-choice-any-row", "binding: __init__ narrows the choices", NOT_FLAGGED, CHOICE_HEAD +
         "class LikeForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())\n\n"
         "    def __init__(self, *args, user=None, **kwargs):\n        super().__init__(*args, **kwargs)\n"
         "        self.fields['post'].queryset = Post.objects.filter(user=user)\n" + CHOICE_VIEW, "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/form-choice-any-row", "wrapping: the view narrows the choices", NOT_FLAGGED, CHOICE_HEAD +
         "class LikeForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())\n" + CHOICE_VIEW.replace(
             "    if form", "    form.fields['post'].queryset = Post.objects.filter(user=request.user)\n    if form"), "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/form-choice-any-row", "receiver: the project gives rights to whole tables, no row belongs to a user", NOT_FLAGGED,
         "from django.contrib.auth.mixins import PermissionRequiredMixin\nfrom django.views.generic import DetailView, UpdateView\n" + CHOICE_HEAD +
         "class LikePage(PermissionRequiredMixin, DetailView):\n    model = Like\n    permission_required = 'blog.view_like'\n\n\n"
         "class LikeEdit(PermissionRequiredMixin, UpdateView):\n    model = Like\n    fields = ['post']\n    permission_required = ('blog.change_like',)\n\n\n"
         "class PinForm(forms.Form):\n    like = forms.ModelChoiceField(queryset=Like.objects.all())\n\n\n"
         "def pin(request):\n    form = PinForm(request.POST)\n    if form.is_valid():\n        request.session['pin'] = form.cleaned_data['like'].pk\n"
         "    return HttpResponse('ok')\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/form-choice-any-row", "receiver: a page for people with a right, only pages of users narrow the table", NOT_FLAGGED, CHOICE_HEAD +
         "class LikeForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())\n" + CHOICE_VIEW.replace(
             "    form = ", "    check_access(request, 'user.edit')\n    form = "), "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/form-choice-any-row", "receiver: a page for people with a right to the whole table", NOT_FLAGGED, CHOICE_HEAD +
         "class LikeForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())\n" + CHOICE_VIEW.replace(
             "    form = ", "    check_access(request, 'user.edit')\n    form = ") +
         "\n\ndef posts_of_manager(request):\n    check_access(request, 'user.edit')\n"
         "    return render(request, 'posts.html', {'posts': Post.objects.filter(user=request.user)})\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "wrapping: a table of fields in the permission class", NOT_FLAGGED, LINK_HEAD +
         "class LinksAllowed(permissions.BasePermission):\n    allowed = {'post': 'view'}\n\n    def has_permission(self, request, view):\n"
         "        return all(may(request.user, name, request.data) for name in self.allowed)\n\n\n"
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']\n" + LIKES +
         "    permission_classes = [LinksAllowed]\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/form-choice-any-row", "wrapping: a shared function narrows every field of the form", NOT_FLAGGED, CHOICE_HEAD +
         "def narrow(form, user):\n    for field in form.fields.values():\n        if hasattr(field, 'queryset'):\n            field.queryset = field.queryset.filter(user=user)\n\n\n"
         "class LikeForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())\n" + CHOICE_VIEW.replace(
             "    if form", "    narrow(form, request.user)\n    if form"), "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/form-choice-any-row", "wrapping: a base view narrows every field, another method of it does not", NOT_FLAGGED, CHOICE_HEAD.replace(
         "from django.shortcuts", "from django.views.generic import FormView\nfrom django.shortcuts") +
         "def narrow(form, user):\n    for name in form.fields:\n        form.fields[name].queryset = form.fields[name].queryset.filter(user=user)\n\n\n"
         "class LikeForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())\n\n\n"
         "class NarrowView(FormView):\n    def get_form(self, form_class=None):\n        form = super().get_form(form_class)\n        narrow(form, self.request.user)\n        return form\n\n\n"
         "class LikeView(NarrowView):\n    form_class = LikeForm\n\n    def form_valid(self, form):\n"
         "        Like.objects.create(user=self.request.user, post=form.cleaned_data['post'])\n        return super().form_valid(form)\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/form-choice-any-row", "arguments: a queryset filled later", NOT_FLAGGED, CHOICE_HEAD +
         "class LikeForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.none())\n" + CHOICE_VIEW, "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/written-id-any-row", "naming: update(post_id=...) from the body", FLAGGED, CHOICE_HEAD +
         "def move(request):\n    Like.objects.filter(user=request.user).update(post_id=request.POST['post'])  # <-\n    return HttpResponse('ok')\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/written-id-any-row", "receiver: the attribute of a row", FLAGGED, CHOICE_HEAD +
         "def move(request, pk):\n    like = Like.objects.get(pk=pk, user=request.user)\n    like.post_id = request.POST['post']  # <-\n    like.save()\n"
         "    return HttpResponse('ok')\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/written-id-any-row", "binding: a name for the id, the row is read for the user first", NOT_FLAGGED, CHOICE_HEAD +
         "def move(request):\n    number = request.POST['post']\n    get_object_or_404(Post, pk=number, user=request.user)\n"
         "    Like.objects.filter(user=request.user).update(post_id=number)\n    return HttpResponse('ok')\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/written-id-any-row", "arguments: the id of the address, the view checks it elsewhere", NOT_FLAGGED, CHOICE_HEAD +
         "def add(request, post_id):\n    Like.objects.create(user=request.user, post_id=post_id)\n    return HttpResponse('ok')\n", "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/kept-row-by-id', 'wrapping: the action names a class for staff of its own', NOT_FLAGGED, "from django.shortcuts import get_object_or_404\nfrom rest_framework import permissions, viewsets\nfrom rest_framework.decorators import action\nfrom rest_framework.permissions import IsAdminUser, IsAuthenticated\nfrom rest_framework.response import Response\n\nfrom blog.models import Like, Post\n\n\nclass LikeSet(viewsets.GenericViewSet):\n    queryset = Like.objects.none()\n    permission_classes = [permissions.IsAuthenticated]\n\n    @action(detail=False, methods=['post'], permission_classes=[IsAdminUser])\n    def show(self, request):\n        post = get_object_or_404(Post, pk=request.data['post'])\n        return Response(post.title)\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'wrapping: the name of the right has its module', FLAGGED, "from django.shortcuts import get_object_or_404\nfrom rest_framework import permissions, viewsets\nfrom rest_framework.decorators import action\nfrom rest_framework.permissions import IsAdminUser, IsAuthenticated\nfrom rest_framework.response import Response\n\nfrom blog.models import Like, Post\n\n\nclass LikeSet(viewsets.GenericViewSet):\n    queryset = Like.objects.none()\n    permission_classes = [permissions.IsAuthenticated]\n\n    @action(detail=False, methods=['post'], permission_classes=[permissions.IsAuthenticated])\n    def show(self, request):\n        post = get_object_or_404(Post, pk=request.data['post'])  # <-\n        return Response(post.title)\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'wrapping: one more method of an action for staff', NOT_FLAGGED, "from django.shortcuts import get_object_or_404\nfrom rest_framework import viewsets\nfrom rest_framework.decorators import action\nfrom rest_framework.permissions import IsAdminUser, IsAuthenticated\nfrom rest_framework.response import Response\n\nfrom blog.models import Like, Post\n\n\nclass LikeSet(viewsets.GenericViewSet):\n    queryset = Like.objects.none()\n    permission_classes = [IsAuthenticated]\n\n    @action(detail=False, permission_classes=[IsAdminUser])\n    def stats(self, request):\n        return Response([])\n\n    @stats.mapping.post\n    def add_stats(self, request):\n        post = get_object_or_404(Post, pk=request.data['post'])\n        return Response(post.title)\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'wrapping: one more method of an action that opens itself', FLAGGED, "from django.shortcuts import get_object_or_404\nfrom rest_framework import viewsets\nfrom rest_framework.decorators import action\nfrom rest_framework.permissions import IsAdminUser, IsAuthenticated\nfrom rest_framework.response import Response\n\nfrom blog.models import Like, Post\n\n\nclass LikeSet(viewsets.GenericViewSet):\n    queryset = Like.objects.none()\n    permission_classes = [IsAdminUser]\n\n    @action(detail=False, permission_classes=[IsAuthenticated])\n    def stats(self, request):\n        return Response([])\n\n    @stats.mapping.post\n    def add_stats(self, request):\n        post = get_object_or_404(Post, pk=request.data['post'])  # <-\n        return Response(post.title)\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'wrapping: one more method of an action without rights of its own', FLAGGED, "from django.shortcuts import get_object_or_404\nfrom rest_framework import viewsets\nfrom rest_framework.decorators import action\nfrom rest_framework.permissions import IsAdminUser, IsAuthenticated\nfrom rest_framework.response import Response\n\nfrom blog.models import Like, Post\n\n\nclass LikeSet(viewsets.GenericViewSet):\n    queryset = Like.objects.none()\n    permission_classes = [IsAuthenticated]\n\n    @action(detail=False)\n    def stats(self, request):\n        return Response([])\n\n    @stats.mapping.post\n    def add_stats(self, request):\n        post = get_object_or_404(Post, pk=request.data['post'])  # <-\n        return Response(post.title)\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'wrapping: the action opens itself, the class is for staff', FLAGGED, "from django.shortcuts import get_object_or_404\nfrom rest_framework import permissions, viewsets\nfrom rest_framework.decorators import action\nfrom rest_framework.permissions import IsAdminUser, IsAuthenticated\nfrom rest_framework.response import Response\n\nfrom blog.models import Like, Post\n\n\nclass LikeSet(viewsets.GenericViewSet):\n    queryset = Like.objects.none()\n    permission_classes = [IsAdminUser]\n\n    @action(detail=False, methods=['post'], permission_classes=[IsAuthenticated])\n    def show(self, request):\n        post = get_object_or_404(Post, pk=request.data['post'])  # <-\n        return Response(post.title)\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'wrapping: the action opens itself, both rights have their module', FLAGGED, "from django.shortcuts import get_object_or_404\nfrom rest_framework import permissions, viewsets\nfrom rest_framework.decorators import action\nfrom rest_framework.permissions import IsAdminUser, IsAuthenticated\nfrom rest_framework.response import Response\n\nfrom blog.models import Like, Post\n\n\nclass LikeSet(viewsets.GenericViewSet):\n    queryset = Like.objects.none()\n    permission_classes = [permissions.IsAdminUser]\n\n    @action(detail=False, methods=['post'], permission_classes=[permissions.IsAuthenticated])\n    def show(self, request):\n        post = get_object_or_404(Post, pk=request.data['post'])  # <-\n        return Response(post.title)\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'wrapping: the action takes the right of the class away', FLAGGED, 'from django.shortcuts import get_object_or_404\nfrom rest_framework import permissions, viewsets\nfrom rest_framework.decorators import action\nfrom rest_framework.permissions import IsAdminUser, IsAuthenticated\nfrom rest_framework.response import Response\n\nfrom blog.models import Like, Post\n\n\nclass IsPostOwner(permissions.BasePermission):\n    def has_permission(self, request, view):\n        return Post.objects.filter(pk=request.data["post"], user=request.user).exists()\n\n\nclass LikeSet(viewsets.GenericViewSet):\n    queryset = Like.objects.none()\n    permission_classes = [IsPostOwner]\n\n    @action(detail=False, methods=[\'post\'], permission_classes=[IsAuthenticated])\n    def show(self, request):\n        post = get_object_or_404(Post, pk=request.data[\'post\'])  # <-\n        return Response(post.title)\n', 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'wrapping: the class chooses the rights by code, not the action', NOT_FLAGGED, "from django.shortcuts import get_object_or_404\nfrom rest_framework import permissions, viewsets\nfrom rest_framework.decorators import action\nfrom rest_framework.permissions import IsAdminUser, IsAuthenticated\nfrom rest_framework.response import Response\n\nfrom blog.models import Like, Post\n\n\nclass LikeSet(viewsets.GenericViewSet):\n    queryset = Like.objects.none()\n    permission_classes = [IsAdminUser]\n\n    def get_permissions(self):\n        return [IsAdminUser()]\n\n    @action(detail=False, methods=['post'], permission_classes=[IsAuthenticated])\n    def show(self, request):\n        post = get_object_or_404(Post, pk=request.data['post'])\n        return Response(post.title)\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'wrapping: the rights of the action are a constant for staff', NOT_FLAGGED, "from django.shortcuts import get_object_or_404\nfrom rest_framework import permissions, viewsets\nfrom rest_framework.decorators import action\nfrom rest_framework.permissions import IsAdminUser, IsAuthenticated\nfrom rest_framework.response import Response\n\nfrom blog.models import Like, Post\n\n\nSTAFF_ONLY = [IsAdminUser]\n\n\nclass LikeSet(viewsets.GenericViewSet):\n    queryset = Like.objects.none()\n    permission_classes = [permissions.IsAuthenticated]\n\n    @action(detail=False, methods=['post'], permission_classes=STAFF_ONLY)\n    def show(self, request):\n        post = get_object_or_404(Post, pk=request.data['post'])\n        return Response(post.title)\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'wrapping: staff and signed in are both asked', NOT_FLAGGED, "from django.shortcuts import get_object_or_404\nfrom rest_framework import permissions, viewsets\nfrom rest_framework.decorators import action\nfrom rest_framework.permissions import IsAdminUser, IsAuthenticated\nfrom rest_framework.response import Response\n\nfrom blog.models import Like, Post\n\n\nclass LikeSet(viewsets.GenericViewSet):\n    queryset = Like.objects.none()\n    permission_classes = [permissions.IsAuthenticated]\n\n    @action(detail=False, methods=['post'], permission_classes=[IsAuthenticated & IsAdminUser])\n    def show(self, request):\n        post = get_object_or_404(Post, pk=request.data['post'])\n        return Response(post.title)\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'wrapping: the action lets staff or anybody signed in come', FLAGGED, "from django.shortcuts import get_object_or_404\nfrom rest_framework import permissions, viewsets\nfrom rest_framework.decorators import action\nfrom rest_framework.permissions import IsAdminUser, IsAuthenticated\nfrom rest_framework.response import Response\n\nfrom blog.models import Like, Post\n\n\nclass LikeSet(viewsets.GenericViewSet):\n    queryset = Like.objects.none()\n    permission_classes = [permissions.IsAuthenticated]\n\n    @action(detail=False, methods=['post'], permission_classes=[IsAdminUser | IsAuthenticated])\n    def show(self, request):\n        post = get_object_or_404(Post, pk=request.data['post'])  # <-\n        return Response(post.title)\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/form-choice-any-row', 'wrapping: the admin site guards the page of the form', NOT_FLAGGED, CHOICE_HEAD + "from django.contrib import admin\nfrom django.urls import path\n\n\nclass LikeForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())\n\n\nclass LikeAdmin(admin.ModelAdmin):\n    def get_urls(self):\n        return [path('x/', self.admin_site.admin_view(self.batch))] + super().get_urls()\n\n    def batch(self, request):\n        form = LikeForm(request.POST)\n        if form.is_valid():\n            Like.objects.create(user=request.user, post=form.cleaned_data['post'])\n        return HttpResponse('ok')\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/form-choice-any-row', 'wrapping: a page of the admin class that nothing guards', FLAGGED, CHOICE_HEAD + "from django.contrib import admin\nfrom django.urls import path\n\n\nclass LikeForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())  # <-\n\n\nclass LikeAdmin(admin.ModelAdmin):\n    def get_urls(self):\n        return [path('x/', self.batch)] + super().get_urls()\n\n    def batch(self, request):\n        form = LikeForm(request.POST)\n        if form.is_valid():\n            Like.objects.create(user=request.user, post=form.cleaned_data['post'])\n        return HttpResponse('ok')\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/meta-relation-any-row', 'wrapping: validate_post() compares the row with the one that is written', NOT_FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']\n\n    def validate_post(self, post):\n        if post and post.user_id != self.instance.user_id:\n            raise serializers.ValidationError('no')\n        return post\n" + LIKES, "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/meta-relation-any-row', 'wrapping: validate_post() looks at the row alone', FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']  # <-\n\n    def validate_post(self, post):\n        if not post.title:\n            raise serializers.ValidationError('no')\n        return post\n" + LIKES, "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/meta-relation-any-row', 'wrapping: update() stops when the row is not one of the owner', NOT_FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']\n\n    def update(self, instance, validated_data):\n        if validated_data.get('post') and not Post.objects.filter(user=instance.user, id=validated_data.get('post').id).exists():\n            raise serializers.ValidationError('no')\n        return super().update(instance, validated_data)\n\n    def create(self, validated_data):\n        raise serializers.ValidationError('no')\n" + LIKES, "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/meta-relation-any-row', 'wrapping: update() stops only when there is no such row at all', FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']  # <-\n\n    def update(self, instance, validated_data):\n        if validated_data.get('post') and not Post.objects.filter(id=validated_data.get('post').id).exists():\n            raise serializers.ValidationError('no')\n        return super().update(instance, validated_data)\n\n    def create(self, validated_data):\n        raise serializers.ValidationError('no')\n" + LIKES, "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/meta-relation-any-row', 'wrapping: the view lists its links for a base class that refuses', NOT_FLAGGED, LINK_HEAD +
         "class OwnedViewSet(viewsets.ModelViewSet):\n    def refuse(self, request):\n        for model, name in self.owned():\n            row = model.objects.filter(pk=request.data.get(name)).first()\n            if row and row.user != request.user:\n                raise permissions.exceptions.PermissionDenied()\n\n    def create(self, request, *args, **kwargs):\n        self.refuse(request)\n        return super().create(request, *args, **kwargs)\n\n    def update(self, request, *args, **kwargs):\n        self.refuse(request)\n        return super().update(request, *args, **kwargs)\n\n\nclass LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']\n" + LIKES.replace('viewsets.ModelViewSet', 'OwnedViewSet') +
         "\n    def owned(self):\n        return [(Post, 'post')]\n", "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/access-not-proven', 'wrapping: the list of the view leaves the link out', FLAGGED, LINK_HEAD +
         "class OwnedViewSet(viewsets.ModelViewSet):\n    def refuse(self, request):\n        for model, name in self.owned():\n            row = model.objects.filter(pk=request.data.get(name)).first()\n            if row and row.user != request.user:\n                raise permissions.exceptions.PermissionDenied()\n\n    def create(self, request, *args, **kwargs):\n        self.refuse(request)\n        return super().create(request, *args, **kwargs)\n\n    def update(self, request, *args, **kwargs):\n        self.refuse(request)\n        return super().update(request, *args, **kwargs)\n\n\nclass LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']  # <-\n" + LIKES.replace('viewsets.ModelViewSet', 'OwnedViewSet') +
         "\n    def owned(self):\n        return [(Post, 'other')]\n", "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/meta-relation-any-row', 'arguments: the view gives a dict of its own keys', NOT_FLAGGED, 'from rest_framework.response import Response\nfrom rest_framework.views import APIView\n' + LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']\n\n\nclass LikePage(APIView):\n    def post(self, request, pk):\n        like = Like.objects.get(pk=pk, user=request.user)\n        serializer = LikeSerializer(like, data={'id': request.data.get('id')}, partial=True)\n        serializer.is_valid(raise_exception=True)\n        serializer.save()\n        return Response()\n", "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/meta-relation-any-row', 'arguments: the view gives the body', FLAGGED, 'from rest_framework.response import Response\nfrom rest_framework.views import APIView\n' + LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']  # <-\n\n\nclass LikePage(APIView):\n    def post(self, request, pk):\n        like = Like.objects.get(pk=pk, user=request.user)\n        serializer = LikeSerializer(like, data=request.data, partial=True)\n        serializer.is_valid(raise_exception=True)\n        serializer.save()\n        return Response()\n", "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/written-id-any-row', 'binding: the same part of the body under a name was looked at before', NOT_FLAGGED, CHOICE_HEAD +
         "def move(request):\n    number = request.POST.get('post')\n    get_object_or_404(Post, pk=number, user=request.user)\n    Like.objects.filter(user=request.user).update(post_id=request.POST.get('post', None))\n    return HttpResponse('ok')\n", "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/written-id-any-row', 'binding: another part of the body was looked at before', FLAGGED, CHOICE_HEAD +
         "def move(request):\n    number = request.POST.get('old')\n    get_object_or_404(Post, pk=number, user=request.user)\n    Like.objects.filter(user=request.user).update(post_id=request.POST.get('post', None))  # <-\n    return HttpResponse('ok')\n", "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/meta-relation-any-row', 'binding: validate() reads the row to look for a loop', FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']  # <-\n\n    def validate(self, attrs):\n        post = attrs.get('post')\n        trial = Like(post=post)\n        trial.post = post\n        trial.clean()\n        if post.pk == 1:\n            raise serializers.ValidationError('no')\n        return attrs\n" + LIKES, "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/meta-relation-any-row', 'binding: validate() refuses the key', NOT_FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']\n\n    def validate(self, attrs):\n        if 'post' in attrs:\n            raise serializers.ValidationError('no')\n        return attrs\n" + LIKES, "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/meta-relation-any-row', 'binding: validate() hands the row and the context to a function', NOT_FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']\n\n    def validate(self, attrs):\n        look_at(attrs.get('post'), self.context)\n        return attrs\n" + LIKES, "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/meta-relation-any-row', 'binding: validate() puts a row of its own there', NOT_FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']\n\n    def validate(self, attrs):\n        attrs['post'] = Post.objects.filter(title='first').first()\n        return attrs\n" + LIKES, "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/generic-view-any-row', 'receiver: self.parent_model that a subclass names', FLAGGED, generic("self.parent_model.objects.filter(pk__in=ids)", "  # <-"), "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/generic-view-any-row', 'receiver: get_object_or_404(self.parent_model, ...)', FLAGGED, generic("get_object_or_404(self.parent_model, pk=request.POST['pk'])", "  # <-"), "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/generic-view-any-row', 'arguments: the query names the user', NOT_FLAGGED, generic("self.parent_model.objects.filter(pk__in=ids, user=request.user)"), "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/generic-view-any-row', 'wrapping: only staff may open the view', NOT_FLAGGED, {**generic("self.parent_model.objects.filter(pk__in=ids)", base="UserPassesTestMixin, View"), "blog/views.py": generic("self.parent_model.objects.filter(pk__in=ids)", base="UserPassesTestMixin, View")["blog/views.py"].replace("from django.http", "from django.contrib.auth.mixins import UserPassesTestMixin\nfrom django.http", 1).replace("    parent_model = None\n", "    parent_model = None\n\n    def test_func(self):\n        return self.request.user.is_staff\n")}, "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/generic-view-any-row', 'binding: the rows are not named by the client', NOT_FLAGGED, generic("self.parent_model.objects.filter(title='first')"), "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/visibility-not-asked', 'arguments: the tenant alone', FLAGGED, recipes('return HttpResponse(recipe.title)', "  # <-"), "desk/views.py"),
    Form('OBJECT_NOT_FILTERED/visibility-not-asked', 'wrapping: the function looks at the flag itself', NOT_FLAGGED, recipes('if recipe.private and recipe.author != request.user:\n        return HttpResponse(status=403)\n    return HttpResponse(recipe.title)'), "desk/views.py"),
    Form('OBJECT_NOT_FILTERED/visibility-not-asked', 'arguments: the query names the user', NOT_FLAGGED, recipes('return HttpResponse(recipe.title)', changed=("recipe = Recipe.objects.get(pk=pk, space=request.space)", "recipe = Recipe.objects.get(pk=pk, space=request.space, author=request.user)")), "desk/views.py"),
    Form('OBJECT_NOT_FILTERED/visibility-not-asked', 'binding: one other query is no rule yet', NOT_FLAGGED, recipes('return HttpResponse(recipe.title)', changed=(".filter(Q(private=False) | Q(author=request.user))", "")), "desk/views.py"),
    Form('OBJECT_NOT_FILTERED/form-choice-any-row', 'wrapping: the project limits the choices of this form too', NOT_FLAGGED, {"desk/__init__.py": "", "desk/models.py": "from django.db import models\n\n\nclass Grant(models.Model):\n    person = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    number = models.IntegerField()\n\n\nclass Rows(models.QuerySet):\n    def restrict(self, user):\n        return self.filter(person=user)\n\n\nclass Post(models.Model):\n    title = models.TextField()\n    person = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    objects = Rows.as_manager()\n\n\nclass Like(models.Model):\n    post = models.ForeignKey(Post, on_delete=models.CASCADE)\n",
         "desk/views.py": "from django import forms\nfrom django.contrib.auth.decorators import permission_required\nfrom django.http import HttpResponse\n\nfrom desk.models import Like, Post\n\n\ndef limit_fields(form, user):\n    for field in form.fields.values():\n        if hasattr(field, 'queryset'):\n            field.queryset = field.queryset.restrict(user)\n\n\nclass PickForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())\n\n\nclass OtherForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())\n\n\ndef first(request):\n    form = OtherForm(request.POST)\n    limit_fields(form, request.user)\n    return HttpResponse(form.is_valid())\n\n\ndef second(request):\n    form = OtherForm(request.POST)\n    limit_fields(form, request.user)\n    return HttpResponse(form.is_valid())\n\n\ndef pick(request):\n    form = PickForm(request.POST)\n    limit_fields(form, request.user)\n    return HttpResponse(form.is_valid())\n\n\ndef show(request, pk):\n    return HttpResponse(Post.objects.restrict(request.user).get(pk=pk).title)\n\n\ndef titles(request):\n    return HttpResponse(Post.objects.restrict(request.user).count())\n"}, "desk/views.py"),
    Form('OBJECT_NOT_FILTERED/form-choice-any-row', 'wrapping: the project limits no form at all', NOT_FLAGGED, {"desk/__init__.py": "", "desk/models.py": "from django.db import models\n\n\nclass Grant(models.Model):\n    person = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    number = models.IntegerField()\n\n\nclass Rows(models.QuerySet):\n    def restrict(self, user):\n        return self.filter(pk__in=Grant.objects.filter(person=user).values('number'))\n\n\nclass Post(models.Model):\n    title = models.TextField()\n    objects = Rows.as_manager()\n\n\nclass Like(models.Model):\n    post = models.ForeignKey(Post, on_delete=models.CASCADE)\n",
         "desk/views.py": "from django import forms\nfrom django.contrib.auth.decorators import permission_required\nfrom django.http import HttpResponse\n\nfrom desk.models import Like, Post\n\n\ndef limit_fields(form, user):\n    for field in form.fields.values():\n        if hasattr(field, 'queryset'):\n            field.queryset = field.queryset.restrict(user)\n\n\nclass PickForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())\n\n\nclass OtherForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())\n\n\ndef first(request):\n    form = OtherForm(request.POST)\n    form.is_valid()\n    return HttpResponse(form.is_valid())\n\n\ndef second(request):\n    form = OtherForm(request.POST)\n    form.is_valid()\n    return HttpResponse(form.is_valid())\n\n\ndef pick(request):\n    form = PickForm(request.POST)\n    return HttpResponse(form.is_valid())\n\n\ndef show(request, pk):\n    return HttpResponse(Post.objects.restrict(request.user).get(pk=pk).title)\n\n\ndef titles(request):\n    return HttpResponse(Post.objects.restrict(request.user).count())\n"}, "desk/views.py"),
    Form('OBJECT_NOT_FILTERED/form-choice-any-row', 'binding: the subclass that the view takes narrows the field', NOT_FLAGGED, "from django import forms\nfrom django.http import HttpResponse\nfrom django.shortcuts import get_object_or_404\n\nfrom blog.models import Like, Post\n\n\nclass BaseLikeForm(forms.ModelForm):\n    class Meta:\n        model = Like\n        fields = ['post']\n\n\nclass LikeForm(BaseLikeForm):\n    def __init__(self, user, *args, **kwargs):\n        super().__init__(*args, **kwargs)\n        self.fields['post'].queryset = Post.objects.filter(user=user)\n\n\ndef add(request):\n    form = LikeForm(request.POST, instance=get_object_or_404(Like, user=request.user))\n    if form.is_valid():\n        form.save()\n    return HttpResponse('ok')\n", "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/form-choice-any-row', 'binding: the subclass that the view takes leaves the field out', NOT_FLAGGED, "from django import forms\nfrom django.http import HttpResponse\nfrom django.shortcuts import get_object_or_404\n\nfrom blog.models import Like, Post\n\n\nclass BaseLikeForm(forms.ModelForm):\n    class Meta:\n        model = Like\n        fields = ['post']\n\n\nclass LikeForm(BaseLikeForm):\n    class Meta:\n        model = Like\n        fields = ['id']\n\n\ndef add(request):\n    form = LikeForm(request.POST, instance=get_object_or_404(Like, user=request.user))\n    if form.is_valid():\n        form.save()\n    return HttpResponse('ok')\n", "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/form-choice-any-row', 'binding: the subclass that the view takes changes nothing', FLAGGED, "from django import forms\nfrom django.http import HttpResponse\nfrom django.shortcuts import get_object_or_404\n\nfrom blog.models import Like, Post\n\n\nclass BaseLikeForm(forms.ModelForm):\n    class Meta:\n        model = Like\n        fields = ['post']  # <-\n\n\nclass LikeForm(BaseLikeForm):\n    title = 'like'\n\n\ndef add(request):\n    form = LikeForm(request.POST, instance=get_object_or_404(Like, user=request.user))\n    if form.is_valid():\n        form.save()\n    return HttpResponse('ok')\n", "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'binding: the row is put into a view whose method refuses', NOT_FLAGGED, "from django import forms\nfrom django.core.exceptions import PermissionDenied\nfrom django.http import HttpResponse\nfrom django.shortcuts import get_object_or_404\n\nfrom blog.models import Like, Post\n\n\nclass PostDetail:\n    object = None\n\n    def remove(self, request):\n        if self.object.user_id != request.user.id:\n            raise PermissionDenied\n        self.object.delete()\n        return HttpResponse('ok')\n\n    def show(self, request):\n        return HttpResponse(self.object.pk)\n\n\ndef remove(request, pk):\n    view = PostDetail()\n    view.object = get_object_or_404(Post, pk=pk)\n    return view.remove(request)\n", "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'binding: the row is put into a view whose method only shows it', FLAGGED, "from django import forms\nfrom django.core.exceptions import PermissionDenied\nfrom django.http import HttpResponse\nfrom django.shortcuts import get_object_or_404\n\nfrom blog.models import Like, Post\n\n\nclass PostDetail:\n    object = None\n\n    def remove(self, request):\n        if self.object.user_id != request.user.id:\n            raise PermissionDenied\n        self.object.delete()\n        return HttpResponse('ok')\n\n    def show(self, request):\n        return HttpResponse(self.object.pk)\n\n\ndef remove(request, pk):\n    view = PostDetail()\n    view.object = get_object_or_404(Post, pk=pk)  # <-\n    return view.show(request)\n", "blog/views.py"),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'wrapping: the row fills in a form whose choices the calling method limits', NOT_FLAGGED, "from django import forms\nfrom django.http import HttpResponse\nfrom django.shortcuts import get_object_or_404, render\nfrom django.views.generic import View\n\nfrom blog.models import Like, Post\n\n\nclass LikeForm(forms.ModelForm):\n    class Meta:\n        model = Like\n        fields = ['post']\n\n\ndef limit_fields(form, user):\n    for field in form.fields.values():\n        if hasattr(field, 'queryset'):\n            field.queryset = field.queryset.filter(user=user)\n\n\nclass EditView(View):\n    def fill(self, obj, request):\n        return obj\n\n    def post(self, request):\n        obj = self.fill(Like(user=request.user), request)\n        form = LikeForm(request.POST, instance=obj)\n        limit_fields(form, request.user)\n        return HttpResponse(form.is_valid())\n\n\nclass LikeEditView(EditView):\n    def fill(self, obj, request):\n        if 'post' in request.GET:\n            obj.post = get_object_or_404(Post, pk=request.GET.get('post'))\n        return obj\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/view-get-by-id', 'wrapping: the row fills in a form that nobody limits', FLAGGED, "from django import forms\nfrom django.http import HttpResponse\nfrom django.shortcuts import get_object_or_404, render\nfrom django.views.generic import View\n\nfrom blog.models import Like, Post\n\n\nclass LikeForm(forms.ModelForm):\n    class Meta:\n        model = Like\n        fields = ['post']\n\n\ndef limit_fields(form, user):\n    for field in form.fields.values():\n        if hasattr(field, 'queryset'):\n            field.queryset = field.queryset.filter(user=user)\n\n\nclass EditView(View):\n    def fill(self, obj, request):\n        return obj\n\n    def post(self, request):\n        obj = self.fill(Like(user=request.user), request)\n        form = LikeForm(request.POST, instance=obj)\n        form.full_clean()\n        return HttpResponse(form.is_valid())\n\n\nclass LikeEditView(EditView):\n    def fill(self, obj, request):\n        if 'post' in request.GET:\n            obj.post = get_object_or_404(Post, pk=request.GET.get('post'))  # <-\n        return obj\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/meta-relation-any-row', 'wrapping: the view reads the sent row inside the scope of the user first', NOT_FLAGGED, "from rest_framework import serializers\nfrom rest_framework.response import Response\nfrom rest_framework.views import APIView\n\nfrom blog.models import Like, Post\n\n\nclass LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['post']\n\n\nclass LikeView(APIView):\n    def post(self, request):\n        post = request.data.get('post')\n        Post.objects.get(pk=post, user=request.user)\n        serializer = LikeSerializer(data=request.data)\n        serializer.is_valid(raise_exception=True)\n        serializer.save(user=request.user)\n        return Response(serializer.data)\n", 'blog/views.py'),
    Form('OBJECT_NOT_FILTERED/meta-relation-any-row', 'wrapping: the view reads the sent row by its id alone', FLAGGED, "from rest_framework import serializers\nfrom rest_framework.response import Response\nfrom rest_framework.views import APIView\n\nfrom blog.models import Like, Post\n\n\nclass LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['post']  # <-\n\n\nclass LikeView(APIView):\n    def post(self, request):\n        post = request.data.get('post')\n        Post.objects.get(pk=post)\n        serializer = LikeSerializer(data=request.data)\n        serializer.is_valid(raise_exception=True)\n        serializer.save(user=request.user)\n        return Response(serializer.data)\n", 'blog/views.py'),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", 'naming: created_by is only the name of an author, the tenant is what limits the rows', FLAGGED, {"jobs/__init__.py": "", "jobs/models.py": 'from django.conf import settings\nfrom django.db import models\n\n\nclass Space(models.Model):\n    name = models.TextField()\n\n\nclass ImportJob(models.Model):\n    space = models.ForeignKey(Space, on_delete=models.CASCADE)\n    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n    html = models.TextField()\n', "jobs/urls.py": "from django.urls import path\nfrom rest_framework.routers import DefaultRouter\n\nfrom jobs.views import Import, ImportJobViewSet\n\nrouter = DefaultRouter()\nrouter.register('jobs', ImportJobViewSet)\nurlpatterns = router.urls + [path('import/', Import.as_view())]\n",
         "jobs/views.py": "from rest_framework import serializers, viewsets\nfrom rest_framework.response import Response\nfrom rest_framework.views import APIView\n\nfrom jobs.models import ImportJob\n\n\nclass ImportJobSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = ImportJob\n        fields = ['html']\n\n\nclass ImportJobViewSet(viewsets.ReadOnlyModelViewSet):\n    queryset = ImportJob.objects.all()\n    serializer_class = ImportJobSerializer\n\n    def get_queryset(self):\n        return self.queryset.filter(space=self.request.space)\n\n\nclass Import(APIView):\n    def post(self, request):\n        pk = request.data.get('job')\n        if pk and (job := ImportJob.objects.filter(pk=pk).first()):  # <-\n            return Response(job.html)\n        return Response('nothing')\n"}, "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", 'wrapping: the function compares the row with the tenant', NOT_FLAGGED, {"jobs/__init__.py": "", "jobs/models.py": 'from django.conf import settings\nfrom django.db import models\n\n\nclass Space(models.Model):\n    name = models.TextField()\n\n\nclass ImportJob(models.Model):\n    space = models.ForeignKey(Space, on_delete=models.CASCADE)\n    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n    html = models.TextField()\n', "jobs/urls.py": "from django.urls import path\nfrom rest_framework.routers import DefaultRouter\n\nfrom jobs.views import Import, ImportJobViewSet\n\nrouter = DefaultRouter()\nrouter.register('jobs', ImportJobViewSet)\nurlpatterns = router.urls + [path('import/', Import.as_view())]\n",
         "jobs/views.py": "from rest_framework import serializers, viewsets\nfrom rest_framework.response import Response\nfrom rest_framework.views import APIView\n\nfrom jobs.models import ImportJob\n\n\nclass ImportJobSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = ImportJob\n        fields = ['html']\n\n\nclass ImportJobViewSet(viewsets.ReadOnlyModelViewSet):\n    queryset = ImportJob.objects.all()\n    serializer_class = ImportJobSerializer\n\n    def get_queryset(self):\n        return self.queryset.filter(space=self.request.space)\n\n\nclass Import(APIView):\n    def post(self, request):\n        pk = request.data.get('job')\n        if pk and (job := ImportJob.objects.filter(pk=pk).first()):\n            if job.space_id != request.space.id:\n                raise PermissionError\n            return Response(job.html)\n        return Response('nothing')\n"}, "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", 'arguments: the query names the tenant', NOT_FLAGGED, {"jobs/__init__.py": "", "jobs/models.py": 'from django.conf import settings\nfrom django.db import models\n\n\nclass Space(models.Model):\n    name = models.TextField()\n\n\nclass ImportJob(models.Model):\n    space = models.ForeignKey(Space, on_delete=models.CASCADE)\n    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)\n    html = models.TextField()\n', "jobs/urls.py": "from django.urls import path\nfrom rest_framework.routers import DefaultRouter\n\nfrom jobs.views import Import, ImportJobViewSet\n\nrouter = DefaultRouter()\nrouter.register('jobs', ImportJobViewSet)\nurlpatterns = router.urls + [path('import/', Import.as_view())]\n",
         "jobs/views.py": "from rest_framework import serializers, viewsets\nfrom rest_framework.response import Response\nfrom rest_framework.views import APIView\n\nfrom jobs.models import ImportJob\n\n\nclass ImportJobSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = ImportJob\n        fields = ['html']\n\n\nclass ImportJobViewSet(viewsets.ReadOnlyModelViewSet):\n    queryset = ImportJob.objects.all()\n    serializer_class = ImportJobSerializer\n\n    def get_queryset(self):\n        return self.queryset.filter(space=self.request.space)\n\n\nclass Import(APIView):\n    def post(self, request):\n        pk = request.data.get('job')\n        if pk and (job := ImportJob.objects.filter(pk=pk, space=request.space).first()):\n            return Response(job.html)\n        return Response('nothing')\n"}, "jobs/views.py"),
    Form('OBJECT_NOT_FILTERED/form-choice-any-row', 'naming: a field class of the project', FLAGGED, {"desk/__init__.py": "", "desk/models.py": "from django.db import models\n\n\nclass Grant(models.Model):\n    person = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    number = models.IntegerField()\n\n\nclass Rows(models.QuerySet):\n    def restrict(self, user):\n        return self.filter(person=user)\n\n\nclass Post(models.Model):\n    title = models.TextField()\n    person = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    objects = Rows.as_manager()\n\n\nclass Like(models.Model):\n    post = models.ForeignKey(Post, on_delete=models.CASCADE)\n",
         "desk/views.py": "from django import forms\nfrom django.contrib.auth.decorators import permission_required\nfrom django.http import HttpResponse\n\nfrom desk.models import Like, Post\n\n\ndef limit_fields(form, user):\n    for field in form.fields.values():\n        if hasattr(field, 'queryset'):\n            field.queryset = field.queryset.restrict(user)\n\n\nclass AjaxChoiceField(forms.ModelChoiceField):\n    pass\n\n\nclass PickForm(forms.Form):\n    post = AjaxChoiceField(queryset=Post.objects.all())  # <-\n\n\nclass OtherForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())\n\n\ndef first(request):\n    form = OtherForm(request.POST)\n    limit_fields(form, request.user)\n    return HttpResponse(form.is_valid())\n\n\ndef second(request):\n    form = OtherForm(request.POST)\n    limit_fields(form, request.user)\n    return HttpResponse(form.is_valid())\n\n\ndef pick(request):\n    form = PickForm(request.POST)\n    return HttpResponse(form.is_valid())\n\n\ndef show(request, pk):\n    return HttpResponse(Post.objects.restrict(request.user).get(pk=pk).title)\n\n\ndef titles(request):\n    return HttpResponse(Post.objects.restrict(request.user).count())\n"}, "desk/views.py"),
    Form('OBJECT_NOT_FILTERED/form-choice-any-row', 'wrapping: clean_post() looks at the row only', FLAGGED, {"desk/__init__.py": "", "desk/models.py": "from django.db import models\n\n\nclass Grant(models.Model):\n    person = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    number = models.IntegerField()\n\n\nclass Rows(models.QuerySet):\n    def restrict(self, user):\n        return self.filter(person=user)\n\n\nclass Post(models.Model):\n    title = models.TextField()\n    person = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    objects = Rows.as_manager()\n\n\nclass Like(models.Model):\n    post = models.ForeignKey(Post, on_delete=models.CASCADE)\n",
         "desk/views.py": "from django import forms\nfrom django.contrib.auth.decorators import permission_required\nfrom django.http import HttpResponse\n\nfrom desk.models import Like, Post\n\n\ndef limit_fields(form, user):\n    for field in form.fields.values():\n        if hasattr(field, 'queryset'):\n            field.queryset = field.queryset.restrict(user)\n\n\nclass PickForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())  # <-\n\n    def clean_post(self):\n        if not self.cleaned_data['post'].title:\n            raise forms.ValidationError('empty')\n        return self.cleaned_data['post']\n\n\nclass OtherForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())\n\n\ndef first(request):\n    form = OtherForm(request.POST)\n    limit_fields(form, request.user)\n    return HttpResponse(form.is_valid())\n\n\ndef second(request):\n    form = OtherForm(request.POST)\n    limit_fields(form, request.user)\n    return HttpResponse(form.is_valid())\n\n\ndef pick(request):\n    form = PickForm(request.POST)\n    return HttpResponse(form.is_valid())\n\n\ndef show(request, pk):\n    return HttpResponse(Post.objects.restrict(request.user).get(pk=pk).title)\n\n\ndef titles(request):\n    return HttpResponse(Post.objects.restrict(request.user).count())\n"}, "desk/views.py"),
    Form('OBJECT_NOT_FILTERED/form-choice-any-row', 'wrapping: clean_post() asks the user of the form', NOT_FLAGGED, {"desk/__init__.py": "", "desk/models.py": "from django.db import models\n\n\nclass Grant(models.Model):\n    person = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    number = models.IntegerField()\n\n\nclass Rows(models.QuerySet):\n    def restrict(self, user):\n        return self.filter(person=user)\n\n\nclass Post(models.Model):\n    title = models.TextField()\n    person = models.ForeignKey('auth.User', on_delete=models.CASCADE)\n    objects = Rows.as_manager()\n\n\nclass Like(models.Model):\n    post = models.ForeignKey(Post, on_delete=models.CASCADE)\n",
         "desk/views.py": "from django import forms\nfrom django.contrib.auth.decorators import permission_required\nfrom django.http import HttpResponse\n\nfrom desk.models import Like, Post\n\n\ndef limit_fields(form, user):\n    for field in form.fields.values():\n        if hasattr(field, 'queryset'):\n            field.queryset = field.queryset.restrict(user)\n\n\nclass PickForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())\n\n    def clean_post(self):\n        if not self.cleaned_data['post'].may_edit(self.user):\n            raise forms.ValidationError('empty')\n        return self.cleaned_data['post']\n\n\nclass OtherForm(forms.Form):\n    post = forms.ModelChoiceField(queryset=Post.objects.all())\n\n\ndef first(request):\n    form = OtherForm(request.POST)\n    limit_fields(form, request.user)\n    return HttpResponse(form.is_valid())\n\n\ndef second(request):\n    form = OtherForm(request.POST)\n    limit_fields(form, request.user)\n    return HttpResponse(form.is_valid())\n\n\ndef pick(request):\n    form = PickForm(request.POST)\n    return HttpResponse(form.is_valid())\n\n\ndef show(request, pk):\n    return HttpResponse(Post.objects.restrict(request.user).get(pk=pk).title)\n\n\ndef titles(request):\n    return HttpResponse(Post.objects.restrict(request.user).count())\n"}, "desk/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "wrapping: a function that looks for the tie of the user and the row", NOT_FLAGGED, CHOICE_HEAD +
         "def enter(user, post):\n    like = Like.objects.get(user=user, post=post)\n    like.save()\n    return like\n\n\n"
         "def switch(request, pk):\n    post = get_object_or_404(Post, pk=pk)\n    enter(request.user, post)\n    return HttpResponse('ok')\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "wrapping: a function that makes the tie of the user and the row", FLAGGED, CHOICE_HEAD +
         "def enter(user, post):\n    return Like.objects.create(user=user, post=post)\n\n\n"
         "def switch(request, pk):\n    post = get_object_or_404(Post, pk=pk)  # <-\n    enter(request.user, post)\n    return HttpResponse(post.title)\n",
         "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "wrapping: create() hands the row to a check", NOT_FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']\n\n"
         "    def store(self, data):\n        post = data['post']\n        if post.user != self.context['request'].user:\n"
         "            raise serializers.ValidationError('no')\n\n"
         "    def create(self, validated_data):\n        self.store(validated_data)\n        return super().create(validated_data)\n\n"
         "    def update(self, instance, validated_data):\n        self.store(validated_data)\n        return super().update(instance, validated_data)\n" +
         LIKES, "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "wrapping: the decorator checks another part of the address", FLAGGED, CHECKED_PART +
         "@may_open(Post, 'post_id')\ndef copy(request, post_id, other_id):\n    post = get_object_or_404(Post, pk=post_id)\n"
         "    other = get_object_or_404(Post, pk=other_id)  # <-\n    return HttpResponse(post.title + other.title)\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/parent-not-checked", "binding: the check names the parent, the row of a table without an owner is read by its own id", FLAGGED, CHECKED_PART.replace(
         "import Like", "import Comment, Like") +
         "@may_open(Post, 'post_id')\ndef show(request, post_id, pk):\n    post = get_object_or_404(Post, pk=post_id)\n"
         "    comment = get_object_or_404(Comment, pk=pk)  # <-\n    return HttpResponse(post.title + comment.text)\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "wrapping: the decorator reads the parent from the address by itself, the row is found by its own id", FLAGGED, MEMBERS +
         "@for_writers\ndef show(request, group_id, pk):\n    like = get_object_or_404(Like, pk=pk)  # <-\n    return HttpResponse(like.post)\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "arguments: the row is found inside the parent the decorator has checked", NOT_FLAGGED, MEMBERS +
         "@for_writers\ndef show(request, group_id, pk):\n    like = Like.objects.filter(pk=pk, post=group_id).first()\n    return HttpResponse(like.post)\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/parent-not-checked", "arguments: the lookup names the checked parent too", NOT_FLAGGED, CHECKED_PART.replace(
         "import Like", "import Comment, Like") +
         "@may_open(Post, 'post_id')\ndef show(request, post_id, pk):\n    post = get_object_or_404(Post, pk=post_id)\n"
         "    comment = get_object_or_404(Comment, pk=pk, post_id=post_id)\n    return HttpResponse(post.title + comment.text)\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "wrapping: the decorator checks this part of the address", NOT_FLAGGED, CHECKED_PART +
         "@may_open(Post, 'post_id')\ndef show(request, post_id):\n    post = get_object_or_404(Post, pk=post_id)\n    return HttpResponse(post.title)\n",
         "blog/views.py"),
    # first-read-by-id
    Form("OBJECT_NOT_FILTERED/first-read-by-id", "naming: the only view of a table with an owner", FLAGGED, first_read("class LetterView(APIView):\n    def get(self, request, pk):\n        letter = Letter.objects.get(pk=pk)  # <-\n        return Response(letter.text)\n"), "mail/views.py"),
    Form("OBJECT_NOT_FILTERED/first-read-by-id", "binding: get_object_or_404 without the owner", FLAGGED, first_read("class LetterView(APIView):\n    def get(self, request, pk):\n        letter = get_object_or_404(Letter, pk=pk)  # <-\n        return Response(letter.text)\n"), "mail/views.py"),
    Form("OBJECT_NOT_FILTERED/first-read-by-id", "arguments: the owner is in the lookup", NOT_FLAGGED, first_read("class LetterView(APIView):\n    def get(self, request, pk):\n        letter = Letter.objects.get(pk=pk, user=request.user)\n        return Response(letter.text)\n"), "mail/views.py"),
    Form("OBJECT_NOT_FILTERED/first-read-by-id", "wrapping: the row is compared with the user after it", NOT_FLAGGED, first_read("class LetterView(APIView):\n    def get(self, request, pk):\n        letter = Letter.objects.get(pk=pk)\n        if letter.user != request.user:\n            return Response(status=404)\n        return Response(letter.text)\n"), "mail/views.py"),
    Form("OBJECT_NOT_FILTERED/first-read-by-id", "receiver: another view gives the rows to everybody by their id", NOT_FLAGGED, first_read("class LetterView(APIView):\n    def get(self, request, pk):\n        letter = Letter.objects.get(pk=pk)\n        return Response(letter.text)\n", other="class PublicLetter(APIView):\n    def get(self, request, pk):\n        letter = Letter.objects.get(pk=pk)\n        return Response(letter.text)\n"), "mail/views.py"),
    Form("OBJECT_NOT_FILTERED/first-read-by-id", "naming: every table has the field as a mark of who made the row", NOT_FLAGGED, first_read("class LetterView(APIView):\n    def get(self, request, pk):\n        letter = Letter.objects.get(pk=pk)\n        return Response(letter.text)\n", audit=True), "mail/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "binding: the permission asks for the space of the address, the row is found inside it", NOT_FLAGGED, job_view(MEMBERS_ONLY +
         "        return Response(ImportJob.objects.get(space_id=space_id, pk=pk).html)\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "binding: the permission asks for the space of the address, the row is found by its own id", FLAGGED, job_view(MEMBERS_ONLY +
         "        return Response(ImportJob.objects.get(pk=pk).html)  # <-\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "iteration: the loop leaves out the rows of others", NOT_FLAGGED, job_view(
         "class Import(APIView):\n    def post(self, request, space_id, pk):\n        jobs = ImportJob.objects.filter(pk__in=request.data['jobs'])\n        found = []\n"
         "        for job in jobs:\n            if job.space_id != request.user.space_id:\n                continue\n            found.append(job.html)\n        return Response(found)\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "iteration: the loop takes every row", FLAGGED, job_view(
         "class Import(APIView):\n    def post(self, request, space_id, pk):\n        jobs = ImportJob.objects.filter(pk__in=request.data['jobs'])  # <-\n        found = []\n"
         "        for job in jobs:\n            found.append(job.html)\n        return Response(found)\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "wrapping: the method that gets the row answers no", NOT_FLAGGED, job_view(
         "class Import(APIView):\n    def get(self, request, space_id, pk):\n        job = ImportJob.objects.get(pk=pk)\n        return self.show(request, job)\n\n"
         "    def show(self, request, job):\n        if not job.is_open_to(request.user):\n            return Response(status=403)\n        return Response(job.html)\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "wrapping: the method that gets the row only shows it", FLAGGED, job_view(
         "class Import(APIView):\n    def get(self, request, space_id, pk):\n        job = ImportJob.objects.get(pk=pk)  # <-\n        return self.show(request, job)\n\n"
         "    def show(self, request, job):\n        return Response(job.html)\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "arguments: the row is found by its secret token", NOT_FLAGGED, job_view(
         "class Import(APIView):\n    def post(self, request, space_id, pk):\n        return Response(ImportJob.objects.get(token=request.data['token']).html)\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "binding: the check names the id of the address by self.kwargs", NOT_FLAGGED, job_view(
         "class Import(APIView):\n    def get(self, request, space_id, pk):\n        if not Member.objects.filter(person=request.user, space__importjob=pk).exists():\n            raise PermissionError\n"
         "        return Response(ImportJob.objects.get(pk=self.kwargs.get('pk')).html)\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "wrapping: a function of the project compares the sent row with another value and raises", NOT_FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']\n\n"
         "    def validate(self, data):\n        whole = {}\n        whole.update(data)\n        same_author(self.context['author'], whole.get('post'))\n        return data\n\n\n"
         "def same_author(author, post):\n    if author != post.user:\n        raise serializers.ValidationError('no')\n" +
         LIKES, "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "wrapping: a function of the project raises for another reason", FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']  # <-\n\n"
         "    def validate(self, data):\n        has_title(self.context['author'], data.get('post'))\n        return data\n\n\n"
         "def has_title(author, post):\n    if not post.title:\n        raise serializers.ValidationError('no')\n" +
         LIKES, "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "receiver: the view narrows the field of its serializer", NOT_FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']\n\n"
         "" +
         LIKES +
         "    def get_serializer(self, *args, **kwargs):\n        serializer = super().get_serializer(*args, **kwargs)\n"
         "        serializer.fields['post'].queryset = Post.objects.filter(user=self.request.user)\n        return serializer\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "binding: the slug is a random text, who knows it was given it", NOT_FLAGGED, {**job_view(
         "class Import(APIView):\n    def post(self, request, space_id, pk):\n        return Response(ImportJob.objects.get(slug=request.data['slug']).html)\n"),
         "jobs/models.py": JOB_MODELS.replace("    token =", "    slug = models.SlugField(unique=True)\n    token =") +
         "\n\ndef add_job(space, title):\n    return ImportJob.objects.create(space=space, slug=get_random_string(50))\n"}, "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "binding: the slug is made from the title", FLAGGED, {**job_view(
         "class Import(APIView):\n    def post(self, request, space_id, pk):\n        return Response(ImportJob.objects.get(slug=request.data['slug']).html)  # <-\n"),
         "jobs/models.py": JOB_MODELS.replace("    token =", "    slug = models.SlugField(unique=True)\n    token =") +
         "\n\ndef add_job(space, title):\n    return ImportJob.objects.create(space=space, slug=slugify(title))\n"}, "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/related-field-any-row", "binding: the view shows the client his own tags, the parent may be any tag", FLAGGED, TAGS, "notes/tags_{n}.py"),
    Form("OBJECT_NOT_FILTERED/related-field-any-row", "binding: validate() only refuses a loop in the tree", FLAGGED, TAGS.replace(
        'fields = ["title", "above"]\n', LOOP_CHECK), "notes/tags_{n}.py"),
    Form("OBJECT_NOT_FILTERED/related-field-any-row", "wrapping: another action of the view asks who the user is", FLAGGED, TAGS + """
    def perform_destroy(self, instance):
        if Tag.objects.filter(parent=instance).exclude(owner=self.request.user).exists():
            raise serializers.ValidationError("not your tags")
        super().perform_destroy(instance)
""", "notes/tags_{n}.py"),
    Form("OBJECT_NOT_FILTERED/related-field-any-row", "binding: validate_above() looks whose the parent is", NOT_FLAGGED, TAGS.replace("  # <-", "").replace(
         '["title", "above"]\n', '["title", "above"]\n\n    def validate_above(self, value):\n        if value.owner != self.context["request"].user:\n'
         '            raise serializers.ValidationError("no such tag")\n        return value\n'), "notes/tags_{n}.py"),
    Form("OBJECT_NOT_FILTERED/related-field-any-row", "binding: the view shows all tags to everybody", NOT_FLAGGED,
         TAGS.replace("  # <-", "").replace("    filter_backends = [OwnTags]\n", ""), "notes/tags_{n}.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "binding: the view shows the client his own tags, the field of Meta may be any tag", FLAGGED, TAGS.replace(
         '    above = serializers.PrimaryKeyRelatedField(queryset=Tag.objects.all(), source="parent")  # <-\n\n', "").replace('["title", "above"]', '["title", "parent"]  # <-'),
         "notes/tags_{n}.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "naming: current_day in a comparison with the row is not the one who asks", FLAGGED,
         "from django.http import HttpResponse\n\nfrom blog.models import Post\n\n\ndef days(request, pk):\n    post = Post.objects.get(pk=pk)  # <-\n    current_day, count = post.first_day, 0\n"
         "    while current_day <= post.last_day:\n        current_day, count = current_day + 1, count + 1\n    return HttpResponse(count)\n", "blog/days_{n}.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "naming: current_user in a comparison with the row is the one who asks", NOT_FLAGGED,
         "from django.http import HttpResponse\n\nfrom blog.models import Post\nfrom blog.people import find_user\n\n\ndef days(request, pk):\n    post = Post.objects.get(pk=pk)\n    current_user = find_user()\n"
         "    if post.author != current_user:\n        return HttpResponse(status=404)\n    return HttpResponse(post.pk)\n", "blog/days_{n}.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "wrapping: a method of the row refuses, by a check of its own", NOT_FLAGGED,
         job_check(GET + "        job = ImportJob.objects.get(pk=pk)\n        job.stop_strangers(request.user)\n" + SHOWN,
         "    def stop_strangers(self, user):\n        self.look_at(user)\n\n    def look_at(self, user):\n        if not self.is_open_to(user):\n            raise PermissionError\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "wrapping: a method of the row raises for another reason", FLAGGED,
         job_check(GET + "        job = ImportJob.objects.get(pk=pk)  # <-\n        job.stop_empty(request.user)\n" + SHOWN,
         "    def stop_empty(self, person):\n        if not self.html:\n            raise ValueError\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "arguments: a second lookup ties the space of the row to the user", NOT_FLAGGED,
         job_check("from django.shortcuts import get_object_or_404\n\n\n" + GET +
         "        job = ImportJob.objects.get(pk=pk)\n        get_object_or_404(Member, space=job.space, person=request.user)\n" + SHOWN), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "wrapping: get_object() has found the row of the address before", NOT_FLAGGED,
         job_check("from rest_framework.generics import GenericAPIView\n\n\nclass Import(GenericAPIView):\n    queryset = ImportJob.objects.all()\n\n"
         "    def get(self, request, space_id, pk):\n        self.get_object()\n        job = ImportJob.objects.select_for_update().get(pk=pk)\n" + SHOWN), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "wrapping: the class of rights the view names reads the key of the body", NOT_FLAGGED,
         job_check("class JobRights:\n    def check(self, request):\n        return may_open(request.user, request.data.get('job'))\n\n\n"
         "class Enforcer(permissions.BasePermission):\n    def has_permission(self, request, view):\n        return view.rights().check(request)\n\n\n"
         "class Import(APIView):\n    permission_classes = [Enforcer]\n    rights = JobRights\n\n    def post(self, request, space_id, pk):\n        job = request.data['job']\n"
         "        return Response(ImportJob.objects.get(pk=job).html)\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/access-not-proven", "wrapping: the class of rights reads another key", FLAGGED,
         job_check("class JobRights:\n    def check(self, request):\n        return may_open(request.user, request.data.get('space'))\n\n\n"
         "class Enforcer(permissions.BasePermission):\n    def has_permission(self, request, view):\n        return view.rights().check(request)\n\n\n"
         "class Import(APIView):\n    permission_classes = [Enforcer]\n    rights = JobRights\n\n    def post(self, request, space_id, pk):\n        job = request.data['job']\n"
         "        return Response(ImportJob.objects.get(pk=job).html)  # <-\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "receiver: no file of routes takes in the one with the view", NOT_FLAGGED,
         job_check(GET + "        job = ImportJob.objects.get(pk=pk)\n" + SHOWN, root=True), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "receiver: the root of the addresses takes in the routes of the view", FLAGGED,
         job_check(GET + "        job = ImportJob.objects.get(pk=pk)  # <-\n" + SHOWN, root="named"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "arguments: no route fills the parameter", NOT_FLAGGED,
         job_check("class Import(APIView):\n    def get(self, request, space_id, pk=None):\n        job = ImportJob.objects.get(pk=pk)\n" + SHOWN,
         route="spaces/<int:space_id>/import/"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/first-read-by-id", "receiver: the branch adds two open views, neither shows that the rows are for everybody", FLAGGED, first_read("class LetterView(APIView):\n    def get(self, request, pk):\n        letter = Letter.objects.get(pk=pk)  # <-\n        return Response(letter.text)\n", new=True, other="class PublicLetter(APIView):\n    def get(self, request, pk):\n        letter = Letter.objects.get(pk=pk)  # <-\n        return Response(letter.text)\n"), "mail/views.py"),
    Form("OBJECT_NOT_FILTERED/first-read-by-id", "wrapping: get() and delete() of one new view", FLAGGED, first_read("class LetterView(APIView):\n    def get(self, request, pk):\n        letter = Letter.objects.get(pk=pk)  # <-\n        return Response(letter.text)\n\n    def delete(self, request, pk):\n        Letter.objects.get(pk=pk).delete()  # <-\n        return Response(status=204)\n"), "mail/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "wrapping: get() and delete() of one new view, other code keeps the rows", FLAGGED, job_view(
         "class Import(APIView):\n    def get(self, request, space_id, pk):\n        return Response(ImportJob.objects.get(pk=pk).html)  # <-\n\n"
         "    def delete(self, request, space_id, pk):\n        ImportJob.objects.get(pk=pk).delete()  # <-\n        return Response(status=204)\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "binding: the only query of the table names its user, and Q(pk=pk) beside it lets every row in", FLAGGED,
         first_read("from django.db.models import Q\n\n\nclass LetterView(APIView):\n    def get(self, request, pk):\n"
                    "        letter = Letter.objects.filter(Q(user=request.user) | Q(pk=pk)).first()  # <-\n        return Response(letter.text)\n"), "mail/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "binding: the user or a public row, both with the id", NOT_FLAGGED,
         first_read("from django.db.models import Q\n\n\nclass LetterView(APIView):\n    def get(self, request, pk):\n"
                    "        letter = Letter.objects.filter(Q(user=request.user) | Q(text='public'), pk=pk).first()\n        return Response(letter.text)\n"), "mail/views.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "receiver: Meta stands in a base class of another file", FLAGGED, inherited(
         "class NoteBase(serializers.ModelSerializer):\n    class Meta:\n        model = Note\n        fields = ['job']\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/related-field-any-row", "receiver: the field stands in a base class of another file", FLAGGED, inherited(
         "class NoteBase(serializers.ModelSerializer):\n    job = serializers.PrimaryKeyRelatedField(queryset=ImportJob.objects.all())\n\n"
         "    class Meta:\n        model = Note\n        fields = ['job']\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "binding: the user stands in the query of another table before", FLAGGED,
         notes("def move(request, pk):\n    note = get_object_or_404(Note, pk=pk, owner=request.user)\n    note.folder = Folder.objects.filter(pk=request.POST['f']).first()  # <-\n    note.save()\n"), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "wrapping: the row is compared with the user in the same expression", NOT_FLAGGED,
         notes('def show(request, pk):\n    if Note.objects.get(pk=pk).owner != request.user:\n        raise PermissionDenied\n    return HttpResponse()\n'), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "wrapping: the class of rights asks for the team, the row is found by its own key", FLAGGED,
         notes(TEAM_CHECK + '        return HttpResponse(Project.objects.get(pk=pk).pk)  # <-\n'), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "wrapping: the class of rights asks for the team the row is found in", NOT_FLAGGED,
         notes(TEAM_CHECK + '        return HttpResponse(Project.objects.get(pk=pk, team_id=team_id).pk)\n'), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "receiver: the other code takes the rows from the user, request.user.note_set", FLAGGED,
         notes('def show(request, pk):\n    return HttpResponse(Note.objects.get(pk=pk).pk)  # <-\n', kept="def one(request, pk):\n    return HttpResponse(request.user.note_set.get(pk=pk).pk)\n\n\ndef many(request):\n    return render(request, 'n.html', {'rows': request.user.note_set.all()})\n"), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/first-read-by-id", "receiver: a new table with an owner and its first view, a function", FLAGGED,
         notes('def show(request, pk):\n    return HttpResponse(Note.objects.get(pk=pk).pk)  # <-\n', kept=""), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "receiver: a list for everybody beside the first view of the row", NOT_FLAGGED,
         notes("def show(request, pk):\n    return HttpResponse(Note.objects.get(pk=pk).pk)\n\n\ndef index(request):\n    return render(request, 'n.html', {'rows': Note.objects.order_by('-pk')})\n", kept=""), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "receiver: the project asks only who changes a row", NOT_FLAGGED,
         notes('def show(request, pk):\n    return HttpResponse(Note.objects.get(pk=pk).pk)\n', kept='def drop(request, pk):\n    get_object_or_404(Note, pk=pk, owner=request.user).delete()\n    return HttpResponse()\n'), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "receiver: created_by that may be empty names no owner", NOT_FLAGGED,
         notes('def show(request, pk):\n    return HttpResponse(Entry.objects.get(pk=pk).pk)\n', kept=""), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/parent-not-checked", "receiver: a new table that is a part of a row with an owner", FLAGGED,
         notes('def show(request, pk):\n    return HttpResponse(Page.objects.get(pk=pk).pk)  # <-\n', kept=""), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "wrapping: a view of another module hands the id of the body to a service", FLAGGED,
         notes(CANCEL_VIEW.format(""), services=NOTE_CANCEL.format("  # <-").replace("  # <-.delete()", ".delete()  # <-")), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "wrapping: the view looks at the row before it hands on its id", NOT_FLAGGED,
         notes(CANCEL_VIEW.format("        get_object_or_404(Note, pk=request.data['note'], owner=request.user)\n"), services=NOTE_CANCEL.format("")), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "receiver: a generic view without named actions", FLAGGED,
         notes(NOTE_IN.format("  # <-") + 'class NoteCreate(generics.CreateAPIView):\n    serializer_class = NoteIn\n\n    def perform_create(self, serializer):\n        serializer.save(owner=self.request.user)\n'), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "wrapping: perform_create() compares the row without a name for it", NOT_FLAGGED,
         notes(NOTE_IN.format("") + NOTE_WRITE + "        if serializer.validated_data['folder'].owner != self.request.user:\n            raise PermissionDenied\n        serializer.save()\n"), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "wrapping: perform_create() hands the row to a method that refuses", NOT_FLAGGED,
         notes(NOTE_IN.format("") + NOTE_WRITE + "        self.check(serializer.validated_data['folder'])\n        serializer.save()\n\n    def check(self, folder):\n        if folder.owner != self.request.user:\n            raise PermissionDenied\n"), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/related-field-any-row", "receiver: the class of the field narrows its rows to the user", NOT_FLAGGED,
         notes("class OwnFolder(serializers.PrimaryKeyRelatedField):\n    def get_queryset(self):\n        return super().get_queryset().filter(owner=self.context['request'].user)\n\n\nclass NoteIn(serializers.ModelSerializer):\n    folder = OwnFolder(queryset=Folder.objects.all())\n\n    class Meta:\n        model = Note\n        fields = ['id', 'folder']\n\n\nclass NoteCreate(generics.CreateAPIView):\n    serializer_class = NoteIn\n"), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/form-choice-any-row", "binding: a search form that reads the address shows the rows as choices", FLAGGED,
         notes(FOLDER_FORM + "class Search(View):\n    def get(self, request):\n        form = NoteFilter(request.GET)\n        form.is_valid()\n        return render(request, 's.html', {'form': form})\n"), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/written-id-any-row", "receiver: a new row is made by the class of its table", FLAGGED,
         notes("def add(request):\n    Note(owner=request.user, folder_id=request.POST['f']).save()  # <-\n    return HttpResponse()\n"), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/written-id-any-row", "arguments: the body is read with json.loads", FLAGGED,
         notes("def move(request, pk):\n    data = json.loads(request.body)\n    Note.objects.filter(pk=pk, owner=request.user).update(folder_id=data['f'])  # <-\n    return HttpResponse()\n"), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "wrapping: validate_folder() refuses another folder than the stored one", NOT_FLAGGED,
         notes(NOTE_IN.format("\n\n    def validate_folder(self, folder):\n        if self.instance is not None and folder.id != self.instance.folder_id:\n"
                              "            raise serializers.ValidationError('no')\n        return folder") + "class NoteEdit(generics.UpdateAPIView):\n    serializer_class = NoteIn\n\n"
               "    def get_queryset(self):\n        return Note.objects.filter(owner=self.request.user)\n"), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "receiver: one view keeps the rows, another one showed them before the branch", NOT_FLAGGED,
         notes("def show(request, pk):\n    return HttpResponse(Page.objects.get(pk=pk).pk)\n",
               kept="def one(request, pk):\n    return HttpResponse(get_object_or_404(Page, pk=pk, note__owner=request.user).pk)\n\n\n"
                    "def other(request, pk):\n    return HttpResponse(Page.objects.get(pk=pk).pk)\n"), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/view-get-by-id", "wrapping: the view finds the user among the members of the row, or stops", NOT_FLAGGED,
         notes("def show(request, pk):\n    folder = Folder.objects.get(pk=pk)\n    folder.member_set.get(user=request.user)\n    return HttpResponse(folder.pk)\n"), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/lookup-without-owner", "receiver: rows of the user counted by a helper are no habit of the project", NOT_FLAGGED,
         notes("def show(request, pk):\n    return HttpResponse(Page.objects.get(pk=pk).pk)\n\n\ndef index(request):\n    return render(request, 'p.html', {'rows': Page.objects.all()})\n",
               kept="def flood(user):\n    return user.note_set.exists()\n"), "notes/views.py"),
    Form("OBJECT_NOT_FILTERED/access-not-proven", "binding: a decorator nobody can read says who comes", FLAGGED,
         "from django.http import HttpResponse\n\nfrom blog.guards import team_member\nfrom blog.models import Post\n\n\n"
         "@team_member\ndef show(request, pk):\n    return HttpResponse(Post.objects.get(pk=pk).title)  # <-\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/access-not-proven", "arguments: the client names the parent, not the row", FLAGGED,
         "from rest_framework.response import Response\nfrom rest_framework.views import APIView\n\nfrom blog.models import Comment\n\n\n"
         "class Show(APIView):\n    def get(self, request, post_id):\n        return Response(Comment.objects.filter(post_id=post_id).first().text)  # <-\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/access-not-proven", "naming: the view calls itself public", FLAGGED,
         "from django.http import HttpResponse\n\nfrom blog.models import Post\n\n\n"
         "def show(request, pk):\n    \"\"\"Public page of a post.\"\"\"\n    return HttpResponse(Post.objects.get(pk=pk).title)  # <-\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/access-not-proven", "wrapping: another server signs what it sends", FLAGGED,
         "import json\n\nimport stripe\nfrom django.http import HttpResponse\n\nfrom blog.models import Post\n\n\n"
         "def paid(request):\n    stripe.Webhook.construct_event(request.body, request.headers['sig'], 'key')\n"
         "    return HttpResponse(Post.objects.get(pk=request.POST['pk']).title)  # <-\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/access-not-proven", "binding: the row only narrows another query", FLAGGED,
         "from django.contrib.auth.decorators import login_required\nfrom django.http import HttpResponse\n\nfrom blog.models import Comment, Post\n\n\n"
         "@login_required\ndef show(request, pk):\n    post = Post.objects.get(pk=pk)  # <-\n"
         "    return HttpResponse(Comment.objects.filter(post=post, user=request.user).count())\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/access-not-proven", "wrapping: a password is checked before the read", FLAGGED,
         "from django.http import HttpResponse\n\nfrom blog.models import Post\n\n\n"
         "def show(request, pk):\n    request.user.check_password(request.POST['word'])\n    return HttpResponse(Post.objects.get(pk=pk).title)  # <-\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/access-not-proven", "wrapping: validate() holds a part of the row against another row", FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']  # <-\n\n"
         "    def validate(self, attrs):\n        post, other = attrs.get('post'), attrs.get('other')\n        if post.title != other.title:\n"
         "            raise serializers.ValidationError('no')\n        return attrs\n" + LIKES, "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/access-not-proven", "wrapping: a helper answers with the refusal", FLAGGED, job_view(
         "def only_staff(request):\n    if not request.user.has_perm('jobs.run'):\n        return Response(status=403)\n    return None\n\n\n"
         "class Import(APIView):\n    def post(self, request, space_id, pk):\n        denied = only_staff(request)\n        if denied:\n            return denied\n"
         "        return Response(ImportJob.objects.get(pk=pk).html)  # <-\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "wrapping: the answer of the helper stops nobody", FLAGGED, job_view(
         "def note(request):\n    return request.data.get('note')\n\n\n"
         "class Import(APIView):\n    def post(self, request, space_id, pk):\n        text = note(request)\n        if text:\n            print(text)\n"
         "        return Response(ImportJob.objects.get(pk=pk).html)  # <-\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/access-not-proven", "decorators: the other addresses ask to sign in, this one does not", FLAGGED, job_view(
         "class Mine(APIView):\n    permission_classes = [permissions.IsAuthenticated]\n\n    def get(self, request):\n        return Response('ok')\n\n\n"
         "class Import(APIView):\n    def post(self, request, space_id, pk):\n        return Response(ImportJob.objects.get(pk=pk).html)  # <-\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/kept-row-by-id", "decorators: this address asks to sign in as the others do", FLAGGED, job_view(
         "class Import(APIView):\n    permission_classes = [permissions.IsAuthenticated]\n\n    def post(self, request, space_id, pk):\n"
         "        return Response(ImportJob.objects.get(pk=pk).html)  # <-\n"), "jobs/views.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "binding: the stored row has a name like a user", FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']  # <-\n\n"
         "    def update(self, instance, validated_data):\n        like_user = super().update(instance, validated_data)\n        like_user.refresh_from_db()\n        return like_user\n" + LIKES.replace("viewsets.ModelViewSet", "mixins.UpdateModelMixin, viewsets.GenericViewSet"),
         "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/meta-relation-any-row", "wrapping: the permission compares the owner of the row, not the row it is linked to", FLAGGED, LINK_HEAD +
         "class IsOwner(permissions.BasePermission):\n    def has_object_permission(self, request, view, obj):\n        return obj.user == request.user\n\n\n"
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']  # <-\n" +
         LIKES.replace("    serializer_class", "    permission_classes = [IsOwner]\n    serializer_class"), "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/access-not-proven", "wrapping: the permission looks at the data that is sent", FLAGGED, LINK_HEAD +
         "class IsOwner(permissions.BasePermission):\n    def has_object_permission(self, request, view, obj):\n        return obj.user == request.user and fits(request.data)\n\n\n"
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']  # <-\n" +
         LIKES.replace("    serializer_class", "    permission_classes = [IsOwner]\n    serializer_class"), "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/access-not-proven", "wrapping: the view asks the same permission about the row it is linked to", FLAGGED, LINK_HEAD +
         "class IsOwner(permissions.BasePermission):\n    def has_object_permission(self, request, view, obj):\n        return obj.user == request.user\n\n\n"
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']  # <-\n" +
         LIKES.replace("    serializer_class", "    permission_classes = [IsOwner]\n    serializer_class") +
         "    def perform_update(self, serializer):\n        like = serializer.save()\n        self.check_object_permissions(self.request, like.post)\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/access-not-proven", "wrapping: two permissions of one name, one looks at the data that is sent", FLAGGED, {
         "blog/rights.py": "from rest_framework import permissions\n\n\nclass IsOwner(permissions.BasePermission):\n    def has_permission(self, request, view):\n        return fits(request.user, request.data)\n",
         "blog/views.py": LINK_HEAD.replace("from blog.models", "from blog import rights\nfrom blog.models") +
         "class IsOwner(permissions.BasePermission):\n    def has_object_permission(self, request, view, obj):\n        return obj.user == request.user\n\n\n"
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']  # <-\n" +
         LIKES.replace("    serializer_class", "    permission_classes = [IsOwner, rights.IsOwner]\n    serializer_class")}, "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/access-not-proven", "binding: a part of the stored row is handed to a function", FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']  # <-\n\n"
         "    def update(self, instance, validated_data):\n        like_user = super().update(instance, validated_data)\n        self.look_at(like_user.pk)\n        return like_user\n" + LIKES.replace("viewsets.ModelViewSet", "mixins.UpdateModelMixin, viewsets.GenericViewSet"),
         "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/access-not-proven", "receiver: a class of rights gets a part of the stored row", FLAGGED, LINK_HEAD +
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']  # <-\n\n"
         "    def update(self, instance, validated_data):\n        like_user = super().update(instance, validated_data)\n        Policy(like_user.post).enforce()\n        return like_user\n" +
         LIKES.replace("viewsets.ModelViewSet", "mixins.UpdateModelMixin, viewsets.GenericViewSet"), "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/access-not-proven", "arguments: a function gets the view and may ask its permission about the linked row", FLAGGED, LINK_HEAD +
         "class IsOwner(permissions.BasePermission):\n    def has_object_permission(self, request, view, obj):\n        return obj.user == request.user\n\n\n"
         "class LikeSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Like\n        fields = ['id', 'post']  # <-\n" +
         LIKES.replace("    serializer_class", "    permission_classes = [IsOwner]\n    serializer_class") +
         "    def perform_update(self, serializer):\n        ask_about(self, serializer.save())\n", "blog/views.py"),
    Form("OBJECT_NOT_FILTERED/access-not-proven", "receiver: only signing in is asked, that is the finding itself", NOT_FLAGGED,
         "from django.contrib.auth.decorators import login_required\nfrom django.http import HttpResponse\n\nfrom blog.models import Post\n\n\n"
         "@login_required\ndef show(request, pk):\n    return HttpResponse(Post.objects.get(pk=pk).title)\n", "blog/views.py"),
]

AXES = {'OBJECT_NOT_FILTERED/first-read-by-id': {'async': 'n/a: the check does not look at how the function is started',
                                           'iteration': 'n/a: one lookup, no loop',
                                           'js': 'n/a: Django ORM is Python only',
                                           'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
                                           'strings': 'n/a: no text is built'},
 'OBJECT_NOT_FILTERED/lookup-without-owner': {'arguments': 'n/a: forms of view-get-by-id (owner in the lookup)',
                                              'async': 'n/a: see view-get-by-id',
                                              'iteration': 'n/a: one lookup, no loop',
                                              'js': 'n/a: Django ORM is Python only',
                                              'py2': 'n/a: a file that does not parse under Python 3 is not checked by '
                                                     'the AST checks',
                                              'receiver': 'n/a: forms of view-get-by-id (queried_model)',
                                              'strings': 'n/a: no text is built'},
 'OBJECT_NOT_FILTERED/parent-not-checked': {'arguments': 'n/a: the parent field in the lookup is the form',
                                            'async': 'n/a: see view-get-by-id',
                                            'iteration': 'n/a: one lookup, no loop',
                                            'js': 'n/a: Django ORM is Python only',
                                            'py2': 'n/a: a file that does not parse under Python 3 is not checked by '
                                                   'the AST checks',
                                            'receiver': 'n/a: forms of view-get-by-id',
                                            'strings': 'n/a: no text is built',
                                            'wrapping': 'n/a: forms of lookup-without-owner (Celery task)'},
 'OBJECT_NOT_FILTERED/related-field-any-row': {'async': 'n/a: DRF serializers are sync',
                                               'binding': 'n/a: a class attribute of the serializer',
                                               'iteration': 'n/a: no loop',
                                               'js': 'n/a: DRF is Python only',
                                               'py2': 'n/a: a file that does not parse under Python 3 is not checked '
                                                      'by the AST checks',
                                               'receiver': 'n/a: the field class is the form (RELATED_FIELD_CLASSES)',
                                               'strings': 'n/a: no text is built'},
 'OBJECT_NOT_FILTERED/meta-relation-any-row': {'async': 'n/a: DRF serializers are sync',
                                               'iteration': 'n/a: the names of Meta.fields, no loop',
                                               'js': 'n/a: DRF is Python only',
                                               'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
                                               'strings': 'n/a: field names are literals of Meta.fields'},
 'OBJECT_NOT_FILTERED/form-choice-any-row': {'async': 'n/a: Django forms are sync',
                                             'iteration': 'n/a: a class attribute, no loop',
                                             'js': 'n/a: Django forms are Python only',
                                             'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
                                             'strings': 'n/a: no text is built'},
 'OBJECT_NOT_FILTERED/generic-view-any-row': {'async': 'n/a: the check does not look at how the function is started',
                                              'iteration': 'n/a: a query in a loop is the same form',
                                              'js': 'n/a: Django ORM is Python only',
                                              'naming': 'n/a: the name of the attribute is taken from the class',
                                              'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
                                              'strings': 'n/a: no text is built'},
 'OBJECT_NOT_FILTERED/visibility-not-asked': {'async': 'n/a: the check does not look at how the function is started',
                                              'iteration': 'n/a: a query in a loop is the same form',
                                              'js': 'n/a: Django ORM is Python only',
                                              'naming': 'n/a: the names are taken from the project',
                                              'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
                                              'receiver': 'n/a: the start of the query is the one of view-get-by-id',
                                              'strings': 'n/a: no text is built'},
 'OBJECT_NOT_FILTERED/kept-row-by-id': {'binding': 'n/a: the start of the query is the one of view-get-by-id',
                                             'async': 'n/a: the check does not look at how the function is started',
                                              'iteration': 'n/a: a query in a loop is the same form',
                                              'js': 'n/a: Django ORM is Python only',
                                              'naming': 'n/a: the names are taken from the project',
                                              'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
                                              'receiver': 'n/a: the start of the query is the one of view-get-by-id',
                                              'strings': 'n/a: no text is built'},
 'OBJECT_NOT_FILTERED/written-id-any-row': {'async': 'n/a: aupdate is read by the same list of names as update',
                                            'iteration': 'n/a: one write, no loop',
                                            'js': 'n/a: Django ORM is Python only',
                                            'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
                                            'strings': 'n/a: no text is built',
                                            'wrapping': 'n/a: checks in helpers are the forms of view-get-by-id'},
 'OBJECT_NOT_FILTERED/view-get-by-id': {'async': 'n/a: aget is not an ORM method the check knows yet (design 2.2: '
                                                 'ORM_ASYNC_METHODS)',
                                        'iteration': 'n/a: one lookup, no loop',
                                        'js': 'n/a: Django ORM is Python only',
                                        'py2': 'n/a: a file that does not parse under Python 3 is not checked by the '
                                               'AST checks',
                                        'strings': 'n/a: no text is built'},
 'OBJECT_NOT_FILTERED/access-not-proven': {'async': 'n/a: the check does not look at how the function is started',
                                           'iteration': 'n/a: a query in a loop is the same form',
                                           'js': 'n/a: Django ORM is Python only',
                                           'naming': 'n/a: the names are taken from the project',
                                           'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
                                           'strings': 'n/a: no text is built'}}
