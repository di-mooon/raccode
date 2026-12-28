"""Forms of WRAPPER_CLASS sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged).
Form(rule_id, "axis: variant", FLAGGED or NOT_FLAGGED, code of the new file, its path)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("app/clients.py",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

FORMS = [
    Form("WRAPPER_CLASS/stored-object-call", "naming: one method over the client __init__ stores", FLAGGED, '''class HetznerClient:  # <-
    def __init__(self, token):
        self.client = Client(token=token)

    def get_servers(self):
        return self.client.servers.get_all()


SERVERS = HetznerClient("t").get_servers()
'''),
    Form("WRAPPER_CLASS/stored-object-call", "async: the method awaits the stored client", FLAGGED, '''class HetznerClient:  # <-
    def __init__(self, token):
        self.client = Client(token=token)

    async def get_servers(self):
        return await self.client.servers.get_all()


SERVERS = HetznerClient("t").get_servers()
'''),
    Form("WRAPPER_CLASS/stored-object-call", "binding: a data holder (__init__ keeps more than the method reads)", NOT_FLAGGED, '''class Response:
    def __init__(self, content, status_code):
        self.content = content
        self.status_code = status_code

    def json(self):
        return json.loads(self.content)


RESPONSE = Response("{}", 200)
'''),
    Form("WRAPPER_CLASS/stored-object-call", "receiver: a protocol object a library calls (__call__)", NOT_FLAGGED, '''class UDSClientFactory:
    def __init__(self, socket_path):
        self._socket_path = socket_path

    def __call__(self, **kwargs):
        return AsyncClient(transport=AsyncHTTPTransport(uds=self._socket_path), **kwargs)


TRANSPORT = StreamableHttpTransport(factory=UDSClientFactory("/run/x.sock"))
'''),
    Form("WRAPPER_CLASS/stored-object-call", "iteration: a csv pseudo-buffer (write)", NOT_FLAGGED, '''class Echo:
    def write(self, value):
        return str(value)


WRITER = csv.writer(Echo())
'''),
    Form("WRAPPER_CLASS/stored-object-call", "strings: an Ansible filter plugin class", NOT_FLAGGED, '''class FilterModule:
    def filters(self):
        return dict(services=services_filter)
''', path="filter_plugins/services.py"),
    Form("WRAPPER_CLASS/stored-object-call", "wrapping: a class other classes extend", NOT_FLAGGED, '''class Storage:
    def __init__(self, root):
        self.root = root

    def path(self, name):
        return os.path.join(self.root, name)


class Files(Storage):
    pass
'''),
    Form("WRAPPER_CLASS/direct-call", "naming: one method over a model query", FLAGGED, '''class OrderFinder:  # <-
    def find(self, pk):
        return Order.objects.get(pk=pk)


ORDER = OrderFinder().find(1)
'''),
    Form("WRAPPER_CLASS/direct-call", "receiver: a @classmethod choices provider", NOT_FLAGGED, '''class EventKeyChoice:
    @classmethod
    def choices(cls):
        return sorted((event.key, event.key.upper()) for event in Events.as_list())


FIELD = models.CharField(choices=EventKeyChoice.choices())
'''),
    Form("WRAPPER_CLASS/direct-call", "arguments: written-out data (return dict(type='open'))", NOT_FLAGGED, '''class OpenLicense:
    def validate(self):
        return dict(license_type="open", valid_key=True, product_name="AWX")


LICENSE = OpenLicense().validate()
'''),
    Form("WRAPPER_CLASS/direct-call", "binding: an alternate constructor (return cls(...))", NOT_FLAGGED, '''class ServiceBase:
    def from_service(self, service):
        return type(self)(service.client)


SERVICE = ServiceBase().from_service(None)
'''),
    Form("WRAPPER_CLASS/direct-call", "strings: the class named in a text (get_class('partner.strategy', 'Selector'))", NOT_FLAGGED, '''class Selector:
    def strategy(self, request=None):
        return Default(request)


SELECTOR = get_class("partner.strategy", "Selector")
''', path="app/partner/strategy.py"),
]

AXES = {
    "WRAPPER_CLASS/stored-object-call": {
        "arguments": "n/a: the arguments of the call do not change the form",
        "py2": "n/a: a file that does not parse under Python 3 is not checked",
        "js": "n/a: Python classes only",
    },
    "WRAPPER_CLASS/direct-call": {
        "iteration": "n/a: the protocol forms are those of stored-object-call",
        "wrapping": "n/a: the subclass form is that of stored-object-call",
        "async": "n/a: the await form is that of stored-object-call",
        "py2": "n/a: a file that does not parse under Python 3 is not checked",
        "js": "n/a: Python classes only",
    },
}
