"""What the project model knows about the standard library and public libraries without reading them:
classes with their bases and members, second names of the same object, types that functions and methods return.

Generated part: data/model_library.txt, read at the first question (ci/rc_model_library_gen.py makes it from typeshed and the
sources of the libraries). Written by hand here: what the sources do not say, from the documentation of each library.

Lines of the data file, by section: [classes] name|bases|member member=type; [names] name|its second names;
[functions] module|function=type. In a type there «await » is written «~».

Text of a type: «re.Match[str]?»: a name without a dot is a builtin, [..] parameters, ? may be None, $0 $1 parameters of the
receiver, @ the class of the receiver, «()» in front: a method or function with this result, «await » in front: a coroutine."""
import functools
import os

from raccode.runtime import PACKAGE_FOLDER

DATA = os.path.join(PACKAGE_FOLDER, "data", "model_library.txt")

BUILTIN_CLASSES = set(
    "bool bytearray bytes classmethod complex dict enumerate filter float frozenset int list map memoryview object property range "
    "reversed set slice staticmethod str super tuple type zip BaseException BaseExceptionGroup Exception ExceptionGroup "
    "GeneratorExit KeyboardInterrupt SystemExit ArithmeticError AssertionError AttributeError BlockingIOError BrokenPipeError "
    "BufferError BytesWarning ChildProcessError ConnectionAbortedError ConnectionError ConnectionRefusedError ConnectionResetError "
    "DeprecationWarning EOFError EncodingWarning EnvironmentError FileExistsError FileNotFoundError FloatingPointError FutureWarning "
    "IOError ImportError ImportWarning IndentationError IndexError InterruptedError IsADirectoryError KeyError LookupError "
    "MemoryError ModuleNotFoundError NameError NotADirectoryError NotImplementedError OSError OverflowError "
    "PendingDeprecationWarning PermissionError ProcessLookupError RecursionError ReferenceError ResourceWarning RuntimeError "
    "RuntimeWarning StopAsyncIteration StopIteration SyntaxError SyntaxWarning SystemError TabError TimeoutError TypeError "
    "UnboundLocalError UnicodeDecodeError UnicodeEncodeError UnicodeError UnicodeTranslateError UnicodeWarning UserWarning "
    "ValueError Warning ZeroDivisionError".split())
BUILTIN_FUNCTIONS = set(
    "abs aiter all anext any ascii bin breakpoint callable chr compile delattr dir divmod eval exec format getattr globals hasattr "
    "hash help hex id input isinstance issubclass iter len locals max min next oct open ord pow print repr round setattr sorted sum "
    "vars __import__".split())

CLASS_FACTORIES = {   # a call in the bases or behind a constant that makes a class
    "collections.namedtuple": "builtins.tuple", "typing.NamedTuple": "builtins.tuple",
    "sqlalchemy.orm.declarative_base": "sqlalchemy.orm.DeclarativeBase",
    "sqlalchemy.ext.declarative.declarative_base": "sqlalchemy.orm.DeclarativeBase",
    "sqlalchemy.ext.automap.automap_base": "sqlalchemy.orm.DeclarativeBase",
}

TRANSPARENT_DECORATORS = {
    # the decorated function takes the same arguments and gives the same result
    "functools.lru_cache", "functools.cache", "functools.wraps", "functools.singledispatch", "typing.final", "typing.overload",
    "typing.override", "typing.no_type_check", "abc.abstractmethod", "staticmethod", "classmethod", "atexit.register",
    "typing_extensions.override", "typing_extensions.deprecated", "warnings.deprecated",
    "django.db.transaction.atomic", "django.db.transaction.non_atomic_requests", "django.utils.decorators.method_decorator",
    "django.contrib.auth.decorators.login_required", "django.contrib.auth.decorators.permission_required",
    "django.contrib.auth.decorators.user_passes_test", "django.views.decorators.csrf.csrf_exempt",
    "django.views.decorators.http.require_POST", "django.views.decorators.http.require_GET",
    "django.views.decorators.http.require_http_methods", "django.views.decorators.http.require_safe",
    "django.dispatch.receiver", "django.contrib.admin.register", "django.contrib.admin.display", "django.contrib.admin.action",
    "django.template.Library.filter", "rest_framework.decorators.action",
    "celery.shared_task", "pydantic.validate_call", "tenacity.retry", "contextlib.contextmanager", "contextlib.asynccontextmanager"}
