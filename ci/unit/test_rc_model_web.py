"""Unit tests of model/web.py: routes of FastAPI, tables of SQLAlchemy and SQLModel."""
import ast
import tempfile
import unittest
from pathlib import Path

from load_modules import load

rc_model = load("src/raccode/model/api.py")

FILES = {
    "app/__init__.py": "",
    "app/deps.py": '''from typing import Annotated
from fastapi import Depends


def get_db():
    yield 1


def current_user(db=Depends(get_db)):
    return db


def allow(role):
    def check(user=Depends(current_user)):
        return user
    return check


class Paging:
    def __init__(self, page: int = 1):
        self.page = page


CurrentUser = Annotated[int, Depends(current_user)]
''',
    "app/orders.py": '''from typing import Annotated
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel
from .deps import CurrentUser, Paging, allow, get_db

PREFIX = "/orders"
router = APIRouter(prefix=PREFIX, dependencies=[Depends(allow("admin"))])


class OrderOut(BaseModel):
    id: int


@router.get("/{order_id}", response_model=OrderOut)
def read(order_id: int, user: CurrentUser, db=Depends(get_db)):
    pass


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[Depends(get_db)])
async def create(paging: Annotated[Paging, Depends()]) -> OrderOut:
    pass


@router.api_route("/any", methods=["PUT", "PATCH"])
def many():
    pass


def added():
    pass


router.add_api_route("/added", added, methods=["DELETE"])


@router.on_event("startup")
def start():
    pass
''',
    "app/main.py": '''from fastapi import Depends, FastAPI
from .deps import current_user
from .orders import router as orders

app = FastAPI()
app.include_router(orders, prefix="/api", dependencies=[Depends(current_user)])


@app.get("/health")
def health():
    pass
''',
    "app/tables.py": '''from datetime import datetime
from typing import List, Optional
from sqlalchemy import Boolean, Column, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Stamped:
    created: Mapped[datetime] = mapped_column(index=True)

    @declared_attr
    def owner_id(cls):
        return Column(ForeignKey("people.id", ondelete="CASCADE"), nullable=False)


class Person(Base):
    __tablename__ = "people"
    id: Mapped[int] = mapped_column(primary_key=True)
    nick: Mapped[Optional[str]]
    orders: Mapped[List["Order"]] = relationship(back_populates="owner", cascade="all, delete-orphan")


class Order(Stamped, Base):
    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("number", "owner_id"), Index("ix", "title", unique=True, postgresql_where="x"))
    id = Column(Integer, primary_key=True)
    number = Column("no", String(30), unique=True, nullable=False)
    title = Column(String)
    closed = Column(Boolean, default=False, nullable=False)
    owner = relationship("Person", back_populates="orders")

    def shown(self):
        return probe(self.number), probe(self.title), probe(self.owner), probe(self.created)


class Abstract(Base):
    __abstract__ = True
    __tablename__ = "none"
''',
    "app/sm.py": '''from sqlmodel import Field, Relationship, SQLModel


class HeroBase(SQLModel):
    name: str = Field(index=True)
    age: int | None = None


class Team(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    heroes: list["Hero"] = Relationship(back_populates="team")


class Hero(HeroBase, table=True):
    id: int | None = Field(default=None, primary_key=True)
    team_id: int | None = Field(default=None, foreign_key="team.id")
    team: Team | None = Relationship(back_populates="heroes")
''',
}


class Web(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        for name, text in FILES.items():
            path = Path(folder.name, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        cls.model = rc_model.ProjectModel(folder.name, cache_dir=False)
        cls.web = cls.model.web

    def test_routes(self):
        found = {route.function.name: route for route in self.web.routes}
        self.assertEqual({name: (route.methods, route.full_path) for name, route in found.items()},
                         {"read": (["get"], "/api/orders/{order_id}"), "create": (["post"], "/api/orders"), "many": (["patch", "put"], "/api/orders/any"),
                          "added": (["delete"], "/api/orders/added"), "health": (["get"], "/health")})
        self.assertEqual([found["read"].response_model.name, found["create"].response_model.name, found["many"].response_model],
                         ["app.orders.OrderOut", "app.orders.OrderOut", None])

    def test_dependencies(self):
        found = {route.function.name: route for route in self.web.routes}
        self.assertEqual(found["read"].dependencies, ["app.deps.current_user", "app.deps.get_db"])
        self.assertEqual(found["create"].dependencies, ["app.deps.Paging", "app.deps.get_db"])
        self.assertEqual(found["read"].router_dependencies, ["app.deps.current_user", "app.deps.allow"])
        self.assertEqual(found["health"].router_dependencies, [])
        self.assertEqual(self.web.dependencies_of(self.model.function_info("app.deps.current_user")), [("db", "app.deps.get_db")])

    def test_columns(self):
        order = self.web.table("app.tables.Order")
        shown = {name: (item.type, item.nullable, item.unique, item.primary_key) for name, item in order.columns.items()}
        self.assertEqual(shown, {"created": ("datetime", False, False, False), "owner_id": (None, False, False, False),
                                 "id": ("Integer", False, False, True), "number": ("String", False, True, False),
                                 "title": ("String", True, False, False), "closed": ("Boolean", False, False, False)})
        self.assertEqual((order.columns["number"].db_name, order.columns["number"].length, order.columns["created"].index), ("no", 30, True))
        self.assertEqual((order.columns["owner_id"].foreign_key, order.columns["owner_id"].on_delete), ("people.id", "CASCADE"))
        self.assertTrue(self.web.table("app.tables.Person").columns["nick"].nullable)
        self.assertIsNone(self.web.table("app.tables.Abstract"))

    def test_relationships_and_unique_sets(self):
        person, order = self.web.table("app.tables.Person"), self.web.table("app.tables.Order")
        self.assertEqual([{name: item.target for name, item in table.relationship_info.items()} for table in (person, order)], [{"orders": "app.tables.Order"}, {"owner": "app.tables.Person"}])
        self.assertEqual((person.relationship_info["orders"].many, person.relationship_info["orders"].cascade), (True, "all, delete-orphan"))
        self.assertEqual(sorted(order.unique_sets), [("id",), ("number",), ("number", "owner_id")])   # the partial index does not count

    def test_sqlmodel(self):
        self.assertEqual(sorted(name for name in self.web.tables if name.startswith("app.sm.")), ["app.sm.Hero", "app.sm.Team"])
        hero = self.web.table("app.sm.Hero")
        self.assertEqual({name: item.nullable for name, item in hero.columns.items()}, {"name": False, "age": True, "id": False, "team_id": True})
        self.assertEqual((hero.columns["team_id"].foreign_key, hero.relationship_info["team"].target), ("team.id", "app.sm.Team"))

    def test_types_of_columns(self):
        found = [str(self.model.type_of(node.args[0], "app/tables.py")) for node in ast.walk(self.model.tree("app/tables.py"))
                 if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "probe"]
        self.assertEqual(found, ["builtins.str", "builtins.str | None", "None", "datetime.datetime"])


if __name__ == "__main__":
    unittest.main()
