"""Options of views, admin classes, filters, serializers and forms that name a field the model or the form does not have."""
import ast
import difflib
import re

from raccode.model.base import ExternalClass, constant_value, dotted_text, is_test_path, keyword_value, last_part
from raccode.names.closed import HAS, MISSING, Answer, is_child_of_library_model
from raccode.names.queries import Hit

SEARCH_SIGNS = "^=@$"
MULTIPLE, MODEL_FORM_VIEW = "django.views.generic.list.MultipleObjectMixin", "django.views.generic.edit.ModelFormMixin"
GENERIC_API = "rest_framework.generics.GenericAPIView"
ADMIN = "django.contrib.admin.options.BaseModelAdmin"
FILTER_SET, FILTER = "django_filters.filterset.BaseFilterSet", "django_filters.Filter"
SOURCE_FIELDS_WITHOUT_ATTRIBUTE = {"SerializerMethodField", "HiddenField", "HyperlinkedIdentityField"}
FORM_OF_ANOTHER = re.compile(r"\bform\s*=\s*(?:\w+\.)*([A-Z]\w*)\b(?!\s*[(.])")
FORM_OF_FACTORY = re.compile(r"\b(?:modelform|modelformset|inlineformset)_factory\((?:\s*[\w.]+,)+?\s*(?:\w+\.)*(\w*Form)\b")
CHANGES_CLEANED = re.compile(r"cleaned_data\.(update|setdefault)\(|\bself\.cleaned_data = |\bdata = self\.cleaned_data\b.*data\.update", re.S)
FORMSET_FIELDS = {"DELETE", "ORDER", "id"}
FORM_OPTIONS = ("labels", "help_texts", "widgets", "error_messages", "field_classes")
HOOKS = {   # base class -> (prefix of a method that runs for the field in its name)
    "django.forms.BaseForm": "clean_", "rest_framework.serializers.Serializer": "validate_"}
# methods of a serializer that decide about the names of Meta.fields themselves
CHANGED_LATER = re.compile(r"\bextra_kwargs\s*(\[[^\]\n]*\]\s*=(?!=)|\.(update|setdefault)\(|\|=)|\.extra_kwargs\s*=(?!=)")
MANY_KEYS = 2   # a dictionary with so many other fields of a serializer is one of its rows
FIELD_BUILDERS = {"get_extra_kwargs", "include_extra_kwargs", "build_field", "build_unknown_field", "build_property_field", "get_field_names", "get_fields"}


