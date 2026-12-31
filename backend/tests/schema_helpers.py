"""Shared helpers for tests that run the real migrations."""

import re
from pathlib import Path

from alembic.config import Config
from sqlalchemy import CheckConstraint, create_engine, inspect

from alembic import command
from app.core.database import Base

BACKEND = Path(__file__).resolve().parents[1]


def alembic_config(url: str) -> Config:
    # Built without alembic.ini, whose logging setup would apply to the whole test run.
    config = Config()
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return config


def _plain(rule: object) -> str:
    """MariaDB stores a rule with its own quotes, spaces and letter case."""
    return re.sub(r"[\s`\"()]", "", str(rule)).lower()


def assert_database_matches_models(url: str) -> None:
    """Tables, columns, types, NULL, indexes, keys and CHECK rules are the same.

    Server defaults are left out: the app always sends a value.
    """
    command.check(alembic_config(url))

    # Alembic does not compare CHECK rules.
    engine = create_engine(url)
    inspector = inspect(engine)
    for table in Base.metadata.sorted_tables:
        in_database = {
            rule["name"]: _plain(rule["sqltext"])
            for rule in inspector.get_check_constraints(table.name)
        }
        in_model = {
            rule.name: _plain(rule.sqltext)
            for rule in table.constraints
            if isinstance(rule, CheckConstraint)
        }
        assert in_database == in_model, table.name
    engine.dispose()


def describe_schema(url: str) -> dict:
    """Everything a migration can change, comparable before and after a round trip."""
    engine = create_engine(url)
    inspector = inspect(engine)
    schema = {
        table: {
            "columns": {
                column["name"]: (
                    repr(column["type"]),
                    column["nullable"],
                    column["default"],
                )
                for column in inspector.get_columns(table)
            },
            "indexes": {
                index["name"]: (
                    index["column_names"],
                    index["unique"],
                    {k: str(v) for k, v in index.get("dialect_options", {}).items()},
                )
                for index in inspector.get_indexes(table)
            },
            "rules": {
                rule["name"]: _plain(rule["sqltext"])
                for rule in inspector.get_check_constraints(table)
            },
        }
        for table in inspector.get_table_names()
    }
    engine.dispose()
    return schema
