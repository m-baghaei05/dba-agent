"""Compile DDL and turn validated sample rows into SQL for the selected dialect."""

import json
import re
import sqlite3
from collections import defaultdict
from datetime import date, datetime, time
from decimal import Decimal
from graphlib import CycleError, TopologicalSorter
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.exc import SQLAlchemyError
from pydantic import BaseModel, Field, JsonValue
from sqlalchemy.schema import AddConstraint, CreateIndex, CreateTable, sort_tables_and_constraints

from dba_agent.llm.structured import OutputError
from dba_agent.model.schema import Column, DesignModel, LogicalType
from dba_agent.render.design import DIALECTS, sqlalchemy_type
from dba_agent.schemas import DBMS


class SeedData(BaseModel):
    tables: dict[str, list[dict[str, JsonValue]]] = Field(
        description="Table name to a nonempty list of sample rows keyed by column name."
    )


INTEGER_TYPES = {
    LogicalType.SMALLINT: (-32768, 32767),
    LogicalType.INTEGER: (-2147483648, 2147483647),
    LogicalType.BIGINT: (-9223372036854775808, 9223372036854775807),
}
TEMPORAL_TYPES = {LogicalType.DATE: date, LogicalType.TIME: time, LogicalType.DATETIME: datetime}
DEFAULT_LITERAL = re.compile(r"(?:[+-]?\d+(?:\.\d+)?|NULL|TRUE|FALSE|CURRENT_TIMESTAMP|'(?:[^']|'')*')",
                             re.IGNORECASE)
CHECK_TOKEN = re.compile(r"""'(?:[^']|'')*'|"(?:[^"]|"")*"|`[^`]*`|\[[^\]]*\]|[()]|--|/\*|[;'"\x60]""")


def _value(column: Column, value: JsonValue, dbms: DBMS):
    kind = column.type
    if kind in INTEGER_TYPES:
        low, high = INTEGER_TYPES[kind]
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"{kind.value} out of range or not an integer")
    elif kind == LogicalType.DECIMAL:
        if type(value) not in (int, float, str):
            raise ValueError("expected a decimal number or exact decimal string")
        value = Decimal(str(value))
        if (not value.is_finite() or value.as_tuple().exponent < -column.scale
                or value.copy_abs() >= Decimal(10) ** (column.precision - column.scale)):
            raise ValueError("decimal exceeds the declared precision or scale")
    elif kind == LogicalType.BOOLEAN:
        if type(value) is not bool:
            raise ValueError("expected a JSON boolean")
    elif kind == LogicalType.JSON:
        value = json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)
    else:
        if not isinstance(value, str) or "\x00" in value:
            raise ValueError("expected a string without NUL characters")
        if kind == LogicalType.STRING and len(value) > column.length:
            raise ValueError(f"exceeds length {column.length}")
        if kind in TEMPORAL_TYPES:
            value = TEMPORAL_TYPES[kind].fromisoformat(value)
            if getattr(value, "tzinfo", None) is not None:
                raise ValueError("expected a date or time without an offset")
        if kind == LogicalType.UUID:
            value = UUID(value)
        if kind == LogicalType.BINARY:
            if not re.fullmatch(r"(?:[0-9a-fA-F]{2})*", value):
                raise ValueError("expected a hex string with two digits per byte")
            value = bytes.fromhex(value)
    return value


def _literal(column: Column, value, dbms: DBMS) -> str:
    if value is None:
        return "NULL"
    if column.type == LogicalType.BINARY:
        hex_value = value.hex()
        if dbms == DBMS.POSTGRESQL:
            return f"decode('{hex_value}', 'hex')"
        if dbms == DBMS.SQLSERVER:
            return f"0x{hex_value}"
        return f"X'{hex_value}'"
    sql_type = sa.UnicodeText() if column.type == LogicalType.JSON else sqlalchemy_type(column, dbms)
    sql = str(sa.literal(value, type_=sql_type).compile(
        dialect=DIALECTS[dbms], compile_kwargs={"literal_binds": True}
    ))
    return f"CAST({sql} AS JSON)" if column.type == LogicalType.JSON and dbms == DBMS.POSTGRESQL else sql


def _allowed(column: Column, dbms: DBMS) -> list:
    values = column.allowed_values
    if column.type in (*INTEGER_TYPES, LogicalType.BOOLEAN, LogicalType.JSON):
        values = [json.loads(value) for value in values]
    return [_value(column, value, dbms) for value in values]


