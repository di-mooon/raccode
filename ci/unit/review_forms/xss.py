"""Forms of XSS sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked <- is flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

# a project filter that escapes: {{ value|format_data|safe }} prints escaped HTML
FILTERS = '''from django import template
from django.utils.html import format_html
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import JsonLexer

register = template.Library()


@register.filter
def format_data(data):
    if data is None:
        return data
    return highlight(data, JsonLexer(), HtmlFormatter())


@register.filter(name="shout")
def shout_text(value):
    return format_html("<b>{}</b>", value)


@register.filter
def raw_text(value):
    return value


@register.filter(name="to_markdown")
def get_markdown(content):
    if content:
        return to_markdown(content)
    return None
'''
FILTERS = FILTERS.replace("register = template.Library()", "from shop.markup import to_markdown\n\n"
                          "register = template.Library()")
MARKUP = '''import markdown

from shop.utils import sanitizer


def to_markdown(content):
    return sanitizer.clean(markdown.markdown(content))
'''
SANITIZER = '''import bleach


def clean(text):
    return bleach.clean(text, tags={"p", "b"})
'''
SUPPORT_FILES = {"shop/__init__.py": "", "shop/templatetags/__init__.py": "",
                 "shop/templatetags/shop_tags.py": FILTERS, "shop/markup.py": MARKUP,
                 "shop/utils/__init__.py": "", "shop/utils/sanitizer.py": SANITIZER}
TEMPLATE = "shop/templates/shop/page_{n}.html"
SCRIPT = "web/src/page_{n}.tsx"
PLAIN_SCRIPT = "web/src/page_{n}.js"

FORMS = [
    # template-safe
    Form("XSS/template-safe", "naming: |safe", FLAGGED, "<p>{{ comment.body|safe }}</p> {# <- #}\n", TEMPLATE),
    Form("XSS/template-safe", "arguments: include with", FLAGGED,
         "{% include 'alert.html' with message=comment.body|safe %} {# <- #}\n", TEMPLATE),
    Form("XSS/template-safe", "wrapping: filter chain before safe", FLAGGED,
         "<p>{{ comment.body|default:''|safe }}</p> {# <- #}\n", TEMPLATE),
    Form("XSS/template-safe", "naming: project filter that does not escape", FLAGGED,
         "{% load shop_tags %}\n<p>{{ comment.body|raw_text|safe }}</p> {# <- #}\n", TEMPLATE),
    Form("XSS/template-safe", "strings: spaces around the pipe", FLAGGED,
         "<p>{{ comment.body | safe }}</p> {# <- #}\n", TEMPLATE),
    Form("XSS/template-safe", "wrapping: escape before safe", NOT_FLAGGED, "<p>{{ comment.body|escape|safe }}</p>\n",
         TEMPLATE),
    Form("XSS/template-safe", "naming: project filter that escapes (pygments highlight)", NOT_FLAGGED,
         "{% load shop_tags %}\n<div>{{ record.value | format_data | safe }}</div>\n", TEMPLATE),
    Form("XSS/template-safe", "naming: project filter registered under another name", NOT_FLAGGED,
         "{% load shop_tags %}\n<div>{{ record.value|shout|safe }}</div>\n", TEMPLATE),
    Form("XSS/template-safe", "receiver: config value of the administrator", NOT_FLAGGED,
         "{% include 'alert.html' with message=config.BANNER_MAINTENANCE|safe %}\n", TEMPLATE),
    Form("XSS/template-safe", "receiver: settings value", NOT_FLAGGED, "<p>{{ settings.SITE_NOTICE|safe }}</p>\n",
         TEMPLATE),
    Form("XSS/template-safe", "strings: |safe in the prose of an HTML comment", NOT_FLAGGED,
         "<!--\n  The |safe filter turns escaping off, keep it out of this page.\n-->\n<p>{{ message }}</p>\n",
         TEMPLATE),
    Form("XSS/template-safe", "wrapping: text part of an email", NOT_FLAGGED, "{{ report.body|safe }}\n",
         "shop/templates/emails/report-body-text.html"),
    Form("XSS/template-safe", "wrapping: a page named *_text.html outside emails", FLAGGED,
         "<div>{{ status.content|safe }}</div> {# <- #}\n", "shop/templates/snippets/trimmed_text.html"),
    Form("XSS/template-safe", "wrapping: template of a test application", NOT_FLAGGED, "{{ value|safe }}\n",
         "shop/tests/templates/page_{n}.html"),
    Form("XSS/template-safe", "wrapping: plain text message template", NOT_FLAGGED,
         "{{ check.name_then_code|safe }} is {{ status|upper }}\n", "shop/templates/integrations/push_title_{n}.html"),
    Form("XSS/template-safe", "wrapping: one-line partial without prose", FLAGGED, "{{ html|safe }} {# <- #}\n",
         "shop/templates/shared/richtext_{n}.html"),
    Form("XSS/template-safe", "binding: cycle of fixed texts", NOT_FLAGGED,
         "{% cycle '' '</tr><tr>' as trtr silent %}\n<table><tr>{% for c in checks %}{{ trtr|safe }}{% cycle trtr %}"
         "<td>{{ c }}</td>{% endfor %}</tr></table>\n", TEMPLATE),
    Form("XSS/template-safe", "naming: project filter calling the project sanitizer", NOT_FLAGGED,
         "{% load shop_tags %}\n<div>{{ group.description|to_markdown|safe }}</div>\n", TEMPLATE),
    # autoescape-off
    Form("XSS/autoescape-off", "naming: autoescape off", FLAGGED,
         "{% autoescape off %} {# <- #}\n{{ invitation.owner }}\n{% endautoescape %}\n", TEMPLATE),
    Form("XSS/autoescape-off", "strings: extra spaces", FLAGGED,
         "{%   autoescape off %} {# <- #}\n{{ invitation.owner }}\n{% endautoescape %}\n", TEMPLATE),
    Form("XSS/autoescape-off", "wrapping: text template", NOT_FLAGGED,
         "{% autoescape off %}\n{{ invitation.owner }}\n{% endautoescape %}\n", "shop/templates/emails/invite.txt"),
    Form("XSS/autoescape-off", "naming: autoescape on", NOT_FLAGGED,
         "{% autoescape on %}\n{{ invitation.owner }}\n{% endautoescape %}\n", TEMPLATE),
    # react-dangerous-html
    Form("XSS/react-dangerous-html", "naming: JSX attribute", FLAGGED,
         "export const Body = ({ body }) => <div dangerouslySetInnerHTML={{ __html: body }} />;  // <-\n", SCRIPT),
    Form("XSS/react-dangerous-html", "arguments: props object of createElement", FLAGGED,
         "import React from 'react';\nexport const Body = ({ body }) =>\n"
         "  React.createElement('div', { dangerouslySetInnerHTML: { __html: body } });  // <-\n", PLAIN_SCRIPT),
    Form("XSS/react-dangerous-html", "wrapping: value on the next lines", FLAGGED,
         "export const Body = ({ body }) => (\n  <div\n    dangerouslySetInnerHTML={{  // <-\n"
         "      __html: body,\n    }}\n  />\n);\n", SCRIPT),
    Form("XSS/react-dangerous-html", "binding: sanitizer imported under another name", NOT_FLAGGED,
         "import purify from 'dompurify';\n"
         "export const Body = ({ body }) => <div dangerouslySetInnerHTML={{ __html: purify.sanitize(body) }} />;\n",
         SCRIPT),
    Form("XSS/react-dangerous-html", "binding: name assigned from a sanitizer", NOT_FLAGGED,
         "import { sanitizeSurveyHtml } from './sanitize';\nexport const Body = ({ text }) => {\n"
         "  const safeHtml = sanitizeSurveyHtml(text);\n  return <div dangerouslySetInnerHTML={{ __html: safeHtml }} />;\n};\n",
         SCRIPT),
    Form("XSS/react-dangerous-html", "naming: prop declared in a type", NOT_FLAGGED,
         "type DialogProps = {\n  readonly dangerouslySetInnerHTML?: {\n    __html: string;\n  };\n};\n", SCRIPT),
    Form("XSS/react-dangerous-html", "strings: JSDoc comment", NOT_FLAGGED,
         "/**\n * Makes text safe to use inside dangerouslySetInnerHTML\n */\nexport const escapeHtml = (text) => text;\n",
         SCRIPT),
    Form("XSS/react-dangerous-html", "wrapping: the project's linter rule switched off here", NOT_FLAGGED,
         "export const Banner = ({ html }) => (\n  // eslint-disable-next-line react/no-danger\n"
         "  <div dangerouslySetInnerHTML={{ __html: html }} />\n);\n", SCRIPT),
    Form("XSS/react-dangerous-html", "wrapping: test file", NOT_FLAGGED,
         "export const Body = ({ body }) => <div dangerouslySetInnerHTML={{ __html: body }} />;\n",
         "web/src/page_{n}.clienttest.tsx"),
    Form("XSS/react-dangerous-html", "strings: fixed text", NOT_FLAGGED,
         "export const Cell = () => <td dangerouslySetInnerHTML={{ __html: '&nbsp;' }} />;\n", SCRIPT),
    Form("XSS/react-dangerous-html", "binding: UPPER_CASE constant", NOT_FLAGGED,
         "import { CONSENT_SCRIPT } from './consent';\n"
         "export const Head = () => <script dangerouslySetInnerHTML={{ __html: CONSENT_SCRIPT }} />;\n", SCRIPT),
    Form("XSS/react-dangerous-html", "naming: text of the translation files", NOT_FLAGGED,
         "export const Intro = ({ t }) => <p dangerouslySetInnerHTML={{ __html: t('setup.intro.paragraph_1') }} />;\n",
         SCRIPT),
    Form("XSS/react-dangerous-html", "naming: project sanitizer called in place", NOT_FLAGGED,
         "import { sanitizeHtml } from './utils';\n"
         "export const Note = ({ item }) => <div dangerouslySetInnerHTML={{ __html: sanitizeHtml(item.value) }} />;\n",
         SCRIPT),
    Form("XSS/react-dangerous-html", "naming: name says sanitized but another call wraps it", FLAGGED,
         "export const Note = ({ item }) =>\n"
         "  <div dangerouslySetInnerHTML={{ __html: sanitizeHtml(item.value) + item.extra }} />;  // <-\n", SCRIPT),
    Form("XSS/react-dangerous-html", "strings: JSON with < escaped", NOT_FLAGGED,
         "export const Ld = ({ data }) => (\n  <script\n    type='application/ld+json'\n"
         "    dangerouslySetInnerHTML={{ __html: JSON.stringify(data).replace(/</g, '\\\\u003c') }}\n  />\n);\n",
         SCRIPT),
    Form("XSS/react-dangerous-html", "strings: JSON without escaping", FLAGGED,
         "export const Ld = ({ data }) => <script dangerouslySetInnerHTML={{ __html: JSON.stringify(data) }} />;  // <-\n",
         SCRIPT),
    Form("XSS/react-dangerous-html", "receiver: style element of theme constants", NOT_FLAGGED,
         "const THEMES = { light: '', dark: '.dark' };\nexport const ChartStyle = ({ id, colors }) => (\n"
         "  <style\n    dangerouslySetInnerHTML={{\n      __html: Object.entries(THEMES).map(([t, p]) => p + id),\n"
         "    }}\n  />\n);\n", SCRIPT),
    Form("XSS/react-dangerous-html", "receiver: style element of data", FLAGGED,
         "export const UserStyle = ({ css }) => <style dangerouslySetInnerHTML={{ __html: css }} />;  // <-\n", SCRIPT),
    Form("XSS/react-dangerous-html", "receiver: a read of the prop", NOT_FLAGGED,
         "export const cssText = (props) =>\n  props && props.dangerouslySetInnerHTML ? props.dangerouslySetInnerHTML.__html : '';\n",
         SCRIPT),
    Form("XSS/react-dangerous-html", "binding: destructured prop, reported where it is passed on", FLAGGED,
         "export const Link = ({\n  id,\n  dangerouslySetInnerHTML,\n}) => (\n"
         "  <a id={id} dangerouslySetInnerHTML={dangerouslySetInnerHTML} />  // <-\n);\n", SCRIPT),
    Form("XSS/react-dangerous-html", "receiver: assigned to a props object", FLAGGED,
         "export function build(content) {\n  const props = {};\n"
         "  props.dangerouslySetInnerHTML = { __html: content.children };  // <-\n  return props;\n}\n", SCRIPT),
    Form("XSS/react-dangerous-html", "arguments: undefined value", NOT_FLAGGED,
         "export const Empty = () => <div dangerouslySetInnerHTML={undefined} />;\n", SCRIPT),
    Form("XSS/react-dangerous-html", "wrapping: codemod test fixture", NOT_FLAGGED,
         "export const Body = ({ body }) => <div dangerouslySetInnerHTML={{ __html: body }} />;\n",
         "web/codemods/__testfixtures__/page_{n}.output.tsx"),
    Form("XSS/react-dangerous-html", "wrapping: example app", NOT_FLAGGED,
         "export const Body = ({ body }) => <div dangerouslySetInnerHTML={{ __html: body }} />;\n",
         "examples/simple/src/page_{n}.tsx"),
    # react-html-from-helper
    Form("XSS/react-html-from-helper", "naming: highlight.js result", FLAGGED,
         "import hljs from 'highlight.js';\nexport const Code = ({ code }) =>\n"
         "  <code dangerouslySetInnerHTML={{ __html: hljs.highlight(code, { language: 'js' }).value }} />;  // <-\n",
         SCRIPT),
    Form("XSS/react-html-from-helper", "naming: shiki result", FLAGGED,
         "import { codeToHtml } from 'shiki';\nexport const Code = ({ html }) =>\n"
         "  <code dangerouslySetInnerHTML={{ __html: codeToHtml(html) }} />;  // <-\n", SCRIPT),
    Form("XSS/react-html-from-helper", "naming: sanitizer result", NOT_FLAGGED,
         "import DOMPurify from 'dompurify';\nexport const Code = ({ html }) =>\n"
         "  <code dangerouslySetInnerHTML={{ __html: DOMPurify.sanitize(html) }} />;\n", SCRIPT),
    # inner-html
    Form("XSS/inner-html", "naming: innerHTML", FLAGGED, "export function show(el, message) {\n"
         "  el.innerHTML = message;  // <-\n}\n", PLAIN_SCRIPT),
    Form("XSS/inner-html", "naming: outerHTML", FLAGGED, "export function show(el, html) {\n"
         "  el.outerHTML = html;  // <-\n}\n", PLAIN_SCRIPT),
    Form("XSS/inner-html", "strings: template with data", FLAGGED, "export function show(el, user) {\n"
         "  el.innerHTML = `<b>${user.name}</b>`;  // <-\n}\n", PLAIN_SCRIPT),
    Form("XSS/inner-html", "strings: DOM markup with data added", FLAGGED, "export function show(el, link, text) {\n"
         "  el.innerHTML = link.outerHTML + `<br>${text}`;  // <-\n}\n", PLAIN_SCRIPT),
    Form("XSS/inner-html", "strings: fixed text", NOT_FLAGGED, "export function clear(el) {\n"
         "  el.innerHTML = '<span>loading</span>';\n}\n", PLAIN_SCRIPT),
    Form("XSS/inner-html", "strings: count in a template", NOT_FLAGGED, "export function count(el, numReferences) {\n"
         "  el.innerHTML = numReferences == 1 ? '1 reference' : `${numReferences} references`;\n}\n", PLAIN_SCRIPT),
    Form("XSS/inner-html", "receiver: markup of another DOM node", NOT_FLAGGED, "export function copy(node, svg) {\n"
         "  node.innerHTML = svg.outerHTML;\n}\n", SCRIPT),
    Form("XSS/inner-html", "binding: name assigned from a sanitizer", NOT_FLAGGED,
         "import DOMPurify from 'dompurify';\nexport function show(el, text) {\n"
         "  const html = DOMPurify.sanitize(text);\n  el.innerHTML = html;\n}\n", SCRIPT),
    Form("XSS/inner-html", "binding: constant of a multi-line fixed template", NOT_FLAGGED,
         "const addSvg = `<svg width=\"16\">\n  <path d=\"M8 3v10\"/>\n</svg>`;\n"
         "export function icon(el) {\n  el.innerHTML = addSvg;\n}\n", PLAIN_SCRIPT),
    Form("XSS/inner-html", "binding: multi-line template with data", FLAGGED,
         "export function card(el, user) {\n  const html = `<div>\n  ${user.name}\n</div>`;\n"
         "  el.innerHTML = html;  // <-\n}\n", PLAIN_SCRIPT),
    Form("XSS/inner-html", "wrapping: test folder", NOT_FLAGGED, "export function show(el, message) {\n"
         "  el.innerHTML = message;\n}\n", "web/tests/fixtures/page_{n}.js"),
]

AXES = {
    "XSS/template-safe": {
        "iteration": "n/a: a template line is checked on its own; loops of the template do not change the form",
        "binding": "n/a: Django templates have no assignment the check follows ({% with %} is not traced)",
        "async": "n/a: templates have no async form",
        "py2": "n/a: templates are not Python",
        "js": "n/a: script files are the react-* and inner-html sub-rules",
    },
    "XSS/autoescape-off": {
        "receiver": "n/a: the tag has no receiver",
        "arguments": "n/a: off is the only argument that turns escaping off",
        "iteration": "n/a: a template line is checked on its own",
        "binding": "n/a: the tag binds nothing",
        "async": "n/a: templates have no async form",
        "py2": "n/a: templates are not Python",
        "js": "n/a: templates only",
    },
    "XSS/react-dangerous-html": {
        "receiver": "n/a: the attribute is on a JSX element or a props object, both forms are listed",
        "iteration": "n/a: a loop around the element does not change the form",
        "async": "n/a: rendering has no async form",
        "py2": "n/a: JavaScript and TypeScript only",
        "js": "n/a: the forms above are JavaScript and TypeScript",
    },
    "XSS/react-html-from-helper": {
        "receiver": "n/a: the helper is called on its import name, forms of naming",
        "arguments": "n/a: the helper result is used whole; its arguments do not change the form",
        "iteration": "n/a: a loop around the element does not change the form",
        "binding": "n/a: forms of react-dangerous-html (sanitizer under another name)",
        "strings": "n/a: the value is a call, not a text",
        "wrapping": "n/a: a highlighter result with text added is react-dangerous-html",
        "async": "n/a: rendering has no async form",
        "py2": "n/a: JavaScript and TypeScript only",
        "js": "n/a: the forms above are JavaScript and TypeScript",
    },
    "XSS/inner-html": {
        "arguments": "n/a: an assignment has no arguments",
        "iteration": "n/a: a loop around the assignment does not change the form",
        "async": "n/a: an async function writes the same attribute; the line is checked as text",
        "py2": "n/a: JavaScript and TypeScript only",
        "js": "n/a: the forms above are JavaScript and TypeScript",
    },
}
