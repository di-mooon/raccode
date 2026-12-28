"""Forms of HTTP_WITHOUT_TIMEOUT sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is
flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

SUPPORT_FILES = {"app/__init__.py": ""}

FORMS = [
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-unattended", "wrapping: a route calls the function", FLAGGED, {
        "app/rates_live.py": "from urllib.request import urlopen\n\n\ndef load_rates_live(url):\n    return urlopen(url).read()  # <-\n",
        "app/routes_live.py": "from app.main import app\nfrom app.rates_live import load_rates_live\n\n\n@app.get('/rates')\ndef rates():\n    return load_rates_live('https://x.io')\n"}),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-unattended", "iteration: an endless loop of its own", FLAGGED,
         "from urllib.request import urlopen\n\n\ndef poll(url):\n    while True:\n        urlopen(url)  # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-unattended", "naming: a method of a view", FLAGGED,
         "import urllib.request\n\nfrom django.views import View\n\n\nclass RateView(View):\n    def get(self, request):\n        return urllib.request.urlopen(request.GET['u'])  # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-unattended", "binding: handed to a thread", FLAGGED,
         "import threading\nfrom urllib.request import urlopen\n\n\ndef warm_up():\n    urlopen('https://x.io')  # <-\n\n\ndef start():\n    threading.Thread(target=warm_up).start()\n"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-unattended", "iteration: the loop ends with the last page", NOT_FLAGGED,
         "from urllib.request import urlopen\n\n\ndef pages(url):\n    while True:\n        page = parse(urlopen(url))\n        if not page.next:\n            break\n        url = page.next\n"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-unattended", "wrapping: a pool somebody waits for", NOT_FLAGGED,
         "from concurrent.futures import ThreadPoolExecutor\nfrom urllib.request import urlopen\n\n\ndef size_of_page(url):\n    return len(urlopen(url).read())\n\n\n"
         "with ThreadPoolExecutor() as executor:\n    print(list(executor.map(size_of_page, ['https://x.io'])))\n"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-unattended", "arguments: timeout by keyword", NOT_FLAGGED,
         "from urllib.request import urlopen\n\n\ndef poll(url):\n    while True:\n        urlopen(url, timeout=5)\n"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-unattended", "strings: loopback URL", NOT_FLAGGED,
         "from urllib.request import urlopen\n\n\ndef poll():\n    while True:\n        urlopen('http://127.0.0.1:8000/status')\n"),
    Form("HTTP_WITHOUT_TIMEOUT/stdlib-unattended", "wrapping: a queue task", FLAGGED,
         "import smtplib\n\nfrom celery import shared_task\n\n\n@shared_task\ndef send(host, text):\n    smtplib.SMTP(host).sendmail('a', 'b', text)  # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/stdlib-unattended", "binding: from import, an endless loop", FLAGGED,
         "from imaplib import IMAP4_SSL\n\n\ndef watch(host):\n    while True:\n        IMAP4_SSL(host).noop()  # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/stdlib-unattended", "wrapping: the second attempt for a client that does not know the option", NOT_FLAGGED,
         "import imaplib\nimport time\n\n\ndef watch(host):\n    while True:\n        try:\n            box = imaplib.IMAP4_SSL(host, timeout=10)\n"
         "        except TypeError:\n            box = imaplib.IMAP4_SSL(host)\n        read(box)\n        time.sleep(60)\n"),
    Form("HTTP_WITHOUT_TIMEOUT/stdlib-unattended", "wrapping: a second attempt after a failure of the network", FLAGGED,
         "import imaplib\nimport time\n\n\ndef watch(host, other):\n    while True:\n        try:\n            box = imaplib.IMAP4_SSL(host, timeout=10)\n"
         "        except OSError:\n            box = imaplib.IMAP4_SSL(other)  # <-\n        read(box)\n        time.sleep(60)\n"),
    Form("HTTP_WITHOUT_TIMEOUT/stdlib-unattended", "arguments: a ready socket is put in", NOT_FLAGGED,
         "from http.client import HTTPSConnection\n\n\ndef watch(host, tls):\n    while True:\n        connection = HTTPSConnection(host)\n        connection.sock = tls\n        connection.request('GET', '/')\n"),
    Form("HTTP_WITHOUT_TIMEOUT/stdlib-unattended", "wrapping: the server of the same file is asked", NOT_FLAGGED,
         "from http.client import HTTPConnection\nfrom http.server import HTTPServer\n\n\ndef start(address, handler):\n    HTTPServer(address, handler).serve_forever()\n\n\n"
         "def watch(host):\n    while True:\n        HTTPConnection(host).request('GET', '/')\n"),
    # urlopen-call
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "naming: urllib.request.urlopen", FLAGGED,
         "import urllib.request\n\n\ndef fetch(url):\n    return urllib.request.urlopen(url).read()  # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "binding: from import", FLAGGED,
         "from urllib.request import urlopen\n\n\ndef fetch(url):\n    return urlopen(url).read()  # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "arguments: data without timeout", FLAGGED,
         "from urllib.request import urlopen\n\n\ndef send(url, body):\n    return urlopen(url, body)  # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "iteration: in a loop", FLAGGED,
         "from urllib.request import urlopen\n\n\ndef fetch(urls):\n    for url in urls:\n"
         "        urlopen(url)  # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "arguments: timeout by keyword", NOT_FLAGGED,
         "from urllib.request import urlopen\n\n\ndef fetch(url):\n    return urlopen(url, timeout=10)\n"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "arguments: timeout by position", NOT_FLAGGED,
         "from urllib.request import urlopen\n\n\ndef fetch(url):\n    return urlopen(url, None, 10)\n"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "strings: loopback URL", NOT_FLAGGED,
         "from urllib.request import urlopen\n\n\ndef ping():\n    return urlopen('http://127.0.0.1:8000/status')\n"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "wrapping: script a developer runs", NOT_FLAGGED,
         "import argparse\nfrom urllib.request import urlopen\n\n\ndef main():\n    argparse.ArgumentParser().parse_args()\n"
         "    urlopen('https://huggingface.co/model.bin')\n", "scripts/build_bundle_{n}.py"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "wrapping: script of a CI step", FLAGGED,
         "import argparse\nfrom urllib.request import urlopen\n\n\ndef main():\n    argparse.ArgumentParser().parse_args()\n"
         "    urlopen('https://codecov.io/upload')  # <-\n", ".azure-pipelines/scripts/publish_{n}.py"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "binding: urlopen of a module of the project", NOT_FLAGGED,
         "from app.core import http\n\n\ndef fetch(url):\n    return http.urlopen(url).text\n"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "wrapping: a benchmark somebody starts and watches", NOT_FLAGGED,
         "from urllib.request import urlopen\n\n\ndef load(url):\n    return urlopen(url).read()\n", "benchmarks/load_{n}.py"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "binding: the settings give every socket a timeout", NOT_FLAGGED, {
        "app/fetch_limited.py": "from urllib.request import urlopen\n\n\ndef fetch(url):\n    return urlopen(url).read()\n",
        "shop/settings.py": "import socket\n\nsocket.setdefaulttimeout(int(10))\n"}),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "binding: the file gives every socket a timeout", NOT_FLAGGED,
         "import socket\nfrom urllib.request import urlopen\n\nsocket.setdefaulttimeout(10)\n\n\ndef fetch(url):\n    return urlopen(url).read()\n"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "binding: the settings take the timeout away", FLAGGED, {
        "app/fetch_unlimited.py": "from urllib.request import urlopen\n\n\ndef fetch(url):\n    return urlopen(url).read()  # <-\n",
        "shop/settings.py": "import socket\n\nsocket.setdefaulttimeout(None)\n"}),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "binding: only another script gives its sockets a timeout", FLAGGED, {
        "app/fetch_other.py": "from urllib.request import urlopen\n\n\ndef fetch(url):\n    return urlopen(url).read()  # <-\n",
        "shop/load_prices.py": "import socket\n\nsocket.setdefaulttimeout(10)\n"}),
    Form("HTTP_WITHOUT_TIMEOUT/stdlib-unattended", "binding: the module that starts the program gives every socket a timeout", NOT_FLAGGED, {
        "app/mail_limited.py": "import smtplib\n\nfrom celery import shared_task\n\n\n@shared_task\ndef send(host, text):\n    smtplib.SMTP(host).sendmail('a', 'b', text)\n",
        "shop/celery.py": "import socket\n\nsocket.setdefaulttimeout(10)\n"}),
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "binding: the timeout of all sockets is not the one of requests", FLAGGED, {
        "app/session_unlimited.py": "import requests\n\nsession = requests.Session()\n\n\ndef fetch(url):\n    return session.get(url)  # <-\n",
        "shop/settings.py": "import socket\n\nsocket.setdefaulttimeout(10)\n"}),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "binding: the program beside it gives its own sockets a timeout", FLAGGED, {
        "app/fetch_beside.py": "from urllib.request import urlopen\n\n\ndef fetch(url):\n    return urlopen(url).read()  # <-\n",
        "mailer/app.py": "import socket\n\nsocket.setdefaulttimeout(10)\n"}),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "binding: the settings take the timeout away again", FLAGGED, {
        "app/fetch_again.py": "from urllib.request import urlopen\n\n\ndef fetch(url):\n    return urlopen(url).read()  # <-\n",
        "shop/settings.py": "import socket\n\nsocket.setdefaulttimeout(10)\nsocket.setdefaulttimeout(None)\n"}),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "binding: the function imported under another name", NOT_FLAGGED, {
        "app/fetch_named.py": "from urllib.request import urlopen\n\n\ndef fetch(url):\n    return urlopen(url).read()\n",
        "shop/settings.py": "from socket import setdefaulttimeout as limit\n\nlimit(10)\n"}),
    # stdlib-client
    Form("HTTP_WITHOUT_TIMEOUT/stdlib-client", "strings: a server on this machine", NOT_FLAGGED,
         "import smtplib\n\n\ndef send(text):\n    smtplib.SMTP('127.0.0.1', 1025).sendmail('a', 'b', text)\n"),
    Form("HTTP_WITHOUT_TIMEOUT/stdlib-client", "naming: smtplib.SMTP", FLAGGED,
         "import smtplib\n\n\ndef send(host, port):\n    server = smtplib.SMTP(host, port)  # <-\n    server.quit()\n"),
    Form("HTTP_WITHOUT_TIMEOUT/stdlib-client", "binding: from import of IMAP4_SSL", FLAGGED,
         "from imaplib import IMAP4_SSL\n\n\ndef read(host):\n    return IMAP4_SSL(host)  # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/stdlib-client", "arguments: host by keyword", FLAGGED,
         "import ftplib\n\n\ndef open_ftp(name):\n    return ftplib.FTP_TLS(host=name)  # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/stdlib-client", "naming: socket.create_connection", FLAGGED,
         "import socket\n\n\ndef open_socket(address):\n    return socket.create_connection(address)  # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/stdlib-client", "arguments: object made without a host, connected later", NOT_FLAGGED,
         "import ftplib\n\n\ndef open_ftp(host, port, timeout):\n    ftp = ftplib.FTP_TLS()\n"
         "    ftp.connect(host, port, timeout=timeout or 5.0)\n    return ftp\n"),
    Form("HTTP_WITHOUT_TIMEOUT/stdlib-client", "arguments: timeout by keyword", NOT_FLAGGED,
         "import smtplib\n\n\ndef send(host):\n    return smtplib.SMTP(host, 25, timeout=10)\n"),
    # session-call
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "naming: local session", FLAGGED,
         "import requests\n\n\ndef fetch(url):\n    session = requests.Session()\n    return session.get(url)  # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "receiver: session in self", FLAGGED,
         "import requests\n\n\nclass Client:\n    def __init__(self):\n        self.session = requests.Session()\n\n"
         "    def send(self, url, body):\n        return self.session.post(url, json=body)  # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "binding: module session", FLAGGED,
         "import requests\n\ns = requests.Session()\n\n\ndef put(url):\n    return s.put(url)  # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "wrapping: session returned by a helper", FLAGGED,
         "import requests\n\n\ndef make_session():\n    return requests.Session()\n\n\n"
         "def fetch(url):\n    return make_session().get(url)  # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "arguments: timeout by keyword", NOT_FLAGGED,
         "import requests\n\n\ndef fetch(url):\n    session = requests.Session()\n    return session.get(url, timeout=10)\n"),
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "wrapping: adapter of the file sets a timeout", NOT_FLAGGED,
         "import requests\nfrom requests.adapters import HTTPAdapter\n\n\nclass TimeoutAdapter(HTTPAdapter):\n"
         "    def send(self, request, **kwargs):\n        kwargs['timeout'] = 10\n"
         "        return super().send(request, **kwargs)\n\n\n"
         "def fetch(url):\n    session = requests.Session()\n    session.mount('https://', TimeoutAdapter())\n"
         "    return session.get(url)\n"),
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "wrapping: request() of the session gets a timeout", NOT_FLAGGED,
         "import functools\n\nimport requests\n\n\ndef fetch(url):\n    session = requests.Session()\n"
         "    session.request = functools.partial(session.request, timeout=10)\n    return session.get(url)\n"),
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "wrapping: request() of another session gets a timeout", FLAGGED,
         "import functools\n\nimport requests\n\n\ndef fetch(url):\n    limited = requests.Session()\n"
         "    limited.request = functools.partial(limited.request, timeout=10)\n    session = requests.Session()\n"
         "    return session.get(url)  # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "wrapping: adapter of a library named after the timeout", NOT_FLAGGED,
         "import requests\nfrom httptools_extra import TimeoutAdapter\n\n\ndef fetch(url):\n"
         "    session = requests.Session()\n    session.mount('https://', TimeoutAdapter(5))\n    return session.get(url)\n"),
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "wrapping: adapter of another file sets a timeout", NOT_FLAGGED, {
        "app/limits.py":
            "from requests.adapters import HTTPAdapter\n\n\nclass LimitedAdapter(HTTPAdapter):\n"
            "    def send(self, request, **kwargs):\n        kwargs['timeout'] = 10\n"
            "        return super().send(request, **kwargs)\n",
        "app/rates.py":
            "import requests\n\nfrom app.limits import LimitedAdapter\n\n\ndef fetch(url):\n"
            "    session = requests.Session()\n    adapter = LimitedAdapter()\n"
            "    session.mount('https://', adapter)\n"
            "    return session.get(url)\n"}),
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "wrapping: adapter that only retries", FLAGGED,
         "import requests\nfrom requests.adapters import HTTPAdapter\n\n\ndef fetch(url):\n"
         "    session = requests.Session()\n    session.mount('https://', HTTPAdapter(max_retries=3))\n"
         "    return session.get(url)  # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "receiver: a database session", NOT_FLAGGED,
         "from sqlalchemy.orm import Session\n\n\ndef rows(engine, query):\n    session = Session(engine)\n"
         "    return session.get(query)\n"),
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "wrapping: semgrep rule test file", NOT_FLAGGED,
         "import requests\n\nsession = requests.Session()\n# ruleid: no-requests-lib\nsession.get('https://foo')\n",
         ".semgrep/security/requests/rule_{n}.py"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "wrapping: sample script run from a terminal", NOT_FLAGGED,
         "from urllib.request import urlopen\n\n\ndef main():\n    urlopen('https://example.com/ova')\n\n\n"
         "if __name__ == '__main__':\n    main()\n", "samples/deploy_{n}.py"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "wrapping: sample module imported by an app", FLAGGED,
         "from urllib.request import urlopen\n\n\ndef fetch(url):\n    return urlopen(url)  # <-\n",
         "samples/lib_{n}.py"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "wrapping: a command-line tool of the package (argparse, main)", NOT_FLAGGED,
         "import argparse\nfrom urllib.request import urlopen\n\n\ndef main():\n"
         "    args = argparse.ArgumentParser().parse_args()\n    urlopen('https://pypi.org/pypi/x/json')\n\n\n"
         "if __name__ == '__main__':\n    main()\n", "toolkit/releasing_{n}.py"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-unattended", "iteration: a command-line program that polls forever", FLAGGED,
         "import argparse\nimport time\nfrom urllib.request import urlopen\n\n\ndef main():\n"
         "    argparse.ArgumentParser().parse_args()\n    while True:\n"
         "        urlopen('https://example.com/health')  # <-\n        time.sleep(5)\n", "toolkit/watch_{n}.py"),
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "comments: noqa: S113 without a reason", FLAGGED,
         "import requests\n\nsession = requests.Session()\n\n\ndef fetch(url):\n    return session.get(url)  # noqa: S113 # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "comments: noqa: S113 and another linter switch, no reason", FLAGGED,
         "import requests\n\nsession = requests.Session()\n\n\ndef fetch(url):\n"
         "    return session.get(url)  # noqa: S113, E501  # type: ignore[no-any-return] # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "comments: noqa: S113 with a reason", NOT_FLAGGED,
         "import requests\n\nsession = requests.Session()\n\n\ndef fetch(url):\n"
         "    return session.get(url)  # noqa: S113 - a long poll, the job itself is limited\n"),
    Form("HTTP_WITHOUT_TIMEOUT/session-call", "comments: the reason stands before noqa: S113", NOT_FLAGGED,
         "import requests\n\nsession = requests.Session()\n\n\ndef fetch(url):\n"
         "    return session.get(url)  # a long poll, the job itself is limited  # noqa: S113\n"),
    Form("HTTP_WITHOUT_TIMEOUT/silenced-call", "comments: noqa: S113 without a reason", FLAGGED,
         "import requests\n\n\ndef fetch(url):\n    return requests.get(url)  # noqa: S113 # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/silenced-call", "arguments: timeout=None", FLAGGED,
         "import requests\n\n\ndef send(url, body):\n    return requests.post(url, json=body, timeout=None)  # noqa: S113 # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/silenced-call", "binding: from import", FLAGGED,
         "from requests import get\n\n\ndef fetch(url):\n    return get(url)  # noqa: S113 # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/silenced-call", "strings: a number sign in the URL is no reason", FLAGGED,
         "import requests\n\n\ndef fetch():\n    return requests.get('https://example.com/ #part')  # noqa: S113 # <-\n"),
    Form("HTTP_WITHOUT_TIMEOUT/silenced-call", "comments: noqa: S113 with a reason", NOT_FLAGGED,
         "import requests\n\n\ndef fetch(url):\n    return requests.get(url)  # noqa: S113 a long poll, the job itself is limited\n"),
    Form("HTTP_WITHOUT_TIMEOUT/silenced-call", "comments: no noqa, the linter tells it", NOT_FLAGGED,
         "import requests\n\n\ndef fetch(url):\n    return requests.get(url)\n"),
    Form("HTTP_WITHOUT_TIMEOUT/silenced-call", "comments: noqa of another rule", NOT_FLAGGED,
         "import requests\n\n\ndef fetch(url):\n    return requests.get(url)  # noqa: E501\n"),
    Form("HTTP_WITHOUT_TIMEOUT/silenced-call", "arguments: the timeout is passed, the noqa is left over", NOT_FLAGGED,
         "import requests\n\n\ndef fetch(url):\n    return requests.get(url, timeout=10)  # noqa: S113\n"),
    Form("HTTP_WITHOUT_TIMEOUT/silenced-call", "wrapping: script a developer runs", NOT_FLAGGED,
         "import argparse\nimport requests\n\n\ndef main():\n    argparse.ArgumentParser().parse_args()\n"
         "    requests.get('https://example.com')  # noqa: S113\n", "scripts/load_bundle_{n}.py"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "receiver: urlopen of an object with settings of its own", NOT_FLAGGED,
         "from yt_dlp import YoutubeDL\n\n\ndef fetch(url, options):\n    downloader = YoutubeDL(options)\n    return downloader.urlopen(url).read()\n"),
    Form("HTTP_WITHOUT_TIMEOUT/urlopen-call", "wrapping: a generator under tools/ with a __main__ guard", NOT_FLAGGED,
         "from urllib.request import urlopen\n\n\ndef fetch():\n    return urlopen('https://unicode.org/emoji.txt').read()\n\n\nif __name__ == '__main__':\n    print(fetch())\n", "tools/emoji_{n}.py"),
]

AXES = {
    "HTTP_WITHOUT_TIMEOUT/urlopen-unattended": {
        "receiver": "n/a: urlopen is a function, it has no receiver",
        "async": "n/a: urllib has no async form",
        "py2": "n/a: urllib2.urlopen of Python 2 is not parsed by the AST checks",
        "js": "n/a: Python network clients only",
    },
    "HTTP_WITHOUT_TIMEOUT/stdlib-unattended": {
        "naming": "n/a: the same clients as stdlib-client",
        "receiver": "n/a: the clients are classes of the standard library",
        "iteration": "n/a: the endless loop is a form of binding",
        "strings": "n/a: the host text does not change the form",
        "async": "n/a: asyncio clients take a timeout from asyncio.wait_for, a different form",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Python network clients only",
    },
    "HTTP_WITHOUT_TIMEOUT/urlopen-call": {
        "receiver": "n/a: urlopen is a function, it has no receiver",
        "async": "n/a: urllib has no async form",
        "py2": "n/a: urllib2.urlopen of Python 2 is not parsed by the AST checks",
        "js": "n/a: Python network clients only",
    },
    "HTTP_WITHOUT_TIMEOUT/stdlib-client": {
        "receiver": "n/a: the clients are classes of the standard library, forms of naming",
        "iteration": "n/a: a loop does not change the call, forms of urlopen-call",
        "wrapping": "n/a: the wrapping exemptions are shared with urlopen-call",
        "async": "n/a: asyncio clients take a timeout from asyncio.wait_for, a different form",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Python network clients only",
    },
    "HTTP_WITHOUT_TIMEOUT/session-call": {
        "iteration": "n/a: a loop does not change the call, forms of urlopen-call",
        "strings": "n/a: the URL text does not change the form",
        "async": "n/a: httpx.AsyncClient has a default timeout",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Python network clients only",
    },
    "HTTP_WITHOUT_TIMEOUT/silenced-call": {
        "naming": "n/a: only the functions of requests, forms of binding",
        "receiver": "n/a: a session is session-call",
        "iteration": "n/a: a loop does not change the call, forms of urlopen-call",
        "async": "n/a: requests has no async form",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Python network clients only",
    },
}
