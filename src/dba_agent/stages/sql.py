"""Generate schema and sample data from the approved design."""

import json
from graphlib import CycleError, TopologicalSorter

from dba_agent.llm.service import LLMError
from dba_agent.llm.structured import OutputError
from dba_agent.model.schema import DesignModel, Table
from dba_agent.render.sql import SeedData, checked_schema, render_seed, verify_sqlite
from dba_agent.schemas import DBMS, DBMS_NAMES
from dba_agent.stages.context import StageContext
from dba_agent.stages.design import write_documents
from dba_agent.state import Session, Stage

TABLES_PER_SEED_BATCH = 8


def run(ctx: StageContext, session: Session) -> None:
    if session.design is None or session.dbms_choice is None:
        raise LLMError("SQL generation requires an approved design and DBMS choice.")
    design = session.design
    dbms = session.dbms_choice.chosen
    ctx.io.info("[bold]Stage 6/6 — SQL generation[/bold]")
    try:
        schema = checked_schema(design, dbms)
    except OutputError as error:
        raise LLMError(f"Could not compile the approved design for {DBMS_NAMES[dbms]}: {error}") from error

    try:
        seed_sql = _generate_seed(ctx, session, design, dbms, schema)
    except OutputError as error:
        raise LLMError(f"Could not validate the combined seed rows: {error}") from error
    write_documents(ctx, session, {"schema.sql": schema, "seed.sql": seed_sql})
    session.seed_rows = {}
    session.stage = Stage.DONE


def _generate_seed(ctx: StageContext, session: Session, design: DesignModel, dbms: DBMS, schema: str) -> str:
    tables = {table.name: table for table in design.tables}
    dependencies = {name: {key.ref_table for key in table.foreign_keys} - {name}
                    for name, table in tables.items()}
    if len(tables) > TABLES_PER_SEED_BATCH:
        try:
            graph = TopologicalSorter({name: sorted(parents) for name, parents in dependencies.items()})
            order = list(graph.static_order())
        except CycleError:
            # Joint generation can break optional cycles by choosing nulls in the right rows.
            pass
        else:
            return _generate_seed_batches(ctx, session, tables, order, dependencies, dbms, schema)

    seed_sql = ""

    def check(sample: SeedData) -> None:
        nonlocal seed_sql
        candidate = render_seed(design, dbms, sample)
        _check_seed_script(dbms, schema, candidate)
        seed_sql = candidate

    messages = ctx.prompts.messages(
        "seed.md", brief=session.brief, dbms=DBMS_NAMES[dbms], schema=schema,
        design=design.model_dump_json(include={"tables"}, exclude_none=True),
    )
    ctx.llm.generate_structured("seed", messages, SeedData, check=check)
    return seed_sql


def _generate_seed_batches(ctx: StageContext, session: Session, tables: dict[str, Table], order: list[str],
                           dependencies: dict[str, set[str]], dbms: DBMS, schema: str) -> str:
    if session.seed_rows.keys() != set(order[:len(session.seed_rows)]):
        raise LLMError("Saved seed rows do not match the approved design's dependency order.")
    for start in range(len(session.seed_rows), len(order), TABLES_PER_SEED_BATCH):
        names = order[start:start + TABLES_PER_SEED_BATCH]
        batch = DesignModel(tables=[tables[name] for name in names])
        prior_targets = set().union(*(dependencies[name] for name in names)) - set(names)
        parent_rows = {name: session.seed_rows[name] for name in sorted(prior_targets)}
        subset = DesignModel(tables=[tables[name] for name in order[:start + len(names)]])
        ctx.io.info(f"Generating seed rows for tables {start + 1}–{start + len(names)} of {len(order)}…")

        def check(sample: SeedData) -> None:
            if sample.tables.keys() != set(names):
                raise OutputError(f"Return rows for exactly these tables: {', '.join(names)}.")
            candidate = render_seed(subset, dbms, SeedData(tables=session.seed_rows | sample.tables))
            _check_seed_script(dbms, schema, candidate)

        messages = ctx.prompts.messages(
            "seed.md", brief=session.brief, dbms=DBMS_NAMES[dbms], schema="",
            design=batch.model_dump_json(include={"tables"}, exclude_defaults=True),
            existing_rows=json.dumps(parent_rows, ensure_ascii=False),
        )
        sample = ctx.llm.generate_structured("seed", messages, SeedData, check=check)
        session.seed_rows.update(sample.tables)
        ctx.save(session)
    design = DesignModel(tables=list(tables.values()))
    script = render_seed(design, dbms, SeedData(tables=session.seed_rows))
    _check_seed_script(dbms, schema, script)
    return script


def _check_seed_script(dbms: DBMS, schema: str, script: str) -> None:
    if dbms == DBMS.SQLITE:
        verify_sqlite(schema, script)
