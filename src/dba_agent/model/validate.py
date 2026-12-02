"""Validate cross-table references and requirement traceability."""

from collections.abc import Iterable, Mapping

from dba_agent.llm.structured import OutputError
from dba_agent.model.schema import DatabaseDesign, DesignModel, DesignNote, Relationship, Table
from dba_agent.schemas import Requirement
from dba_agent.stages.common import check_requirement_ids


def unique_keys(table: Table) -> list[list[str]]:
    return [table.primary_key, *(item.columns for item in table.unique_constraints),
            *([column.name] for column in table.columns if column.unique)]


def validate_structure(model: DesignModel, tables: Mapping[str, Table]) -> None:
    for table in model.tables:
        for key in table.foreign_keys:
            target = tables.get(key.ref_table)
            if target is None:
                raise OutputError(f"{table.name}: unknown foreign key target {key.ref_table}")
            if key.ref_columns not in unique_keys(target):
                raise OutputError(f"{table.name}: foreign key to {target.name}{key.ref_columns} must reference "
                                  f"one of these primary or unique keys: {unique_keys(target)}")
            for local, remote in zip(key.columns, key.ref_columns):
                source = table.column(local)
                if source.type != target.column(remote).type:
                    raise OutputError(f"{table.name}.{local}: incompatible foreign key type for "
                                      f"{target.name}.{remote}, expected {target.column(remote).type.value}")
                if "SET NULL" in (key.on_delete, key.on_update) and not source.nullable:
                    raise OutputError(f"{table.name}.{local}: SET NULL needs a nullable column")

    for relation in model.relationships:
        validate_relationship(relation, tables)


def validate_relationship(relation: Relationship, tables: Mapping[str, Table]) -> None:
    left, right = relation.entity_a, relation.entity_b
    implementation = tables.get(relation.implemented_by)
    if left not in tables or right not in tables or implementation is None:
        raise OutputError(f"{relation.name}: relationship references an unknown table")
    targets = [key.ref_table for key in implementation.foreign_keys]
    label = f"{relation.name} ({left}, {right}, via {implementation.name})"
    if relation.kind == "M:N":
        if implementation.kind != "junction" or left not in targets or right not in targets:
            raise OutputError(f"{label}: M:N needs a table with kind=junction and foreign keys to both endpoints")
        if left == right and targets.count(left) < 2:
            raise OutputError(f"{label}: self-referencing junction needs two foreign keys")
        return
    if (implementation.name == left and right in targets) or (implementation.name == right and left in targets):
        return
    if implementation.name in {left, right} or left not in targets or right not in targets:
        raise OutputError(f"{label}: provide a direct foreign key or a link table with keys to both endpoints")

    left_keys = [key for key in implementation.foreign_keys if key.ref_table == left]
    right_keys = [key for key in implementation.foreign_keys if key.ref_table == right]
    unique = [set(columns) for columns in unique_keys(implementation)]
    if not any(
        a is not b
        and (relation.b_per_a.endswith("_more") or any(columns <= set(a.columns) for columns in unique))
        and (relation.a_per_b.endswith("_more") or any(columns <= set(b.columns) for columns in unique))
        for a in left_keys for b in right_keys
    ):
        raise OutputError(f"{label}: the link table must make each foreign key unique on its at-most-one side")


def requirement_ids(model: DesignModel, notes: Iterable[DesignNote] = ()) -> set[str]:
    cited = set()
    for table in model.tables:
        cited.update(table.requirement_ids)
        for item in [*table.columns, *table.foreign_keys, *table.unique_constraints, *table.checks]:
            cited.update(item.requirement_ids)
    for relation in model.relationships:
        cited.update(relation.requirement_ids)
    for note in notes:
        cited.update(note.requirement_ids)
    return cited


def validate_design(design: DatabaseDesign, requirements: list[Requirement]) -> None:
    tables = {table.name: table for table in design.tables}
    validate_structure(design, tables)
    if sorted(item.table for item in design.normalization) != sorted(tables):
        raise OutputError("Provide exactly one normalization analysis per table")
    cited = requirement_ids(design, [*design.assumptions, *design.ambiguities])
    check_requirement_ids(cited, requirements)
    missing = sorted({requirement.id for requirement in requirements} - cited)
    if missing:
        raise OutputError(f"Design does not account for: {', '.join(missing)}")
