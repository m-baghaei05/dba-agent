Design the complete set of columns, keys, constraints, indexes and requirement
citations for only these tables in {{ dbms }}: {{ batch }}.

## Brief summary
{{ summary }}

## Requirements
{{ requirements }}

## Shared table and key layout
{{ keys }}

Use only the named tables in the shared plan as foreign-key targets. Preserve
the planned primary and unique keys and the logical types and sizes of their
columns. Include relationships implemented by a table in this batch. A many-to-many
link needs kind junction and foreign keys to both endpoints. A one-to-one link
table needs both foreign keys with each separately unique. For basic FKs prefer
including a relationship with the referencing table as its implementation.
Use primary-key columns as non-null. Use only SQL literal defaults or
CURRENT_TIMESTAMP, and portable single-row check expressions. Return compact
JSON without indentation. Omit optional fields when their defaults match the
intended value, including empty optional lists. Keep descriptions short.
