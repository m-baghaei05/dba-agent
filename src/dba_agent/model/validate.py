"""Validate cross-table references and requirement traceability."""

from dba_agent.llm.structured import OutputError
from dba_agent.model.schema import DatabaseDesign
from dba_agent.schemas import Requirement
from dba_agent.stages.common import check_requirement_ids


def validate_design(design: DatabaseDesign, requirements: list[Requirement]) -> None:
    tables = {table.name: table for table in design.tables}
    cited = set()
    for table in design.tables:
        cited.update(table.requirement_ids)
        for item in [*table.columns, *table.foreign_keys, *table.unique_constraints, *table.checks]:
            cited.update(item.requirement_ids)
        for key in table.foreign_keys:
            target = tables.get(key.ref_table)
            if target is None:
                raise OutputError(f"{table.name}: unknown foreign key target {key.ref_table}")
            candidates = [target.primary_key, *(item.columns for item in target.unique_constraints)]
            candidates.extend([column.name] for column in target.columns if column.unique)
            if key.ref_columns not in candidates:
                raise OutputError(f"{table.name}: foreign key must reference a primary or unique key")
            for local, remote in zip(key.columns, key.ref_columns):
                source = table.column(local)
                if source.type != target.column(remote).type:
                    raise OutputError(f"{table.name}.{local}: incompatible foreign key type")
                if "SET NULL" in (key.on_delete, key.on_update) and not source.nullable:
                    raise OutputError(f"{table.name}.{local}: SET NULL needs a nullable column")

    for relationship in design.relationships:
        cited.update(relationship.requirement_ids)
        left, right = relationship.entity_a, relationship.entity_b
        implementation = tables.get(relationship.implemented_by)
        if left not in tables or right not in tables or implementation is None:
            raise OutputError(f"{relationship.name}: relationship references an unknown table")
        targets = [key.ref_table for key in implementation.foreign_keys]
        if relationship.kind == "M:N":
            if implementation.kind != "junction" or left not in targets or right not in targets:
                raise OutputError(f"{relationship.name}: M:N needs a junction with keys to both endpoints")
            if left == right and targets.count(left) < 2:
                raise OutputError(f"{relationship.name}: self-referencing junction needs two keys")
        elif not (
            (implementation.name == left and right in targets)
            or (implementation.name == right and left in targets)
        ):
            raise OutputError(f"{relationship.name}: missing foreign key between endpoints")

    if sorted(item.table for item in design.normalization) != sorted(tables):
        raise OutputError("Provide exactly one normalization analysis per table")
    for note in [*design.assumptions, *design.ambiguities]:
        cited.update(note.requirement_ids)
    check_requirement_ids(cited, requirements)
    missing = sorted({requirement.id for requirement in requirements} - cited)
    if missing:
        raise OutputError(f"Design does not account for: {', '.join(missing)}")
