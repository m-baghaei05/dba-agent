"""Generate the Stage 4 documentation from one persisted design."""

from dba_agent.llm.service import LLMError
from dba_agent.model.schema import DatabaseDesign
from dba_agent.model.validate import validate_design
from dba_agent.render.design import render_design
from dba_agent.schemas import DBMS_NAMES
from dba_agent.stages.common import format_requirements
from dba_agent.stages.context import StageContext
from dba_agent.state import Session, Stage


def run(ctx: StageContext, session: Session) -> None:
    if session.dbms_choice is None:
        raise LLMError("Design requires a saved DBMS choice.")
    dbms = session.dbms_choice.chosen
    ctx.io.info("[bold]Stage 4/6 — Design documentation[/bold]")
    if session.design is None:
        messages = ctx.prompts.messages(
            "design.md",
            summary=session.summary.model_dump_json(indent=2) if session.summary else session.brief,
            requirements=format_requirements(session.requirements),
            dbms=DBMS_NAMES[dbms],
        )
        session.design = ctx.llm.generate_structured(
            "design", messages, DatabaseDesign,
            check=lambda candidate: validate_design(candidate, session.requirements),
        )
        ctx.save(session)
    write_documents(ctx, session, render_design(session.design, dbms))
    session.stage = Stage.REVISION


def write_documents(ctx: StageContext, session: Session, documents: dict[str, str]) -> None:
    for name, content in documents.items():
        path = ctx.store.write_file(session, name, content)
        ctx.io.info(f"Saved {path}")
