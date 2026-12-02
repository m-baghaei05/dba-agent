"""Intake and Interview stages, end to end, with a fake LLM and a fake user."""

import json

import pytest

from conftest import dbms_json, followup_json, initial_json, requirements_json, summary_json

from dba_agent import orchestrator
from dba_agent.llm.backends import BackendError
from dba_agent.llm.service import LLMError
from dba_agent.schemas import DBMSChoice, Requirement
from dba_agent.model.schema import DatabaseDesign
from dba_agent.stages import design, intake, interview, revision, sql
from dba_agent.state import Stage

N_INITIAL = 7  # initial_json() asks one question per category


# ---------------------------------------------------------------- intake
def test_intake_accepts_summary(make_ctx):
    ctx, _ = make_ctx([summary_json()], user_answers=[""])
    s = ctx.store.create("A dental clinic.")
    intake.run(ctx, s)

    assert s.stage == Stage.INTERVIEW
    assert s.summary.system_name == "Dental Clinic"
    assert "# System Summary: Dental Clinic" in (ctx.store.dir(s.id) / "summary.md").read_text()


def test_intake_applies_corrections(make_ctx):
    ctx, backend = make_ctx([summary_json("Clinic v1"), summary_json("Clinic v2")],
                            user_answers=["We also have a lab.", ""])
    s = ctx.store.create("A dental clinic.")
    intake.run(ctx, s)

    assert s.summary.system_name == "Clinic v2"
    second_prompt = backend.calls[1][1]["content"]
    assert "We also have a lab." in second_prompt and "Clinic v1" in second_prompt


# ---------------------------------------------------------------- interview
def _ready_session(ctx):
    s = ctx.store.create("A dental clinic.")
    from dba_agent.schemas import SystemSummary
    s.summary = SystemSummary.model_validate_json(summary_json())
    s.stage = Stage.INTERVIEW
    return s


def test_interview_happy_path(make_ctx):
    llm = [initial_json(), followup_json(ready=True, n_questions=1),  # forced follow-up round
           followup_json(ready=True, n_questions=0), requirements_json()]
    answers = ["answer"] * N_INITIAL + ["skip", ""]
    ctx, _ = make_ctx(llm, answers)
    s = _ready_session(ctx)
    interview.run(ctx, s)

    iv = s.interview
    assert s.stage == Stage.DBMS
    assert iv.finished and iv.rounds_done == 2          # initial + one mandatory follow-up
    assert iv.qa[-1].answer == ""                        # "skip" stored as skipped
    assert [r.id for r in s.requirements] == [f"R-{i:02d}" for i in range(1, 8)]
    assert s.requirements[0].category.value == "entities_attributes"  # sorted by category order

    doc = (ctx.store.dir(s.id) / "requirements.md").read_text()
    assert "R-07" in doc and "Assumption" in doc and "Round 2 (follow-up)" in doc


def test_first_round_missing_a_category_is_retried(make_ctx):
    incomplete = initial_json(categories=["entities_attributes", "business_rules"] * 4)
    llm = [incomplete, initial_json(), followup_json(True, 1), followup_json(True, 0), requirements_json()]
    ctx, backend = make_ctx(llm, ["a"] * (N_INITIAL + 1) + [""])
    s = _ready_session(ctx)
    interview.run(ctx, s)

    first_call = ctx.llm.logger.records[0]
    assert first_call["num_attempts"] == 2
    assert "volume_growth" in first_call["attempts"][0]["error"]


def test_mandatory_followup_cannot_be_skipped(make_ctx):
    # In the mandatory round the model says ready with no questions -> rejected -> it retries.
    llm = [initial_json(), followup_json(True, 0), followup_json(True, 2),
           followup_json(True, 0), requirements_json()]
    ctx, _ = make_ctx(llm, ["a"] * (N_INITIAL + 2) + [""])
    s = _ready_session(ctx)
    interview.run(ctx, s)

    assert s.interview.rounds_done == 2
    assert any("at least one follow-up question" in (a.get("error") or "")
               for r in ctx.llm.logger.records for a in r["attempts"])


