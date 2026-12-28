"""Forms of DUPLICATE_CLASS: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged).
Form(rule_id, "axis: variant", FLAGGED or NOT_FLAGGED, code of the new file, its path, existing): existing =
((path, text), ...) committed at the base."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path existing", defaults=("app/exports.py", ()))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

CLIENT = """class {}Client:
    timeout = 30

    def __init__(self, token):
        self.session = Session()
        self.session.headers["Authorization"] = "Bearer " + token

    def get(self, path, **params):
        answer = self.session.get("{}" + path, params=params, timeout=self.timeout)
        answer.raise_for_status()
        return answer.json()

    def pages(self, path, **params):
        page = 1
        while True:
            rows = self.get(path, page=page, **params)
            if not rows:
                return
            yield from rows
            page += 1
"""

FORMS = [
    Form("DUPLICATE_FUNCTION/likely-copy", "receiver: three methods repeated by classes of one file", FLAGGED, '''class RssFeed(Feed):
    def item_title(self, item):
        if item is None:
            return ""
        title = get_template("snippets/title.html").render({"status": item})
        return get_template("rss/title.html").render({"user": item.user, "title": title}).strip()

    def item_link(self, item):
        if item is None:
            return ""
        link = item.remote_id or item.local_path
        return settings.BASE_URL.rstrip("/") + "/" + link.lstrip("/")

    def item_pubdate(self, item):
        if item is None:
            return ""
        published = item.published_date or item.created_date
        return published.replace(microsecond=0)


class RssReviewsFeed(Feed):  # <-
    def item_title(self, item):
        if item is None:
            return ""
        title = get_template("snippets/title.html").render({"status": item})
        return get_template("rss/title.html").render({"user": item.user, "title": title}).strip()

    def item_link(self, item):
        if item is None:
            return ""
        link = item.remote_id or item.local_path
        return settings.BASE_URL.rstrip("/") + "/" + link.lstrip("/")

    def item_pubdate(self, item):
        if item is None:
            return ""
        published = item.published_date or item.created_date
        return published.replace(microsecond=0)
''', path="app/rss_feed.py"),
    Form("DUPLICATE_FUNCTION/likely-copy", "naming: a class with another name and another address", FLAGGED,
         CLIENT.format("Jira", "https://jira.example").replace(":", ":  # <-", 1), "app/jira.py",
         existing=(("app/git.py", CLIENT.format("Git", "https://git.example")),)),
    Form("DUPLICATE_CLASS/class-copy", "binding: a class that extends the existing one", NOT_FLAGGED, """from app.git import GitClient


class JiraClient(GitClient):
    timeout = 60
