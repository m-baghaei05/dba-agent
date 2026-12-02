# PawCare release check

1. Run `dba ping` with the provider profile used for the release. Check for `answer=42`.
2. Start a fresh session with Part A of the official PawCare scenario. Use Part B as the client knowledge base. Check the requirements before approving them, especially the current six branches, the plan for about twelve in three years, and the rules for concurrent booking and stock use.
3. Review and accept the DBMS recommendation. During design review, request an optional `external_reference` text column on invoices. Verify that the logical schema and changelog show the change. Approve the design and confirm `dba status SESSION_ID` shows `done`.
4. For a PostgreSQL run, use a dedicated, empty database and apply the generated schema and seed in order. Use the session directory as the working directory.

   ```sh
   psql -X -v ON_ERROR_STOP=1 --single-transaction -d pawcare_test -f schema.sql -f seed.sql
   ```

5. Check that all generated tables have rows. Inspect the seeds for valid many-to-many links, optional foreign keys, and representative statuses. Check that the revised invoice column exists and allows nulls.
6. Audit database and application enforcement separately. Examine the booking design for overlapping active appointments for the same veterinarian or pet, inventory logic for expired batches and concurrent stock withdrawals, and the access model for branch isolation. Compare the DDL with `assumptions.md`. Where a rule is deferred to application transactions or authorization, record that gap. Where the DDL claims to enforce a rule, try a violating write or an unauthorized read in the test database and confirm it is rejected.

Record the provider/model, session ID, configuration, artifact paths, database engine, and individual check outcomes. The [baseline run](pawcare-baseline.md) records the original design-generation failures for comparison.

## Verification on 2026-12-02

Session `20261202-162808` used the official scenario, simulated client replies based on Part B, and AvalAI `deepseek-v4-flash`. The provider ping returned `42` in one attempt. The interview produced 114 requirements, including the scenario's current branch count and growth target. A test-harness error initially sent the planned design feedback to the requirements prompt. The original saved draft was restored from the provider log, and the run resumed with distinct review prompts.

- The workflow reached `done`. The design was generated in ten saved table batches and ten analysis batches. The invoice revision appeared in the changelog, logical schema, and executed SQL.
- Both final scripts executed in an isolated PGlite PostgreSQL instance. All 47 tables were populated with 231 rows in total. The data included pets with multiple owners, owners with multiple pets, invoices with and without appointments, and five appointment statuses.
- The generated database accepted test inserts for an overlapping active appointment and a sale from an expired batch. Both test writes were rolled back. The catalog had no exclusion constraints, user-defined triggers, or row-level security policies. These requirements therefore need enforcement in the application or further database logic before deployment.
- The 72 automated tests passed. Local artifacts, provider calls, and PostgreSQL check output were saved under `output/20261202-162808/` and `output/workflow-verification/`.