def _default(column: Column, dbms: DBMS):
    default = column.default
    if default is None:
        return None
    default = default.strip()
    if not DEFAULT_LITERAL.fullmatch(default):
        raise ValueError(f"{column.name}: unsupported default {default!r}")
    if default.startswith("'"):
        value = default[1:-1].replace("''", "'")
        string_type = sa.UnicodeText() if dbms == DBMS.SQLSERVER else sa.String()
        default = str(sa.literal(value, type_=string_type).compile(
            dialect=DIALECTS[dbms], compile_kwargs={"literal_binds": True}
        ))
    if default.upper() in ("TRUE", "FALSE") and dbms == DBMS.SQLSERVER:
        default = "1" if default.upper() == "TRUE" else "0"
    return sa.literal_column(default)


def _check_expression(name: str, expression: str) -> str:
    depth = 0
    for token in CHECK_TOKEN.findall(expression):
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
        if depth < 0 or token in {";", "--", "/*", "'", '"', chr(96)}:
            raise ValueError(f"{name}: expected one SQL check expression")
    if depth or not expression.strip():
        raise ValueError(f"{name}: expected one SQL check expression")
    return expression


def render_schema(design: DesignModel, dbms: DBMS) -> str:
    metadata = sa.MetaData(naming_convention={"ix": "ix_%(table_name)s_%(column_0N_name)s"})
    dialect = DIALECTS[dbms]
    quote = dialect.identifier_preparer.quote
    for model in design.tables:
        table = sa.Table(model.name, metadata)
        for column in model.columns:
            table.append_column(sa.Column(
                column.name, sqlalchemy_type(column, dbms), nullable=column.nullable, unique=column.unique,
                autoincrement=column.auto_increment, server_default=_default(column, dbms),
            ))
            if column.allowed_values:
                literals = ", ".join(_literal(column, value, dbms) for value in _allowed(column, dbms))
                table.append_constraint(sa.CheckConstraint(
                    sa.literal_column(f"{quote(column.name)} IN ({literals})")
                ))
        table.append_constraint(sa.PrimaryKeyConstraint(*model.primary_key))
        for key in model.foreign_keys:
            on_delete, on_update = key.on_delete, key.on_update
            if dbms == DBMS.SQLSERVER:
                on_delete = "NO ACTION" if on_delete == "RESTRICT" else on_delete
                on_update = "NO ACTION" if on_update == "RESTRICT" else on_update
            table.append_constraint(sa.ForeignKeyConstraint(
                key.columns, [f"{key.ref_table}.{name}" for name in key.ref_columns],
                ondelete=on_delete, onupdate=on_update,
            ))
        for key in model.unique_constraints:
            table.append_constraint(sa.UniqueConstraint(*key.columns))
        for check in model.checks:
            table.append_constraint(sa.CheckConstraint(
                sa.literal_column(_check_expression(check.name, check.expression)), name=check.name
            ))
        for index in model.indexes:
            sa.Index(None, *(table.c[name] for name in index.columns), unique=index.unique)

    statements = ["PRAGMA foreign_keys = ON"] if dbms == DBMS.SQLITE else []
    for table, keys in sort_tables_and_constraints(metadata.tables.values()):
        if table is None:
            if dbms != DBMS.SQLITE:
                for key in sorted(keys, key=lambda fk: (fk.table.name, tuple(fk.column_keys),
                                                        tuple(e.target_fullname for e in fk.elements))):
                    statements.append(str(AddConstraint(key).compile(dialect=dialect)).strip())
            continue
        inline = None if dbms == DBMS.SQLITE else keys
        statements.append(str(CreateTable(table, include_foreign_key_constraints=inline)
                              .compile(dialect=dialect)).strip())
    for table in metadata.tables.values():
        for index in sorted(table.indexes, key=lambda item: item.name):
            statements.append(str(CreateIndex(index).compile(dialect=dialect)).strip())
    return ";\n\n".join(statements) + ";\n"


def checked_schema(design: DesignModel, dbms: DBMS, *, execute_sqlite: bool = True) -> str:
    try:
        schema = render_schema(design, dbms)
        if dbms == DBMS.SQLITE and execute_sqlite:
            verify_sqlite(schema)
    except (SQLAlchemyError, ValueError, ArithmeticError, TypeError) as error:
        raise OutputError(str(error)) from error
    return schema