def test_interview_stops_at_max_rounds(make_ctx):
    llm = [initial_json(), followup_json(False, 1), followup_json(False, 1), requirements_json()]
    ctx, _ = make_ctx(llm, ["a"] * (N_INITIAL + 2) + [""], interview_max_rounds=3)
    s = _ready_session(ctx)
    interview.run(ctx, s)

    assert s.interview.rounds_done == 3
    assert "maximum of 3 rounds" in s.interview.stop_reason


def test_interview_resumes_mid_round(make_ctx):
    # First run: the user answers 3 questions, then the program is interrupted.
    ctx, _ = make_ctx([initial_json()], ["a1", "a2", "a3"])
    s = _ready_session(ctx)
    try:
        interview.run(ctx, s)
    except AssertionError:  # ScriptedIO ran out of answers = simulated Ctrl+C
        pass

    saved = ctx.store.load(s.id)
    assert [q.answer for q in saved.interview.qa[:4]] == ["a1", "a2", "a3", None]

    # Second run (resume): only the remaining questions are asked; no new initial round.
    ctx2, backend2 = make_ctx([followup_json(True, 1), followup_json(True, 0), requirements_json()],
                              ["a"] * (N_INITIAL - 3 + 1) + [""])
    ctx2.store = ctx.store
    interview.run(ctx2, saved)
    assert saved.stage == Stage.DBMS
    assert len(backend2.calls) == 3  # follow-up, follow-up, requirements


def test_requirements_correction_resumes_without_losing_draft(make_ctx):
    feedback = "The practice has six branches."
    ctx, _ = make_ctx([requirements_json(), BackendError("offline")], [feedback])
    session = _ready_session(ctx)
    session.interview.finished = True
    with pytest.raises(LLMError, match="offline"):
        interview.run(ctx, session)
    saved = ctx.store.load(session.id)
    assert saved.requirements_feedback == feedback
    assert saved.requirements[2].source == "assumption"

    updates = {"R-03": {"category": "volume_growth", "text": feedback, "source": "user"}}
    resumed, backend = make_ctx([json.dumps({"updates": updates})], [""])
    interview.run(resumed, saved)
    assert saved.stage == Stage.DBMS
    assert saved.requirements_feedback == ""
    assert saved.requirements[2].text == feedback
    assert saved.requirements[2].source == "user"
    assert len(backend.calls) == 1


def test_large_design_retries_only_the_invalid_batch_and_resumes(make_ctx):
    requirements = [Requirement(id=f"R-{number:02d}", category="entities_attributes", text="Track data",
                                source="user") for number in range(1, 22)]
    tables = [{"name": f"table_{number}", "description": f"Table {number}",
               "columns": [{"name": "id", "type": "integer"}], "primary_key": ["id"]}
              for number in range(1, 7)]
    plan = json.dumps({"tables": tables})
    first_batch = json.dumps({"tables": [{**tables[0], "requirement_ids": [req.id for req in requirements[:-1]]},
                                         *tables[1:5]]})
    ctx, _ = make_ctx([plan, first_batch, BackendError("offline")])
    session = ctx.store.create("A large system.")
    session.stage = Stage.DESIGN
    session.requirements = requirements
    session.dbms_choice = DBMSChoice.model_validate_json(dbms_json())
    with pytest.raises(LLMError, match="offline"):
        design.run(ctx, session)
    saved = ctx.store.load(session.id)
    assert len(saved.design_progress.batches) == 1

    def analysis(group):
        return json.dumps({"normalization": [
            {"table": table["name"], "functional_dependencies": ["id determines its row"],
             "normal_form": "3NF", "explanation": "No non-key columns."} for table in group
        ]})

    wrong_key = {**tables[5], "columns": [{"name": "id", "type": "bigint"}]}
    coverage = json.dumps({"normalization": [], "ambiguities": [
        {"text": "Confirm the final requirement.", "requirement_ids": ["R-21"]},
    ]})
    resumed, backend = make_ctx([json.dumps({"tables": [wrong_key]}), json.dumps({"tables": tables[5:]}),
                                 analysis(tables[:5]), analysis(tables[5:]), coverage])
    design.run(resumed, saved)
    assert "match the planned key column type" in backend.calls[1][-1]["content"]
    assert saved.stage == Stage.REVISION
    assert saved.design_progress is None
    assert len(saved.design.tables) == len(saved.design.normalization) == 6
    assert saved.design.table("table_1").column("id").nullable is False
    assert "CREATE TABLE table_6" in backend.calls[-1][1]["content"]
    assert saved.design.ambiguities[0].requirement_ids == ["R-21"]


