"""Forms of DUPLICATE_FUNCTION sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is
flagged). Form(rule_id, "axis: variant", FLAGGED or NOT_FLAGGED, code of the new file, its path, existing, new, base): existing =
((path, text), ...) committed at the base, new = ((path, text), ...) written by the branch next to the form's file, base
"tree" = a review of the whole project (--base 4b825dc6..., every file new); a text "SYMLINK <target>" makes the form's file a symlink; weak: the report
is silent and the list of the similar pairs (--weak) names the form's file with this reason."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path existing new base weak",
                  defaults=("app/aosc.py", (), (), "HEAD", ""))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
ALONE = "one of the two is a script, a sample or old code"

CLOSE_INVOICE = '''export function closeInvoice(invoice, user) {
  invoice.status = 'closed';
  invoice.closedBy = user;
  invoice.closedAt = new Date();
  saveInvoice(invoice, ['status', 'closedBy', 'closedAt']);
  notifyOwner(invoice.owner, 'closed', invoice.closedAt);
  auditLog.write({ kind: 'close', invoice: invoice.id, user: user.id });
  return invoice;
}
'''
CLOSE_ORDER_SCRIPT = CLOSE_INVOICE.replace("closeInvoice", "closeOrder").replace("invoice", "order").replace(
    "order: order.id", "invoice: order.id").replace("user) {", "user) {  // <-")
NUMBERED_BY_A_BUNDLER = "".join("function {}$1(value) {{ return value; }}\n".format(name) for name in ("merge", "clone", "isObject"))
MIRRORED_FILES = tuple(("editions/{}/{}".format(edition, path), text) for edition in ("free", "pro") for path, text in [
    ("package.json", '{"name": "shop-%s", "private": true}\n' % edition),
    *(("src/{}.ts".format(name), "export const {} = 1;\n".format(name)) for name in ("api", "cart", "mail", "menu", "users"))])
KEEPING_CLASS = '''export class {name} {{
  constructor(client, options, log, clock, onError) {{
    this.client = client;
    this.url = options.url;
    this.log = log;
    this.clock = clock;
    this.onError = onError;
    this.rows = [];
    this.isOpen = false;{more}
  }}
}}
'''
WORK_OF_A_CONSTRUCTOR = '''
    if (!options.url.startsWith('https:') || options.retries > 5) {
      throw new Error('bad options ' + options.url);
    }
    for (const topic of options.topics) {
      client.subscribe(topic, (row) => this.rows.push({ ...row, at: clock.now() }));
    }
    client.on('error', (error) => log.warn(error.message, options.url));'''
UNION_ROW = "export interface {name} {{\n  id: string;\n  owner: string;\n  before:\n    | {first}\n    | 'draft';\n  after:\n    | {second}\n    | 'draft';\n  total: number;\n}}\n"
RECORD_ROW = "export type {name} = {{\n  id: string,\n  owner: string,\n  before: Record<string, {first}>,\n  after: Record<string, {second}>,\n  total: number,\n}}\n"
BILL_ROW = '''export type BillRow = {
  id: string,
  owner: { id: string; name: string },   // who pays
  state: 'open' | 'closed',
  total: number,
  createdAt: Date,
};
'''
MACHINE_FORM = '''import { useState } from 'react';
import { saveMachine } from '../../shared/api';

export function CreateMachine({ onDone }) {
  const [name, setName] = useState('');
  const [error, setError] = useState(null);
  const submit = async (event) => {
    event.preventDefault();
    if (!name.trim() || name.length > 64) {
      setError('name');
      return;
    }
    const answer = await saveMachine({ name: name.trim() });
    answer.ok ? onDone(answer.machine) : setError(answer.reason);
  };
  return (
    <form onSubmit={submit} className="machine">
      <input value={name} onChange={(event) => setName(event.target.value)} />
      {error && <p className="error">{error}</p>}
      <button type="submit" disabled={!name}>Save</button>
    </form>
  );
}
'''
SKELETON = '''export function {name}({{ title }}) {{
  return (
    <section>
      <h2>{{title}}</h2>
      <div className="row"><Skeleton width="20%" /><Skeleton width="30%" /><Skeleton width="10%" /></div>
      <div className="row"><Skeleton width="25%" /><Skeleton width="35%" /><Skeleton width="15%" /></div>
      <div className="row"><Skeleton width="20%" /><Skeleton width="30%" /><Skeleton width="10%" /></div>
    </section>
  );
}}
'''
USE_ROWS = '''export function {name}(filters) {{
  const [page, setPage] = useState(1);
  const query = useQuery({{ queryKey: ['{key}', page], queryFn: () => client.get('/{key}') }});
  const rows = (query.data?.items ?? []).filter((row) => !row.deletedAt && row.team === filters.team);
  const shown = rows.slice(0, filters.size).map((row) => ({{ ...row, label: row.{label} || row.id }}));
  useEffect(() => {{ if (page > 1 && !shown.length) setPage(page - 1); }}, [page, shown.length]);
  return {{ shown, page, setPage, isEmpty: !query.isLoading && !shown.length }};
}}
'''

SYSCONF = ("app/rhel_util.py", '''from app import util


def read_sysconfig_file(sys_path):
    exists = False
    try:
        contents = util.load_text_file(sys_path).splitlines()
        exists = True
    except IOError:
        contents = []
    return (exists, SysConf(contents))
''')

PROVIDERS = ("app/providers.py", '''class MediaProvider2D:
    def _load_source(self, source_id, source):
        if self._current_source_id == source_id:
            return
        self._unload_source()
        self._frame_provider = TaskFrameProvider(source.db_task)
        self._current_source_id = source_id
''')

EXISTING = ("app/billing.py", '''def close_invoice(invoice, user):
    invoice.status = "closed"
    invoice.closed_by = user
    invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
    notify_owner(invoice.owner, "closed", {"number": invoice.number, "total": invoice.total})
    history.add(invoice, user, "closed", {"number": invoice.number, "total": invoice.total})
    mailer.send(invoice.owner.email, "closed", {"number": invoice.number, "total": invoice.total})
    return invoice
''')

HASH_FILE = '''def hash_file(method, path):
    handle = open(path, "rb")
    digest = method()
    for chunk in iter(lambda: handle.read(1024), b""):
        digest.update(chunk)
    handle.close()
    return digest.hexdigest()
'''

BASE_VIEW = ("app/views.py", '''class BaseUpload:
    def save(self, form):
        upload = form.cleaned_data["file"]
        if upload.size > self.max_size:
            raise UploadError("too large", upload.size)
        path = self.storage.save(upload.name, upload)
        self.history.add(user=self.request.user, action="upload", path=path)
        return self.redirect(path)
''')

OVERRIDE = '''from app.views import BaseUpload


class ImageUpload(BaseUpload):
    def save(self, form):
        upload = form.cleaned_data["file"]
        if upload.size > self.max_size:
            raise UploadError("too large", upload.size)
        self.make_preview(upload)
        path = self.storage.save(upload.name, upload)
        self.history.add(user=self.request.user, action="upload", path=path)
        return self.redirect(path)
'''

DUE_LABEL = """export function dueLabel(order) {
  if (order.paidAt) return 'paid';
  return order.dueDays < 14 ? 'due soon' : 'open';
}
"""
IS_RECORD = """export function isRecord(value) {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}
"""
LABELS_TWICE = """export function first(orders) {
  const dueLabel = (order) => (order.paidAt ? 'paid' : order.dueDays < 14 ? 'due soon' : 'open');
  return orders.map(dueLabel);
}

