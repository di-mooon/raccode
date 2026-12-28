"""What rc_framework_calls_gen.py cannot read from the sources of the libraries: written by hand, each part with the page or the source it comes
from. The generator says which name here is no longer in the installed library."""

STANDARD_MODULES = (
    "_collections_abc _markupbase _pyio abc argparse ast asyncio atexit cmd code codecs collections concurrent configparser contextlib copyreg csv "
    "dataclasses datetime _pydatetime io _pyio decimal doctest email enum ftplib functools gettext html http imaplib io json logging mailbox multiprocessing optparse pdb pickle "
    "pprint queue random sched selectors shlex smtplib socket socketserver sqlite3 string subprocess tarfile tempfile threading tokenize traceback "
    "types typing unittest urllib uuid warnings weakref wsgiref xml xmlrpc zipfile zoneinfo")

# name of the distribution -> its packages
LIBRARIES = {
    "python": STANDARD_MODULES,
    "django": "django", "djangorestframework": "rest_framework",
    # packages that go with them
    "django-filter": "django_filters", "drf-spectacular": "drf_spectacular", "django-import-export": "import_export",
    "djangorestframework-simplejwt": "rest_framework_simplejwt", "djoser": "djoser", "django-allauth": "allauth", "drf-nested-routers": "rest_framework_nested",
    "djangorestframework-camel-case": "djangorestframework_camel_case", "drf-extra-fields": "drf_extra_fields", "social-auth-core": "social_core",
    "social-auth-app-django": "social_django", "django-storages": "storages", "django-taggit": "taggit", "django-polymorphic": "polymorphic",
    "django-simple-history": "simple_history", "django-crispy-forms": "crispy_forms", "django-axes": "axes", "django-celery-beat": "django_celery_beat",
    "django-redis": "django_redis", "django-cors-headers": "corsheaders", "django-debug-toolbar": "debug_toolbar", "django-otp": "django_otp",
    "django-timezone-field": "timezone_field", "django-appconf": "appconf", "django-compressor": "compressor", "django-csp": "csp",
    "django-environ": "environ", "whitenoise": "whitenoise", "asgiref": "asgiref",
    # queues, other web frameworks, data
    "celery": "celery", "kombu": "kombu", "fastapi": "fastapi", "starlette": "starlette", "pydantic": "pydantic", "pydantic-settings": "pydantic_settings",
    "sqlalchemy": "sqlalchemy", "sqlmodel": "sqlmodel", "flask": "flask", "flask-sqlalchemy": "flask_sqlalchemy", "werkzeug": "werkzeug", "quart": "quart",
    "blinker": "blinker", "aiohttp": "aiohttp", "tornado": "tornado", "marshmallow": "marshmallow", "wtforms": "wtforms", "jinja2": "jinja2",
    "markupsafe": "markupsafe", "requests": "requests", "httpx": "httpx", "urllib3": "urllib3", "attrs": "attr attrs", "cattrs": "cattrs",
    "typing-extensions": "typing_extensions", "tenacity": "tenacity", "cachetools": "cachetools", "decorator": "decorator", "wrapt": "wrapt",
    "deprecated": "deprecated", "itsdangerous": "itsdangerous",
    # commands and programs
    "click": "click", "typer": "typer", "rich": "rich", "watchdog": "watchdog", "scrapy": "scrapy", "itemadapter": "itemadapter", "itemloaders": "itemloaders",
    "gunicorn": "gunicorn", "uvicorn": "uvicorn", "structlog": "structlog", "prometheus-client": "prometheus_client", "markdown": "markdown", "nox": "nox",
    # tests
    "pytest": "_pytest pytest", "pytest-asyncio": "pytest_asyncio", "pytest-django": "pytest_django", "pytest-mock": "pytest_mock", "factory-boy": "factory",
    "hypothesis": "hypothesis", "faker": "faker", "freezegun": "freezegun", "responses": "responses", "respx": "respx", "time-machine": "time_machine", "mock": "mock",
}

# Names an object of the class is asked for that no class of the library has: the documentation names them.
DOCUMENTED = {
    "django.db.models.base.Model": (
        "get_absolute_url natural_key get_deferred_fields clean",
        "https://docs.djangoproject.com/en/5.2/ref/models/instances/ https://docs.djangoproject.com/en/5.2/topics/serialization/"),
    "django.db.models.manager.BaseManager": (
        "get_by_natural_key", "https://docs.djangoproject.com/en/5.2/topics/serialization/#natural-keys"),
    "django.db.models.query.QuerySet": (
        "get_by_natural_key", "https://docs.djangoproject.com/en/5.2/topics/serialization/#natural-keys"),
    "django.db.models.expressions.BaseExpression": (
        "as_sql as_sqlite as_postgresql as_mysql as_oracle", "https://docs.djangoproject.com/en/5.2/ref/models/expressions/#writing-your-own-query-expressions"),
    "django.db.models.lookups.Lookup": (
        "as_sql as_sqlite as_postgresql as_mysql as_oracle", "https://docs.djangoproject.com/en/5.2/howto/custom-lookups/"),
    "django.utils.deprecation.MiddlewareMixin": (
        "process_request process_response process_view process_exception process_template_response",
        "https://docs.djangoproject.com/en/5.2/topics/http/middleware/#other-middleware-hooks"),
    "django.contrib.sitemaps.Sitemap": (
        "location lastmod changefreq priority items get_latest_lastmod paginator limit protocol alternates i18n x_default",
        "https://docs.djangoproject.com/en/5.2/ref/contrib/sitemaps/"),
    "django.contrib.syndication.views.Feed": (
        "title link feed_url feed_guid description author_name author_email author_link categories feed_copyright ttl items item_title "
        "item_description item_link item_guid item_guid_is_permalink item_author_name item_author_email item_author_link item_enclosures "
        "item_enclosure_url item_enclosure_length item_enclosure_mime_type item_pubdate item_updateddate item_categories item_copyright "
        "item_comments get_object item_extra_kwargs feed_extra_kwargs get_context_data stylesheets language",
        "https://docs.djangoproject.com/en/5.2/ref/contrib/syndication/#feed-class-reference"),
    "django.contrib.auth.base_user.BaseUserManager": (
        "create_user create_superuser", "https://docs.djangoproject.com/en/5.2/topics/auth/customizing/#writing-a-manager-for-a-custom-user-model"),
    "django.contrib.auth.base_user.AbstractBaseUser": (
        "has_perm has_perms has_module_perms get_all_permissions get_user_permissions get_group_permissions get_full_name get_short_name is_active is_staff "
        "is_superuser REQUIRED_FIELDS USERNAME_FIELD EMAIL_FIELD",
        "https://docs.djangoproject.com/en/5.2/topics/auth/customizing/#custom-users-and-django-contrib-admin"),
    "rest_framework.viewsets.ViewSetMixin": (
        "list create retrieve update partial_update destroy", "https://www.django-rest-framework.org/api-guide/viewsets/#viewset-actions"),
    "sqlalchemy.orm.decl_api.DeclarativeBase": (
        "__tablename__ __table_args__ __mapper_args__ __abstract__", "https://docs.sqlalchemy.org/en/20/orm/declarative_config.html"),
    "scrapy.spiders.Spider": (
        "parse start start_requests closed custom_settings allowed_domains start_urls", "https://docs.scrapy.org/en/latest/topics/spiders.html"),
    "flask.views.MethodView": ("get post put patch delete head options", "https://flask.palletsprojects.com/en/stable/api/#flask.views.MethodView"),
}

