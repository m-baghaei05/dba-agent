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

Return the complete revised design as JSON matching the requested schema. Preserve unaffected
parts of the design. Update relationships, normalization analysis, and requirement references
to match the revised schema. Use existing requirement IDs and record any unresolved conflicts
or ambiguities.
Set `requested_dbms` to the new engine only when the user explicitly requests a switch to
PostgreSQL, MySQL/MariaDB, SQLite, or SQL Server. Otherwise leave it null. When switching,
adapt the design and assumptions to the requested engine while keeping column types logical.