export function second(orders) {
  const dueLabel = (order) => (order.paidAt ? 'paid' : order.dueDays < 14 ? 'due soon' : 'open');  // <-
  return orders.map(dueLabel).join();
}
"""
SHOWS_ORDERS = "import { dueLabel } from './lib/labels';\nimport './pages/orders';\n\nconsole.log(dueLabel({ dueDays: 3 }));\n"

FORMS = [
    Form("DUPLICATE_FUNCTION/possible-copy", "naming: other names of the function and its locals", FLAGGED, '''from app import util


def read_locale_conf(path):  # <-
    found = False
    try:
        lines = util.load_text_file(path).splitlines()
        found = True
    except IOError:
        lines = []
    return (found, SysConf(lines))
''', existing=(SYSCONF,)),
    Form("DUPLICATE_FUNCTION/likely-copy", "strings: one long statement (a chain of replace)", FLAGGED, '''def clean_certificate(cert):  # <-
    return (
        cert.replace("-----BEGIN CERTIFICATE-----", "-----BEGIN_CERTIFICATE-----")
        .replace("-----END CERTIFICATE-----", "-----END_CERTIFICATE-----")
        .replace(" ", "\\n")
        .replace("-----BEGIN_CERTIFICATE-----", "-----BEGIN CERTIFICATE-----")
        .replace("-----END_CERTIFICATE-----", "-----END CERTIFICATE-----")
    )
''', existing=(("app/certs.py", '''def _clean_certificate(cert):
    return (
        cert.replace("-----BEGIN CERTIFICATE-----", "-----BEGIN_CERTIFICATE-----")
        .replace("-----END CERTIFICATE-----", "-----END_CERTIFICATE-----")
        .replace(" ", "\\n")
        .replace("-----BEGIN_CERTIFICATE-----", "-----BEGIN CERTIFICATE-----")
        .replace("-----END_CERTIFICATE-----", "-----END CERTIFICATE-----")
    )
'''),)),
    Form("DUPLICATE_FUNCTION/possible-copy", "async: an async function copied", FLAGGED, '''async def job_start_event(helper, name):  # <-
    await helper.send_status(
        {
            "matching_events": helper.get_events(),
            "action": helper.action,
            "hosts": ",".join(helper.control.hosts),
            "name": name,
        },
        obj_type="Job",
    )
''', existing=(("app/workflow.py", '''async def workflow_start_event(helper, name):
    await helper.send_status(
        {
            "matching_events": helper.get_events(),
            "action": helper.action,
            "hosts": ",".join(helper.control.hosts),
            "name": name,
        },
        obj_type="Job",
    )
'''),)),
    Form("DUPLICATE_FUNCTION/likely-copy", "arguments: a short function copied into another module", FLAGGED, '''def clean_host(host):  # <-
    if not host:
        return ""
    return host.strip().rstrip(".").lower()
''', existing=(("intel/domains.py", '''def normalize_domain(domain):
    if not domain:
        return ""
    return domain.strip().rstrip(".").lower()
'''),)),
    Form("DUPLICATE_FUNCTION/likely-copy", "arguments: a check that raises its own error, then the value", FLAGGED, '''def validate_highlight(value):  # <-
    if value and not settings.HIGHLIGHT_ENABLED:
        raise ValidationError(
            "highlight data is not available on this deployment yet", code="highlight_disabled"
        )
    return value
''', existing=(("app/kv.py", '''def validate_enable_highlight(value):
    if value and not settings.HIGHLIGHT_ENABLED:
        raise ValidationError(
            "highlight data is not available on this deployment yet", code="highlight_disabled"
        )
    return value
'''),)),
    Form("DUPLICATE_FUNCTION/method-copy", "iteration: a for with one call, three lines, in two classes (trivial)", NOT_FLAGGED, '''class JobTemplate(Page):
    def remove_all_credentials(self):
        for cred in self.related.credentials.get().results:
            with suppress(NoContent):
                self.related.credentials.post(dict(id=cred.id, disassociate=True))
''', path="pages/job_templates.py", existing=(("pages/nodes.py", '''class WorkflowNode(Page):
    def remove_all_credentials(self):
        for cred in self.related.credentials.get().results:
            with suppress(NoContent):
                self.related.credentials.post(dict(id=cred.id, disassociate=True))
'''),)),
    Form("DUPLICATE_FUNCTION/likely-copy", "iteration: a short function copied next to the module that has it (no loop needed)", FLAGGED, '''def _tenant_namespace_id(tenant_pk):  # <-
    val = int(tenant_pk)
    return -val if val > 0 else val
''', path="app/middleware.py", existing=(("app/models.py", '''def tenant_model_namespace_id(tenant_pk):
    val = int(tenant_pk)
    return -val if val > 0 else val
'''),)),
    Form("DUPLICATE_FUNCTION/function-copy", "receiver: a symlink to the existing file", NOT_FLAGGED, "SYMLINK rhel_util.py\n",
         path="app/rhel_copy.py", existing=(SYSCONF,)),
    Form("DUPLICATE_FUNCTION/separate-packages", "binding: the same module of two guest trees", FLAGGED, '''def hash_file(method, path):  # <-
    handle = open(path, "rb")
    digest = method()
    for chunk in iter(lambda: handle.read(1024), b""):
        digest.update(chunk)
    handle.close()
    return digest.hexdigest()
''', path="analyzer/windows/lib/hashing.py", existing=(("analyzer/darwin/lib/hashing.py", '''def hash_file(method, path):
    handle = open(path, "rb")
    digest = method()
    for chunk in iter(lambda: handle.read(1024), b""):
        digest.update(chunk)
    handle.close()
    return digest.hexdigest()
'''), ("analyzer/windows/lib/__init__.py", ""), ("analyzer/darwin/lib/__init__.py", ""),
          ("analyzer/windows/analyzer.py", "if __name__ == '__main__':\n    run()\n"),
          ("analyzer/darwin/analyzer.py", "if __name__ == '__main__':\n    run()\n"))),
    Form("DUPLICATE_FUNCTION/separate-packages", "naming: another name of the function and of its variables", FLAGGED, '''def digest_of(kind, name):  # <-
    source = open(name, "rb")
    result = kind()
    for part in iter(lambda: source.read(1024), b""):
        result.update(part)
    source.close()
    return result.hexdigest()
''', path="analyzer/windows/lib/digests.py", existing=(("analyzer/darwin/lib/hashing.py", '''def hash_file(method, path):
    handle = open(path, "rb")
    digest = method()
    for chunk in iter(lambda: handle.read(1024), b""):
        digest.update(chunk)
    handle.close()
    return digest.hexdigest()
'''), ("analyzer/windows/lib/__init__.py", ""), ("analyzer/darwin/lib/__init__.py", ""),
          ("analyzer/windows/analyzer.py", "if __name__ == '__main__':\n    run()\n"),
          ("analyzer/darwin/analyzer.py", "if __name__ == '__main__':\n    run()\n"))),
    Form("DUPLICATE_FUNCTION/function-copy", "strings: opens a file next to its own module (__file__)", NOT_FLAGGED, '''import os


def get_json_schema():
    path = os.path.join(os.path.dirname(__file__), "static", "json_schema.json")
    with open(path, encoding="utf-8") as schema_file:
        schema = schema_file.read()
    return schema.strip()
''', path="app/azure/storage.py", existing=(("app/bigquery/database.py", '''import os


def get_json_schema():
    path = os.path.join(os.path.dirname(__file__), "static", "json_schema.json")
    with open(path, encoding="utf-8") as schema_file:
        schema = schema_file.read()
    return schema.strip()
'''),)),
    Form("DUPLICATE_FUNCTION/function-copy", "binding: calls functions each module defines for itself", NOT_FLAGGED, '''def get_by_name(*, db_session, name):
    return db_session.query(Organization).filter(Organization.name == name).one_or_none()


def get_default_or_raise(*, db_session):
    return db_session.query(Organization).filter(Organization.default.is_(True)).one()


def get_by_name_or_default(*, db_session, item_in):
    if item_in and item_in.name:
        item = get_by_name(db_session=db_session, name=item_in.name)
        if item:
            return item
    return get_default_or_raise(db_session=db_session)
''', path="app/organization/service.py", existing=(("app/project/service.py", '''def get_by_name(*, db_session, name):
    return db_session.query(Project).filter(Project.name == name).one_or_none()


def get_default_or_raise(*, db_session):
    return db_session.query(Project).filter(Project.default.is_(True)).one()


def get_by_name_or_default(*, db_session, item_in):
    if item_in and item_in.name:
        item = get_by_name(db_session=db_session, name=item_in.name)
        if item:
            return item
    return get_default_or_raise(db_session=db_session)
'''),)),
    Form("DUPLICATE_FUNCTION/possible-copy", "binding: the copy calls a helper only one module defines", FLAGGED, '''from app.project.service import get_by_name


def get_by_name_or_default(*, db_session, item_in):  # <-
    if item_in and item_in.name:
        item = get_by_name(db_session=db_session, name=item_in.name)
        if item:
            return item
    return db_session.query(Project).filter(Project.default.is_(True)).one()
''', path="app/organization/service.py", existing=(("app/project/service.py", '''def get_by_name(*, db_session, name):
    return db_session.query(Project).filter(Project.name == name).one_or_none()


def get_by_name_or_default(*, db_session, item_in):
    if item_in and item_in.name:
        item = get_by_name(db_session=db_session, name=item_in.name)
        if item:
            return item
    return db_session.query(Project).filter(Project.default.is_(True)).one()
'''),)),
    Form("DUPLICATE_FUNCTION/function-copy", "receiver: env.py alembic writes for each migration folder", NOT_FLAGGED, '''from alembic import context
from sqlalchemy import create_engine, pool


def run_migrations_online():
    engine = create_engine(context.config.get_main_option("sqlalchemy.url"), poolclass=pool.NullPool)
    connection = engine.connect()
    context.configure(connection=connection, target_metadata=None)
    try:
        with context.begin_transaction():
            context.run_migrations()
    finally:
        connection.close()
''', path="db_dist/env.py", existing=(("db/env.py", '''from alembic import context
from sqlalchemy import create_engine, pool


def run_migrations_online():
    engine = create_engine(context.config.get_main_option("sqlalchemy.url"), poolclass=pool.NullPool)
    connection = engine.connect()
    context.configure(connection=connection, target_metadata=None)
    try:
        with context.begin_transaction():
            context.run_migrations()
    finally:
        connection.close()
'''),)),
    Form("DUPLICATE_FUNCTION/function-copy", "arguments: two route handlers that differ in the typed role they get", NOT_FLAGGED, '''@router.post("/{case_id}/rows", status_code=201)
async def link_case_row(*, role: ExecutorWorkspaceRole, session: AsyncDBSession, case_id: CaseID, params: RowLink):
    service = CaseRowsService(session, role)
    try:
        case = await service.get_case_or_raise(case_id)
        link = await service.link_row(case=case, params=params)
        return (await service.hydrate([link]))[0]
    except NotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
''', path="app/rows/internal_router.py", existing=(("app/rows/router.py", '''@router.post("/{case_id}/rows", status_code=201)
async def link_case_row(*, role: WorkspaceActorRole, session: AsyncDBSession, case_id: CaseID, params: RowLink):
    service = CaseRowsService(session, role)
    try:
        case = await service.get_case_or_raise(case_id)
        link = await service.link_row(case=case, params=params)
        return (await service.hydrate([link]))[0]
    except NotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
'''),)),
    Form("DUPLICATE_FUNCTION/function-copy", "naming: a short helper of two standalone scripts", NOT_FLAGGED, '''import json
import sys


def _emit(result, raw):
    print(json.dumps(result if raw else _prune(result), indent=2, sort_keys=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(_emit({"ok": True}, raw=True))
''', path="skills/linear/linear_api.py", existing=(("skills/gmail/gmail_api.py", '''import json
import sys


def _emit(result, raw):
    print(json.dumps(result if raw else _prune(result), indent=2, sort_keys=True))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(_emit({"ok": True}, raw=False))
'''),)),
    Form("DUPLICATE_FUNCTION/method-copy", "wrapping: the body is one call of a shared imported function", NOT_FLAGGED, '''from app.fields import Field, iter_options


class ManyRelatedField(Field):
    def iter_options(self):
        return iter_options(
            self.get_choices(cutoff=self.html_cutoff),
            cutoff=self.html_cutoff,
            cutoff_text=self.html_cutoff_text,
        )
''', path="app/many.py", existing=(("app/relations.py", '''from app.fields import Field, iter_options


class RelatedField(Field):
    def iter_options(self):
        return iter_options(
            self.get_choices(cutoff=self.html_cutoff),
            cutoff=self.html_cutoff,
            cutoff_text=self.html_cutoff_text,
        )
'''),)),
    Form("DUPLICATE_FUNCTION/likely-copy", "naming: a method of two classes of one module", FLAGGED, '''class MediaProvider2D:
    def _load_source(self, source_id, source):
        if self._current_source_id == source_id:
            return
        self._unload_source()
        self._frame_provider = TaskFrameProvider(source.db_task)
        self._current_source_id = source_id


class MediaProvider3D:
    def _load_source(self, source_id, source):  # <-
        if self._current_source_id == source_id:
            return
        self._unload_source()
        self._frame_provider = TaskFrameProvider(source.db_task)
        self._current_source_id = source_id
''', path="app/providers.py"),
    Form("DUPLICATE_FUNCTION/likely-copy", "receiver: a method of a class of another module", FLAGGED, '''class MediaProvider3D:
    def _load_source(self, source_id, source):  # <-
        if self._current_source_id == source_id:
            return
        self._unload_source()
        self._frame_provider = TaskFrameProvider(source.db_task)
        self._current_source_id = source_id
''', path="app/providers3d.py", existing=(PROVIDERS,)),
    Form("DUPLICATE_FUNCTION/method-copy", "wrapping: a short hook that extends super() of its own name", NOT_FLAGGED, '''class EventStreamSerializer(BaseSerializer):
    def to_representation(self, stream):
        result = super().to_representation(stream)
        result["created_by"] = UserSerializer(stream.created_by).data
        result["modified_by"] = UserSerializer(stream.modified_by).data
        return result
''', path="app/streams.py", existing=(("app/environments.py", '''class EnvironmentSerializer(OtherSerializer):
    def to_representation(self, environment):
        result = super().to_representation(environment)
        result["created_by"] = UserSerializer(environment.created_by).data
        result["modified_by"] = UserSerializer(environment.modified_by).data
        return result
'''),)),
    Form("DUPLICATE_FUNCTION/method-copy", "arguments: the singleton idiom of __new__", NOT_FLAGGED, '''class Mappings:
    def __new__(cls):
        it = cls.__dict__.get("__it__")
        if it is not None:
            return it
        cls.__it__ = it = object.__new__(cls)
        it.init()
        return it
''', path="app/mappings.py", existing=(("app/config.py", '''class ConfigParser:
    def __new__(cls):
        it = cls.__dict__.get("__it__")
        if it is not None:
            return it
        cls.__it__ = it = object.__new__(cls)
        it.init()
        return it
'''),)),
    Form("DUPLICATE_FUNCTION/method-copy", "binding: a one-line override of an abstract method", NOT_FLAGGED, '''class Network(LibvirtObject):
    def _get_backend_status(self):
        return bool(self._backend.isActive()) and self._STATUS_ACTIVE or self._STATUS_INACTIVE
''', path="app/network.py", existing=(("app/pool.py", '''class StoragePool(LibvirtObject):
    def _get_backend_status(self):
        return bool(self._backend.isActive()) and self._STATUS_ACTIVE or self._STATUS_INACTIVE
'''),)),
    Form("DUPLICATE_FUNCTION/possible-copy", "async: an async method of two classes", FLAGGED, '''class RunWorkflowTemplate:
    async def _job_start_event(self):  # <-
        await self.helper.send_status(
            {
                "matching_events": self.helper.get_events(),
                "action": self.helper.action,
                "name": self.name,
                "job_id": self.job_id,
            },
            obj_type="Job",
        )
''', path="app/run_workflow.py", existing=(("app/run_job.py", '''class RunJobTemplate:
    async def _job_start_event(self):
        await self.helper.send_status(
            {
                "matching_events": self.helper.get_events(),
                "action": self.helper.action,
                "name": self.name,
                "job_id": self.job_id,
            },
            obj_type="Job",
        )
'''),)),
    Form("DUPLICATE_FUNCTION/likely-copy", "naming: three functions of one other file", FLAGGED, '''def build_url(path):  # <-
    base = settings.API_URL.rstrip("/")
    parts = [base, path.lstrip("/")]
    return "/".join(parts)


def send(path, payload):
    url = build_url(path)
    response = session.post(url, json=payload, timeout=30)
    response.raise_for_status()
    return response.json()


def fetch(path):
    url = build_url(path)
    response = session.get(url, timeout=30)
    response.raise_for_status()
    return response.json()
''', path="inventories/b/inventory.py", existing=(("tools/inventory.py", '''def build_url(path):
    base = settings.API_URL.rstrip("/")
    parts = [base, path.lstrip("/")]
    return "/".join(parts)


def send(path, payload):
    url = build_url(path)
    response = session.post(url, json=payload, timeout=30)
    response.raise_for_status()
    return response.json()


def fetch(path):
    url = build_url(path)
    response = session.get(url, timeout=30)
    response.raise_for_status()
    return response.json()
'''),)),
    Form("DUPLICATE_FUNCTION/module-copy", "receiver: the other file is a symlink", NOT_FLAGGED, "SYMLINK ../tools/inventory.py\n",
         path="scripts/inventory.py", existing=(("tools/inventory.py", "def build_url(path):\n    return path\n"),)),
    Form("DUPLICATE_FUNCTION/module-copy", "binding: the whole module copied into an example", NOT_FLAGGED, '''def build_url(path):
    base = settings.API_URL.rstrip("/")
    parts = [base, path.lstrip("/")]
    return "/".join(parts)
''', path="examples/inventory.py", existing=(("tools/inventory.py", '''def build_url(path):
    base = settings.API_URL.rstrip("/")
    parts = [base, path.lstrip("/")]
    return "/".join(parts)
'''),)),
    Form("DUPLICATE_FUNCTION/possible-copy", "receiver: a short API read of two standalone Ansible modules", NOT_FLAGGED, '''class NodeOptionsModule(ProxmoxAnsible):
    def _fetch_options(self):
        try:
            return self.proxmox_api.nodes(self.params["node"]).firewall().options.get()
        except Exception as error:
            self.module.fail_json(msg=f"Failed to read the node options: {to_native(error)}")


def main():
    NodeOptionsModule(create_module()).run()


if __name__ == "__main__":
    main()
''', "plugins/modules/node_options.py", existing=(("plugins/modules/node_options_info.py", '''class NodeOptionsInfoModule(ProxmoxAnsible):
    def _fetch_options(self):
        try:
            return self.proxmox_api.nodes(self.params["node"]).firewall().options.get()
        except Exception as error:
            self.module.fail_json(msg=f"Failed to read the node options: {to_native(error)}")


def main():
    NodeOptionsInfoModule(create_info_module()).run()


if __name__ == "__main__":
    main()
'''),), weak=ALONE),
    Form("DUPLICATE_FUNCTION/method-copy", "binding: run() picks which method of its own class to call", NOT_FLAGGED, '''class AcmeAccountModule(ProxmoxAnsible):
    def run(self):
        state = self.params["state"]
        name = self.params["name"]

        if state == "present":
            self._ensure_present(name)
        else:
            self._ensure_absent(name)

    def _ensure_present(self, name):
        self.proxmox_api.cluster.acme.account.post(name=name, contact=self.params["contact"])

    def _ensure_absent(self, name):
        self.proxmox_api.cluster.acme.account(name).delete()
''', "plugins/modules/acme_account.py", existing=(("plugins/modules/acme_plugin.py", '''class AcmePluginModule(ProxmoxAnsible):
    def run(self):
        state = self.params["state"]
        name = self.params["name"]

        if state == "present":
            self._ensure_present(name)
        else:
            self._ensure_absent(name)

    def _ensure_present(self, name):
        self.proxmox_api.cluster.acme.plugins.post(id=name, type="dns", api=self.params["api"])

    def _ensure_absent(self, name):
        self.proxmox_api.cluster.acme.plugins(name).delete()
'''),)),
    Form("DUPLICATE_FUNCTION/function-copy", "arguments: one interface per model, typed for its own model", NOT_FLAGGED, '''from app.group.models import Group, GroupUpdate


def update(*, db_session, group: Group, group_in: GroupUpdate) -> Group:
    """Updates a group."""
    group_data = group.dict()
    update_data = group_in.dict(exclude_unset=True)
    for field in group_data:
        if field in update_data:
            setattr(group, field, update_data[field])
    db_session.commit()
    return group
''', "app/group/service.py", existing=(("app/case_cost/service.py", '''from app.case_cost.models import CaseCost, CaseCostUpdate


def update(*, db_session, case_cost: CaseCost, case_cost_in: CaseCostUpdate) -> CaseCost:
    """Updates a case cost."""
    case_cost_data = case_cost.dict()
    update_data = case_cost_in.dict(exclude_unset=True)
    for field in case_cost_data:
        if field in update_data:
            setattr(case_cost, field, update_data[field])
    db_session.commit()
    return case_cost
'''),)),
    Form("DUPLICATE_FUNCTION/possible-copy", "arguments: the same name and the same types in two modules", FLAGGED, '''from app.group.models import Group, GroupUpdate


def update(*, db_session, group: Group, group_in: GroupUpdate) -> Group:  # <-
    """Updates a group."""
    group_data = group.dict()
    update_data = group_in.dict(exclude_unset=True)
    for field in group_data:
        if field in update_data:
            setattr(group, field, update_data[field])
    db_session.commit()
    return group
''', "app/group/service.py", existing=(("app/team/service.py", '''from app.group.models import Group, GroupUpdate


def update(*, db_session, team: Group, team_in: GroupUpdate) -> Group:
    """Updates a team group."""
    team_data = team.dict()
    update_data = team_in.dict(exclude_unset=True)
    for field in team_data:
        if field in update_data:
            setattr(team, field, update_data[field])
    db_session.commit()
    return team
'''),)),
    Form("DUPLICATE_FUNCTION/method-copy", "wrapping: a short pydantic validator of two schemas of other modules", NOT_FLAGGED, '''class RecipeOut(BaseModel):
    extras: dict

    @field_validator("extras", mode="before")
    def convert_extras(cls, value):
        if isinstance(value, list):
            return {item.key_name: item.value for item in value}
        return value
''', "app/schema/recipe.py", existing=(("app/schema/provider.py", '''class ProviderOut(BaseModel):
    headers: dict

    @field_validator("headers", mode="before")
    def convert_headers(cls, value):
        if isinstance(value, list):
            return {item.key_name: item.value for item in value}
        return value
'''),)),
    Form("DUPLICATE_FUNCTION/possible-copy", "wrapping: a validator longer than a few lines in two schemas", FLAGGED, '''class RecipeOut(BaseModel):
    extras: dict

    @field_validator("extras", mode="before")
    def convert_extras(cls, value):  # <-
        if value is None:
            return {}
        if isinstance(value, list):
            return {item.key_name: item.value for item in value if item.key_name}
        if isinstance(value, str):
            return json.loads(value)
        return value
''', "app/schema/recipe.py", existing=(("app/schema/provider.py", '''class ProviderOut(BaseModel):
    headers: dict

    @field_validator("headers", mode="before")
    def convert_headers(cls, value):
        if value is None:
            return {}
        if isinstance(value, list):
            return {item.key_name: item.value for item in value if item.key_name}
        if isinstance(value, str):
            return json.loads(value)
        return value
'''),)),
    Form("DUPLICATE_FUNCTION/likely-copy", "binding: the copy reads a module constant each module sets its own way", FLAGGED, '''import os

SCRIPT_SUBDIR = "per-once"


def handle(name, cfg, cloud, args):  # <-
    runparts_path = os.path.join(cloud.get_cpath(), "scripts", SCRIPT_SUBDIR)
    try:
        subp.runparts(runparts_path)
    except Exception:
        LOG.warning("Failed to run module %s (%s in %s)", name, SCRIPT_SUBDIR, runparts_path)
        raise
''', "app/config/cc_scripts_per_once.py", existing=(("app/config/cc_scripts_per_boot.py", '''import os

SCRIPT_SUBDIR = "per-boot"


def handle(name, cfg, cloud, args):
    runparts_path = os.path.join(cloud.get_cpath(), "scripts", SCRIPT_SUBDIR)
    try:
        subp.runparts(runparts_path)
    except Exception:
        LOG.warning("Failed to run module %s (%s in %s)", name, SCRIPT_SUBDIR, runparts_path)
        raise
'''),)),
    Form("DUPLICATE_FUNCTION/possible-copy", "binding: the copy reads a module constant of the same value", FLAGGED, '''import os

SCRIPT_SUBDIR = "per-boot"


def handle(name, cfg, cloud, args):  # <-
    runparts_path = os.path.join(cloud.get_cpath(), "scripts", SCRIPT_SUBDIR)
    try:
        subp.runparts(runparts_path)
    except Exception:
        LOG.warning("Failed to run module %s (%s in %s)", name, SCRIPT_SUBDIR, runparts_path)
        raise
''', "app/config/cc_scripts_boot.py", existing=(("app/config/cc_scripts_per_boot.py", '''import os

SCRIPT_SUBDIR = "per-boot"


def handle(name, cfg, cloud, args):
    runparts_path = os.path.join(cloud.get_cpath(), "scripts", SCRIPT_SUBDIR)
    try:
        subp.runparts(runparts_path)
    except Exception:
        LOG.warning("Failed to run module %s (%s in %s)", name, SCRIPT_SUBDIR, runparts_path)
        raise
'''),)),
    Form("DUPLICATE_FUNCTION/separate-packages", "receiver: a helper of two guest trees, each started by its own script", FLAGGED, '''import random
import string


def random_string(minimum, maximum=None):  # <-
    if maximum is None:
        maximum = minimum
    count = random.randint(minimum, maximum)
    return "".join(random.choice(string.ascii_letters) for _ in range(count))
''', "analyzer/darwin/lib/common/rand.py", existing=(
        ("analyzer/darwin/lib/__init__.py", ""), ("analyzer/darwin/lib/common/__init__.py", ""),
        ("analyzer/darwin/analyzer.py", 'if __name__ == "__main__":\\n    main()\\n'),
        ("analyzer/linux/lib/__init__.py", ""), ("analyzer/linux/lib/common/__init__.py", ""),
        ("analyzer/linux/analyzer.py", 'if __name__ == "__main__":\\n    main()\\n'),
        ("analyzer/linux/lib/common/utils.py", '''import random
import string


def random_string(minimum, maximum=None):
    if maximum is None:
        maximum = minimum
    count = random.randint(minimum, maximum)
    return "".join(random.choice(string.ascii_letters) for _ in range(count))
'''))),
    Form("DUPLICATE_FUNCTION/possible-copy", "receiver: a helper of two modules of one package", FLAGGED, '''import random
import string


def random_string(minimum, maximum=None):  # <-
    if maximum is None:
        maximum = minimum
    count = random.randint(minimum, maximum)
    return "".join(random.choice(string.ascii_letters) for _ in range(count))
''', "app/lib/rand.py", existing=(
        ("app/__init__.py", ""), ("app/lib/__init__.py", ""),
        ("app/lib/utils.py", '''import random
import string


def random_string(minimum, maximum=None):
    if maximum is None:
        maximum = minimum
    count = random.randint(minimum, maximum)
    return "".join(random.choice(string.ascii_letters) for _ in range(count))
'''))),
    Form("DUPLICATE_FUNCTION/function-copy", "wrapping: an Alembic revision outside a migrations folder (down_revision)", NOT_FLAGGED, '''revision = "f2605bfc1f59"
down_revision = "bdaeabba3e53"


def downgrade():
    op.add_column("case", sa.Column("dedicated_channel", sa.Boolean(), nullable=True))
    op.execute("UPDATE case SET dedicated_channel = false")
    op.alter_column("case", "dedicated_channel", nullable=False)
''', "app/database/revisions/versions/2023-10-23_f2605bfc1f59.py", existing=(("app/database/revisions/versions/2023-11-29_bdaeabba3e53.py", '''revision = "bdaeabba3e53"
down_revision = "a1"


def upgrade():
    op.add_column("case", sa.Column("dedicated_channel", sa.Boolean(), nullable=True))
    op.execute("UPDATE case SET dedicated_channel = false")
    op.alter_column("case", "dedicated_channel", nullable=False)
'''),)),
    Form("DUPLICATE_FUNCTION/possible-copy", "wrapping: the same function in two modules that are no revisions", FLAGGED, '''def downgrade():  # <-
    op.add_column("case", sa.Column("dedicated_channel", sa.Boolean(), nullable=True))
    op.execute("UPDATE case SET dedicated_channel = false")
    op.alter_column("case", "dedicated_channel", nullable=False)
''', "app/database/schema_down.py", existing=(("app/database/schema_up.py", '''def upgrade():
    op.add_column("case", sa.Column("dedicated_channel", sa.Boolean(), nullable=True))
    op.execute("UPDATE case SET dedicated_channel = false")
    op.alter_column("case", "dedicated_channel", nullable=False)
'''),)),
    Form("DUPLICATE_FUNCTION/method-copy", "receiver: a short method that calls a helper of its own class", NOT_FLAGGED, '''class Report:
    def title(self):
        return self.prefix + self.name
''', "app/reports.py", existing=(("app/pages.py", '''class Page:
    def title(self):
        return self.prefix + self.name
'''),)),
    Form("DUPLICATE_FUNCTION/separate-packages", "receiver: two modules of one tree", NOT_FLAGGED, HASH_FILE,
         "analyzer/windows/lib/digests.py", existing=(
        ("analyzer/windows/lib/__init__.py", ""), ("analyzer/windows/lib/hashing.py", HASH_FILE),
        ("analyzer/windows/analyzer.py", 'if __name__ == "__main__":\n    main()\n'))),
    Form("DUPLICATE_FUNCTION/override", "receiver: a method that repeats the one it overrides and adds a line", FLAGGED, OVERRIDE.replace(
        "def save(self, form):", "def save(self, form):  # <-"), "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/override-hint", "binding: a constructor that only keeps its arguments", FLAGGED, '''from app.cards import Base


class Card(Base):
    def __init__(self, name, number, owner, colour):  # <-
        self.name = name
        self.number = number
        self.owner = owner
        self.colour = colour
        self.is_open = False
''', "app/card.py", existing=(("app/cards.py", '''class Base:
    def __init__(self, name, number, owner, colour):
        self.name = name
        self.number = number
        self.owner = owner
        self.colour = colour
        self.is_open = False
'''),)),
    Form("DUPLICATE_FUNCTION/override-hint", "wrapping: the one statement stands inside an if", FLAGGED, '''from app.links import Links


class Signed(Links):
    def told(self, rule, day):  # <-
        if rule is not None and rule.is_open:
            self.history.append({
                "rule": rule.name,
                "day": day.isoformat(),
                "size": len(rule.rows),
                "owner": rule.owner.name,
            })
''', "app/signed.py", existing=(("app/links.py", '''class Links:
    def told(self, rule, day):
        self.history.append({
            "rule": rule.name,
            "day": day.isoformat(),
            "size": len(rule.rows),
            "owner": rule.owner.name,
        })
'''),)),
    Form("DUPLICATE_FUNCTION/override-hint", "receiver: a constructor that asks super() for it", NOT_FLAGGED, '''from app.cards import Base


class Card(Base):
    def __init__(self, name, number, owner, colour):
        super().__init__(name, number, owner, colour)
        self.is_open = False
''', "app/card.py", existing=(("app/cards.py", '''class Base:
    def __init__(self, name, number, owner, colour):
        self.name = name
        self.number = number
        self.owner = owner
        self.colour = colour
        self.is_open = False
'''),)),
    Form("DUPLICATE_FUNCTION/override", "binding: a constructor that works something out", FLAGGED, '''from app.cards import Base


class Card(Base):
    def __init__(self, name, number, owner, colour):  # <-
        self.name = name.strip().lower()
        self.number = int(number) + owner.first
        self.owner = owner
        self.colour = colour
        self.is_open = False
''', "app/card.py", existing=(("app/cards.py", '''class Base:
    def __init__(self, name, number, owner, colour):
        self.name = name.strip().lower()
        self.number = int(number) + owner.first
        self.owner = owner
        self.colour = colour
        self.is_open = False
'''),)),
    Form("DUPLICATE_FUNCTION/override-hint", "wrapping: one statement of a longer method", FLAGGED, '''from app.links import Links


class Signed(Links):
    def many(self, names, seconds):  # <-
        if seconds > self.most_seconds:
            raise ValueError("too long", seconds, self.most_seconds)
        return {name: self.sign(self.bucket.find(name), seconds) for name in names if name}
''', "app/signed.py", existing=(("app/links.py", '''class Links:
    def many(self, names, seconds):
        return {name: self.sign(self.bucket.find(name), seconds) for name in names if name}
'''),)),
    Form("DUPLICATE_FUNCTION/override", "wrapping: the whole method is one statement of many lines", FLAGGED, '''from app.links import Links


class Signed(Links):
    def told(self, rule, day):  # <-
        self.history.append({
            "rule": rule.name,
            "day": day.isoformat(),
            "size": len(rule.rows),
            "owner": rule.owner.name,
        })
''', "app/signed.py", existing=(("app/links.py", '''class Links:
    def told(self, rule, day):
        self.history.append({
            "rule": rule.name,
            "day": day.isoformat(),
            "size": len(rule.rows),
            "owner": rule.owner.name,
        })
'''),)),
    Form("DUPLICATE_FUNCTION/override", "wrapping: two statements of many lines", FLAGGED, '''from app.links import Links


class Signed(Links):
    def told(self, rule, day):  # <-
        self.count += 1
        self.history.append({
            "rule": rule.name,
            "day": day.isoformat(),
            "size": len(rule.rows),
            "owner": rule.owner.name,
        })
        self.sizes.update({
            "first": rule.rows[0].size,
            "last": rule.rows[-1].size,
        })
''', "app/signed.py", existing=(("app/links.py", '''class Links:
    def told(self, rule, day):
        self.history.append({
            "rule": rule.name,
            "day": day.isoformat(),
            "size": len(rule.rows),
            "owner": rule.owner.name,
        })
        self.sizes.update({
            "first": rule.rows[0].size,
            "last": rule.rows[-1].size,
        })
'''),)),
    Form("DUPLICATE_FUNCTION/override", "wrapping: three short statements of a longer method", FLAGGED, '''from app.links import Links


class Signed(Links):
    def told(self, rule, day):  # <-
        self.count += 1
        total = sum(row.size * row.price for row in rule.rows if row.day == day)
        self.totals[rule.name, day] = round(total * rule.owner.rate, 2)
        self.history.append((rule.name, day.isoformat(), total, rule.owner.name))
''', "app/signed.py", existing=(("app/links.py", '''class Links:
    def told(self, rule, day):
        total = sum(row.size * row.price for row in rule.rows if row.day == day)
        self.totals[rule.name, day] = round(total * rule.owner.rate, 2)
        self.history.append((rule.name, day.isoformat(), total, rule.owner.name))
'''),)),
    Form("DUPLICATE_FUNCTION/override", "binding: the base is another class where its import fails", NOT_FLAGGED, OVERRIDE.replace(
        "from app.views import BaseUpload", "try:\n    from app.views import BaseUpload\nexcept ImportError:\n    BaseUpload = object"), "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/override", "binding: another import of the file may fail", FLAGGED, OVERRIDE.replace("def save(self, form):", "def save(self, form):  # <-").replace(
        "from app.views import BaseUpload", "from app.views import BaseUpload\ntry:\n    import magic\nexcept ImportError:\n    magic = None"), "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/override", "strings: a comment says that both are kept on purpose", NOT_FLAGGED, OVERRIDE.replace(
        "    def save", "    # These steps intentionally duplicate those of BaseUpload:\n    # the two flows are to change on their own.\n    def save"), "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/override", "strings: a comment only names the base class", FLAGGED, OVERRIDE.replace(
        "    def save(self, form):", "    # The steps are a copy of those of BaseUpload.\n    def save(self, form):  # <-"), "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/override", "binding: the same class is imported from two places", FLAGGED, OVERRIDE.replace(
        "from app.views import BaseUpload", "try:\n    from app.views import BaseUpload\nexcept ImportError:\n    from views import BaseUpload").replace(
        "def save(self, form):", "def save(self, form):  # <-"), "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/override", "receiver: only the mixin beside the base has another definition", FLAGGED, OVERRIDE.replace(
        "from app.views import BaseUpload", "from app.views import BaseUpload\ntry:\n    from magic import Mixin\nexcept ImportError:\n    Mixin = object").replace(
        "(BaseUpload)", "(Mixin, BaseUpload)").replace(
        "def save(self, form):", "def save(self, form):  # <-"), "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/override", "strings: the comment stands at another class of the file", FLAGGED, OVERRIDE.replace(
        "from app.views import BaseUpload", "from app.views import BaseUpload\n\n\nclass Row:\n    # deliberately duplicates the names of BaseUpload\n    name = 1").replace(
        "def save(self, form):", "def save(self, form):  # <-"), "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/override", "strings: the comment copies something else on purpose", FLAGGED, OVERRIDE.replace(
        "    def save(self, form):", "    # BaseUpload hands over its form: intentionally copy the dict first.\n    def save(self, form):").replace(
        "def save(self, form):", "def save(self, form):  # <-"), "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/override", "strings: the comment says that it is not on purpose", FLAGGED, OVERRIDE.replace(
        "    def save(self, form):", "    # This is not a deliberate copy of BaseUpload.\n    def save(self, form):").replace(
        "def save(self, form):", "def save(self, form):  # <-"), "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/override", "strings: the purpose and the class stand in two sentences", FLAGGED, OVERRIDE.replace(
        "    def save(self, form):", "    # The keys are a deliberate copy of the header. BaseUpload reads them.\n    def save(self, form):").replace(
        "def save(self, form):", "def save(self, form):  # <-"), "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/override", "strings: the comment wants the copy gone", FLAGGED, OVERRIDE.replace(
        "    def save(self, form):", "    # This should not be a deliberate copy of BaseUpload.save, join them.\n    def save(self, form):").replace(
        "def save(self, form):", "def save(self, form):  # <-"), "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/override", "strings: the comment asks about the copy", FLAGGED, OVERRIDE.replace(
        "    def save(self, form):", "    # Is this intentionally a copy of BaseUpload.save? Ask Ann.\n    def save(self, form):").replace(
        "def save(self, form):", "def save(self, form):  # <-"), "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/override", "strings: the comment is a task", FLAGGED, OVERRIDE.replace(
        "    def save(self, form):", "    # TODO: stop this deliberate copy of BaseUpload.save\n    def save(self, form):").replace(
        "def save(self, form):", "def save(self, form):  # <-"), "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/override", "strings: the class itself repeats something on purpose", FLAGGED, OVERRIDE.replace(
        "    def save(self, form):", "    # BaseUpload intentionally repeats the query when it fails.\n    def save(self, form):").replace(
        "def save(self, form):", "def save(self, form):  # <-"), "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/override", "strings: the class returns a copy on purpose", FLAGGED, OVERRIDE.replace(
        "    def save(self, form):", "    # BaseUpload deliberately returns a copy of the rows.\n    def save(self, form):").replace(
        "def save(self, form):", "def save(self, form):  # <-"), "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/override", "binding: only one of two bases that lead to the class may be missing", FLAGGED, OVERRIDE.replace(
        "from app.views import BaseUpload", "from app.views import BaseUpload\ntry:\n    from app.mid import Mid\nexcept ImportError:\n    Mid = object").replace(
        "(BaseUpload)", "(Mid, BaseUpload)").replace(
        "def save(self, form):", "def save(self, form):  # <-"), "app/uploads.py", existing=(BASE_VIEW, ("app/mid.py", "from app.views import BaseUpload\n\n\nclass Mid(BaseUpload):\n    kind = 1\n"))),
    Form("DUPLICATE_FUNCTION/override", "receiver: the base is a class of a library that has the name of a class of the file", NOT_FLAGGED, "import views\n\n\n" + OVERRIDE.partition("\n\n\n")[2].replace(
        "(BaseUpload)", "(views.BaseUpload)") + "\n\n" + BASE_VIEW[1], "app/uploads.py"),
    Form("DUPLICATE_FUNCTION/override", "receiver: the base is a class inside another class of the file", FLAGGED, OVERRIDE.partition("\n\n\n")[2].replace(
        "(BaseUpload)", "(Views.BaseUpload)") + "\n\nclass Views:\n" + "".join("    " + line for line in BASE_VIEW[1].replace("def save(self, form):", "def save(self, form):  # <-").splitlines(True)), "app/uploads.py"),
    Form("DUPLICATE_FUNCTION/override", "receiver: the base is a class that another class of the file inherits", FLAGGED, OVERRIDE.partition("\n\n\n")[2].replace(
        "(BaseUpload)", "(Pages.BaseUpload)") + "\n\nclass Views:\n" + "".join("    " + line for line in BASE_VIEW[1].replace("def save(self, form):", "def save(self, form):  # <-").splitlines(True)) + "\n\nclass Pages(Views):\n    kind = 1\n", "app/uploads.py"),
    Form("DUPLICATE_FUNCTION/override", "strings: the comment at the end of the line", NOT_FLAGGED, OVERRIDE.replace(
        "    def save(self, form):", "    def save(self, form):  # kept separate from BaseUpload on purpose"), "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/override", "receiver: the overriding method gives a subclass", NOT_FLAGGED, '''from app.meshes import Mesh, Meshes


class CarMesh(Mesh):
    pass


class Cars(Meshes):
    def pick(self, index: int) -> CarMesh:
        if index < 0 or index >= len(self._parts):
            raise IndexError("part index out of range", index, len(self._parts))
        self.history.append(("pick", index))
        return self._parts[index]
''', "app/cars.py", existing=(("app/meshes.py", '''class Mesh:
    pass


class Meshes:
    def pick(self, index: int) -> Mesh:
        if index < 0 or index >= len(self._parts):
            raise IndexError("part index out of range", index, len(self._parts))
        self.history.append(("pick", index))
        return self._parts[index]
'''),)),
    Form("DUPLICATE_FUNCTION/override", "receiver: a list of the subclass, the hint is a text", NOT_FLAGGED, '''from app.meshes import Mesh, Meshes


class CarMesh(Mesh):
    pass


class Cars(Meshes):
    def pick(self, index: int) -> "list[CarMesh]":
        if index < 0 or index >= len(self._parts):
            raise IndexError("part index out of range", index, len(self._parts))
        self.history.append(("pick", index))
        return self._parts[index]
''', "app/cars.py", existing=(("app/meshes.py", '''class Mesh:
    pass


class Meshes:
    def pick(self, index: int) -> list[Mesh]:
        if index < 0 or index >= len(self._parts):
            raise IndexError("part index out of range", index, len(self._parts))
        self.history.append(("pick", index))
        return self._parts[index]
'''),)),
    Form("DUPLICATE_FUNCTION/override", "receiver: the overriding method gives a subclass, its body is long", FLAGGED, '''from app.meshes import Mesh, Meshes


class CarMesh(Mesh):
    pass


class Cars(Meshes):
    def pick(self, index: int) -> CarMesh:  # <-
        if index < 0 or index >= len(self._parts):
            raise IndexError("part index out of range", index, len(self._parts))
        self.history.append(("pick", index))
        if self.log is not None:
            self.log.write("picked", index)
        self.last = index
        return self._parts[index]
''', "app/cars.py", existing=(("app/meshes.py", '''class Mesh:
    pass


class Meshes:
    def pick(self, index: int) -> Mesh:
        if index < 0 or index >= len(self._parts):
            raise IndexError("part index out of range", index, len(self._parts))
        self.history.append(("pick", index))
        if self.log is not None:
            self.log.write("picked", index)
        self.last = index
        return self._parts[index]
'''),)),
    Form("DUPLICATE_FUNCTION/override", "receiver: the overriding method gives the same", FLAGGED, '''from app.meshes import Mesh, Meshes


class CarMesh(Mesh):
    pass


class Cars(Meshes):
    def pick(self, index: int) -> Mesh:  # <-
        if index < 0 or index >= len(self._parts):
            raise IndexError("part index out of range", index, len(self._parts))
        self.history.append(("pick", index))
        return self._parts[index]
''', "app/cars.py", existing=(("app/meshes.py", '''class Mesh:
    pass


class Meshes:
    def pick(self, index: int) -> Mesh:
        if index < 0 or index >= len(self._parts):
            raise IndexError("part index out of range", index, len(self._parts))
        self.history.append(("pick", index))
        return self._parts[index]
'''),)),
    Form("DUPLICATE_FUNCTION/override", "receiver: the overriding method names a type that is no subclass", FLAGGED, '''from app.meshes import Mesh, Meshes


class CarMesh(Mesh):
    pass


class Cars(Meshes):
    def pick(self, index: int) -> str:  # <-
        if index < 0 or index >= len(self._parts):
            raise IndexError("part index out of range", index, len(self._parts))
        self.history.append(("pick", index))
        return self._parts[index]
''', "app/cars.py", existing=(("app/meshes.py", '''class Mesh:
    pass


class Meshes:
    def pick(self, index: int) -> Mesh:
        if index < 0 or index >= len(self._parts):
            raise IndexError("part index out of range", index, len(self._parts))
        self.history.append(("pick", index))
        return self._parts[index]
'''),)),
    Form("DUPLICATE_FUNCTION/override", "receiver: only the overriding method has a hint", FLAGGED, '''from app.meshes import Mesh, Meshes


class CarMesh(Mesh):
    pass


class Cars(Meshes):
    def pick(self, index: int) -> Meshes:  # <-
        if index < 0 or index >= len(self._parts):
            raise IndexError("part index out of range", index, len(self._parts))
        self.history.append(("pick", index))
        return self._parts[index]
''', "app/cars.py", existing=(("app/meshes.py", '''class Mesh:
    pass


class Meshes:
    def pick(self, index: int) -> "Mesh":
        if index < 0 or index >= len(self._parts):
            raise IndexError("part index out of range", index, len(self._parts))
        self.history.append(("pick", index))
        return self._parts[index]
'''),)),
    Form("DUPLICATE_FUNCTION/override", "wrapping: the overriding method calls super()", NOT_FLAGGED, '''from app.views import BaseUpload


class ImageUpload(BaseUpload):
    def save(self, form):
        self.make_preview(form.cleaned_data["file"])
        return super().save(form)
''', "app/uploads.py", existing=(BASE_VIEW,)),
    Form("DUPLICATE_FUNCTION/possible-copy", "naming: a line more than the existing function", FLAGGED, '''def close_order(invoice, user):  # <-
    audit("close")
    invoice.status = "closed"
    invoice.closed_by = user
    invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
    notify_owner(invoice.owner, "closed", {"number": invoice.number, "total": invoice.total})
    history.add(invoice, user, "closed", {"number": invoice.number, "total": invoice.total})
    mailer.send(invoice.owner.email, "closed", {"number": invoice.number, "total": invoice.total})
    return invoice
''', existing=(EXISTING,)),
    Form("DUPLICATE_FUNCTION/possible-copy", "wrapping: the copy is a method, the existing one a function", FLAGGED, '''class OrderService:
    def close(self, invoice, user):  # <-
        audit("close")
        invoice.status = "closed"
        invoice.closed_by = user
        invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
        notify_owner(invoice.owner, "closed", {"number": invoice.number, "total": invoice.total})
        history.add(invoice, user, "closed", {"number": invoice.number, "total": invoice.total})
        mailer.send(invoice.owner.email, "closed", {"number": invoice.number, "total": invoice.total})
        return invoice
''', existing=(EXISTING,)),
    Form("DUPLICATE_FUNCTION/possible-copy", "binding: a review of the whole project (empty tree base)", FLAGGED, '''def close_order(invoice, user):  # <-
    audit("close")
    invoice.status = "closed"
    invoice.closed_by = user
    invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
    notify_owner(invoice.owner, "closed", {"number": invoice.number, "total": invoice.total})
    history.add(invoice, user, "closed", {"number": invoice.number, "total": invoice.total})
    mailer.send(invoice.owner.email, "closed", {"number": invoice.number, "total": invoice.total})
    return invoice
''', path="app/a_orders.py", new=(EXISTING,), base="tree"),
    Form("DUPLICATE_FUNCTION/possible-copy", "receiver: namespace folders of one package (no __init__.py)", FLAGGED, '''def normalize_video_connection(connection):  # <-
    log_connection("video")
    url = connection.get("url", connection.get("base_url", "")).rstrip("/").lower()
    key = connection.get("key", connection.get("api_key", "")).strip()
    config = dict(connection.get("config", {}), timeout=connection.get("timeout", 30))
    return {"url": url, "key": key, "config": config}
''', path="app/utils/videos/connections.py", existing=(("app/utils/images/connections.py", '''def normalize_image_connection(connection):
    url = connection.get("url", connection.get("base_url", "")).rstrip("/").lower()
    key = connection.get("key", connection.get("api_key", "")).strip()
    config = dict(connection.get("config", {}), timeout=connection.get("timeout", 30))
    return {"url": url, "key": key, "config": config}
'''),)),
    Form("DUPLICATE_FUNCTION/function-copy", "iteration: copies of two tests", NOT_FLAGGED, '''def test_close():
    invoice = make_invoice()
    invoice.status = "closed"
    invoice.save()
    assert invoice.closed
''', path="tests/test_orders.py", existing=(("tests/test_billing.py", '''def test_close_invoice():
    invoice = make_invoice()
    invoice.status = "closed"
    invoice.save()
    assert invoice.closed
'''),)),
    Form("DUPLICATE_FUNCTION/method-copy", "arguments: two dense lines of a loop", NOT_FLAGGED, '''class Renderer:
    def footer(self, canvas):
        for index, line in enumerate(self.invoice.footer_text.split("\\n")[::-1]):
            canvas.drawCentredString(self.pagesize[0] / 2, 25 + (3.5 * index) * self.unit, self.normalize(line.strip()))
''', existing=(("app/pdf.py", '''class OtherRenderer:
    def other_page(self, canvas):
        for index, line in enumerate(self.invoice.footer_text.split("\\n")[::-1]):
            canvas.drawCentredString(self.pagesize[0] / 2, 25 + (3.5 * index) * self.unit, self.normalize(line.strip()))
'''),)),
    Form("DUPLICATE_FUNCTION/likely-copy", "expression: a guard that returns False in one, the same test with and in the other", FLAGGED, '''def is_reviewer(user, conference):  # <-
    if not user.is_authenticated:
        return False
    return ConferenceReviewer.objects.filter(reviewer=user, conference=conference, active=True).exists()
''', existing=(("app/permissions.py", '''def may_review(person, event):
    return person.is_authenticated and ConferenceReviewer.objects.filter(reviewer=person, conference=event, active=True).exists()
'''),)),
    Form("DUPLICATE_FUNCTION/possible-copy", "placement: product code in a package named seed", FLAGGED, '''def meter_rows(template, session):  # <-
    answer = session.get(template.url, timeout=30)
    answer.raise_for_status()
    rows = [row for row in answer.json()["rows"] if row["meter"]]
    template.last_read = max(row["read_at"] for row in rows)
    template.save(update_fields=["last_read"])
    return rows
''', path="seed/views/meters.py", existing=(("seed/views/reports.py", '''def report_rows(template, session):
    answer = session.get(template.url, timeout=30)
    answer.raise_for_status()
    rows = [row for row in answer.json()["rows"] if row["meter"]]
    template.last_read = max(row["read_at"] for row in rows)
    template.save(update_fields=["last_read"])
    return rows
'''),)),
    Form("DUPLICATE_FUNCTION/function-copy", "arguments: input guards only", NOT_FLAGGED, '''def tool_a(request, user):
    if not request:
        return {"error": "request is required"}
    if not user:
        return {"error": "user is required"}
    if not user.is_active:
        return {"error": "inactive"}
    return run_a(request)
''', existing=(("app/tools_b.py", '''def tool_b(request, user):
    if not request:
        return {"error": "request is required"}
    if not user:
        return {"error": "user is required"}
    if not user.is_active:
        return {"error": "inactive"}
    return run_b(request)
'''),)),
    Form("DUPLICATE_FUNCTION/function-copy", "naming: main() of an Ansible module declares its argument_spec", NOT_FLAGGED, '''def main():
    endpoint = "reverse_proxy/location"
    key_to_check_for_changes = []
    module = UTMModule(
        argument_spec=dict(
            name=dict(type="str", required=True),
        ),
        supports_check_mode=True,
    )
    try:
        UTM(module, endpoint, key_to_check_for_changes, info_only=True).execute()
    except Exception as error:
        module.fail_json(msg=str(error))
''', path="plugins/modules/utm_proxy_location_info.py", existing=(("plugins/modules/utm_aaa_group_info.py", '''def main():
    endpoint = "aaa/group"
    key_to_check_for_changes = []
    module = UTMModule(
        argument_spec=dict(
            name=dict(type="str", required=True),
        ),
        supports_check_mode=True,
    )
    try:
        UTM(module, endpoint, key_to_check_for_changes, info_only=True).execute()
    except Exception as error:
        module.fail_json(msg=str(error))
'''),)),
    Form("DUPLICATE_FUNCTION/possible-copy", "naming: the same statements in a main() that declares no options", FLAGGED, '''def main():  # <-
    endpoint = "reverse_proxy/location"
    key_to_check_for_changes = []
    client = UTMClient(
        options=dict(
            name=dict(type="str", required=True),
        ),
        supports_check_mode=True,
    )
    try:
        UTM(client, endpoint, key_to_check_for_changes, info_only=True).execute()
    except Exception as error:
        client.fail_json(msg=str(error))
''', path="tools/location_info.py", existing=(("tools/group_info.py", '''def main():
    endpoint = "aaa/group"
    key_to_check_for_changes = []
    client = UTMClient(
        options=dict(
            name=dict(type="str", required=True),
        ),
        supports_check_mode=True,
    )
    try:
        UTM(client, endpoint, key_to_check_for_changes, info_only=True).execute()
    except Exception as error:
        client.fail_json(msg=str(error))
'''),)),
    Form("DUPLICATE_FUNCTION/possible-copy", "binding: both copies new in the branch", FLAGGED, '''def close_order(invoice, user):  # <-
    audit("close")
    invoice.status = "closed"
    invoice.closed_by = user
    invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
    notify_owner(invoice.owner, "closed", {"number": invoice.number, "total": invoice.total})
    history.add(invoice, user, "closed", {"number": invoice.number, "total": invoice.total})
    mailer.send(invoice.owner.email, "closed", {"number": invoice.number, "total": invoice.total})
    return invoice
''', path="app/a_orders.py", new=(EXISTING,)),
    Form("DUPLICATE_FUNCTION/possible-copy", "wrapping: both copies new in the branch, one a method", FLAGGED, '''class OrderService:
    def close(self, invoice, user):  # <-
        audit("close")
        invoice.status = "closed"
        invoice.closed_by = user
        invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
        notify_owner(invoice.owner, "closed", {"number": invoice.number, "total": invoice.total})
        history.add(invoice, user, "closed", {"number": invoice.number, "total": invoice.total})
        mailer.send(invoice.owner.email, "closed", {"number": invoice.number, "total": invoice.total})
        return invoice
''', path="app/a_orders.py", new=(EXISTING,)),
    Form("DUPLICATE_FUNCTION/function-copy", "iteration: both new copies are tests", NOT_FLAGGED, '''def test_close():
    invoice = make_invoice()
    invoice.status = "closed"
    invoice.save()
    assert invoice.closed
''', path="tests/test_orders.py", new=(("tests/test_billing.py", '''def test_close_invoice():
    invoice = make_invoice()
    invoice.status = "closed"
    invoice.save()
    assert invoice.closed
'''),)),
    Form("DUPLICATE_FUNCTION/likely-copy", "iteration: three long lines, one more in the existing function", FLAGGED, '''def show_play(play, server):  # <-
    label = "(%s) %s" % (play["playbook"]["id"], play["playbook"]["name"] or play["playbook"]["path"])
    play["report"] = "%s/playbooks/%s.html" % (server, play["playbook"]["id"])
    play["playbook"] = label
    return play
''', existing=(("app/records.py", '''def show_record(record, server):
    label = "(%s) %s" % (record["playbook"]["id"], record["playbook"]["name"] or record["playbook"]["path"])
    record["report"] = "%s/playbooks/%s.html" % (server, record["playbook"]["id"])
    record["playbook"] = label
    print(record["key"])
    return record
'''),)),
    Form("DUPLICATE_FUNCTION/possible-copy", "async: a long async function copied", FLAGGED, '''async def close_order(order, user):  # <-
    order.status = "closed"
    order.closed_by = user
    order.save(update_fields=["status", "closed_by", "closed_at", "total"])
    notify_owner(order.owner, "closed", {"number": order.number, "total": order.total})
    history.add(order, user, "closed", {"number": order.number, "total": order.total})
    mailer.send(order.owner.email, "closed", {"number": order.number, "total": order.total})
    return order
''', path="app/orders.py", existing=(("app/bills.py", '''async def close_bill(invoice, user):
    invoice.status = "closed"
    invoice.closed_by = user
    invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
    notify_owner(invoice.owner, "closed", {"number": invoice.number, "total": invoice.total})
    history.add(invoice, user, "closed", {"number": invoice.number, "total": invoice.total})
    mailer.send(invoice.owner.email, "closed", {"number": invoice.number, "total": invoice.total})
    return invoice
'''),)),
    Form("DUPLICATE_FUNCTION/function-copy", "strings: every statement has another text", NOT_FLAGGED, EXISTING[1].replace(
        "closed", "opened"), path="app/orders.py", existing=(EXISTING,)),
    Form("DUPLICATE_FUNCTION/possible-copy", "naming: a long method of two classes", FLAGGED, '''class Orders:
    def close(self, order, user):  # <-
        order.status = "closed"
        order.closed_by = user
        order.save(update_fields=["status", "closed_by", "closed_at", "total"])
        notify_owner(order.owner, "closed", {"number": order.number, "total": order.total})
        history.add(order, user, "closed", {"number": order.number, "total": order.total})
        mailer.send(order.owner.email, "closed", {"number": order.number, "total": order.total})
        return order
''', path="app/orders.py", existing=(("app/bills.py", '''class Bills:
    def finish(self, invoice, user):
        invoice.status = "closed"
        invoice.closed_by = user
        invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
        notify_owner(invoice.owner, "closed", {"number": invoice.number, "total": invoice.total})
        history.add(invoice, user, "closed", {"number": invoice.number, "total": invoice.total})
        mailer.send(invoice.owner.email, "closed", {"number": invoice.number, "total": invoice.total})
        return invoice
'''),)),
    Form("DUPLICATE_FUNCTION/possible-copy", "async: a long async method of two classes", FLAGGED, '''class Orders:
    async def close(self, order, user):  # <-
        order.status = "closed"
        order.closed_by = user
        order.save(update_fields=["status", "closed_by", "closed_at", "total"])
        notify_owner(order.owner, "closed", {"number": order.number, "total": order.total})
        history.add(order, user, "closed", {"number": order.number, "total": order.total})
        mailer.send(order.owner.email, "closed", {"number": order.number, "total": order.total})
        return order
''', path="app/orders.py", existing=(("app/bills.py", '''class Bills:
    async def finish(self, invoice, user):
        invoice.status = "closed"
        invoice.closed_by = user
        invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
        notify_owner(invoice.owner, "closed", {"number": invoice.number, "total": invoice.total})
        history.add(invoice, user, "closed", {"number": invoice.number, "total": invoice.total})
        mailer.send(invoice.owner.email, "closed", {"number": invoice.number, "total": invoice.total})
        return invoice
'''),)),
    Form("DUPLICATE_FUNCTION/possible-copy", "naming: three long functions of one other file", FLAGGED, '''def close(order, user):  # <-
    order.status = "closed"
    order.closed_by = user
    order.save(update_fields=["status", "closed_by", "closed_at", "total"])
    notify_owner(order.owner, "closed", {"number": order.number, "total": order.total})
    history.add(order, user, "closed", {"number": order.number, "total": order.total})
    mailer.send(order.owner.email, "closed", {"number": order.number, "total": order.total})
    return order


def pay(order, user):
    order.status = "paid"
    order.closed_by = user
    order.save(update_fields=["status", "closed_by", "closed_at", "total"])
    notify_owner(order.owner, "paid", {"number": order.number, "total": order.total})
    history.add(order, user, "paid", {"number": order.number, "total": order.total})
    mailer.send(order.owner.email, "paid", {"number": order.number, "total": order.total})
    return order


def drop(order, user):
    order.status = "dropped"
    order.closed_by = user
    order.save(update_fields=["status", "closed_by", "closed_at", "total"])
    notify_owner(order.owner, "dropped", {"number": order.number, "total": order.total})
    history.add(order, user, "dropped", {"number": order.number, "total": order.total})
    mailer.send(order.owner.email, "dropped", {"number": order.number, "total": order.total})
    return order
''', path="app/orders.py", existing=(("app/bills.py", '''def close_bill(invoice, user):
    invoice.status = "closed"
    invoice.closed_by = user
    invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
    notify_owner(invoice.owner, "closed", {"number": invoice.number, "total": invoice.total})
    history.add(invoice, user, "closed", {"number": invoice.number, "total": invoice.total})
    mailer.send(invoice.owner.email, "closed", {"number": invoice.number, "total": invoice.total})
    return invoice


def pay_bill(invoice, user):
    invoice.status = "paid"
    invoice.closed_by = user
    invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
    notify_owner(invoice.owner, "paid", {"number": invoice.number, "total": invoice.total})
    history.add(invoice, user, "paid", {"number": invoice.number, "total": invoice.total})
    mailer.send(invoice.owner.email, "paid", {"number": invoice.number, "total": invoice.total})
    return invoice


def drop_bill(invoice, user):
    invoice.status = "dropped"
    invoice.closed_by = user
    invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
    notify_owner(invoice.owner, "dropped", {"number": invoice.number, "total": invoice.total})
    history.add(invoice, user, "dropped", {"number": invoice.number, "total": invoice.total})
    mailer.send(invoice.owner.email, "dropped", {"number": invoice.number, "total": invoice.total})
    return invoice
'''),)),
    Form("DUPLICATE_FUNCTION/whole-copy", "arguments: an equal function that saves little", NOT_FLAGGED, '''class Teams(Page):
    def can_add(self, request):
        return request.user.is_staff and request.user.team_id == self.team_id and not self.is_closed
''', path="app/teams.py", existing=(("app/pages.py", '''class Pages(Page):
    def can_add(self, request):
        return request.user.is_staff and request.user.team_id == self.team_id and not self.is_closed
'''),)),
    Form("DUPLICATE_FUNCTION/likely-copy", "wrapping: the sync and the async form of one function", NOT_FLAGGED,
         EXISTING[1].replace("def close", "async def close").replace("    invoice.save", "    await invoice.save"),
         path="app/async_billing.py", existing=(EXISTING,)),
    Form("DUPLICATE_FUNCTION/script-copy", "naming: another name of a variable", FLAGGED, CLOSE_ORDER_SCRIPT,
         path="src/orders.ts", existing=(("src/billing.ts", CLOSE_INVOICE),)),
    Form("DUPLICATE_FUNCTION/script-copy", "receiver: symlink to the existing file", NOT_FLAGGED, "SYMLINK src/billing.ts\n",
         path="tools/billing.ts", existing=(("src/billing.ts", CLOSE_INVOICE),)),
    Form("DUPLICATE_FUNCTION/script-copy", "receiver: a copy between two apps, each with its own package.json", NOT_FLAGGED,
         CLOSE_ORDER_SCRIPT.replace("  // <-", ""), path="mobile/src/orders.ts", existing=(
             ("mobile/package.json", '{"name": "mobile", "private": true}\n'), ("web/package.json", '{"name": "web", "private": true}\n'),
             ("web/src/billing.ts", CLOSE_INVOICE))),
    Form("DUPLICATE_FUNCTION/script-copy", "receiver: an app copies a library package it depends on", FLAGGED, CLOSE_ORDER_SCRIPT,
         path="apps/web/src/orders.ts", existing=(
             ("apps/web/package.json", '{"name": "web", "private": true, "dependencies": {"@acme/billing": "*"}}\n'),
             ("apps/web/src/pay.ts", "import { price } from '@acme/billing';\nexport const PAID = price(1);\n"),
             ("packages/billing/package.json", '{"name": "@acme/billing", "main": "src/billing.ts"}\n'),
             ("packages/billing/src/billing.ts", CLOSE_INVOICE + "export const price = (count) => count * 2;\n"))),
    Form("DUPLICATE_FUNCTION/script-copy", "js: both copies new in the branch", FLAGGED, CLOSE_ORDER_SCRIPT, path="src/orders.ts",
         new=(("src/billing.ts", CLOSE_INVOICE),)),
    Form("DUPLICATE_FUNCTION/script-copy", "binding: the same call names another module in each file", NOT_FLAGGED,
         "import { saveInvoice, notifyOwner, auditLog } from './mail';\n" + CLOSE_ORDER_SCRIPT.replace("  // <-", ""), path="src/orders.ts",
         existing=(("src/billing.ts", "import { saveInvoice, notifyOwner, auditLog } from './store';\n" + CLOSE_INVOICE),
                   *((path, "export const saveInvoice = 1, notifyOwner = 2, auditLog = 3;\n") for path in ("src/mail.ts", "src/store.ts")))),
    Form("DUPLICATE_FUNCTION/proven-script-copy", "wrapping: a component, the copy starts on another line", FLAGGED,
         "// the form of the edit page\n" * 40 + MACHINE_FORM.replace("CreateMachine", "EditMachine").replace("onDone }) {", "onDone }) {  // <-"),
         path="src/features/edit/EditMachine.jsx", existing=(
             ("src/features/create/CreateMachine.jsx", MACHINE_FORM), ("src/shared/api.js", "export const saveMachine = (body) => fetch('/m', body);\n"))),
    Form("DUPLICATE_FUNCTION/proven-script-copy", "receiver: the same file in two folders that do not know each other", NOT_FLAGGED,
         MACHINE_FORM.replace("CreateMachine", "EditMachine"), path="src/features/edit/Machine.jsx", existing=(
             ("src/features/create/Machine.jsx", MACHINE_FORM), ("src/shared/api.js", "export const saveMachine = (body) => fetch('/m', body);\n"))),
    Form("DUPLICATE_FUNCTION/proven-script-copy", "js: a comment says that the copy is known", NOT_FLAGGED,
         MACHINE_FORM.replace("CreateMachine", "EditMachine").replace("export function", "// copied from CreateMachine: the two are built apart\nexport function", 1),
         path="src/features/edit/EditMachine.jsx", existing=(
             ("src/features/create/CreateMachine.jsx", MACHINE_FORM), ("src/shared/api.js", "export const saveMachine = (body) => fetch('/m', body);\n"))),
    Form("DUPLICATE_FUNCTION/script-copy", "strings: markup that shows no value", NOT_FLAGGED, SKELETON.format(name="OrdersLoading"),
         path="src/orders/OrdersLoading.jsx", existing=(("src/bills/BillsLoading.jsx", SKELETON.format(name="BillsLoading")),)),
    Form("DUPLICATE_FUNCTION/script-copy", "receiver: a bundle without a header, names numbered by the bundler", NOT_FLAGGED,
         CLOSE_ORDER_SCRIPT.replace("  // <-", "").replace("export ", "") + NUMBERED_BY_A_BUNDLER, path="vendor/pay.js",
         existing=(("src/billing.js", CLOSE_INVOICE),)),
    Form("DUPLICATE_FUNCTION/script-copy", "receiver: a package kept as a mirror of another one", NOT_FLAGGED, CLOSE_INVOICE,
         path="editions/pro/src/billing.ts", existing=(("editions/free/src/billing.ts", CLOSE_INVOICE), *MIRRORED_FILES)),
    Form("DUPLICATE_FUNCTION/script-copy", "receiver: another file of a mirrored package", FLAGGED, CLOSE_ORDER_SCRIPT,
         path="editions/pro/src/orders.ts", existing=(("editions/pro/src/billing.ts", CLOSE_INVOICE), *MIRRORED_FILES)),
    Form("DUPLICATE_FUNCTION/script-copy", "receiver: servers a test of another language starts", NOT_FLAGGED,
         CLOSE_ORDER_SCRIPT.replace("  // <-", ""), path="server/tests-py/shop/orders.js", existing=(("server/tests-py/shop/billing.js", CLOSE_INVOICE),)),
    Form("DUPLICATE_FUNCTION/script-copy", "binding: constructors that only keep what they get", NOT_FLAGGED,
         KEEPING_CLASS.format(name="Orders", more=""), path="src/orders.ts", existing=(("src/bills.ts", KEEPING_CLASS.format(name="Bills", more="")),)),
    Form("DUPLICATE_FUNCTION/proven-script-copy", "binding: constructors that do work", FLAGGED,
         KEEPING_CLASS.format(name="Orders", more=WORK_OF_A_CONSTRUCTOR).replace("onError) {", "onError) {  // <-"), path="src/orders.ts",
         existing=(("src/bills.ts", KEEPING_CLASS.format(name="Bills", more=WORK_OF_A_CONSTRUCTOR)),)),
    Form("DUPLICATE_FUNCTION/same-script-type", "js: an interface with the fields of a type, in another order", FLAGGED,
         "export interface OrderRow {  // <-\n  total: number;\n  id: string;\n  owner: { id: string; name: string };\n  state: 'open' | 'closed';\n  createdAt: Date;\n}\n",
         path="src/orders.ts", existing=(("src/bills.ts", BILL_ROW),)),
    Form("DUPLICATE_FUNCTION/same-script-type", "naming: the props of two components", NOT_FLAGGED, BILL_ROW.replace("BillRow", "OrderCardProps"),
         path="src/orders.tsx", existing=(("src/bills.tsx", BILL_ROW.replace("BillRow", "BillCardProps")),)),
    Form("DUPLICATE_FUNCTION/same-script-type", "js: a type with one field more", NOT_FLAGGED,
         BILL_ROW.replace("BillRow", "OrderRow").replace("  id: string,\n", "  id: string,\n  room: string,\n", 1), path="src/orders.ts", existing=(("src/bills.ts", BILL_ROW),)),
    Form("DUPLICATE_FUNCTION/same-script-type", "js: three fields, two of them with types of their own", FLAGGED,
         "export interface OrderStats {  // <-\n  byState: Record<string, number>;\n  byOwner: Record<string, number>;\n  total: number;\n}\n", path="src/orders.ts", existing=(("src/bills.ts", "export interface BillStats {\n  byState: Record<string, number>;\n  byOwner: Record<string, number>;\n  total: number;\n}\n"),)),
    Form("DUPLICATE_FUNCTION/same-script-type", "js: two fields with each other's unions, one part in a line", NOT_FLAGGED,
         UNION_ROW.format(name="OrderRow", first="'open'", second="'closed'"), path="src/orders.ts", existing=(("src/bills.ts", UNION_ROW.format(name="BillRow", first="'closed'", second="'open'")),)),
    Form("DUPLICATE_FUNCTION/same-script-type", "js: two fields with each other's parameters", NOT_FLAGGED,
         RECORD_ROW.format(name="OrderRow", first="number", second="Date"), path="src/orders.ts", existing=(("src/bills.ts", RECORD_ROW.format(name="BillRow", first="Date", second="number")),)),
    Form("DUPLICATE_FUNCTION/short-script-copy", "naming: a function another file has under this name", FLAGGED,
         DUE_LABEL.replace("(order) {", "(order) {  // <-"), path="src/pages/orders.ts", existing=(("src/lib/labels.ts", DUE_LABEL), ("src/main.ts", SHOWS_ORDERS))),
    Form("DUPLICATE_FUNCTION/short-script-copy", "naming: another name", NOT_FLAGGED,
         DUE_LABEL.replace("dueLabel", "stateLabel"), path="src/pages/orders.ts", existing=(("src/lib/labels.ts", DUE_LABEL), ("src/main.ts", SHOWS_ORDERS))),
    Form("DUPLICATE_FUNCTION/short-script-copy", "strings: another text in it", NOT_FLAGGED,
         DUE_LABEL.replace("due soon", "due"), path="src/pages/orders.ts", existing=(("src/lib/labels.ts", DUE_LABEL), ("src/main.ts", SHOWS_ORDERS))),
    Form("DUPLICATE_FUNCTION/short-script-copy", "js: an idiom of the language", NOT_FLAGGED,
         IS_RECORD, path="src/pages/orders.ts", existing=(("src/lib/labels.ts", IS_RECORD), ("src/main.ts", SHOWS_ORDERS.replace("dueLabel", "isRecord")))),
    Form("DUPLICATE_FUNCTION/short-script-copy", "comments: a comment says that it is known", NOT_FLAGGED,
         "// copied from lib/labels: this page is served alone\n" + DUE_LABEL, path="src/pages/orders.ts", existing=(("src/lib/labels.ts", DUE_LABEL), ("src/main.ts", SHOWS_ORDERS))),
    Form("DUPLICATE_FUNCTION/short-script-copy", "receiver: two programs that share no module", NOT_FLAGGED, DUE_LABEL, path="shop/src/orders.ts",
         existing=(("bank/src/labels.ts", DUE_LABEL), ("bank/package.json", '{"name": "bank"}\n'), ("shop/package.json", '{"name": "shop"}\n'))),
    Form("DUPLICATE_FUNCTION/short-script-copy", "wrapping: twice inside other functions of one file", FLAGGED, LABELS_TWICE, path="src/pages/orders.ts"),
    Form("DUPLICATE_FUNCTION/short-script-copy", "binding: inside other functions, with a name of theirs", NOT_FLAGGED,
         LABELS_TWICE.replace("(orders)", "(orders, soon)").replace("< 14", "< soon").replace("  // <-", ""), path="src/pages/orders.ts"),
    Form("DUPLICATE_FUNCTION/short-script-copy", "binding: a constant of the module with another value", NOT_FLAGGED,
         "const SOON = 7;\n\n" + DUE_LABEL.replace("14", "SOON"), path="src/pages/orders.ts",
         existing=(("src/lib/labels.ts", "const SOON = 14;\n\n" + DUE_LABEL.replace("14", "SOON")), ("src/main.ts", SHOWS_ORDERS))),
    Form("DUPLICATE_FUNCTION/short-script-copy", "receiver: the second version of a file beside the first", NOT_FLAGGED, DUE_LABEL, path="src/lib/labels.v2.ts",
         existing=(("src/lib/labels.ts", DUE_LABEL), ("src/main.ts", SHOWS_ORDERS))),
    Form("DUPLICATE_FUNCTION/short-script-copy", "receiver: a file only a test imports", NOT_FLAGGED, DUE_LABEL, path="src/pages/orders.ts",
         existing=(("src/lib/labels.ts", DUE_LABEL), ("src/pages/orders.test.ts", "import { dueLabel } from './orders';\n\nit('is due', () => dueLabel({}));\n"), ("src/main.ts", SHOWS_ORDERS.replace("import './pages/orders';\n", "")))),
    Form("DUPLICATE_FUNCTION/short-script-copy", "receiver: two routes of one version of an API, only tests import them", FLAGGED,
         DUE_LABEL.replace("(order) {", "(order) {  // <-"), path="src/app/v1/orders/route.ts",
         existing=(("src/app/v1/orders-v1/route.ts", DUE_LABEL), ("package.json", '{"name": "shop", "private": true, "dependencies": {"next": "15.0.0"}}\n'),
                   ("src/app/v1/orders/route.test.ts", "import { dueLabel } from './route';\n\nit('is due', () => dueLabel({}));\n"),
                   ("src/app/v1/orders-v1/route.test.ts", "import { dueLabel } from './route';\n\nit('is due', () => dueLabel({}));\n"))),
    Form("DUPLICATE_FUNCTION/short-script-copy", "receiver: a folder that says from which project it is taken", NOT_FLAGGED, DUE_LABEL, path="src/pages/orders.ts",
         existing=(("src/chat/labels.ts", DUE_LABEL), ("src/chat/SOURCE.json", '{"url": "https://github.com/jane/chat"}\n'), ("src/main.ts", SHOWS_ORDERS.replace("lib", "chat")))),
    Form("DUPLICATE_FUNCTION/short-script-copy", "async: one of the two is async", NOT_FLAGGED,
         DUE_LABEL.replace("export function", "export async function"), path="src/pages/orders.ts", existing=(("src/lib/labels.ts", DUE_LABEL), ("src/main.ts", SHOWS_ORDERS))),
    Form("DUPLICATE_FUNCTION/likely-script-copy", "strings: a hook with another address and another field", FLAGGED,
         USE_ROWS.format(name="useOrders", key="orders", label="title").replace("(filters) {", "(filters) {  // <-"),
         path="src/orders/useOrders.js", existing=(("src/bills/useBills.js", USE_ROWS.format(name="useBills", key="bills", label="number")),)),
    Form("DUPLICATE_FUNCTION/likely-script-copy", "receiver: helpers of the end-to-end tests", NOT_FLAGGED,
         USE_ROWS.format(name="useOrders", key="orders", label="title"),
         path="e2e/support/orders.js", existing=(("e2e/support/bills.js", USE_ROWS.format(name="useBills", key="bills", label="number")),)),
]

AXES = {
    "DUPLICATE_FUNCTION/proven-script-copy": {
        "naming": "n/a: the forms of script-copy",
        "arguments": "n/a: the trees of scripts are compared in ci/unit/test_rc_clones_script.py",
        "iteration": "n/a: the trees of scripts are compared in ci/unit/test_rc_clones_script.py",
        "strings": "n/a: the forms of script-copy",
        "async": "n/a: the trees of scripts are compared in ci/unit/test_rc_clones_script.py",
        "py2": "n/a: a rule for JavaScript and TypeScript",
    },
    "DUPLICATE_FUNCTION/script-copy": {
        "wrapping": "n/a: the forms of proven-script-copy",
        "arguments": "n/a: the trees of scripts are compared in ci/unit/test_rc_clones_script.py",
        "iteration": "n/a: the trees of scripts are compared in ci/unit/test_rc_clones_script.py",
        "async": "n/a: the trees of scripts are compared in ci/unit/test_rc_clones_script.py",
        "py2": "n/a: a rule for JavaScript and TypeScript",
    },
    "DUPLICATE_FUNCTION/same-script-type": {
        "receiver": "n/a: a type has only names, texts of types and an order of fields",
        "arguments": "n/a: a type has only names, texts of types and an order of fields",
        "iteration": "n/a: a type has only names, texts of types and an order of fields",
        "binding": "n/a: a type has only names, texts of types and an order of fields",
        "strings": "n/a: a type has only names, texts of types and an order of fields",
        "wrapping": "n/a: a type has only names, texts of types and an order of fields",
        "async": "n/a: a type has only names, texts of types and an order of fields",
        "py2": "n/a: a rule for TypeScript",
    },
    "DUPLICATE_FUNCTION/short-script-copy": {
        "arguments": "n/a: the trees of scripts are compared in ci/unit/test_rc_clones_script.py",
        "iteration": "n/a: the trees of scripts are compared in ci/unit/test_rc_clones_script.py",
        "py2": "n/a: a rule for JavaScript and TypeScript",
    },
    "DUPLICATE_FUNCTION/likely-script-copy": {
        "naming": "n/a: the forms of script-copy",
        "arguments": "n/a: the trees of scripts are compared in ci/unit/test_rc_clones_script.py",
        "iteration": "n/a: the trees of scripts are compared in ci/unit/test_rc_clones_script.py",
        "binding": "n/a: the forms of script-copy",
        "wrapping": "n/a: the forms of script-copy",
        "async": "n/a: the trees of scripts are compared in ci/unit/test_rc_clones_script.py",
        "py2": "n/a: a rule for JavaScript and TypeScript",
        "js": "n/a: every form is one",
    },
    "DUPLICATE_FUNCTION/possible-copy": {
        "iteration": "n/a: the forms made by loop_form() below, a loop against an expression, are of this sub-rule",
        "strings": "n/a: a literal is a value of the normal form (forms of likely-copy)",
        "py2": "n/a: a file this Python cannot parse is told as not compared",
        "js": "n/a: scripts have rules of their own (DUPLICATE_FUNCTION/script-copy)",
    },
    "DUPLICATE_FUNCTION/short-copy": {
        "arguments": "n/a: the same search, the forms of DUPLICATE_FUNCTION/short-copy-hint",
        "wrapping": "n/a: the same search, the forms of DUPLICATE_FUNCTION/short-copy-hint",
        "async": "n/a: the same search, the forms of DUPLICATE_FUNCTION/short-copy-hint",
        "iteration": "n/a: the same search, the forms of DUPLICATE_FUNCTION/short-copy-hint",
        "py2": "n/a: a file this Python cannot parse is told as not compared",
        "js": "n/a: scripts have rules of their own (DUPLICATE_FUNCTION/script-copy)",
    },
    "DUPLICATE_FUNCTION/short-copy-hint": {
        "py2": "n/a: a file this Python cannot parse is told as not compared",
        "js": "n/a: scripts have rules of their own (DUPLICATE_FUNCTION/script-copy)",
    },
    "DUPLICATE_FUNCTION/whole-copy": {
        "receiver": "n/a: the normal form is the one of DUPLICATE_FUNCTION/possible-copy, whose forms cover the axis",
        "binding": "n/a: the normal form is the one of DUPLICATE_FUNCTION/possible-copy, whose forms cover the axis",
        "wrapping": "n/a: the normal form is the one of DUPLICATE_FUNCTION/possible-copy, whose forms cover the axis",
        "async": "n/a: the normal form is the one of DUPLICATE_FUNCTION/possible-copy, whose forms cover the axis",
        "arguments": "n/a: the normal form is the one of DUPLICATE_FUNCTION/possible-copy, whose forms cover the axis",
        "iteration": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "strings": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "py2": "n/a: a file this Python cannot parse is told as not compared",
        "js": "n/a: scripts have rules of their own (DUPLICATE_FUNCTION/script-copy)",
    },
    "DUPLICATE_FUNCTION/likely-copy": {
        "async": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "py2": "n/a: a file this Python cannot parse is told as not compared",
        "js": "n/a: scripts have rules of their own (DUPLICATE_FUNCTION/script-copy)",
    },
    "DUPLICATE_FUNCTION/separate-packages": {
        "arguments": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "iteration": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "strings": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "wrapping": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "async": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "py2": "n/a: a file this Python cannot parse is told as not compared",
        "js": "n/a: scripts have rules of their own (DUPLICATE_FUNCTION/script-copy)",
    },
    "DUPLICATE_FUNCTION/override": {
        "naming": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "arguments": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "iteration": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "binding": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "strings": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "async": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "py2": "n/a: a file this Python cannot parse is told as not compared",
        "js": "n/a: scripts have rules of their own (DUPLICATE_FUNCTION/script-copy)",
    },
    "DUPLICATE_FUNCTION/override-hint": {
        "naming": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "arguments": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "iteration": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "binding": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "strings": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "async": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "py2": "n/a: a file this Python cannot parse is told as not compared",
        "js": "n/a: scripts have rules of their own (DUPLICATE_FUNCTION/script-copy)",
    },
    "DUPLICATE_FUNCTION/function-copy": {
        "async": "n/a: the normal form is the one of DUPLICATE_FUNCTION/possible-copy, whose forms cover the axis",
        "py2": "n/a: a file this Python cannot parse is told as not compared",
        "js": "n/a: scripts have rules of their own (DUPLICATE_FUNCTION/script-copy)",
    },
    "DUPLICATE_FUNCTION/method-copy": {
        "async": "n/a: the normal form is the one of DUPLICATE_FUNCTION/possible-copy, whose forms cover the axis",
        "strings": "n/a: a literal is a value of the normal form (forms of function-copy)",
        "py2": "n/a: a file this Python cannot parse is told as not compared",
        "js": "n/a: scripts have rules of their own (DUPLICATE_FUNCTION/script-copy)",
    },
    "DUPLICATE_FUNCTION/module-copy": {
        "arguments": "n/a: the functions are compared one by one (function-copy forms)",
        "iteration": "n/a: the functions are compared one by one (function-copy forms)",
        "strings": "n/a: the functions are compared one by one (function-copy forms)",
        "wrapping": "n/a: the functions are compared one by one (function-copy forms)",
        "async": "n/a: the functions are compared one by one (function-copy forms)",
        "py2": "n/a: a file this Python cannot parse is told as not compared",
        "js": "n/a: scripts have rules of their own (DUPLICATE_FUNCTION/script-copy)",
    },
}

# ---- equal code, for each reason of the catalog to keep two copies ----
CLOSE_ORDER = '''def close_order(request, order_id):{mark}
    order = Order.objects.select_related("customer").get(id=order_id)
    if order.customer_id != request.user.id:
        raise PermissionDenied("order")
    rows = [dict(sku=line.sku, amount=line.amount, price=line.price) for line in order.lines.all()]
    total = sum(row["amount"] * row["price"] for row in rows)
    weight = sum(line.amount * line.product.weight for line in order.lines.all())
    shipping = settings.SHIPPING_PRICE * weight if total < settings.FREE_SHIPPING else 0
    order.seen.add(request.user, weight=weight)
    log.info("order %s asked", order.id)
    return dict(id=order.id, rows=rows, total=total + shipping, weight=weight, state=order.state)
'''
CLOSE_ORDER_ASYNC = CLOSE_ORDER.replace("def ", "async def ").replace("order = Order", "order = await Order")
CLOSE_ORDER_OF_READER = "class {name}Reader:\n" + "".join(
    "    " + line for line in CLOSE_ORDER.replace("(request", "(self, request").splitlines(True))
EXTENDS_SUPER = CLOSE_ORDER_OF_READER.replace(
    "        order = ", "        super().close_order(request, order_id)\n        order = ")


LITTLE_WORK = """    shop.rent = rent_of(shop, day, limit=shop.limit)
    shop.light = light_of(shop, day, limit=shop.limit)
    if shop.rent is None:
        shop.state = None
        flash(shop.message)
        return None
    if shop.light is None:
        shop.state = None
        flash(shop.message)
        return None
