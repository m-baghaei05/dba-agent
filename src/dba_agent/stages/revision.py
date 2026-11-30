"""Review the design and apply feedback until the user approves it."""

from dba_agent.llm.service import LLMError
from dba_agent.model.schema import DatabaseDesign
from dba_agent.model.validate import validate_design
from dba_agent.render.design import render_design
from dba_agent.schemas import DBMS_NAMES
from dba_agent.stages.common import format_requirements
from dba_agent.stages.context import StageContext
from dba_agent.stages.design import write_documents
from dba_agent.state import Session, Stage


def run(ctx: StageContext, session: Session) -> None:
    if session.design is None or session.dbms_choice is None:
        raise LLMError("Revision requires a saved design and DBMS choice.")

    dbms = session.dbms_choice.chosen
    ctx.io.info("[bold]Stage 5/6 — Design review[/bold]")
    while True:
        if session.revision_feedback:
            messages = ctx.prompts.messages(
                "revision.md",
                summary=session.summary.model_dump_json(indent=2) if session.summary else session.brief,
                requirements=format_requirements(session.requirements),
                dbms=DBMS_NAMES[dbms],
                design=session.design.model_dump_json(indent=2),
                feedback=session.revision_feedback,
            )
            revised = ctx.llm.generate_structured(
                "revision", messages, DatabaseDesign,
                check=lambda candidate: validate_design(candidate, session.requirements),
            )
            session.design = revised
            session.revision_feedback = ""
            ctx.save(session)

        documents = render_design(session.design, dbms)
        write_documents(ctx, session, documents)
        for document in documents.values():
            ctx.io.show_markdown(document)

        feedback = ctx.io.ask("Press Enter to approve the design, or describe what should change.").strip()
        if not feedback:
            session.stage = Stage.SQL
            return
        session.revision_feedback = feedback
        ctx.save(session)
