# DBA Agent live validation

- Run date: 2026-12-02
- Code: `485a67d` on `main`
- Scenario: official **PawCare Veterinary Network**
- Scenario SHA-256: `8B4411ADD8B66ED0F0C652FF0697C84138B408949E43CA0409F1BB4B78B27CD8`
- Session: `20261202-155821`
- Provider and model: AvalAI / `deepseek-v4-flash`

**Outcome:** The provider passed the live ping. The official workflow stopped at Stage 4 (`design`) after six design responses failed validation across two test configurations. The saved session can be resumed.

## How the test ran

`dba ping` used the repository configuration and the real provider. The official scenario then ran through the application’s normal orchestrator, prompts, validators, and session store. A local test harness supplied interview replies using relevant facts from Part B. Stage 1 received Part A. The harness accepted the intake summary and DBMS choice and requested a nullable `external_reference` field for invoices during design review.

## Results

| Check | Observed result |
| --- | --- |
| Live provider ping | Passed. The model returned the correct structured answer, `42`, in one attempt. |
| Unit and scripted workflow tests | 65 passed. Pytest used a workspace-local temporary directory. |
| Official intake | Passed. The structured summary validated on the first attempt. |
| Official interview | The model generated 32 questions over four rounds. The interview stopped at the configured four-round limit with two categories marked complete and five marked partial. |
| Requirements with default configuration | Stopped. The provider returned an empty message with the default 8,192-token response cap. The response’s finish reason was unavailable in the application log. |
| Requirements after resuming | Passed on the first call with a test-only cap of 32,768 tokens. The app generated 106 requirements across all seven categories from the saved interview. |
| DBMS selection | Passed. The model selected PostgreSQL and cited PawCare’s concurrency, retention, and reporting requirements. |
| Design at 32,768 tokens | Stopped after three rejected responses. Each response ended mid-object. The raw responses had 43,428, 105,062, and 106,772 characters. The underlying issue could be the response limit or the provider ending generation early. The app did not log finish reasons on these attempts. |
| Design with JSON mode and compact output | The provider returned three complete JSON objects, each containing 46 tables. Application validation rejected all three. |
| Design revision, SQL generation, PostgreSQL execution | Not reached. No design or SQL artifacts were saved, so there were no scripts to execute. |

The higher cap was used through a separate test configuration. A further resume test used JSON mode, a 49,152-token cap, and compact-output prompt instructions. These settings and prompts live under `output/live-validation/`.

## Design validation failures with compact output

1. The first response omitted `nullable: false` on primary-key columns. The schema defaults columns to nullable, so validation rejected those tables.
2. The second response modeled branch management through `branch_manager`. The validator requires the implementing table for that relationship to be one of its endpoints with a direct foreign key to the other endpoint.
3. The third response supplied foreign keys from `pet_owner` to both `pet` and `owner`, but omitted `kind: "junction"`. The many-to-many relationship therefore failed validation.

The provider reported `finish_reason=stop` for all three compact responses. The expanded response budget let the model finish its JSON. The application still found primary-key and relationship errors. See the raw log for exact errors and the provider metadata for token counts.

## Requirement fidelity

The official client notes say PawCare has six branches and plans to reach about 12 in three years. The model asked for those figures in all four rounds, and the simulated client’s replies omitted them. The model labeled 12 current branches and up to 20 in five years as an assumption in R-59. That assumption conflicts with the official notes and also appears in the DBMS rationale. This run tests the real provider and workflow using a simulated client. The generated requirements still need review against the official notes.

## Local evidence

The original test report and runtime evidence were saved under `output/`. The provider ping and console captures are under `output/live-validation/`. The saved session and its raw provider records are under `output/20261202-155821/`.