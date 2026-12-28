"""Does a part of a template ever run? {% if show_sync %} is never true when nobody gives the page a show_sync.

    DeadBranches(model, pages).holds(template, text, position)      pages: PageNames, what the views of one page give it"""
import re

from raccode.model.base import is_test_path
from raccode.model.index import run_git

TAG = re.compile(r"{%[-+]?\s*(?P<word>if|elif|else|empty|endif|ifequal|endifequal|ifnotequal|endifnotequal|ifchanged|endifchanged|for|endfor)\b(?P<rest>.*?)[-+]?%}", re.S)
OPERAND = r"(?P<{}>[A-Za-z_]\w*)(?:\.\w+)*"
VALUE = r"(?:\"[^\"]*\"|'[^']*'|\d+)"
# conditions that are false for a name without a value; "x == y" may compare two of them
FALSE_WITHOUT = re.compile(r"\(?\s*(?:" + OPERAND.format("alone") + r"(?:\|length)?|" + OPERAND.format("left") + r"\s*(?:==|>=?)\s*" + VALUE + "|" + VALUE + r"\s+in\s+" + OPERAND.format("right") + r")\s*\)?")
FLAG_OF_USER = re.compile(r"\(?\s*(?:request\.)?user\.((?:is|has|can)_\w+)\s*\)?")
FLAG_OF_LIBRARY = re.compile(r"is_(?:authenticated|anonymous|staff|superuser|active|verified|hijacked|impersonate\w*)$|has_(?:perms?|module_perms|usable_password)$")   # of Django, django_otp, hijack
LOOP = re.compile(r"\s*[\w,\s]+?\s+in\s+(?P<name>[A-Za-z_]\w*)(?:\.\w+)*\s*$")
# given by Django, a generic view, the admin or a template engine
GIVEN = re.compile(r"(?:request|user|perms|messages|form|formset|object|object_list|view|page_obj|paginator|is_paginated|page|csrf_token|csrf_input|forloop|loop|block|self|super|debug|sql_queries|session|config|g|"
                   r"LANGUAGES|LANGUAGE_\w+|TIME_ZONE|TZ|MEDIA_URL|STATIC_URL|DEFAULT_MESSAGE_LEVELS|True|true|false|none|widget|field|fields|errors|exception|reason|next|token|validlink|protocol|domain|uid|"
                   r"table|filter|value|group|group_list|user_list|permission|permission_list|site|site_\w+|title|subtitle|content|slot|attrs|children|latest|day|week|month|year|(?:previous|next)_\w+|date_list|flatpage|response|serializer|settings|params|(?:has|show|is)_(?:popup|\w*permission))$")
LIBRARY_FOLDER = re.compile(r"(?:^|/)(?:admin|rest_framework|account|socialaccount|allauth|mfa|jazzmin|unfold|wagtail\w*|debug_toolbar|django|registration|errors?)/")
PROCESSOR = re.compile(r"[\"'](\w+(?:\.\w+)*\.context_processors?\.\w+)[\"']")
PAGES = ("*.html", "*.jinja", "*.jinja2", "*.j2", "*.txt", "*.xml", "*.htm")


