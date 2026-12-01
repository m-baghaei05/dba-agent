"""Render the conceptual and logical design, normalization, and assumptions."""

from sqlalchemy import types
from sqlalchemy.dialects import mssql, mysql, postgresql, sqlite

from dba_agent.model.schema import Column, DatabaseDesign, LogicalType
from dba_agent.schemas import DBMS, DBMS_NAMES

DIALECTS = {
    DBMS.POSTGRESQL: postgresql.dialect(paramstyle="named"),
    DBMS.MYSQL: mysql.dialect(paramstyle="named"),
    DBMS.SQLITE: sqlite.dialect(),
    DBMS.SQLSERVER: mssql.dialect(),
}
TYPES = {
    LogicalType.INTEGER: types.Integer(), LogicalType.BIGINT: types.BigInteger(),
    LogicalType.SMALLINT: types.SmallInteger(), LogicalType.BOOLEAN: types.Boolean(),
    LogicalType.TEXT: types.Text().with_variant(mssql.NVARCHAR("max"), "mssql"),
    LogicalType.DATE: types.Date(), LogicalType.TIME: types.Time(),
    LogicalType.DATETIME: types.DateTime().with_variant(mssql.DATETIME2(), "mssql"),
    LogicalType.UUID: types.Uuid(), LogicalType.JSON: types.JSON(),
    LogicalType.BINARY: types.LargeBinary().with_variant(mssql.VARBINARY("max"), "mssql"),
}
LEFT = {"exactly_one": "||", "zero_or_one": "|o", "one_or_more": "}|", "zero_or_more": "}o"}
RIGHT = {"exactly_one": "||", "zero_or_one": "o|", "one_or_more": "|{", "zero_or_more": "o{"}
FENCE = chr(96) * 3


def column_type(column: Column, dbms: DBMS) -> str:
    return sqlalchemy_type(column, dbms).compile(dialect=DIALECTS[dbms])


def sqlalchemy_type(column: Column, dbms: DBMS) -> types.TypeEngine:
    if dbms == DBMS.SQLITE and column.auto_increment:
        return types.Integer()
    if column.type == LogicalType.STRING:
        sql_type = types.String(column.length).with_variant(mssql.NVARCHAR(column.length), "mssql")
    elif column.type == LogicalType.DECIMAL:
        sql_type = types.Numeric(column.precision, column.scale)
    else:
        sql_type = TYPES[column.type]
    return sql_type


def render_design(design: DatabaseDesign, dbms: DBMS) -> dict[str, str]:
    er = ["# Conceptual model", "", FENCE + "mermaid", "erDiagram"]
    entities = [table for table in design.tables if table.kind != "junction"]
    er.extend(f"    {table.name}" for table in entities)
    for relation in design.relationships:
        label = " ".join(relation.name.replace('"', "'").split())
        cardinality = LEFT[relation.a_per_b] + ".." + RIGHT[relation.b_per_a]
        er.append(f'    {relation.entity_a} {cardinality} {relation.entity_b} : "{label}"')
    er.extend([FENCE, "", "## Entities", ""])
    er.extend(f"- **{table.name}** — {table.description}" for table in entities)
    er.extend(["", "## Relationships", ""])
    er.extend(f"- **{r.name}** — {r.entity_a} and {r.entity_b} ({r.kind}), implemented by {r.implemented_by}"
              for r in design.relationships)

    logical = [f"# Logical schema — {DBMS_NAMES[dbms]}", "", FENCE + "mermaid", "flowchart LR"]
    for table in design.tables:
        logical.append(f'    t_{table.name}["{table.name}"]')
        for key in table.foreign_keys:
            logical.append(f"    t_{table.name} --> t_{key.ref_table}")
    logical.extend([FENCE, ""])
    for table in design.tables:
        logical.extend([f"## {table.name}", "", table.description, "",
                        f"- Primary key: {', '.join(table.primary_key)}"])
        for column in table.columns:
            details = ["NULL" if column.nullable else "NOT NULL"]
            if column.unique:
                details.append("UNIQUE")
            if column.auto_increment:
                details.append("auto-generated")
            if column.default is not None:
                details.append(f"DEFAULT {column.default}")
            if column.allowed_values:
                details.append(f"allowed values: {', '.join(column.allowed_values)}")
            logical.append(f"- {column.name}: {column_type(column, dbms)}, {', '.join(details)}")
        for key in table.foreign_keys:
            logical.append(f"- FOREIGN KEY ({', '.join(key.columns)}) → "
                           f"{key.ref_table} ({', '.join(key.ref_columns)}), "
                           f"ON DELETE {key.on_delete}, ON UPDATE {key.on_update}")
        logical.extend(f"- UNIQUE ({', '.join(key.columns)})" for key in table.unique_constraints)
        logical.extend(f"- CHECK {check.name}: {check.expression}" for check in table.checks)
        for index in table.indexes:
            kind = "Unique index" if index.unique else "Index"
            logical.append(f"- {kind}: ({', '.join(index.columns)}) {index.reason}".rstrip())
        logical.append("")

    normalization = ["# Normalization", ""]
    for item in design.normalization:
        normalization.extend([f"## {item.table}", "", "Functional dependencies", ""])
        normalization.extend(f"- {dependency}" for dependency in item.functional_dependencies)
        normalization.extend(["", f"**{item.normal_form}** — {item.explanation}", ""])
        if item.denormalization_reason:
            normalization.extend([f"Denormalization: {item.denormalization_reason}", ""])

    notes = ["# Assumptions and ambiguities", ""]
    for title, items in (("Assumptions", design.assumptions), ("Unresolved ambiguities", design.ambiguities)):
        notes.extend([f"## {title}", ""])
        for note in items:
            ids = f" ({', '.join(note.requirement_ids)})" if note.requirement_ids else ""
            notes.append(f"- {note.text}{ids}")
        if not items:
            notes.append("- None recorded.")
        notes.append("")
    return {name: "\n".join(lines) + "\n" for name, lines in {
        "conceptual-model.md": er,
        "logical-schema.md": logical,
        "normalization.md": normalization,
        "assumptions.md": notes,
    }.items()}
