import sqlite3

import pytest

from dba_agent.llm.structured import OutputError
from dba_agent.model.schema import DatabaseDesign
from dba_agent.render.sql import SeedData, render_schema, render_seed, verify_sqlite
from dba_agent.schemas import DBMS


@pytest.fixture
def parent_child():
    design = DatabaseDesign.model_validate({
        "normalization": [], "assumptions": [], "ambiguities": [],
        "tables": [
            {
                "name": "order", "description": "Order line", "primary_key": ["id"],
                "columns": [
                    {"name": "id", "type": "integer", "nullable": False},
                    {"name": "parent_id", "type": "bigint"},
                    {"name": "quantity", "type": "integer", "nullable": False},
                ],
                "checks": [{"name": "positive_quantity", "expression": "quantity > 0"}],
                "foreign_keys": [{"columns": ["parent_id"], "ref_table": "customer",
                                  "ref_columns": ["id"]}],
                "indexes": [{"columns": ["parent_id"]}],
            },
            {
                "name": "customer", "description": "Customer", "primary_key": ["id"],
                "columns": [
                    {"name": "id", "type": "bigint", "auto_increment": True, "nullable": False},
                    {"name": "name", "type": "string", "length": 80, "unique": True},
                    {"name": "status", "type": "string", "length": 16,
                     "allowed_values": ["new", "returning"], "default": "'new'"},
                ],
            },
        ],
    })
    seed = SeedData(tables={
        "order": [{"id": 1, "parent_id": 7, "quantity": 2}, {"id": 2, "quantity": 1}],
        "customer": [{"id": 7, "name": "O'Neil 10% فارسی", "status": "returning"}],
    })
    return design, seed


@pytest.mark.parametrize("dbms", list(DBMS))
def test_scripts_use_dialect_quoting_and_insert_parents_first(parent_child, dbms):
    design, seed = parent_child
    schema = render_schema(design, dbms)
    script = render_seed(design, dbms, seed)
    quoted = {DBMS.MYSQL: "`order`", DBMS.SQLSERVER: "[order]"}.get(dbms, '"order"')
    assert f"CREATE TABLE {quoted}" in schema
    assert script.index("INSERT INTO customer") < script.index(f"INSERT INTO {quoted}")
    assert "O''Neil 10% فارسی" in script
    assert "CREATE INDEX" in schema
    if dbms == DBMS.SQLSERVER:
        assert "SET IDENTITY_INSERT customer ON" in script
        assert "ON DELETE NO ACTION" in schema
    if dbms == DBMS.POSTGRESQL:
        assert "pg_get_serial_sequence" in script
    if dbms == DBMS.SQLITE:
        with sqlite3.connect(":memory:") as connection:
            connection.executescript(schema)
            connection.executescript(script)
            connection.execute("INSERT INTO customer (name) VALUES ('Another Name')")
            assert connection.execute("SELECT id, status FROM customer ORDER BY id").fetchall() == [
                (7, "returning"), (8, "new"),
            ]


def test_seed_errors_identify_foreign_key_and_sqlite_check(parent_child):
    design, seed = parent_child
    seed.tables["order"][0]["parent_id"] = 99
    with pytest.raises(OutputError, match="foreign key.*99"):
        render_seed(design, DBMS.SQLITE, seed)
    seed.tables["order"][0].update(parent_id=7, quantity=0)
    script = render_seed(design, DBMS.SQLITE, seed)
    with pytest.raises(OutputError, match="positive_quantity"):
        verify_sqlite(render_schema(design, DBMS.SQLITE), script)
