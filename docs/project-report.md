# DBA Agent project report

Database Laboratory · Shiraz University · Fall 2026

## Scope and workflow

DBA Agent takes a natural-language system brief and produces a reviewable relational database design, executable schema SQL, and fictional seed data. A terminal interface supports the conversation and stores the artifacts under one session ID. This lets a user pause during an interview, return to a pending design revision, or retry SQL generation after a provider failure.

Intake turns the brief into actors, entities, and processes for the user to confirm. The interview asks about data, cardinality, volume, workloads, concurrency, security, and business rules. Follow-up questions resolve gaps, and numbered requirements trace design decisions back to the interview. If the user skips a question, the agent can record an assumption explicitly. The interview limit bounds the time and model cost of clarification. The user reviews the numbered draft and unresolved categories before the DBMS comparison begins.

The DBMS stage compares PostgreSQL, MySQL or MariaDB, SQLite, and SQL Server. The model proposes criteria and scores grounded in the requirements. The application computes the weighted totals and verifies that the recommendation agrees with those totals and cites known requirements. The user reviews the recommendation before design starts. An explicit engine change during design review adds a deployment constraint to the comparison and brings the updated decision back to the user for review.

## Design and implementation

The orchestrator is a state machine with one handler per stage. The saved session contains the active stage, interview state, chosen engine, design, and revisions. The session store writes JSON through a temporary file and replaces the previous state after the write. During review it saves the revised model, engine, and history together, then regenerates the documents. If the process stops while writing an artifact, resuming review regenerates it from the saved state.

Prompts live in Jinja templates. Provider profiles configure the endpoint, model, and response limits. Each structured call receives a JSON schema derived from its Pydantic model. The service parses the response, applies stage-specific checks, and sends actionable validation errors back to the model up to a configured limit. The per-session call log records inputs, outputs, attempts, and errors. Treat that log as confidential when a brief or interview contains private information.

One structured design supplies the conceptual ER diagram, logical schema, normalization analysis, assumptions, and schema SQL. Larger designs use a shared table-and-key plan. The app checks and saves each table batch against that plan, then requests normalization analysis in separate batches. The final design is validated as a whole and compiled for the selected engine. Normalization notes describe the functional dependencies supplied by the model and require human review for semantic accuracy.

The review loop gives users a chance to correct those judgments. The model returns changes to the affected parts of the design. The app merges them into a candidate, validates it, and compares the rendered documents before and after applying the feedback. The changelog stores the request and actual file changes together. If the user changes engines, the comparison and logical schema reflect the new choice, and the same saved choice determines the SQL dialect after approval.

## SQL generation and verification

SQLAlchemy compiles table definitions, keys, constraints, and indexes into the target dialect. The model supplies seed rows as structured values. The application checks those rows against the design and orders inserts so referenced parent rows are available before their children. For large acyclic schemas, it saves seed batches in dependency order and shows the model previously accepted parent rows. When a seed response fails validation, the error is included in the next attempt. With SQLite, the application also applies the schema and seed in a temporary in-memory database with foreign keys enabled.

The automated workflow test uses a scripted dental clinic interview. It drives intake through completion, exercises an invalid design and a seed retry, checks the changelog, and covers an engine change from PostgreSQL to SQLite. The SQLite variant executes both generated scripts. The tests run without a provider account and can be reproduced with:

```bash
python -m pytest -q
python -m pytest -q tests/test_stages.py -k orchestrator_revises
```

For an interactive demonstration, use the [PawCare brief and interview notes](../examples/test-scenario.md) and the [README commands](../README.md#example-run). For the TA submission run, start a fresh session with the official brief once supplied. Confirm the requirements and DBMS rationale, request a concrete design change, approve the revised design, and verify that the session reaches `done`. Preserve the generated documents and SQL, and execute the scripts in order against an empty database on the chosen engine.

Execution on PostgreSQL, MySQL or MariaDB, and SQL Server requires access to the selected server. Their scripts are compiled and checked in the application. A server-backed validation and repair loop would provide additional evidence for dialect-specific constraints and runtime behavior.
