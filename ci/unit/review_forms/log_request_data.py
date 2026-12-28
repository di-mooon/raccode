"""Forms of LOG_REQUEST_DATA sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is
flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

SUPPORT_FILES = {"app/__init__.py": ""}
HEAD = "import logging\n\nlogger = logging.getLogger(__name__)\n\n\n"

HOOK_MODEL = """from django.db import models


class Hook(models.Model):
    title = models.TextField()
"""
NESTED_VIEWS = """import logging

from rest_framework import serializers

from app.models import Hook

logger = logging.getLogger(__name__)


class AccountSerializer(serializers.Serializer):
    login = serializers.CharField()
    password = serializers.CharField()


class HookSerializer(serializers.ModelSerializer):
    account = AccountSerializer()

    class Meta:
        model = Hook
        fields = '__all__'

    def create(self, validated_data):
        logger.info('new %s', validated_data)  # <-
        return super().create(validated_data)
"""
FORMS = [
    # request-payload
    Form("LOG_REQUEST_DATA/unknown-body", "naming: request.data", FLAGGED, HEAD +
         "def create(request):\n    logger.debug('payload %s', request.data)  # <-\n"),
    Form("LOG_REQUEST_DATA/unknown-body", "receiver: self.request.POST", FLAGGED, HEAD +
         "class View:\n    def post(self, request):\n        logger.info(self.request.POST)  # <-\n"),
    Form("LOG_REQUEST_DATA/unknown-body", "strings: f-string", FLAGGED, HEAD +
         "def create(request):\n    logger.info(f'body: {request.body}')  # <-\n"),
    Form("LOG_REQUEST_DATA/unknown-body", "binding: name from request.body", FLAGGED,
         "import json\n" + HEAD + "def webhook(request):\n    event_body = request.body.decode()\n"
         "    event_json = json.loads(event_body)\n    logger.info(json.dumps(event_json))  # <-\n"),
    Form("LOG_REQUEST_DATA/request-payload", "naming: validated_data", FLAGGED, HEAD +
         "class Serializer:\n    def update(self, instance, validated_data):\n"
         "        logger.debug('update %s', validated_data)  # <-\n"),
    Form("LOG_REQUEST_DATA/unknown-body", "wrapping: print", FLAGGED,
         "def create(request):\n    print(request.data)  # <-\n"),
    Form("LOG_REQUEST_DATA/request-payload", "receiver: query string", NOT_FLAGGED, HEAD +
         "def search(request):\n    logger.info('search %s', request.query_params)\n"),
    Form("LOG_REQUEST_DATA/request-payload", "receiver: uploaded files (names only)", NOT_FLAGGED, HEAD +
         "def upload(request):\n    logger.debug(f'Import from files: {request.FILES}')\n"),
    Form("LOG_REQUEST_DATA/request-payload", "arguments: one field of the data", NOT_FLAGGED, HEAD +
         "def create(request):\n    logger.info('title %s', request.data.get('title'))\n"),
    # secret-value
    Form("LOG_REQUEST_DATA/secret-value", "naming: access token", FLAGGED, HEAD +
         "def sign_in(access_token):\n    logger.info('token %s', access_token)  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "receiver: attribute", FLAGGED, HEAD +
         "def connect(config):\n    logger.debug('session %s', config.aws_session_token)  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "binding: URL built with the key", FLAGGED, HEAD +
         "def hook(base, api_key):\n    webhook_url = f'{base}&api_key={api_key}'\n"
         "    logger.info('sending', extra={'url': webhook_url})  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: name of an environment variable", NOT_FLAGGED,
         "import os\n\n\ndef headers():\n    access_token_env_var = 'GITHUB_ACCESS_TOKEN'\n"
         "    if access_token_env_var not in os.environ:\n        print(f'{access_token_env_var} not present')\n"),
    Form("LOG_REQUEST_DATA/secret-value", "iteration: names of missing secrets", NOT_FLAGGED, HEAD +
         "def check(required, defined):\n    missing_secrets = set(required) - set(defined)\n"
         "    logger.error('Missing secrets', extra={'names': missing_secrets})\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: a policy of secrets", NOT_FLAGGED, HEAD +
         "def check(hardware, spec):\n    security = hardware.get_tpm_secret_security_constraint(spec)\n"
         "    logger.warning(f'TPM secret security {security} is not supported.')\n"),
    Form("LOG_REQUEST_DATA/secret-value", "wrapping: a command prints the key it made", NOT_FLAGGED,
         "import argparse\n\n\ndef generate_secret_key():\n    return 'x'\n\n\ndef main():\n"
         "    parser = argparse.ArgumentParser()\n    parser.parse_args()\n    print(generate_secret_key())\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: the last word is not the secret", NOT_FLAGGED, HEAD +
         "def warn(settings):\n    logger.info('%s %s', settings.token_method, settings.password_expired_remain_days)\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: the value of the secret", FLAGGED, HEAD +
         "def warn(api_key_value):\n    logger.info('key %s', api_key_value)  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "strings: named parts of the claims of a token", NOT_FLAGGED, "import jwt\n" + HEAD +
         "def check(token, key):\n    payload = jwt.decode(token, key, algorithms=['HS256'])\n"
         "    logger.info('token of {iss} until {exp}'.format(**payload))\n"),
    Form("LOG_REQUEST_DATA/secret-value", "strings: the secret among the named parts", FLAGGED, HEAD +
         "def check(access_token, user):\n    values = {'user': user, 'token': access_token}\n"
         "    logger.info('{user} came with {token}'.format(**values))  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "wrapping: a helper gives the token back inside a longer text", FLAGGED, HEAD +
         "def access_token_cache_key(token):\n    return 'access_token_' + str(token)\n\n\n"
         "def read(token):\n    logger.error('no row for %s', access_token_cache_key(token))  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "receiver: an object whose text shows the secret", FLAGGED, HEAD +
         "class ApiKey:\n    def __init__(self, user, secret):\n        self.user, self.secret = user, secret\n\n"
         "    def __str__(self):\n        return 'key {}'.format(self.secret)\n\n\n"
         "def make(user):\n    api_key = ApiKey(user, 'x')\n    logger.info('made %s', api_key)  # <-\n"),
    # token-response
    Form("LOG_REQUEST_DATA/token-response", "arguments: the token only signs the request", NOT_FLAGGED, "import requests\n" + HEAD +
         "def send(url, key):\n    response = requests.post(url, data={'token': key, 'message': 'hello'})\n"
         "    logger.error(response.text)\n"),
    Form("LOG_REQUEST_DATA/token-response", "naming: response.text", FLAGGED, "import requests\n" + HEAD +
         "def sign_in(url):\n    response = requests.post(url, data={'grant_type': 'password'})\n"
         "    logger.info(response.text)  # <-\n"),
    Form("LOG_REQUEST_DATA/token-response", "naming: response.json()", FLAGGED, "import requests\n" + HEAD +
         "def sign_in(url):\n    response = requests.post(url + '/oauth/token', json={})\n"
         "    logger.debug('answer %s', response.json())  # <-\n"),
    Form("LOG_REQUEST_DATA/token-response", "wrapping: failure branch", NOT_FLAGGED, "import requests\n" + HEAD +
         "def sign_in(url):\n    response = requests.post(url, data={'grant_type': 'password'})\n"
         "    if response.status_code != 200:\n        logger.error(response.text)\n"),
    Form("LOG_REQUEST_DATA/token-response", "wrapping: else of a success check", NOT_FLAGGED, "import requests\n" + HEAD +
         "def sign_in(url):\n    response = requests.post(url, data={'grant_type': 'password'})\n"
         "    if response.ok:\n        return response.json()\n    else:\n        logger.error(response.text)\n"),
    Form("LOG_REQUEST_DATA/token-response", "wrapping: else of a 2xx range check", NOT_FLAGGED, "import requests\n" + HEAD +
         "def sign_in(url):\n    response = requests.post(url, data={'grant_type': 'password'})\n"
         "    if 200 <= response.status_code < 300:\n        return response.json()\n"
         "    logger.info('failed')\n    if response.status_code < 300:\n        return None\n"
         "    else:\n        logger.error(response.text)\n"),
    Form("LOG_REQUEST_DATA/token-response", "wrapping: else of a check that is not success", FLAGGED,
         "import requests\n" + HEAD +
         "def sign_in(url):\n    response = requests.post(url, data={'grant_type': 'password'})\n"
         "    if response.status_code < 500:\n        return None\n    else:\n        logger.error(response.text)  # <-\n"),
    Form("LOG_REQUEST_DATA/token-response", "wrapping: body of a success check", FLAGGED, "import requests\n" + HEAD +
         "def sign_in(url):\n    response = requests.post(url, data={'grant_type': 'password'})\n"
         "    if response.status_code == 200:\n        logger.info(response.text)  # <-\n"),
    # whole-object
    Form("LOG_REQUEST_DATA/whole-object", "naming: vars(user)", FLAGGED, HEAD +
         "def show(user):\n    logger.debug(vars(user))  # <-\n"),
    Form("LOG_REQUEST_DATA/whole-object", "naming: user.__dict__", FLAGGED, HEAD +
         "def show(user):\n    logger.debug('user %s', user.__dict__)  # <-\n"),
    Form("LOG_REQUEST_DATA/whole-object", "receiver: an object that is not a user", NOT_FLAGGED, HEAD +
         "def show(order):\n    logger.debug(vars(order))\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: a quota per credential", NOT_FLAGGED, HEAD +
         "class Limiter:\n    def warn(self, key):\n        limit = self.budgets[key].per_credential_per_day\n"
         "        logger.warning('budget %d used', limit)\n"),
    Form("LOG_REQUEST_DATA/request-payload", "wrapping: under a debug switch of the environment", NOT_FLAGGED,
         "import os\n" + HEAD + "def dispatch(request):\n    if os.environ.get('LOG_AUTH_PAYLOAD', 'false') == 'true':\n"
         "        logger.info(f'headers: {request.headers}')\n"),
    Form("LOG_REQUEST_DATA/unknown-body", "wrapping: under a log level check", FLAGGED,
         "import logging as log\n" + HEAD + "def create(request):\n    if logger.isEnabledFor(log.DEBUG):\n"
         "        logger.debug('payload %s', request.data)  # <-\n"),
    Form('LOG_REQUEST_DATA/request-payload', 'receiver: the body goes to a form with a private field', FLAGGED, {
        "app/__init__.py": "", "app/models.py": "from django.db import models\n\n\nclass Room(models.Model):\n    title = models.TextField()\n    floor = models.IntegerField()\n\n\n"
        "class Person(models.Model):\n    title = models.TextField()\n    phone = models.TextField()\n",
        "app/forms.py": "from django import forms\n\nfrom app.models import Person, Room\n\n\nclass RoomForm(forms.ModelForm):\n    class Meta:\n        model = Room\n        fields = '__all__'\n\n\n"
        "class PersonForm(forms.ModelForm):\n    class Meta:\n        model = Person\n        exclude = ['title']\n",
        "app/views.py": "import logging\n\nfrom app.forms import PersonForm, RoomForm\n\nlogger = logging.getLogger(__name__)\n\n\n"
        "def change(request):\n    form = PersonForm(request.POST)\n    logger.debug('sent %s', request.POST)  # <-\n    return form.is_valid()\n"}, "app/views.py"),
    Form('LOG_REQUEST_DATA/unknown-body', 'receiver: the body goes to a class the project does not know', FLAGGED, {
        "app/__init__.py": "", "app/models.py": "from django.db import models\n\n\nclass Room(models.Model):\n    title = models.TextField()\n    floor = models.IntegerField()\n\n\n"
        "class Person(models.Model):\n    title = models.TextField()\n    phone = models.TextField()\n",
        "app/forms.py": "from django import forms\n\nfrom app.models import Person, Room\n\n\nclass RoomForm(forms.ModelForm):\n    class Meta:\n        model = Room\n        fields = '__all__'\n\n\n"
        "class PersonForm(forms.ModelForm):\n    class Meta:\n        model = Person\n        exclude = ['title']\n",
        "app/views.py": "import logging\n\nfrom app.forms import PersonForm, RoomForm\n\nlogger = logging.getLogger(__name__)\n\n\n"
        "def change(request):\n    form = make_form(request.POST)\n    logger.debug('sent %s', request.POST)  # <-\n    return form.is_valid()\n"}, "app/views.py"),
    Form("LOG_REQUEST_DATA/request-payload", "binding: the code reads a password from the body", FLAGGED, HEAD +
         "def login(request):\n    data = request.data\n    logger.info('login %s', data)  # <-\n    return check(data['name'], data['password'])\n"),
    Form("LOG_REQUEST_DATA/request-payload", "naming: the code reads SecretKey from the body", FLAGGED, HEAD +
         "def mail(request):\n    if request.data.get('SecretKey') != KEY:\n        logger.info('wrong key in %s', request.data)  # <-\n"),
    Form("LOG_REQUEST_DATA/request-payload", "naming: the code reads the address of a person from the body", FLAGGED, HEAD +
         "def order(request):\n    logger.info('order %s', request.data)  # <-\n    return send(request.data['customerEmail'])\n"),
    Form("LOG_REQUEST_DATA/request-payload", "naming: the head of the request", FLAGGED, HEAD +
         "def order(request):\n    logger.info('order %s', request.headers)  # <-\n"),
    Form("LOG_REQUEST_DATA/unknown-body", "naming: the keys the code reads are harmless, others are not known", FLAGGED, HEAD +
         "def hook(request):\n    logger.info('hook %s', request.data)  # <-\n    return start(request.data['event_type'])\n"),
    Form("LOG_REQUEST_DATA/unknown-body", "arguments: one harmless field of the body", NOT_FLAGGED, HEAD +
         "def hook(request):\n    logger.info('hook %s', request.data['event_type'])\n    return start(request.data['event_type'])\n"),
    Form("LOG_REQUEST_DATA/unknown-body", "arguments: the size of the body", NOT_FLAGGED, HEAD +
         "def hook(request):\n    logger.info('hook of %d bytes', len(request.body))\n    return start(request.body)\n"),
    Form("LOG_REQUEST_DATA/token-response", "wrapping: except after raise_for_status", NOT_FLAGGED,
         "import requests\n" + HEAD + "def token(url):\n    response = requests.post(url, data={'grant_type': 'client_credentials'})\n"
         "    try:\n        response.raise_for_status()\n    except Exception:\n"
         "        logger.exception('token failed: %s', response.text)\n        raise\n"
         "    return response.json()\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: the second word says which one", FLAGGED, HEAD +
         "def enter(otp_code):\n    logger.info('got %s', otp_code)  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: the word after says it is written twice", FLAGGED, HEAD +
         "def enter(password_confirm):\n    logger.info('got %s', password_confirm)  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: the form of the key", FLAGGED, HEAD +
         "def enter(private_key_pem):\n    logger.info('got %s', private_key_pem)  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: the place the key is for", FLAGGED, HEAD +
         "def enter(api_key_prod):\n    logger.info('got %s', api_key_prod)  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: two words after the secret", FLAGGED, HEAD +
         "def enter(client_secret_value_old):\n    logger.info('got %s', client_secret_value_old)  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: a number about the secret", NOT_FLAGGED, HEAD +
         "def enter(password_old_days):\n    logger.info('got %s', password_old_days)\n"),
    Form("LOG_REQUEST_DATA/secret-value", "strings: a named place takes the key out of a dictionary", FLAGGED, HEAD +
         "def enter(api_key):\n    logger.info('key %(value)s' % {'value': api_key})  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "binding: the dictionary with the key has a name", FLAGGED, HEAD +
         "def enter(api_key):\n    values = {'value': api_key}\n    logger.info('key {value}'.format(**values))  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "strings: the text takes another value of the dictionary", NOT_FLAGGED, HEAD +
         "def enter(api_key, person):\n    values = {'value': api_key, 'person': person.pk}\n    logger.info('person %(person)s' % values)\n"),
    Form("LOG_REQUEST_DATA/unknown-body", "strings: a named place takes the body", FLAGGED, HEAD +
         "def hook(request):\n    logger.info('got %(body)s' % {'body': request.data})  # <-\n"),
    Form("LOG_REQUEST_DATA/unknown-body", "wrapping: codecs.decode() gives the body", FLAGGED, HEAD +
         "import codecs\n\n\ndef hook(request):\n    logger.info('got %s', codecs.decode(request.body, 'utf-8'))  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "wrapping: jwt.decode() gives the claims", NOT_FLAGGED, HEAD +
         "import jwt\n\n\ndef enter(access_token, settings):\n    logger.info('claims %s', jwt.decode(access_token, settings.KEY))\n"),
    Form("LOG_REQUEST_DATA/token-response", "naming: the short name of the password", FLAGGED, HEAD +
         "import requests\n\n\ndef enter(url, login, word):\n    response = requests.post(url, json={'login': login, 'pass': word})\n    logger.info(response.text)  # <-\n"),
    Form("LOG_REQUEST_DATA/request-payload", "wrapping: the parent serializer declares the key", FLAGGED, {"app/__init__.py": "", "app/models.py": 'from django.db import models\n\n\nclass Hook(models.Model):\n    title = models.TextField()\n',
         "app/views.py": "import logging\n\nfrom rest_framework import serializers\n\nfrom app.models import Hook\n\nlogger = logging.getLogger(__name__)\n\n\nclass Base(serializers.ModelSerializer):\n    api_key = serializers.CharField()\n\n\nclass HookSerializer(Base):\n    class Meta:\n        model = Hook\n        fields = '__all__'\n\n    def get_fields(self):\n        return super().get_fields()\n\n    def create(self, validated_data):\n        logger.info('new %s', validated_data)  # <-\n        return super().create(validated_data)\n"}, "app/views.py"),
    Form("LOG_REQUEST_DATA/request-payload", "wrapping: every field of a table with data about a person", FLAGGED, {"app/__init__.py": "", "app/models.py": 'from django.db import models\n\n\nclass Hook(models.Model):\n    title = models.TextField()\n    phone_number = models.TextField()\n',
         "app/views.py": "import logging\n\nfrom rest_framework import serializers\n\nfrom app.models import Hook\n\nlogger = logging.getLogger(__name__)\n\n\nclass Base(serializers.ModelSerializer):\n    pass\n\n\nclass HookSerializer(Base):\n    class Meta:\n        model = Hook\n        fields = '__all__'\n\n    def get_fields(self):\n        return super().get_fields()\n\n    def create(self, validated_data):\n        logger.info('new %s', validated_data)  # <-\n        return super().create(validated_data)\n"}, "app/views.py"),
    Form("LOG_REQUEST_DATA/request-payload", "wrapping: every field of a table without a secret", NOT_FLAGGED, {"app/__init__.py": "", "app/models.py": 'from django.db import models\n\n\nclass Hook(models.Model):\n    title = models.TextField()\n',
         "app/views.py": "import logging\n\nfrom rest_framework import serializers\n\nfrom app.models import Hook\n\nlogger = logging.getLogger(__name__)\n\n\nclass Base(serializers.ModelSerializer):\n    pass\n\n\nclass HookSerializer(Base):\n    class Meta:\n        model = Hook\n        fields = '__all__'\n\n    def get_fields(self):\n        return super().get_fields()\n\n    def create(self, validated_data):\n        logger.info('new %s', validated_data)\n        return super().create(validated_data)\n"}, "app/views.py"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: a code that resets the password", FLAGGED, HEAD +
         "def enter(password_reset_code):\n    logger.info('got %s', password_reset_code)  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: the second version of the key", FLAGGED, HEAD +
         "def enter(api_key_v2):\n    logger.info('got %s', api_key_v2)  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: a list of codes", FLAGGED, HEAD +
         "def enter(otp_codes):\n    logger.info('got %s', otp_codes)  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: the time of a reset", NOT_FLAGGED, HEAD +
         "def enter(password_reset_at):\n    logger.info('got %s', password_reset_at)\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: a help text in a field with text at the end", NOT_FLAGGED, HEAD +
         "def enter(password_help_text):\n    logger.info('got %s', password_help_text)\n"),
    Form("LOG_REQUEST_DATA/secret-value", "strings: a named place takes the key out of dict()", FLAGGED, HEAD +
         "def enter(api_key):\n    logger.info('key %(value)s' % dict(value=api_key))  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "strings: the text takes another value of dict()", NOT_FLAGGED, HEAD +
         "def enter(api_key, person):\n    logger.info('person %(person)s' % dict(value=api_key, person=person.pk))\n"),
    Form("LOG_REQUEST_DATA/secret-value", "binding: the dictionary is put together from two", FLAGGED, HEAD +
         "def enter(api_key):\n    values = {'part': 1} | {'value': api_key}\n    logger.info('key %(value)s' % values)  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "binding: one branch writes another dictionary with the key", FLAGGED, HEAD +
         "def enter(api_key, short):\n    values = {'value': api_key}\n    if short:\n        values = {'value': api_key[:4]}\n    logger.info('key {value}'.format(**values))  # <-\n"),
    Form("LOG_REQUEST_DATA/unknown-body", "wrapping: decode() of codecs under its own name", FLAGGED, HEAD +
         "from codecs import decode\n\n\ndef hook(request):\n    logger.info('got %s', decode(request.body, 'utf-8'))  # <-\n"),
    Form("LOG_REQUEST_DATA/unknown-body", "wrapping: another JSON library decodes the body", FLAGGED, HEAD +
         "import ujson\n\n\ndef hook(request):\n    logger.info('got %s', ujson.decode(request.body))  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "wrapping: decode() with a key gives the claims under any name", NOT_FLAGGED, HEAD +
         "from jose.jwt import decode\n\n\ndef enter(access_token, settings):\n    logger.info('claims %s', decode(access_token, settings.KEY))\n"),
    Form("LOG_REQUEST_DATA/request-payload", "wrapping: a serializer nested in it has the password", FLAGGED, {"app/__init__.py": "", "app/models.py": HOOK_MODEL, "app/views.py": NESTED_VIEWS}, "app/views.py"),
    Form("LOG_REQUEST_DATA/request-payload", "wrapping: the serializer nested in it has no secret", NOT_FLAGGED, {"app/__init__.py": "", "app/models.py": HOOK_MODEL, "app/views.py": NESTED_VIEWS.replace("password", "colour").replace("  # <-", "")}, "app/views.py"),
    Form("LOG_REQUEST_DATA/request-payload", "binding: __init__() adds the key to the fields", FLAGGED, {"app/__init__.py": "", "app/models.py": HOOK_MODEL, "app/views.py": NESTED_VIEWS
         .replace("password", "colour").replace("    def create", "    def __init__(self, *args, **kwargs):\n        super().__init__(*args, **kwargs)\n        self.fields['api_key'] = serializers.CharField()\n\n    def create")}, "app/views.py"),
    Form("LOG_REQUEST_DATA/request-payload", "receiver: the parent of the serializer comes from a library nobody knows", FLAGGED, {"app/__init__.py": "", "app/models.py": HOOK_MODEL, "app/views.py": NESTED_VIEWS
         .replace("password", "colour").replace("serializers.ModelSerializer)", "KeyedSerializer)").replace("from app.models", "from keyed_api import KeyedSerializer\n\nfrom app.models")}, "app/views.py"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: the link that resets a password holds the token", FLAGGED, HEAD +
         "def enter(password_reset_link):\n    logger.info('got %s', password_reset_link)  # <-\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: whether the key is there", NOT_FLAGGED, HEAD +
         "def enter(password_exists):\n    logger.info('got %s', password_exists)\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: the word after ends with a name", NOT_FLAGGED, HEAD +
         "def enter(credentials_username):\n    logger.info('got %s', credentials_username)\n"),
    Form("LOG_REQUEST_DATA/secret-value", "naming: the code of an answer about the token", NOT_FLAGGED, HEAD +
         "def enter(access_token_status_code):\n    logger.info('got %s', access_token_status_code)\n"),
    Form("LOG_REQUEST_DATA/secret-value", "binding: a copy of the dictionary, the other one comes from a call", FLAGGED, HEAD +
         "def enter(api_key, defaults, short):\n    values = defaults()\n    if short:\n        values = {'value': api_key}\n    logger.info('key %(value)s' % values.copy())  # <-\n"),
]

AXES = {
    "LOG_REQUEST_DATA/request-payload": {
        "iteration": "n/a: a loop around the log call does not change the form",
        "async": "n/a: an async view logs request.data the same way; the call is checked by name",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "strings": "n/a: f-strings are split into their parts, forms of unknown-body",
        "js": "n/a: Python logging only",
    },
    "LOG_REQUEST_DATA/unknown-body": {
        "iteration": "n/a: a loop around the log call does not change the form",
        "arguments": "n/a: every argument of the log call is checked, forms of request-payload",
        "async": "n/a: an async view logs request.data the same way; the call is checked by name",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Python logging only",
    },
    "LOG_REQUEST_DATA/secret-value": {
        "arguments": "n/a: every argument of the log call is checked, forms of request-payload",
        "strings": "n/a: f-strings are split into their parts, forms of request-payload",
        "async": "n/a: an async function logs the same way",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Python logging only",
    },
    "LOG_REQUEST_DATA/token-response": {
        "receiver": "n/a: the receiver is the response name of the token request",
        "arguments": "n/a: every argument of the log call is checked, forms of request-payload",
        "iteration": "n/a: a loop around the log call does not change the form",
        "binding": "n/a: the response is bound by assignment, the only form the check follows",
        "strings": "n/a: f-strings are split into their parts, forms of request-payload",
        "async": "n/a: await client.post(...) of httpx is not followed as a token request yet",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Python logging only",
    },
    "LOG_REQUEST_DATA/whole-object": {
        "arguments": "n/a: every argument of the log call is checked, forms of request-payload",
        "iteration": "n/a: a loop around the log call does not change the form",
        "binding": "n/a: the object is named directly",
        "strings": "n/a: f-strings are split into their parts, forms of request-payload",
        "wrapping": "n/a: model_to_dict(user) is the same form as vars(user)",
        "async": "n/a: an async function logs the same way",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Python logging only",
    },
}