PROPERTY_DECORATORS = {"property", "functools.cached_property", "django.utils.functional.cached_property", "abc.abstractproperty",
                       "builtins.property", "types.DynamicClassAttribute", "sqlalchemy.ext.hybrid.hybrid_property"}

ALIASES = {   # second name -> the name used in every answer
    "typing.List": "builtins.list", "typing.Dict": "builtins.dict", "typing.Set": "builtins.set", "typing.Tuple": "builtins.tuple",
    "typing.FrozenSet": "builtins.frozenset", "typing.Type": "builtins.type", "typing.Text": "builtins.str",
    "typing.DefaultDict": "collections.defaultdict", "typing.OrderedDict": "collections.OrderedDict",
    "typing.Counter": "collections.Counter", "typing.Deque": "collections.deque", "typing.ChainMap": "collections.ChainMap",
    "typing.Pattern": "re.Pattern", "typing.Match": "re.Match", "typing.ContextManager": "contextlib.AbstractContextManager",
    "typing.AsyncContextManager": "contextlib.AbstractAsyncContextManager",
    "contextlib.ContextManager": "contextlib.AbstractContextManager",
    "builtins.IOError": "builtins.OSError", "builtins.EnvironmentError": "builtins.OSError", "socket.error": "builtins.OSError",
    "select.error": "builtins.OSError", "os.error": "builtins.OSError", "socket.timeout": "builtins.TimeoutError",
    "asyncio.TimeoutError": "builtins.TimeoutError", "concurrent.futures.TimeoutError": "builtins.TimeoutError",
    "xml.etree.cElementTree": "xml.etree.ElementTree",
    "django.contrib.gis.db.models": "django.db.models", "django.db.models.query.QuerySet": "django.db.models.QuerySet",
    "django.db.models.manager.Manager": "django.db.models.Manager",
    "django.db.models.fields.related.ForeignKey": "django.db.models.ForeignKey",
    "django.contrib.postgres.fields.JSONField": "django.db.models.JSONField",
    "django.conf.urls.url": "django.urls.re_path", "django.conf.urls.include": "django.urls.include",
    "django.urls.conf.path": "django.urls.path", "django.urls.conf.re_path": "django.urls.re_path",
    "django.urls.conf.include": "django.urls.include",
    "django.utils.six.with_metaclass": "six.with_metaclass",
    "celery.app.shared_task": "celery.shared_task", "celery.task.task": "celery.shared_task", "celery.task.Task": "celery.Task",
    "celery.app.task.Task": "celery.Task",
    "sqlalchemy.ext.declarative.DeclarativeMeta": "sqlalchemy.orm.DeclarativeMeta",
    "sqlalchemy.ext.declarative.declared_attr": "sqlalchemy.orm.declared_attr",
    "pydantic.main.BaseModel": "pydantic.BaseModel", "pydantic.v1.BaseModel": "pydantic.BaseModel",
    "pydantic.fields.Field": "pydantic.Field",
    "factory.DjangoModelFactory": "factory.django.DjangoModelFactory", "factory.base.Factory": "factory.Factory",
    "django.contrib.auth.models.BaseUserManager": "django.contrib.auth.base_user.BaseUserManager",
    "django.contrib.auth.models.AbstractBaseUser": "django.contrib.auth.base_user.AbstractBaseUser",
    "mptt.models.TreeForeignKey": "mptt.fields.TreeForeignKey", "mptt.models.TreeOneToOneField": "mptt.fields.TreeOneToOneField",
    "mptt.models.TreeManyToManyField": "mptt.fields.TreeManyToManyField", "mptt.models.TreeManager": "mptt.managers.TreeManager",
}
for _name in ("Iterable Iterator Generator Collection Container Sequence MutableSequence Mapping MutableMapping MutableSet Hashable "
              "Sized Reversible Callable Awaitable Coroutine AsyncIterable AsyncIterator AsyncGenerator KeysView ValuesView "
              "ItemsView MappingView ByteString Buffer").split():
    ALIASES["typing." + _name] = "collections.abc." + _name
    ALIASES["_collections_abc." + _name] = "collections.abc." + _name
