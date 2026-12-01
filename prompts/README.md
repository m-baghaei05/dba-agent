# Prompts

All prompts used by the agent live here, outside the source code (spec, Technical Requirement ❷).
Each file is a Jinja2 template rendered with the data for its stage, e.g. `{{ summary }}`.

The workflow uses `intake.md`, `interview_*.md`, `requirements.md`,
`dbms_selection.md`, `design.md`, `revision.md`, and `seed.md`.
