"""Review the design and apply feedback until the user approves it."""

from difflib import unified_diff

from pydantic import BaseModel, Field

from dba_agent.llm.service import LLMError
from dba_agent.llm.structured import OutputError
from dba_agent.model.schema import DatabaseDesign, DesignNote, NormalizationAnalysis, Relationship, Table
from dba_agent.render.design import render_design
from dba_agent.schemas import DBMS, DBMS_NAMES
from dba_agent.stages import dbms
from dba_agent.stages.common import format_requirements
from dba_agent.stages.context import StageContext
from dba_agent.stages.design import validate_design_for_engine, write_documents
from dba_agent.state import RevisionEntry, Session, Stage


class DesignRevision(BaseModel, extra="forbid"):
    requested_dbms: DBMS | None = None
    tables: list[Table] = Field(default_factory=list)
    remove_tables: list[str] = Field(default_factory=list)
    relationship_groups: dict[str, list[Relationship]] = Field(default_factory=dict)
    normalization: list[NormalizationAnalysis] = Field(default_factory=list)
    assumptions: list[DesignNote] | None = None
    ambiguities: list[DesignNote] | None = None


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
                design=session.design.model_dump_json(exclude_defaults=True),
                feedback=session.revision_feedback,
            )
            design = session.design

            def check(candidate: DesignRevision) -> None:
                nonlocal design
                design = _apply_revision(session.design, candidate)
                validate_design_for_engine(design, session, candidate.requested_dbms or previous_choice.chosen)

            revised = ctx.llm.generate_structured(
                "revision", messages, DesignRevision,
                check=check,
            )
            choice = previous_choice
            if revised.requested_dbms is not None and revised.requested_dbms != choice.chosen:
                choice = dbms.choose(ctx, session, previous_choice, session.revision_feedback,
                                     requested=revised.requested_dbms)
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


def _apply_revision(current: DatabaseDesign, revision: DesignRevision) -> DatabaseDesign:
    removed = set(revision.remove_tables)
    original = {table.name: table for table in current.tables}
    updated = {table.name: table for table in revision.tables}
    if removed - original.keys() or removed & updated.keys() or len(updated) != len(revision.tables):
        raise OutputError("Remove only existing tables, and provide each updated or new table once.")
    tables = {name: table for name, table in (original | updated).items() if name not in removed}
    if not tables:
        raise OutputError("A revised design needs at least one table.")

    relationships = []
    for name, group in revision.relationship_groups.items():
        if name not in tables or any(relation.implemented_by != name for relation in group):
            raise OutputError(f"Relationship group {name} must use an existing or added table as the implementation.")
    for relation in current.relationships:
        if relation.implemented_by not in revision.relationship_groups and relation.implemented_by not in removed:
            relationships.append(relation)
    relationships.extend(relation for group in revision.relationship_groups.values() for relation in group)

    notes = {note.table: note for note in current.normalization if note.table not in removed}
    normalized = {note.table: note for note in revision.normalization}
    if normalized.keys() - tables.keys() or len(normalized) != len(revision.normalization):
        raise OutputError("Provide at most one normalization update per existing or new table.")
    return DatabaseDesign(
        tables=list(tables.values()), relationships=relationships, normalization=list((notes | normalized).values()),
        assumptions=current.assumptions if revision.assumptions is None else revision.assumptions,
        ambiguities=current.ambiguities if revision.ambiguities is None else revision.ambiguities,
    )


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