# Classes a project writes without a library base and names by their path in a setting: what the library calls on them, by library
# Methods a library asks any object for, whatever its class: hasattr(value, "contribute_to_class") in django/db/models/base.py, "deconstruct" in
# django/db/migrations/serializer.py, "resolve_expression" and "as_sql" in django/db/models/sql/, "get_prefetch_querysets" in django/db/models/query.py
BY_SHAPE = {"django": "contribute_to_class deconstruct resolve_expression as_sql get_prefetch_queryset get_prefetch_querysets"}
BY_PATH = {
    "django": (
        "process_request process_response process_view process_exception process_template_response "   # MIDDLEWARE
        "db_for_read db_for_write allow_relation allow_migrate "   # DATABASE_ROUTERS
        "authenticate get_user user_can_authenticate has_perm has_module_perms get_user_permissions get_group_permissions get_all_permissions with_perm "   # AUTHENTICATION_BACKENDS
        "validate get_help_text password_changed",   # AUTH_PASSWORD_VALIDATORS
        "https://docs.djangoproject.com/en/5.2/topics/http/middleware/ https://docs.djangoproject.com/en/5.2/topics/db/multi-db/#database-routers "
        "https://docs.djangoproject.com/en/5.2/topics/auth/customizing/ https://docs.djangoproject.com/en/5.2/topics/auth/passwords/#writing-your-own-validator"),
}

# Names a library puts together: (class, shape in the source) -> the condition framework_calls.py proves
BUILT = {
    ("ast.NodeVisitor", "visit_*"): "any_name",
    ("http.server.BaseHTTPRequestHandler", "do_*"): "any_name",
    ("cmd.Cmd", "do_*"): "any_name",
    ("cmd.Cmd", "help_*"): "any_name",
    ("cmd.Cmd", "complete_*"): "any_name",
    ("django.forms.forms.BaseForm", "clean_*"): "form_field",
    ("django.contrib.admin.options.ModelAdmin", "has_*_permission"): "action_permission",
    ("rest_framework.serializers.Serializer", "validate_*"): "written_field",
}
# The class that gets the method is another one than the class whose source puts the name together, or a function does:
# (class, shape) -> condition, class of the source, "" for a function
MADE_FOR_OTHERS = {
    ("django.db.models.base.Model", "get_*_display"): ("model_field", "django.db.models.fields.Field"),
    ("django.db.models.base.Model", "get_next_by_*"): ("model_field", "django.db.models.fields.DateField"),
    ("django.db.models.base.Model", "get_previous_by_*"): ("model_field", "django.db.models.fields.DateField"),
    ("unittest.case.TestCase", "test*"): ("any_name", ""),   # TestLoader.testMethodPrefix
    ("rest_framework.serializers.Serializer", "get_*"): ("method_field", "rest_framework.fields.SerializerMethodField"),
    ("import_export.resources.Resource", "dehydrate_*"): ("resource_field", ""),   # Field.get_dehydrate_method
    ("wtforms.form.BaseForm", "validate_*"): ("any_field", ""),   # Form.validate: getattr(type(self), f"validate_{name}")
    ("wtforms.form.BaseForm", "filter_*"): ("any_field", ""),
    ("channels.consumer.AsyncConsumer", "*"): ("message_type", ""),   # get_handler_name: message["type"].replace(".", "_")
    ("graphene.types.objecttype.ObjectType", "resolve_*"): ("any_field", ""),
    ("graphene.types.objecttype.ObjectType", "subscribe_*"): ("any_field", ""),
    ("graphene.types.interface.Interface", "resolve_*"): ("any_field", ""),
    ("discord.client.Client", "on_*"): ("any_name", ""),
    ("ninja.schema.Schema", "resolve_*"): ("any_field", ""),
    ("ninja.filter_schema.FilterSchema", "filter_*"): ("any_field", ""),
    ("django_tables2.tables.Table", "render_*"): ("any_field", ""),
    ("django_tables2.tables.Table", "value_*"): ("any_field", ""),
    ("django_tables2.tables.Table", "order_*"): ("any_field", ""),
    ("haystack.indexes.SearchIndex", "prepare_*"): ("any_field", ""),
    ("statemachine.statemachine.StateChart", "before_*"): ("any_name", ""),
    ("statemachine.statemachine.StateChart", "on_*"): ("any_name", ""),
    ("statemachine.statemachine.StateChart", "after_*"): ("any_name", ""),
}