""", "app/jira.py", existing=(("app/git.py", CLIENT.format("Git", "https://git.example")),)),
    Form("DUPLICATE_FUNCTION/possible-copy", "naming: two long methods and another name of the class", FLAGGED, '''class Orders:  # <-
    def close(self, invoice, user):
        invoice.status = "closed"
        invoice.closed_by = user
        invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
        notify_owner(invoice.owner, "closed", {"number": invoice.number, "total": invoice.total})
        history.add(invoice, user, "closed", {"number": invoice.number, "total": invoice.total})
        mailer.send(invoice.owner.email, "closed", {"number": invoice.number, "total": invoice.total})
        return invoice

    def reopen(self, invoice, user):
        invoice.status = "open"
        invoice.closed_by = user
        invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
        notify_owner(invoice.owner, "open", {"number": invoice.number, "total": invoice.total})
        history.add(invoice, user, "open", {"number": invoice.number, "total": invoice.total})
        mailer.send(invoice.owner.email, "open", {"number": invoice.number, "total": invoice.total})
        return invoice
''',
         path="app/orders.py", existing=(("app/bills.py", '''class Bills:
    def close(self, invoice, user):
        invoice.status = "closed"
        invoice.closed_by = user
        invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
        notify_owner(invoice.owner, "closed", {"number": invoice.number, "total": invoice.total})
        history.add(invoice, user, "closed", {"number": invoice.number, "total": invoice.total})
        mailer.send(invoice.owner.email, "closed", {"number": invoice.number, "total": invoice.total})
        return invoice

    def reopen(self, invoice, user):
        invoice.status = "open"
        invoice.closed_by = user
        invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
        notify_owner(invoice.owner, "open", {"number": invoice.number, "total": invoice.total})
        history.add(invoice, user, "open", {"number": invoice.number, "total": invoice.total})
        mailer.send(invoice.owner.email, "open", {"number": invoice.number, "total": invoice.total})
        return invoice
'''),)),
    Form("DUPLICATE_FUNCTION/possible-copy", "receiver: two long methods, called on another name", FLAGGED, '''class Orders:  # <-
    def close(this, invoice, user):
        invoice.status = "closed"
        invoice.closed_by = user
        invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
        notify_owner(invoice.owner, "closed", {"number": invoice.number, "total": invoice.total})
        history.add(invoice, user, "closed", {"number": invoice.number, "total": invoice.total})
        mailer.send(invoice.owner.email, "closed", {"number": invoice.number, "total": invoice.total})
        return invoice

    def reopen(this, invoice, user):
        invoice.status = "open"
        invoice.closed_by = user
        invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
        notify_owner(invoice.owner, "open", {"number": invoice.number, "total": invoice.total})
        history.add(invoice, user, "open", {"number": invoice.number, "total": invoice.total})
        mailer.send(invoice.owner.email, "open", {"number": invoice.number, "total": invoice.total})
        return invoice
''',
         path="app/orders.py", existing=(("app/bills.py", '''class Bills:
    def close(self, invoice, user):
        invoice.status = "closed"
        invoice.closed_by = user
        invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
        notify_owner(invoice.owner, "closed", {"number": invoice.number, "total": invoice.total})
        history.add(invoice, user, "closed", {"number": invoice.number, "total": invoice.total})
        mailer.send(invoice.owner.email, "closed", {"number": invoice.number, "total": invoice.total})
        return invoice

    def reopen(self, invoice, user):
        invoice.status = "open"
        invoice.closed_by = user
        invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
        notify_owner(invoice.owner, "open", {"number": invoice.number, "total": invoice.total})
        history.add(invoice, user, "open", {"number": invoice.number, "total": invoice.total})
        mailer.send(invoice.owner.email, "open", {"number": invoice.number, "total": invoice.total})
        return invoice
'''),)),
]

# ---- a long method of a class: nothing is left to decide ----
LONG_CLASS = '''class {name}:
    def close(self, invoice, user):
        invoice.status = "closed"
        invoice.closed_by = user
        invoice.total = sum(line.price * line.amount for line in invoice.lines.all())
        if invoice.total > settings.LARGE_TOTAL:
            invoice.needs_review = True
            notify_reviewers(invoice, {"number": invoice.number, "total": invoice.total})
        invoice.save(update_fields=["status", "closed_by", "closed_at", "total", "needs_review"])
        notify_owner(invoice.owner, "closed", {"number": invoice.number, "total": invoice.total})
        history.add(invoice, user, "closed", {"number": invoice.number, "total": invoice.total})
        mailer.send(invoice.owner.email, "closed", {"number": invoice.number, "total": invoice.total})
        return invoice

    def reopen(self, invoice, user):
        if invoice.is_archived:
            raise PermissionDenied("the invoice is archived")
        invoice.status = "open"
        invoice.closed_by = None
        invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
        notify_owner(invoice.owner, "open", {"number": invoice.number, "total": invoice.total})
        mailer.send(invoice.owner.email, "open", {"number": invoice.number, "total": invoice.total})
        history.add(invoice, user, "open", {"number": invoice.number, "total": invoice.total})
        return invoice
'''

FORMS += [
    Form("DUPLICATE_CLASS/class-copy", "naming: a long method and a short one, another name of the class", FLAGGED,
         LONG_CLASS.replace("{name}:", "Orders:  # <-"), path="app/orders.py", existing=(("app/bills.py", LONG_CLASS.replace("{name}", "Bills")),)),
]

AXES = {
    "DUPLICATE_CLASS/class-copy": {
        "receiver": "n/a: the normal form is the one of DUPLICATE_FUNCTION/possible-copy, whose forms cover the axis",
        "arguments": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "iteration": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "strings": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "wrapping": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "async": "n/a: every sub-rule compares the same normal form (function-copy forms, ci/unit/test_rc_clones.py)",
        "py2": "n/a: a file this Python cannot parse is told as not compared",
        "js": "n/a: scripts have rules of their own (DUPLICATE_FUNCTION/script-copy)",
    },
}
