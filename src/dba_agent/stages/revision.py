"""Review and revise the saved design before moving to SQL."""

from pydantic import BaseModel, Field

from dba_agent.llm.service import LLMError
from dba_agent.model.schema import DatabaseDesign
from dba_agent.model.validate import validate_design
from dba_agent.render.design import render_design
from dba_agent.schemas import DBMS_NAMES
from dba_agent.stages.common import format_requirements
from dba_agent.stages.context import StageContext
from dba_agent.state import Session, Stage


class RevisionResult(BaseModel):
    design: DatabaseDesign
    changes: str = Field(min_length=1)
    rationale: str = Field(min_length=1)


def run(ctx: StageContext, session: Session) -> None:
    if session.design is None or session.dbms_choice is None:
        raise LLMError("Revision requires a saved design and DBMS choice.")

    request = ctx.io.ask("Stage 5/6 — Describe a design change or type approve to proceed to SQL.").strip()
    if request.casefold() == "approve":
        session.stage = Stage.SQL
        return
    if not request:
        return

    dbms = session.dbms_choice.chosen
    messages = ctx.prompts.messages(
        "revision.md",
        dbms=DBMS_NAMES[dbms],
        requirements=format_requirements(session.requirements),
        design=session.design.model_dump_json(indent=2),
        request=request,
    )
    try:
        result = ctx.llm.generate_structured(
            "revision", messages, RevisionResult,
            check=lambda candidate: validate_design(candidate.design, session.requirements),
        )
    except LLMError as error:
        ctx.io.info(f"Revision failed. The saved design is still available. {error}")
        return

    folder = ctx.store.dir(session.id)
    previous_documents = render_design(session.design, dbms)
    revised_documents = render_design(result.design, dbms)
    updated = []
    for name, content in revised_documents.items():
        path = folder / name
        if content != previous_documents[name] or not path.exists():
            ctx.store.write_file(session, name, content)
            updated.append(f"`{name}`")

    changelog = folder / "changelog.md"
    history = changelog.read_text(encoding="utf-8") if changelog.exists() else "# Changelog\n"
    files = ", ".join(updated) or "None"
    ctx.store.write_file(session, changelog.name, history + (
        f"\n## Design revision\n\n"
        f"**Request**\n\n{request}\n\n"
        f"**Changes**\n\n{result.changes.strip()}\n\n"
        f"**Rationale**\n\n{result.rationale.strip()}\n\n"
        f"**Updated design documents**\n\n{files}\n"
    ))
    session.design = result.design
    ctx.io.info(f"Saved revision details in {changelog}")
