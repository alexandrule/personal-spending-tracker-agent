import importlib.util
from pathlib import Path

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect

import app.models  # noqa: F401
from app.db import Base

MIGRATION = Path(__file__).parents[2] / "alembic/versions/20261230_0005_add_pfa_tables.py"
PFA_TABLES = {
    "pfa_users",
    "pfa_records",
    "pfa_documents",
    "pfa_payments",
    "pfa_telegram_updates",
}


def _load_migration():
    spec = importlib.util.spec_from_file_location("pfa_migration", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _only_pfa(obj, name, type_, reflected, compare_to) -> bool:
    table = name if type_ == "table" else obj.table.name
    return table.startswith("pfa_")


def test_migration_builds_exactly_the_pfa_tables_the_models_describe(tmp_path: Path) -> None:
    migration = _load_migration()
    assert migration.down_revision == "20260506_0004"
    engine = create_engine(f"sqlite:///{tmp_path / 'migration.db'}")
    with engine.begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        assert set(inspect(connection).get_table_names()) == PFA_TABLES
        context = MigrationContext.configure(connection, opts={"include_object": _only_pfa})
        assert compare_metadata(context, Base.metadata) == []
        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()
        assert inspect(connection).get_table_names() == []
    assert {t for t in Base.metadata.tables if t.startswith("pfa_")} == PFA_TABLES