ALIASES["typing.AbstractSet"] = ALIASES["_collections_abc.Set"] = "collections.abc.Set"

# Abstract models and fields of widespread Django packages: bases and the members they give. Names from their documentation.
MORE_CLASSES = """
mptt.models.MPTTModel|django.db.models.Model|get_ancestors get_children get_descendants get_family get_root get_siblings insert_at move_to is_root_node is_child_node is_leaf_node
mptt.managers.TreeManager|django.db.models.Manager|rebuild add_related_count root_nodes
mptt.querysets.TreeQuerySet|django.db.models.QuerySet|get_descendants get_ancestors
mptt.fields.TreeForeignKey|django.db.models.ForeignKey|
mptt.fields.TreeOneToOneField|django.db.models.OneToOneField|
mptt.fields.TreeManyToManyField|django.db.models.ManyToManyField|
polymorphic.models.PolymorphicModel|django.db.models.Model|polymorphic_ctype get_real_instance get_real_instance_class
polymorphic.managers.PolymorphicManager|django.db.models.Manager|instance_of not_instance_of non_polymorphic get_real_instances
polymorphic.query.PolymorphicQuerySet|django.db.models.QuerySet|instance_of not_instance_of non_polymorphic get_real_instances
polymorphic.managers.PolymorphicQuerySet|django.db.models.QuerySet|instance_of not_instance_of non_polymorphic get_real_instances
model_utils.models.TimeStampedModel|django.db.models.Model|created modified
model_utils.models.StatusModel|django.db.models.Model|status status_changed
model_utils.models.SoftDeletableModel|django.db.models.Model|is_removed
model_utils.models.UUIDModel|django.db.models.Model|id
model_utils.managers.InheritanceManager|django.db.models.Manager|select_subclasses get_subclass instance_of
model_utils.fields.MonitorField|django.db.models.DateTimeField|
model_utils.fields.StatusField|django.db.models.CharField|
model_utils.fields.AutoCreatedField|django.db.models.DateTimeField|
model_utils.fields.AutoLastModifiedField|django.db.models.DateTimeField|
django_extensions.db.models.TimeStampedModel|django.db.models.Model|created modified update_modified
django_extensions.db.models.ActivatorModel|django.db.models.Model|status activate_date deactivate_date
django_extensions.db.models.TitleDescriptionModel|django.db.models.Model|title description
django_extensions.db.fields.CreationDateTimeField|django.db.models.DateTimeField|
django_extensions.db.fields.ModificationDateTimeField|django.db.models.DateTimeField|
django_extensions.db.fields.AutoSlugField|django.db.models.SlugField|
autoslug.fields.AutoSlugField|django.db.models.SlugField|
autoslug.AutoSlugField|django.db.models.SlugField|
modelcluster.fields.ParentalKey|django.db.models.ForeignKey|
modelcluster.fields.ParentalManyToManyField|django.db.models.ManyToManyField|
sortedm2m.fields.SortedManyToManyField|django.db.models.ManyToManyField|
taggit.managers.TaggableManager|django.db.models.ManyToManyField|
colorfield.fields.ColorField|django.db.models.CharField|
django_countries.fields.CountryField|django.db.models.CharField|
phonenumber_field.modelfields.PhoneNumberField|django.db.models.CharField|
timezone_field.fields.TimeZoneField|django.db.models.Field|
timezone_field.TimeZoneField|django.db.models.Field|
i18nfield.fields.I18nCharField|django.db.models.TextField|
i18nfield.fields.I18nTextField|django.db.models.TextField|
django_measurement.models.MeasurementField|django.db.models.FloatField|
djmoney.models.fields.MoneyField|django.db.models.DecimalField|
jsonfield.JSONField|django.db.models.TextField|
jsonfield.fields.JSONField|django.db.models.TextField|
annoying.fields.AutoOneToOneField|django.db.models.OneToOneField|
ckeditor.fields.RichTextField|django.db.models.TextField|
ckeditor_uploader.fields.RichTextUploadingField|django.db.models.TextField|
django_ckeditor_5.fields.CKEditor5Field|django.db.models.TextField|
tinymce.models.HTMLField|django.db.models.TextField|
markdownx.models.MarkdownxField|django.db.models.TextField|
wagtail.fields.RichTextField|django.db.models.TextField|
wagtail.fields.StreamField|django.db.models.Field|
django_fsm.FSMField|django.db.models.CharField|
multiselectfield.MultiSelectField|django.db.models.CharField|
recurrence.fields.RecurrenceField|django.db.models.TextField|
imagekit.models.ProcessedImageField|django.db.models.ImageField|
sorl.thumbnail.ImageField|django.db.models.ImageField|
easy_thumbnails.fields.ThumbnailerImageField|django.db.models.ImageField|
versatileimagefield.fields.VersatileImageField|django.db.models.ImageField|
stdimage.models.StdImageField|django.db.models.ImageField|
pgvector.django.VectorField|django.db.models.Field|
netfields.InetAddressField|django.db.models.Field|
netfields.CidrAddressField|django.db.models.Field|
netfields.MACAddressField|django.db.models.Field|
encrypted_model_fields.fields.EncryptedCharField|django.db.models.CharField|
encrypted_model_fields.fields.EncryptedTextField|django.db.models.TextField|
django.db.models.TextChoices|django.db.models.Choices,builtins.str|
django.db.models.IntegerChoices|django.db.models.Choices,builtins.int|
model_bakery.recipe.Recipe||make prepare
factory.Factory||build create build_batch create_batch stub stub_batch generate generate_batch reset_sequence
factory.django.DjangoModelFactory|factory.Factory|
factory.alchemy.SQLAlchemyModelFactory|factory.Factory|
sqlmodel.SQLModel|pydantic.BaseModel|metadata sqlmodel_update
flask_sqlalchemy.SQLAlchemy||session Model Column create_all drop_all get_or_404 paginate
"""

