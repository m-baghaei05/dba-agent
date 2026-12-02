"""Generate the Stage 4 documentation from one persisted design."""

from dba_agent.llm.service import LLMError
from dba_agent.llm.structured import OutputError
from dba_agent.model.schema import DatabaseDesign, DesignAnalysis, DesignModel, DesignProgress, Table
from dba_agent.model.validate import requirement_ids, unique_keys, validate_design, validate_structure
from dba_agent.render.design import render_design
from dba_agent.render.sql import checked_schema
from dba_agent.schemas import DBMS, DBMS_NAMES
from dba_agent.stages.common import check_requirement_ids, format_requirements
from dba_agent.stages.context import StageContext
from dba_agent.state import Session, Stage

TABLES_PER_BATCH = 5


def run(ctx: StageContext, session: Session) -> None:
    if session.dbms_choice is None:
        raise LLMError("Design requires a saved DBMS choice.")
    dbms = session.dbms_choice.chosen
    ctx.io.info("[bold]Stage 4/6 — Design documentation[/bold]")
    if session.design is None:
        inputs = dict(
            summary=session.summary.model_dump_json(indent=2) if session.summary else session.brief,
            requirements=format_requirements(session.requirements),
            dbms=DBMS_NAMES[dbms],
        )
        if (session.design_progress is not None or len(session.requirements) > 20
                or (session.summary and len(session.summary.entities) > 10)):
            session.design = _generate_in_batches(ctx, session, dbms, inputs)
        else:
            session.design = ctx.llm.generate_structured(
                "design", ctx.prompts.messages("design.md", **inputs), DatabaseDesign,
                check=lambda candidate: validate_design_for_engine(candidate, session, dbms),
            )
        session.design_progress = None
        ctx.save(session)
    write_documents(ctx, session, render_design(session.design, dbms))
    session.stage = Stage.REVISION


def validate_design_for_engine(design: DatabaseDesign, session: Session, dbms: DBMS) -> None:
    validate_design(design, session.requirements)
    checked_schema(design, dbms)


def _generate_in_batches(ctx: StageContext, session: Session, dbms: DBMS,
                         inputs: dict[str, str]) -> DatabaseDesign:
    if session.design_progress is None:
        def check_plan(plan: DesignModel) -> None:
            if plan.relationships or any(table.foreign_keys for table in plan.tables):
                raise OutputError("Return only table names and key columns. Leave foreign keys and relationships for the table batches.")
            check_requirement_ids(requirement_ids(plan), session.requirements)

        plan = ctx.llm.generate_structured(
            "design", ctx.prompts.messages("design_plan.md", **inputs), DesignModel,
            max_tokens=ctx.workflow.design_plan_max_tokens, check=check_plan,
        )
        session.design_progress = DesignProgress(plan=plan)
        ctx.save(session)
    progress = session.design_progress
    planned = progress.plan.tables
    keys = DesignModel(tables=planned).model_dump_json(exclude_defaults=True)

    for index in range(len(progress.batches) * TABLES_PER_BATCH, len(planned), TABLES_PER_BATCH):
        group = planned[index:index + TABLES_PER_BATCH]
        names = {table.name for table in group}
        ctx.io.info(f"Designing tables {index + 1}–{index + len(group)} of {len(planned)}…")
        messages = ctx.prompts.messages("design_tables.md", **inputs, keys=keys,
                                        batch=", ".join(table.name for table in group))

        def check_batch(model: DesignModel) -> None:
            if {table.name for table in model.tables} != names:
                raise OutputError(f"Return exactly these tables: {', '.join(sorted(names))}")
            if any(relation.implemented_by not in names for relation in model.relationships):
                raise OutputError("Return only relationships implemented by tables in this batch.")
            actual = {table.name: table for table in model.tables}
            for table in group:
                _check_planned_keys(table, actual[table.name])
            references = {table.name: table for table in planned} | actual
            validate_structure(model, references)
            check_requirement_ids(requirement_ids(model), session.requirements)
            checked_schema(DesignModel(tables=list(references.values())), dbms, execute_sqlite=False)

        progress.batches.append(ctx.llm.generate_structured("design", messages, DesignModel, check=check_batch))
        ctx.save(session)

    for batch in progress.batches[len(progress.analyses):]:
        names = sorted(table.name for table in batch.tables)
        messages = ctx.prompts.messages("design_analysis.md", **inputs,
                                        batch=batch.model_dump_json(exclude_defaults=True))

        def check_analysis(analysis: DesignAnalysis) -> None:
            if sorted(note.table for note in analysis.normalization) != names:
                raise OutputError(f"Provide exactly one normalization entry for each of: {', '.join(names)}")
            check_requirement_ids(
                requirement_ids(batch, [*analysis.assumptions, *analysis.ambiguities]), session.requirements,
            )

        progress.analyses.append(ctx.llm.generate_structured(
            "design", messages, DesignAnalysis, check=check_analysis,
        ))
        ctx.save(session)

    design = DatabaseDesign(
        tables=[table for batch in progress.batches for table in batch.tables],
        relationships=[relation for batch in progress.batches for relation in batch.relationships],
        normalization=[note for analysis in progress.analyses for note in analysis.normalization],
        assumptions=[note for analysis in progress.analyses for note in analysis.assumptions],
        ambiguities=[note for analysis in progress.analyses for note in analysis.ambiguities],
    )
    try:
        schema = checked_schema(design, dbms)
    except OutputError as error:
        raise LLMError(f"Could not compile the combined design: {error}") from error
    cited = requirement_ids(design, [*design.assumptions, *design.ambiguities])
    missing = [requirement for requirement in session.requirements if requirement.id not in cited]
    if missing:
        def check_coverage(notes: DesignAnalysis) -> None:
            ids = {id_ for note in [*notes.assumptions, *notes.ambiguities] for id_ in note.requirement_ids}
            if notes.normalization or ids != {requirement.id for requirement in missing}:
                raise OutputError("Return notes covering exactly the listed requirements and an empty normalization list.")

        messages = ctx.prompts.messages(
            "design_coverage.md", **(inputs | {"requirements": format_requirements(missing)}),
            schema=schema,
        )
        notes = ctx.llm.generate_structured("design", messages, DesignAnalysis, check=check_coverage)
        design.assumptions.extend(notes.assumptions)
        design.ambiguities.extend(notes.ambiguities)
    try:
        validate_design(design, session.requirements)
    except OutputError as error:
        raise LLMError(f"Could not validate the combined design: {error}") from error
    return design


def _check_planned_keys(planned: Table, actual: Table) -> None:
    if actual.primary_key != planned.primary_key:
        raise OutputError(f"{actual.name}: use the planned primary key {planned.primary_key}")
    for columns in unique_keys(planned):
        if columns not in unique_keys(actual):
            raise OutputError(f"{actual.name}: preserve the planned unique key {columns}")
        for name in columns:
            expected = planned.column(name)
            generated = actual.column(name)
            attributes = ("type", "length", "precision", "scale")
            if any(getattr(generated, attr) != getattr(expected, attr) for attr in attributes):
                raise OutputError(f"{actual.name}.{name}: match the planned key column type and size")


def write_documents(ctx: StageContext, session: Session, documents: dict[str, str]) -> None:
    for name, content in documents.items():
        path = ctx.store.write_file(session, name, content)
        ctx.io.info(f"Saved {path}")
