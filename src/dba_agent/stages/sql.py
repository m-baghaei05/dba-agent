"""Generate schema and sample data from the approved design."""

from sqlalchemy.exc import SQLAlchemyError

from dba_agent.llm.service import LLMError
from dba_agent.llm.structured import OutputError
from dba_agent.render.sql import SeedData, render_schema, render_seed, verify_sqlite
from dba_agent.schemas import DBMS, DBMS_NAMES
from dba_agent.stages.context import StageContext
from dba_agent.stages.design import write_documents
from dba_agent.state import Session, Stage


def run(ctx: StageContext, session: Session) -> None:
    if session.design is None or session.dbms_choice is None:
        raise LLMError("SQL generation requires an approved design and DBMS choice.")
    design = session.design
    dbms = session.dbms_choice.chosen
    ctx.io.info("[bold]Stage 6/6 — SQL generation[/bold]")
    try:
        schema = render_schema(design, dbms)
        if dbms == DBMS.SQLITE:
            verify_sqlite(schema)
    except (OutputError, SQLAlchemyError, ValueError, ArithmeticError, TypeError) as error:
        raise LLMError(f"Could not compile the approved design for {DBMS_NAMES[dbms]}: {error}") from error

    seed_sql = ""

    def check(sample: SeedData) -> None:
        nonlocal seed_sql
        candidate = render_seed(design, dbms, sample)
        if dbms == DBMS.SQLITE:
            verify_sqlite(schema, candidate)
        seed_sql = candidate

    messages = ctx.prompts.messages(
        "seed.md", brief=session.brief, dbms=DBMS_NAMES[dbms], schema=schema,
        design=design.model_dump_json(include={"tables"}, exclude_none=True),
    )
    ctx.llm.generate_structured("seed", messages, SeedData, check=check)
    write_documents(ctx, session, {"schema.sql": schema, "seed.sql": seed_sql})
    session.stage = Stage.DONE