"""


def equal_form(axis_variant, expected, path, other_path, code=CLOSE_ORDER, other=CLOSE_ORDER, rule="function-copy", more=(), weak=""):
    mark = "  # <-" if expected == FLAGGED else ""
    return Form("DUPLICATE_FUNCTION/" + rule, axis_variant, expected, code.replace("{mark}", mark).replace("{name}", "Shop"), path,
                existing=((other_path, other.replace("{mark}", "").replace("{name}", "Stock")), *more), weak=weak)


FORMS += [
    equal_form("placement: equal code in two versions of an interface", NOT_FLAGGED, "shop/v2/orders.py", "shop/v1/orders.py"),
    equal_form("placement: equal code in v2 and v2beta1", NOT_FLAGGED, "shop/v2beta1/orders.py", "shop/v2/orders.py"),
    equal_form("placement: equal code in api_v1 and api_v2", NOT_FLAGGED, "shop/api_v2/orders.py", "shop/api_v1/orders.py"),
    equal_form("placement: equal code in two modules named by their version", NOT_FLAGGED, "shop/orders_v2.py", "shop/orders_v1.py"),
    equal_form("placement: equal code in v2 and in another module than v1", FLAGGED, "shop/v2/orders.py", "shop/billing.py",
               more=(("shop/v1/orders.py", CLOSE_ORDER.replace("{mark}", "")),), rule="possible-copy"),
    equal_form("placement: equal code in v2 and in the module without a version", FLAGGED, "shop/v2/orders.py", "shop/orders.py",
               rule="possible-copy"),
    equal_form("placement: equal code in a legacy folder", NOT_FLAGGED, "shop/orders.py", "shop/legacy/orders.py", rule="possible-copy", weak=ALONE),
    equal_form("placement: equal code in an example next to the file", NOT_FLAGGED, "shop/settings.py", "shop/settings_example.py"),
    equal_form("placement: equal code in a sample next to another file", NOT_FLAGGED, "shop/settings.py", "shop/orders_sample.py", rule="possible-copy", weak=ALONE),
    Form("DUPLICATE_FUNCTION/possible-copy", "placement: a part with little work in two functions", FLAGGED, """def pay_orders(shop, day, user):
    user.bonus = [bonus(item, day) for item in user.bonus_items if item.bonus > 3]
    user.tax = [tax(item, day) for item in user.tax_items if item.tax > 4]
    user.loan = [loan(item, day) for item in user.loan_items if item.loan > 5]