class DeadBranches:
    def __init__(self, model, pages=None):
        self.pages = pages
        self.model, self._given, self._foreign, self._rows = model, {}, None, None

    def holds(self, template, text, position):
        """The place stands in {% if name %} or {% for row in name %}, and nobody gives the page this name."""
        if LIBRARY_FOLDER.search(template):
            return False
        opened = []   # for each open tag the ways to its branch, for each way the names it needs
        for tag in TAG.finditer(text, 0, position):
            word = tag.group("word")
            if word.startswith("end"):
                if opened:
                    opened.pop()
            elif word in ("elif", "else", "empty"):
                if opened:
                    opened[-1] = self._ways(tag.group("rest")) if word == "elif" else [[]]
            else:
                opened.append(self._ways(tag.group("rest")) if word == "if" else self._ways_of_loop(tag.group("rest")) if word == "for" else [[]])
        return any(all(any(self._is_unknown_flag(name) if "." in name else not self._is_given(name) or self._is_kept_from(template, name) for name in names) for names in ways) for ways in opened)

    @staticmethod
    def _ways(condition):
        """a and b or c: [[a, b], [c]], names each of which must have a value for that way to be true."""
        if re.search(r"\b(?:not|is)\b|!=|<", re.sub(VALUE, "0", condition)):
            return [[]]
        found = [[FALSE_WITHOUT.fullmatch(part.strip()) for part in re.split(r"\band\b", way)] for way in re.split(r"\bor\b", condition)]
        flags = [[FLAG_OF_USER.fullmatch(part.strip()) for part in re.split(r"\band\b", way)] for way in re.split(r"\bor\b", condition)]
        return [[match.group("alone") or match.group("left") or match.group("right") for match in way if match is not None] + ["user." + flag.group(1) for flag in marks if flag is not None] for way, marks in zip(found, flags)]

    @staticmethod
    def _ways_of_loop(rest):
        found = LOOP.match(rest)
        return [[found.group("name")] if found is not None else []]

    def _is_unknown_flag(self, name):
        """{% if user.is_accountant %}, and no code of the project has the word."""
        flag = name.partition(".")[2]
        if name not in self._given:
            self._given[name] = bool(FLAG_OF_LIBRARY.match(flag)) or any(not is_test_path(file) for file in self.model.files_with(flag)) or self._is_put_together(flag)
        return not self._given[name]

    def _is_given(self, name):
        if name in ("False", "None"):   # {% if False %}
            return False
        if name not in self._given:
            self._given[name] = bool(GIVEN.match(name)) or self._has_foreign_names() or self._is_row(name) \
                or any(not is_test_path(file) for file in self.model.files_with(name)) or self._is_set_by_page(name) or self._is_put_together(name)
        return self._given[name]

    def _is_kept_from(self, template, name):
        """Other pages get the name, this one never does."""
        return self.pages is not None and not GIVEN.match(name) and self.pages.lacks(template, name) and not self._is_put_together(name)

    def _is_put_together(self, name):
        """f"user_can_{feature}", "user_can_" + feature, "user_can_%s": the name is made by the code."""
        cuts = [place for place, letter in enumerate(name) if letter == "_"]
        if not cuts:
            return False
        starts, ends = "|".join(name[:place + 1] for place in cuts), "|".join(name[place:] for place in cuts)
        listed = run_git(self.model.root, ["grep", "--untracked", "-l", "-I", "-E", r"[\"'](%s)(\{|%%|[\"'] *[+])|(\}|%%s|[+] *[\"'])(%s)[\"']" % (starts, ends), "--", "*.py"]) or ""
        return any(not is_test_path(file) for file in listed.splitlines())

    def _has_foreign_names(self):
        """A context processor of a library: its names are not in the project. No settings to read: the same."""
        if self._foreign is None:
            django = self.model.django
            listed = {match for file in django.settings_files for match in PROCESSOR.findall(self.model.source(file))}
            self._foreign = django.settings_elsewhere or not django.settings_files or any(
                not text.startswith(("django.", "social_django.")) and not self._is_of_project(text) for text in listed)
        return self._foreign

    def _is_of_project(self, text):
        parts = text.split(".")
        return any(file.endswith(("/".join(parts[:count]) + ".py", "/".join(parts[:count]) + "/__init__.py")) for count in range(len(parts), 0, -1) for file in self.model.files_with(parts[-1]))

    def _is_row(self, name):
        """DetailView of Order gives order, ListView order_list."""
        if self._rows is None:
            self._rows = {info.name.rpartition(".")[2].lower() for info in self.model.django.by_key.values()}
        return name.lower() in self._rows or name.endswith("_list") and name[:-5].lower() in self._rows

    def _is_set_by_page(self, name):
        """{% with name=... %}, {% for name in ... %}, {% tag as name %}, <c-card name="...">."""
        sets = re.compile(r"\b{0}\s*=(?!=)|\bas\s+(?:\w+\s*,\s*)*{0}\b|{{%[-+]?\s*for\b[^%]*\b{0}\b[^%]*\sin\s|{{%[-+]?\s*(?:set|macro|call|import|from)\b[^%]*\b{0}\b".format(re.escape(name)))
        listed = run_git(self.model.root, ["grep", "--untracked", "-h", "-I", "-w", "-F", "-e", name, "--", *PAGES]) or ""
        return any(sets.search(row) for row in listed.splitlines())


__all__ = ["DeadBranches"]
