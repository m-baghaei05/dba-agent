# DBA Agent design critique

## Revision decisions were lost after regeneration

Stage 5 previously overwrote the design documents after each revision. The session retained the latest model, but the user could only reconstruct the reason and exact changes from prior copies or model logs. This made it hard to confirm that a change reached every affected document.

Each revision now persists the user feedback and diffs of the rendered files. The changelog is regenerated from saved history, so a resumed review can recover it if the process was interrupted during writing. The workflow test checks that the feedback and the updated appointment description appear in the changelog.

## The engine choice was fixed during design review

The previous revision handler read the engine once before the review loop. Feedback could ask for SQLite to support offline use while the decision and eventual SQL still targeted PostgreSQL. Updating only the design prose could make the artifacts contradict each other.

An explicit engine change now triggers a new comparison that includes the requested engine as a deployment constraint. The handler validates that the decision honors the request, saves the design and engine in the same session update, and presents the new decision for review. The workflow test rejects a mismatched decision, switches from PostgreSQL to SQLite, checks that the decision changes in the log, and reaches SQL completion.

## A structurally valid design could omit its normalization analysis

A model response can describe well-formed tables while leaving out the functional dependencies and normal form of one or more relations. The report would then give the reviewer no way to evaluate those relations for update anomalies.

Design validation checks normalization coverage against the modeled tables and sends missing coverage back through the structured retry loop. The workflow test supplies an empty normalization list for a design with one table and verifies that the final document includes its normal form. A reviewer still needs to verify that the functional dependencies hold in the business domain.

## A valid seed response could leave a table empty

An empty list can pass JSON schema checks while failing to demonstrate that a table can be populated. An empty junction table, for example, leaves the intended many-to-many relationship untested.

The seed validation requires at least one row per table, checks keys and references against the design, and orders the inserts by dependency. The workflow test starts with an empty appointment table and verifies that the logged retry requests at least one row. Running the completed scripts on SQLite adds an execution check. Representative edge cases still depend on the business requirements and the generated data.
