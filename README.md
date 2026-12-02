# DBA Agent — An LLM-Powered Database Design Assistant

A command-line agent that summarizes a system brief, interviews the user to gather
requirements, and recommends a relational DBMS.

Database Lab · Shiraz University · Fall 2026

## Workflow

1. **Intake.** Review the structured summary of the brief and accept it or enter
   corrections. The accepted summary is saved to `summary.md`.
2. **Interview.** Answer questions and follow-ups about the system. Review the
   assumptions and numbered draft in `requirements.md`. Press Enter to approve
   or describe a correction, preferably with the requirement ID. Approval starts
   the DBMS comparison. The requirements file also includes the interview transcript.
3. **DBMS selection.** Review the recommendation and its rationale. Accept it or give
   feedback for reconsideration. The accepted decision is saved to `dbms-choice.md`.

4. **Design.** Generate the conceptual model, logical schema, normalization analysis,
   and assumptions. Larger designs use a shared table-and-key plan and validated
   batches. Resume continues from the last saved batch.
5. **Review.** Read the design documents and press Enter to approve them or describe
   changes. The agent updates the affected parts, renders the documents, and records the feedback and file diffs
   in `changelog.md`. To change engines, include an explicit request in the feedback
   (for example, “Switch to SQLite for offline deployment”).
6. **SQL generation.** The agent compiles the approved design into `schema.sql`
   for the selected DBMS and generates fictional sample rows for `seed.sql`.
   It checks row types, keys, and foreign-key dependencies before writing the files.
   Large acyclic schemas use resumable batches in foreign-key order. For SQLite
   the agent also executes both scripts in a temporary in-memory database.

## Installation

Requirements: Python 3.11+, Git. Docker is optional (only needed to run SQL on real servers).

```bash
git clone <repo-url> dba-agent
cd dba-agent
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
```

## Configuration

1. Copy `.env.example` to `.env` and add the API key for your provider.
2. Choose the provider/model in `config.yaml` (`active_profile`), or set `DBA_PROFILE`
   in `.env`. Every profile uses the OpenAI-compatible API, so switching needs no code changes.
   Profiles that support `reasoning_effort` can use it to reserve more of the response
   budget for the structured result. The requirements and design plan have their own
   response limits under `workflow`.
3. Check the setup:

```bash
dba info      # active profile, model, whether the API key is set
dba models    # model IDs the provider offers (copy one into config.yaml)
dba ping      # one small structured request; logged to output/_ping/llm_calls.jsonl
```

## Usage

```bash
dba new --brief-file path/to/brief.md              # start a session from a brief-only file
dba new                                          # or type the description (finish with /end)
dba list                                         # all sessions
dba status [SESSION_ID]                          # progress of one session (default: latest)
dba resume [SESSION_ID]                          # continue where it stopped (default: latest)
```

During the interview, type `skip` if you don't know an answer; the agent will make a reasonable
assumption and mark it as such in `requirements.md`. Progress is saved after every answer, so
you can stop at any time (Ctrl+C) and resume later.

Each session has its own folder:

```
output/<session_id>/
  session.json        full saved state (used by `dba resume`)
  llm_calls.jsonl     every LLM call: stage, input, output, attempts, errors, latency
  summary.md          Stage 1: structured summary of the description
  requirements.md     Stage 2: numbered requirements (R-01…) + interview transcript
  dbms-choice.md      Stage 3: accepted DBMS recommendation and rationale
  conceptual-model.md Stage 4: conceptual ER diagram
  logical-schema.md  Stage 4: tables, keys, and relationships
  normalization.md   Stage 4: functional dependencies and normal forms
  assumptions.md     Stage 4: assumptions and ambiguities
  changelog.md       Stage 5: feedback and file diffs, after the first revision
  schema.sql         Stage 6: tables, constraints, and indexes
  seed.sql           Stage 6: sample rows in foreign-key order
```

## Example run

For the PawCare scenario in `examples/test-scenario.md`, start `dba new` and paste
the initial brief from Part A, followed by `/end` on its own line. Use Part B to
answer the interview questions. After accepting the DBMS recommendation, review
the generated design. Once you approve it, run `dba status` to confirm the session
reached `done`. Apply `schema.sql` to an empty database using the selected DBMS,
then apply `seed.sql` to the same database. Sessions previously paused at `sql`
can continue with `dba resume SESSION_ID`.

See the [project report](docs/project-report.md) for the design rationale and
verification steps, the [PawCare release check](docs/pawcare-release-check.md)
for the live PostgreSQL test, and the [design critique](docs/design-critique.md)
for flaws found during development and how they were addressed.

## Project structure

```
config.yaml     provider profiles and workflow limits
prompts/        all LLM prompts (Jinja2 templates)
src/dba_agent/  application code
tests/          tests (run without any API calls)
docs/           architecture, report, critique, diagrams
examples/       scenarios for trying the CLI
output/         generated sessions (not committed)
```

## Running tests

```bash
pytest
```