DJANGO, DRF, PYTHON = "https://docs.djangoproject.com/en/5.2/", "https://www.django-rest-framework.org/api-guide/", "https://docs.python.org/3/library/"
FLASK, CELERY = "https://flask.palletsprojects.com/en/stable/api/", "https://docs.celeryq.dev/en/stable/userguide/"
FASTAPI, PYDANTIC = "https://fastapi.tiangolo.com/", "https://docs.pydantic.dev/latest/concepts/"
SQLALCHEMY, PYTEST, CLICK = "https://docs.sqlalchemy.org/en/20/", "https://docs.pytest.org/en/stable/", "https://click.palletsprojects.com/en/stable/"
# Decorators: (page, what the library does with the function, the decorators). An empty text: it only wraps the function or notes something at it.
# «=task» and «=fixture»: framework_calls.py asks who sends the task and which test asks for the fixture. A star stands for any name.
REGISTERING = [
    (PYTHON + "atexit.html", "runs it at the end of the program", "atexit.register"),
    (PYTHON + "functools.html#functools.singledispatch", "runs it for a type of the first argument", "functools.singledispatch.register functools.singledispatchmethod.register"),
    (PYTHON + "unittest.html", "", "unittest.skip unittest.skipIf unittest.skipUnless unittest.expectedFailure unittest.mock.patch unittest.mock.patch.*"),
    (PYTHON + "asyncio.html", "", "contextlib.contextmanager contextlib.asynccontextmanager dataclasses.dataclass enum.property enum.member enum.nonmember"),
    (DJANGO + "topics/signals/", "connects it with a signal", "django.dispatch.receiver django.dispatch.dispatcher.Signal.connect"),
    (DJANGO + "howto/custom-template-tags/", "makes a tag or a filter for templates",
     "django.template.library.Library.filter django.template.library.Library.simple_tag django.template.library.Library.simple_block_tag "
     "django.template.library.Library.inclusion_tag django.template.library.Library.tag "
     "django.template.defaulttags.register.* django.template.defaultfilters.register.*"),
    (DJANGO + "topics/checks/", "runs it with the system checks", "django.core.checks.register django.core.checks.registry.register"),
    (DJANGO + "topics/testing/tools/", "", "django.test.override_settings django.test.utils.override_settings django.test.modify_settings django.test.tag "
     "django.test.utils.tag django.test.skipUnlessDBFeature django.test.skipIfDBFeature django.test.skipUnlessAnyDBFeature django.test.utils.isolate_apps "
     "django.test.utils.override_script_prefix django.test.utils.ignore_warnings"),
    (DJANGO + "topics/http/decorators/", "",
     "django.views.decorators.http.* django.views.decorators.csrf.* django.views.decorators.cache.* django.views.decorators.gzip.* django.views.decorators.vary.* "
     "django.views.decorators.clickjacking.* django.views.decorators.debug.* django.views.decorators.common.* django.contrib.auth.decorators.* "
     "django.contrib.admin.views.decorators.* django.utils.decorators.* django.contrib.admin.display django.contrib.admin.action django.db.transaction.* "
     "django.utils.functional.keep_lazy django.utils.functional.keep_lazy_text django.utils.functional.classproperty django.utils.html.html_safe "
     "django.template.defaultfilters.stringfilter django.utils.deconstruct.deconstructible django.utils.translation.override django.utils.timezone.override"),
    (DRF + "viewsets/#marking-extra-actions-for-routing", "makes a route of it", "rest_framework.decorators.action rest_framework.decorators.detail_route "
     "rest_framework.decorators.list_route"),
    (DRF + "views/#api-policy-decorators", "", "rest_framework.decorators.*"),
    ("https://drf-spectacular.readthedocs.io/en/latest/drf_spectacular.html", "", "drf_spectacular.utils.*"),
    ("https://django-filter.readthedocs.io/en/stable/ref/filterset.html", "", "django_filters.*"),
    ("https://django-import-export.readthedocs.io/en/stable/", "", "import_export.*"),
    ("https://asgi.readthedocs.io/en/latest/", "", "asgiref.sync.sync_to_async asgiref.sync.async_to_sync asgiref.sync.*"),
    (CELERY + "tasks.html", "=task", "celery.shared_task celery.app.shared_task celery.app.base.Celery.task celery.current_app.task celery.task celery.task.task"),
    (CELERY + "signals.html", "runs it at its signal", "celery.signals.*.connect celery.app.base.Celery.*.connect celery.utils.dispatch.signal.Signal.connect"),
    (FASTAPI + "reference/apirouter/", "makes a route or a handler of it",
     " ".join("fastapi.{}.{}".format(owner, name) for owner in ("applications.FastAPI", "routing.APIRouter") for name in (
         "get post put patch delete head options trace api_route route websocket websocket_route on_event middleware exception_handler").split())),
    ("https://www.starlette.io/", "makes a route or a handler of it",
     "starlette.applications.Starlette.route starlette.applications.Starlette.websocket_route starlette.applications.Starlette.on_event "
     "starlette.applications.Starlette.middleware starlette.applications.Starlette.exception_handler starlette.routing.Router.route "
     "starlette.routing.Router.websocket_route starlette.routing.Router.on_event"),
    ("https://www.starlette.io/authentication/", "", "starlette.authentication.requires"),
    (PYDANTIC + "validators/", "runs it when it checks or writes the data",
     "pydantic.field_validator pydantic.model_validator pydantic.validator pydantic.root_validator pydantic.field_serializer pydantic.model_serializer pydantic.computed_field "
     "pydantic.functional_validators.* pydantic.functional_serializers.* pydantic.class_validators.* pydantic.v1.validator pydantic.v1.root_validator"),
    (PYDANTIC + "validation_decorator/", "", "pydantic.validate_call pydantic.validate_arguments pydantic.with_config pydantic.dataclasses.dataclass"),
    (SQLALCHEMY + "core/event.html", "runs it at its event", "sqlalchemy.event.listens_for sqlalchemy.event.api.listens_for sqlalchemy.ext.compiler.compiles "
     "sqlalchemy.orm.validates sqlalchemy.orm.reconstructor sqlalchemy.orm.mapper.validates sqlalchemy.orm.mapper.reconstructor"),
    (SQLALCHEMY + "orm/declarative_mixins.html", "reads it when it maps the class", "sqlalchemy.orm.declared_attr sqlalchemy.orm.declared_attr.directive "
     "sqlalchemy.orm.declared_attr.cascading sqlalchemy.ext.declarative.declared_attr sqlalchemy.orm.decl_api.declared_attr"),
    (SQLALCHEMY + "orm/extensions/hybrid.html", "", "sqlalchemy.ext.hybrid.hybrid_property sqlalchemy.ext.hybrid.hybrid_method sqlalchemy.ext.hybrid.*"),
    (FLASK, "makes a route or a handler of it",
     " ".join("flask.sansio.scaffold.Scaffold." + name for name in (
         "route get post put patch delete endpoint before_request after_request teardown_request context_processor url_value_preprocessor url_defaults errorhandler").split())
     + " " + " ".join("flask.sansio.app.App." + name for name in "template_filter template_test template_global teardown_appcontext shell_context_processor".split())
     + " " + " ".join("flask.sansio.blueprints.Blueprint." + name for name in (
         "app_template_filter app_template_test app_template_global before_app_request after_app_request teardown_app_request app_context_processor app_errorhandler "
         "app_url_value_preprocessor app_url_defaults").split())),
    (CLICK + "commands-and-groups/", "makes a command of the program", "flask.Flask.cli.command flask.Flask.cli.group flask.Blueprint.cli.command flask.Blueprint.cli.group "
     "flask.sansio.app.App.cli.command flask.cli.AppGroup.command flask.cli.AppGroup.group click.core.Group.command click.core.Group.group click.core.Group.result_callback "
     "typer.main.Typer.command typer.main.Typer.callback"),
    (CLICK + "options/", "", "click.* flask.cli.with_appcontext flask.stream_with_context flask.copy_current_request_context"),
    ("https://docs.aiohttp.org/en/stable/web_reference.html", "makes a route or a handler of it",
     " ".join("aiohttp.web_routedef.RouteTableDef." + name for name in "route get post put patch delete head options view".split())),
    ("https://docs.aiohttp.org/en/stable/web_advanced.html", "", "aiohttp.web.middleware aiohttp.web_middlewares.middleware"),
    ("https://www.tornadoweb.org/en/stable/", "", "tornado.gen.coroutine tornado.web.*"),
    ("https://marshmallow.readthedocs.io/en/latest/marshmallow.decorators.html", "runs it when it reads or writes the data",
     "marshmallow.pre_load marshmallow.post_load marshmallow.pre_dump marshmallow.post_dump marshmallow.validates marshmallow.validates_schema marshmallow.decorators.*"),
    ("https://www.attrs.org/en/stable/examples.html", "runs it when it makes the object", "attr.*.validator attr.*.default attrs.*.validator attrs.*.default"),
    ("https://tenacity.readthedocs.io/", "", "tenacity.*"),
    ("https://cachetools.readthedocs.io/", "", "cachetools.*"),
    ("https://pypi.org/project/Deprecated/", "", "deprecated.* deprecated.sphinx.*"),
    ("https://wrapt.readthedocs.io/", "", "wrapt.*"),
    ("https://typing-extensions.readthedocs.io/", "", "typing_extensions.*"),
    ("https://jinja.palletsprojects.com/en/stable/api/", "", "jinja2.pass_context jinja2.pass_environment jinja2.pass_eval_context jinja2.*"),
    ("https://nox.thea.codes/en/stable/", "runs it as a session", "nox.session"),
    (PYTEST + "reference/fixtures.html", "=fixture", "pytest.fixture pytest.yield_fixture _pytest.fixtures.fixture pytest_asyncio.fixture pytest_asyncio.plugin.fixture"),
    (PYTEST + "how-to/writing_hook_functions.html", "runs it as a hook", "pytest.hookimpl"),
    (PYTEST + "how-to/mark.html", "", "pytest.mark.*"),
    ("https://factoryboy.readthedocs.io/en/stable/reference.html", "runs it when it makes an object",
     "factory.lazy_attribute factory.lazy_attribute_sequence factory.sequence factory.post_generation factory.iterator factory.container_attribute factory.helpers.*"),
    ("https://factoryboy.readthedocs.io/en/stable/orms.html", "", "factory.django.mute_signals"),
    ("https://hypothesis.readthedocs.io/en/latest/", "", "hypothesis.* hypothesis.strategies.composite"),
    ("https://hypothesis.readthedocs.io/en/latest/stateful.html", "runs it as a step of the state machine",
     "hypothesis.stateful.rule hypothesis.stateful.invariant hypothesis.stateful.initialize hypothesis.stateful.precondition"),
    ("https://github.com/spulec/freezegun", "", "freezegun.*"), ("https://github.com/getsentry/responses", "", "responses.*"),
    ("https://lundberg.github.io/respx/", "", "respx.*"), ("https://time-machine.readthedocs.io/", "", "time_machine.*"), ("https://mock.readthedocs.io/", "", "mock.*"),
    ("https://www.structlog.org/", "", "structlog.*"),
    ("https://prometheus.github.io/client_python/", "", "prometheus_client.metrics.*.time prometheus_client.metrics.*.count_exceptions"),
]
HTTP = "get post put patch delete head options"
# Libraries that are not installed here, in the lines of the data file: from the sources and pages named with each of them. «unknown.base»: the page
# does not say every name of the class, so nobody may be told that the library does not call another one
UNSEEN = {
    # https://raw.githubusercontent.com/django/channels/main/channels/consumer.py .../generic/websocket.py .../generic/http.py .../middleware.py
    # https://channels.readthedocs.io/en/latest/topics/databases.html
    "channels": ("channels", """:channels.consumer
AsyncConsumer||_sync as_asgi base_send channel_layer channel_layer_alias channel_name channel_receive dispatch scope send
SyncConsumer|AsyncConsumer|
:channels.generic.websocket
WebsocketConsumer|channels.consumer.SyncConsumer|accept close connect disconnect groups receive websocket_connect websocket_disconnect websocket_receive
AsyncWebsocketConsumer|channels.consumer.AsyncConsumer|accept close connect disconnect groups receive websocket_connect websocket_disconnect websocket_receive
JsonWebsocketConsumer|WebsocketConsumer|decode_json encode_json receive_json send_json
AsyncJsonWebsocketConsumer|AsyncWebsocketConsumer|decode_json encode_json receive_json send_json
:channels.generic.http
AsyncHttpConsumer|channels.consumer.AsyncConsumer|body disconnect handle http_disconnect http_request send_body send_headers send_response
:channels.middleware
BaseMiddleware||inner
@channels.db.database_sync_to_async|"""),
    # https://raw.githubusercontent.com/vitalik/django-ninja/master/ninja/main.py .../router.py .../security/ .../pagination.py
    # https://raw.githubusercontent.com/vitalik/django-ninja/master/ninja/schema.py .../orm/metaclass.py .../filter_schema.py
    "django-ninja": ("ninja", """:ninja.schema
Schema|pydantic.main.BaseModel|_run_root_validator dict from_orm json_schema model_config schema
:ninja.orm.metaclass
ModelSchema|ninja.schema.Schema|
:ninja.filter_schema
FilterSchema|ninja.schema.Schema|_connect_fields _get_field_expression_connector _get_field_ignore_none _get_field_q_expression _get_filter_lookup \
_get_from_deprecated_field_extra _resolve_field_expression custom_expression filter get_filter_expression
:ninja.main
NinjaAPI||
:ninja.router
Router||
:ninja.security.base
AuthBase|abc.ABC|authenticate openapi_type
:ninja.security.http
HttpAuthBase|ninja.security.base.AuthBase|
HttpBearer|HttpAuthBase|header openapi_scheme
HttpBasicAuth|HttpAuthBase|decode_authorization header openapi_scheme
:ninja.security.apikey
APIKeyBase|ninja.security.base.AuthBase|_get_key param_name
APIKeyQuery|APIKeyBase|openapi_in
APIKeyCookie|APIKeyBase|openapi_in
APIKeyHeader|APIKeyBase|openapi_in
:ninja.pagination
PaginationBase|abc.ABC|Input InputSource Output _items_count items_attribute paginate_queryset pass_parameter
AsyncPaginationBase|PaginationBase|_aitems_count apaginate_queryset
@ninja.pagination.paginate|
""" + "\n".join("@ninja.{}.{}|makes a route or a handler of it".format(owner, name) for owner in ("main.NinjaAPI", "router.Router")
                for name in "get post put patch delete api_operation webhook exception_handler".split())),
    # https://eadwincode.github.io/django-ninja-extra/api_controller/api_controller_route/
    "django-ninja-extra": ("ninja_extra", "\n".join("@ninja_extra.{}|makes a route of it".format(name) for name in (
        "http_get http_post http_put http_patch http_delete http_generic route.get route.post route.put route.patch route.delete route.generic").split())),
    # https://huey.readthedocs.io/en/latest/api.html https://huey.readthedocs.io/en/latest/contrib.html
    "huey": ("huey", "\n".join("@{}|{}".format(owner + name, text) for owner in ("huey.contrib.djhuey.", "*.") for text, names in (
        ("runs it by its schedule", "periodic_task db_periodic_task"), ("=task", "task db_task context_task on_commit_task"),
        ("runs it at its signal", "signal on_startup on_shutdown pre_execute post_execute"), ("", "lock_task")) for name in names.split())),
    # https://apscheduler.readthedocs.io/en/3.x/modules/schedulers/base.html
    "apscheduler": ("apscheduler", "@*.scheduled_job|runs it by its schedule"),
    # https://dramatiq.io/reference.html
    "dramatiq": ("dramatiq", """:dramatiq.middleware
Middleware||actor_options forks before_ack after_ack before_nack after_nack before_declare_actor after_declare_actor before_declare_queue after_declare_queue \
after_declare_delay_queue before_enqueue after_enqueue before_delay_message before_process_message after_process_message after_skip_message after_process_boot \
before_worker_boot after_worker_boot before_worker_shutdown after_worker_shutdown after_consumer_thread_boot before_consumer_thread_shutdown \
after_worker_thread_boot before_worker_thread_shutdown
@dramatiq.actor|=task"""),
    # https://docs.graphene-python.org/en/latest/types/objecttypes/ https://docs.graphene-python.org/projects/django/en/latest/queries/ .../mutations/
    "graphene": ("graphene graphene_django", """:graphene.types.objecttype
ObjectType||is_type_of
:graphene.types.interface
Interface||resolve_type
:graphene.types.union
Union||resolve_type
:graphene.types.mutation
Mutation|graphene.types.objecttype.ObjectType|Arguments Field Output mutate
:graphene.relay.mutation
ClientIDMutation|graphene.types.mutation.Mutation|Input mutate_and_get_payload
:graphene.relay.node
Node|graphene.types.interface.Interface|get_node get_node_from_global_id to_global_id
:graphene_django.types
DjangoObjectType|graphene.types.objecttype.ObjectType|get_node get_queryset
:graphene_django.rest_framework.mutation
SerializerMutation|graphene.relay.mutation.ClientIDMutation|get_serializer_kwargs perform_mutate
:graphene_django.forms.mutation
DjangoFormMutation|graphene.relay.mutation.ClientIDMutation|get_form get_form_kwargs perform_mutate
DjangoModelFormMutation|graphene.relay.mutation.ClientIDMutation|get_form get_form_kwargs perform_mutate"""),
    # https://strawberry.rocks/docs/types/resolvers https://strawberry.rocks/docs/guides/permissions
    "strawberry": ("strawberry", """:strawberry.permission
BasePermission||error_class error_extensions has_permission message on_unauthorized
@strawberry.field|makes a field of it
@strawberry.mutation|makes a field of it
@strawberry.subscription|makes a field of it"""),
    # https://flask-login.readthedocs.io/en/latest/
    "flask-login": ("flask_login", ":flask_login.mixins\nUserMixin||get_id is_active is_anonymous is_authenticated\nAnonymousUserMixin||get_id is_active is_anonymous is_authenticated\n"
                    "@flask_login.login_required|\n@flask_login.fresh_login_required|\n"
                    + "\n".join("@flask_login.LoginManager.{}|calls it for the user of a request".format(name) for name in (
                        "user_loader request_loader unauthorized_handler needs_refresh_handler").split())),
    # https://flask-restx.readthedocs.io/en/latest/api.html
    "flask-restx": ("flask_restx", ":flask_restx.resource\nResource|unknown.base|{} dispatch_request method_decorators validate_payload\n".format(HTTP) + "\n".join(
        "@flask_restx.{}.{}|{}".format(owner, name, text) for owner in ("Api", "Namespace") for text, names in (
            ("makes a handler of it", "errorhandler documentation representation route"), ("", "doc response param header deprecated hide produces vendor expect marshal_with marshal_list_with"))
        for name in names.split()) + "\n@flask_restx.marshal_with|"),
    # https://discordpy.readthedocs.io/en/stable/api.html .../ext/commands/api.html .../interactions/api.html .../ext/tasks/index.html
    "discord": ("discord", """:discord.client
Client|unknown.base|before_identify_hook on_error setup_hook
:discord.ext.commands.bot
Bot|discord.client.Client|on_command_error
:discord.ext.commands.cog
Cog|unknown.base|bot_check bot_check_once cog_after_invoke cog_app_command_error cog_before_invoke cog_check cog_command_error cog_load cog_unload interaction_check
:discord.ui.view
View|unknown.base|interaction_check on_error on_timeout
:discord.ui.modal
Modal|discord.ui.view.View|on_submit
""" + "\n".join("@{}|{}".format(name, text) for text, names in (
        ("makes a command of it", "discord.ext.commands.command discord.ext.commands.group discord.ext.commands.hybrid_command discord.ext.commands.hybrid_group "
         "discord.app_commands.command discord.app_commands.context_menu *.command *.group *.hybrid_command *.hybrid_group *.context_menu"),
        ("runs it at its event", "*.event *.listen discord.ext.commands.Cog.listener *.listener *.error *.autocomplete *.before_loop *.after_loop *.check *.before_invoke *.after_invoke"),
        ("shows it as a part of the message", "discord.ui.button discord.ui.select"),
        ("", "discord.ext.commands.* discord.app_commands.* discord.ext.tasks.loop")) for name in names.split())),
    # https://docs.locust.io/en/stable/api.html
    "locust": ("locust", """:locust.user.users
User|unknown.base|context on_start on_stop tasks wait_time
HttpUser|User|
:locust.user.task
TaskSet|unknown.base|on_start on_stop tasks wait_time
SequentialTaskSet|TaskSet|
:locust.shape
LoadTestShape|unknown.base|tick
@locust.task|runs it for a user of the test
@locust.tag|
@locust.events.*.add_listener|runs it at its event"""),
    # https://docs.wagtail.org/en/stable/reference/hooks.html
    "wagtail": ("wagtail", "@wagtail.hooks.register|runs it at its hook\n@wagtail.core.hooks.register|runs it at its hook\n"
                # https://docs.wagtail.org/en/stable/reference/contrib/routablepage.html
                "@wagtail.contrib.routable_page.models.path|makes a view of it\n@wagtail.contrib.routable_page.models.re_path|makes a view of it\n"
                "@wagtail.contrib.routable_page.models.route|makes a view of it"),
    # https://docs.aiogram.dev/en/latest/dispatcher/router.html https://docs.aiogram.dev/en/latest/dispatcher/filters/index.html
    "aiogram": ("aiogram", "\n".join("@*.{}|makes a handler of it".format(name) for name in (
        "message edited_message channel_post edited_channel_post inline_query chosen_inline_result callback_query shipping_query pre_checkout_query poll poll_answer "
        "my_chat_member chat_member chat_join_request message_reaction errors error update").split())),
    # https://raw.githubusercontent.com/modelcontextprotocol/python-sdk/v1.x/README.md .../v1.x/docs/server.md .../v1.x/docs/low-level-server.md
    # https://raw.githubusercontent.com/modelcontextprotocol/python-sdk/v1.x/src/mcp/server/fastmcp/server.py
    # https://raw.githubusercontent.com/modelcontextprotocol/python-sdk/main/README.md
    "mcp": ("mcp", "\n".join("@*.{}|gives it to the clients of the server".format(name) for name in (
        "tool resource prompt completion custom_route list_tools call_tool list_prompts get_prompt list_resources subscribe_resource unsubscribe_resource set_logging_level").split())),
    # https://gofastmcp.com/servers/tools https://gofastmcp.com/servers/resources https://gofastmcp.com/servers/prompts https://gofastmcp.com/servers/middleware
    "fastmcp": ("fastmcp", """:fastmcp.server.middleware
Middleware|unknown.base|on_message on_request on_notification on_call_tool on_read_resource on_get_prompt on_list_tools on_list_resources \
on_list_resource_templates on_list_prompts on_initialize on_discover check_resource_access
@*.tool|gives it to the clients of the server
@*.resource|gives it to the clients of the server
@*.prompt|gives it to the clients of the server"""),
    # https://doc.qt.io/qt-6/qwidget.html https://doc.qt.io/qt-6/qobject.html https://doc.qt.io/qt-6/qabstractitemmodel.html
    # https://doc.qt.io/qt-6/qstyleditemdelegate.html https://doc.qt.io/qt-6/qthread.html https://doc.qt.io/qt-6/qdialog.html https://doc.qt.io/qt-6/qmainwindow.html
    "qt": ("PyQt5 PyQt6 PySide2 PySide6 qtpy", """:qt
QObject|unknown.base|childEvent connectNotify customEvent disconnectNotify event eventFilter metaObject timerEvent
QWidget|QObject|actionEvent changeEvent closeEvent contextMenuEvent dragEnterEvent dragLeaveEvent dragMoveEvent dropEvent enterEvent focusInEvent \
focusNextPrevChild focusOutEvent hasHeightForWidth heightForWidth hideEvent initPainter inputMethodEvent inputMethodQuery keyPressEvent keyReleaseEvent leaveEvent \
metric minimumSizeHint mouseDoubleClickEvent mouseMoveEvent mousePressEvent mouseReleaseEvent moveEvent nativeEvent paintEngine paintEvent resizeEvent setVisible \
showEvent sizeHint tabletEvent wheelEvent
QDialog|QWidget|accept done exec open reject
QMainWindow|QWidget|createPopupMenu
QThread|QObject|run
QAbstractItemModel|QObject|buddy canDropMimeData canFetchMore clearItemData columnCount data dropMimeData fetchMore flags hasChildren headerData index insertColumns \
insertRows itemData match mimeData mimeTypes moveColumns moveRows multiData parent removeColumns removeRows resetInternalData revert roleNames rowCount setData \
setHeaderData setItemData sibling sort span submit supportedDragActions supportedDropActions
QAbstractItemDelegate|QObject|createEditor destroyEditor editorEvent helpEvent paint setEditorData setModelData sizeHint updateEditorGeometry
QStyledItemDelegate|QAbstractItemDelegate|displayText initStyleOption"""),
    # https://docs.pytorch.org/docs/stable/generated/torch.nn.Module.html
    "torch": ("torch", """:torch.nn.modules.module
Module|unknown.base|extra_repr forward get_extra_state set_extra_state train"""),
    # https://docs.langchain.com/oss/python/langchain/tools
    "langchain": ("langchain langchain_core", """@langchain.tools.tool|makes a tool for the model of it
@langchain_core.tools.tool|makes a tool for the model of it
@langchain.agents.tool|makes a tool for the model of it"""),
    # https://raw.githubusercontent.com/jazzband/django-model-utils/master/model_utils/models.py
    "django-model-utils": ("model_utils", """:model_utils.models
TimeStampedModel|django.db.models.base.Model|created modified
TimeFramedModel|django.db.models.base.Model|start end
StatusModel|django.db.models.base.Model|status status_changed
SoftDeletableModel|django.db.models.base.Model|is_removed
UUIDModel|django.db.models.base.Model|id"""),
    # https://raw.githubusercontent.com/iMerica/dj-rest-auth/master/dj_rest_auth/serializers.py .../registration/serializers.py .../views.py .../registration/views.py
    "dj-rest-auth": ("dj_rest_auth", """:dj_rest_auth.serializers
LoginSerializer|rest_framework.serializers.Serializer|_validate_email _validate_username _validate_username_email authenticate get_auth_user get_auth_user_using_allauth \
get_auth_user_using_orm validate_auth_user_status validate_email_verification_status
TokenSerializer|rest_framework.serializers.ModelSerializer|
UserDetailsSerializer|rest_framework.serializers.ModelSerializer|
JWTSerializer|rest_framework.serializers.Serializer|get_user
JWTSerializerWithExpiration|JWTSerializer|
PasswordResetSerializer|rest_framework.serializers.Serializer|get_email_options password_reset_form_class validate_email
PasswordResetConfirmSerializer|rest_framework.serializers.Serializer|custom_validation
PasswordChangeSerializer|rest_framework.serializers.Serializer|custom_validation validate_old_password
:dj_rest_auth.registration.serializers
SocialAccountSerializer|rest_framework.serializers.ModelSerializer|
SocialLoginSerializer|rest_framework.serializers.Serializer|_get_request get_social_login post_signup set_callback_url
RegisterSerializer|rest_framework.serializers.Serializer|custom_signup get_cleaned_data save validate_email validate_password1 validate_username
VerifyEmailSerializer|rest_framework.serializers.Serializer|
:dj_rest_auth.views
LoginView|rest_framework.generics.GenericAPIView|get_response get_response_serializer login process_login
LogoutView|rest_framework.views.APIView|logout
UserDetailsView|rest_framework.generics.RetrieveUpdateAPIView|
PasswordResetView|rest_framework.generics.GenericAPIView|
PasswordResetConfirmView|rest_framework.generics.GenericAPIView|
PasswordChangeView|rest_framework.generics.GenericAPIView|
:dj_rest_auth.registration.views
RegisterView|rest_framework.generics.CreateAPIView|get_response_data
SocialLoginView|dj_rest_auth.views.LoginView|
SocialConnectView|dj_rest_auth.views.LoginView|"""),
    # https://raw.githubusercontent.com/mozilla/mozilla-django-oidc/main/mozilla_django_oidc/auth.py
    "mozilla-django-oidc": ("mozilla_django_oidc", """:mozilla_django_oidc.auth
OIDCAuthenticationBackend|django.contrib.auth.backends.ModelBackend|_verify_jws authenticate create_user describe_user_by_claims filter_users_by_claims get_or_create_user \
get_payload_data get_settings get_token get_user get_userinfo get_username raise_token_response_error retrieve_matching_jwk store_tokens update_user verify_claims verify_token"""),
    # https://django-tables2.readthedocs.io/en/latest/pages/custom-data.html https://django-tables2.readthedocs.io/en/latest/pages/ordering.html
    # https://raw.githubusercontent.com/jieter/django-tables2/master/django_tables2/tables.py
    "django-tables2": ("django_tables2", """:django_tables2.tables
Table|unknown.base|before_render get_bottom_pinned_data get_column_class_names get_top_pinned_data
=django_tables2.Table|django_tables2.tables.Table"""),
    # https://django-haystack.readthedocs.io/en/latest/searchindex_api.html
    "django-haystack": ("haystack", """:haystack.indexes
SearchIndex|unknown.base|build_queryset get_content_field get_model get_updated_field index_queryset load_all_queryset prepare read_queryset should_update
ModelSearchIndex|SearchIndex|"""),
    # https://behave.readthedocs.io/en/latest/tutorial/ https://behave.readthedocs.io/en/latest/api/
    "behave": ("behave", "\n".join("@behave.{}|{}".format(name, text) for text, names in (
        ("runs it as a step of a scenario", "given when then step Given When Then Step"), ("", "fixture fixture.fixture")) for name in names.split())),
    # https://docs.pyinvoke.org/en/stable/getting-started.html
    "invoke": ("invoke", "@invoke.task|makes a command of it"),
    # https://python-statemachine.readthedocs.io/en/latest/actions.html
    "python-statemachine": ("statemachine", """:statemachine.statemachine
StateChart|unknown.base|after_transition before_transition on_enter_state on_exit_state on_invoke_state on_transition prepare_event
StateMachine|StateChart|
=statemachine.StateChart|statemachine.statemachine.StateChart
=statemachine.StateMachine|statemachine.statemachine.StateMachine"""),
    # https://six.readthedocs.io/
    "six": ("six", "@six.python_2_unicode_compatible|\n@six.add_metaclass|\n@six.wraps|"),
    # https://raw.githubusercontent.com/deschler/django-modeltranslation/master/modeltranslation/admin.py .../translator.py .../decorators.py
    "django-modeltranslation": ("modeltranslation", """:modeltranslation.admin
TranslationBaseModelAdmin|django.contrib.admin.options.BaseModelAdmin|_exclude_original_fields _get_declared_fieldsets _get_fieldsets_post_form_or_formset \
_get_fieldsets_pre_form_or_formset _get_form_or_formset _get_widget_from_field _patch_fieldsets _patch_prepopulated_fields patch_translation_field replace_orig_field
TranslationAdmin|TranslationBaseModelAdmin,django.contrib.admin.options.ModelAdmin|_group_fieldsets _patch_list_editable
TranslationInlineModelAdmin|TranslationBaseModelAdmin,django.contrib.admin.options.InlineModelAdmin|
TranslationTabularInline|TranslationInlineModelAdmin,django.contrib.admin.options.TabularInline|
TranslationStackedInline|TranslationInlineModelAdmin,django.contrib.admin.options.StackedInline|
TranslationGenericTabularInline|TranslationInlineModelAdmin,django.contrib.contenttypes.admin.GenericTabularInline|
TranslationGenericStackedInline|TranslationInlineModelAdmin,django.contrib.contenttypes.admin.GenericStackedInline|
TabbedDjangoJqueryTranslationAdmin|TranslationAdmin|
TabbedExternalJqueryTranslationAdmin|TranslationAdmin|
TabbedTranslationAdmin|TranslationAdmin|
:modeltranslation.translator
TranslationOptions|unknown.base|_check_languages add_translation_field get_field_names update validate"""),
    # https://raw.githubusercontent.com/theatlantic/django-nested-admin/master/nested_admin/nested.py
    "django-nested-admin": ("nested_admin", """:nested_admin.nested
NestedModelAdminMixin||_create_formsets _djn_js_deps get_inline_formsets media render_change_form
NestedInlineModelAdminMixin||_get_formsets get_formset get_formsets get_formsets_with_inlines get_inline_instances
NestedModelAdmin|NestedModelAdminMixin,django.contrib.admin.options.ModelAdmin|
NestedInlineModelAdmin|NestedInlineModelAdminMixin,django.contrib.admin.options.InlineModelAdmin|
NestedStackedInline|NestedInlineModelAdminMixin,django.contrib.admin.options.InlineModelAdmin|
NestedTabularInline|NestedInlineModelAdminMixin,django.contrib.admin.options.InlineModelAdmin|
NestedGenericInlineModelAdmin|NestedInlineModelAdminMixin,django.contrib.contenttypes.admin.GenericInlineModelAdmin|
NestedGenericStackedInline|NestedInlineModelAdminMixin,django.contrib.contenttypes.admin.GenericInlineModelAdmin|
NestedGenericTabularInline|NestedInlineModelAdminMixin,django.contrib.contenttypes.admin.GenericInlineModelAdmin|"""),
    # https://raw.githubusercontent.com/etianen/django-reversion/master/reversion/admin.py .../reversion/revisions.py
    "django-reversion": ("reversion", """:reversion.admin
VersionAdmin|django.contrib.admin.options.ModelAdmin|_reversion_autoregister _reversion_get_template_list _reversion_introspect_inline_admin \
_reversion_order_version_queryset _reversion_revisionform_view create_revision get_version_ordering recover_view recoverlist_view reversion_register revision_view
@reversion.create_revision|
@reversion.revisions.create_revision|"""),
    # https://raw.githubusercontent.com/django-commons/django-simple-history/master/simple_history/admin.py
    "django-simple-history": ("simple_history", """:simple_history.admin
SimpleHistoryAdmin|django.contrib.admin.options.ModelAdmin|content_type_model_cls enforce_history_permissions get_historical_record_context_helper get_history_list_display \
get_history_queryset has_change_history_permission has_view_history_or_change_history_permission has_view_history_permission history_form_view history_form_view_title \
history_view_title render_history_view revert_disabled set_history_delta_changes"""),
    # https://raw.githubusercontent.com/lazybird/django-solo/master/solo/admin.py .../solo/models.py
    "django-solo": ("solo", """:solo.admin
SingletonModelAdmin|django.contrib.admin.options.ModelAdmin|singleton_instance_id
:solo.models
SingletonModel|django.db.models.base.Model|aget_solo clear_cache get_cache_key get_solo set_to_cache"""),
    # https://raw.githubusercontent.com/django-mptt/django-mptt/main/mptt/admin.py .../mptt/models.py
    "django-mptt": ("mptt", """:mptt.admin
MPTTModelAdmin|django.contrib.admin.options.ModelAdmin|_replace_delete_selected delete_selected_tree
DraggableMPTTAdmin|MPTTModelAdmin|_build_tree_structure _move_node _tree_context get_data_before_update get_move_node_change_message indented_title move_node tree_actions
:mptt.models
MPTTModel|unknown.base,django.db.models.base.Model|get_ancestors get_children get_descendant_count get_descendants get_family get_leafnodes get_level get_next_sibling \
get_previous_sibling get_root get_siblings insert_at is_ancestor_of is_child_node is_descendant_of is_leaf_node is_root_node move_to"""),
    # https://raw.githubusercontent.com/jazzband/django-polymorphic/master/src/polymorphic/models.py
    "django-polymorphic": ("polymorphic", """:polymorphic.models
PolymorphicModel|django.db.models.base.Model|get_real_concrete_instance_class get_real_concrete_instance_class_id get_real_instance get_real_instance_class \
polymorphic_primary_key_name pre_save_polymorphic translate_polymorphic_Q_object"""),
    # https://raw.githubusercontent.com/beda-software/drf-writable-nested/master/drf_writable_nested/serializers.py .../mixins.py
    "drf-writable-nested": ("drf_writable_nested", """:drf_writable_nested.mixins
BaseNestedModelSerializer|rest_framework.serializers.ModelSerializer|_extract_related_pks _extract_relations _get_generic_lookup _get_related_field _get_related_pk \
_get_save_kwargs _get_serializer_for_field _prefetch_related_instances update_or_create_direct_relations update_or_create_reverse_relations
NestedCreateMixin|BaseNestedModelSerializer|
NestedUpdateMixin|BaseNestedModelSerializer|delete_reverse_relations_if_need perform_nested_delete_or_update
UniqueFieldsMixin|rest_framework.serializers.ModelSerializer|_validate_unique_fields
:drf_writable_nested.serializers
WritableNestedModelSerializer|drf_writable_nested.mixins.NestedCreateMixin,drf_writable_nested.mixins.NestedUpdateMixin|"""),
    # https://raw.githubusercontent.com/jsocol/django-ratelimit/main/django_ratelimit/decorators.py
    "django-ratelimit": ("django_ratelimit ratelimit", "@django_ratelimit.decorators.ratelimit|\n@ratelimit.decorators.ratelimit|"),
    # https://raw.githubusercontent.com/unfoldadmin/django-unfold/main/src/unfold/decorators.py
    # https://raw.githubusercontent.com/unfoldadmin/django-unfold/main/src/unfold/admin/base.py
    "django-unfold": ("unfold", """:unfold.admin.base
ModelAdmin|unknown.base,django.contrib.admin.options.ModelAdmin|_path_from_custom_url action_checkbox action_form change_form_after_template change_form_before_template \
change_form_outer_after_template change_form_outer_before_template checks_class custom_urls get_custom_urls hide_ordering_field list_after_template list_before_template \
list_disable_select_all list_filter_options list_filter_sheet list_filter_submit list_fullwidth ordering_field readonly_preprocess_fields show_add_link warn_unsaved_form
BaseInlineMixin||collapsible formfield_overrides hide_ordering_field ordering_field per_page readonly_preprocess_fields show_count show_title tab
TabularInline|unknown.base,BaseInlineMixin,django.contrib.admin.options.TabularInline|
StackedInline|unknown.base,BaseInlineMixin,django.contrib.admin.options.StackedInline|
GenericTabularInline|unknown.base,BaseInlineMixin,django.contrib.contenttypes.admin.GenericTabularInline|
GenericStackedInline|unknown.base,BaseInlineMixin,django.contrib.contenttypes.admin.GenericStackedInline|
@unfold.decorators.action|
@unfold.decorators.display|"""),
    # https://raw.githubusercontent.com/jazzband/django-configurations/master/configurations/base.py .../configurations/utils.py
    "django-configurations": ("configurations", """:configurations.base
Configuration||DOTENV DOTENV_LOADED load_dotenv post_setup pre_setup setup"""),
    # https://raw.githubusercontent.com/openwisp/django-rest-framework-gis/master/rest_framework_gis/serializers.py
    "djangorestframework-gis": ("rest_framework_gis", """:rest_framework_gis.serializers
GeoModelSerializer|rest_framework.serializers.ModelSerializer|
GeoFeatureModelListSerializer|rest_framework.serializers.ListSerializer|
GeoFeatureModelSerializer|rest_framework.serializers.ModelSerializer|get_properties many_init unformat_geojson"""),
    # https://raw.githubusercontent.com/rsinger86/drf-flex-fields/master/rest_flex_fields/serializers.py .../views.py
    "drf-flex-fields": ("rest_flex_fields", """:rest_flex_fields.serializers
FlexFieldsSerializerMixin||_contains_wildcard_value _expandable_fields _get_expanded_field_names _get_fields_names_to_remove _get_permitted_expands_from_query_param \
_get_query_param_value _get_serializer_class_from_lazy_string _import_serializer_class _make_expanded_field_serializer _should_field_exist _split_expand_field \
_validate_expansion_depth _validate_recursive_expansion apply_flex_fields expandable_fields expansion_depth_exceeded get_fields get_maximum_expansion_depth \
get_recursive_expansion_permitted maximum_expansion_depth recursive_expansion_not_permitted recursive_expansion_permitted to_representation
FlexFieldsModelSerializer|FlexFieldsSerializerMixin,rest_framework.serializers.ModelSerializer|
:rest_flex_fields.views
FlexFieldsMixin||get_serializer_context permit_list_expands
FlexFieldsModelViewSet|FlexFieldsMixin,rest_framework.viewsets.ModelViewSet|"""),
    # https://raw.githubusercontent.com/yourlabs/django-autocomplete-light/master/src/dal/views.py .../src/dal_select2/views.py
    "django-autocomplete-light": ("dal dal_select2", """:dal.views
ViewMixin||dispatch forwarded http_method_allowed q
BaseQuerySetView|ViewMixin,django.views.generic.list.BaseListView|_construct_search _post _should_show_create case_sensitive_create create_field create_object \
get_result_label get_result_value get_search_fields get_search_results get_selected_result_label has_add_permission has_more lookup_needs_distinct model_field_name \
search_fields split_words template validate validate_create
:dal_select2.views
Select2ViewMixin||get_create_option get_results render_to_response
Select2QuerySetView|Select2ViewMixin,dal.views.BaseQuerySetView|post
Select2GroupQuerySetView|Select2QuerySetView|group_by_related related_field_name
Select2ListView|dal.views.ViewMixin,django.views.generic.base.View|autocomplete_results create get get_list post results
Select2GroupListView|Select2ListView|get_item_as_group
=dal.autocomplete.Select2QuerySetView|dal_select2.views.Select2QuerySetView
=dal.autocomplete.Select2GroupQuerySetView|dal_select2.views.Select2GroupQuerySetView
=dal.autocomplete.Select2ListView|dal_select2.views.Select2ListView
=dal.autocomplete.Select2GroupListView|dal_select2.views.Select2GroupListView"""),
    # https://raw.githubusercontent.com/django-extensions/django-extensions/main/django_extensions/db/models.py
    "django-extensions": ("django_extensions", """:django_extensions.db.models
TimeStampedModel|django.db.models.base.Model|created modified
TitleDescriptionModel|django.db.models.base.Model|description title
TitleSlugDescriptionModel|TitleDescriptionModel|slug
ActivatorModel|django.db.models.base.Model|ACTIVE_STATUS INACTIVE_STATUS STATUS_CHOICES activate_date deactivate_date status
ActivatorQuerySet|django.db.models.query.QuerySet|active inactive
ActivatorModelManager|django.db.models.manager.Manager|active inactive"""),
    # https://raw.githubusercontent.com/django-auth-ldap/django-auth-ldap/master/django_auth_ldap/backend.py
    "django-auth-ldap": ("django_auth_ldap", """:django_auth_ldap.backend
LDAPBackend||_ldap _settings authenticate authenticate_ldap_user default_settings django_to_ldap_username get_all_permissions get_group_permissions get_or_build_user \
get_user get_user_model has_module_perms has_perm ldap ldap_to_django_username populate_user settings settings_prefix supports_anonymous_user supports_inactive_user \
supports_object_permissions"""),
    # https://raw.githubusercontent.com/brack3t/django-braces/main/braces/views/_access.py
    "django-braces": ("braces", """:braces.views._access
AccessMixin||dispatch get_login_url get_redirect_field_name handle_no_permission login_url no_permissions_fail raise_exception redirect_field_name redirect_unauthenticated_users
LoginRequiredMixin|AccessMixin|
AnonymousRequiredMixin|AccessMixin|authenticated_redirect_url get_authenticated_redirect_url
PermissionRequiredMixin|AccessMixin|check_permissions get_permission_required object_level_permissions permission_required
MultiplePermissionsRequiredMixin|PermissionRequiredMixin|_check_permissions_attr _check_permissions_keys_set _check_perms_keys permissions
GroupRequiredMixin|AccessMixin|check_membership get_group_required group_required
UserPassesTestMixin|AccessMixin|get_test_func test_func
SuperuserRequiredMixin|AccessMixin|
StaffuserRequiredMixin|AccessMixin|
SSLRequiredMixin||_build_https_url dispatch raise_exception
RecentLoginRequiredMixin|LoginRequiredMixin|max_last_login_delta"""),
    # https://raw.githubusercontent.com/twisted/twisted/trunk/src/twisted/internet/defer.py
    "twisted": ("twisted", "@twisted.internet.defer.inlineCallbacks|"),
    # https://docs.disnake.dev/en/stable/api/ui.html
    "disnake": ("disnake", "\n".join("@disnake.ui.{}|makes a handler of it".format(name) for name in (
        "button string_select channel_select mentionable_select role_select user_select").split())),
    # https://drf-yasg.readthedocs.io/en/stable/drf_yasg.html
    # https://drf-yasg.readthedocs.io/en/stable/custom_spec.html
    "drf-yasg": ("drf_yasg", "!stands_on|rest_framework\n?ref_name swagger_schema swagger_schema_fields\n@drf_yasg.utils.swagger_auto_schema|\n@drf_yasg.utils.swagger_serializer_method|"),
}
