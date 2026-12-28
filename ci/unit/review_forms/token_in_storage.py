"""Forms of TOKEN_IN_STORAGE sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked // <- is
flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

SUPPORT_FILES = {}
SCRIPT = "frontend/src/auth_{n}.ts"

FORMS = [
    Form("TOKEN_IN_STORAGE/storage-set-item", "naming: localStorage token", FLAGGED,
         "export function signIn(response) {\n  localStorage.setItem('access_token', response.access_token);  // <-\n}\n",
         SCRIPT),
    Form("TOKEN_IN_STORAGE/storage-set-item", "naming: sessionStorage password", FLAGGED,
         "export function remember(password) {\n  sessionStorage.setItem('password', password);  // <-\n}\n", SCRIPT),
    Form("TOKEN_IN_STORAGE/storage-set-item", "receiver: window.localStorage", FLAGGED,
         "export function signIn(token) {\n  window.localStorage.setItem('token', token);  // <-\n}\n", SCRIPT),
    Form("TOKEN_IN_STORAGE/storage-set-item", "arguments: key from a constant, value named token", FLAGGED,
         "const KEY = 'auth';\nexport function signIn(data) {\n  localStorage.setItem(KEY, data.refreshToken);  // <-\n}\n",
         SCRIPT),
    Form("TOKEN_IN_STORAGE/storage-set-item", "async: async function", FLAGGED,
         "export async function signIn(api) {\n  const { token } = await api.login();\n"
         "  localStorage.setItem('token', token);  // <-\n}\n", SCRIPT),
    Form("TOKEN_IN_STORAGE/storage-set-item", "naming: a setting that is not a secret", NOT_FLAGGED,
         "export function remember(theme) {\n  localStorage.setItem('theme', theme);\n}\n", SCRIPT),
    Form("TOKEN_IN_STORAGE/storage-set-item", "strings: partial token of a two-factor sign-in", NOT_FLAGGED,
         "export function firstStep(response) {\n  sessionStorage.setItem('app.partial-token', response.partialToken);\n}\n",
         SCRIPT),
    Form("TOKEN_IN_STORAGE/storage-set-item", "wrapping: e2e helper", NOT_FLAGGED,
         "export function signIn(token) {\n  localStorage.setItem('token', token);\n}\n", "frontend/e2e/helpers_{n}.ts"),
    Form("TOKEN_IN_STORAGE/storage-set-item", "wrapping: example app of the documentation", NOT_FLAGGED,
         "export const authProvider = {\n  login: ({ token }) => {\n    localStorage.setItem('token', token);\n  },\n};\n",
         "examples/blog/src/authProvider_{n}.ts"),
    Form("TOKEN_IN_STORAGE/storage-set-item", "wrapping: documentation sandbox", NOT_FLAGGED,
         "export function signIn(token) {\n  localStorage.setItem('token', token);\n}\n",
         "documentation/tutorial/auth/sandpack_{n}.tsx"),
]

AXES = {
    "TOKEN_IN_STORAGE/storage-set-item": {
        "iteration": "n/a: a loop does not change the call",
        "binding": "n/a: the line is matched as text; an alias of localStorage is not followed",
        "py2": "n/a: JavaScript and TypeScript only",
        "js": "n/a: the forms above are JavaScript and TypeScript",
    },
}