RETURNS = {   # what the sources do not annotate; the generated table never overrides these
    "builtins.len": "()int", "builtins.repr": "()str", "builtins.ascii": "()str", "builtins.chr": "()str", "builtins.ord": "()int",
    "builtins.hex": "()str", "builtins.oct": "()str", "builtins.bin": "()str", "builtins.hash": "()int", "builtins.id": "()int",
    "builtins.input": "()str", "builtins.isinstance": "()bool", "builtins.issubclass": "()bool", "builtins.callable": "()bool",
    "builtins.hasattr": "()bool", "builtins.all": "()bool", "builtins.any": "()bool", "builtins.format": "()str",
    "builtins.dir": "()list[str]", "builtins.print": "()None", "builtins.setattr": "()None", "builtins.delattr": "()None",
    "builtins.globals": "()dict[str,?]", "builtins.locals": "()dict[str,?]",
    "builtins.str.split": "()list[str]", "builtins.str.rsplit": "()list[str]", "builtins.str.splitlines": "()list[str]",
    "builtins.str.partition": "()tuple[str,str,str]", "builtins.str.rpartition": "()tuple[str,str,str]",
    "builtins.dict.get": "()$1?", "builtins.dict.keys": "()collections.abc.KeysView[$0]",
    "builtins.dict.values": "()collections.abc.ValuesView[$1]", "builtins.dict.items": "()collections.abc.ItemsView[$0,$1]",
    "builtins.dict.copy": "()@", "builtins.dict.popitem": "()tuple[$0,$1]", "builtins.dict.__getitem__": "()$1",
    "builtins.list.copy": "()@", "builtins.list.pop": "()$0", "builtins.set.pop": "()$0", "builtins.set.copy": "()@",
    "builtins.set.union": "()@", "builtins.set.difference": "()@", "builtins.set.intersection": "()@",
    "builtins.frozenset.union": "()@", "builtins.frozenset.difference": "()@", "builtins.frozenset.intersection": "()@",
    "collections.abc.Mapping.get": "()$1?", "collections.abc.Mapping.keys": "()collections.abc.KeysView[$0]",
    "collections.abc.Mapping.values": "()collections.abc.ValuesView[$1]",
    "collections.abc.Mapping.items": "()collections.abc.ItemsView[$0,$1]",
    "os.environ": "os._Environ[str,str]", "os._Environ.get": "()str?", "os._Environ.copy": "()dict[str,str]",
    "os.getenv": "()str?", "os.environ.get": "()str?", "os.listdir": "()list[str]", "os.getcwd": "()str",
    "os.path.join": "()str", "os.path.basename": "()str", "os.path.dirname": "()str", "os.path.abspath": "()str",
    "os.path.realpath": "()str", "os.path.expanduser": "()str", "os.path.normpath": "()str", "os.path.relpath": "()str",
    "os.path.splitext": "()tuple[str,str]", "os.path.split": "()tuple[str,str]",
    "re.match": "()re.Match[str]?", "re.search": "()re.Match[str]?", "re.fullmatch": "()re.Match[str]?",
    "re.compile": "()re.Pattern[str]", "re.finditer": "()collections.abc.Iterator[re.Match[str]]", "re.sub": "()str", "re.escape": "()str",
    "re.Pattern.match": "()re.Match[$0]?", "re.Pattern.search": "()re.Match[$0]?", "re.Pattern.fullmatch": "()re.Match[$0]?",
    "re.Pattern.finditer": "()collections.abc.Iterator[re.Match[$0]]",
    "json.dumps": "()str", "logging.getLogger": "()logging.Logger",
    "subprocess.run": "()subprocess.CompletedProcess", "subprocess.call": "()int", "subprocess.check_call": "()int",
    "subprocess.getoutput": "()str", "subprocess.getstatusoutput": "()tuple[int,str]",
    "shutil.which": "()str?", "tempfile.mkdtemp": "()str", "tempfile.gettempdir": "()str",
    "tempfile.mkstemp": "()tuple[int,str]", "tempfile.TemporaryDirectory.__enter__": "()str",
    "copy.copy": "()#0", "copy.deepcopy": "()#0", "typing.cast": None,
    # --- Django
    "django.shortcuts.render": "()django.http.HttpResponse", "django.shortcuts.redirect": "()django.http.HttpResponseRedirect",
    "django.template.loader.render_to_string": "()django.utils.safestring.SafeString", "django.urls.reverse": "()str",
    "django.utils.timezone.now": "()datetime.datetime", "django.utils.timezone.localtime": "()datetime.datetime",
    "django.utils.timezone.localdate": "()datetime.date", "django.utils.timezone.make_aware": "()datetime.datetime",
    "django.utils.timezone.make_naive": "()datetime.datetime", "django.utils.timezone.is_aware": "()bool",
    "django.utils.dateparse.parse_datetime": "()datetime.datetime?", "django.utils.dateparse.parse_date": "()datetime.date?",
    "django.utils.dateparse.parse_time": "()datetime.time?", "django.utils.dateparse.parse_duration": "()datetime.timedelta?",
    "django.utils.text.slugify": "()str", "django.utils.crypto.get_random_string": "()str",
    "django.utils.encoding.force_str": "()str", "django.utils.encoding.smart_str": "()str",
    "django.utils.encoding.force_bytes": "()bytes", "django.utils.http.urlencode": "()str",
    "django.utils.http.urlsafe_base64_encode": "()str", "django.utils.http.urlsafe_base64_decode": "()bytes",
    "django.utils.html.escape": "()django.utils.safestring.SafeString", "django.utils.html.format_html": "()django.utils.safestring.SafeString",
    "django.utils.safestring.mark_safe": "()django.utils.safestring.SafeString", "django.utils.html.strip_tags": "()str",
    "django.utils.translation.gettext": "()str", "django.utils.translation.ngettext": "()str", "django.utils.translation.pgettext": "()str",
    "django.contrib.auth.hashers.make_password": "()str", "django.contrib.auth.hashers.check_password": "()bool",
    "django.db.connection.cursor": None, "django.core.mail.send_mail": "()int", "django.core.signing.dumps": "()str",
    "django.http.HttpRequest.GET": "django.http.QueryDict", "django.http.HttpRequest.POST": "django.http.QueryDict",
    "django.http.HttpRequest.COOKIES": "dict[str,str]", "django.http.HttpRequest.META": "dict[str,?]",
    "django.http.HttpRequest.method": "str?", "django.http.HttpRequest.path": "str", "django.http.HttpRequest.path_info": "str",
    "django.http.HttpRequest.body": "bytes", "django.http.HttpRequest.headers": "django.http.request.HttpHeaders",
    "django.http.HttpRequest.FILES": "django.utils.datastructures.MultiValueDict",
    "django.http.HttpRequest.get_host": "()str", "django.http.HttpRequest.get_full_path": "()str",
    "django.http.HttpRequest.build_absolute_uri": "()str", "django.http.HttpRequest.is_secure": "()bool",
    "django.http.QueryDict.getlist": "()list[str]", "django.http.QueryDict.urlencode": "()str", "django.http.QueryDict.dict": "()dict[str,str]",
    "django.http.QueryDict.copy": "()django.http.QueryDict",
    "django.http.HttpResponse.status_code": "int", "django.http.HttpResponse.content": "bytes",
    "django.test.Client.get": None, "django.test.Client.post": None, "django.test.Client.login": "()bool",
    "django.test.Client.force_login": "()None",
    "django.db.models.Model.save": "()None", "django.db.models.Model.delete": "()tuple[int,dict[str,int]]",
    "django.db.models.Model.full_clean": "()None", "django.db.models.Model.refresh_from_db": "()None",
    "django.db.models.Model.clean": "()None",
    "django.contrib.auth.base_user.AbstractBaseUser.set_password": "()None",
    "django.contrib.auth.base_user.AbstractBaseUser.check_password": "()bool",
    "django.contrib.auth.base_user.AbstractBaseUser.has_usable_password": "()bool",
    "django.contrib.auth.base_user.AbstractBaseUser.get_username": "()str",
    "django.contrib.auth.models.PermissionsMixin.has_perm": "()bool", "django.contrib.auth.models.PermissionsMixin.has_perms": "()bool",
    "django.contrib.auth.models.AbstractUser.get_full_name": "()str", "django.contrib.auth.models.AbstractUser.get_short_name": "()str",
    # --- requests
    "django.db.models.Model.get_FIELD_display": "()str",
    "django.views.View.request": "django.http.HttpRequest", "django.views.View.kwargs": "dict[str,?]", "django.views.View.args": "tuple",
    "rest_framework.views.APIView.request": "rest_framework.request.Request",
    "rest_framework.request.Request.query_params": "django.http.QueryDict", "rest_framework.request.Request.GET": "django.http.QueryDict",
    "rest_framework.request.Request.META": "dict[str,?]", "rest_framework.request.Request.COOKIES": "dict[str,str]",
    "rest_framework.request.Request.method": "str", "rest_framework.request.Request.path": "str",
    "rest_framework.serializers.BaseSerializer.is_valid": "()bool", "rest_framework.serializers.BaseSerializer.context": "dict",
    "django.forms.BaseForm.is_valid": "()bool", "django.forms.BaseForm.cleaned_data": "dict[str,?]",
    "requests.get": "()requests.Response", "requests.post": "()requests.Response", "requests.put": "()requests.Response",
    "requests.patch": "()requests.Response", "requests.delete": "()requests.Response", "requests.head": "()requests.Response",
    "requests.options": "()requests.Response", "requests.request": "()requests.Response", "requests.session": "()requests.Session",
    "requests.Session.get": "()requests.Response", "requests.Session.post": "()requests.Response",
    "requests.Session.put": "()requests.Response", "requests.Session.patch": "()requests.Response",
    "requests.Session.delete": "()requests.Response", "requests.Session.head": "()requests.Response",
    "requests.Session.request": "()requests.Response", "requests.Session.send": "()requests.Response",
    "requests.Response.status_code": "int", "requests.Response.text": "str", "requests.Response.ok": "bool",
    "requests.Response.content": "bytes?", "requests.Response.raise_for_status": "()None", "requests.Response.url": "str",
    "requests.Response.json": None, "requests.Response.iter_content": None,
    # --- httpx
    "httpx.get": "()httpx.Response", "httpx.post": "()httpx.Response", "httpx.put": "()httpx.Response", "httpx.patch": "()httpx.Response",
    "httpx.delete": "()httpx.Response", "httpx.request": "()httpx.Response",
    "httpx.Client.get": "()httpx.Response", "httpx.Client.post": "()httpx.Response", "httpx.Client.put": "()httpx.Response",
    "httpx.Client.patch": "()httpx.Response", "httpx.Client.delete": "()httpx.Response", "httpx.Client.request": "()httpx.Response",
    "httpx.AsyncClient.get": "await httpx.Response", "httpx.AsyncClient.post": "await httpx.Response",
    "httpx.AsyncClient.put": "await httpx.Response", "httpx.AsyncClient.patch": "await httpx.Response",
    "httpx.AsyncClient.delete": "await httpx.Response", "httpx.AsyncClient.request": "await httpx.Response",
    "httpx.Response.status_code": "int", "httpx.Response.text": "str", "httpx.Response.content": "bytes",
    "httpx.Response.is_success": "bool", "httpx.Response.json": None,
    "structlog.get_logger": None,
}
# CamelCase names of libraries that are functions, not classes: their call does not give an instance of the name
FACTORY_FUNCTIONS = {
    "fastapi.Depends", "fastapi.Security", "fastapi.Query", "fastapi.Path", "fastapi.Body", "fastapi.Header", "fastapi.Cookie",
    "fastapi.File", "fastapi.Form", "pydantic.Field", "pydantic.PrivateAttr", "pydantic.Discriminator", "sqlmodel.Field",
    "sqlmodel.Relationship", "tempfile.NamedTemporaryFile", "tempfile.TemporaryFile", "threading.Lock", "threading.RLock",
    "multiprocessing.Lock", "multiprocessing.Queue", "multiprocessing.Pool", "multiprocessing.Manager", "multiprocessing.Value",
    "multiprocessing.Array", "xml.etree.ElementTree.SubElement", "xml.etree.ElementTree.Comment", "typing.NewType", "typing.TypeVar",
    "lxml.etree.Element", "lxml.etree.SubElement", "lxml.etree.XML", "lxml.etree.HTML", "lxml.etree.XPath", "marshmallow.Schema.from_dict",
    "attr.Factory"}


