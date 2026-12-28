"""Which names say that a value is a secret itself."""
import re

NOT_SECRET_NAME_PATTERN = re.compile(
    r"(?i)(url|uri|path|file|name|field|header|type|length|count|message|label|pattern|regex|env|prefix|template"
    r"|class|classes|backend|backends|model|cookie|expire|expires|lifetime|ttl|tokenizer|_id)s?$")   # client_id
LOG_SECRET_WORD_PATTERN = re.compile(
    r"(?i)(^|_)(api_?key|secret|token|password|passwd|private_?key|access_?key|credentials?|otp)(_|$)")
# the last word says what the value is: an access_token is a token, an access_token_method is a method, a password_expired_days is days.
# A word that is not known to describe keeps the value a secret (password_reset_code, api_key_v2): a missed secret costs more than a wrong hint
SECRET_TAIL_PATTERN = re.compile(r"(?i)(?:^|_)(?:api_?key|secret|token|password|passwd|private_?key|access_?key|credentials?|otp)s?(?:\d+|_[a-z0-9_]*)?$")
CARRIER_WORD_PATTERN = re.compile(r"(?i)(?:_(?:text|str|string|raw|plain|plaintext|data|dict|json|b64|base64|bytes|params?|old|new|current|previous|\d+))+$")
DESCRIBING_WORD_PATTERN = re.compile(
    r"(?i)_(?:ur[il]|path|file|filename|dir|folder|name|field|header|type|kind|length|len|size|count|counter|message|msg|label|title|description"
    r"|pattern|regex|env|vars?|variable|prefix|suffix|template|class|classe|backend|model|cookie|expires?|expired|expiry|expiration|lifetime|ttl"
    r"|tokenizer|id|uuid|pk|method|mode|day|hour|minute|second|date|time|timeout|timestamp|at|age|status|state|valid|invalid|validity|validation|validator"
    r"|verified|verification|required|missing|error|exception|failure|reason|warning|help|hint|polic(?:y|ie)|rule|constraint|requirement|level|strength|score|min|max|limit|quota|usage|used"
    r"|budget|cost|price|total|rate|index|position|offset|reset|changed?|rotation|created|updated|deleted|form|view|serializer|manager|service|client"
    r"|provider|source|scope|issuer|audience|owner|user|account|hash|hashe|hasher|digest|fingerprint|mask|masked|enabled|disabled|support|supported|flag"
    r"|option|setting|conf|config|algorithm|format|encoding|version|request|endpoint|set|sent|ok|exist|present|match|matche|subject|route|security|strategy|email|confirmed|result|login|(?:status|response|error)_code)s?$")
NOT_LOG_SECRET_NAME_PATTERN = re.compile(
    r"(?i)(?:password|passwd)_key$"   # the name of the field in a dictionary
    r"|(^|_)per_"   # per_credential_per_day: a quota per credential, a number
    r"|^(is|has|no|missing|invalid|bad|expired|check|verify|validate|set|reset|send|revoke|delete|clear)_"
    r"|(^|_)(disable|disabled|enable|enabled|allow|require|lock|unlock|use|fake|dummy|example|sample|mock)_")
TOKEN_QUALIFIER_PATTERN = re.compile(
    r"(?i)(^|_)(access|refresh|auth|api|bot|reset|jwt|bearer|secret|session|csrf|id|oauth|private|confirm|verification"
    r"|invite|activation|magic)_?token")   # a bare token can be a device token or a token row


# access_token_env_var, WEBHOOK_SECRET_ENV_KEY, defined_req_secret_names, missing: the name holds names of secrets
# (of environment variables, of settings), never their values
HOLDS_SECRET_NAMES_PATTERN = re.compile(r"(?i)(?:_names?|_env(?:_var|_key|_name)?|_env_vars?|_var(?:iable)?s?)$"
                                        r"|^missing(?:_|$)")


def is_last_word_secret(name):
    """password_reset_code, access_token_text: a secret; password_reset, password_help_text, token_count: about one."""
    tail = SECRET_TAIL_PATTERN.search(name)
    return tail is not None and not NOT_SECRET_NAME_PATTERN.search(name) and not DESCRIBING_WORD_PATTERN.search(CARRIER_WORD_PATTERN.sub("", tail.group()))


def is_log_secret_name(name, bare_token=False):
    """A name of a secret value itself (access_token, api_key, user.password), not of its count, type, url or check.
    A bare token (token, fcm_token) counts only for a call that makes one (make_token)."""
    words = {match.group(2).lower() for match in LOG_SECRET_WORD_PATTERN.finditer(name)}
    if not words or not is_last_word_secret(name) or HOLDS_SECRET_NAMES_PATTERN.search(name) or NOT_LOG_SECRET_NAME_PATTERN.search(name):
        return False
    return bare_token or words != {"token"} or bool(TOKEN_QUALIFIER_PATTERN.search(name))