""" + LITTLE_WORK.replace("limit=shop.limit)", "limit=shop.limit)  # <-", 1), "shop/orders.py",
         existing=(("shop/stock.py", """def close_day(shop, day):
    shop.water = water_of(shop, day, limit=9) or shop.water
    shop.guard = guard_of(shop, day, limit=10) or shop.guard
    shop.cards = cards_of(shop, day, limit=11) or shop.cards
""" + LITTLE_WORK),)),
    equal_form("placement: equal code in two themes", NOT_FLAGGED, "shop/themes/dark/views.py", "shop/themes/light/views.py"),
    equal_form("placement: equal code in two generated files", NOT_FLAGGED, "shop/gen/b_pb2.py", "shop/gen/a_pb2.py",
               *["# Generated by the protocol buffer compiler.  DO NOT EDIT!\n" + CLOSE_ORDER] * 2),
    equal_form("async: equal code, one side waits in it", NOT_FLAGGED, "shop/orders_async.py", "shop/orders.py", CLOSE_ORDER_ASYNC),
    equal_form("async: equal code, an async function that waits for nothing", FLAGGED, "shop/orders_async.py", "shop/orders.py",
               CLOSE_ORDER.replace("def ", "async def "), rule="possible-copy"),
    equal_form("wrapping: equal code, one side deprecated by a decorator", NOT_FLAGGED, "shop/orders.py", "shop/old.py",
               other="@deprecated('use close_order of orders')\n" + CLOSE_ORDER),
    equal_form("wrapping: equal code, the docstring speaks of another deprecated function", FLAGGED, "shop/orders.py", "shop/stock.py",
               other=CLOSE_ORDER.replace("    order = ", '    """Replaces the deprecated order_info."""\n    order = ', 1)),
    equal_form("wrapping: many equal lines after super() of its own name", FLAGGED, "shop/readers.py", "shop/stock.py",
               EXTENDS_SUPER, EXTENDS_SUPER, "method-copy"),
    equal_form("arguments: a long equal __new__", FLAGGED, "shop/readers.py", "shop/stock.py",
               *[CLOSE_ORDER_OF_READER.replace("def close_order", "def __new__")] * 2, "method-copy"),
]

# ---- a loop on one side, one expression on the other ----
WORK_OF_ROWS = '''def ready_rows(rows, limit):{mark}
    limit = limit or settings.DEFAULT_LIMIT
    history.write("ready", limit, len(rows), kind="export")
{work}
    history.write("done", limit, result, kind="export", state="ready")
    return publish(result, limit=limit, target=settings.TARGET, retries=3)
'''


def loop_form(axis_variant, loop, expression, rule="possible-copy"):
    return equal_form(axis_variant, FLAGGED, "shop/orders.py", "shop/billing.py", *[
        WORK_OF_ROWS.replace("{work}", "\n".join("    " + line for line in work.splitlines())) for work in (loop, expression)], rule)


FORMS += [
    loop_form("iteration: append in a loop or a list comprehension",
              "result = []\nfor row in rows:\n    if row.paid:\n        result.append(row.sku)", "result = [row.sku for row in rows if row.paid]",
              "possible-copy"),
    loop_form("iteration: append in both branches or a choice in a comprehension",
              "result = []\nfor row in rows:\n    if row.paid:\n        result.append(row.sku)\n    else:\n        result.append(row.name)",
              "result = [row.sku if row.paid else row.name for row in rows]"),
    loop_form("iteration: a set filled in a loop or a set comprehension",
              "result = set()\nfor row in rows:\n    if row.paid:\n        result.add(row.sku)", "result = {row.sku for row in rows if row.paid}",
              "possible-copy"),
    loop_form("iteration: a dict filled in a loop or dict() of pairs",
              "result = {}\nfor row in rows:\n    result[row.sku] = row.price", "result = dict((row.sku, row.price) for row in rows)"),
    loop_form("iteration: a sum in a loop or sum()",
              "result = 0\nfor row in rows:\n    if row.paid:\n        result += row.price", "result = sum(row.price for row in rows if row.paid)",
              "possible-copy"),
    loop_form("iteration: a flag and break or any()",
              "result = False\nfor row in rows:\n    if row.price > limit:\n        result = True\n        break",
              "result = any(row.price > limit for row in rows)"),
    loop_form("iteration: a flag and break or all()",
              "result = True\nfor row in rows:\n    if row.price > limit:\n        result = False\n        break",
              "result = all(row.price <= limit for row in rows)"),
    loop_form("iteration: a loop with a value it keeps and a turned test, or a comprehension",
              "result = []\nfor row in rows:\n    price = row.price * row.amount\n    if price <= limit:\n        continue\n    result.append((row.sku, price))",
              "result = [(row.sku, row.price * row.amount) for row in rows if row.price * row.amount > limit]"),
    loop_form("iteration: another test in the comprehension",
              "result = []\nfor row in rows:\n    if row.price > limit:\n        result.append(row.sku)", "result = [row.sku for row in rows if row.price >= limit]",
              "likely-copy"),
]

# ---- three long functions of one other file ----
MODULE_OF_ORDERS = "\n\n".join(CLOSE_ORDER.replace("close_order", name).replace("customer", owner).replace("amount", number).replace(
    "weight", size) for name, owner, number, size in (
        ("close_order", "customer", "amount", "weight"), ("pay_order", "payer", "count", "volume"), ("drop_order", "shop", "pieces", "length")))

FORMS += [
    Form("DUPLICATE_FUNCTION/module-copy", "naming: three functions of ten lines and more of one other file", FLAGGED,
         MODULE_OF_ORDERS.replace("{mark}", "  # <-", 1).replace("{mark}", ""), "shop/orders.py",
         existing=(("shop/billing.py", MODULE_OF_ORDERS.replace("{mark}", "")),)),
]

# ---- what the same code is called when nothing is left to decide ----
CLOSE_ORDER_IN_STOCK = (("shop/stock.py", CLOSE_ORDER.replace("{mark}", "")),)
SHORT_LINES = '''def {name}(form):{mark}
    form.a = f(1)
    form.b = f(2)
    form.c = f(3)
    form.d = f(4)
    form.e = f(5)
    form.f = f(6)
    form.g = f(7)
    form.h = f(8)
    form.i = f(9)
    return form
'''

FORMS += [
    Form("DUPLICATE_FUNCTION/function-copy", "naming: ten lines that do work, word for word", FLAGGED,
         CLOSE_ORDER.replace("{mark}", "  # <-"), "shop/orders.py", existing=CLOSE_ORDER_IN_STOCK),
    Form("DUPLICATE_FUNCTION/possible-copy", "naming: ten lines that do work, word for word", NOT_FLAGGED,
         CLOSE_ORDER.replace("{mark}", ""), "shop/orders.py", existing=CLOSE_ORDER_IN_STOCK),
    Form("DUPLICATE_FUNCTION/method-copy", "naming: a method of ten lines that do work, in two classes", FLAGGED,
         CLOSE_ORDER_OF_READER.replace("{mark}", "  # <-").replace("{name}", "Shop"), "shop/readers.py",
         existing=(("shop/stock.py", CLOSE_ORDER_OF_READER.replace("{mark}", "").replace("{name}", "Stock")),)),
    Form("DUPLICATE_FUNCTION/whole-copy", "naming: ten short lines, too little text for function-copy", FLAGGED,
         SHORT_LINES.replace("{mark}", "  # <-").replace("{name}", "fill"), "shop/orders.py",
         existing=(("shop/stock.py", SHORT_LINES.replace("{mark}", "").replace("{name}", "load")),)),
]

# ---- small functions that are whole copies ----
WHOLE_NAME = '''class {name}:{mark}
    def full_name(self):{at}
        return f"{{self.first}} {{self.last}}".strip()
'''
TO_NUMBER = "def {name}(value):{mark}\n    return int(value.strip()) if value else {default}\n"


OF_THE_SHOP = ("shop/__init__.py", "")
FEW = "def few_of(rows, limit{default}):{mark}\n    return rows[:limit] if len(rows) > limit else rows\n"
OVER = "LIMIT = {limit}\n\n\ndef is_over(rows):{mark}\n    return len(rows) - 1 > LIMIT or None\n"
ON_SAVE = "@receiver(post_save, sender={0})\ndef name_{0}(instance, **kwargs):{1}\n    if not instance.name.strip():\n        instance.name = str(instance.pk)\n"

KEY_OF = '''class {name}:
    def key_of(self, {value}):{mark}
        for key, value in self.rows.items():
            if value == {value}:
                return key
        return {nothing}
'''
NO_VALUE = "def {name}({value}):{mark}\n    if {value} is None:\n        return True\n    if {value} == 0:\n        return True\n    return False\n"
GAINS = '''class {name}:
    def change(self, kp, ki, kd, limit):
        self.kp = kp
        self.ki = ki
        self.kd = kd
        self.limit = limit
'''
DAY = '''class {name}:
    def day_of(self, day):{mark}
        return f"{{day[:4]}}-{{day[4:6]}}-{{day[6:8]}}" if len(day) == 8 and day.isdigit() else day
'''

FORMS += [
    Form("DUPLICATE_FUNCTION/short-copy", "naming: five statements under another name", FLAGGED,
         NO_VALUE.format(name="is_empty", value="value", mark="  # <-"), "shop/orders.py", existing=(OF_THE_SHOP, ("shop/stock.py", NO_VALUE.format(name="is_nothing", value="field", mark="")))),
    Form("DUPLICATE_FUNCTION/short-copy", "receiver: a method of four statements in two classes", FLAGGED,
         KEY_OF.format(name="Orders", value="name", nothing="None", mark="  # <-"), "shop/orders.py",
         existing=(OF_THE_SHOP, ("shop/stock.py", KEY_OF.format(name="Stock", value="title", nothing="None", mark="")))),
    Form("DUPLICATE_FUNCTION/short-copy", "naming: one long expression", FLAGGED,
         DAY.format(name="Orders", mark="  # <-"), "shop/orders.py", existing=(OF_THE_SHOP, ("shop/stock.py", DAY.format(name="Stock", mark="")))),
    Form("DUPLICATE_FUNCTION/short-copy", "naming: one short expression", NOT_FLAGGED,
         TO_NUMBER.format(name="number_of", mark="", default=0), "shop/orders.py", existing=(OF_THE_SHOP, ("shop/stock.py", TO_NUMBER.format(name="as_number", mark="", default=0)))),
    Form("DUPLICATE_FUNCTION/short-copy", "binding: four values that are only put somewhere", NOT_FLAGGED,
         GAINS.format(name="Speed"), "shop/orders.py", existing=(OF_THE_SHOP, ("shop/stock.py", GAINS.format(name="Angle")))),
    Form("DUPLICATE_FUNCTION/short-copy", "strings: another text for nothing", NOT_FLAGGED,
         KEY_OF.format(name="Orders", value="name", nothing='"none"', mark=""), "shop/orders.py", existing=(OF_THE_SHOP, ("shop/stock.py", KEY_OF.format(name="Stock", value="name", nothing='""', mark="")))),
]

FORMS += [
    Form("DUPLICATE_FUNCTION/short-copy-hint", "naming: a method of one line in two classes", FLAGGED,
         WHOLE_NAME.format(name="Guest", mark="", at="  # <-"), "shop/orders.py", existing=(OF_THE_SHOP, ("shop/stock.py", WHOLE_NAME.format(name="Owner", mark="", at="")))),
    Form("DUPLICATE_FUNCTION/short-copy-hint", "naming: a function of one line under another name", FLAGGED,
         TO_NUMBER.format(name="number_of", mark="  # <-", default=0), "shop/orders.py", existing=(OF_THE_SHOP, ("shop/stock.py", TO_NUMBER.format(name="as_number", mark="", default=0)))),
    Form("DUPLICATE_FUNCTION/short-copy-hint", "naming: another value for nothing", NOT_FLAGGED,
         TO_NUMBER.format(name="number_of", mark="", default=1), "shop/orders.py", existing=(OF_THE_SHOP, ("shop/stock.py", TO_NUMBER.format(name="as_number", mark="", default=0)))),
    Form("DUPLICATE_FUNCTION/short-copy-hint", "receiver: a method and a function that takes the object", FLAGGED,
         "def name_of(row):  # <-\n    return f\"{row.first} {row.last}\".strip()\n", "shop/orders.py", existing=(OF_THE_SHOP, ("shop/stock.py", WHOLE_NAME.format(name="Owner", mark="", at="")))),
    Form("DUPLICATE_FUNCTION/short-copy-hint", "arguments: another default", NOT_FLAGGED,
         FEW.format(default="=5", mark=""), "shop/orders.py", existing=(OF_THE_SHOP, ("shop/stock.py", FEW.format(default="=50", mark="")))),
    Form("DUPLICATE_FUNCTION/short-copy-hint", "iteration: one call only", NOT_FLAGGED,
         "def link_of(row):\n    return reverse('orders:detail', args=(row.number, row.kind))\n", "shop/orders.py",
         existing=(OF_THE_SHOP, ("shop/stock.py", "def url_of(row):\n    return reverse('orders:detail', args=(row.number, row.kind))\n"))),
    Form("DUPLICATE_FUNCTION/short-copy-hint", "binding: a constant with another value in each module", NOT_FLAGGED,
         OVER.format(limit=5, mark=""), "shop/orders.py", existing=(OF_THE_SHOP, ("shop/stock.py", OVER.format(limit=9, mark="")))),
    Form("DUPLICATE_FUNCTION/short-copy-hint", "binding: a constant with the same value in each module", FLAGGED,
         OVER.format(limit=5, mark="  # <-"), "shop/orders.py", existing=(OF_THE_SHOP, ("shop/stock.py", OVER.format(limit=5, mark="")))),
    Form("DUPLICATE_FUNCTION/short-copy-hint", "strings: another text in the message", NOT_FLAGGED,
         "def text_of(row):\n    return f\"{row.first} from {row.town}\"\n", "shop/orders.py",
         existing=(OF_THE_SHOP, ("shop/stock.py", "def text_of(row):\n    return f\"{row.first} of {row.town}\"\n"))),
    Form("DUPLICATE_FUNCTION/short-copy-hint", "wrapping: one work registered for two senders", FLAGGED,
         ON_SAVE.format("Order", "  # <-"), "shop/orders.py", existing=(OF_THE_SHOP, ("shop/stock.py", ON_SAVE.format("Part", "")))),
    Form("DUPLICATE_FUNCTION/short-copy-hint", "wrapping: a decorator on one side", NOT_FLAGGED,
         "@functools.cache\n" + TO_NUMBER.format(name="as_number", mark="", default=0), "shop/orders.py", existing=(OF_THE_SHOP, ("shop/stock.py", TO_NUMBER.format(name="as_number", mark="", default=0)))),
    Form("DUPLICATE_FUNCTION/short-copy-hint", "async: one of the two waits", NOT_FLAGGED,
         "async " + TO_NUMBER.format(name="as_number", mark="", default=0), "shop/orders.py", existing=(OF_THE_SHOP, ("shop/stock.py", TO_NUMBER.format(name="as_number", mark="", default=0)))),
    Form("DUPLICATE_FUNCTION/short-copy-hint", "binding: two services shipped apart", NOT_FLAGGED,
         TO_NUMBER.format(name="as_number", mark="", default=0), "mail/src/read.py", existing=(
             ("shop/src/read_all.py", TO_NUMBER.format(name="as_number", mark="", default=0)),
             ("mail/pyproject.toml", '[project]\nname = "mail"\nversion = "1"\n'), ("shop/pyproject.toml", '[project]\nname = "shop"\nversion = "1"\n'))),
]
