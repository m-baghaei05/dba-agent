Create a small set of realistic fictional sample rows for the approved {{ dbms }} database.

System brief:
{{ brief }}

Approved tables and logical types:
{{ design }}

{% if schema %}Compiled schema:
{{ schema }}
{% endif %}
{% if existing_rows is defined %}Previously generated parent rows:
{{ existing_rows }}

Use those existing rows to satisfy parent references. Return rows only for the
requested tables. Refer only to supplied parent rows or rows in this response.
{% endif %}

Return objects in the `tables` mapping keyed by exact table name, with one or more
row objects per table. Use exact column names and supply values for all columns,
including explicit positive IDs for generated primary keys and explicit values for
columns with defaults. Use JSON null for optional relationships where applicable.
Use JSON integers and booleans, decimal strings for exact numbers, ISO dates and
times without offsets, UUID strings, JSON values for JSON columns, and hexadecimal
strings for binary columns.

Use varied valid values where the design allows them. Include multiple links in
junction tables, representative statuses, optional links with and without a value,
and plausible chronological values. Keep the sample compact. Respect all keys,
uniqueness, checks, and allowed values. Avoid cycles between seed rows and supply only
data values.
