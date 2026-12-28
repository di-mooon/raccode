"""Forms of the ERROR_LOST_CAUSE sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/service.py",)

FORMS = [
    Form("ERROR_LOST_CAUSE/from-none", "naming: except Exception -> raise X from None", FLAGGED, '''
class SearchError(Exception):
    pass


def search(embed, text):
    try:
        return embed(text)
    except Exception:
        raise SearchError("search failed") from None  # <-
'''),
    Form("ERROR_LOST_CAUSE/from-none", "receiver: except httpx.HTTPError -> raise X from None", FLAGGED, '''
import httpx


class ProviderError(Exception):
    pass


def models(client):
    try:
        return client.get("/models").json()
    except httpx.HTTPError:
        raise ProviderError("could not fetch the models") from None  # <-
'''),
    Form("ERROR_LOST_CAUSE/from-none", "binding: the caught error is put into the new message", NOT_FLAGGED, '''
class SearchError(Exception):
    pass


def search(embed, text):
    try:
        return embed(text)
    except Exception as error:
        raise SearchError("search failed: {}".format(error)) from None  # <-
'''),
    Form("ERROR_LOST_CAUSE/from-none", "wrapping: the error is logged first", NOT_FLAGGED, '''
import logging

logger = logging.getLogger(__name__)


class SearchError(Exception):
    pass


def search(embed, text):
    try:
        return embed(text)
    except Exception:
        logger.exception("embedding failed")
        raise SearchError("search failed") from None  # <-
'''),
    Form("ERROR_LOST_CAUSE/from-none", "arguments: an answer to the client (HTTPException 409)", NOT_FLAGGED, '''
from fastapi import HTTPException


def create(save, item):
    try:
        return save(item)
    except Exception:
        raise HTTPException(409, "the name is taken") from None  # <-
'''),
    Form("ERROR_LOST_CAUSE/from-none", "strings: a comment in the handler says why the cause is dropped", NOT_FLAGGED, '''
def save_settings(store, values):
    try:
        store(values)
    except Exception:
        # database errors carry the bound credentials: do not pass them on
        raise RuntimeError("could not save the settings") from None  # <-
'''),
    Form("ERROR_LOST_CAUSE/from-none", "binding: raise original_error from None re-raises an error it holds", NOT_FLAGGED, '''
def install(fetch, parse):
    try:
        return fetch()
    except Exception as error:
        try:
            parse(error)
        except Exception:
            raise error from None  # <-
'''),
    Form("ERROR_LOST_CAUSE/from-none", "arguments: ValidationError of the input mapped to a coded error", NOT_FLAGGED, '''
from pydantic import ValidationError


class IngestError(Exception):
    pass


def parse(model, body):
    try:
        return model.model_validate_json(body)
    except ValidationError:
        raise IngestError("MALFORMED", "the event is not a valid SNS envelope") from None  # <-
'''),
    Form("ERROR_LOST_CAUSE/from-none", "arguments: every IntegrityError reported as 'already exists'", FLAGGED, '''
from django.db import IntegrityError


class ValidationFailed(Exception):
    pass


def create_form(save, data):
    try:
        return save(data)
    except IntegrityError:
        raise ValidationFailed("a form with this name already exists") from None  # <-
'''),
    Form("ERROR_LOST_CAUSE/from-none", "iteration: the try only converts with bool()", NOT_FLAGGED, '''
class ApplicationError(Exception):
    pass


def check(result):
    try:
        return bool(result)
    except Exception:
        raise ApplicationError("the result is not a boolean") from None  # <-
'''),
    Form("ERROR_LOST_CAUSE/error-dict-ignored", "receiver: callers drop the {'error': ...} result", FLAGGED, '''
def update_status(execution, status):  # <-
    try:
        execution.set(status)
    except ValueError as error:
        return {"error": str(error)}
    return {"ok": True}


def finish(execution):
    update_status(execution, "done")
    return execution
'''),
    Form("ERROR_LOST_CAUSE/error-dict-ignored", "binding: the caller reads the result", NOT_FLAGGED, '''
def update_status(execution, status):  # <-
    try:
        execution.set(status)
    except ValueError as error:
        return {"error": str(error)}
    return {"ok": True}


def finish(execution):
    result = update_status(execution, "done")
    return result
'''),
    Form("ERROR_LOST_CAUSE/error-dict-ignored", "arguments: the caller passes raise_on_failure=False", NOT_FLAGGED, '''
def update_status(execution, status, raise_on_failure: bool = True):  # <-
    try:
        execution.set(status)
    except ValueError as error:
        if raise_on_failure:
            raise
        return {"error": str(error)}
    return {"ok": True}


def finish(execution):
    update_status(execution, "failed", raise_on_failure=False)
    return execution
'''),
    Form("ERROR_LOST_CAUSE/from-none", "naming: the docstring says the payload stays out of the error", NOT_FLAGGED, '''
class Converter(Base):
    def from_payload(self, payload, type_hint=None):
        """Decode payloads without surfacing raw payload data in errors."""
        try:
            return super().from_payload(payload, type_hint)
        except Exception:
            raise RuntimeError(f"Failed to decode payload for {type_hint}") from None  # <-
'''),
    Form("ERROR_LOST_CAUSE/from-none", "strings: a named failure turned into a message with the input", NOT_FLAGGED, '''
from django.db import IntegrityError


class ToolError(Exception):
    pass


def create_variable(save, name, environment):
    try:
        return save(name, environment)
    except IntegrityError:
        raise ToolError(f"Variable {name!r} already exists in environment {environment!r}") from None  # <-
'''),
    Form("ERROR_LOST_CAUSE/from-none", "strings: the same message with .format() of the input", NOT_FLAGGED, '''
from django.db import IntegrityError


class ToolError(Exception):
    pass


def create_variable(save, name):
    try:
        return save(name)
    except (IntegrityError,):
        raise ToolError("Variable {} already exists".format(name)) from None  # <-
'''),
    Form("ERROR_LOST_CAUSE/from-none", "strings: a broad except with the input in the message", FLAGGED, '''
class ConnectionFailure(Exception):
    pass


def write_file(agent, guest_path):
    try:
        agent.post(file=guest_path)
    except Exception:
        raise ConnectionFailure(f"Failed to write file {guest_path}") from None  # <-
'''),
    Form("ERROR_LOST_CAUSE/from-none", "strings: a named failure, the message names only a type", FLAGGED, '''
import httpx


class ProviderError(Exception):
    pass


def fetch(client, value):
    try:
        return client.post("/encode", json=value)
    except httpx.HTTPError:
        raise ProviderError(f"could not encode a {type(value).__name__}") from None  # <-
'''),
]

AXES = {
    "ERROR_LOST_CAUSE/from-none": {
        "async": "n/a: the same handler in async code",
        "py2": "n/a: raise ... from is Python 3 only",
        "js": "n/a: Python check",
    },
    "ERROR_LOST_CAUSE/error-dict-ignored": {
        "naming": "n/a: the returned dict key 'error' is the form",
        "iteration": "n/a: a call in a loop is the same form",
        "strings": "n/a: the 'error' key is the only string",
        "wrapping": "n/a: decorators are not followed",
        "async": "n/a: an awaited call dropped is the same form (Expr of Await) and not tested here",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
}