def render_seed(design: DesignModel, dbms: DBMS, seed: SeedData) -> str:
    expected = {table.name for table in design.tables}
    if seed.tables.keys() != expected:
        raise OutputError(f"Missing tables: {sorted(expected - seed.tables.keys())}. "
                          f"Unknown tables: {sorted(seed.tables.keys() - expected)}.")

    rows = {}
    keys = defaultdict(dict)
    for table in design.tables:
        if not seed.tables[table.name]:
            raise OutputError(f"Table {table.name} needs at least one sample row.")
        unique_keys = [tuple(table.primary_key)]
        unique_keys.extend(tuple(key.columns) for key in table.unique_constraints)
        unique_keys.extend(tuple(index.columns) for index in table.indexes if index.unique)
        unique_keys.extend((column.name,) for column in table.columns if column.unique)
        for number, raw in enumerate(seed.tables[table.name], 1):
            row_id = (table.name, number)
            row = rows[row_id] = {}
            unknown = raw.keys() - {column.name for column in table.columns}
            if unknown:
                raise OutputError(f"{table.name} row {number}: unknown columns {sorted(unknown)}.")
            for column in table.columns:
                value = raw.get(column.name)
                try:
                    if value is None:
                        if not column.nullable:
                            raise ValueError("supply a non-null value even for generated keys and defaults")
                    else:
                        value = _value(column, value, dbms)
                        if column.auto_increment and value <= 0:
                            raise ValueError("generated keys need positive sample IDs")
                        if column.allowed_values and value not in _allowed(column, dbms):
                            raise ValueError(f"expected one of {column.allowed_values}")
                except (ValueError, ArithmeticError, TypeError) as error:
                    raise OutputError(f"{table.name} row {number}, {column.name}: {error}") from error
                row[column.name] = value
            for columns in dict.fromkeys(unique_keys):
                values = tuple(row[name] for name in columns)
                if None in values and dbms != DBMS.SQLSERVER:
                    continue
                index = keys[table.name, columns]
                if values in index:
                    raise OutputError(f"{table.name} row {number}: duplicate key {columns} = {values}.")
                index[values] = row_id

    order = TopologicalSorter()
    for row_id, row in rows.items():
        table = design.table(row_id[0])
        order.add(row_id)
        for key in table.foreign_keys:
            values = tuple(row[name] for name in key.columns)
            if None in values:
                continue
            target = keys[key.ref_table, tuple(key.ref_columns)].get(values)
            if target is None:
                raise OutputError(f"{row_id[0]} row {row_id[1]}: foreign key {key.columns} {values} "
                                  f"has no matching row in {key.ref_table}.")
            if target != row_id:
                order.add(row_id, target)
    try:
        ordered_rows = list(order.static_order())
    except CycleError as error:
        raise OutputError("Seed rows form a foreign-key cycle. Use NULL for an optional link "
                          "or use self-references where the design allows them.") from error

    quote = DIALECTS[dbms].identifier_preparer.quote
    statements = ["PRAGMA foreign_keys = ON"] if dbms == DBMS.SQLITE else []
    for row_id in ordered_rows:
        table = design.table(row_id[0])
        name = quote(table.name)
        columns = ", ".join(quote(column.name) for column in table.columns)
        literals = ", ".join(_literal(column, rows[row_id][column.name], dbms) for column in table.columns)
        identity = dbms == DBMS.SQLSERVER and any(column.auto_increment for column in table.columns)
        if identity:
            statements.append(f"SET IDENTITY_INSERT {name} ON")
        statements.append(f"INSERT INTO {name} ({columns}) VALUES ({literals})")
        if identity:
            statements.append(f"SET IDENTITY_INSERT {name} OFF")
    if dbms == DBMS.POSTGRESQL:
        for table in design.tables:
            for column in table.columns:
                if column.auto_increment:
                    name, field = quote(table.name), quote(column.name)
                    statements.append(f"SELECT setval(pg_get_serial_sequence('{name}', '{column.name}'), "
                                      f"GREATEST(1, (SELECT MAX({field}) FROM {name})))")
    return ";\n".join(statements) + ";\n"


def verify_sqlite(schema: str, seed: str = "") -> None:
    connection = sqlite3.connect(":memory:")
    try:
        connection.set_authorizer(
            lambda action, name, value, database, source: sqlite3.SQLITE_DENY
            if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH)
            or (action == sqlite3.SQLITE_PRAGMA and name != "foreign_keys")
            else sqlite3.SQLITE_OK
        )
        connection.executescript(schema)
        connection.executescript(seed)
    except sqlite3.Error as error:
        raise OutputError(f"SQLite rejected the {'seed rows' if seed else 'schema'}: {error}") from error
    finally:
        connection.close()