@functools.lru_cache(maxsize=None)
def _tables():
    """({class: «bases|members»}, {second name: name}, {function: type}) of the data file; a line is taken apart when it is asked for."""
    classes, names, functions, section = {}, dict(ALIASES), {}, None
    lines = []
    if os.path.exists(DATA):   # missing only while the generator makes it
        with open(DATA, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    for line in lines:
        name, _bar, rest = line.partition("|")
        if not rest:
            section = line if line.startswith("[") else section
        elif section == "[classes]":
            classes[name] = rest
        elif section == "[names]":
            for other in rest.split():
                names.setdefault(other, name)
        else:
            for item in rest.split():
                function, _equals, text = item.partition("=")
                functions[name + "." + function] = text
    for line in MORE_CLASSES.splitlines():
        name, _bar, rest = line.partition("|")
        if rest:
            classes[name] = rest
    return classes, names, functions


@functools.lru_cache(maxsize=None)
def _members(name):
    """{own member of a class: its type text or None}; None for a name that is not a known class."""
    rest = _tables()[0].get(name)
    if rest is None:
        return None
    pairs = (item.partition("=") for item in rest.partition("|")[2].split())
    return {member: text or None for member, _equals, text in pairs}


@functools.lru_cache(maxsize=None)
def canonical(name):
    """The one name of an object that is reachable under several: django.db.models.base.Model -> django.db.models.Model."""
    if name.startswith("typing_extensions."):
        name = "typing." + name[len("typing_extensions."):]
    aliases, head, tail = _tables()[1], name, ""
    while "." in head:
        if head in aliases and aliases[head] != head:
            return aliases[head] + tail
        head, _dot, last = head.rpartition(".")
        tail = "." + last + tail
    return name


@functools.lru_cache(maxsize=None)
def class_entry(name):
    """((base names), {own member names}) of a known class, None for another name."""
    rest = _tables()[0].get(name)
    if rest is None:
        return ((), frozenset()) if name == "builtins.object" else None
    return tuple(canonical(base) for base in rest.partition("|")[0].split(",") if base), frozenset(_members(name))


# class|fields a form or a serializer may write|fields that are not editable. Every other member of such a class is a method or a property.
MODEL_FIELDS = """
django.db.models.Model||
django.contrib.auth.base_user.AbstractBaseUser|password last_login|
django.contrib.auth.models.PermissionsMixin|is_superuser groups user_permissions|
django.contrib.auth.models.AbstractUser|username first_name last_name email is_staff is_active date_joined|
mptt.models.MPTTModel||lft rght tree_id level
model_utils.models.TimeStampedModel||created modified
model_utils.models.StatusModel|status status_changed|
model_utils.models.SoftDeletableModel|is_removed|
model_utils.models.UUIDModel||id
django_extensions.db.models.TimeStampedModel||created modified
django_extensions.db.models.ActivatorModel|status activate_date deactivate_date|
django_extensions.db.models.TitleDescriptionModel|title description|
"""


@functools.lru_cache(maxsize=None)
def is_read_only_field(name, member):
    """Whether a serializer of a model of this library class can only show the member: False for a field, None when the class does not have it or
    its fields are not known."""
    editable, fixed = _model_fields().get(name, (None, None))
    if editable is None or member in editable:
        return None if editable is None else False
    return True if member in fixed or member in class_entry(name)[1] else None


@functools.lru_cache(maxsize=None)
def _model_fields():
    lines = [line.split("|") for line in MODEL_FIELDS.strip().split("\n")]
    return {name: (editable.split(), fixed.split()) for name, editable, fixed in lines}

@functools.lru_cache(maxsize=None)
def mro(name):
    """Names of the class and its bases, nearest first."""
    found, entry = [name], class_entry(name)
    for base in entry[0] if entry is not None else ():
        for item in mro(base):
            if item in found:
                found.remove(item)   # a shared base comes after all classes that have it
            found.append(item)
    return found


@functools.lru_cache(maxsize=None)
def kind_of(name):
    """class or function when the tables say so, else unknown (attribute for a member of a known class)."""
    if name in FACTORY_FUNCTIONS:
        return "function"
    if class_entry(name) is not None:
        return "class"
    text = returns(name)
    if text is not None:
        return "function" if text.startswith(("()", "await ")) else "attribute"
    return "unknown"


def has(name):
    return kind_of(canonical(name)) != "unknown"


def returns(name):
    """Text of the type a function returns or an attribute has; None when it is not known."""
    text = RETURNS.get(name) or _tables()[2].get(name)
    if text is None:
        owner, _dot, member = name.rpartition(".")
        text = (_members(owner) or {}).get(member)
    return text.replace("~", "await ", 1) if text else None


def member_returns(class_name, member):
    """(owner, text) of a member looked up along the bases of a known class; (None, None) when nothing says it."""
    for item in mro(class_name):
        text = returns("{}.{}".format(item, member))
        if text is not None:
            return item, text
        entry = class_entry(item)
        if entry is not None and member in entry[1]:
            return item, None
    return None, None