def test_revision_patch_preserves_unaffected_tables_and_notes():
    table = {"name": "appointment", "description": "Visit",
             "columns": [{"name": "id", "type": "integer"}], "primary_key": ["id"]}
    old = DatabaseDesign(
        tables=[table, {**table, "name": "invoice"}],
        normalization=[
            {"table": name, "normal_form": "3NF", "functional_dependencies": ["id determines the row"],
             "explanation": "One key."} for name in ["appointment", "invoice"]
        ],
        assumptions=[{"text": "Confirm retention."}], ambiguities=[],
    )
    change = revision.DesignRevision(tables=[{**table, "description": "Scheduled visit"}])
    updated = revision._apply_revision(old, change)
    assert updated.table("appointment").description == "Scheduled visit"
    assert old.table("appointment").description == "Visit"
    assert updated.table("invoice") == old.table("invoice")
    assert updated.normalization == old.normalization
    assert updated.assumptions == old.assumptions


def test_large_seed_resumes_with_parent_rows_from_the_previous_batch(make_ctx):
    roots = [{"name": f"parent_{number}", "description": "Parent", "primary_key": ["id"],
              "columns": [{"name": "id", "type": "integer"}]} for number in range(8)]
    child = {"name": "child", "description": "Child", "primary_key": ["id"],
             "columns": [{"name": "id", "type": "integer"},
                         {"name": "parent_id", "type": "integer", "nullable": False}],
             "foreign_keys": [{"columns": ["parent_id"], "ref_table": "parent_0", "ref_columns": ["id"]}]}
    first_batch = json.dumps({"tables": {table["name"]: [{"id": 5}] for table in roots}})
    ctx, _ = make_ctx([first_batch, BackendError("offline")])
    session = ctx.store.create("A large system.")
    session.stage = Stage.SQL
    session.design = DatabaseDesign(tables=[child, *roots], normalization=[], assumptions=[], ambiguities=[])
    choice = json.loads(dbms_json(chosen="sqlite"))
    for criterion in choice["criteria"]:
        criterion["scores"]["sqlite"] = 5
    session.dbms_choice = DBMSChoice.model_validate(choice)
    with pytest.raises(LLMError, match="offline"):
        sql.run(ctx, session)
    saved = ctx.store.load(session.id)
    assert len(saved.seed_rows) == 8

    bad = '{"tables": {"child": [{"id": 3, "parent_id": 99}]}}'
    good = '{"tables": {"child": [{"id": 3, "parent_id": 5}]}}'
    resumed, backend = make_ctx([bad, good])
    sql.run(resumed, saved)
    assert '"parent_0": [{"id": 5}]' in backend.calls[0][1]["content"]
    assert "has no matching row in parent_0" in backend.calls[1][-1]["content"]
    assert saved.seed_rows == {} and saved.stage == Stage.DONE
    seed = (ctx.store.dir(session.id) / "seed.sql").read_text()
    assert seed.index("INSERT INTO parent_0") < seed.index("INSERT INTO child")