class OptionNames:
    def __init__(self, offers, texts):
        self.model, self.django, self.offers, self.texts = offers.model, offers.django, offers, texts
        self._admin_models = self._filter_views = self._has_inlines = self._made_forms = None
        self._handed, self._fields_of_forms, self._adders, self._writers = {}, {}, {}, {}   # by file, form, method, function

    def find(self, file):
        for qualname in self.model.project.summary(file)["c"]:
            info = self.model.class_by_name(file, qualname)
            if info is None or info.node is None:
                continue
            self.texts.budget.check()
            if self.only and self.only <= {"admin-option", "query-name"}:
                if "admin-option" in self.only and self.model.is_subclass(info, ADMIN):
                    yield from self._check_admin(info, file)
            elif self.model.is_subclass(info, GENERIC_API):
                yield from self._check_api_view(info, file)
            elif self.model.is_subclass(info, "django.views.View"):
                yield from self._check_view(info, file)
            elif self.model.is_subclass(info, ADMIN):
                yield from self._check_admin(info, file)
            elif self.model.is_subclass(info, FILTER_SET):
                yield from self._check_filters(info, file)
            elif self.model.is_subclass(info, "rest_framework.serializers.Serializer"):
                yield from self._check_serializer(info, file)
            elif self.model.is_subclass(info, "django.forms.BaseForm"):
                yield from self._check_form(info, file)

    # ---------- helpers ----------
    def _own(self, info, name):
        """Value of an option written in this class itself."""
        attribute = info.own_attributes.get(name)
        return attribute.value if attribute is not None and not attribute.in_init and not attribute.computed else None

    def _paths(self, row, items, file, sub_rule, target, signs=""):
        """Hits of the texts that are no query name of the model."""
        for text, node, where in items:
            if where != file:
                continue
            answer = self.offers.query_path(row, text.lstrip(signs + "-+"))
            if answer.state == MISSING:
                yield Hit(sub_rule=sub_rule, file=file, line=node.lineno, name=text, answer=answer, target=target)

    def row_of_view(self, info):
        """ModelInfo of the rows a class based view reads."""
        owner, member = info.find("get_queryset")
        if owner is not None and not isinstance(owner, ExternalClass):
            found = self.model.return_type(member) if hasattr(member, "node") else None
            return self.django.model(found) if found is not None and found.kind in ("queryset", "manager") else None
        row = self.django.view_row(info)
        return self.django.model(row) if row is not None else None

    # ---------- views ----------
    def _check_view(self, info, file):
        row = self.row_of_view(info)
        if row is None:
            return
        ordering = self._own(info, "ordering")
        if ordering is not None and self.model.is_subclass(info, MULTIPLE) and isinstance(info.find("get_ordering")[0], (ExternalClass, type(None))):
            yield from self._paths(row, self._texts(ordering, file), file, "view-option", "ordering")
        fields = self._own(info, "fields")
        if fields is not None and self.model.is_subclass(info, MODEL_FORM_VIEW):
            yield from self._paths(row, self.texts.elements(fields, file), file, "view-option", "fields")
        slug = self._own(info, "slug_field")
        if slug is not None:
            yield from self._paths(row, self.texts.values(slug, file), file, "view-option", "slug_field")

    def _texts(self, node, file):
        return self.texts.values(node, file) if isinstance(node, ast.Constant) else self.texts.elements(node, file)

    def _check_api_view(self, info, file):
        row = self.row_of_view(info)
        if row is None:
            return
        backends = self._backends(info)
        lookup = self._own(info, "lookup_field")
        if lookup is not None and "get_object" not in info.methods and self._asks_for_one(info):
            yield from self._paths(row, self.texts.values(lookup, file), file, "view-option", "lookup_field")
        if backends is None:
            return
        for option, backend, signs in (("search_fields", "rest_framework.filters.SearchFilter", SEARCH_SIGNS),
                                       ("ordering_fields", "rest_framework.filters.OrderingFilter", ""),
                                       ("ordering", "rest_framework.filters.OrderingFilter", ""),
                                       ("filterset_fields", "django_filters.rest_framework.DjangoFilterBackend", "")):
            value = self._own(info, option)
            if value is None or not any(self._is_backend(name, backend) for name in backends):
                continue
            if isinstance(value, ast.Dict):
                yield from self._check_lookup_table(row, value, file, option)
            elif constant_value(value) != "__all__":
                yield from self._paths(row, self._texts(value, file) + self._pairs(value, file), file, "view-option", option, signs)

    @staticmethod
    def _asks_for_one(info):
        """get_object() reads lookup_field: an action of the library that nobody wrote anew, or code of the view that calls it or the action above it."""
        own = [method for item in info.mro if not isinstance(item, ExternalClass) for method in item.own_methods.values()]
        return any(isinstance(info.find(name)[0], ExternalClass) for name in ("retrieve", "update", "destroy")) or any(
            isinstance(node, ast.Attribute) and (node.attr == "get_object" or node.attr in ("retrieve", "update", "destroy") and isinstance(node.value, ast.Call)
                                                 and dotted_text(node.value.func) == "super") for method in own for node in ast.walk(method.node))

    def _is_backend(self, name, wanted):
        """The backend is the one of the library, or a class of the project below it that keeps its reading of the option."""
        if name == wanted or last_part(name) == last_part(wanted) and not self.model.class_info(name):
            return True
        info = self.model.class_info(name)
        return info is not None and self.model.is_subclass(info, wanted) and not {
            "get_search_fields", "get_valid_fields", "filter_queryset", "get_filterset_class", "remove_invalid_fields"}.intersection(
                method for item in info.mro if not isinstance(item, ExternalClass) for method in item.own_methods)

    def _backends(self, info):
        attribute = info.attributes.get("filter_backends")
        if attribute is not None:
            return self.django.class_names(attribute.value, attribute.file)
        found = []
        for setting in self.django.setting("REST_FRAMEWORK"):
            if isinstance(setting.node, ast.Dict):
                for key, value in zip(setting.node.keys, setting.node.values):
                    if constant_value(key) == "DEFAULT_FILTER_BACKENDS":
                        found += self.django.texts(value, setting.file) or []
        return found

    @staticmethod
    def _pairs(value, file):
        """(("name", "Label"), ...): the first item of each pair."""
        if not isinstance(value, (ast.List, ast.Tuple)):
            return []
        return [(item.elts[0].value, item.elts[0], file) for item in value.elts if isinstance(item, (ast.Tuple, ast.List)) and item.elts
                and isinstance(constant_value(item.elts[0]), str)]

    def _check_lookup_table(self, row, node, file, option):
        """filterset_fields = {"name": ["exact", "icontains"]}"""
        for key, value in zip(node.keys, node.values):
            name = constant_value(key)
            if not isinstance(name, str):
                continue
            found = list(self._paths(row, [(name, key, file)], file, "view-option", option))
            yield from found
            for item in value.elts if isinstance(value, (ast.List, ast.Tuple)) and not found else ():
                lookup = constant_value(item)
                if isinstance(lookup, str):
                    yield from self._paths(row, [(name + "__" + lookup, item, file)], file, "view-option", option)

    # ---------- admin ----------
    def _rows_of_admin(self, info):
        if self._admin_models is None:
            self._admin_models = {}
            for item in self.django.admin:
                if item.cls is not None:
                    self._admin_models.setdefault(item.cls.key, []).append(self.django.model(item.model) if item.model else None)
        rows = [row for item in [info] + self.model.subclasses(info) for row in self._admin_models.get(item.key, [])]
        attribute = info.attributes.get("model")
        if not rows and attribute is not None and attribute.value is not None:   # an inline
            rows = [self.django.model_named(attribute.value, attribute.file)]
        return rows if rows and None not in rows else []

    def _check_admin(self, info, file):
        rows = self._rows_of_admin(info)
        if not rows:
            return
        for option in ("search_fields", "ordering", "list_select_related", "list_prefetch_related"):
            value = self._own(info, option)
            if value is None or option == "search_fields" and "get_search_results" in info.methods:
                continue
            items = self.texts.elements(value, file)
            if option == "ordering":   # admin.E033 reads a name of the model itself
                items = [item for item in items if "__" in item[0]]
            yield from self._everywhere(rows, items, file, option, SEARCH_SIGNS if option == "search_fields" else "")
        if "get_form" in info.methods or "get_fieldsets" in info.methods or "formfield_overrides" in info.methods:
            return
        shown = self._shown_fields(info, file)
        if shown is None:
            return
        extra, items = shown
        for text, node, where in items:
            if where == file and text not in extra and "__" not in text and not self._shows_itself(info, rows, text):
                answers = [self.offers.query_path(row, text) for row in rows]
                if all(answer.state == MISSING for answer in answers):
                    yield Hit(sub_rule="admin-option", file=file, line=node.lineno, name=text, answer=answers[0], target="fields")

    def _everywhere(self, rows, items, file, option, signs):
        """A name every registered model lacks."""
        for text, node, where in items:
            answers = [self.offers.query_path(row, text.lstrip(signs + "-+")) for row in rows]
            if where == file and all(answer.state == MISSING for answer in answers):
                yield Hit(sub_rule="admin-option", file=file, line=node.lineno, name=text, answer=answers[0], target=option)

    def _shown_fields(self, info, file):
        """(names of read-only and form fields, [names in fields, fieldsets and exclude]); None when the form is not known."""
        extra = set()
        for option in ("readonly_fields",):
            for item in info.mro:
                attribute = item.own_attributes.get(option) if not isinstance(item, ExternalClass) else None
                if attribute is not None:
                    texts = self.django.texts(attribute.value, attribute.file)
                    if texts is None:
                        return None
                    extra.update(texts)
        if "get_readonly_fields" in info.methods:
            return None
        form = info.attributes.get("form")
        if form is not None:
            definition = self.model.resolve(form.value, form.file) if form.value is not None and dotted_text(form.value) else None
            cls = self.model.class_info(definition) if definition is not None and definition.file else None
            if cls is None or not self.offers.is_closed(cls) and cls.unknown_base:
                return None
            extra.update(name for name, item in cls.attributes.items() if isinstance(item.value, ast.Call))
        items = []
        value = self._own(info, "fields")
        if value is not None:
            items += self._nested(value, file)
        value = self._own(info, "fieldsets")
        for part in ast.walk(value) if value is not None else ():
            if isinstance(part, ast.Dict):
                for key, inner in zip(part.keys, part.values):
                    if constant_value(key) == "fields":
                        items += self._nested(inner, file)
        return extra, items   # a name in exclude that no field has changes nothing

    def _shows_itself(self, info, rows, name):
        """A method of the admin class or a property of the row: shown to people who may only look."""
        return info.find(name)[0] is not None or self.offers.unread.has_outside_base(info) or any(self.offers.attribute(row.cls, name).state != MISSING for row in rows)

    def _nested(self, node, file):
        """fields = ("name", ("first", "last"))"""
        found = list(self.texts.elements(node, file))   # a list of its own: the answer is kept
        for item in node.elts if isinstance(node, (ast.List, ast.Tuple)) else ():
            if isinstance(item, (ast.List, ast.Tuple)):
                found += self.texts.elements(item, file)
        return found

    # ---------- django-filter ----------
    def _rows_of_filters(self, info):
        meta = self.django.meta_class(info)
        attribute = meta.attributes.get("model") if meta is not None else None
        for item in info.mro[1:]:
            if attribute is None and not isinstance(item, ExternalClass):
                meta = self.django.meta_class(item)
                attribute = meta.attributes.get("model") if meta is not None else None
        own = [self.django.model_named(attribute.value, attribute.file)] if attribute is not None else []
        if self._filter_views is None:
            self._filter_views = {}
            for view in self.model.subclasses("django.views.View"):
                option = view.attributes.get("filterset_class")
                definition = self.model.resolve(option.value, option.file) if option is not None and option.value is not None \
                    and dotted_text(option.value) else None
                if definition is not None:
                    self._filter_views.setdefault(definition.name, []).append(self.row_of_view(view))
        # the filter runs over the rows of the view, whatever Meta.model says
        return own + [row for item in [info] + self.model.subclasses(info) for row in self._filter_views.get(item.name, [])]

    def _given_rows(self, info):
        """Models of the querysets the code gives to the filter set: OrderFilter(request.GET, queryset=...). They win over Meta.model."""
        found = []
        for item in [info] + self.model.subclasses(info):
            for site in self.model.calls_named(item.short_name):
                rows = keyword_value(site.node, "queryset") or (site.node.args[1] if len(site.node.args) > 1 else None)
                if rows is not None:
                    kind = self.model.type_of(rows, site.file)
                    found.append(self.django.model(kind) if kind is not None and kind.kind in ("queryset", "manager") else None)
        return found

    def _is_passed_around(self, info):
        """chosen = OrderFilter if simple else LineFilter: whoever calls it gives a queryset nobody sees here."""
        return any(info.short_name in self._handed_on(file) for file in self.model.passing(self.model.files_with(info.short_name)))

    def _handed_on(self, file):
        """Names a file reads, except the callee of a call, a base class, filterset_class = OrderFilter and OrderFilter.Meta. Read once."""
        if file not in self._handed:
            plain, tree = set(), self.model.tree(file)
            nodes = list(ast.walk(tree)) if tree is not None else []
            for node in nodes:
                if isinstance(node, ast.Call):
                    plain.add(id(node.func))
                elif isinstance(node, ast.ClassDef):
                    plain.update(id(item) for base in node.bases for item in ast.walk(base))
                elif isinstance(node, (ast.Assign, ast.AnnAssign)) and "filterset_class" in ast.unparse(node).split("=")[0]:
                    plain.add(id(node.value))
                elif isinstance(node, ast.Attribute) and id(node) not in plain:
                    plain.add(id(node.value))   # OrderFilter.Meta, OrderFilter.base_filters
            self._handed[file] = {node.id for node in nodes if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and id(node) not in plain}
        return self._handed[file]

    def _check_filters(self, info, file):
        rows = self._rows_of_filters(info) + self._given_rows(info)
        known = bool(rows) and None not in rows and "filter_queryset" not in info.methods
        # a class that is handed on may get another model: then only a path that this model has up to the lookup shows that it is the right one
        sure = known and not any(self._is_passed_around(item) for item in [info] + self.model.subclasses(info))
        for name, attribute in info.own_attributes.items():
            call = attribute.value
            if attribute.in_init or not isinstance(call, ast.Call) or not dotted_text(call.func):
                continue
            definition = self.model.resolve(call.func, file)
            method = constant_value(keyword_value(call, "method")) if definition is not None else None
            if isinstance(method, str) and self._is_filter(definition):
                yield from self._check_method_name(info, method, keyword_value(call, "method"), file, "method")
            if not known or definition is None or not self._keeps_filter(definition) or keyword_value(call, "method") is not None:
                continue
            if self._is_ordering(definition):
                yield from self._check_ordering(rows, call, file) if sure else ()
                continue
            node = keyword_value(call, "field_name") or keyword_value(call, "name") or (call.args[0] if call.args else None)
            path = name if node is None else constant_value(node)
            if not isinstance(path, str):
                continue
            lookup = keyword_value(call, "lookup_expr") or keyword_value(call, "lookup_type")
            lookup = "exact" if lookup is None else constant_value(lookup)
            full = path + "__" + lookup if isinstance(lookup, str) and lookup != "exact" else path
            answers = [self.offers.query_path(row, full) for row in rows]
            if all(answer.state == MISSING and (sure or "lookup" in answer.kind and "__" in path) for answer in answers):
                yield Hit(sub_rule="filter-field", file=file, line=(node or call).lineno, name=full, answer=answers[0], target=name)

    def _is_filter(self, definition):
        return self.model.is_subclass(definition.name, FILTER) or definition.name == FILTER

    def _check_method_name(self, info, name, node, file, option):
        """A method another line names by a text: the class and every class below it lack it."""
        answer = self.offers.attribute(info, name)
        if answer.state == MISSING and not self._used_as_mixin(info):
            answer.kind, answer.known = "method", [known for known in info.methods if not known.startswith("__")]
            yield Hit(sub_rule="method-name", file=file, line=node.lineno, name=name, answer=answer, target=option)

    def _used_as_mixin(self, info):
        """A class below it has other bases too: one of those may bring the name."""
        return any(len(item.bases) > 1 for item in self.model.subclasses(info))

    def _keeps_filter(self, definition):
        """A filter class of django-filter, or one of the project that leaves the query to it."""
        if definition.external:
            return self.model.is_subclass(definition.name, FILTER) if definition.name != FILTER else True
        info = self.model.class_info(definition)
        return info is not None and self.model.is_subclass(info, FILTER) and not {"filter", "__init__", "get_method"}.intersection(
            method for item in info.mro if not isinstance(item, ExternalClass) for method in item.own_methods)

    def _is_ordering(self, definition):
        return self.model.is_subclass(definition.name, "django_filters.OrderingFilter")

    def _check_ordering(self, rows, call, file):
        """OrderingFilter(fields=(("created", "created"), ...)): the first of a pair is the field; a dictionary has it as the key."""
        value = keyword_value(call, "fields")
        if value is None:
            return
        items = self.texts.keys(value, file) if isinstance(value, ast.Dict) else self._pairs(value, file) + self.texts.elements(value, file)
        yield from self._of_filters(rows, items, file)

    def _of_filters(self, rows, items, file):
        for text, node, where in items:
            answers = [self.offers.query_path(row, text) for row in rows]
            if where == file and all(answer.state == MISSING for answer in answers):
                yield Hit(sub_rule="filter-field", file=file, line=node.lineno, name=text, answer=answers[0], target="ordering")

    # ---------- serializers ----------
    def _check_serializer(self, info, file):
        names = self.serializer_fields(info)
        yield from self._check_hooks(info, "validate_", names, file)
        for name, attribute in info.own_attributes.items():
            call = attribute.value
            if not attribute.in_init and isinstance(call, ast.Call) and last_part(dotted_text(call.func) or "") == "SerializerMethodField":
                method = keyword_value(call, "method_name") or (call.args[0] if call.args else None)
                text = "get_" + name if method is None else constant_value(method)
                if isinstance(text, str) and self.model.resolve(call.func, file) is not None:
                    yield from self._check_method_name(info, text, method or call, file, "SerializerMethodField")
        yield from self._check_serializer_meta(info, names, file)
        found = self.django.serializer(info)
        if found is None or found.model is None:
            return
        cls = self.model.class_info(found.model)
        row = self.django.model_of_class(cls) if cls is not None else None
        if row is None:
            return
        declared = {name: field for name, field in (found.fields or {}).items() if field.declared}
        meta = self.django.meta_class(info)
        fields = meta.own_attributes.get("fields") if meta is not None else None
        items = self.texts.elements(fields.value, file) if fields is not None and found.fields is not None else []
        sources = self._given_sources(info)
        if sources is None or any(not text.isidentifier() for text, _node, _where in items) \
                or not self.model.is_subclass(info, "rest_framework.serializers.ModelSerializer"):
            items = []   # ("*", "-name"): the project reads the option in its own way; a plain Serializer does not read it at all
        for text, node, where in items:
            # url is the address of the row, DRF makes it
            if where == file and text not in declared and text not in self.offers.unread.url_names and text not in sources:
                answer = self.offers.attribute(cls, text)
                if answer.state == MISSING and not self._may_be_given(info, text) and not any(
                        text in item.own_attributes for item in info.mro if not isinstance(item, ExternalClass)) \
                        and not self._answers_by_itself(info):
                    yield Hit(sub_rule="serializer-field", file=file, line=node.lineno, name=text, answer=answer, target="Meta.fields")
        if {"to_representation", "get_attribute"}.intersection(
                name for item in info.mro if not isinstance(item, ExternalClass) for name in item.own_methods):
            return
        for name, field in declared.items():
            if name in info.own_attributes and field.node is not None and not self._is_key_of_rows(info, name, declared.keys() | {text for text, _node, _where in items}, file):
                yield from self._check_source(cls, name, field, file)

    def _answers_by_itself(self, info):
        """to_representation builds the whole answer and asks no field of the class: Meta.fields is never read then."""
        for item in info.mro:
            if isinstance(item, ExternalClass):
                return False
            method = item.own_methods.get("to_representation")
            if method is not None:
                return not any(isinstance(node, ast.Call) and last_part(dotted_text(node.func) or "") == "super"
                               or isinstance(node, ast.Attribute) and node.attr in ("fields", "_readable_fields", "to_representation")
                               for node in ast.walk(method.node))
        return False

    def _is_key_of_rows(self, info, name, names, file):
        """rows = [{"id": pc.pk, "name": pc.name, "busy": pc.pk in busy}]: the serializer is given dictionaries that have the name, no rows of the model."""
        for other in {file, *self.model.files_with(info.short_name)}:
            text = self.model.source(other) if not is_test_path(other) else ""
            if not re.search(r"[\"']" + re.escape(name) + r"[\"']\s*:", text or ""):
                continue
            for node in ast.walk(self.model.tree(other) or ast.Module(body=[], type_ignores=[])):   # no tree: the file does not parse
                keys ={constant_value(key) for key in node.keys if key is not None} if isinstance(node, ast.Dict) else ()
                if name in keys and len(names.intersection(keys)) > MANY_KEYS:
                    return True
        return False

    def _is_put_in_later(self, cls, name):
        """data = KeySerializer(row).data; data["key"] = key: the view adds the value itself."""
        put = re.compile(r"\b(\w+)\[[\"']" + re.escape(name) + r"[\"']\] *= *[^=]")
        for file in self.model.files_with(cls.short_name):
            text = self.model.source(file) if not is_test_path(file) else ""
            for holder in {match.group(1) for match in put.finditer(text)}:   # what the serializer gave, not any dict with the key
                if any("data" in given.replace("request.data", "") or cls.short_name in given for given in re.findall(r"\b" + holder + r"\s*(?:=(?!=)|\bin\b)([^\n]*)", text)):
                    return True
        return False

    def _given_sources(self, info):
        """Names of the fields that extra_kwargs = {"code": {"source": "postcode"}} takes from another attribute; None when a method decides."""
        if FIELD_BUILDERS.intersection(name for item in info.mro if not isinstance(item, ExternalClass) for name in item.own_methods):
            return None
        own, meta = info.attributes.get("url_field_name"), self.django.meta_class(info)
        attribute, found = meta.attributes.get("extra_kwargs") if meta is not None else None, {constant_value(own.value) if own is not None else None}
        value = attribute.value if attribute is not None else None
        for key, item in zip(value.keys, value.values) if isinstance(value, ast.Dict) else ():
            if not isinstance(item, ast.Dict) or any(constant_value(option) in ("source", None) for option in item.keys if option is not None) or None in item.keys:
                found.add(constant_value(key))
        return found

    def _may_be_given(self, info, name):
        """extra_kwargs or the name of the address is computed: the name counts as given when it stands in quotes a second time in the project."""
        own, meta = info.attributes.get("url_field_name"), self.django.meta_class(info)
        attribute = meta.attributes.get("extra_kwargs") if meta is not None else None
        value = attribute.value if attribute is not None else None
        computed = attribute is not None and (not isinstance(value, ast.Dict) or None in value.keys or any(constant_value(key) is None for key in value.keys)) \
            or own is not None and constant_value(own.value) is None or "url_field_name" in info.methods \
            or any(CHANGED_LATER.search(self.model.source(file)) for file in self.model.files_with("extra_kwargs"))
        unread = self.offers.unread
        if meta is not None and unread.has_outside_base(meta):   # class Meta(library.BaseMeta)
            return True
        return computed and unread.is_written_twice(name) or unread.may_be_url(name)

    def _check_serializer_meta(self, info, names, file):
        """read_only_fields and extra_kwargs of a name that is no field do nothing: the field meant stays writable."""
        meta = self.django.meta_class(info)
        if meta is None or names is None or self.model.subclasses(info) or self._lends_meta(info, [info]):
            return
        for option in ("read_only_fields", "extra_kwargs"):
            attribute = meta.own_attributes.get(option)
            if attribute is None or attribute.value is None or attribute.computed:
                continue
            read = self.texts.keys if option == "extra_kwargs" else self.texts.elements
            for text, node, where in read(attribute.value, file):
                if where == file and text not in names and self._means_another(info, text, names):
                    yield Hit(sub_rule="serializer-meta", file=file, line=node.lineno, name=text, target=option,
                              answer=Answer(state=MISSING, part=text, owner=info.short_name, kind="field", known=names))

    def _means_another(self, info, text, names):
        """The name is written nearly like a field, or a declared field is its key: that field stays writable. Others are left alone,
        the option costs nothing; a field like order_id that nobody declares is read-only by itself."""
        found = self.django.serializer(info)
        fields = found.fields if found is not None and isinstance(found.fields, dict) else {}
        writable = {name for name, field in fields.items() if field.declared and field.read_only is not True}
        if text + "_id" in writable or text.endswith("_id") and text[:-3] in writable:
            return True
        cls = self.model.class_info(found.model) if found is not None and found.model is not None else None
        near = Answer(state=MISSING, part=text, known=names).close_to()
        return near is not None and near != text + "_id" and (cls is None or self.offers.attribute(cls, text).state == MISSING)

    def _check_source(self, cls, name, field, file):
        """A declared field without an attribute of that name behind it: silently left out when read-only."""
        if last_part(field.class_name) in SOURCE_FIELDS_WITHOUT_ATTRIBUTE or field.write_only is not False:
            return
        if field.class_name and self.model.class_info(field.class_name) is None and not field.class_name.startswith("rest_framework."):
            return   # a field of another library may compute its value from the whole row
        source = keyword_value(field.node, "source")
        if source is None and field.read_only is not True or source is not None and not isinstance(constant_value(source), str):
            return
        own = self.model.class_info(field.class_name)
        if own is not None and {"get_attribute", "to_representation", "bind", "__init__"}.intersection(
                method for item in own.mro if not isinstance(item, ExternalClass) and self.django.serializer(item) is None
                for method in item.own_methods):
            return
        if keyword_value(field.node, "default") is not None and source is None or source is None and self._is_put_in_later(cls, name):
            return
        path = constant_value(source) if source is not None else name
        if path == "*" or "__" in path and self.offers.unread.is_written_twice(path):   # a key of values("city__name")
            return
        answer = self.attribute_path(cls, path)
        if answer.state == MISSING:
            yield Hit(sub_rule="serializer-field", file=file, line=(source or field.node).lineno, name=path, answer=answer, target=name)

    def attribute_path(self, cls, path):
        """Answer for «customer.city.name» read from an object of the class."""
        current = cls
        for part in path.split("."):
            if current is None:
                return Answer(state="open")
            answer = self.offers.attribute(current, part)
            if answer.state != HAS:
                return answer
            found = self.model.types.member_type(self.model.types.instance_of(current, "field"), part)
            current = self.model.class_info(found.definition) if found is not None and found.kind == "instance" and found.definition is not None \
                else None
        return answer

    # ---------- forms and hooks ----------
    def field_of_hook(self, info, method):
        """clean_phone of a form with the field phone_number: phone_number. None when no field looks like it or the fields are not known."""
        prefix = next((word for base, word in HOOKS.items() if method.startswith(word) and self.model.is_subclass(info, base)), "")
        names = (self.form_fields(info) if prefix == "clean_" else self.serializer_fields(info)) if prefix else None
        return self.meant_field(method[len(prefix):], names, prefix, info) if names else None

    def serializer_fields(self, info):
        """Names of the fields of a serializer; None when they are not known."""
        found = self.django.serializer(info)
        if found is None:
            return None
        names = found.fields
        if any(self._adds_fields(method) for item in info.mro if not isinstance(item, ExternalClass) for method in item.own_methods.values()):
            return None
        made = {name for item in info.mro if not isinstance(item, ExternalClass) for name, attribute in item.own_attributes.items() if isinstance(attribute.value, ast.Call)}
        return set(names) | made if names is not None else None   # reviewers = _reviewers(): a function builds the field

    def form_fields(self, info):
        """Names of the fields of a form; None when they are not known. A form of thirty children is asked for by each of them."""
        self.texts.budget.check()
        if info not in self._fields_of_forms:
            with self.texts.budget.apart():
                self._fields_of_forms[info] = self._read_form_fields(info)
        return self._fields_of_forms[info]

    def _read_form_fields(self, info):
        names, options = set(), {}
        for item in info.mro:
            if isinstance(item, ExternalClass):
                # a form of django.contrib (UserCreationForm) or of another package has fields of its own
                if not item.known or item.name.startswith("django.contrib.") or not item.name.startswith(("django.", "builtins.", "typing.")):
                    return None
                names.update(item.members)
                continue
            if item.name in self.offers.named_by_text or any(base is None for base in item.bases):
                return None
            if item.metaclass is not None and not item.metaclass.startswith("django.forms."):
                return None
            for name, attribute in item.own_attributes.items():
                if not attribute.in_init:
                    names.add(name)
            meta = self.django.meta_class(item)
            for option, attribute in (meta.attributes if meta is not None else {}).items():
                options.setdefault(option, attribute)
            for method in item.own_methods.values():
                if self._adds_fields(method):
                    return None
        if self.model.is_subclass(info, "django.forms.BaseModelForm"):
            row = self.django.model_named(options["model"].value, options["model"].file) if "model" in options else None
            if row is None or row.unknown_base or "fields" not in options and "exclude" not in options:
                return None
            if "fields" in options and self.django.constant(options["fields"].value, options["fields"].file) != "__all__":
                texts = self.django.texts(options["fields"].value, options["fields"].file)
                if texts is None:
                    return None
                names.update(texts)
            elif is_child_of_library_model(row.cls, abstract=True):   # fields = "__all__" of a child of auth.AbstractUser or auth.Permission
                return None
            else:
                names.update(row.fields)
            if self._gets_other_fields(info):
                names.update(row.fields)
        return names

    def _adds_fields(self, method):
        """The method gives the form more fields, itself or through a function of the project: add_captcha(self)."""
        if method not in self._adders:
            self._adders[method] = self._writes_fields(method) or any(
                self._writes_fields(target) for node in ast.walk(method.node) if isinstance(node, ast.Call)
                and any(dotted_text(given) in ("self", "self.fields") for given in node.args + [word.value for word in node.keywords])
                for target in self.model.resolve_call(node, method.file) if target.node is not None and target.file)
        return self._adders[method]

    def _writes_fields(self, function):
        if function not in self._writers:
            self._writers[function] = adds_fields(function.node)
        return self._writers[function]

    def _gets_other_fields(self, info):
        """form = OrderForm of an admin class, modelform_factory(Order, OrderForm): the fields come from there."""
        if self._made_forms is None:
            self._made_forms = {name for file in self.model.files for pattern in (FORM_OF_ANOTHER, FORM_OF_FACTORY)
                                for name in pattern.findall(self.model.source(file))}
        return any(item.short_name in self._made_forms for item in [info] + self.model.subclasses(info))

    def _check_form(self, info, file):
        names = self.form_fields(info)
        yield from self._check_hooks(info, "clean_", names, file)
        yield from self._check_cleaned(info, names, file)
        meta = self.django.meta_class(info)
        if names is None or meta is None:
            return
        names = self._fields_of_users(info)
        if names is None:
            return
        for option in FORM_OPTIONS:
            attribute = meta.own_attributes.get(option)
            if attribute is None or not isinstance(attribute.value, ast.Dict):
                continue
            for key in attribute.value.keys:
                text = constant_value(key)
                if isinstance(text, str) and text not in names and (text, option) != ("__all__", "error_messages"):   # NON_FIELD_ERRORS
                    yield Hit(sub_rule="form-option", file=file, line=key.lineno, name=text, target=option,
                              answer=Answer(state=MISSING, part=text, owner=info.short_name, kind="form field", known=names))

    def _fields_of_users(self, info):
        """Fields of all forms that read the options of this Meta: a mixin without a model writes labels for the forms below it. None: not known."""
        own = self.django.meta_class(info)
        metas = {item: self.django.meta_class(item) for item in self.model.subclasses(info)}
        family = [info] + [item for item, meta in metas.items() if meta is None or own in meta.mro]
        reads = [item for item in family if self.model.is_subclass(item, "django.forms.BaseModelForm")]
        fields = [self.form_fields(item) for item in family]
        return set().union(*fields) if reads and None not in fields and not self._lends_meta(info, [info, *metas]) else None

    def _lends_meta(self, info, family):
        """OrderForm.Meta is used by another class than its children: class Meta(OrderForm.Meta), labels = OrderForm.Meta.labels."""
        for file in self.model.files_with(info.short_name):
            summary = self.model.project.summary(file)
            names = "|".join([info.short_name, *summary["r"].get(info.short_name, ())])
            used = len(re.findall(r"\b(?:{})\.Meta\b".format(names), self.model.source(file)))
            own = [entry[1] for qualname, entry in summary["c"].items() if "." in qualname
                   and self.model.class_by_name(file, qualname.rpartition(".")[0]) in family]
            if used > sum(text is not None and re.search(r"(^|\.)(?:{})\.Meta$".format(names), text) is not None for bases in own for text in bases):
                return True
        return False

    def _inline_keys(self, info):
        """An inline formset gives every form the foreign key to the parent row."""
        if self._has_inlines is None:
            self._has_inlines = any(re.search(r"\binlineformset_factory|InlineFormSet\b", self.model.source(file)) for file in self.model.files)
        meta = self.django.meta_class(info)
        attribute = meta.attributes.get("model") if meta is not None and self._has_inlines else None
        row = self.django.model_named(attribute.value, attribute.file) if attribute is not None else None
        return {name for name, relation in row.relations.items() if relation.forward} if row is not None else set()

    def _check_cleaned(self, info, names, file):
        """self.cleaned_data["emial"], self.fields["emial"] in a method of the form."""
        family = [self.form_fields(item) for item in [info] + self.model.subclasses(info)]
        if names is None or None in family:
            return
        names = set().union(*family) | FORMSET_FIELDS | self._inline_keys(info)
        if any(CHANGES_CLEANED.search(ast.unparse(method.node)) for method in info.methods.values()) or "clean" in info.methods and any(
                isinstance(node, ast.Return) and isinstance(node.value, (ast.Dict, ast.DictComp, ast.BinOp)) or isinstance(node, ast.Return)
                and isinstance(node.value, ast.Call) and dotted_text(node.value.func) == "dict" for node in ast.walk(info.methods["clean"].node)):
            return   # clean() gives other data than the fields
        stored = {constant_value(node.slice) for item in info.mro if not isinstance(item, ExternalClass) for method in item.own_methods.values() for node in ast.walk(method.node)
                  if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store)}
        for method in info.own_methods.values():
            if method.name.startswith("clean_") and method.name[len("clean_"):] not in names:
                continue   # nothing calls it, hook-name says so
            for node in ast.walk(method.node):
                text = place = None
                if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
                    text, place = constant_value(node.slice), node.value
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("get", "pop") and node.args:
                    text, place = constant_value(node.args[0]), node.func.value
                if isinstance(text, str) and dotted_text(place) in ("self.cleaned_data", "self.fields") and text not in names | stored:
                    yield Hit(sub_rule="form-key", file=file, line=node.lineno, name=text, target=dotted_text(place),
                              answer=Answer(state=MISSING, part=text, owner=info.short_name, kind="field", known=names))

    def _check_hooks(self, info, prefix, names, file):
        """def clean_emial(self): no field has this name, nothing calls the method."""
        if names is None:
            return
        names = names | (self._inline_keys(info) if prefix == "clean_" else set())
        for item in self.model.subclasses(info):   # a mixin whose child has the field
            more = self.form_fields(item) if prefix == "clean_" else self.serializer_fields(item)
            if more is None:
                return
            names = names | more
        for name, method in info.own_methods.items():
            field = name[len(prefix):]
            if not name.startswith(prefix) or not field or field in names or method.is_static or method.decorators:
                continue
            if any(name in other.own_methods if not isinstance(other, ExternalClass) else name in other.members for other in info.mro[1:]):
                continue
            if self.model.calls_named(name) or self._named_as_text(name):
                continue
            answer = Answer(state=MISSING, part=field, owner=info.short_name, kind="field", known=names)
            meant = self.meant_field(field, names, prefix, info)
            if meant is not None:   # without a field it could be meant for, the method is only left over
                yield Hit(sub_rule="hook-name", file=file, line=method.line, name=name, target=prefix, answer=answer,
                          message="`{}` is never called: {} has no field `{}`, the field is `{}`".format(name, info.short_name, field, meant))

    @staticmethod
    def meant_field(name, names, prefix, info):
        """clean_phone and a field phone_number, validate_line_item and a field item, clean_emial and a field email; a field with a hook of its own is not it."""
        free = sorted(item for item in names if isinstance(item, str) and prefix + item not in info.methods)
        words = name.split("_")
        for item in free:
            parts = item.split("_")
            shorter, longer = sorted((words, parts), key=len)
            if any(longer[index:index + len(shorter)] == shorter for index in range(len(longer) - len(shorter) + 1)):
                return item
        return next(iter(difflib.get_close_matches(name, free, n=1, cutoff=0.8)), None)

    def _named_as_text(self, name):
        """The method is used without a call: validators=[self.validate_x], getattr(self, "clean_x")."""
        return any(name in self.model.source(file) and self.model.source(file).count(name) > self.model.source(file).count("def " + name)
                   for file in self.model.files)


def adds_fields(node):
    """self.fields["name"] = ..., self.fields.update(...): the form gets fields that its body does not show."""
    for item in ast.walk(node):
        if isinstance(item, ast.Subscript) and isinstance(item.ctx, ast.Store) and last_part(dotted_text(item.value) or "") == "fields":
            return True
        if isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item.func.attr in ("update", "setdefault") \
                and last_part(dotted_text(item.func.value) or "") == "fields":
            return True
        if isinstance(item, ast.Assign) and any(last_part(dotted_text(target) or "") == "fields" for target in item.targets):
            return True
    return False
