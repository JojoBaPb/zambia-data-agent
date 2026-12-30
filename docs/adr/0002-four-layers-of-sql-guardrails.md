# 0002: Four layers of SQL guardrails

## Context
Measured: a read-only DuckDB connection still allowed reading system files, attaching other
databases, installing extensions and writing files with COPY ... TO.

## Decision
1. Connection: read-only, `enable_external_access = false`, then `lock_configuration = true`.
2. Parse before running (sqlglot): one SELECT, allow-listed tables only, no table functions.
3. At most 200 rows back. 4. A 10-second timeout that interrupts the query.

## Consequences
- Each layer is tested alone, so a hole in one is caught by another.
- Refusals explain themselves, so the model can fix its query instead of giving up.
- Some legitimate SQL is refused (e.g. `range()` to build a date series); the model can use
  the tables instead.