# ---------------------------------------------------------------- orchestrator
@pytest.mark.parametrize("switch_dbms", [False, True])
def test_orchestrator_revises_design_and_waits_for_approval(make_ctx, switch_dbms):
    design = {
        "tables": [{
            "name": "appointment", "description": "Booked visit",
            "columns": [{"name": "id", "type": "integer", "nullable": False}],
            "primary_key": ["id"], "requirement_ids": ["R-05"],
        }],
        "normalization": [{
            "table": "appointment", "functional_dependencies": ["id determines the row"],
            "normal_form": "3NF", "explanation": "There are no non-key attributes.",
        }],
        "assumptions": [{
            "text": "Remaining details require clarification.",
            "requirement_ids": ["R-01", "R-02", "R-03", "R-04", "R-06", "R-07"],
        }],
        "ambiguities": [],
    }
    invalid = {**design, "normalization": []}
    revised = {**design, "tables": [{**design["tables"][0], "description": "Scheduled visit"}]}
    feedback = "Call it a scheduled visit."
    decisions = []
    expected_dbms = "postgresql"
    if switch_dbms:
        expected_dbms = "sqlite"
        feedback += " Switch to SQLite for offline deployment."
        revised["requested_dbms"] = expected_dbms
        choice = json.loads(dbms_json(chosen=expected_dbms))
        for criterion in choice["criteria"]:
            criterion["scores"][expected_dbms] = 5
        decisions = [dbms_json(), json.dumps(choice)]
    llm = [summary_json(), initial_json(), followup_json(True, 1), followup_json(True, 0),
           requirements_json(), dbms_json(), json.dumps(invalid), json.dumps(design),
           json.dumps(revised), *decisions, '{"tables": {"appointment": []}}',
           '{"tables": {"appointment": [{"id": 1}]}}']
    ctx, _ = make_ctx(llm, [""] + ["a"] * (N_INITIAL + 1) + ["", "", feedback, ""])
    s = ctx.store.create("A dental clinic.")
    orchestrator.run(ctx, s)

    reloaded = ctx.store.load(s.id)
    assert reloaded.stage == Stage.DONE
    assert reloaded.revision_feedback == ""
    assert reloaded.design.tables[0].description == "Scheduled visit"
    assert reloaded.design.tables[0].name == "appointment"
    assert "erDiagram" in (ctx.store.dir(s.id) / "conceptual-model.md").read_text()
    assert "flowchart LR" in (ctx.store.dir(s.id) / "logical-schema.md").read_text()
    assert "3NF" in (ctx.store.dir(s.id) / "normalization.md").read_text()
    assert "R-07" in (ctx.store.dir(s.id) / "assumptions.md").read_text()
    assert reloaded.dbms_choice.chosen.value == expected_dbms
    changelog = (ctx.store.dir(s.id) / "changelog.md").read_text(encoding="utf-8")
    assert feedback in changelog and "Scheduled visit" in changelog
    assert "logical-schema.md" in reloaded.revision_history[0].changes
    assert ("dbms-choice.md" in reloaded.revision_history[0].changes) == switch_dbms
    assert "is complete" in ctx.io.output[-1]
    seed_call = ctx.llm.logger.records[-1]
    assert seed_call["stage"] == "seed" and seed_call["num_attempts"] == 2
    assert "at least one sample row" in seed_call["attempts"][0]["error"]
    assert "CREATE TABLE appointment" in (ctx.store.dir(s.id) / "schema.sql").read_text()
    assert "INSERT INTO appointment (id) VALUES (1)" in (ctx.store.dir(s.id) / "seed.sql").read_text()
    assert {"summary.md", "requirements.md", "dbms-choice.md", "session.json"} <= {
        p.name for p in ctx.store.dir(s.id).iterdir()}
    json.loads((ctx.store.dir(s.id) / "session.json").read_text())  # valid JSON on disk


def test_table_cells_are_escaped():
    from dba_agent.render.markdown import _cell
    assert _cell("cash | card\nor both") == "cash \\| card or both"
