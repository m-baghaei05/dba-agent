"""Review the design and apply feedback until the user approves it."""

from difflib import unified_diff

from dba_agent.llm.service import LLMError
from dba_agent.model.schema import DatabaseDesign
from dba_agent.model.validate import validate_design
from dba_agent.render.design import render_design
from dba_agent.schemas import DBMS, DBMS_NAMES
from dba_agent.stages import dbms
from dba_agent.stages.common import format_requirements
from dba_agent.stages.context import StageContext
from dba_agent.stages.design import write_documents
from dba_agent.state import RevisionEntry, Session, Stage


class DesignRevision(DatabaseDesign):
    requested_dbms: DBMS | None = None


def run(ctx: StageContext, session: Session) -> None:
    if session.design is None or session.dbms_choice is None:
        raise LLMError("Revision requires a saved design and DBMS choice.")

    ctx.io.info("[bold]Stage 5/6 — Design review[/bold]")
    while True:
        if session.revision_feedback:
            previous_choice = session.dbms_choice
            previous_docs = render_design(session.design, previous_choice.chosen)
            previous_docs["dbms-choice.md"] = dbms.render_decision(session, previous_choice)
            messages = ctx.prompts.messages(
                "revision.md",
                summary=session.summary.model_dump_json(indent=2) if session.summary else session.brief,
                requirements=format_requirements(session.requirements),
                dbms=DBMS_NAMES[previous_choice.chosen],
                design=session.design.model_dump_json(indent=2),
                feedback=session.revision_feedback,
            )
            revised = ctx.llm.generate_structured(
                "revision", messages, DesignRevision,
                check=lambda candidate: validate_design(candidate, session.requirements),
            )
            choice = previous_choice
            if revised.requested_dbms is not None and revised.requested_dbms != choice.chosen:
                choice = dbms.choose(ctx, session, previous_choice, session.revision_feedback,
                                     requested=revised.requested_dbms)
            design = DatabaseDesign.model_validate(revised.model_dump(exclude={"requested_dbms"}))
            revised_docs = render_design(design, choice.chosen)
            revised_docs["dbms-choice.md"] = dbms.render_decision(session, choice)
            changes = {
                name: "\n".join(unified_diff(previous_docs[name].splitlines(), content.splitlines(),
                                            lineterm="", n=0))
                for name, content in revised_docs.items() if previous_docs[name] != content
            }
            session.revision_history.append(RevisionEntry(
                feedback=session.revision_feedback, changes=changes,
            ))
            session.design = design
            session.dbms_choice = choice
            session.revision_feedback = ""
            ctx.save(session)

        documents = render_design(session.design, session.dbms_choice.chosen)
        write_documents(ctx, session, documents)
        if session.revision_history:
            decision = dbms.render_decision(session, session.dbms_choice)
            write_documents(ctx, session, {
                "dbms-choice.md": decision,
                "changelog.md": _render_changelog(session.revision_history),
            })
            if "dbms-choice.md" in session.revision_history[-1].changes:
                ctx.io.show_markdown(decision)
        for document in documents.values():
            ctx.io.show_markdown(document)

        feedback = ctx.io.ask("Press Enter to approve the design, or describe what should change.").strip()
        if not feedback:
            session.stage = Stage.SQL
            return
        session.revision_feedback = feedback
        ctx.save(session)


def _render_changelog(history: list[RevisionEntry]) -> str:
    lines = ["# Design changelog"]
    for number, entry in enumerate(history, start=1):
        lines.extend(["", f"## Revision {number}", "", "User feedback", ""])
        lines.extend(f"> {line}" for line in entry.feedback.splitlines())
        if not entry.changes:
            lines.extend(["", "No rendered documents changed."])
        for name, diff in entry.changes.items():
            lines.extend(["", f"### {name}", "", "    " + diff.replace("\n", "\n    ")])
    return "\n".join(lines) + "\n"
