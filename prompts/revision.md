Revise the relational database design in response to the review feedback.

## Summary
{{ summary }}

## Requirements
{{ requirements }}

## Selected DBMS
{{ dbms }}

## Current design
{{ design }}

## Review feedback
{{ feedback }}

Return only a patch matching the requested schema. Include complete table objects only for added
or changed tables, and put deleted table names in remove_tables. To change relationships, put the
complete replacement list for each affected implementation table in relationship_groups, keyed by
its table name. An empty list removes its relationships. Include only added or changed normalization
entries. Omit assumptions and ambiguities unless replacing their lists. Use existing requirement IDs
and keep unaffected tables, relationships and notes intact.
Set `requested_dbms` to the new engine only when the user explicitly requests a switch to
PostgreSQL, MySQL/MariaDB, SQLite, or SQL Server. Otherwise leave it null. When switching,
adapt the design and assumptions to the requested engine while keeping column types logical.
