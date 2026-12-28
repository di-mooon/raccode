"""The type of object.name: attributes, properties, methods, fields, members of enums and querysets.

Part of the type engine (model/types.py)."""
import ast

from raccode.model import library
from raccode.model.base import (
    NUMBERS, QUERYSET, AttributeInfo, Definition, ExternalClass, TypeInfo, builtin, dotted_text, last_part, merge,
)

# value types a class body may hold that reach an instance unchanged: not a descriptor, not a field a metaclass takes away
PLAIN_MODULES = {"builtins", "datetime", "decimal", "uuid", "re", "logging", "collections", "pathlib", "fractions"}
FIELD_CLASSES = ("django.db.models.Field", "django.forms.Field", "rest_framework.fields.Field", "sqlalchemy.orm.MapperProperty")


class MemberTypes:
    """Mixin of TypeEngine."""

    def _attribute(self, node, file, function):
        definition = self.model.resolve(node, file, function) if dotted_text(node) is not None else None
        value = self.type_of(node.value, file, function)
        if definition is not None and definition.owner is None and (value is None or value.kind != "class"):
            return self.definition_type(definition)
        return self.member_type(value, node.attr)

    def member_type(self, receiver, name):
        """Type of receiver.name; None when the receiver or the member is not known."""
        if receiver is None:
            return None
        if receiver.kind in ("module", "external"):
            return self.definition_type(self.model.member(receiver.definition, name)) if receiver.definition is not None else None
        if receiver.kind == "class":
            return self.attribute_of_class(receiver, name)
        if receiver.kind in ("queryset", "manager"):
            return self._queryset_member(receiver, name)
        if receiver.kind != "instance":
            return None
        if name == "__class__":
            return TypeInfo("class", receiver.name, source="field", definition=receiver.definition)
        info = self._class_of(receiver)
        if info is None:
            return self._library_member(receiver, receiver.name, name)
        if receiver.params:
            return self._project_member(receiver, info, name)
        key = (info.key, name, receiver.source if name == "@" else None)
        if key not in self._attributes:
            found = self.settled(key, self._attributes, self._project_member, receiver, info, name)
        else:
            found = self._attributes[key]
        if found is not None and found.kind == "function" and found.receiver is not None:
            return found.replace(receiver=receiver)
        return found

    def _class_of(self, found):
        return self.model.class_info(found.definition) if found.definition is not None else None

    @staticmethod
    def _library_function(owner, name, receiver):
        definition = Definition(kind="function", name="{}.{}".format(owner, name), external=owner.split(".")[0])
        return TypeInfo("function", definition.name, source="field", definition=definition, receiver=receiver)

    def _library_member(self, receiver, class_name, name):
        owner, text = library.member_returns(library.canonical(class_name), name)
        if text is None and not (owner and name in ("get_object", "get_queryset")):   # these two: DjangoFacts.library_call()
            return None
        if text is None or text.startswith(("()", "await ")):
            return self._library_function(owner, name, receiver)
        return self.from_text(text, receiver, "field")

    def _project_member(self, receiver, info, name):
        known = self.model.django.member_type(receiver, info, name)
        if known is not None:
            return known if known is not False else None
        if "__getattribute__" in info.methods:   # the class gives any name any object
            return None
        owner, member = info.find(name)
        if name == "value" and isinstance(owner, ExternalClass) and self.model.is_subclass(info, "enum.Enum"):
            return self._enum_value(info)
        if owner is None:
            return None
        if isinstance(owner, ExternalClass):
            return self._library_member(receiver, owner.name, name)
        if isinstance(member, AttributeInfo):
            if not member.in_init and self.model.is_subclass(info, "enum.Enum"):   # self.OPEN in a method of the enum
                return self._class_attribute(info, owner, member, name)
            column = self.model.web.member_type(info, name) if member.annotation is None and isinstance(member.value, ast.Call) else None
            if column is not None:   # title = Column(String): a loaded object holds a text
                return self.from_text(column[0] + ("?" if column[1] else ""), None, "field")
            return self._attribute_value(info, member)
        if hasattr(member, "bases"):   # a nested class
            return self.class_type(member)
        if member.is_property:
            found = self.overridden_result(member, info, receiver)
            return found.replace(source="return") if found is not None else None
        definition = self.model.member_definition(owner, member, name)
        return TypeInfo("function", definition.name, source="field", definition=definition, receiver=receiver)

    def _enum_value(self, info):
        """Type of .value of the members of an enum: Color.RED.value, status.value."""
        if any(not isinstance(item, ExternalClass) and "__new__" in item.own_methods for item in info.mro):
            return None   # it may set _value_ to anything
        values, makes = [], info.methods.get("_generate_next_value_")
        for attribute in info.attributes.values():
            value = attribute.value
            if attribute.in_init or value is None or attribute.name.startswith("_"):
                continue
            if isinstance(value, ast.Tuple) and value.elts and self.model.is_subclass(info, "django.db.models.Choices"):
                value = value.elts[0]   # NEW = "new", "New order": the value and its label
            called = self.model.resolve(value.func, info.file) if isinstance(value, ast.Call) else None
            if called is not None and called.name == "enum.auto" and makes is not None:
                values.append(self.return_type(makes))
            elif called is not None and called.name == "enum.auto":
                values.append(builtin("str" if self.model.is_subclass(info, "builtins.str") else "int"))
            else:
                values.append(self.type_of(value, info.file))
        return merge(values)

    def _attribute_value(self, info, attribute):
        """Type of an attribute: declared, or the same in every assignment of the class, its bases and its subclasses."""
        if attribute.annotation is not None:
            return self._declared(attribute)
        family = [item for item in info.mro if not isinstance(item, ExternalClass)] + self.model.subclasses(info)
        found, changes = [], []
        for item in family:
            if attribute.name in item.own_methods:
                return None
            own = item.own_attributes.get(attribute.name)
            if own is None:
                continue
            if own.annotation is not None:
                return self._declared(own)
            for value, function, statement in own.assignments:
                if isinstance(statement, ast.AugAssign):
                    changes.append((statement, item.file))
                    continue
                kind = self.type_of(value, item.file) if value is not None else None
                if kind is None or function is None and not self._plain_class_value(kind):
                    return None
                found.append(kind.replace(source="field"))
        for receiver, value, statement, file in self.model.stores_of(attribute.name):   # order.total = None in another place
            owner = self.type_of(receiver, file)
            if owner is None or owner.definition is None or self._class_of(owner) not in family:
                continue
            if isinstance(statement, ast.AugAssign):
                changes.append((statement, file))
                continue
            kind = self.type_of(value, file) if value is not None else None
            if kind is None:
                return None
            found.append(kind.replace(source="field"))
        result = merge(found)
        for statement, file in changes if result is not None else ():
            if not self._keeps_type(result, statement, file):
                return None
        if result is None or result.kind in ("none", "function"):
            return None   # only None is assigned here: the real value comes from outside
        if result.kind == "instance" and result.name in ("builtins.list", "builtins.dict", "builtins.set"):
            return result.replace(params=(None,) * len(result.params))   # any method may fill it
        return result

    def _keeps_type(self, before, statement, file):
        """x += y gives an object of the class x had."""
        if before.name in ("builtins.list", "builtins.set", "builtins.dict"):
            return True
        value = self.type_of(statement.value, file)
        if value is None or value.kind != "instance":
            return False
        if before.name in NUMBERS and value.name in NUMBERS:
            made = self._number(type(statement.op).__name__, {before.name, value.name})
            return made is not None and made.name == before.name
        return before.same_class(value) and before.name in ("builtins.str", "decimal.Decimal", "builtins.bytes")

    def _declared(self, attribute):
        found = self.annotation_type(attribute.annotation, attribute.file)
        return found.replace(source="field") if found is not None else None

    def _plain_class_value(self, found):
        """A value of a class body is what an instance reads: no descriptor and no field that a metaclass takes away."""
        if found.kind in ("none", "class", "module"):
            return True
        if found.kind != "instance":
            return False
        info = self._class_of(found)
        if info is None:
            return found.name.split(".")[0] in PLAIN_MODULES
        return not info.unknown_base and info.find("__get__")[0] is None and not any(
            self.model.is_subclass(info, name) for name in FIELD_CLASSES)

    # ---------- Class.name ----------
    def attribute_of_class(self, class_type, name):
        info = self._class_of(class_type)
        if info is None:
            definition = class_type.definition
            found = self.definition_type(self.model.member(definition, name)) if definition is not None else None
            # datetime.now() gives an object of the class it is called on
            return found.replace(receiver=class_type) if found is not None and found.kind == "function" else found
        known = self.model.django.class_member_type(info, name)
        if known is not None:
            return known if known is not False else None
        owner, member = info.find(name)
        if owner is None:
            return None
        if isinstance(owner, ExternalClass):
            text = library.member_returns(owner.name, name)[1]
            made = text is not None and text.startswith(("()", "await ")) or self.model.is_subclass(info, "factory.Factory")
            if made:
                return self._library_function(owner.name, name, class_type)
            found = self.definition_type(self.model.member_definition(owner, member, name))
            return found if found is not None and found.kind == "class" else None   # Order.DoesNotExist
        if isinstance(member, AttributeInfo):
            return self._class_attribute(info, owner, member, name)
        if hasattr(member, "bases"):
            return self.class_type(member)
        if member.is_property:
            return None
        definition = self.model.member_definition(owner, member, name)
        return TypeInfo("function", definition.name, source="field", definition=definition, receiver=class_type)

    def _class_attribute(self, info, owner, member, name):
        if member.in_init:
            return None
        if self.model.is_subclass(info, "enum.Enum"):
            return self.instance_of(owner, "literal") if not name.startswith("_") else None
        if member.annotation is not None:   # a declared field of these classes is not readable on the class itself
            taken = any(self.model.may_be_subclass(info, base) for base in ("pydantic.BaseModel", "sqlalchemy.orm.DeclarativeBase"))
            return None if taken else self._declared(member)
        if len(member.assignments) != 1:
            return None
        found = self.type_of(member.value, owner.file)
        return found.replace(source="field") if found is not None and self._plain_class_value(found) else None

    # ---------- querysets and managers ----------
    def _queryset_member(self, receiver, name):
        if name == "model":
            row = receiver.params[0] if receiver.params else None
            return TypeInfo("class", row.name, source="field", definition=row.definition) if row is not None else None
        info = self._class_of(receiver)
        if info is not None:
            owner, _member = info.find(name)
            if owner is not None and not isinstance(owner, ExternalClass):
                return self._project_member(receiver, info, name)
            if info.unknown_base and owner is None:
                return None
        return self._library_function(QUERYSET, name, receiver)

    @staticmethod
    def is_queryset_function(called):
        definition = called.definition
        return bool(definition is not None and definition.external and called.receiver is not None
                    and called.receiver.kind in ("queryset", "manager") and definition.name.rsplit(".", 1)[0] == QUERYSET
                    and last_part(definition.name))
