"""The parts of the schema that only exist on MariaDB, each in a database of its own."""

import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from alembic import command
from app.features.products import service
from app.features.products.schemas import ProductCreate, ProductFilters
from tests.schema_helpers import (
    alembic_config,
    assert_database_matches_models,
    describe_schema,
)

pytestmark = pytest.mark.integration

BEFORE_CLEANUP = "f4a5b6c7d8e9"
CLEANUP = "a5b6c7d8e9f0"


@pytest.fixture
def url():
    configured = os.getenv("TEST_DATABASE_URL")
    if not configured:
        pytest.skip("TEST_DATABASE_URL MariaDB is required")
    source = make_url(configured)
    name = f"schema_{uuid4().hex}"
    server = create_engine(source.set(database=None), isolation_level="AUTOCOMMIT")
    with server.connect() as connection:
        connection.execute(text(f"CREATE DATABASE `{name}`"))
    yield source.set(database=name).render_as_string(hide_password=False)
    with server.connect() as connection:
        connection.execute(text(f"DROP DATABASE `{name}`"))
    server.dispose()


def test_migrations_build_the_schema_the_models_describe(url):
    command.upgrade(alembic_config(url), "head")
    assert_database_matches_models(url)


def test_cleanup_can_be_undone(url):
    command.upgrade(alembic_config(url), BEFORE_CLEANUP)
    before = describe_schema(url)

    command.upgrade(alembic_config(url), CLEANUP)
    assert describe_schema(url) != before

    command.downgrade(alembic_config(url), BEFORE_CLEANUP)
    assert describe_schema(url) == before


def test_colours_that_differ_only_by_accent_are_two_colours(url):
    command.upgrade(alembic_config(url), CLEANUP)
    engine = create_engine(url)
    with Session(engine) as db:
        both = service.create_product(
            db,
            ProductCreate(
                name="Hai màu",
                price=100000,
                is_active=True,
                variants=[
                    {"size": "M", "color_name": "Đỏ", "stock_quantity": 1},
                    {"size": "M", "color_name": "Đô", "stock_quantity": 1},
                ],
            ),
        ).id
        service.create_product(
            db,
            ProductCreate(
                name="Chỉ màu đỏ",
                price=100000,
                is_active=True,
                variants=[{"size": "M", "color_name": "Đỏ", "stock_quantity": 1}],
            ),
        )

        found = service.list_products(db, ProductFilters(color=["Đô"]))
        assert [product.id for product in found.items] == [both]
        # Letter case still does not matter.
        assert service.list_products(db, ProductFilters(color=["đỏ"])).total == 2

    # The previous schema cannot hold both colours in one size.
    with pytest.raises(RuntimeError, match="color_name.*no data was changed"):
        command.downgrade(alembic_config(url), BEFORE_CLEANUP)
    engine.dispose()
    # The refused downgrade left the schema whole, so the newer migrations still fit.
    command.upgrade(alembic_config(url), "head")
    assert_database_matches_models(url)


def test_filter_shows_the_most_used_code_of_each_color(url):
    command.upgrade(alembic_config(url), "head")
    engine = create_engine(url)
    with Session(engine) as db:
        # The rarer code comes first or last, and is the higher or the lower one,
        # so no row order can give every right answer by luck.
        for name, code, sizes in (
            ("Black", "#1C1C1C", ["S", "M"]),
            ("Black", "#000000", ["S"]),
            ("black", "#000000", ["S", "M"]),
            ("Navy", "#000080", ["S"]),
            ("Navy", "#1E3A8A", ["S", "M"]),
            ("Moss", "#3D5229", ["S", "M"]),
            ("Moss", "#556B2F", ["S"]),
            ("Đỏ", "#DC2626", ["S"]),
            ("Đô", "#7F1D1D", ["S"]),
        ):
            service.create_product(
                db,
                ProductCreate(
                    name=f"{name} {code}",
                    price=100000,
                    is_active=True,
                    variants=[
                        {"size": size, "color_name": name, "color_hex": code}
                        for size in sizes
                    ],
                ),
            )
        colors = service.get_product_facets(db, use_cache=False).colors
    engine.dispose()

    assert {color.name.lower(): color.hex for color in colors} == {
        "black": "#000000",
        "navy": "#1E3A8A",
        "moss": "#3D5229",
        "đỏ": "#DC2626",
        "đô": "#7F1D1D",
    }
    assert len(colors) == 5
